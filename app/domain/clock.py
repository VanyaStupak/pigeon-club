"""Справжній час подій таймера (ADR-0003).

Події одного таймера впорядковуємо за `seq`. Кожен `power_on` відкриває новий сегмент.
- Сегмент 0: годинник правильний, зсув 0 (навіть якщо `clock_check` каже інше — це
  аномалія для звіту про мухлювання, а не для результатів; припущення A9).
- Сегмент k ≥ 1: зсув = true_time − clock з першого `clock_check` сегмента (A6, A8).
- Сегмент без звірки: зсув невідомий. Але події йдуть у реальному часі в порядку `seq`,
  тому зсув обмежений сусідніми сегментами з відомим часом. Повертаємо межі, а не здогадку.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from app.domain.models import ResolvedEvent, TimeRange, TimerEvent


def split_segments(events: Iterable[TimerEvent]) -> list[list[TimerEvent]]:
    """Дедуплікація за seq (перша подія виграє) і розбиття на сегменти за power_on."""
    by_seq: dict[int, TimerEvent] = {}
    for e in events:
        by_seq.setdefault(e.seq, e)
    segments: list[list[TimerEvent]] = [[]]
    for seq in sorted(by_seq):
        e = by_seq[seq]
        if e.type == "power_on":
            segments.append([])
        segments[-1].append(e)
    return segments


def segment_offset(index: int, segment: list[TimerEvent]) -> timedelta | None:
    if index == 0:
        return timedelta(0)
    for e in segment:
        if e.type == "clock_check" and e.true_time is not None:
            return e.true_time - e.clock
    return None


def resolve_timer(events: Iterable[TimerEvent]) -> list[ResolvedEvent]:
    """Справжній час кожної події одного таймера (у порядку seq)."""
    segments = split_segments(events)
    offsets = [segment_offset(i, seg) for i, seg in enumerate(segments)]

    def exact_times(i: int) -> list[datetime]:
        off = offsets[i]
        assert off is not None
        return [e.clock + off for e in segments[i]]

    def bound_before(i: int) -> datetime | None:
        for j in range(i - 1, -1, -1):
            if offsets[j] is not None and segments[j]:
                return max(exact_times(j))
        return None

    def bound_after(i: int) -> datetime | None:
        for j in range(i + 1, len(segments)):
            if offsets[j] is not None and segments[j]:
                return min(exact_times(j))
        return None

    resolved: list[ResolvedEvent] = []
    for i, seg in enumerate(segments):
        if not seg:
            continue
        off = offsets[i]
        if off is not None:
            for e in seg:
                t = e.clock + off
                resolved.append(ResolvedEvent(e, i, TimeRange(t, t)))
            continue

        lo, hi = bound_before(i), bound_after(i)
        clocks = [e.clock for e in seg]
        off_min = lo - min(clocks) if lo is not None else None
        off_max = hi - max(clocks) if hi is not None else None
        for e in seg:
            resolved.append(
                ResolvedEvent(
                    e,
                    i,
                    TimeRange(
                        e.clock + off_min if off_min is not None else None,
                        e.clock + off_max if off_max is not None else None,
                    ),
                )
            )
    return resolved
