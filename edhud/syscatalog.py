"""Каталог реальных систем для прыжков флотоносца (Spansh).

Прыжок носителя возможен только в существующую систему. Боксельная сетка
procgen даёт *возможные* имена (`Eord Prau CU-O a46-15` и т. п.), которых в игре
может не быть вовсе — такой маршрут бесполезен. Поэтому промежуточные точки
маршрута берутся из `/api/systems/search` Spansh: это системы, известные EDDN,
с точными координатами.

Про память и скорость (это важно, здесь раньше были тормоза):

* системы хранятся в `spansh_systems.jsonl` — дозапись строк, а не перезапись
  всего файла: каждая найденная система добавляется одной строкой;
* поиск в кэше идёт по пространственному индексу (сетка 100 ly), а не полным
  перебором всех систем на каждый прыжок;
* кратковременный кэш ответов ограничен по размеру;
* число систем в памяти ограничено, старые вытесняются.
"""
from __future__ import annotations

import heapq
import itertools
import json
import math
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import config

SEARCH_URL = "https://spansh.co.uk/api/systems/search"
USER_AGENT = "EDHUD/1.14 (+local overlay, python-urllib)"
# журнал дозаписи; компактируется в тот же файл при переполнении
CACHE_FILE = "spansh_systems.jsonl"
# один ответ Spansh отдаёт не больше нескольких сотен строк
MAX_PAGE = 500
# столько секунд держим свежий ответ в памяти (пересчёт маршрута — мгновенно)
RECENT_TTL = 300.0
# ограничения памяти: ответы в RECENT и систем в кэше
RECENT_MAX = 48
# 30 000 систем ≈ 10–12 МБ в памяти; старые вытесняются
CACHE_MAX = 30_000
# вытесняем пачкой, чтобы не пересобирать индекс на каждой вставке
EVICT_BATCH = 2_000
# если в кэше уже столько кандидатов слоя — сеть не нужна вовсе
CACHE_ENOUGH = 25
# компактируем журнал, когда он вырос вдвое против живых записей
COMPACT_FACTOR = 2
# не чаще одного сброса на диск раз в столько секунд
FLUSH_INTERVAL = 10.0
# размер ячейки пространственного индекса (ly)
CELL = 100.0


class CatalogUnavailable(RuntimeError):
    """Spansh не ответил или ответил ошибкой."""


@dataclass(frozen=True)
class CatalogSystem:
    """Реальная система: имя, точные XYZ, id64."""

    name: str
    pos: tuple[float, float, float]
    address: int | None = None
    needs_permit: bool = False


_CACHE: dict[str, CatalogSystem] | None = None
_INDEX: dict[tuple[int, int, int], list[CatalogSystem]] | None = None
_PENDING: list[CatalogSystem] = []
_DIRTY = False
_LAST_FLUSH = 0.0
_RECENT: dict[tuple, tuple[float, list[CatalogSystem]]] = {}
# id64 систем, которых в каталоге заведомо нет: не спрашиваем повторно
_MISSING: set[str] = set()
# расчёт маршрута идёт в фоновом потоке, save() — из UI: доступ к кэшу и
# журналу синхронизируем, чтобы не порвать файл и не уронить программу
_LOCK = threading.RLock()


def _key(name: str) -> str:
    return " ".join((name or "").split()).casefold()


def cache_path() -> Path:
    return config.app_dir() / CACHE_FILE


def _cell(pos: tuple[float, float, float]) -> tuple[int, int, int]:
    return (
        int(math.floor(pos[0] / CELL)),
        int(math.floor(pos[1] / CELL)),
        int(math.floor(pos[2] / CELL)),
    )


def _as_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _from_dict(row) -> CatalogSystem | None:
    if not isinstance(row, dict):
        return None
    name = str(row.get("name") or "").strip()
    pos = row.get("pos")
    if not name or not isinstance(pos, list) or len(pos) < 3:
        return None
    try:
        x, y, z = float(pos[0]), float(pos[1]), float(pos[2])
    except (TypeError, ValueError):
        return None
    return CatalogSystem(
        name=name,
        pos=(x, y, z),
        address=_as_int(row.get("id64")),
        needs_permit=bool(row.get("permit")),
    )


def _load() -> dict[str, CatalogSystem]:
    """Прочитать журнал систем (последняя запись по имени выигрывает)."""
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    out: dict[str, CatalogSystem] = {}
    path = cache_path()
    try:
        with path.open("r", encoding="utf-8", errors="replace") as source:
            for line in source:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                system = _from_dict(row)
                if system is not None:
                    out[_key(system.name)] = system
    except OSError:
        pass
    _CACHE = out
    return out


def _index() -> dict[tuple[int, int, int], list[CatalogSystem]]:
    global _INDEX
    if _INDEX is None:
        cells: dict[tuple[int, int, int], list[CatalogSystem]] = {}
        for system in _load().values():
            cells.setdefault(_cell(system.pos), []).append(system)
        _INDEX = cells
    return _INDEX


def _index_add(system: CatalogSystem) -> None:
    if _INDEX is not None:
        _INDEX.setdefault(_cell(system.pos), []).append(system)


def _evict_if_needed() -> None:
    """Не даём кэшу расти бесконечно: выкидываем самые старые записи пачкой.

    Важно: вытесняем сразу крупной пачкой, а не по одной записи — иначе индекс
    пересобирался бы на каждой вставке и всё превращалось в квадратичное время.
    """
    global _INDEX
    cache = _load()
    if len(cache) <= CACHE_MAX:
        return
    drop = len(cache) - CACHE_MAX + EVICT_BATCH
    # ключи собираем заранее (dict нельзя менять во время обхода), но только
    # нужное количество — без полного списка на 30 000 строк при каждом сбросе
    keys = list(itertools.islice(cache, drop))
    for key in keys:
        cache.pop(key, None)
    _INDEX = None  # индекс пересоберём лениво, один раз на пачку


def _flush(force: bool = False) -> None:
    """Дописать новые системы в журнал (дозапись, без перезаписи всего файла)."""
    global _DIRTY, _LAST_FLUSH, _PENDING
    with _LOCK:
        if not _PENDING and not _DIRTY:
            return
        now = time.time()
        if not force and now - _LAST_FLUSH < FLUSH_INTERVAL:
            return
        path = cache_path()
        pending, _PENDING = _PENDING, []
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if pending:
                with path.open("a", encoding="utf-8") as out:
                    for system in pending:
                        out.write(
                            json.dumps(
                                {
                                    "name": system.name,
                                    "pos": list(system.pos),
                                    "id64": system.address,
                                    "permit": system.needs_permit,
                                },
                                ensure_ascii=False,
                            )
                            + "\n"
                        )
            _LAST_FLUSH = now
            _DIRTY = False
            _compact_if_needed(path)
        except OSError:
            return


def _compact_if_needed(path: Path) -> None:
    """Переписать журнал, только если в нём много дублей.

    Важно: проверка строго по отношению «строк к живым системам». Раньше любое
    превышение 5000 строк или 1.5 МБ запускало полную перезапись файла на
    каждом сбросе — лишняя нагрузка на диск каждые 10 секунд.
    """
    cache = _load()
    try:
        lines = 0
        with path.open("r", encoding="utf-8", errors="replace") as source:
            for _line in source:
                lines += 1
    except OSError:
        return
    if lines < max(2000, len(cache) * COMPACT_FACTOR):
        return
    tmp = path.with_suffix(".tmp")
    try:
        with tmp.open("w", encoding="utf-8") as out:
            for system in cache.values():
                out.write(
                    json.dumps(
                        {
                            "name": system.name,
                            "pos": list(system.pos),
                            "id64": system.address,
                            "permit": system.needs_permit,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        tmp.replace(path)
    except OSError:
        pass


def save(force: bool = True) -> None:
    """Сбросить накопленные системы на диск (вызывается при закрытии)."""
    _flush(force=force)


def remember(system: CatalogSystem) -> None:
    """Записать систему в кэш (например, координаты из журнала игры)."""
    global _DIRTY
    key = _key(system.name)
    if not key:
        return
    with _LOCK:
        cache = _load()
        if cache.get(key) == system:
            return
        cache[key] = system
        _PENDING.append(system)
        _DIRTY = True
        _index_add(system)
        _evict_if_needed()


def known_count() -> int:
    """Сколько систем уже в локальном кэше (для статуса/диагностики)."""
    return len(_load())


def clear_recent() -> None:
    """Сбросить кратковременный кэш ответов (для тестов)."""
    _RECENT.clear()


def reload() -> None:
    """Перечитать кэш с диска, отбросив несохранённое (для тестов)."""
    global _CACHE, _INDEX, _PENDING, _DIRTY
    with _LOCK:
        # НЕ сохраняем: иначе отложенные записи уедут в новый путь кэша
        _CACHE = None
        _INDEX = None
        _PENDING = []
        _DIRTY = False
        _MISSING.clear()


def _recent_get(key):
    stamped = _RECENT.get(key)
    if stamped is None:
        return None
    if time.time() - stamped[0] >= RECENT_TTL:
        _RECENT.pop(key, None)
        return None
    return stamped[1]


def _recent_put(key, systems: list[CatalogSystem]) -> None:
    if len(_RECENT) >= RECENT_MAX:
        oldest = min(_RECENT, key=lambda k: _RECENT[k][0])
        _RECENT.pop(oldest, None)
    _RECENT[key] = (time.time(), systems)


def _row_system(row) -> CatalogSystem | None:
    if not isinstance(row, dict):
        return None
    name = str(row.get("name") or "").strip()
    if not name:
        return None
    x, y, z = _as_float(row.get("x")), _as_float(row.get("y")), _as_float(row.get("z"))
    if x is None or y is None or z is None:
        return None
    return CatalogSystem(
        name=name,
        pos=(x, y, z),
        address=_as_int(row.get("id64")),
        needs_permit=bool(row.get("needs_permit") or row.get("known_permit")),
    )


def _post(payload: dict, *, timeout: float) -> list[dict]:
    request = urllib.request.Request(
        SEARCH_URL,
        data=json.dumps(payload).encode(),
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise CatalogUnavailable(f"Spansh недоступен: {exc}") from exc
    if not isinstance(data, dict):
        raise CatalogUnavailable("Spansh вернул неожиданный ответ")
    rows = data.get("results")
    return rows if isinstance(rows, list) else []


def lookup(name: str, *, allow_network: bool = True, timeout: float = 20.0) -> CatalogSystem | None:
    """Система по точному имени: кэш, затем Spansh. None — такой системы нет."""
    key = _key(name)
    if not key:
        return None
    cached = _load().get(key)
    if cached is not None:
        return cached
    if not allow_network or key in _MISSING:
        return None
    rows = _post({"filters": {"name": {"value": name}}, "size": 20, "page": 0}, timeout=timeout)
    for row in rows:
        system = _row_system(row)
        if system is not None and _key(system.name) == key:
            remember(system)
            _flush()
            return system
    # запоминаем отсутствие: иначе каждый прыжок снова и снова спрашивает Spansh
    with _LOCK:
        if len(_MISSING) < 5000:
            _MISSING.add(key)
    return None


def _distance(pos, center) -> float:
    return math.dist(pos, center)


def _from_cache(center, low: float, high: float, limit: int) -> list[CatalogSystem]:
    """Системы из кэша в слое — по ячейкам индекса внутри bbox центра.

    Перебираем не весь индекс и не «куб ячеек целиком» (раньше на слое 499 ly
    это были сотни тысяч кортежей на каждый прыжок — отсюда тормоза и рост
    памяти), а только непустые ячейки индекса в габаритах слоя: это обычные
    обращения к словарю без лишних выделений памяти.

    Раньше здесь же сортировался весь найденный список (тысячи систем на слой),
    хотя нужны только ``limit`` ближайших — сортируем частично.
    """
    index = _index()
    if not index:
        return []
    cx, cy, cz = center
    reach = high + CELL
    lo_cell = _cell((cx - reach, cy - reach, cz - reach))
    hi_cell = _cell((cx + reach, cy + reach, cz + reach))
    found: list[CatalogSystem] = []
    for ix in range(lo_cell[0], hi_cell[0] + 1):
        for iy in range(lo_cell[1], hi_cell[1] + 1):
            for iz in range(lo_cell[2], hi_cell[2] + 1):
                systems = index.get((ix, iy, iz))
                if not systems:
                    continue
                for system in systems:
                    dist = _distance(system.pos, center)
                    if low - 1e-6 <= dist <= high + 1e-6:
                        found.append(system)
    if not found:
        return []
    # ближайшие к точке поиска — первыми (они и есть лучшие кандидаты)
    keep = max(1, int(limit))
    if len(found) > keep:
        found = heapq.nsmallest(keep, found, key=lambda item: _distance(item.pos, center))
    else:
        found.sort(key=lambda item: _distance(item.pos, center))
    return found


def _fetch_near(center, low: float, high: float, limit: int, *, timeout: float) -> list[CatalogSystem]:
    size = max(10, min(int(limit), MAX_PAGE))
    # Spansh сравнивает расстояния целыми числами: берём границы внутрь слоя,
    # иначе строки «чуть дальше» занимают всю выдачу и слой кажется пустым.
    lo_int = int(math.floor(low))
    hi_int = max(lo_int + 1, int(math.floor(high)))
    payload = {
        "filters": {"distance": {"min": str(lo_int), "max": str(hi_int)}},
        "sort": [{"distance": {"direction": "desc"}}],
        "size": size,
        "page": 0,
        "reference_coords": {"x": center[0], "y": center[1], "z": center[2]},
    }
    key = (round(center[0], 1), round(center[1], 1), round(center[2], 1), lo_int, hi_int)
    cached_answer = _recent_get(key)
    if cached_answer is not None:
        return cached_answer
    rows = _post(payload, timeout=timeout)
    systems: list[CatalogSystem] = []
    for row in rows:
        system = _row_system(row)
        if system is None:
            continue
        dist = _distance(system.pos, center)
        if not (low - 1e-6 <= dist <= high + 1e-6):
            continue
        remember(system)
        systems.append(system)
    systems.sort(key=lambda item: _distance(item.pos, center), reverse=True)
    _recent_put(key, systems)
    _flush()
    return systems


def near(
    center: tuple[float, float, float],
    *,
    min_ly: float,
    max_ly: float,
    limit: int = 200,
    allow_network: bool = True,
    timeout: float = 25.0,
) -> list[CatalogSystem]:
    """Реальные системы в шаровом слое ``min_ly…max_ly`` вокруг ``center``.

    Сеть: один POST в Spansh; при ошибке отдаём то, что уже есть в кэше (если
    там пусто — бросаем `CatalogUnavailable`).
    """
    try:
        cx, cy, cz = float(center[0]), float(center[1]), float(center[2])
    except (TypeError, ValueError, IndexError):
        return []
    low, high = float(min_ly), float(max_ly)
    if high < low:
        low, high = high, low
    with _LOCK:
        cached = _from_cache((cx, cy, cz), low, high, limit)
    if not allow_network:
        return cached
    # в кэше уже достаточно вариантов слоя — сеть не трогаем (быстро и офлайн)
    if len(cached) >= min(CACHE_ENOUGH, limit):
        return cached
    try:
        fetched = _fetch_near((cx, cy, cz), low, high, limit, timeout=timeout)
    except CatalogUnavailable:
        # сеть отвалилась — работаем на том, что уже в кэше
        if cached:
            return cached
        raise
    if not fetched:
        return cached
    merged: dict[str, CatalogSystem] = {_key(item.name): item for item in cached}
    for item in fetched:
        merged[_key(item.name)] = item
    result = list(merged.values())
    result.sort(key=lambda item: _distance(item.pos, (cx, cy, cz)))
    return result[: max(1, int(limit))]
