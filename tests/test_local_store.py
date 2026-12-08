"""Dades locals de l'usuari (base de dades temporal; mai la real)."""
import pandas as pd

from mhounto.local_store import LocalStore


def test_notes_gear_day_notes_and_settings(tmp_path):
    st = LocalStore(tmp_path / "t.sqlite")
    st.save_note("k1", "  bones cames ", ["tirada llarga", "tirada llarga", " "], True)
    assert st.get_note("k1") == {"note": "bones cames", "tags": ["tirada llarga"], "exclude_records": True}
    assert st.excluded_from_records() == {"k1"} and st.all_tags() == ["tirada llarga"]

    st.add_gear("Trail A", "Sabatilles", ["Córrer"], "2024-01-01", 50)
    st.add_gear("Bici", "Bicicleta", ["Bicicleta"], None, 0)
    g = st.gear().set_index("name")
    W = pd.DataFrame({"key": ["k1", "k2", "k3", "k4"], "familia": ["Córrer", "Córrer", "Bicicleta", "Córrer"],
                      "start": pd.to_datetime(["2024-02-01", "2023-06-01", "2024-03-01", "2024-04-01"])})
    st.set_workout_gear("k4", [int(g.loc["Bici", "id"])])  # assignació explícita mana
    a = st.gear_assignments(W)
    assert set(a[a["gear_id"] == g.loc["Trail A", "id"]]["key"]) == {"k1"}  # k2 és anterior; k4 explícita
    assert set(a[a["gear_id"] == g.loc["Bici", "id"]]["key"]) == {"k3", "k4"}
    st.retire_gear(int(g.loc["Trail A", "id"]), "2024-01-15")
    a2 = st.gear_assignments(W)
    assert "k1" not in set(a2[a2["gear_id"] == g.loc["Trail A", "id"]]["key"])  # retirat abans de k1

    st.add_day_note("2024-05-03", "2024-05-01", "Malaltia", "grip")
    dn = st.day_notes().iloc[0]
    assert (dn["day_from"], dn["day_to"], dn["kind"]) == ("2024-05-01", "2024-05-03", "Malaltia")

    assert st.get_setting("hr_zones") is None
    st.set_setting("hr_zones", [120, 140, 155, 170])
    assert st.get_setting("hr_zones") == [120, 140, 155, 170]
