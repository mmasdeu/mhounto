#!/usr/bin/env python3
"""Sondeig de viabilitat de suunto-local (només lectura, només biblioteca estàndard).

Descarrega dades reals del compte autenticat amb ./scripts/login.sh i en fa un
informe ESTRUCTURAL: recomptes, rangs temporals, intervals de mostreig i noms
de camps. Mai imprimeix valors personals (noms, correu, coordenades, claus,
números de sèrie). Les dades en brut es desen només al directori privat
(~/.local/share/suunto-local/probe, permisos 0700).

Ús:  python3 -I scripts/probe.py [--max-sml 6]
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("SUUNTO_LOCAL_API", "https://api.sports-tracker.com/apiserver/v1/")
TIMELINE = os.environ.get("SUUNTO_LOCAL_TIMELINE", "https://247.sports-tracker.com/v1/")
USER_AGENT = "com.stt.android.suunto/6008013"  # el mateix que suuntool
MIN_INTERVAL_S = float(os.environ.get("SUUNTO_LOCAL_MIN_INTERVAL", "1.0"))  # respecte pels límits del servidor
WELLNESS_STREAMS = ("sleep", "activity", "recovery", "sleepstages")
EXTENSION_TYPES = [
    "SummaryExtension", "FitnessExtension", "SkiExtension", "IntensityExtension",
    "DiveHeaderExtension", "SwimmingHeaderExtension", "WeatherExtension",
    "JumpRopeExtension",
]
# Camps que els tipus de suuntool conserven a /workouts (la resta es perden).
SUUNTOOL_WORKOUT_FIELDS = {
    "key", "username", "activityId", "startTime", "stopTime", "totalTime",
    "totalDistance", "totalAscent", "totalDescent", "maxSpeed", "polyline",
    "stepCount", "recoveryTime", "energyConsumption", "hrdata", "tss", "tssList",
    "startPosition", "stopPosition", "centerPosition",
}

CONF = Path(os.environ.get("SUUNTO_LOCAL_CONFIG",
                           Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "suunto-local"))
DATA = Path(os.environ.get("SUUNTO_LOCAL_DATA",
                           Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "suunto-local"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib reenvia les capçaleres (incloent STTAuthorization) en redirigir,
    fins i tot a un altre domini: les redireccions es tracten com a error."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"redirect blocked -> {newurl}", headers, fp)


_OPENER = urllib.request.build_opener(_NoRedirect)


class Http:
    def __init__(self, session_key: str):
        self.key = session_key
        self.last = 0.0
        self.calls = 0
        self.bytes = 0

    def request(self, url: str, method: str = "GET", body: bytes | None = None,
                headers: dict | None = None, timeout: float = 300) -> tuple[int, bytes]:
        wait = MIN_INTERVAL_S - (time.monotonic() - self.last)
        if wait > 0:
            time.sleep(wait)
        h = {"User-Agent": USER_AGENT, "Accept-Language": "en",
             "Accept-Encoding": "gzip", "STTAuthorization": self.key}
        h.update(headers or {})
        req = urllib.request.Request(url, data=body, method=method, headers=h)
        self.last = time.monotonic()
        self.calls += 1
        try:
            with _OPENER.open(req, timeout=timeout) as r:
                raw = r.read()
                status = r.status
        except urllib.error.HTTPError as e:
            return e.code, e.read()[:500]
        self.bytes += len(raw)
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        return status, raw


def asko(status: int, raw: bytes):
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    doc = json.loads(raw)
    if doc.get("error"):
        raise RuntimeError(f"asko error {doc['error']}")
    return doc.get("payload"), doc.get("metadata") or {}


def ts_ms(v) -> int | None:
    """Converteix ms/s/ISO a ms."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v if v > 1e11 else v * 1000)
    if isinstance(v, str):
        try:
            return int(datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp() * 1000)
        except ValueError:
            return None
    return None


def iso_day(ms: int | None) -> str | None:
    return None if ms is None else datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


def interval_stats(times_ms: list[int]) -> dict | None:
    t = sorted(set(times_ms))
    if len(t) < 3:
        return None
    d = [(b - a) / 1000 for a, b in zip(t, t[1:])]
    q = statistics.quantiles(d, n=10)
    return {"median_s": round(statistics.median(d), 3), "p10_s": round(q[0], 3),
            "p90_s": round(q[-1], 3), "n": len(t)}


def type_name(v) -> str:
    return {dict: "object", list: "array", str: "string", bool: "bool",
            int: "number", float: "number", type(None): "null"}[type(v)]


def shape(v, depth=0, max_depth=4):
    """Esquema sense valors: només claus, tipus i longituds."""
    if isinstance(v, dict):
        if depth >= max_depth:
            return f"object({len(v)} keys)"
        return {k: shape(x, depth + 1, max_depth) for k, x in v.items()}
    if isinstance(v, list):
        if not v:
            return "array(0)"
        return {"array_len": len(v), "item": shape(v[0], depth + 1, max_depth)}
    return type_name(v)


def field_coverage(objs: list[dict]) -> dict:
    c = Counter()
    types = defaultdict(set)
    for o in objs:
        for k, v in o.items():
            if v is not None:
                c[k] += 1
                types[k].add(type_name(v))
    n = max(len(objs), 1)
    return {k: {"pct": round(100 * c[k] / n, 1), "types": sorted(types[k])} for k in sorted(c)}


# --------------------------------------------------------------------- workouts
def probe_workouts(http: Http, raw_dir: Path) -> tuple[dict, list[dict]]:
    items: list[dict] = []
    since, pages, order = 0, 0, []
    while True:
        p, meta = asko(*http.request(f"{API}workouts?since={since}&limit=100&offset=0"))
        pages += 1
        p = p or []
        items.extend(p)
        order.append([w.get("startTime") for w in p[:2]])
        if len(p) < 100 or not meta.get("until") or meta.get("until") == since or pages > 500:
            break
        since = meta["until"]
    with open(raw_dir / "workouts.ndjson", "w") as f:
        for w in items:
            f.write(json.dumps(w) + "\n")

    keys = {w.get("key") for w in items}
    starts = [w["startTime"] for w in items if w.get("startTime")]
    all_fields = set().union(*(w.keys() for w in items)) if items else set()
    try:
        cnt, _ = asko(*http.request(f"{API}workouts/count?until={int(time.time()*1000)}&sharingFlags=0"))
    except Exception as e:  # noqa: BLE001
        cnt = f"error: {e}"
    years = Counter(datetime.fromtimestamp(s / 1000, timezone.utc).year for s in starts)
    return {
        "count_listed": len(items),
        "unique_keys": len(keys),
        "server_count_endpoint": cnt,
        "pages": pages,
        "first_day": iso_day(min(starts)) if starts else None,
        "last_day": iso_day(max(starts)) if starts else None,
        "per_year": dict(sorted(years.items())),
        "activity_ids": dict(Counter(w.get("activityId") for w in items).most_common()),
        "fields": field_coverage(items),
        "fields_dropped_by_suuntool_types": sorted(all_fields - SUUNTOOL_WORKOUT_FIELDS),
    }, items


def pick_samples(items: list[dict], k: int) -> list[dict]:
    if not items:
        return []
    by_t = sorted(items, key=lambda w: w.get("startTime") or 0)
    chosen = {by_t[-1]["key"]: by_t[-1], by_t[0]["key"]: by_t[0]}
    seen = {by_t[-1].get("activityId"), by_t[0].get("activityId")}
    for w in reversed(by_t):
        if len(chosen) >= k:
            break
        if w.get("activityId") not in seen:
            chosen[w["key"]] = w
            seen.add(w.get("activityId"))
    return list(chosen.values())


def find_sml_samples(doc) -> list:
    for path in (("DeviceLog", "Samples"), ("Data", "Samples"), ("Samples",)):
        cur = doc
        for p in path:
            cur = cur.get(p) if isinstance(cur, dict) else None
        if isinstance(cur, list):
            return cur
    return []


def inner_sample(s: dict) -> dict:
    try:
        return s["Attributes"]["suunto/sml"]["Sample"]
    except (KeyError, TypeError):
        return s


def probe_sml(doc) -> dict:
    samples = find_sml_samples(doc)
    per_field: dict[str, list[int]] = defaultdict(list)
    rr_count = 0
    for s in samples:
        t = ts_ms(s.get("TimeISO8601")) if isinstance(s, dict) else None
        inner = inner_sample(s) if isinstance(s, dict) else {}
        for k, v in inner.items():
            if v is not None and t is not None:
                per_field[k].append(t)
    # Intervals R-R (variabilitat cardíaca) en qualsevol lloc del document
    def walk(o):
        nonlocal rr_count
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("R-R", "RR", "IBI") and isinstance(v, (list, dict)):
                    data = v.get("Data") if isinstance(v, dict) else v
                    if isinstance(data, str):
                        data = data.split()
                    rr_count += len(data) if isinstance(data, list) else 1
                walk(v)
        elif isinstance(o, list):
            for x in o[:50000]:
                walk(x)
    walk(doc)
    sens = {"Latitude", "Longitude", "SerialNumber", "Serial", "Name", "Username"}
    return {
        "top_level": shape(doc, max_depth=2),
        "samples": len(samples),
        "channels": {k: interval_stats(v) or {"n": len(v)} for k, v in sorted(per_field.items())},
        "rr_values_found": rr_count,
        "summary_keys": sorted(k for k in ((doc.get("Summary") or {}) if isinstance(doc, dict) else {}).keys()
                               if k not in sens),
    }


def fit_info(raw: bytes) -> dict:
    ok = len(raw) >= 12 and raw[8:12] == b".FIT"
    return {"bytes": len(raw), "valid_header": ok,
            "protocol": raw[1] if ok else None, "profile": int.from_bytes(raw[2:4], "little") if ok else None}


def probe_workout_details(http: Http, raw_dir: Path, sample: list[dict]) -> list[dict]:
    out = []
    for w in sample:
        k = w["key"]
        d = raw_dir / "workouts" / k
        d.mkdir(parents=True, exist_ok=True)
        r = {"activityId": w.get("activityId"), "start_day": iso_day(w.get("startTime")),
             "duration_s": w.get("totalTime")}
        st, raw = http.request(f"{API}workouts/{k}")
        if st == 200:
            (d / "detail.json").write_bytes(raw)
            det, _ = asko(st, raw)
            r["detail_fields"] = sorted((det or {}).keys())
            r["detail_extra_vs_list"] = sorted(set((det or {}).keys()) - set(w.keys()))
        else:
            r["detail_http"] = st
        st, raw = http.request(f"{API}workout/extensions/{k}", "POST",
                               json.dumps(EXTENSION_TYPES).encode(),
                               {"Content-Type": "application/json;charset=UTF-8"})
        if st == 200:
            (d / "extensions.json").write_bytes(raw)
            ext, _ = asko(st, raw)
            r["extensions"] = shape(ext, max_depth=3)
        else:
            r["extensions_http"] = st
        st, raw = http.request(f"{API}workouts/{k}/sml", timeout=600)
        if st == 200:
            (d / "sml.json").write_bytes(raw)
            r["sml_bytes"] = len(raw)
            r["sml"] = probe_sml(json.loads(raw))
        else:
            r["sml_http"] = st
        st, raw = http.request(f"{API}workout/exportFit/{k}", timeout=600)
        if st == 200:
            (d / "workout.fit").write_bytes(raw)
            r["fit"] = fit_info(raw)
        else:
            r["fit_http"] = st
        out.append(r)
    return out


# --------------------------------------------------------------------- wellness
def entry_time(e: dict) -> int | None:
    for k in ("timestamp", "time", "startTime", "localTimestamp"):
        if k in e:
            return ts_ms(e[k])
    return None


def probe_wellness(http: Http, raw_dir: Path) -> dict:
    res = {}
    for s in WELLNESS_STREAMS:
        st, raw = http.request(f"{TIMELINE}{s}/export?since=0", timeout=900)
        if st != 200:
            res[s] = {"http": st}
            continue
        (raw_dir / f"wellness-{s}.ndjson").write_bytes(raw)
        entries = [json.loads(l) for l in raw.splitlines() if l.strip()]
        times = [t for t in (entry_time(e) for e in entries) if t]
        inner = [e.get("entryData") for e in entries if isinstance(e.get("entryData"), dict)]
        years = Counter(datetime.fromtimestamp(t / 1000, timezone.utc).year for t in times)
        res[s] = {
            "bytes": len(raw), "entries": len(entries),
            "first_day": iso_day(min(times)) if times else None,
            "last_day": iso_day(max(times)) if times else None,
            "per_year": dict(sorted(years.items())),
            "interval": interval_stats(times),
            "envelope_fields": field_coverage(entries),
            "entryData_fields": field_coverage(inner),
            "entryData_shape_example": shape(inner[-1], max_depth=3) if inner else None,
        }
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-sml", type=int, default=6, help="workouts amb SML/FIT a analitzar")
    args = ap.parse_args()

    sess_file = Path(os.environ.get("SUUNTOOL_SESSION_FILE", CONF / "session.json"))
    if not sess_file.exists():
        print(f"No hi ha sessió a {sess_file}. Executa ./scripts/login.sh", file=sys.stderr)
        return 4
    mode = sess_file.stat().st_mode & 0o777
    sess = json.loads(sess_file.read_text())
    http = Http(sess["sessionkey"])

    os.umask(0o077)
    raw_dir = DATA / "probe"
    raw_dir.mkdir(parents=True, exist_ok=True)
    DATA.chmod(0o700)

    report: dict = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "session_file_mode": oct(mode)}
    st, raw = http.request(f"{API}user")
    report["auth_ok"] = st == 200
    if st != 200:
        print(json.dumps(report, indent=2))
        return 4
    t0 = time.monotonic()
    report["workouts"], items = probe_workouts(http, raw_dir)
    report["workout_samples"] = probe_workout_details(http, raw_dir, pick_samples(items, args.max_sml))
    report["wellness"] = probe_wellness(http, raw_dir)
    report["http"] = {"calls": http.calls, "bytes_on_wire": http.bytes,
                      "elapsed_s": round(time.monotonic() - t0, 1)}

    out = DATA / "probe-report.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"\nInforme desat a {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
