"""Rutes i paràmetres. Tot és privat a l'usuari (directoris 0700, fitxers 0600)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _xdg(var: str, default: str) -> Path:
    v = os.environ.get(var)
    return Path(v) if v else Path.home() / default


@dataclass(frozen=True)
class Config:
    config_dir: Path
    data_dir: Path
    api_base: str = "https://api.sports-tracker.com/apiserver/v1/"
    timeline_base: str = "https://247.sports-tracker.com/v1/"
    # El servidor de Suunto té quotes conservadores: com a mínim 1 s entre peticions.
    min_interval_s: float = 1.0

    @property
    def session_file(self) -> Path:
        return Path(os.environ.get("SUUNTOOL_SESSION_FILE", self.config_dir / "session.json"))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "suunto.sqlite"

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    def workout_dir(self, key: str) -> Path:
        # Les claus de Suunto són alfanumèriques; ho validem igualment per evitar
        # qualsevol escapada de ruta.
        if not key or not key.replace("_", "").replace("-", "").isalnum():
            raise ValueError(f"clau d'entrenament no vàlida: {key!r}")
        return self.raw_dir / "workouts" / key

    def ensure_dirs(self) -> None:
        os.umask(0o077)
        for d in (self.data_dir, self.raw_dir, self.raw_dir / "workouts", self.raw_dir / "wellness"):
            d.mkdir(parents=True, exist_ok=True)
            d.chmod(0o700)


LEGACY_NAME = "suunto-local"  # nom anterior de l'aplicació


def _migrate_legacy(new: Path) -> None:
    """Si existeix el directori amb el nom antic i no el nou, el mou (una sola vegada)."""
    old = new.with_name(LEGACY_NAME)
    if not new.exists() and old.is_dir():
        old.rename(new)


def load_config() -> Config:
    config_dir = Path(os.environ.get("MHOUNTO_CONFIG", _xdg("XDG_CONFIG_HOME", ".config") / "mhounto"))
    data_dir = Path(os.environ.get("MHOUNTO_DATA", _xdg("XDG_DATA_HOME", ".local/share") / "mhounto"))
    if "MHOUNTO_CONFIG" not in os.environ:
        _migrate_legacy(config_dir)
    if "MHOUNTO_DATA" not in os.environ:
        _migrate_legacy(data_dir)
    kw = {}
    if os.environ.get("MHOUNTO_API"):
        kw["api_base"] = os.environ["MHOUNTO_API"]
    if os.environ.get("MHOUNTO_TIMELINE"):
        kw["timeline_base"] = os.environ["MHOUNTO_TIMELINE"]
    if os.environ.get("MHOUNTO_MIN_INTERVAL"):
        kw["min_interval_s"] = float(os.environ["MHOUNTO_MIN_INTERVAL"])
    return Config(config_dir=config_dir, data_dir=data_dir, **kw)
