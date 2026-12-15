"""Фікстури для API-тестів: справжній Postgres, окрема база `pigeon_test`.

Без TEST_DATABASE_URL API-тести пропускаються, доменні — працюють і без БД.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


def _ensure_database(url: str) -> None:
    info = psycopg.conninfo.conninfo_to_dict(url)
    dbname = info["dbname"]
    admin_url = psycopg.conninfo.make_conninfo(url, dbname="postgres")
    with psycopg.connect(admin_url, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))


@pytest.fixture(scope="session")
def database_url() -> str:
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL не задано — запустіть `make test`")
    _ensure_database(TEST_DATABASE_URL)
    return TEST_DATABASE_URL


@pytest.fixture
def client(database_url: str) -> Iterator[TestClient]:
    from app.main import create_app

    with TestClient(create_app(database_url)) as c:
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute(
                "TRUNCATE races, timer_events, ring_replacements, event_conflicts RESTART IDENTITY"
            )
        yield c
