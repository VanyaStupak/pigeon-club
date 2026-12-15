"""Доменні моделі. Без БД і HTTP: лише дані, з якими працюють чисті функції."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Literal

TimerEventType = Literal["arrival", "power_on", "clock_check"]


@dataclass(frozen=True)
class Entry:
    ring: str
    loft_id: str


@dataclass(frozen=True)
class Race:
    race_id: str
    release_at: datetime
    entries: tuple[Entry, ...]
    distances_m: dict[str, Decimal] = field(hash=False)


@dataclass(frozen=True)
class TimerEvent:
    """Подія таймера: arrival, power_on або clock_check."""

    type: TimerEventType
    timer_id: str
    seq: int
    clock: datetime
    race_id: str | None = None  # лише arrival
    ring: str | None = None  # лише arrival
    true_time: datetime | None = None  # лише clock_check


@dataclass(frozen=True)
class RingReplacement:
    old_ring: str
    new_ring: str


@dataclass(frozen=True)
class TimeRange:
    """Справжній час події: точний (earliest == latest) або межі, якщо зсув годинника невідомий.

    None у межі означає «без обмеження» з цього боку.
    """

    earliest: datetime | None
    latest: datetime | None

    @property
    def exact(self) -> datetime | None:
        if self.earliest is not None and self.earliest == self.latest:
            return self.earliest
        return None


@dataclass(frozen=True)
class ResolvedEvent:
    event: TimerEvent
    segment: int
    time: TimeRange


@dataclass(frozen=True)
class Finisher:
    ring: str
    speed_m_per_min: Decimal
    arrived_at: datetime


@dataclass(frozen=True)
class RaceResults:
    finishers: list[Finisher]
    # Птахи з entries, чий результат поки не можна визначити (захід у сегменті без звірки).
    pending: list[str]
