"""Línia d'ordres: suunto-local {sync,status,reparse,dashboard,install-systemd}."""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import db
from .config import load_config

EXIT_AUTH = 4


def cmd_sync(args) -> int:
    from .sync import SyncLocked, run

    cfg = load_config()
    try:
        status, stats = run(cfg, max_downloads=None if args.all else args.max_downloads,
                            workouts=not args.wellness_only, wellness=not args.workouts_only,
                            full_wellness=args.full_wellness)
    except SyncLocked as e:
        print(e, file=sys.stderr)
        return 0
    print(json.dumps({"status": status, **stats.__dict__}, indent=2, ensure_ascii=False))
    if status == "auth_expired":
        print("La sessió ha caducat: executa ./scripts/login.sh", file=sys.stderr)
        return EXIT_AUTH
    return 1 if status == "error" else 0


def cmd_status(args) -> int:
    cfg = load_config()
    out: dict = {"db": str(cfg.db_path), "session_file": str(cfg.session_file),
                 "session_present": cfg.session_file.exists()}
    if cfg.session_file.exists():
        try:
            saved = json.loads(cfg.session_file.read_text()).get("saved_at")
            out["session_saved_at"] = saved
            if saved:
                age = datetime.now(timezone.utc) - datetime.fromisoformat(saved.replace("Z", "+00:00"))
                out["session_age_days"] = round(age.total_seconds() / 86400, 1)
        except (ValueError, OSError):
            pass
    if cfg.db_path.exists():
        con = db.connect_readonly(cfg.db_path)
        q = lambda s: con.execute(s).fetchone()[0]  # noqa: E731
        out["workouts"] = q("SELECT COUNT(*) FROM workouts WHERE deleted=0")
        out["workouts_with_samples"] = q("SELECT COUNT(*) FROM workouts WHERE deleted=0 AND sml_status='ok'")
        out["workouts_without_samples"] = q("SELECT COUNT(*) FROM workouts WHERE deleted=0 AND sml_status='none'")
        out["workouts_pending_or_failed"] = q(
            "SELECT COUNT(*) FROM workouts WHERE deleted=0 AND (sml_status IS NULL OR sml_status NOT IN ('ok','none') "
            "OR fit_status IS NULL OR fit_status NOT IN ('ok','none'))")
        out["workouts_deleted_remote"] = q("SELECT COUNT(*) FROM workouts WHERE deleted=1")
        for t in ("activity", "recovery", "sleep"):
            out[f"wellness_{t}"] = q(f"SELECT COUNT(*) FROM wellness_{t}")
        last = con.execute("SELECT started_utc, finished_utc, status, message FROM sync_runs "
                           "ORDER BY id DESC LIMIT 1").fetchone()
        out["last_sync"] = dict(last) if last else None
        con.close()
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_reparse(args) -> int:
    from .sync import reparse

    print(f"{reparse(load_config())} entrenaments reprocessats")
    return 0


def cmd_analyze(args) -> int:
    from .sync import recompute_best_efforts

    print(f"{recompute_best_efforts(load_config())} entrenaments analitzats")
    return 0


def cmd_dashboard(args) -> int:
    app = Path(__file__).parent / "dashboard" / "app.py"
    cmd = [sys.executable, "-m", "streamlit", "run", str(app),
           "--server.address", args.address, "--server.port", str(args.port),
           "--server.headless", "true", "--browser.gatherUsageStats", "false",
           "--global.developmentMode", "false", "--client.toolbarMode", "minimal"]
    os.execv(sys.executable, cmd)
    return 0  # pragma: no cover


SYNC_SERVICE = """\
[Unit]
Description=suunto-local: sincronització amb el núvol de Suunto
Documentation=file://{repo}/README.md

[Service]
Type=oneshot
ExecStart={exe} sync --max-downloads {max_downloads}
# 4 = sessió caducada: ja s'ha notificat; no és una fallada del servei.
SuccessExitStatus=4
TimeoutStartSec=3h
Nice=10
IOSchedulingClass=idle
UMask=0077
NoNewPrivileges=yes
"""

SYNC_TIMER = """\
[Unit]
Description=suunto-local: sincronització periòdica

[Timer]
OnCalendar={calendar}
OnBootSec=10min
RandomizedDelaySec=15min
Persistent=true

[Install]
WantedBy=timers.target
"""

DASH_SERVICE = """\
[Unit]
Description=suunto-local: tauler Streamlit (només 127.0.0.1)

[Service]
ExecStart={exe} dashboard --port {port}
Restart=on-failure
UMask=0077
NoNewPrivileges=yes

[Install]
WantedBy=default.target
"""


def cmd_install_systemd(args) -> int:
    exe = shutil.which("suunto-local") or str(Path(sys.executable).parent / "suunto-local")
    if not Path(exe).exists():
        print(f"no trobo l'executable suunto-local ({exe})", file=sys.stderr)
        return 1
    repo = Path(__file__).resolve().parents[2]
    unit_dir = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"
    units = {
        "suunto-local-sync.service": SYNC_SERVICE.format(exe=exe, repo=repo, max_downloads=args.max_downloads),
        "suunto-local-sync.timer": SYNC_TIMER.format(calendar=args.calendar),
        "suunto-local-dashboard.service": DASH_SERVICE.format(exe=exe, port=args.port),
    }
    if args.print:
        for name, text in units.items():
            print(f"# --- {name}\n{text}")
        return 0
    unit_dir.mkdir(parents=True, exist_ok=True)
    for name, text in units.items():
        (unit_dir / name).write_text(text)
        print(f"escrit {unit_dir / name}")
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    enable = ["suunto-local-sync.timer"] + (["suunto-local-dashboard.service"] if args.dashboard else [])
    subprocess.run(["systemctl", "--user", "enable", "--now", *enable], check=True)
    print("activat:", ", ".join(enable))
    print("Perquè funcioni amb la sessió tancada: loginctl enable-linger $USER")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="suunto-local", description=__doc__)
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("sync", help="sincronitza amb el núvol de Suunto")
    p.add_argument("--max-downloads", type=int, default=25,
                   help="màxim d'entrenaments (SML+FIT) a baixar per execució (defecte 25)")
    p.add_argument("--all", action="store_true", help="sense límit (còpia inicial completa)")
    p.add_argument("--workouts-only", action="store_true")
    p.add_argument("--wellness-only", action="store_true")
    p.add_argument("--full-wellness", action="store_true", help="torna a baixar tot l'historial 24/7")
    p.set_defaults(func=cmd_sync)

    sub.add_parser("status", help="estat de la còpia local").set_defaults(func=cmd_status)
    sub.add_parser("reparse", help="regenera les mostres des dels SML desats").set_defaults(func=cmd_reparse)
    sub.add_parser("analyze", help="recalcula les millors marques").set_defaults(func=cmd_analyze)

    p = sub.add_parser("dashboard", help="obre el tauler Streamlit")
    p.add_argument("--port", type=int, default=8501)
    p.add_argument("--address", default="127.0.0.1")
    p.set_defaults(func=cmd_dashboard)

    p = sub.add_parser("install-systemd", help="instal·la temporitzadors systemd d'usuari")
    p.add_argument("--calendar", default="*-*-* 00/3:00:00", help="OnCalendar (defecte: cada 3 h)")
    p.add_argument("--max-downloads", type=int, default=50)
    p.add_argument("--dashboard", action="store_true", help="activa també el tauler com a servei")
    p.add_argument("--port", type=int, default=8501)
    p.add_argument("--print", action="store_true", help="només mostra les unitats")
    p.set_defaults(func=cmd_install_systemd)

    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
