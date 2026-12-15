"""Протокол через HTTP і справжню БД: прийом, ідемпотентність, формат результатів."""

from __future__ import annotations

import psycopg

RACE = {
    "type": "race",
    "race_id": "R1",
    "release_at": "2026-06-01T06:00:00Z",
    "entries": [{"ring": "UA-26-0001", "loft_id": "L1"}, {"ring": "UA-26-0002", "loft_id": "L2"}],
    "distances_m": {"L1": 120000, "L2": 90000},
}


def post(client, event):
    r = client.post("/events", json=event)
    assert r.status_code == 200, r.text
    return r.json()["status"]


def test_protocol_end_to_end(client):
    events = [
        RACE,
        {"type": "arrival", "timer_id": "T1", "seq": 1, "race_id": "R1", "ring": "UA-26-0001",
         "clock": "2026-06-01T05:50:00Z"},  # до випуску
        {"type": "power_on", "timer_id": "T1", "seq": 2, "clock": "2000-01-01T00:00:00Z"},
        {"type": "arrival", "timer_id": "T1", "seq": 3, "race_id": "R1", "ring": "UA-26-NEW",
         "clock": "2000-01-01T02:00:00Z"},  # нове кільце, годинник скинутий
        {"type": "clock_check", "timer_id": "T1", "seq": 4, "clock": "2000-01-01T03:00:00Z",
         "true_time": "2026-06-01T09:00:00Z"},
        {"type": "ring_replaced", "old_ring": "UA-26-0001", "new_ring": "UA-26-NEW"},
        {"type": "arrival", "timer_id": "T2", "seq": 7, "race_id": "R1", "ring": "UA-26-0002",
         "clock": "2026-06-01T07:15:00Z"},
    ]
    for e in reversed(events):  # довільний порядок: race приходить останньою
        post(client, e)

    r = client.get("/races/R1/results")
    assert r.status_code == 200
    assert r.json() == [
        {"ring": "UA-26-0002", "speed_m_per_min": 1200.0},
        {"ring": "UA-26-0001", "speed_m_per_min": 1000.0},
    ]


def test_retry_is_idempotent(client):
    ev = {"type": "arrival", "timer_id": "T1", "seq": 1, "race_id": "R1", "ring": "UA-26-0001",
          "clock": "2026-06-01T08:00:00Z"}
    assert post(client, RACE) == "accepted"
    assert post(client, RACE) == "duplicate"
    assert post(client, ev) == "accepted"
    assert post(client, ev) == "duplicate"
    assert client.get("/races/R1/results").json() == [
        {"ring": "UA-26-0001", "speed_m_per_min": 1000.0}
    ]


def test_conflicting_duplicate_keeps_first_and_is_recorded(client, database_url):
    """A2: той самий (timer_id, seq), інше тіло — перша подія виграє, конфлікт записано."""
    post(client, RACE)
    first = {"type": "arrival", "timer_id": "T1", "seq": 1, "race_id": "R1", "ring": "UA-26-0001",
             "clock": "2026-06-01T08:00:00Z"}
    post(client, first)
    assert post(client, {**first, "clock": "2026-06-01T07:00:00Z"}) == "conflict"
    assert client.get("/races/R1/results").json()[0]["speed_m_per_min"] == 1000.0
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM event_conflicts").fetchone()[0] == 1


def test_equivalent_time_formats_are_duplicates(client):
    """Той самий момент в іншому записі (зсув зони) — це дублікат, а не конфлікт."""
    ev = {"type": "power_on", "timer_id": "T1", "seq": 1, "clock": "2026-06-01T08:00:00Z"}
    post(client, ev)
    assert post(client, {**ev, "clock": "2026-06-01T11:00:00+03:00"}) == "duplicate"


def test_arrival_without_race_id_is_accepted_but_not_counted(client):
    """A15: такий захід не можна віднести до перегонів, але відхиляти його не варто."""
    post(client, RACE)
    base = {"type": "arrival", "timer_id": "T1", "ring": "UA-26-0001", "clock": "2026-06-01T07:00:00Z"}
    assert post(client, {**base, "seq": 1}) == "accepted"
    assert post(client, {**base, "seq": 2, "race_id": None}) == "accepted"
    post(client, {**base, "seq": 3, "race_id": "R1", "clock": "2026-06-01T08:00:00Z"})
    assert client.get("/races/R1/results").json() == [
        {"ring": "UA-26-0001", "speed_m_per_min": 1000.0}
    ]


def test_invalid_event_is_rejected(client):
    assert client.post("/events", json={"type": "arrival", "timer_id": "T1"}).status_code == 422
    assert client.post("/events", json={"type": "unknown"}).status_code == 422


def test_unknown_race_is_404_and_race_without_finishers_is_empty(client):
    assert client.get("/races/NOPE/results").status_code == 404
    post(client, RACE)
    assert client.get("/races/R1/results").json() == []


def test_integrity_report(client):
    post(client, RACE)
    post(client, {"type": "arrival", "timer_id": "T1", "seq": 1, "race_id": "R1",
                  "ring": "UA-26-0001", "clock": "2026-06-01T07:57:00Z"})
    post(client, {"type": "clock_check", "timer_id": "T1", "seq": 2,
                  "clock": "2026-06-01T08:57:00Z", "true_time": "2026-06-01T09:00:00Z"})
    post(client, {"type": "arrival", "timer_id": "T2", "seq": 1, "race_id": "R1",
                  "ring": "UA-26-0002", "clock": "2026-06-01T08:00:00Z"})
    report = client.get("/timers/integrity").json()
    assert [(r["timer_id"], r["verdict"]) for r in report] == [("T1", "suspicious"), ("T2", "ok")]
    assert report[0]["findings"][0]["code"] == "wrong_clock_before_outage"


def test_race_list_details_and_page(client):
    post(client, RACE)
    post(client, {"type": "arrival", "timer_id": "T1", "seq": 1, "race_id": "R1",
                  "ring": "UA-26-0001", "clock": "2026-06-01T08:00:00Z"})
    post(client, {"type": "power_on", "timer_id": "T2", "seq": 1, "clock": "2000-01-01T00:00:00Z"})
    post(client, {"type": "arrival", "timer_id": "T2", "seq": 2, "race_id": "R1",
                  "ring": "UA-26-0002", "clock": "2000-01-01T01:00:00Z"})

    assert client.get("/races").json() == [
        {"race_id": "R1", "release_at": "2026-06-01T06:00:00Z", "entries": 2}
    ]
    d = client.get("/races/R1").json()
    assert d["finishers"][0] | {"distance_m": None} == {
        "place": 1, "ring": "UA-26-0001", "loft_id": "L1", "distance_m": None,
        "arrived_at": "2026-06-01T08:00:00Z", "flight_seconds": 7200, "speed_m_per_min": 1000.0,
    }
    assert d["pending"] == ["UA-26-0002"]  # T2 ще не звірили
    assert client.get("/races/NOPE").status_code == 404
    assert "Клуб поштових голубів" in client.get("/").text


def test_speed_keeps_two_decimals(client):
    post(client, {**RACE, "distances_m": {"L1": 100000, "L2": 1}})
    post(client, {"type": "arrival", "timer_id": "T1", "seq": 1, "race_id": "R1",
                  "ring": "UA-26-0001", "clock": "2026-06-01T07:27:00Z"})  # 5220 с
    # 100000 * 60 / 5220 = 1149.425… → 1149.43
    assert client.get("/races/R1/results").json() == [
        {"ring": "UA-26-0001", "speed_m_per_min": 1149.43}
    ]
