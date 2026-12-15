"""Симулятор таймерів клубу.

    python -m simulator                 # сезон без кінця, поки працює застосунок (docker compose)
    python -m simulator --once --fast   # одні перегони без пауз; код виходу 1, якщо відповідь ≠ еталон

Налаштування — змінні середовища: APP_URL, SIM_SEED, SIM_RACE_SECONDS, SIM_PAUSE_SECONDS, SIM_RACES.
"""

from __future__ import annotations

import argparse
import logging
import os
import random
import secrets
import sys
import time
from datetime import datetime, timezone

import httpx

from simulator.scenario import Club, RaceScenario
from simulator.sender import build_schedule, send

log = logging.getLogger("simulator")


def wait_for_app(client: httpx.Client, timeout: float = 120) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            if client.get("/health").status_code == 200:
                return
        except httpx.HTTPError:
            pass
        if time.monotonic() > deadline:
            raise SystemExit("застосунок недоступний")
        time.sleep(1)


def verify(client: httpx.Client, scenario: RaceScenario) -> bool:
    actual = client.get(f"/races/{scenario.race_id}/results").json()
    if actual == scenario.expected:
        log.info("✔ %s: відповідь збігається з еталоном (%d птахів)", scenario.race_id, len(actual))
        return True
    log.error("✘ %s: відповідь НЕ збігається з еталоном", scenario.race_id)
    exp = {r["ring"]: r["speed_m_per_min"] for r in scenario.expected}
    act = {r["ring"]: r["speed_m_per_min"] for r in actual}
    for ring in sorted(exp.keys() | act.keys()):
        if exp.get(ring) != act.get(ring):
            log.error("   %s: очікували %s, отримали %s", ring, exp.get(ring), act.get(ring))
    if [r["ring"] for r in actual] != [r["ring"] for r in scenario.expected] and exp == act:
        log.error("   порядок птахів відрізняється")
    return False


def verify_integrity(client: httpx.Client, club: Club) -> bool:
    """Мухляр цього запуску має бути «підозрілим», чесні таймери — ні."""
    ours = {t.timer_id: t.cheater for t in club.timers.values()}
    report = {r["timer_id"]: r for r in client.get("/timers/integrity").json() if r["timer_id"] in ours}
    ok = True
    for timer_id, cheater in sorted(ours.items()):
        verdict = report.get(timer_id, {}).get("verdict", "ok")
        if cheater != (verdict == "suspicious"):
            ok = False
            log.error("✘ %s: мухляр=%s, а звіт каже %s", timer_id, cheater, verdict)
    if ok:
        caught = [t for t, c in ours.items() if c]
        log.info("✔ звіт про мухлювання: підозрілі %s, чесних не звинувачено", caught or "—")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--once", action="store_true", help="одні перегони, потім вийти")
    parser.add_argument("--fast", action="store_true", help="без пауз між подіями")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    url = os.environ.get("APP_URL", "http://localhost:8000")
    seed = int(os.environ.get("SIM_SEED", "0")) or random.randrange(1, 10**9)
    race_seconds = 0.0 if args.fast else float(os.environ.get("SIM_RACE_SECONDS", "30"))
    pause = 0.0 if args.fast else float(os.environ.get("SIM_PAUSE_SECONDS", "15"))
    races = 1 if args.once else int(os.environ.get("SIM_RACES", "0"))

    # Кожен запуск — свої таймери й перегони, щоб не конфліктувати з даними минулих запусків.
    run_id = datetime.now(timezone.utc).strftime("%m%d%H%M%S") + secrets.token_hex(1)
    club = Club(seed=seed, run_id=run_id)
    rng = random.Random(seed + 1)
    log.info("старт: run_id=%s seed=%s app=%s", run_id, seed, url)

    ok = True
    with httpx.Client(base_url=url, timeout=10) as client:
        wait_for_app(client)
        n = 0
        while races == 0 or n < races:
            n += 1
            scenario = club.next_race(n)
            log.info("перегони %s: %d птахів записано", scenario.race_id, len(scenario.race_event["entries"]))
            schedule = build_schedule(scenario, rng, race_seconds)
            for note in scenario.notes:
                log.info("   %s", note)
            send(client, schedule, realtime=not args.fast)
            ok = verify(client, scenario) and ok
            ok = verify_integrity(client, club) and ok
            time.sleep(pause)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
