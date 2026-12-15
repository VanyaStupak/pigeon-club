"""Результати перегонів — чиста функція від усіх відомих подій (ADR-0002).

Для кожного птаха з entries шукаємо перший захід строго після випуску (A10):
- захід має `race_id` цих перегонів (A15) і кільце з класу кільця птаха (A12);
- час заходу — справжній (ADR-0003).

Якщо серед заходів є такий, чий час невідомий і який міг бути першим після випуску,
результат птаха не визначений: птах іде в `pending`, а не в результати (A7).
Так відповідь завжди або правильна, або неповна, але не хибна.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from app.domain.clock import resolve_timer
from app.domain.models import (
    Finisher,
    Race,
    RaceResults,
    RingReplacement,
    TimeRange,
    TimerEvent,
)
from app.domain.rings import RingRegistry

CENT = Decimal("0.01")


def speed_m_per_min(distance_m: Decimal, release_at: datetime, arrived_at: datetime) -> Decimal:
    delta = arrived_at - release_at
    seconds = Decimal(delta.days * 86400 + delta.seconds) + Decimal(delta.microseconds) / Decimal(
        1_000_000
    )
    return (distance_m * 60 / seconds).quantize(CENT, rounding=ROUND_HALF_UP)


def _could_be_first(t: TimeRange, release_at: datetime, best: datetime | None) -> bool:
    """Чи міг захід з невідомим часом бути після випуску і раніше за відомий найкращий."""
    could_be_after_release = t.latest is None or t.latest > release_at
    could_be_earlier = best is None or t.earliest is None or t.earliest < best
    return could_be_after_release and could_be_earlier


def compute_results(
    race: Race,
    timer_events: Iterable[TimerEvent],
    replacements: Iterable[RingReplacement] = (),
) -> RaceResults:
    rings = RingRegistry(replacements)
    entry_by_bird: dict[str, str] = {}
    for entry in race.entries:
        entry_by_bird.setdefault(rings.canonical(entry.ring), entry.ring)
    loft_by_ring = {e.ring: e.loft_id for e in race.entries}

    by_timer: dict[str, list[TimerEvent]] = defaultdict(list)
    for e in timer_events:
        by_timer[e.timer_id].append(e)

    known: dict[str, datetime] = {}  # кільце з entries -> найраніший відомий захід після випуску
    uncertain: dict[str, list[TimeRange]] = defaultdict(list)

    for events in by_timer.values():
        for r in resolve_timer(events):
            e = r.event
            if e.type != "arrival" or e.race_id != race.race_id or e.ring is None:
                continue
            entry_ring = entry_by_bird.get(rings.canonical(e.ring))
            if entry_ring is None:
                continue  # птах не з перегонів або заміна кільця ще невідома (A13)
            exact = r.time.exact
            if exact is None:
                uncertain[entry_ring].append(r.time)
            elif exact > race.release_at:
                prev = known.get(entry_ring)
                if prev is None or exact < prev:
                    known[entry_ring] = exact

    finishers: list[Finisher] = []
    pending: list[str] = []
    for entry_ring in sorted(set(known) | set(uncertain)):
        best = known.get(entry_ring)
        if any(_could_be_first(t, race.release_at, best) for t in uncertain[entry_ring]):
            pending.append(entry_ring)
            continue
        if best is None:
            continue
        distance = race.distances_m.get(loft_by_ring[entry_ring])
        if distance is None:
            continue  # A17
        finishers.append(
            Finisher(entry_ring, speed_m_per_min(distance, race.release_at, best), best)
        )

    finishers.sort(key=lambda f: (-f.speed_m_per_min, f.ring))
    return RaceResults(finishers=finishers, pending=pending)
