"""Сценарії зі збоями з протоколу. Кожен тест посилається на припущення з docs/assumptions.md.

Базові перегони: випуск о 06:00. Голубʼятня L1 — 120 км, L2 — 90 км.
UA-1 (L1) о 08:00 → 7200 с → 1000.00 м/хв.
UA-2 (L2) о 07:15 → 4500 с → 1200.00 м/хв.
"""

from __future__ import annotations

import random
from decimal import Decimal

from app.domain.results import compute_results
from tests.factories import arrival, clock_check, power_on, race, replaced, reset, t

RACE = race({"UA-1": "L1", "UA-2": "L2"}, {"L1": 120_000, "L2": 90_000})


def as_table(results):
    return [(f.ring, str(f.speed_m_per_min)) for f in results.finishers]


def test_basic_speed_and_order():
    events = [
        arrival("T1", 1, "UA-1", t("08:00:00")),
        arrival("T2", 1, "UA-2", t("07:15:00")),
    ]
    assert as_table(compute_results(RACE, events)) == [("UA-2", "1200.00"), ("UA-1", "1000.00")]


def test_arrivals_before_release_and_repeats_are_ignored():
    """Таймер фіксує кожен захід: до випуску і повторні. Рахуємо перший після випуску."""
    events = [
        arrival("T1", 1, "UA-1", t("05:30:00")),  # до випуску
        arrival("T1", 2, "UA-1", t("08:00:00")),  # перший після випуску
        arrival("T1", 3, "UA-1", t("08:30:00")),  # повторний захід
    ]
    assert as_table(compute_results(RACE, events)) == [("UA-1", "1000.00")]


def test_arrival_exactly_at_release_is_not_after_release():
    """A10: «після випуску» — строго."""
    events = [arrival("T1", 1, "UA-1", t("06:00:00"))]
    assert as_table(compute_results(RACE, events)) == []


def test_birds_not_entered_and_other_races_are_ignored():
    """Таймер фіксує птахів, яких не записали; A15: race_id заходу має збігатися."""
    events = [
        arrival("T1", 1, "UA-999", t("07:00:00")),
        arrival("T1", 2, "UA-1", t("07:00:00"), race_id="R0"),
        arrival("T1", 3, "UA-1", t("08:00:00")),
    ]
    assert as_table(compute_results(RACE, events)) == [("UA-1", "1000.00")]


def test_duplicates_and_any_order_give_same_result():
    """Повтори запитів і довільний порядок надходження (A1, ADR-0002)."""
    events = [
        arrival("T1", 1, "UA-1", t("05:30:00")),
        power_on("T1", 2, reset("00:00:00")),
        arrival("T1", 3, "UA-1", reset("02:00:00")),
        clock_check("T1", 4, reset("03:00:00"), t("09:00:00")),
        arrival("T2", 1, "UA-2", t("07:15:00")),
    ]
    expected = [("UA-2", "1200.00"), ("UA-1", "1000.00")]
    rng = random.Random(42)
    for _ in range(50):
        shuffled = events * 3
        rng.shuffle(shuffled)
        assert as_table(compute_results(RACE, shuffled)) == expected


def test_power_on_then_clock_check_corrects_arrivals_before_and_after_check():
    """A6: зсув сегмента діє і на заходи до звірки, і після."""
    events = [
        power_on("T1", 1, reset("00:00:00")),
        arrival("T1", 2, "UA-1", reset("02:00:00")),  # до звірки → 08:00
        clock_check("T1", 3, reset("02:30:00"), t("08:30:00")),
        arrival("T1", 4, "UA-2", reset("02:30:00")),  # після звірки → 08:30
    ]
    # UA-2: 08:30 → 9000 с → 90 км → 600.00
    assert as_table(compute_results(RACE, events)) == [("UA-1", "1000.00"), ("UA-2", "600.00")]


def test_arrival_without_clock_check_is_pending_until_check_arrives():
    """A7: невідомий час — птаха немає в результатах; звірка прийшла пізніше — зʼявився."""
    events = [
        power_on("T1", 1, reset("00:00:00")),
        arrival("T1", 2, "UA-1", reset("02:00:00")),
    ]
    res = compute_results(RACE, events)
    assert as_table(res) == []
    assert res.pending == ["UA-1"]

    late_check = clock_check("T1", 3, reset("03:00:00"), t("09:00:00"))
    res = compute_results(RACE, [late_check, *events])
    assert as_table(res) == [("UA-1", "1000.00")]
    assert res.pending == []


def test_unknown_segment_provably_before_release_does_not_block_result():
    """Захід у сегменті без звірки, але між подіями з відомим часом до випуску — ігноруємо."""
    events = [
        arrival("T1", 1, "UA-1", t("05:00:00")),
        power_on("T1", 2, reset("00:00:00")),
        arrival("T1", 3, "UA-1", reset("00:10:00")),  # сегмент 1 без звірки
        power_on("T1", 4, reset("00:00:00")),
        clock_check("T1", 5, reset("00:00:00"), t("05:40:00")),  # сегмент 2: зсув відомий
        arrival("T1", 6, "UA-1", reset("02:20:00")),  # → 08:00
    ]
    res = compute_results(RACE, events)
    assert as_table(res) == [("UA-1", "1000.00")]
    assert res.pending == []


def test_unknown_segment_that_may_hide_first_arrival_makes_bird_pending():
    """Не віддаємо хибний результат: повторний захід із відомим часом не стає «першим»."""
    events = [
        arrival("T1", 1, "UA-2", t("06:30:00")),  # уже після випуску
        power_on("T1", 2, reset("00:00:00")),
        arrival("T1", 3, "UA-1", reset("01:00:00")),  # невідомо коли, але після 06:30
        power_on("T1", 4, reset("00:00:00")),
        clock_check("T1", 5, reset("00:00:00"), t("09:00:00")),
        arrival("T1", 6, "UA-1", reset("00:30:00")),  # 09:30 — можливо, повторний захід
    ]
    res = compute_results(RACE, events)
    assert "UA-1" not in [f.ring for f in res.finishers]
    assert res.pending == ["UA-1"]


def test_clock_check_in_first_segment_does_not_change_results():
    """A9: до першого вимкнення годинник правильний за протоколом."""
    events = [
        arrival("T1", 1, "UA-1", t("08:00:00")),
        clock_check("T1", 2, t("08:10:00"), t("08:20:00")),
    ]
    assert as_table(compute_results(RACE, events)) == [("UA-1", "1000.00")]


def test_replaced_ring_maps_back_to_entry_ring():
    """A12: кільце з заходу — нове, у відповіді — кільце з entries."""
    events = [arrival("T1", 1, "UA-NEW", t("08:00:00"))]
    assert as_table(compute_results(RACE, events, [replaced("UA-1", "UA-NEW")])) == [
        ("UA-1", "1000.00")
    ]


def test_replacement_chain_in_any_order():
    events = [arrival("T1", 1, "UA-C", t("08:00:00"))]
    chain = [replaced("UA-B", "UA-C"), replaced("UA-1", "UA-B")]
    assert as_table(compute_results(RACE, events, chain)) == [("UA-1", "1000.00")]


def test_missing_replacement_means_bird_not_found_yet():
    """A13: власник забув надіслати ring_replaced."""
    events = [arrival("T1", 1, "UA-NEW", t("08:00:00"))]
    assert as_table(compute_results(RACE, events)) == []


def test_rounding_is_half_up_not_float():
    """A18: 1.005 м за 1 хв → 1.01 (float дав би 1.00)."""
    r = race({"UA-1": "L1"}, {"L1": "1.005"})
    events = [arrival("T1", 1, "UA-1", t("06:01:00"))]
    assert compute_results(r, events).finishers[0].speed_m_per_min == Decimal("1.01")


def test_equal_speed_sorted_by_ring():
    """A19."""
    r = race({"UA-2": "L1", "UA-1": "L1"}, {"L1": 60_000})
    events = [
        arrival("T1", 1, "UA-2", t("07:00:00")),
        arrival("T1", 2, "UA-1", t("07:00:00")),
    ]
    assert as_table(compute_results(r, events)) == [("UA-1", "1000.00"), ("UA-2", "1000.00")]


def test_bird_without_distance_is_skipped():
    """A17."""
    r = race({"UA-1": "L1", "UA-2": "L9"}, {"L1": 120_000})
    events = [
        arrival("T1", 1, "UA-1", t("08:00:00")),
        arrival("T1", 2, "UA-2", t("07:00:00")),
    ]
    assert as_table(compute_results(r, events)) == [("UA-1", "1000.00")]
