"""Координаты процедурных систем Elite Dangerous (id64 / имя → XYZ).

Порт [ED-Procgen_ID64-XYZ](https://github.com/Intergalactic-Astronomical-Union/ED-Procgen_ID64-XYZ)
(`edcoords.py`, GPL-3.0). Таблицы — `data/procgen/`. Считает позицию внутри
бокселя; если placement зависит от неизвестного parent occupancy — бросает
`PlacementUnresolved` (вызывающий код откатывается к центру бокселя).
"""
from __future__ import annotations

import csv
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

NAME_PATTERN = re.compile(
    r"^(?P<sector>.+?)\s+(?P<box>[A-Z]{2}-[A-Z])\s+"
    r"(?P<mass>[a-h])(?:(?P<n1>\d+)-)?(?P<n2>\d+)$",
    re.I,
)

_PREFIXES = _INFIX_V = _INFIX_C = _SUFFIX_V = _SUFFIX_C = None
_MASSCODES = ""
_SEEDS: dict[str, int] = {}
_GALAXY_ORIGIN: tuple[int, int, int] = (0, 0, 0)
_TICKS_PER_LY = 32
_MINSTD_A = 48271
_MINSTD_M = 2147483647
_PLACEMENT_GRIDS: dict[int, int] = {}
_LOADED = False


class PlacementUnresolved(RuntimeError):
    """Координата зависит от неизвестного inherited parent placement."""


def data_dir() -> Path:
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle) / "data" / "procgen"
    return Path(__file__).resolve().parent.parent / "data" / "procgen"


def _ensure_loaded() -> None:
    global _PREFIXES, _INFIX_V, _INFIX_C, _SUFFIX_V, _SUFFIX_C, _MASSCODES
    global _SEEDS, _GALAXY_ORIGIN, _TICKS_PER_LY, _MINSTD_A, _MINSTD_M
    global _PLACEMENT_GRIDS, _LOADED
    if _LOADED:
        return
    root = data_dir()
    tables: dict[str, list[dict[str, str]]] = {}
    with (root / "galaxy_name_tables.csv").open(newline="", encoding="utf-8") as source:
        for row in csv.DictReader(source):
            tables.setdefault(row["table"], []).append(row)
    for rows in tables.values():
        rows.sort(key=lambda row: int(row["index"]))

    def weighted(name: str) -> list[tuple[str, int]]:
        return [(r["token"], int(r["cumulative"])) for r in tables[name]]

    def words(name: str) -> list[str]:
        return [r["token"] for r in tables[name]]

    _PREFIXES = weighted("prefix")
    _INFIX_V = weighted("infix_v")
    _INFIX_C = weighted("infix_c")
    _SUFFIX_V = words("suffix_v")
    _SUFFIX_C = words("suffix_c")
    _MASSCODES = "".join(words("masscode"))
    with (root / "seeds.csv").open(newline="", encoding="utf-8") as source:
        _SEEDS = {r["key"]: int(r["value"]) for r in csv.DictReader(source)}
    _GALAXY_ORIGIN = tuple(_SEEDS[f"galaxy_origin_{a}"] for a in "xyz")  # type: ignore[assignment]
    _TICKS_PER_LY = _SEEDS["ticks_per_ly"]
    _MINSTD_A = _SEEDS["rng_multiplier"]
    _MINSTD_M = _SEEDS["rng_modulus"]
    _PLACEMENT_GRIDS = {i: _SEEDS[f"grid_{mass}"] for i, mass in enumerate(_MASSCODES)}
    _LOADED = True


@dataclass(frozen=True)
class Address:
    id64: int
    mc: int
    xb: int
    yb: int
    zb: int
    n2: int

    @property
    def mass_code(self) -> str:
        _ensure_loaded()
        return _MASSCODES[self.mc]

    @property
    def boxel_size_ly(self) -> int:
        return 10 << self.mc

    @property
    def boxel_origin(self) -> tuple[float, float, float]:
        _ensure_loaded()
        size = self.boxel_size_ly
        return tuple(n * size - origin for n, origin in zip((self.xb, self.yb, self.zb), _GALAXY_ORIGIN))

    @property
    def base_id64(self) -> int:
        return pack_id64(self.mc, self.xb, self.yb, self.zb, 0)


def wang32(n: int) -> int:
    n &= 0xFFFFFFFF
    n = (n * 4097) & 0xFFFFFFFF
    n ^= n >> 22
    n = (n * 17) & 0xFFFFFFFF
    n ^= n >> 9
    n = (n * 1025) & 0xFFFFFFFF
    n ^= n >> 2
    n = (n * 129) & 0xFFFFFFFF
    return (n ^ (n >> 12)) & 0xFFFFFFFF


def wang64_to_32(n: int) -> int:
    n &= 0xFFFFFFFFFFFFFFFF
    n = (~n + (n << 18)) & 0xFFFFFFFFFFFFFFFF
    n ^= n >> 31
    n = (n * 21) & 0xFFFFFFFFFFFFFFFF
    n ^= n >> 11
    n = (n + (n << 6)) & 0xFFFFFFFFFFFFFFFF
    return (n ^ (n >> 22)) & 0xFFFFFFFF


def minstd_values(id64: int):
    _ensure_loaded()
    state = wang64_to_32(id64) % _MINSTD_M or 1
    while True:
        state = state * _MINSTD_A % _MINSTD_M
        yield state


def minstd_prefix(id64: int, count: int) -> list[int]:
    values = minstd_values(id64)
    return [next(values) for _ in range(count)]


def decode_id64(value: int) -> Address:
    if not 0 <= value < 1 << 64:
        raise ValueError("ID64 must be an unsigned 64-bit integer")
    mass = value & 7
    width = (1 << (14 - mass)) - 1
    z = (value >> 3) & width
    y = (value >> (17 - mass)) & ((1 << (13 - mass)) - 1)
    x = (value >> (30 - 2 * mass)) & width
    serial = value >> (44 - 3 * mass)
    return Address(value, mass, x, y, z, serial)


def pack_id64(mass: int, x: int, y: int, z: int, serial: int) -> int:
    if not 0 <= mass < 8:
        raise ValueError("mass code out of range")
    limit = 1 << (14 - mass)
    if not (
        0 <= x < limit
        and 0 <= z < limit
        and 0 <= y < limit // 2
        and 0 <= serial < (1 << (3 * mass + 11))
    ):
        raise ValueError("boxel index or sequence number out of range")
    return (
        mass
        | (z << 3)
        | (y << (17 - mass))
        | (x << (30 - 2 * mass))
        | (serial << (44 - 3 * mass))
    )


def gen_word(number: int) -> str:
    _ensure_loaded()
    result, choices = "", _PREFIXES
    while True:
        total = choices[-1][1]
        quotient, remainder = divmod(number, total)
        low, high = 0, len(choices)
        while low < high:
            middle = (low + high) // 2
            if choices[middle][1] <= remainder:
                low = middle + 1
            else:
                high = middle
        fragment, upper = choices[low]
        lower = choices[low - 1][1] if low else 0
        result += fragment
        number = remainder + quotient * (upper - lower) - lower
        vowel = fragment[0].lower() in "aeiou"
        suffixes = _SUFFIX_V if vowel else _SUFFIX_C
        if number < len(suffixes):
            return result + suffixes[number]
        choices = _INFIX_V if vowel else _INFIX_C


def sector_name(key: int) -> str:
    count = 1 + (wang32(key) % 2 if key >= 0x4000 else 0)
    words = [0] * count
    bits = [0] * count
    index = 0
    while key:
        words[index] |= (key & 1) << bits[index]
        bits[index] += 1
        key >>= 1
        index = (index + 1) % count
    return " ".join(gen_word(number) for number in words)


@lru_cache(maxsize=4096)
def matching_words(word: str, limit: int = 4096) -> tuple[int, ...]:
    return tuple(n for n in range(limit) if gen_word(n).casefold() == word.casefold())


def interleave_words(numbers: tuple[int, ...] | list[int]) -> int:
    bits = [0] * len(numbers)
    key = 0
    index = 0
    while any(n >> bits[i] for i, n in enumerate(numbers)):
        word = index % len(numbers)
        key |= ((numbers[word] >> bits[word]) & 1) << index
        bits[word] += 1
        index += 1
    return key


@lru_cache(maxsize=4096)
def sector_key_from_name(name: str) -> int:
    name = " ".join(name.split())
    parts = name.split()
    if len(parts) == 2:
        for left in matching_words(parts[0], 2048):
            for right in matching_words(parts[1], 2048):
                key = interleave_words((left, right))
                if key < 1 << 21 and sector_name(key).casefold() == name.casefold():
                    return key
    elif len(parts) == 1:
        for key in range(1 << 21):
            if sector_name(key).casefold() == name.casefold():
                return key
    raise ValueError(f"unknown procedural sector: {name}")


def letters_from_index(index: int) -> tuple[str, int]:
    n1, code = divmod(index, 17576)
    letters = chr(65 + code % 26) + chr(65 + code // 26 % 26) + "-" + chr(65 + code // 676)
    return letters, n1


def index_from_letters(letters: str, n1: int = 0) -> int:
    letters = letters.upper()
    if len(letters) != 4 or letters[2] != "-" or not all("A" <= letters[i] <= "Z" for i in (0, 1, 3)):
        raise ValueError(f"invalid boxel code: {letters}")
    a, b, c = (ord(letters[i]) - 65 for i in (0, 1, 3))
    return a + 26 * b + 676 * c + 17576 * n1


def procedural_name(value: int | Address) -> str:
    _ensure_loaded()
    addr = decode_id64(value) if isinstance(value, int) else value
    scale = 128 >> addr.mc
    x, y, z = addr.xb, addr.yb, addr.zb
    key = (x // scale) | ((y // scale) << 7) | ((z // scale) << 14)
    index = (x % scale) | ((y % scale) << 7) | ((z % scale) << 14)
    letters, n1 = letters_from_index(index)
    serial = f"{n1}-{addr.n2}" if n1 else str(addr.n2)
    return f"{sector_name(key)} {letters} {addr.mass_code}{serial}"


def name_to_id64(name: str) -> int:
    _ensure_loaded()
    match = NAME_PATTERN.fullmatch(" ".join(name.split()))
    if not match:
        raise ValueError(f"not a procedural system name: {name}")
    mass = _MASSCODES.index(match["mass"].lower())
    key = sector_key_from_name(match["sector"])
    index = index_from_letters(match["box"], int(match["n1"] or 0))
    scale = 128 >> mass
    local = (index & 127, (index >> 7) & 127, (index >> 14) & 127)
    if any(n >= scale for n in local):
        raise ValueError("boxel name falls outside mass-code lattice")
    x = (key & 127) * scale + local[0]
    y = ((key >> 7) & 63) * scale + local[1]
    z = ((key >> 14) & 127) * scale + local[2]
    return pack_id64(mass, x, y, z, int(match["n2"]))


def placement_phase(values: list[int]) -> int:
    return 7 if values[1] % 100 <= 50 else 8


def a_placement_phase(values: list[int]) -> int:
    return 7 if values[2] % 100 <= 50 else 8


def near_coarse_axis(draw: int, previous: int, grid_size: int = 16) -> int:
    low = max(0, previous - 3)
    high = min(grid_size - 1, previous + 2)
    return low + draw % (high - low + 1)


def _xyz_from_coarse(addr: Address, cell: tuple[int, int, int], offsets: tuple[int, int, int], cell_ticks: int):
    _ensure_loaded()
    origin = addr.boxel_origin
    return tuple(origin[i] + (cell[i] * cell_ticks + offsets[i]) / _TICKS_PER_LY for i in range(3))


def position_from_address(addr: Address, inherited_global_cells=None):
    _ensure_loaded()
    if addr.mc < 4 and all(n % 2 == 0 for n in (addr.xb, addr.yb, addr.zb)):
        if inherited_global_cells is None:
            raise PlacementUnresolved(
                f"{addr.mass_code.upper()} child-0 needs inherited parent occupancy"
            )

    grid = _PLACEMENT_GRIDS[addr.mc]
    cell_ticks = addr.boxel_size_ly * _TICKS_PER_LY // grid
    occupied = set(inherited_global_cells or ())
    previous = (0, 0, 0)
    base_id64 = addr.base_id64
    serial_shift = 44 - 3 * addr.mc
    xyz = None

    for serial in range(addr.n2 + 1):
        values = minstd_prefix(base_id64 | (serial << serial_shift), 25)
        phase = a_placement_phase(values) if addr.mc == 0 else placement_phase(values)
        if addr.mc == 7:
            mode, cell_start, offset_start = "global", phase - 4, phase - 1
        elif addr.mc == 6:
            mode, cell_start, offset_start = "global", phase - 3, phase
        elif addr.mc == 0:
            mode = "near" if values[phase - 2] % 100 <= 49 else "global"
            cell_start, offset_start = phase - 1, phase + 2
        else:
            mode = "near" if values[phase - 3] % 100 <= 49 else "global"
            cell_start, offset_start = phase - 2, phase + 1

        for attempt in range(5):
            start = cell_start + attempt * 3
            if mode == "near":
                cell = tuple(near_coarse_axis(values[start + i], previous[i], grid) for i in range(3))
                previous_hit = cell == previous
            else:
                cell = tuple(values[start + i] % grid for i in range(3))
                previous_hit = False
            occupied_hit = cell in occupied
            if not (previous_hit or occupied_hit) or attempt == 4:
                offsets = tuple(values[offset_start + attempt * 3 + i] % cell_ticks for i in range(3))
                if mode == "global":
                    occupied.add(cell)
                previous = cell
                xyz = _xyz_from_coarse(addr, cell, offsets, cell_ticks)
                break
            if mode == "near" and occupied_hit and not previous_hit:
                mode = "global"
    return xyz


def position_from_id64(
    address: int,
    *,
    assume_empty_parent: bool = True,
) -> tuple[float, float, float] | None:
    """XYZ системы или None, если адрес невалиден / placement неразрешимо."""
    try:
        addr = decode_id64(int(address))
    except (TypeError, ValueError):
        return None
    parent = [] if assume_empty_parent else None
    try:
        return position_from_address(addr, parent)
    except PlacementUnresolved:
        return None


def position_confidence(address: int) -> tuple[tuple[float, float, float] | None, bool]:
    """XYZ и признак «координате можно верить».

    ВНИМАНИЕ: доверять можно только при точном совпадении со строгим проходом,
    но и это не гарантия — алгоритм ошибается на ~7 % систем, и ошибку нельзя
    определить локально. Практический вывод: для маршрутов нужен запас по
    mass code (см. `carrierplot.PROCGEN_ERROR_BY_MC`), а не этот флаг.
    """
    try:
        addr = decode_id64(int(address))
    except (TypeError, ValueError):
        return None, False
    assumed = position_from_id64(addr.id64, assume_empty_parent=True)
    try:
        strict = position_from_address(addr, None)
    except PlacementUnresolved:
        return assumed, False
    if assumed is None or strict is None:
        return assumed, False
    same = all(abs(assumed[i] - strict[i]) < 1e-9 for i in range(3))
    return assumed, same
