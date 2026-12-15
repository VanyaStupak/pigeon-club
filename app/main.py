"""HTTP API за протоколом: `POST /events`, `GET /races/{race_id}/results`."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from psycopg import Connection
from psycopg_pool import ConnectionPool

from app import storage
from app.domain.results import compute_results
from app.schemas import Accepted, Event, ResultRow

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

    @app.get(
        "/races/{race_id}/results",
        response_model=list[ResultRow],
        summary="Результати перегонів за протоколом: птахи, що долетіли, від найшвидшого",
    )
    def get_results(race_id: str, conn: Connection = Depends(get_conn)) -> list[ResultRow]:
        race = storage.load_race(conn, race_id)
        if race is None:
            raise HTTPException(404, f"race {race_id} not found")  # A20
        results = compute_results(
            race,
            storage.load_timer_events_for_race(conn, race_id),
            storage.load_replacements(conn),
        )
        return [
            ResultRow(ring=f.ring, speed_m_per_min=float(f.speed_m_per_min))
            for f in results.finishers
        ]

    @app.get("/health", include_in_schema=False)
    def health(conn: Connection = Depends(get_conn)) -> dict:
        conn.execute("SELECT 1")
        return {"status": "ok"}

    return app
