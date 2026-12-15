"""Події протоколу (`POST /events`) і перетворення в доменні моделі."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Literal, Union

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field

from app.domain.models import Entry, Race, RingReplacement, TimerEvent


def _to_utc(value: datetime) -> datetime:
    # Протокол обіцяє UTC; час без зони трактуємо як UTC, а не як локальний.
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _to_str(value: object) -> object:
    # Ідентифікатори можуть прийти числом — приймаємо і зберігаємо як рядок.
    return str(value) if isinstance(value, int) and not isinstance(value, bool) else value


UtcDatetime = Annotated[datetime, AfterValidator(_to_utc)]
Id = Annotated[str, BeforeValidator(_to_str)]


class RaceEntry(BaseModel):
    ring: Id
    loft_id: Id


class RaceEvent(BaseModel):
    type: Literal["race"]
    race_id: Id
    release_at: UtcDatetime
    entries: list[RaceEntry]
    distances_m: dict[str, Decimal]

    def to_domain(self) -> Race:
        return Race(
            race_id=self.race_id,
            release_at=self.release_at,
            entries=tuple(Entry(e.ring, e.loft_id) for e in self.entries),
            distances_m=dict(self.distances_m),
        )


class ArrivalEvent(BaseModel):
    type: Literal["arrival"]
    timer_id: Id
    seq: int
    # За протоколом є завжди; якщо таймер не надішле — приймаємо, але жодним перегонам
    # такий захід не належить (A15). Відхилення (4xx) змусило б відправника повторювати.
    race_id: Id | None = None
    ring: Id
    clock: UtcDatetime

    def to_domain(self) -> TimerEvent:
        return TimerEvent(
            "arrival", self.timer_id, self.seq, self.clock, race_id=self.race_id, ring=self.ring
        )


class PowerOnEvent(BaseModel):
    type: Literal["power_on"]
    timer_id: Id
    seq: int
    clock: UtcDatetime

    def to_domain(self) -> TimerEvent:
        return TimerEvent("power_on", self.timer_id, self.seq, self.clock)


class ClockCheckEvent(BaseModel):
    type: Literal["clock_check"]
    timer_id: Id
    seq: int
    clock: UtcDatetime
    true_time: UtcDatetime

    def to_domain(self) -> TimerEvent:
        return TimerEvent(
            "clock_check", self.timer_id, self.seq, self.clock, true_time=self.true_time
        )


class RingReplacedEvent(BaseModel):
    type: Literal["ring_replaced"]
    old_ring: Id
    new_ring: Id

    def to_domain(self) -> RingReplacement:
        return RingReplacement(self.old_ring, self.new_ring)


TimerEventIn = Union[ArrivalEvent, PowerOnEvent, ClockCheckEvent]
Event = Annotated[
    Union[RaceEvent, ArrivalEvent, PowerOnEvent, ClockCheckEvent, RingReplacedEvent],
    Field(discriminator="type"),
]

TIMER_EVENT_MODELS: dict[str, type[BaseModel]] = {
    "arrival": ArrivalEvent,
    "power_on": PowerOnEvent,
    "clock_check": ClockCheckEvent,
}


class ResultRow(BaseModel):
    ring: str
    speed_m_per_min: float


class FindingOut(BaseModel):
    code: str
    severity: Literal["suspicious", "warning"]
    message: str
    seq: int | None


class TimerIntegrityOut(BaseModel):
    timer_id: str
    verdict: Literal["suspicious", "warning", "ok"]
    findings: list[FindingOut]
    events: int
    outages: int
    clock_checks: int


class Accepted(BaseModel):
    status: Literal["accepted", "duplicate", "conflict"]


class RaceSummary(BaseModel):
    race_id: str
    release_at: datetime
    entries: int


class FinisherOut(BaseModel):
    place: int
    ring: str
    loft_id: str
    distance_m: Decimal
    arrived_at: datetime
    flight_seconds: int
    speed_m_per_min: float


class RaceDetails(RaceSummary):
    finishers: list[FinisherOut]
    pending: list[str]  # птахи, чий результат чекає на звірку годинника (A7)
