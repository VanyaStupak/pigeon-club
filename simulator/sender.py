"""Як події потрапляють у застосунок: хаос доставки з протоколу.

- таймери «наживо» шлють події приблизно в момент заходу (час стиснутий до `duration` секунд);
- деякі таймери мовчать і наприкінці шлють усе разом, перемішаним пакетом;
- частину подій відправник повторює (втрачена відповідь → повтор запиту);
- `ring_replaced` власник шле вчасно, наприкінці або ніколи;
- на помилку чи таймаут — повтор з паузою, поки застосунок не прийме подію.
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass

import httpx

from simulator.scenario import RaceScenario

log = logging.getLogger("simulator")


@dataclass(order=True)
class Scheduled:
    at: float  # секунди від старту перегонів
    tiebreak: float
    event: dict


def build_schedule(scenario: RaceScenario, rng: random.Random, duration: float) -> list[Scheduled]:
    plan: list[Scheduled] = [Scheduled(0.0, 0.0, scenario.race_event)]

    all_times = [p.true_time for plans in scenario.timer_events.values() for p in plans]
    start, end = min(all_times), max(all_times)
    span = max((end - start).total_seconds(), 1.0)

    for timer_id, plans in scenario.timer_events.items():
        batch = rng.random() < 0.3
        if batch:
            scenario.notes.append(f"{timer_id}: мовчав, надіслав усе пакетом наприкінці")
        for p in plans:
            if batch:
                at = duration + rng.uniform(0, 3)
            else:
                at = 1 + (p.true_time - start).total_seconds() / span * duration + rng.uniform(0, 2)
            plan.append(Scheduled(at, rng.random(), p.payload))

    for payload, mode in scenario.replacements:
        if mode == "prompt":
            plan.append(Scheduled(rng.uniform(0, duration), rng.random(), payload))
        elif mode == "late":
            plan.append(Scheduled(duration + 4, rng.random(), payload))

    duplicates = [
        Scheduled(s.at + rng.uniform(0.1, 5), rng.random(), s.event)
        for s in plan
        if rng.random() < 0.15
    ]
    return sorted(plan + duplicates)


def post_with_retry(client: httpx.Client, event: dict) -> None:
    delay = 0.5
    while True:
        try:
            r = client.post("/events", json=event)
            if r.status_code < 500:
                if r.status_code >= 300:
                    log.error("подію відхилено %s: %s %s", r.status_code, event, r.text)
                return
            log.warning("сервер відповів %s, повторюю", r.status_code)
        except httpx.HTTPError as e:
            log.warning("помилка мережі (%s), повторюю", e)
        time.sleep(delay)
        delay = min(delay * 2, 10)


def send(client: httpx.Client, schedule: list[Scheduled], realtime: bool = True) -> None:
    started = time.monotonic()
    for s in schedule:
        if realtime:
            wait = s.at - (time.monotonic() - started)
            if wait > 0:
                time.sleep(wait)
        post_with_retry(client, s.event)
