"""Фальшивый каталог реальных систем для тестов (без сети).

Настоящий каталог — ответы Spansh о реально открытых системах: точки в нём
расположены нерегулярно. Тестовый каталог повторяет это свойство: по одной
детерминированно «дрожащей» точке на ячейку 12 ly. Память не растёт — точки
считаются на лету в нужном шаре, а не строятся сеткой целиком.
"""
from __future__ import annotations

import math
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import syscatalog  # noqa: E402

# размер ячейки: точка на ячейку, положение внутри — псевдослучайное
CELL = 12.0
_MASK = 0xFFFFFFFF


def _fraction(seed: int, salt: int) -> float:
    value = (seed ^ (salt * 2654435761)) & _MASK
    value = (value * 22695477 + 1) & _MASK
    value ^= value >> 15
    return (value & _MASK) / float(1 << 32)


def _cell_point(i: int, j: int, k: int) -> tuple[float, float, float]:
    seed = (i * 73856093) ^ (j * 19349663) ^ (k * 83492791)
    seed &= _MASK
    return (
        (i + _fraction(seed, 1)) * CELL,
        (j + _fraction(seed, 2)) * CELL,
        (k + _fraction(seed, 3)) * CELL,
    )


def name_for(pos: tuple[float, float, float]) -> str:
    return f"Test Sector {pos[0]:.3f} {pos[1]:.3f} {pos[2]:.3f}"


def _cells(center: tuple[float, float, float], radius: float):
    lo = [int(math.floor((center[i] - radius) / CELL)) for i in range(3)]
    hi = [int(math.ceil((center[i] + radius) / CELL)) for i in range(3)]
    for i in range(lo[0], hi[0] + 1):
        for j in range(lo[1], hi[1] + 1):
            for k in range(lo[2], hi[2] + 1):
                yield _cell_point(i, j, k)


def fake_near(center, *, min_ly, max_ly, limit=200, allow_network=True, timeout=25.0):
    """«Реальные системы» в шаровом слое — детерминированно, без сети."""
    low, high = float(min_ly), float(max_ly)
    if high < low:
        low, high = high, low
    found = []
    for pos in _cells(center, high):
        dist = math.dist(pos, center)
        if dist < low - 1e-6 or dist > high + 1e-6:
            continue
        found.append(
            syscatalog.CatalogSystem(
                name=name_for(pos),
                pos=pos,
                address=abs(int(pos[0] * 31 + pos[1] * 7 + pos[2])) + 1,
            )
        )
    found.sort(key=lambda item: math.dist(item.pos, center), reverse=True)
    return found[: max(1, int(limit))]


def fake_lookup(name: str, *, allow_network: bool = True, timeout: float = 20.0):
    """В тестовом каталоге ищутся только имена этого каталога."""
    text = " ".join((name or "").split())
    if not text.startswith("Test Sector "):
        return None
    try:
        parts = [float(part) for part in text.split()[-3:]]
    except ValueError:
        return None
    pos = (parts[0], parts[1], parts[2])
    return syscatalog.CatalogSystem(name=name_for(pos), pos=pos, address=1)


@contextmanager
def offline_catalog():
    """Подменить каталог Spansh локальным генератором на время теста."""
    with mock.patch.object(syscatalog, "near", side_effect=fake_near), mock.patch.object(
        syscatalog, "lookup", side_effect=fake_lookup
    ), mock.patch.object(syscatalog, "_flush", return_value=None), mock.patch.object(
        syscatalog, "_compact_if_needed", return_value=None
    ):
        yield
