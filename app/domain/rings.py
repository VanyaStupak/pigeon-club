"""Кільця: птах може мати кілька кілець за життя (ring_replaced).

`ring_replaced` не має часу, тому трактуємо її як «це той самий птах» і будуємо класи
еквівалентності (union-find). Порядок надходження подій неважливий (припущення A12).
"""

from __future__ import annotations

from collections.abc import Iterable

from app.domain.models import RingReplacement


class RingRegistry:
    def __init__(self, replacements: Iterable[RingReplacement] = ()) -> None:
        self._parent: dict[str, str] = {}
        for r in replacements:
            self._union(r.old_ring, r.new_ring)

    def canonical(self, ring: str) -> str:
        """Представник класу кільця (однаковий для всіх кілець одного птаха)."""
        parent = self._parent.get(ring, ring)
        if parent == ring:
            return ring
        root = self.canonical(parent)
        self._parent[ring] = root
        return root

    def _union(self, a: str, b: str) -> None:
        ra, rb = self.canonical(a), self.canonical(b)
        if ra != rb:
            # Детермінований корінь — незалежно від порядку подій.
            lo, hi = sorted((ra, rb))
            self._parent[hi] = lo
            self._parent.setdefault(lo, lo)
