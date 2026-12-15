"""Перехресна перевірка: доменна логіка vs незалежний еталон симулятора.

Симулятор знає справжній час кожного заходу і рахує відповідь своїм кодом. Тут ми проганяємо
десятки сезонів (різні seed) через `compute_results` у тому порядку, в якому їх доставив би
симулятор (з повторами й пакетами), і вимагаємо точного збігу.
"""

from __future__ import annotations

import random

import pytest
from pydantic import TypeAdapter

from app.domain.results import compute_results
from app.schemas import Event, RaceEvent, RingReplacedEvent
from simulator.scenario import Club
from simulator.sender import build_schedule

EVENT = TypeAdapter(Event)


def run_season(seed: int, races: int = 6):
    club = Club(seed=seed, run_id=f"s{seed}")
    rng = random.Random(seed)
    replacements = []
    timer_events = []
    for n in range(1, races + 1):
        scenario = club.next_race(n)
        schedule = build_schedule(scenario, rng, duration=0)
        race = None
        for s in schedule:
            ev = EVENT.validate_python(s.event)
            if isinstance(ev, RaceEvent):
                race = ev.to_domain()
            elif isinstance(ev, RingReplacedEvent):
                replacements.append(ev.to_domain())
            else:
                timer_events.append(ev.to_domain())
        assert race is not None
        res = compute_results(race, timer_events, replacements)
        actual = [{"ring": f.ring, "speed_m_per_min": float(f.speed_m_per_min)} for f in res.finishers]
        yield scenario, actual, res.pending


@pytest.mark.parametrize("seed", range(1, 31))
def test_domain_matches_simulator_ground_truth(seed):
    for scenario, actual, pending in run_season(seed):
        assert pending == [], f"{scenario.race_id}: {pending}"
        assert actual == scenario.expected, f"{scenario.race_id}: {scenario.notes}"


def test_simulator_actually_produces_failures():
    """Еталон нічого не вартий, якщо симулятор не генерує збоїв. Перевіряємо, що вони є."""
    notes = " ".join(n for seed in range(1, 6) for sc, _, _ in run_season(seed) for n in sc.notes)
    for marker in ("світло вимикалось", "forgotten", "late", "prompt", "мовчав", "мухлює"):
        assert marker in notes, marker
