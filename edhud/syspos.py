"""Точные XYZ систем: кэш на диске + EDSM, procgen — только запасной вариант.

Почему так: алгоритм `procgen`/ED-Procgen_ID64-XYZ считает позицию внутри
бокселя по RNG, и в части случаев (≈5–8 % систем, особенно при неизвестном
занятом родительском боксе) он ошибается на десятки ly. Для прыжка носителя
этого хватает, чтобы «499.7 ly» оказалось реальными 507 ly. Поэтому координаты
берём из EDSM (`/api-v1/systems`, пачкой), кэшируем на диск навсегда, а
procgen остаётся приблизительной подсказкой, если сети/EDSM нет.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import config, galaxy

EDSM_SYSTEMS = "https://www.edsm.net/api-v1/systems"
USER_AGENT = "EDHUD/1.2 (+local overlay, python-urllib)"
BATCH_SIZE = 20
CACHE_MAX_AGE = 60 * 60 * 24 * 90  # квартал: координаты систем не меняются


def cache_path() -> Path:
    return config.app_dir() / "system_xyz.json"


def _load() -> dict[str, list[float]]:
    try:
        data = json.loads(cache_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return {}
    out: dict[str, list[float]] = {}
    if not isinstance(data, dict):
        return out
    for key, value in data.items():
        if not isinstance(key, str) or not isinstance(value, list) or len(value) < 3:
            continue
        try:
            out[key] = [float(value[0]), float(value[1]), float(value[2])]
        except (TypeError, ValueError):
            continue
    return out


def _save(data: dict[str, list[float]]) -> None:
    path = cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def _key(name: str) -> str:
    return " ".join((name or "").split()).casefold()


def lookup_many(
    names: list[str], *, use_edsm: bool = False, timeout: float = 12.0
) -> dict[str, tuple[float, float, float]]:
    """Координаты из кэша; недостающие — из EDSM только при ``use_edsm=True``."""
    wanted = []
    seen: set[str] = set()
    for name in names:
        key = _key(name)
        if key and key not in seen:
            seen.add(key)
            wanted.append(name)
    if not wanted:
        return {}

    cache = _load()
    found: dict[str, tuple[float, float, float]] = {}
    missing: list[str] = []
    for name in wanted:
        cached = cache.get(_key(name))
        if cached:
            found[_key(name)] = (cached[0], cached[1], cached[2])
        else:
            missing.append(name)

    if not use_edsm:
        return found

    fetched = 0
    for start in range(0, len(missing), BATCH_SIZE):
        chunk = missing[start : start + BATCH_SIZE]
        rows = _edsm(chunk, timeout=timeout)
        for name, pos in rows.items():
            cache[_key(name)] = [pos[0], pos[1], pos[2]]
            found[_key(name)] = pos
            fetched += 1
    if fetched:
        _save(cache)
    return found


def _edsm(names: list[str], *, timeout: float) -> dict[str, tuple[float, float, float]]:
    params: list[tuple[str, str]] = [("systemName[]", name) for name in names]
    params.append(("showCoordinates", "1"))
    url = EDSM_SYSTEMS + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, list):
        return {}
    out: dict[str, tuple[float, float, float]] = {}
    for row in data:
        if not isinstance(row, dict):
            continue
        name = row.get("name")
        coords = row.get("coords")
        if not isinstance(name, str) or not isinstance(coords, dict):
            continue
        try:
            out[name] = (float(coords["x"]), float(coords["y"]), float(coords["z"]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def accurate_position(
    name: str,
    address: int | None = None,
    *,
    use_edsm: bool = False,
    timeout: float = 12.0,
) -> tuple[tuple[float, float, float] | None, str]:
    """Координаты и происхождение: ``edsm`` | ``cache`` | ``procgen`` | ``approx`` | ``none``.

    По умолчанию EDSM **не** спрашиваем: сначала кэш (журнал игры и прошлые
    ответы EDSM), затем собственный расчёт по id64. ``use_edsm=True`` — галочка
    «координаты из EDSM», тогда сеть разрешена и её ответ попадает в кэш.
    """
    key = _key(name)
    if not key:
        return None, "none"
    cache = _load()
    cached = cache.get(key)
    if cached:
        return (cached[0], cached[1], cached[2]), "cache"
    if use_edsm:
        remote = _edsm([name], timeout=timeout)
        for found_name, pos in remote.items():
            if _key(found_name) == key:
                cache[key] = [pos[0], pos[1], pos[2]]
                _save(cache)
                return pos, "edsm"
    pos, kind = galaxy.id64_position_kind(address)
    if pos is None:
        return None, "none"
    return (float(pos[0]), float(pos[1]), float(pos[2])), kind


def remember(name: str, pos: tuple[float, float, float]) -> None:
    """Записать точные координаты (например, из журнала игры) в кэш."""
    key = _key(name)
    if not key or not pos:
        return
    cache = _load()
    value = [float(pos[0]), float(pos[1]), float(pos[2])]
    if cache.get(key) == value:
        return
    cache[key] = value
    _save(cache)
