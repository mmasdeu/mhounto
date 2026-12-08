"""Client de NOMÉS LECTURA per a l'API de Suunto/Sports-Tracker.

El login (que necessita la signatura de l'app) el fa `suuntool`; aquí només
llegim amb la `sessionkey` que aquest desa. Decisions de seguretat:

* Només s'admet el mètode GET: aquest client no pot modificar el compte.
* Les redireccions es bloquegen: urllib reenviaria `STTAuthorization` a
  qualsevol domini de destinació.
* Ritme mínim entre peticions i reintents amb espera exponencial per a 429/5xx.
"""
from __future__ import annotations

import gzip
import json
import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .config import Config

log = logging.getLogger(__name__)

USER_AGENT = "com.stt.android.suunto/6008013"  # el mateix que suuntool
PAGE_SIZE = 100


class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class AuthExpired(ApiError):
    """Sessió absent o caducada: cal `scripts/login.sh`."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        raise urllib.error.HTTPError(req.full_url, code, "redirecció bloquejada", headers, fp)


@dataclass
class Session:
    session_key: str

    @classmethod
    def load(cls, path: Path) -> "Session":
        if not path.exists():
            raise AuthExpired(f"no hi ha sessió a {path}")
        mode = path.stat().st_mode & 0o077
        if mode:
            raise ApiError(f"{path} és accessible per altres usuaris (mode {oct(path.stat().st_mode & 0o777)}); "
                           f"executa: chmod 600 {path}")
        data = json.loads(path.read_text())
        key = data.get("sessionkey")
        if not key:
            raise AuthExpired(f"{path} no conté cap sessionkey")
        return cls(key)


class SuuntoClient:
    def __init__(self, cfg: Config, session: Session, retries: int = 4):
        self.cfg = cfg
        self._key = session.session_key
        self._opener = urllib.request.build_opener(_NoRedirect)
        self._last = 0.0
        self.retries = retries
        self.calls = 0
        self.bytes = 0

    # ------------------------------------------------------------- transport
    def _get(self, url: str, timeout: float = 300) -> bytes:
        attempt = 0
        while True:
            wait = self.cfg.min_interval_s - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            req = urllib.request.Request(url, method="GET", headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "en",
                "Accept-Encoding": "gzip",
                "STTAuthorization": self._key,
            })
            self._last = time.monotonic()
            self.calls += 1
            try:
                with self._opener.open(req, timeout=timeout) as r:
                    status = r.status
                    body = r.read()
            except urllib.error.HTTPError as e:
                status, body = e.code, e.read()[:300]
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                status, body = None, str(e).encode()

            if status is not None and 200 <= status < 300:
                self.bytes += len(body)
                # El servei 247 comprimeix amb gzip sense declarar-ho.
                return gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body
            if status == 401:
                raise AuthExpired("sessió rebutjada (401)", 401)
            if status in (403, 404):
                raise ApiError(f"HTTP {status} a {self._redact(url)}", status)
            if status is not None and 300 <= status < 400:
                raise ApiError(f"redirecció inesperada ({status})", status)
            attempt += 1
            if attempt > self.retries:
                raise ApiError(f"HTTP {status} a {self._redact(url)}: {body[:120]!r}", status)
            backoff = min(300, 5 * 2 ** attempt)
            log.warning("HTTP %s, reintent %d/%d en %ds", status, attempt, self.retries, backoff)
            time.sleep(backoff)

    @staticmethod
    def _redact(url: str) -> str:
        return url.split("?")[0]

    def _asko(self, path: str):
        doc = json.loads(self._get(self.cfg.api_base + path))
        if doc.get("error"):
            raise ApiError(f"error de l'API: {doc['error']}")
        return doc.get("payload"), doc.get("metadata") or {}

    # ------------------------------------------------------------ endpoints
    def check_auth(self) -> None:
        self._asko("user")

    def workout_count(self) -> int | None:
        payload, _ = self._asko(f"workouts/count?until={int(time.time() * 1000)}&sharingFlags=0")
        if isinstance(payload, dict):
            return payload.get("totalCount") or payload.get("count")
        return None

    def iter_workouts(self):
        """Tots els entrenaments, del més nou al més antic.

        `metadata.until` NO és un cursor (és l'hora del servidor): es pagina amb
        `offset`, que és el que fa l'app.
        """
        offset = 0
        while True:
            page, _ = self._asko(f"workouts?since=0&limit={PAGE_SIZE}&offset={offset}")
            page = page or []
            yield from page
            if len(page) < PAGE_SIZE:
                return
            offset += PAGE_SIZE

    def workout_sml(self, key: str) -> bytes:
        return self._get(f"{self.cfg.api_base}workouts/{key}/sml", timeout=900)

    def workout_fit(self, key: str) -> bytes:
        return self._get(f"{self.cfg.api_base}workout/exportFit/{key}", timeout=900)

    def wellness(self, stream: str, since_ms: int = 0) -> list[dict]:
        if stream not in ("sleep", "activity", "recovery", "sleepstages"):
            raise ValueError(stream)
        body = self._get(f"{self.cfg.timeline_base}{stream}/export?since={since_ms}", timeout=900)
        return [json.loads(line) for line in body.splitlines() if line.strip()]
