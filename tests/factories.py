"""Короткі конструктори подій для тестів доменної логіки."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from app.domain.models import Entry, Race, RingReplacement, TimerEvent

DAY = "2026-06-01"
RESET_DAY = "2000-01-01"  # куди «скидається» годинник після вимкнення світла


def t(hms: str, day: str = DAY) -> datetime:
    return datetime.fromisoformat(f"{day}T{hms}+00:00").astimezone(timezone.utc)


def reset(hms: str) -> datetime:
    return t(hms, RESET_DAY)


def race(
    entries: dict[str, str],
    distances: dict[str, str | int],
    release: str = "06:00:00",
    race_id: str = "R1",
) -> Race:
    return Race(
        race_id=race_id,
        release_at=t(release),
        entries=tuple(Entry(ring, loft) for ring, loft in entries.items()),
        distances_m={k: Decimal(str(v)) for k, v in distances.items()},
    )


def arrival(timer: str, seq: int, ring: str, clock: datetime, race_id: str = "R1") -> TimerEvent:
    return TimerEvent("arrival", timer, seq, clock, race_id=race_id, ring=ring)


def power_on(timer: str, seq: int, clock: datetime) -> TimerEvent:
    return TimerEvent("power_on", timer, seq, clock)


def clock_check(timer: str, seq: int, clock: datetime, true_time: datetime) -> TimerEvent:
    return TimerEvent("clock_check", timer, seq, clock, true_time=true_time)


def replaced(old: str, new: str) -> RingReplacement:
    return RingReplacement(old, new)
