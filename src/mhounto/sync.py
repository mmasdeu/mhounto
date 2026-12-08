"""Sincronització incremental: núvol de Suunto -> fitxers en brut + SQLite.

Algorisme:
1. Llistat complet de metadades (~1 petició per cada 100 entrenaments). Permet
   detectar entrenaments nous, modificats (`lastModified`) i esborrats.
2. SML (JSON gzip) i FIT dels entrenaments nous o modificats, del més nou al
   més antic, amb un límit opcional per execució (la còpia inicial es pot
   repartir en diverses execucions).
3. Fluxos 24/7 incrementals amb `since` = darrer timestamp desat menys un marge.
"""
from __future__ import annotations

import fcntl
import gzip
import json
import logging
import shutil
import sqlite3
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import analytics, db, parse
from .activity_types import activity_name
from .client import ApiError, AuthExpired, Session, SuuntoClient
from .config import Config

log = logging.getLogger(__name__)

WELLNESS_STREAMS = ("activity", "recovery", "sleep", "sleepstages")
WELLNESS_OVERLAP_MS = 6 * 3600 * 1000

WORKOUT_COLS = ["key", "start_ms", "stop_ms", "tz_offset_min", "activity_id", "total_time_s", "distance_m",
                "ascent_m", "descent_m", "avg_hr", "max_hr", "energy_kcal", "steps", "recovery_time_s",
                "min_alt_m", "max_alt_m", "avg_speed_ms", "tss", "pte", "peak_epoc", "feeling", "vo2max",
                "last_modified_ms", "raw"]


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Stats:
    workouts_listed: int = 0
    workouts_new: int = 0
    workouts_changed: int = 0
    workouts_deleted: int = 0
    details_downloaded: int = 0
    details_failed: int = 0
    details_pending: int = 0
    wellness: dict = field(default_factory=dict)
    http_calls: int = 0
    http_bytes: int = 0


class SyncLocked(Exception):
    pass


@contextmanager
def _lock(cfg: Config):
    cfg.ensure_dirs()
    f = open(cfg.data_dir / ".sync.lock", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        raise SyncLocked("ja hi ha una sincronització en curs") from None
    try:
        yield
    finally:
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()


# ------------------------------------------------------------------ workouts
def upsert_workouts(con: sqlite3.Connection, items: list[dict], stats: Stats, full_scan: bool) -> None:
    existing = {r["key"]: r["last_modified_ms"] for r in con.execute("SELECT key, last_modified_ms FROM workouts")}
    ts = now_utc()
    seen = set()
    for w in items:
        row = parse.workout_row(w)
        seen.add(row["key"])
        if row["key"] not in existing:
            stats.workouts_new += 1
        elif existing[row["key"]] != row["last_modified_ms"]:
            stats.workouts_changed += 1
        cols = ", ".join(WORKOUT_COLS)
        ph = ", ".join(f":{c}" for c in WORKOUT_COLS)
        upd = ", ".join(f"{c}=excluded.{c}" for c in WORKOUT_COLS if c != "key")
        con.execute(
            f"INSERT INTO workouts ({cols}, deleted, first_seen_utc, updated_utc) VALUES ({ph}, 0, :ts, :ts) "
            f"ON CONFLICT(key) DO UPDATE SET {upd}, deleted=0, updated_utc=:ts",
            {**row, "ts": ts})
    if full_scan:
        # No s'esborra res localment: només es marca.
        gone = [k for k in existing if k not in seen]
        for k in gone:
            con.execute("UPDATE workouts SET deleted=1, updated_utc=? WHERE key=? AND deleted=0", (ts, k))
        stats.workouts_deleted = len(gone)
    con.commit()


def store_samples(con: sqlite3.Connection, key: str, sml_doc: dict) -> int:
    rows, events = parse.parse_sml(sml_doc)
    con.execute("DELETE FROM workout_samples WHERE key=?", (key,))
    con.execute("DELETE FROM workout_events WHERE key=?", (key,))
    cols = ["t"] + parse.SAMPLE_COLUMNS
    con.executemany(
        f"INSERT INTO workout_samples (key, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))})",
        [(key, *(r[c] for c in cols)) for r in rows])
    con.executemany("INSERT INTO workout_events (key, t_ms, kind, raw) VALUES (?, ?, ?, ?)",
                    [(key, e["t_ms"], e["kind"], e["raw"]) for e in events])
    store_derived(con, key, rows)
    return len(rows)


def store_derived(con: sqlite3.Connection, key: str, rows: list[dict]) -> None:
    """Totes les dades derivades d'un entrenament: millors marques, corbes de millor mitjana i pujades."""
    store_best_efforts(con, key, rows)
    import pandas as pd

    df = pd.DataFrame(rows)
    con.execute("DELETE FROM mean_max WHERE key=?", (key,))
    con.execute("DELETE FROM climbs WHERE key=?", (key,))
    if df.empty:
        return
    act = con.execute("SELECT activity_id FROM workouts WHERE key=?", (key,)).fetchone()
    name = activity_name(act[0] if act else None)
    for c in ("t", "distance", "cadence", "hr", "speed", "altitude", "vspeed"):
        if c not in df:
            df[c] = float("nan")
    # velocitat neta: mediana mòbil (pics del GPS) i límit versemblant per a l'esport
    df["speed"] = df["speed"].rolling(9, center=True, min_periods=1).median().clip(
        upper=analytics.max_plausible_speed(name))
    mm = []
    for metric in ("hr", "speed"):
        if metric in df and df[metric].notna().sum() > 10:
            mm += [(key, metric, d, v) for d, v in analytics.mean_max(df, metric).items()]
    if name in analytics.FOOT and df["speed"].notna().sum() > 60 and df["altitude"].notna().sum() > 60:
        gdf = df.assign(gap=analytics.gap_speed(df.fillna({"altitude": df["altitude"].ffill()})))
        mm += [(key, "gap", d, v) for d, v in analytics.mean_max(gdf, "gap").items()]
    con.executemany("INSERT OR REPLACE INTO mean_max (key, metric, duration_s, value) VALUES (?, ?, ?, ?)", mm)
    if df["altitude"].notna().sum() > 60:
        c = analytics.climbs(df)
        con.executemany(
            "INSERT OR REPLACE INTO climbs (key, t_start, t_end, gain_m, duration_s, distance_m, vam_m_h, alt_start, "
            "alt_end) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(key, r.t_start, r.t_end, r.desnivell_m, r.durada_s, None if pd.isna(r.distancia_m) else r.distancia_m,
              r.vam_m_h, r.alt_inici, r.alt_final) for r in c.itertuples()])


def store_best_efforts(con: sqlite3.Connection, key: str, rows: list[dict]) -> None:
    con.execute("DELETE FROM best_efforts WHERE key=?", (key,))
    act = con.execute("SELECT activity_id FROM workouts WHERE key=?", (key,)).fetchone()
    name = activity_name(act[0] if act else None)
    vmax = analytics.max_plausible_speed(name)
    cad = [r.get("cadence") for r in rows] if name in analytics.FOOT else None
    be = analytics.best_efforts([r["t"] for r in rows], [r["distance"] for r in rows], max_speed=vmax,
                                cadence=cad)
    con.executemany("INSERT INTO best_efforts (key, distance_m, time_s, t_start) VALUES (?, ?, ?, ?)",
                    [(key, b["distance_m"], b["time_s"], b["t_start"]) for b in be])


def _write_private(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.chmod(0o600)
    tmp.replace(path)


def download_details(cfg: Config, con: sqlite3.Connection, client: SuuntoClient, stats: Stats,
                     max_downloads: int | None) -> None:
    pending = con.execute(
        "SELECT key, last_modified_ms, raw FROM workouts WHERE deleted=0 AND "
        "(sml_status IS NULL OR sml_status NOT IN ('ok', 'none') "
        " OR fit_status IS NULL OR fit_status NOT IN ('ok', 'none') "
        " OR detail_synced_mod IS NOT last_modified_ms) ORDER BY start_ms DESC").fetchall()
    stats.details_pending = len(pending)
    for i, r in enumerate(pending):
        if max_downloads is not None and i >= max_downloads:
            break
        key = r["key"]
        d = cfg.workout_dir(key)
        d.mkdir(parents=True, exist_ok=True)
        _write_private(d / "meta.json", r["raw"].encode())
        sml_status = fit_status = None
        try:
            sml = client.workout_sml(key)
            _write_private(d / "sml.json.gz", gzip.compress(sml, 6))
            n = store_samples(con, key, json.loads(sml))
            sml_status = "ok"
            log.info("SML %s: %d segons", key, n)
        except AuthExpired:
            raise
        except ApiError as e:
            # 404: entrenament sense dades registrades (p. ex. afegit manualment a l'app).
            sml_status = "none" if e.status == 404 else f"error: {e}"[:200]
        except ValueError as e:
            sml_status = f"error: {e}"[:200]
        try:
            _write_private(d / "workout.fit", client.workout_fit(key))
            fit_status = "ok"
        except AuthExpired:
            raise
        except ApiError as e:
            fit_status = "none" if e.status == 404 else f"error: {e}"[:200]
        ok = sml_status in ("ok", "none") and fit_status in ("ok", "none")
        con.execute("UPDATE workouts SET sml_status=?, fit_status=?, detail_synced_mod=?, updated_utc=? "
                    "WHERE key=?", (sml_status, fit_status, r["last_modified_ms"] if ok else None, now_utc(), key))
        con.commit()
        stats.details_downloaded += ok
        stats.details_failed += not ok
    stats.details_pending -= stats.details_downloaded


# ------------------------------------------------------------------ wellness
def sync_wellness(con: sqlite3.Connection, client: SuuntoClient, stats: Stats, full: bool = False) -> None:
    for stream in WELLNESS_STREAMS:
        table = f"wellness_{stream}"
        last = con.execute(f"SELECT MAX(ts_ms) FROM {table}").fetchone()[0]
        since = 0 if (full or last is None) else max(0, last - WELLNESS_OVERLAP_MS)
        entries = client.wellness(stream, since)
        rows = parse.wellness_rows(stream, entries)
        before = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if rows:
            cols = list(rows[0].keys())
            con.executemany(
                f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})",
                rows)
        con.commit()
        after = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        stats.wellness[stream] = {"received": len(entries), "new": after - before}


# ---------------------------------------------------------------- notificació
def _notify(title: str, body: str) -> None:
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "MhoUnto", "-u", "normal", title, body],
                       check=False, timeout=10)


def _notify_auth_expired(con: sqlite3.Connection) -> None:
    """Com a màxim una notificació cada 24 h."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    prev = con.execute("SELECT COUNT(*) FROM sync_runs WHERE status='auth_expired' AND started_utc>=? "
                       "AND id < (SELECT MAX(id) FROM sync_runs)", (cutoff,)).fetchone()[0]
    if not prev:
        _notify("MhoUnto: cal tornar a iniciar sessió a Suunto",
                "La sessió ha caducat. Executa scripts/login.sh al repositori de MhoUnto.")


# ---------------------------------------------------------------------- main
def run(cfg: Config, *, max_downloads: int | None = 25, workouts: bool = True, wellness: bool = True,
        full_wellness: bool = False) -> tuple[str, Stats]:
    stats = Stats()
    with _lock(cfg):
        con = db.connect(cfg.db_path)
        run_id = con.execute("INSERT INTO sync_runs (started_utc, status) VALUES (?, 'running')",
                             (now_utc(),)).lastrowid
        con.commit()
        status, message = "ok", None
        client = None
        try:
            client = SuuntoClient(cfg, Session.load(cfg.session_file))
            client.check_auth()
            if workouts:
                items = list(client.iter_workouts())
                stats.workouts_listed = len(items)
                expected = None
                try:
                    expected = client.workout_count()
                except ApiError:
                    pass
                # Només es marquen esborrats si el llistat sembla complet.
                full_scan = expected is None or len(items) >= expected
                if not full_scan:
                    log.warning("llistat incomplet: %d de %s", len(items), expected)
                upsert_workouts(con, items, stats, full_scan)
                download_details(cfg, con, client, stats, max_downloads)
            if wellness:
                sync_wellness(con, client, stats, full_wellness)
            if stats.details_failed or stats.details_pending > 0:
                status = "partial"
        except AuthExpired as e:
            status, message = "auth_expired", str(e)
        except (ApiError, OSError, ValueError) as e:
            status, message = "error", f"{type(e).__name__}: {e}"
            log.exception("error de sincronització")
        finally:
            if client:
                stats.http_calls, stats.http_bytes = client.calls, client.bytes
            con.execute("UPDATE sync_runs SET finished_utc=?, status=?, message=?, stats=? WHERE id=?",
                        (now_utc(), status, message, json.dumps(stats.__dict__), run_id))
            con.commit()
            if status == "auth_expired":
                _notify_auth_expired(con)
            con.close()
    return status, stats


def reparse(cfg: Config) -> int:
    """Regenera workout_samples/events a partir dels fitxers SML desats."""
    con = db.connect(cfg.db_path)
    n = 0
    for f in sorted((cfg.raw_dir / "workouts").glob("*/sml.json.gz")):
        key = f.parent.name
        store_samples(con, key, json.loads(gzip.decompress(f.read_bytes())))
        con.commit()
        n += 1
    con.close()
    return n



def recompute_best_efforts(cfg: Config) -> int:
    """Recalcula totes les dades derivades a partir de workout_samples (sense tornar a llegir els SML)."""
    con = db.connect(cfg.db_path)
    keys = [r[0] for r in con.execute("SELECT DISTINCT key FROM workout_samples")]
    for key in keys:
        cols = ["t", "distance", "cadence", "hr", "speed", "altitude", "vspeed"]
        rows = [dict(zip(cols, r)) for r in
                con.execute(f"SELECT {', '.join(cols)} FROM workout_samples WHERE key=? ORDER BY t", (key,))]
        store_derived(con, key, rows)
    con.commit()
    con.close()
    return len(keys)
