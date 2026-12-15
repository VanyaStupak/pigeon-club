"""HTTP API: протокол (`POST /events`, `GET /races/{race_id}/results`) і сторінки для клубу."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from psycopg import Connection
from psycopg_pool import ConnectionPool

from app import storage
from app.domain.integrity import analyze_all
from app.domain.results import compute_results
from app.schemas import (
    Accepted,
    Event,
    FinisherOut,
    RaceDetails,
    RaceSummary,
    ResultRow,
    TimerIntegrityOut,
)

STATIC = Path(__file__).parent / "static"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app(database_url: str | None = None) -> FastAPI:
    url = database_url or os.environ["DATABASE_URL"]

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        pool = ConnectionPool(url, open=False, kwargs={"autocommit": True})
        pool.open(wait=True, timeout=60)
        with pool.connection() as conn:
            storage.init_schema(conn)
        app.state.pool = pool
        yield
        pool.close()

    app = FastAPI(
        title="Клуб поштових голубів",
        description="Приймає події таймерів і рахує результати перегонів. Див. README.",
        lifespan=lifespan,
    )

    def get_conn(request: Request) -> Iterator[Connection]:
        with request.app.state.pool.connection() as conn:
            yield conn

    @app.post("/events", response_model=Accepted, summary="Прийняти одну подію протоколу")
    def post_event(event: Event, conn: Connection = Depends(get_conn)) -> Accepted:
        # 2xx і для дубліката, і для конфлікту: відправник не має повторювати без кінця (A1, A2).
        return Accepted(status=storage.store_event(conn, event))

    def compute(conn: Connection, race_id: str):
        race = storage.load_race(conn, race_id)
        if race is None:
            raise HTTPException(404, f"race {race_id} not found")  # A20
        results = compute_results(
            race,
            storage.load_timer_events_for_race(conn, race_id),
            storage.load_replacements(conn),
        )
        return race, results

    @app.get(
        "/races/{race_id}/results",
        response_model=list[ResultRow],
        summary="Результати перегонів за протоколом: птахи, що долетіли, від найшвидшого",
    )
    def get_results(race_id: str, conn: Connection = Depends(get_conn)) -> list[ResultRow]:
        _, results = compute(conn, race_id)
        return [
            ResultRow(ring=f.ring, speed_m_per_min=float(f.speed_m_per_min))
            for f in results.finishers
        ]

    @app.get("/races", response_model=list[RaceSummary], summary="Усі перегони, найновіші першими")
    def get_races(conn: Connection = Depends(get_conn)) -> list[RaceSummary]:
        return [
            RaceSummary(race_id=r.race_id, release_at=r.release_at, entries=len(r.entries))
            for r in storage.list_races(conn)
        ]

    @app.get(
        "/races/{race_id}",
        response_model=RaceDetails,
        summary="Перегони для людей: місця, час прильоту, хто ще чекає звірки годинника",
    )
    def get_race(race_id: str, conn: Connection = Depends(get_conn)) -> RaceDetails:
        race, results = compute(conn, race_id)
        loft = {e.ring: e.loft_id for e in race.entries}
        return RaceDetails(
            race_id=race.race_id,
            release_at=race.release_at,
            entries=len(race.entries),
            finishers=[
                FinisherOut(
                    place=i,
                    ring=f.ring,
                    loft_id=loft[f.ring],
                    distance_m=race.distances_m[loft[f.ring]],
                    arrived_at=f.arrived_at,
                    flight_seconds=int((f.arrived_at - race.release_at).total_seconds()),
                    speed_m_per_min=float(f.speed_m_per_min),
                )
                for i, f in enumerate(results.finishers, start=1)
            ],
            pending=results.pending,
        )

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get(
        "/timers/integrity",
        response_model=list[TimerIntegrityOut],
        summary="Хто мухлює з часом: звіт по кожному таймеру (ADR-0004)",
    )
    def get_integrity(conn: Connection = Depends(get_conn)) -> list[TimerIntegrityOut]:
        reports = analyze_all(storage.load_all_timer_events(conn), storage.list_races(conn))
        return [TimerIntegrityOut.model_validate(asdict(r)) for r in reports]

    @app.get("/health", include_in_schema=False)
    def health(conn: Connection = Depends(get_conn)) -> dict:
        conn.execute("SELECT 1")
        return {"status": "ok"}

    return app
