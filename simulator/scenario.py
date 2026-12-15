"""Генератор сезону: клуб, перегони, події таймерів і еталонні відповіді.

Симулятор знає «правду» (справжній час кожного заходу), тому може сам сказати, якою має бути
відповідь застосунку. Еталон рахується незалежно від `app/domain` — інакше перевірка була б
порівнянням коду з самим собою.

Що відтворює (кожне — факт із протоколу):
- заходи до випуску, повторні заходи, птахи не з перегонів;
- вимкнення світла: `power_on` зі скинутим годинником, пізніше `clock_check`;
- загублене кільце після реєстрації: заходи з новим кільцем, `ring_replaced`
  вчасно / із запізненням / ніколи;
- птахи, що не долетіли;
- (опційно) таймер-«мухляр»: тихо переводить годинник назад, суддя це помічає на звірці.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

SEASON_START = datetime(2026, 4, 5, tzinfo=timezone.utc)
CLOCK_RESET = datetime(2000, 1, 1, tzinfo=timezone.utc)  # куди скидається годинник

ReplacementMode = Literal["prompt", "late", "forgotten"]


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Bird:
    ring: str
    loft: str
    base_speed: float  # м/хв
    racing: bool = True


@dataclass
class Timer:
    timer_id: str
    loft: str
    seq: int = 0
    shift: timedelta = timedelta(0)  # clock − справжній час
    had_outage: bool = False
    cheater: bool = False


@dataclass
class TimerEventPlan:
    """Подія таймера + що про неї знає симулятор."""

    payload: dict
    true_time: datetime
    visible_time: datetime | None  # час, який має «побачити» застосунок за протоколом


@dataclass
class RaceScenario:
    race_id: str
    race_event: dict
    timer_events: dict[str, list[TimerEventPlan]]  # timer_id -> події в порядку seq
    replacements: list[tuple[dict, ReplacementMode]]
    expected: list[dict]  # [{"ring", "speed_m_per_min"}] — еталонна відповідь
    notes: list[str] = field(default_factory=list)


def expected_speed(distance_m: int, release: datetime, arrived: datetime) -> Decimal:
    seconds = int((arrived - release).total_seconds())
    return (Decimal(distance_m) * 60 / Decimal(seconds)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


class Club:
    def __init__(
        self,
        seed: int,
        run_id: str,
        lofts: int = 8,
        with_cheater: bool = True,
    ) -> None:
        self.rng = random.Random(seed)
        self.run_id = run_id
        self.lofts = [f"L{i:02d}" for i in range(1, lofts + 1)]
        self.birds: list[Bird] = []
        n = 0
        for loft in self.lofts:
            for _ in range(self.rng.randint(3, 5)):
                n += 1
                self.birds.append(Bird(f"UA-26-{n:04d}", loft, self.rng.uniform(950, 1400)))
            for _ in range(self.rng.randint(1, 2)):  # молодняк, не літає в перегонах
                n += 1
                self.birds.append(Bird(f"UA-26-{n:04d}", loft, 0, racing=False))
        # Новий запуск симулятора = нові таймери в клубі: seq і стан годинника з нуля.
        self.timers = {loft: Timer(f"T-{run_id}-{loft}", loft) for loft in self.lofts}
        if with_cheater:
            self.timers[self.lofts[2]].cheater = True
        self._new_rings = 0

    # ------------------------------------------------------------------ перегони
    def next_race(self, n: int) -> RaceScenario:
        rng = self.rng
        notes: list[str] = []
        race_id = f"{self.run_id}-R{n:02d}"
        release = SEASON_START + timedelta(days=7 * n, hours=6, minutes=rng.randint(0, 90))
        distances = {loft: rng.randint(60_000, 300_000) for loft in self.lofts}
        weather = rng.uniform(0.8, 1.15)

        # Реєстрація: кільця на момент запису.
        entrants = [b for b in self.birds if b.racing and rng.random() < 0.9]
        entries = [{"ring": b.ring, "loft_id": b.loft} for b in entrants]
        entry_ring = {id(b): b.ring for b in entrants}

        # Кільце загубили після реєстрації: заходи будуть з новим кільцем.
        replacements: list[tuple[dict, ReplacementMode]] = []
        forgotten: set[int] = set()
        for b in entrants:
            if rng.random() < 0.08:
                self._new_rings += 1
                new_ring = f"UA-26-{self.run_id}-{self._new_rings:03d}"
                mode: ReplacementMode = rng.choices(["prompt", "late", "forgotten"], [5, 3, 2])[0]
                replacements.append(
                    ({"type": "ring_replaced", "old_ring": b.ring, "new_ring": new_ring}, mode)
                )
                notes.append(f"кільце {b.ring}→{new_ring} ({mode})")
                if mode == "forgotten":
                    forgotten.add(id(b))
                b.ring = new_ring

        # Справжні заходи після випуску.
        arrivals: dict[str, list[tuple[datetime, Bird]]] = {loft: [] for loft in self.lofts}
        lost: set[int] = set()
        for b in entrants:
            if rng.random() < 0.08:
                lost.add(id(b))
                continue
            speed = b.base_speed * weather * rng.uniform(0.9, 1.1)
            t = release + timedelta(seconds=int(distances[b.loft] / speed * 60))
            arrivals[b.loft].append((t, b))
            if rng.random() < 0.3:  # вийшов і зайшов ще раз
                arrivals[b.loft].append((t + timedelta(minutes=rng.randint(1, 40)), b))
        for b in self.birds:
            if not b.racing and rng.random() < 0.5:  # птах не з перегонів теж заходить
                arrivals[b.loft].append((release + timedelta(minutes=rng.randint(10, 300)), b))
        for loft in self.lofts:  # заходи до випуску
            loft_birds = [b for b in self.birds if b.loft == loft]
            for _ in range(rng.randint(0, 2)):
                b = rng.choice(loft_birds)
                arrivals[loft].append((release - timedelta(minutes=rng.randint(5, 180)), b))

        timer_events: dict[str, list[TimerEventPlan]] = {}
        first_visible: dict[int, datetime] = {}
        for loft in self.lofts:
            timer = self.timers[loft]
            plans = self._timer_day(timer, race_id, release, arrivals[loft], notes)
            timer_events[timer.timer_id] = plans
            for p in plans:
                if p.payload["type"] != "arrival" or p.visible_time is None:
                    continue
                if p.visible_time <= release:
                    continue
                bird = p.payload["_bird"]
                key = id(bird)
                if key not in first_visible or p.visible_time < first_visible[key]:
                    first_visible[key] = p.visible_time
            for p in plans:
                p.payload.pop("_bird", None)

        expected = []
        for b in entrants:
            key = id(b)
            if key in lost or key in forgotten or key not in first_visible:
                continue
            speed = expected_speed(distances[b.loft], release, first_visible[key])
            expected.append({"ring": entry_ring[key], "speed_m_per_min": speed})
        expected.sort(key=lambda r: (-r["speed_m_per_min"], r["ring"]))
        expected = [{"ring": r["ring"], "speed_m_per_min": float(r["speed_m_per_min"])} for r in expected]

        race_event = {
            "type": "race",
            "race_id": race_id,
            "release_at": iso(release),
            "entries": entries,
            "distances_m": distances,
        }
        return RaceScenario(race_id, race_event, timer_events, replacements, expected, notes)

    # ------------------------------------------------------------- день таймера
    def _timer_day(
        self,
        timer: Timer,
        race_id: str,
        release: datetime,
        arrivals: list[tuple[datetime, Bird]],
        notes: list[str],
    ) -> list[TimerEventPlan]:
        rng = self.rng
        # (справжній час, вид, птах)
        raw: list[tuple[datetime, str, Bird | None]] = [(t, "arrival", b) for t, b in arrivals]
        last = max((t for t, _ in arrivals), default=release)

        if timer.cheater and timer.shift == timedelta(0):
            # Тихо переводить годинник на 3 хв назад: птахи «прилітають» раніше.
            raw.append((release - timedelta(hours=3), "cheat", None))
            raw.append((last + timedelta(minutes=30), "clock_check", None))
            notes.append(f"{timer.timer_id}: мухлює, годинник −3 хв")
        elif not timer.cheater and rng.random() < 0.3:
            outage = release + timedelta(minutes=rng.randint(-30, int((last - release).total_seconds() // 60) + 10))
            check = outage + timedelta(minutes=rng.randint(5, 240))
            raw.append((outage, "power_on", None))
            raw.append((check, "clock_check", None))
            notes.append(f"{timer.timer_id}: світло вимикалось о {iso(outage)}, звірка о {iso(check)}")
        elif rng.random() < 0.2:
            raw.append((last + timedelta(minutes=20), "clock_check", None))  # планова звірка

        # Стабільний порядок: за часом, power_on раніше за заходи в ту саму секунду.
        order = {"cheat": 0, "power_on": 1, "arrival": 2, "clock_check": 3}
        raw.sort(key=lambda x: (x[0], order[x[1]]))

        plans: list[TimerEventPlan] = []
        for true_time, kind, bird in raw:
            if kind == "cheat":
                timer.shift = timedelta(minutes=-3)
                continue
            if kind == "power_on":
                timer.shift = CLOCK_RESET - true_time
                timer.had_outage = True
            timer.seq += 1
            clock = true_time + timer.shift
            payload: dict = {"type": kind, "timer_id": timer.timer_id, "seq": timer.seq, "clock": iso(clock)}
            if kind == "arrival":
                assert bird is not None
                payload.update(race_id=race_id, ring=bird.ring, _bird=bird)
            if kind == "clock_check":
                payload["true_time"] = iso(true_time)
            # За протоколом: до першого power_on час = clock; після — clock + зсув зі звірки,
            # а звірки симулятор робить чесні, тож це справжній час.
            visible = true_time if timer.had_outage else clock
            plans.append(TimerEventPlan(payload, true_time, visible))
        return plans
