import math

from mhounto import parse


def _sample(t, **inner):
    return {"TimeISO8601": t, "Source": "suunto-0000", "Attributes": {"suunto/sml": {"Sample": inner}}}


def test_parse_sml_units_and_merge_per_second():
    doc = {"Data": {"Samples": [
        _sample("2024-01-01T10:00:00.100Z", HR=2.0, Temperature=293.15, AbsPressure=100000.0),
        _sample("2024-01-01T10:00:00.700Z", Latitude=math.radians(41.5), Longitude=math.radians(2.1)),
        _sample("2024-01-01T10:00:01.000Z", HR=2.5, Cadence=1.5,
                Events=[{"ArrayBegin": None, "Lap": {"Type": "Manual"}}]),
        _sample("bad-date", HR=1.0),
    ]}}
    rows, events = parse.parse_sml(doc)
    assert [r["t"] for r in rows] == [1704103200, 1704103201]
    r0, r1 = rows
    assert r0["hr"] == 120 and abs(r0["temperature"] - 20.0) < 1e-9 and r0["pressure"] == 1000.0
    assert abs(r0["lat"] - 41.5) < 1e-9 and abs(r0["lon"] - 2.1) < 1e-9
    assert r1["hr"] == 150 and r1["cadence"] == 90 and r1["lat"] is None
    assert len(events) == 1 and events[0]["kind"] == "Lap"


def test_wellness_sleep_dedup_and_units():
    e = {"timestamp": "2024-03-01T23:10:00+01:00",
         "entryData": {"duration": 25200, "deepSleepDuration": 3600, "hrAvg": 1.0, "hrMin": 0.8, "quality": 0.7}}
    rows = parse.wellness_rows("sleep", [e, dict(e)])
    assert len(rows) == 1
    r = rows[0]
    assert r["hr_avg"] == 60 and abs(r["hr_min"] - 48) < 1e-9 and r["local_ts"].endswith("+01:00")


def test_wellness_activity_energy_joules_to_kcal():
    rows = parse.wellness_rows("activity", [
        {"timestamp": "2024-03-01T10:00:00+01:00", "entryData": {"hr": 1.5, "stepCount": 100,
                                                                 "energyConsumption": 41868.0}}])
    assert rows[0]["hr"] == 90 and abs(rows[0]["energy_kcal"] - 10) < 1e-9


def test_workout_row_prefers_workout_max_hr_and_reads_extensions():
    w = {"key": "k1", "startTime": 1, "activityId": 1, "lastModified": 5,
         "hrdata": {"workoutAvgHR": 140, "workoutMaxHR": 170, "max": 190},
         "extensions": [{"type": "SummaryExtension", "pte": 3.2, "peakEpoc": 80, "feeling": 3},
                        {"type": "FitnessExtension", "vo2Max": 50.0}]}
    r = parse.workout_row(w)
    assert r["max_hr"] == 170 and r["avg_hr"] == 140
    assert r["pte"] == 3.2 and r["vo2max"] == 50.0 and r["feeling"] == 3


def test_best_efforts_sliding_window():
    from mhounto.analytics import best_efforts
    # 0-1000 m en 300 s, després 1000-2000 m en 200 s (més ràpid)
    t = list(range(0, 501))
    d = [i * (1000 / 300) if i <= 300 else 1000 + (i - 300) * 5 for i in t]
    be = {b["distance_m"]: b for b in best_efforts(t, d, targets=[1000, 5000])}
    assert 5000 not in be
    assert abs(be[1000]["time_s"] - 200) <= 1 and be[1000]["t_start"] >= 299


def test_training_load_converges():
    import pandas as pd
    from mhounto.analytics import training_load
    idx = pd.date_range("2024-01-01", periods=200, freq="D")
    tl = training_load(pd.Series(100.0, index=idx))
    assert 95 < tl["ctl"].iloc[199] < 100 and abs(tl["atl"].iloc[199] - 100) < 0.1
    assert tl["tsb"].iloc[199] < 0  # la fatiga supera la forma amb càrrega constant recent


def test_best_efforts_ignores_gps_jumps():
    from mhounto.analytics import best_efforts
    t = list(range(0, 601))
    d = [i * 3.0 for i in t]           # 3 m/s constants
    d = [x + (500 if i >= 300 else 0) for i, x in enumerate(d)]  # salt de 500 m al segon 300
    be = {b["distance_m"]: b for b in best_efforts(t, d, targets=[1000], max_speed=7.5)}
    assert be[1000]["time_s"] >= 1000 / 7.5 and be[1000]["time_s"] > 300


def test_best_efforts_cadence_bound_rejects_vehicle_segment():
    from mhounto.analytics import best_efforts
    t = list(range(0, 1201))
    # 600 s corrent a 3 m/s (cadència 85) i 600 s «en vehicle» a 7 m/s amb cadència 0
    d, x = [], 0.0
    for i in t:
        d.append(x)
        x += 3.0 if i < 600 else 7.0
    cad = [85.0 if i < 600 else 0.0 for i in t]
    be = {b["distance_m"]: b for b in best_efforts(t, d, targets=[1000], max_speed=7.5, cadence=cad)}
    assert be[1000]["time_s"] >= 330  # el tram de vehicle no compta


def test_gap_flat_equals_speed_and_uphill_is_faster():
    import pandas as pd
    from mhounto.analytics import gap_speed
    t = list(range(200))
    flat = pd.DataFrame({"t": t, "distance": [3.0 * i for i in t], "altitude": [100.0] * 200, "speed": [3.0] * 200})
    assert abs(gap_speed(flat).mean() - 3.0) < 1e-6
    up = flat.assign(altitude=[100 + 0.3 * i for i in t])  # 10 % de pendent
    assert gap_speed(up).iloc[50:150].mean() > 3.5


def test_climb_detection_and_mean_max():
    import pandas as pd
    from mhounto.analytics import climbs, mean_max
    t = list(range(1200))
    alt = [100 + 0.2 * i if i < 600 else 220 - 0.2 * (i - 600) for i in t]  # +120 m i -120 m
    s = pd.DataFrame({"t": t, "altitude": alt, "distance": [2.0 * i for i in t],
                      "hr": [120.0 if i < 600 else 150.0 for i in t]})
    c = climbs(s)
    assert len(c) == 1 and 100 < c["desnivell_m"].iloc[0] <= 121
    mm = mean_max(s, "hr", durations=[60, 600, 1200])
    assert mm[60] == 150 and mm[600] == 150 and abs(mm[1200] - 135) < 1e-9


def test_classify_intervals_separates_work_and_rest():
    import pandas as pd
    from mhounto.analytics import classify_intervals
    lp = pd.DataFrame({"durada_s": [120, 60] * 4, "distancia_m": [500, 100] * 4, "fc_mitjana": [170, 130] * 4})
    c = classify_intervals(lp)
    assert list(c["fase"]) == ["Treball", "Descans"] * 4 and c["repeticio"].max() == 4
