"""Суперечка «чия голубʼятня мухлює з часом» (ADR-0004).

Кожне правило спирається на факт протоколу. «Підозрілий» — протокол порушено, і це не пояснити
збоєм обладнання. «Попередження» — привід придивитися, але не звинувачення.
Звіт не змінює `GET …/results`: результати рахуються строго за протоколом.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Literal

from app.domain.clock import resolve_timer, segment_offset, split_segments
from app.domain.models import Race, TimerEvent

Severity = Literal["suspicious", "warning"]
Verdict = Literal["suspicious", "warning", "ok"]

# Суддя звіряє годинник вручну — дозволяємо похибку в секунду.
TOLERANCE = timedelta(seconds=1)


@dataclass(frozen=True)
class Finding:
    code: str
    severity: Severity
    message: str
    seq: int | None = None


@dataclass(frozen=True)
class TimerIntegrity:
    timer_id: str
    verdict: Verdict
    findings: list[Finding] = field(default_factory=list)
    events: int = 0
    outages: int = 0
    clock_checks: int = 0


def _fmt(d: timedelta) -> str:
    total = int(d.total_seconds())
    sign = "+" if total >= 0 else "−"
    total = abs(total)
    return f"{sign}{total // 3600:d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def _drift(clock_minus_true: timedelta) -> str:
    """Людською мовою: у який бік збитий годинник і кому це вигідно."""
    d = abs(clock_minus_true)
    if clock_minus_true < timedelta(0):
        return f"годинник відставав на {_fmt(d)[1:]} — птахи цього таймера виглядали швидшими"
    return f"годинник поспішав на {_fmt(d)[1:]} — птахи цього таймера виглядали повільнішими"


def analyze_timer(timer_id: str, events: Iterable[TimerEvent], races: Iterable[Race] = ()) -> TimerIntegrity:
    events = list(events)
    segments = split_segments(events)
    findings: list[Finding] = []

    for i, seg in enumerate(segments):
        checks = [e for e in seg if e.type == "clock_check" and e.true_time is not None]

        # 1. До першого вимкнення годинник мусить бути правильним.
        if i == 0:
            for c in checks:
                off = c.true_time - c.clock
                if abs(off) > TOLERANCE:
                    findings.append(Finding(
                        "wrong_clock_before_outage", "suspicious",
                        f"Світло не вимикалось, а на звірці {_drift(-off)}",
                        c.seq,
                    ))

        # 2. Годинник іде з правильною швидкістю → у межах сегмента зсув сталий.
        if i > 0 and len(checks) > 1:
            first = checks[0].true_time - checks[0].clock
            for c in checks[1:]:
                off = c.true_time - c.clock
                if abs(off - first) > TOLERANCE:
                    findings.append(Finding(
                        "offset_changed", "suspicious",
                        f"Без вимкнення світла зсув годинника змінився на {_fmt(off - first)}",
                        c.seq,
                    ))

        # 3. Без power_on годинник не може йти назад.
        for prev, cur in zip(seg, seg[1:]):
            if cur.clock < prev.clock:
                findings.append(Finding(
                    "clock_went_backwards", "suspicious",
                    f"Годинник пішов назад на {_fmt(prev.clock - cur.clock)} без вимкнення світла",
                    cur.seq,
                ))

        # 4. Заходи в сегменті без звірки — час не підтверджено.
        arrivals = [e for e in seg if e.type == "arrival"]
        if i > 0 and segment_offset(i, seg) is None and arrivals:
            findings.append(Finding(
                "unverified_arrivals", "warning",
                f"{len(arrivals)} заходів після вимкнення світла, а звірки ще не було — "
                "їхній час не підтверджено",
                seg[0].seq,
            ))

    # 5. Вимкнення світла під час перегонів.
    resolved = resolve_timer(events)
    race_by_id = {r.race_id: r for r in races}
    last_arrival: dict[str, object] = {}
    for r in resolved:
        e = r.event
        if e.type == "arrival" and e.race_id in race_by_id and r.time.exact is not None:
            prev = last_arrival.get(e.race_id)
            if prev is None or r.time.exact > prev:  # type: ignore[operator]
                last_arrival[e.race_id] = r.time.exact
    for r in resolved:
        if r.event.type != "power_on" or r.time.exact is None:
            continue
        for race_id, last in last_arrival.items():
            race = race_by_id[race_id]
            if race.release_at < r.time.exact < last:  # type: ignore[operator]
                findings.append(Finding(
                    "outage_during_race", "warning",
                    f"Світло вимикалось під час перегонів {race_id}",
                    r.event.seq,
                ))

    # 6. Пропуски в seq — таймер міг ще не надіслати частину подій.
    seqs = sorted({e.seq for e in events})
    missing = sum(b - a - 1 for a, b in zip(seqs, seqs[1:]) if b - a > 1)
    if missing:
        findings.append(Finding(
            "seq_gaps", "warning",
            f"Бракує {missing} подій за номерами seq — можливо, таймер ще не надіслав усе",
        ))

    severities = {f.severity for f in findings}
    verdict: Verdict = (
        "suspicious" if "suspicious" in severities else "warning" if severities else "ok"
    )
    return TimerIntegrity(
        timer_id=timer_id,
        verdict=verdict,
        findings=sorted(findings, key=lambda f: (f.severity != "suspicious", f.seq or 0)),
        events=len(seqs),
        outages=len(segments) - 1,
        clock_checks=sum(1 for s in segments for e in s if e.type == "clock_check"),
    )


def analyze_all(events: Iterable[TimerEvent], races: Iterable[Race] = ()) -> list[TimerIntegrity]:
    races = list(races)
    by_timer: dict[str, list[TimerEvent]] = defaultdict(list)
    for e in events:
        by_timer[e.timer_id].append(e)
    reports = [analyze_timer(t, evs, races) for t, evs in by_timer.items()]
    rank = {"suspicious": 0, "warning": 1, "ok": 2}
    return sorted(reports, key=lambda r: (rank[r.verdict], r.timer_id))
