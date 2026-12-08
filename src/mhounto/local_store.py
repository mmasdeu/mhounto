"""Dades locals de l'usuari: notes, etiquetes, material, anotacions de dies i preferències.

Tot es desa només a la base de dades local; res d'aquest mòdul s'envia mai a Suunto.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import db

DAY_KINDS = ["Malaltia", "Lesió", "Viatge", "Descans", "Altres"]
GEAR_KINDS = ["Sabatilles", "Bicicleta", "Esquís", "Altres"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class LocalStore:
    def __init__(self, path: Path):
        self.path = path

    def _con(self):
        return db.connect(self.path)

    # ------------------------------------------------------------ preferències
    def get_setting(self, key: str, default=None):
        con = self._con()
        try:
            r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return json.loads(r[0]) if r else default
        finally:
            con.close()

    def set_setting(self, key: str, value) -> None:
        con = self._con()
        with con:
            con.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, json.dumps(value)))
        con.close()

    # ------------------------------------------------------------ notes
    def get_note(self, key: str) -> dict:
        con = self._con()
        try:
            r = con.execute("SELECT note, tags, exclude_records FROM workout_notes WHERE key=?", (key,)).fetchone()
            if not r:
                return {"note": "", "tags": [], "exclude_records": False}
            return {"note": r[0] or "", "tags": json.loads(r[1] or "[]"), "exclude_records": bool(r[2])}
        finally:
            con.close()

    def save_note(self, key: str, note: str, tags: list[str], exclude_records: bool) -> None:
        con = self._con()
        with con:
            con.execute("INSERT OR REPLACE INTO workout_notes (key, note, tags, exclude_records, updated_utc) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (key, note.strip(), json.dumps(sorted({t.strip() for t in tags if t.strip()})),
                         int(exclude_records), _now()))
        con.close()

    def all_tags(self) -> list[str]:
        con = self._con()
        try:
            tags = set()
            for (t,) in con.execute("SELECT tags FROM workout_notes WHERE tags IS NOT NULL"):
                tags.update(json.loads(t))
            return sorted(tags)
        finally:
            con.close()

    def notes_frame(self) -> pd.DataFrame:
        con = self._con()
        try:
            df = pd.read_sql_query("SELECT key, note, tags, exclude_records FROM workout_notes", con)
        finally:
            con.close()
        df["tags"] = df["tags"].map(lambda t: json.loads(t) if t else [])
        return df

    def excluded_from_records(self) -> set[str]:
        con = self._con()
        try:
            return {k for (k,) in con.execute("SELECT key FROM workout_notes WHERE exclude_records=1")}
        finally:
            con.close()

    # ------------------------------------------------------------ material
    def gear(self) -> pd.DataFrame:
        con = self._con()
        try:
            df = pd.read_sql_query("SELECT * FROM gear ORDER BY retired_day IS NOT NULL, name", con)
        finally:
            con.close()
        df["families"] = df["families"].map(lambda f: json.loads(f) if f else [])
        return df

    def add_gear(self, name: str, kind: str, families: list[str], since_day: str | None, start_km: float) -> None:
        con = self._con()
        with con:
            con.execute("INSERT INTO gear (name, kind, families, since_day, start_km) VALUES (?, ?, ?, ?, ?)",
                        (name.strip(), kind, json.dumps(families), since_day, float(start_km or 0)))
        con.close()

    def retire_gear(self, gear_id: int, day: str | None) -> None:
        con = self._con()
        with con:
            con.execute("UPDATE gear SET retired_day=? WHERE id=?", (day, gear_id))
        con.close()

    def delete_gear(self, gear_id: int) -> None:
        con = self._con()
        with con:
            con.execute("DELETE FROM gear WHERE id=?", (gear_id,))
        con.close()

    def workout_gear(self, key: str) -> list[int]:
        con = self._con()
        try:
            return [g for (g,) in con.execute("SELECT gear_id FROM workout_gear WHERE key=?", (key,))]
        finally:
            con.close()

    def set_workout_gear(self, key: str, gear_ids: list[int]) -> None:
        con = self._con()
        with con:
            con.execute("DELETE FROM workout_gear WHERE key=?", (key,))
            con.executemany("INSERT INTO workout_gear (key, gear_id) VALUES (?, ?)", [(key, g) for g in gear_ids])
        con.close()

    def gear_assignments(self, workouts: pd.DataFrame) -> pd.DataFrame:
        """(key, gear_id) efectius: assignació explícita o, si no n'hi ha, per família i dates del material."""
        g = self.gear()
        con = self._con()
        try:
            explicit = pd.read_sql_query("SELECT key, gear_id FROM workout_gear", con)
        finally:
            con.close()
        rows = [explicit]
        rest = workouts[~workouts["key"].isin(explicit["key"])]
        for r in g.itertuples():
            if not r.families:
                continue
            m = rest["familia"].isin(r.families)
            if pd.notna(r.since_day) and r.since_day:
                m &= rest["start"] >= pd.Timestamp(r.since_day)
            if pd.notna(r.retired_day) and r.retired_day:
                m &= rest["start"] < pd.Timestamp(r.retired_day) + pd.Timedelta(days=1)
            rows.append(pd.DataFrame({"key": rest.loc[m, "key"], "gear_id": r.id}))
        return pd.concat(rows, ignore_index=True).drop_duplicates()

    # ------------------------------------------------------------ anotacions de dies
    def day_notes(self) -> pd.DataFrame:
        con = self._con()
        try:
            return pd.read_sql_query("SELECT * FROM day_notes ORDER BY day_from DESC", con)
        finally:
            con.close()

    def add_day_note(self, day_from: str, day_to: str, kind: str, note: str) -> None:
        if day_to < day_from:
            day_from, day_to = day_to, day_from
        con = self._con()
        with con:
            con.execute("INSERT INTO day_notes (day_from, day_to, kind, note) VALUES (?, ?, ?, ?)",
                        (day_from, day_to, kind, note.strip()))
        con.close()

    def delete_day_note(self, note_id: int) -> None:
        con = self._con()
        with con:
            con.execute("DELETE FROM day_notes WHERE id=?", (note_id,))
        con.close()
