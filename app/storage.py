"""Збереження сирих подій і читання їх для підрахунку. SQL без ORM (ADR-0001)."""

from __future__ import annotations

import logging
from importlib import resources
from typing import Literal

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.domain.models import Race, RingReplacement, TimerEvent
from app.schemas import (
    TIMER_EVENT_MODELS,
    ArrivalEvent,
    ClockCheckEvent,
    PowerOnEvent,
    RaceEvent,
    RingReplacedEvent,
)

log = logging.getLogger(__name__)

StoreStatus = Literal["accepted", "duplicate", "conflict"]


def init_schema(conn: Connection) -> None:
    conn.execute(resources.files("app").joinpath("schema.sql").read_text())


def _store(
    conn: Connection,
    insert_sql: str,
    insert_params: tuple,
    select_sql: str,
    key_params: tuple,
    event_key: str,
    payload: dict,
) -> StoreStatus:
    """INSERT … ON CONFLICT DO NOTHING; при конфлікті порівнюємо з наявною подією (A1, A2)."""
    if conn.execute(insert_sql, insert_params).fetchone():
        return "accepted"
    row = conn.execute(select_sql, key_params).fetchone()
    existing = row[0] if row else None
    if existing == payload:
        return "duplicate"
    conn.execute(
        "INSERT INTO event_conflicts (event_key, existing, incoming) VALUES (%s, %s, %s)",
        (event_key, Jsonb(existing), Jsonb(payload)),
    )
    log.warning("conflicting duplicate for %s: kept first, stored incoming in event_conflicts", event_key)
    return "conflict"


def store_event(
    conn: Connection,
    event: RaceEvent | ArrivalEvent | PowerOnEvent | ClockCheckEvent | RingReplacedEvent,
) -> StoreStatus:
    payload = event.model_dump(mode="json")
    with conn.transaction():
        if isinstance(event, RaceEvent):
            return _store(
                conn,
                "INSERT INTO races (race_id, payload) VALUES (%s, %s) ON CONFLICT DO NOTHING RETURNING 1",
                (event.race_id, Jsonb(payload)),
                "SELECT payload FROM races WHERE race_id = %s",
                (event.race_id,),
                f"race:{event.race_id}",
                payload,
            )
        if isinstance(event, RingReplacedEvent):
            return _store(
                conn,
                "INSERT INTO ring_replacements (old_ring, new_ring) VALUES (%s, %s) "
                "ON CONFLICT DO NOTHING RETURNING 1",
                (event.old_ring, event.new_ring),
                "SELECT jsonb_build_object('type', 'ring_replaced', 'old_ring', old_ring, 'new_ring', new_ring) "
                "FROM ring_replacements WHERE old_ring = %s AND new_ring = %s",
                (event.old_ring, event.new_ring),
                f"ring:{event.old_ring}->{event.new_ring}",
                payload,
            )
        race_id = event.race_id if isinstance(event, ArrivalEvent) else None
        return _store(
            conn,
            "INSERT INTO timer_events (timer_id, seq, type, race_id, payload) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT DO NOTHING RETURNING 1",
            (event.timer_id, event.seq, event.type, race_id, Jsonb(payload)),
            "SELECT payload FROM timer_events WHERE timer_id = %s AND seq = %s",
            (event.timer_id, event.seq),
            f"timer:{event.timer_id}#{event.seq}",
            payload,
        )


def load_race(conn: Connection, race_id: str) -> Race | None:
    row = conn.execute("SELECT payload FROM races WHERE race_id = %s", (race_id,)).fetchone()
    return RaceEvent.model_validate(row[0]).to_domain() if row else None


def list_races(conn: Connection) -> list[Race]:
    rows = conn.execute("SELECT payload FROM races ORDER BY payload->>'release_at' DESC").fetchall()
    return [RaceEvent.model_validate(r[0]).to_domain() for r in rows]


def _timer_event(payload: dict) -> TimerEvent:
    return TIMER_EVENT_MODELS[payload["type"]].model_validate(payload).to_domain()  # type: ignore[attr-defined]


def load_timer_events_for_race(conn: Connection, race_id: str) -> list[TimerEvent]:
    """Усі події таймерів, що надсилали заходи цих перегонів: потрібні й power_on/clock_check."""
    rows = conn.execute(
        """
        SELECT payload FROM timer_events
        WHERE timer_id IN (SELECT DISTINCT timer_id FROM timer_events WHERE race_id = %s)
        """,
        (race_id,),
    ).fetchall()
    return [_timer_event(r[0]) for r in rows]


def load_all_timer_events(conn: Connection) -> list[TimerEvent]:
    return [_timer_event(r[0]) for r in conn.execute("SELECT payload FROM timer_events").fetchall()]


def load_replacements(conn: Connection) -> list[RingReplacement]:
    rows = conn.execute("SELECT old_ring, new_ring FROM ring_replacements").fetchall()
    return [RingReplacement(old, new) for old, new in rows]
