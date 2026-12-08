"""Sincronització completa contra un servidor HTTP simulat (dades sintètiques)."""
import gzip
import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from mhounto import sync
from mhounto.config import load_config

N_WORKOUTS = 230


class FakeSuunto:
    def __init__(self):
        self.workouts = [{"key": f"k{i:03d}", "activityId": i % 3, "startTime": 1_700_000_000_000 + i * 86_400_000,
                          "totalTime": 3600, "lastModified": 1, "hrdata": {"workoutAvgHR": 120}}
                         for i in range(N_WORKOUTS)]
        self.requests = []
        self.auth_ok = True
        self.redirect_sml = False


def make_handler(fake: FakeSuunto):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body: bytes, status=200, headers=None):
            self.send_response(status)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):  # el client no ha d'enviar mai escriptures
            fake.requests.append(("POST", self.path))
            self._send(b"", 405)

        def do_GET(self):
            p = self.path
            fake.requests.append(("GET", p, self.headers.get("STTAuthorization")))
            if not fake.auth_ok:
                return self._send(b"", 401)
            if p == "/api/user":
                return self._send(json.dumps({"payload": {}}).encode())
            if p.startswith("/api/workouts/count"):
                return self._send(json.dumps({"payload": {"count": 1, "totalCount": len(fake.workouts)}}).encode())
            if p.startswith("/api/workouts?"):
                q = dict(x.split("=") for x in p.split("?")[1].split("&"))
                newest = sorted(fake.workouts, key=lambda w: -w["startTime"])
                off, lim = int(q["offset"]), int(q["limit"])
                page = newest[off:off + lim]
                # metadata.until NO és un cursor: és l'hora del servidor
                return self._send(json.dumps({"payload": page, "metadata": {"until": "9999999999999"}}).encode())
            if p.endswith("/sml"):
                if p == "/api/workouts/k007/sml":  # entrenament afegit manualment
                    return self._send(b"", 404)
                if fake.redirect_sml:
                    return self._send(b"", 302, {"Location": "http://evil.invalid/steal"})
                doc = {"Data": {"Samples": [
                    {"TimeISO8601": f"2024-01-01T10:00:{s:02d}Z",
                     "Attributes": {"suunto/sml": {"Sample": {"HR": 2.0, "Altitude": 100.0 + s}}}}
                    for s in range(30)]}}
                return self._send(gzip.compress(json.dumps(doc).encode()), headers={"Content-Encoding": "gzip"})
            if "/exportFit/" in p:
                return self._send(b"\x0e\x20\x00\x00\x00\x00\x00\x00.FIT" + b"\0" * 8)
            if p.startswith("/tl/"):
                stream = p.split("/")[2]
                if stream == "sleepstages":
                    return self._send(b"", 204)
                since = int(p.split("since=")[1])
                lines = []
                for h in range(24):
                    ts = f"2024-01-02T{h:02d}:00:00+01:00"
                    ms = 1704150000000 + h * 3_600_000
                    if ms >= since:
                        lines.append(json.dumps({"timestamp": ts, "entryData": {
                            "hr": 1.0, "stepCount": 10, "energyConsumption": 4186.8,
                            "balance": 0.5, "stressState": 1, "duration": 3600, "deepSleepDuration": 600,
                            "hrAvg": 1.0, "hrMin": 0.9, "quality": 0.8}}))
                # el servei 247 envia gzip sense capçalera
                return self._send(gzip.compress("\n".join(lines).encode()))
            self._send(b"", 404)
    return H


@pytest.fixture
def env(tmp_path, monkeypatch):
    fake = FakeSuunto()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(fake))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    conf = tmp_path / "conf"
    conf.mkdir()
    (conf / "session.json").write_text(json.dumps({"sessionkey": "SKTEST"}))
    (conf / "session.json").chmod(0o600)
    monkeypatch.setenv("MHOUNTO_CONFIG", str(conf))
    monkeypatch.setenv("MHOUNTO_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("MHOUNTO_API", base + "/api/")
    monkeypatch.setenv("MHOUNTO_TIMELINE", base + "/tl/")
    monkeypatch.setenv("MHOUNTO_MIN_INTERVAL", "0")
    monkeypatch.delenv("SUUNTOOL_SESSION_FILE", raising=False)
    monkeypatch.setattr(sync, "_notify", lambda *a: None)
    yield fake, load_config()
    srv.shutdown()


def test_full_then_incremental(env):
    fake, cfg = env
    status, st = sync.run(cfg, max_downloads=10)
    assert status == "partial"  # queden SML pendents
    assert st.workouts_listed == N_WORKOUTS and st.workouts_new == N_WORKOUTS
    assert st.details_downloaded == 10
    assert all(r[0] == "GET" for r in fake.requests), "el client ha d'enviar només GET"
    assert all(r[2] == "SKTEST" for r in fake.requests)

    con = sqlite3.connect(cfg.db_path)
    assert con.execute("SELECT COUNT(*) FROM workouts").fetchone()[0] == N_WORKOUTS
    newest = con.execute("SELECT key FROM workouts ORDER BY start_ms DESC LIMIT 1").fetchone()[0]
    assert con.execute("SELECT sml_status FROM workouts WHERE key=?", (newest,)).fetchone()[0] == "ok"
    assert con.execute("SELECT COUNT(*), MAX(hr) FROM workout_samples WHERE key=?", (newest,)).fetchone() == (30, 120.0)
    assert (cfg.workout_dir(newest) / "sml.json.gz").exists()
    assert (cfg.workout_dir(newest) / "workout.fit").stat().st_mode & 0o077 == 0
    assert con.execute("SELECT COUNT(*) FROM wellness_activity").fetchone()[0] == 24
    assert abs(con.execute("SELECT energy_kcal FROM wellness_activity LIMIT 1").fetchone()[0] - 1.0) < 1e-9

    # Segona passada: esborrat remot + modificació + baixades restants
    fake.workouts.pop(0)
    fake.workouts[5]["lastModified"] = 2
    status, st = sync.run(cfg, max_downloads=None)
    assert status == "ok"
    assert st.workouts_deleted == 1 and st.workouts_changed == 1 and st.workouts_new == 0
    assert st.wellness["activity"]["new"] == 0  # incremental: res de nou
    since_reqs = [r[1] for r in fake.requests if r[1].startswith("/tl/activity")]
    assert since_reqs[-1] != "/tl/activity/export?since=0"
    assert con.execute("SELECT COUNT(*) FROM workouts WHERE deleted=1").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM workouts WHERE deleted=0 AND sml_status='ok'").fetchone()[0] == N_WORKOUTS - 2
    assert con.execute("SELECT sml_status FROM workouts WHERE key='k007'").fetchone()[0] == "none"
    status, st = sync.run(cfg, max_downloads=None, wellness=False)
    assert status == "ok" and st.details_downloaded == 0  # no es reintenta


def test_auth_expired(env):
    fake, cfg = env
    fake.auth_ok = False
    status, _ = sync.run(cfg)
    assert status == "auth_expired"


def test_redirect_is_not_followed(env):
    fake, cfg = env
    fake.redirect_sml = True
    status, _ = sync.run(cfg, max_downloads=1, wellness=False)
    assert status == "partial"
    con = sqlite3.connect(cfg.db_path)
    assert con.execute("SELECT sml_status FROM workouts WHERE sml_status IS NOT NULL").fetchone()[0].startswith("error")


def test_world_readable_session_is_rejected(env):
    fake, cfg = env
    cfg.session_file.chmod(0o644)
    status, _ = sync.run(cfg)
    assert status == "error"
    assert not fake.requests


def test_legacy_dirs_are_migrated(tmp_path, monkeypatch):
    for var in ("MHOUNTO_CONFIG", "MHOUNTO_DATA"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    (tmp_path / "cfg" / "suunto-local").mkdir(parents=True)
    (tmp_path / "cfg" / "suunto-local" / "session.json").write_text("{}")
    (tmp_path / "data" / "suunto-local").mkdir(parents=True)
    cfg = load_config()
    assert cfg.config_dir == tmp_path / "cfg" / "mhounto" and (cfg.config_dir / "session.json").exists()
    assert cfg.data_dir.exists() and not (tmp_path / "data" / "suunto-local").exists()
