"""Звіт «хто мухлює з часом» (ADR-0004): кожне правило окремо + чесний таймер."""

from __future__ import annotations

from datetime import timedelta

from app.domain.integrity import analyze_all, analyze_timer
from simulator.scenario import Club
from tests.factories import arrival, clock_check, power_on, race, reset, t

RACE = race({"UA-1": "L1", "UA-2": "L1"}, {"L1": 120_000})


def codes(report):
    return [f.code for f in report.findings]


def test_honest_timer_is_ok():
    events = [
        arrival("T1", 1, "UA-1", t("08:00:00")),
        clock_check("T1", 2, t("09:00:00"), t("09:00:01")),  # похибка судді в межах секунди
        power_on("T1", 3, reset("00:00:00")),
        clock_check("T1", 4, reset("01:00:00"), t("12:00:00")),
        clock_check("T1", 5, reset("02:00:00"), t("13:00:00")),
    ]
    report = analyze_timer("T1", events, [RACE])
    assert report.verdict == "ok", report.findings
    assert (report.outages, report.clock_checks) == (1, 3)


def test_wrong_clock_before_any_outage_is_suspicious():
    events = [
        arrival("T1", 1, "UA-1", t("07:57:00")),
        clock_check("T1", 2, t("08:57:00"), t("09:00:00")),
    ]
    report = analyze_timer("T1", events)
    assert report.verdict == "suspicious"
    assert codes(report) == ["wrong_clock_before_outage"]
    assert "відставав на 0:03:00" in report.findings[0].message
    assert "швидшими" in report.findings[0].message


def test_offset_changed_within_segment_is_suspicious():
    events = [
        power_on("T1", 1, reset("00:00:00")),
        clock_check("T1", 2, reset("01:00:00"), t("07:00:00")),
        clock_check("T1", 3, reset("02:00:00"), t("08:05:00")),
    ]
    report = analyze_timer("T1", events)
    assert codes(report) == ["offset_changed"]
    assert report.verdict == "suspicious"


def test_clock_going_backwards_without_outage_is_suspicious():
    events = [
        arrival("T1", 1, "UA-1", t("08:00:00")),
        arrival("T1", 2, "UA-2", t("07:50:00")),
    ]
    report = analyze_timer("T1", events)
    assert codes(report) == ["clock_went_backwards"]
    assert report.findings[0].seq == 2


def test_clock_reset_after_outage_is_not_backwards():
    events = [
        arrival("T1", 1, "UA-1", t("08:00:00")),
        power_on("T1", 2, reset("00:00:00")),
        clock_check("T1", 3, reset("00:10:00"), t("09:00:00")),
    ]
    assert analyze_timer("T1", events, [RACE]).verdict == "ok"


def test_arrivals_without_clock_check_are_warning():
    events = [
        power_on("T1", 1, reset("00:00:00")),
        arrival("T1", 2, "UA-1", reset("02:00:00")),
    ]
    report = analyze_timer("T1", events)
    assert codes(report) == ["unverified_arrivals"]
    assert report.verdict == "warning"


def test_outage_during_race_is_warning():
    events = [
        arrival("T1", 1, "UA-1", t("07:00:00")),
        power_on("T1", 2, reset("00:00:00")),  # → 07:30, між випуском і останнім заходом
        clock_check("T1", 3, reset("00:10:00"), t("07:40:00")),
        arrival("T1", 4, "UA-2", reset("00:30:00")),  # → 08:00
    ]
    report = analyze_timer("T1", events, [RACE])
    assert codes(report) == ["outage_during_race"]
    assert "R1" in report.findings[0].message


def test_seq_gaps_are_warning():
    events = [arrival("T1", 1, "UA-1", t("08:00:00")), arrival("T1", 4, "UA-2", t("08:10:00"))]
    report = analyze_timer("T1", events)
    assert codes(report) == ["seq_gaps"]
    assert "2" in report.findings[0].message


def test_suspicious_timers_come_first():
    events = [
        arrival("A", 1, "UA-1", t("08:00:00")),
        arrival("Z", 1, "UA-1", t("08:00:00")),
        clock_check("Z", 2, t("08:00:00"), t("08:10:00")),
    ]
    assert [r.timer_id for r in analyze_all(events)] == ["Z", "A"]


def test_simulator_cheater_is_caught_and_honest_timers_are_not():
    """Таймер-«мухляр» симулятора — підозрілий; решта ніколи не підозрілі."""
    from pydantic import TypeAdapter

    from app.schemas import Event

    adapter = TypeAdapter(Event)
    for seed in range(1, 11):
        club = Club(seed=seed, run_id=f"s{seed}")
        cheaters = {t.timer_id for t in club.timers.values() if t.cheater}
        events, races = [], []
        for n in range(1, 5):
            sc = club.next_race(n)
            races.append(adapter.validate_python(sc.race_event).to_domain())
            events += [adapter.validate_python(p.payload).to_domain()
                       for plans in sc.timer_events.values() for p in plans]
        suspicious = {r.timer_id for r in analyze_all(events, races) if r.verdict == "suspicious"}
        assert suspicious == cheaters, seed


def test_tolerance_boundary():
    off_by = lambda d: [clock_check("T1", 1, t("08:00:00"), t("08:00:00") + d)]  # noqa: E731
    assert analyze_timer("T1", off_by(timedelta(seconds=1))).verdict == "ok"
    assert analyze_timer("T1", off_by(timedelta(seconds=2))).verdict == "suspicious"
