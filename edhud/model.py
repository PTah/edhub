# Edited by nc.ai 0.8.8.0 on macbook 2026-10-17 20:16:06
# Edited by nc.ai 1.2.11 on Papasha 2026-11-14 17:45:12
# Edited by nc.ai 1.2.15 on new-admin-pc 2026-11-17 16:27:34
# Edited by nc.ai 1.2.15 on Papasha 2026-11-21 11:44:04
"""Состояние игры: система, тела, биология, статус, маршрут.

Модель собирается из событий журнала (как это делает EDMarketConnector в
monitor.py) плюс периодических снимков Status.json. Всё, что нужно оверлею,
доступно через GameState — рендер ничего не знает про журналы.
"""
from __future__ import annotations

import calendar
import math
import re
import time
from datetime import datetime
from dataclasses import dataclass, field
from typing import Any

from .i18n import t

from . import codex, galaxy, miningstats, syspos
from .carrier import CARRIER_JUMP_COOLDOWN_SEC, jump_tritium_cost, space_usage_used
from .mining import format_hotspots, format_hotspots_tip  # noqa: F401 — re-export
from .mining import ring_density as mining_ring_density
from .miningstats import MiningMetrics
from .route import Route
from .values import body_values

# Биты Flags из Status.json (как в EDMC/dashboard.py)
FLAG_DOCKED = 1 << 0
FLAG_LANDED = 1 << 1
FLAG_SUPERCRUISE = 1 << 4
FLAG_SCOOPING = 1 << 11
# Бит 12 — ручник ТРП; 13–15 / 31 — башня, ассист, дальний свет.
FLAG_SRV_HANDBRAKE = 1 << 12
FLAG_SRV_TURRET = 1 << 13
FLAG_SRV_TURRET_RETRACTED = 1 << 14
FLAG_SRV_DRIVE_ASSIST = 1 << 15
# Бит 17 — FsdCharging в Status.json (журнал Frontier).
FLAG_FSD_CHARGING = 1 << 17
FLAG_HAS_LAT_LONG = 1 << 21
FLAG_IN_SRV = 1 << 26
FLAG_FSD_JUMP = 1 << 30
FLAG_SRV_HIGH_BEAM = 1 << 31
FLAG_LOW_FUEL = 1 << 19
FLAG_IN_MAINSHIP = 1 << 24
FLAG_IN_FIGHTER = 1 << 25
# Flags2: планирование / атмосфера
FLAG2_GLIDE = 1 << 12

# LaunchSRV.SRVType → короткое имя для HUD.
_SRV_TYPE_LABELS = {
    "testbuggy": "Scarab",
    "combat_multicrew_srv_01": "Scorpion",
    "mev_rhino": "Rhino",
}
# ниже этого (м) считаем, что ещё в атмосфере / у поверхности
ATMOSPHERE_ALT_M = 100_000.0
# Слова степени в строке Atmosphere из журнала: «thin neon rich atmosphere».
# Тип (atmosType) их не содержит — только газ, поэтому держим отдельно.
_ATMOSPHERE_DENSITY = frozenset({"no", "thin", "thick", "hot", "cold", "standard"})
_ATMOSPHERE_EMPTY = frozenset({"", "no", "none", "noatmosphere", "n/a", "unknown"})
# свет.секунда в метрах — для оценки дальности DSS
LS_M = 299_792_458.0
# HUD: «OUT OF RANGE» → «TOO FAST» ≈ когда диск ~7° (эмпирика ~0.35 ls у Земли).
# Высота над поверхностью ≈ R · (1/sin(θ) − 1), θ ≈ 3.5° → множитель ~15.5.
# Старый множитель 4.67 (диск 20°) срабатывал уже после «Too Fast» — голос опаздывал.
_DSS_ALT_FACTOR = 15.5
_DSS_ALT_MIN_M = 25_000.0

# Бак трития у авианосца: 1000 т (в CarrierStats ёмкости нет, только FuelLevel).
CARRIER_FUEL_CAP = 1000.0

# Ниже этой доли зоны проб высота уже «у поверхности», а не подлёт к запуску.
_DSS_PROBE_FLOOR = 0.25

# Пояса, в которых можно добывать: ледяной, каменный, металлический, богатый металлами.
# «Metalic» — не опечатка: игра пишет именно так (`eRingClass_Metalic`).
_MINEABLE_RING = {
    "eRingClass_Icy",
    "eRingClass_Rocky",
    "eRingClass_MetalRich",
    "eRingClass_Metallic",
    "eRingClass_Metalic",
}


def _hotspot_name(sig: dict) -> str | None:
    """Имя минерала hotspot в кольце; None для био/гео/PML и прочих $SAA_…"""
    kind = str(sig.get("Type") or "")
    local = str(sig.get("Type_Localised") or "")
    lower = kind.lower()
    if kind.startswith("$") or "saa_signaltype" in lower or "planetarymining" in lower:
        return None
    if "mining location" in local.lower():
        return None
    label = (local or kind).strip()
    return label or None


def _apply_signal_counts(body: Body, signals: list, merge_bio: bool = False) -> None:
    """Био, гео, PML и hotspot-минералы колец из FSSBodySignals / SAASignalsFound."""
    for sig in signals:
        if not isinstance(sig, dict):
            continue
        kind = (sig.get("Type") or "").lower()
        local = (sig.get("Type_Localised") or "").lower()
        count = int(sig.get("Count") or 0)
        if "biological" in kind:
            if merge_bio:
                body.bio_signals = max(body.bio_signals or 0, count)
            else:
                body.bio_signals = count
        elif "geological" in kind:
            body.geo_signals = count
        elif "planetarymining" in kind or "mining location" in local:
            body.mining_locations = count
        else:
            name = _hotspot_name(sig)
            if name:
                body.hotspots[name] = max(int(body.hotspots.get(name) or 0), count)
                body.has_rings = True


def is_belt_body(name: str | None) -> bool:
    """Belt Cluster / астероидное поле по имени тела."""
    return "belt cluster" in (name or "").lower()


# `$PlanetaryMiningLocation_Name;:#index=7;` — номер точки добычи на теле.
# Игра пишет её в `Destination.Name` в `Status.json`, когда командир выбрал
# точку в SAA/карте планеты. Другого источника номера нет.
_PML_INDEX_RE = re.compile(r"planetarymininglocation[^;#]*;(?:[^#]*#)?index=(\d+)", re.IGNORECASE)
_PML_NAME_RE = re.compile(r"planetarymininglocation", re.IGNORECASE)


def pml_index(name: str | None) -> str | None:
    """Номер точки планетарной добычи из `Destination.Name`; None — не точка.

    Возвращает строку: номер в игре — это идентификатор, а не количество,
    и ведущий ноль в нём может быть значимым при сверке.
    """
    text = str(name or "")
    if not text or not _PML_NAME_RE.search(text):
        return None
    match = _PML_INDEX_RE.search(text)
    return match.group(1) if match else None


def is_pml_target(name: str | None) -> bool:
    """Цель — точка планетарной добычи (Rhino), а не станция/тело/карриер."""
    return bool(_PML_NAME_RE.search(str(name or "")))


def srv_type_label(srv_type: str | None, localised: str | None = None) -> str:
    """Короткое имя ТРП: Rhino / Scarab / Scorpion; иначе локаль или сырой тип."""
    key = str(srv_type or "").strip().lower()
    if key in _SRV_TYPE_LABELS:
        return _SRV_TYPE_LABELS[key]
    text = str(localised or "").strip()
    if text.lower().startswith("srv "):
        text = text[4:].strip()
    if text:
        return text
    return str(srv_type or "").strip()


def _module_item(mod: dict) -> str:
    return str(mod.get("Item") or mod.get("item") or "").lower()


def loadout_has_vehicle_hangar(modules: list | None) -> bool:
    """В Loadout есть Planetary Vehicle Hangar (`…BuggyBay…`)."""
    for mod in modules or []:
        if isinstance(mod, dict) and "buggybay" in _module_item(mod):
            return True
    return False


def loadout_has_mining_laser(modules: list | None) -> bool:
    """В Loadout есть Mining Laser / Mining Lance (`…MiningLaser…`)."""
    for mod in modules or []:
        if isinstance(mod, dict) and "mininglaser" in _module_item(mod):
            return True
    return False


def loadout_has_mining_tools(modules: list | None) -> bool:
    """Лазер или инструменты кольцевой добычи (абразия / сейсмо / SSDM)."""
    if loadout_has_mining_laser(modules):
        return True
    markers = ("mining_abrblstr", "mining_seism", "mining_subsurf", "human_extraction")
    for mod in modules or []:
        if not isinstance(mod, dict):
            continue
        item = _module_item(mod)
        if any(marker in item for marker in markers):
            return True
    return False


def is_ring_body(name: str | None) -> bool:
    """Кольцо планеты по имени («… B 4 B Ring»)."""
    return (name or "").strip().lower().endswith(" ring")


def ring_parent_name(name: str | None) -> str | None:
    """Имя планеты-носителя из имени кольца; иначе None."""
    text = (name or "").strip()
    if not is_ring_body(text):
        return None
    parts = text.rsplit(None, 2)
    # «Smojai … B 4 B Ring» → «Smojai … B 4»
    if len(parts) >= 3 and parts[-1].lower() == "ring" and len(parts[-2]) == 1:
        parent = " ".join(parts[:-2]).strip()
        return parent or None
    parent = text[: -len(" ring")].strip()
    return parent or None


def _journal_timestamp(event: dict) -> float | None:
    """`"2026-11-15T19:19:23Z"` из события журнала → epoch (UTC)."""
    raw = event.get("timestamp") if isinstance(event, dict) else None
    if not isinstance(raw, str) or not raw:
        return None
    text = raw.strip()
    for pattern in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S"):
        try:
            return calendar.timegm(time.strptime(text, pattern))
        except ValueError:
            continue
    return None


def _mineable_belt(rings: list, name: str | None = None) -> bool:
    """Кольцо или пояс астероидов, где есть добыча."""
    if is_belt_body(name):
        return True
    for ring in rings:
        if not isinstance(ring, dict):
            continue
        kind = str(ring.get("RingClass") or "")
        if kind in _MINEABLE_RING or "belt" in str(ring.get("Name") or "").lower():
            return True
    return False


def _ring_type_names(rings: list) -> list[str]:
    """Типы колец в человеческом виде: eRingClass_Icy → «Icy»."""
    kinds: list[str] = []
    for ring in rings or []:
        if not isinstance(ring, dict):
            continue
        kind = str(ring.get("RingClass") or ring.get("Type") or "")
        if kind.startswith("eRingClass_"):
            kind = kind[len("eRingClass_"):]
        if kind and kind not in kinds:
            kinds.append(kind)
    return kinds


def _best_ring_density(rings: list) -> float | None:
    """Плотность самого плотного кольца тела (журнальные Mass/InnerRad/OuterRad)."""
    best: float | None = None
    for ring in rings or []:
        if not isinstance(ring, dict):
            continue
        value = mining_ring_density(ring.get("Mass"), ring.get("InnerRad"), ring.get("OuterRad"))
        if value is None:
            continue
        if best is None or value > best:
            best = value
    return best


# Vista Genomics: бонус "First Logged" — пробу ещё никто не сдавал, платят ×5
FIRST_LOGGED_MULTIPLIER = 5

GUI_FOCUS = {
    0: "None",
    1: "InternalPanel",
    2: "ExternalPanel",
    3: "Comms",
    4: "RolePanel",
    5: "StationServices",
    6: "GalaxyMap",
    7: "SystemMap",
    8: "Orrery",
    9: "FSS",
    10: "SAA",
    11: "Codex",
}

# Меню игры, при которых наши панели не должны закрывать экран. FSS (9) и
# DSS/SAA (10) — исключение: там карточка био и радар как раз нужны.
GUI_FOCUS_KEEP = (0, 9, 10)

# Треки музыки (событие Music), которые игра звучит на экранах-меню: карта
# галактики/системы, управление авианосцем, кодекс, эскадрильи, стартовое меню,
# сервисы станции. Названия — ровно как в журнале (у Frontier «Managment»).
MENU_TRACKS = frozenset(
    {
        "FleetCarrier_Managment",
        "GalaxyMap",
        "SystemMap",
        "Codex",
        "Squadrons",
        "GalacticPowers",
        "MainMenu",
        "Starport",
    }
)


def menu_open(gui_focus: int | None, music_track: str | None = None) -> bool:
    """True — в игре открыт экран-меню: карта, Carrier Management, сервисы станции.

    `GuiFocus` для части экранов (например управления авианосцем) игра держит
    нулём, поэтому второй сигнал — текущий музыкальный трек из журнала.
    """
    track = (music_track or "").strip()
    if track in MENU_TRACKS:
        return True
    try:
        focus = int(gui_focus or 0)
    except (TypeError, ValueError):
        return False
    return focus not in GUI_FOCUS_KEEP


def surface_distance(lat1: float, lon1: float, lat2: float, lon2: float, radius: float) -> float:
    """Расстояние по поверхности сферы (метры) — гаверсинус."""
    if radius <= 0:
        radius = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def surface_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Начальный курс от точки 1 к точке 2, градусы 0–360 (0 — север)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def turn_deg(bearing: float, heading: float | None) -> float | None:
    """Куда довернуть от текущего курса: вправо положительное, −180…180."""
    if heading is None:
        return None
    return (bearing - float(heading) + 540.0) % 360.0 - 180.0


def dss_probe_altitude_m(radius_m: float | None) -> float:
    """Оценка макс. высоты над поверхностью (м), с которой уже можно запустить пробы DSS.

    Согласовано с сменой подписи DSS на HUD («далеко» → «Too Fast»): у типичной
    планеты это порядка 0.3–0.4 ls; масштаб с радиусом тела. Минимум ~25 км
    для мелких камней.
    """
    radius = float(radius_m or 0.0)
    if radius <= 0:
        return _DSS_ALT_MIN_M
    return max(_DSS_ALT_MIN_M, radius * _DSS_ALT_FACTOR)


def format_dss_range(radius_m: float | None) -> str:
    """Короткий текст дальности DSS: «≈0.12 ls» или «≈80 км»."""
    alt = dss_probe_altitude_m(radius_m)
    if alt >= 0.05 * LS_M:
        return f"≈{alt / LS_M:.2f} ls"
    if alt >= 1000:
        return f"≈{alt / 1000:.0f} {t('unit.km')}"
    return f"≈{alt:.0f} {t('unit.m')}"


@dataclass(frozen=True)
class SampleGuide:
    """Одна стрелка: к пробе, прочь от неё или к уже отмеченному образцу."""

    kind: str  # sample | away | spot
    title: str
    distance_m: float
    need_m: int
    bearing: float | None
    turn: float | None
    ready: bool


@dataclass(frozen=True)
class SamplePlan:
    name: str
    scans: str
    need_m: int
    ready: bool
    guides: tuple[SampleGuide, ...]


@dataclass(frozen=True)
class RadarBlip:
    """Точка на био-радаре относительно курса командира."""

    kind: str  # sample | spot | other | away
    label: str
    distance_m: float
    bearing: float
    turn: float | None
    ready: bool
    index: int = 0


@dataclass(frozen=True)
class RadarView:
    """Круговой радар под панелью биосигналов."""

    title: str
    range_m: float
    need_m: int
    heading: float | None
    ready: bool
    blips: tuple[RadarBlip, ...]


@dataclass
class Organic:
    key: str
    genus: str | None = None
    species: str | None = None
    variant: str | None = None
    genus_local: str | None = None
    species_local: str | None = None
    variant_local: str | None = None
    was_logged: bool | None = None
    samples: int = 0
    analysed: bool = False
    sample_pos: list[tuple[float, float]] = field(default_factory=list)
    last_ts: float = 0.0

    @property
    def genus_en(self) -> str:
        return self.genus_local or codex.display_name(self.genus or self.species)

    @property
    def species_en(self) -> str | None:
        if self.species_local:
            return self.species_local
        return codex.display_name(self.species) if self.species else None

    @property
    def variant_en(self) -> str | None:
        return self.variant_local or (codex.display_name(self.variant) if self.variant else None)

    @property
    def variant_short(self) -> str | None:
        """Только название окраса: "Bacterium Cerbrus - Lime" -> "Lime"."""
        variant = self.variant_en
        if not variant:
            return None
        species = self.species_en
        if species and variant.startswith(species + " - "):
            return variant[len(species) + 3:]
        parts = variant.split(" - ")
        return parts[-1] if len(parts) > 1 else variant

    @property
    def label(self) -> str:
        base = self.species_en or self.genus_en
        variant = self.variant_short
        return f"{base} - {variant}" if variant and variant not in base else base

    @property
    def reward(self) -> int:
        return codex.reward_for(self.genus_en, self.species_en, self.variant_short)

    @property
    def first_logged(self) -> bool:
        """First Logged: пробу ещё никто не сдавал — Vista Genomics платит ×5."""
        return self.was_logged is False

    @property
    def payout(self) -> int:
        base = self.reward
        if not base:
            return 0
        return base * FIRST_LOGGED_MULTIPLIER if self.first_logged else base

    @property
    def samples_done(self) -> int:
        return 3 if self.analysed else max(0, min(int(self.samples), 3))

    @property
    def samples_left(self) -> int:
        return 0 if self.analysed else max(0, 3 - self.samples_done)

    @property
    def scans_text(self) -> str:
        if self.analysed:
            return t("hud.scans_done")
        done = self.samples_done
        left = self.samples_left
        if left:
            return t("hud.scans_left", done=done, left=left)
        return f"{done}/3"

    def to_persist(self) -> dict:
        return {
            "key": self.key,
            "genus": self.genus,
            "species": self.species,
            "variant": self.variant,
            "genus_local": self.genus_local,
            "species_local": self.species_local,
            "variant_local": self.variant_local,
            "was_logged": self.was_logged,
            "samples": self.samples,
            "analysed": self.analysed,
            "sample_pos": [list(p) for p in self.sample_pos],
            "last_ts": self.last_ts,
        }

    @classmethod
    def from_persist(cls, data: dict) -> "Organic":
        return cls(
            key=data.get("key", ""),
            genus=data.get("genus"),
            species=data.get("species"),
            variant=data.get("variant"),
            genus_local=data.get("genus_local"),
            species_local=data.get("species_local"),
            variant_local=data.get("variant_local"),
            was_logged=data.get("was_logged"),
            samples=int(data.get("samples") or 0),
            analysed=bool(data.get("analysed")),
            sample_pos=[(float(p[0]), float(p[1])) for p in data.get("sample_pos") or []],
            last_ts=float(data.get("last_ts") or 0.0),
        )


@dataclass
class Body:
    body_id: int
    name: str
    planet_class: str | None = None
    star_type: str | None = None
    is_star: bool = False
    sub_class: int | None = None
    radius: float = 0.0
    mass_em: float = 0.0
    stellar_mass: float = 0.0
    surface_temp: float | None = None
    surface_gravity: float | None = None
    surface_pressure: float | None = None
    atmosphere: str | None = None
    atmosphere_type_hint: str | None = None  # AtmosphereType из Scan
    atmosphere_composition: dict[str, float] = field(default_factory=dict)
    volcanism: str | None = None
    materials: dict[str, float] = field(default_factory=dict)
    landable: bool = False
    distance_ls: float = 0.0
    semi_major_axis: float | None = None
    parent_ids: list[int] = field(default_factory=list)
    terraform_state: str | None = None
    has_rings: bool = False  # ледяной/каменный/металлический пояс — там можно добывать
    # типы колец из Scan: ["Icy"], ["Metallic", "Rocky"] — подсказка для добычи
    ring_types: list[str] = field(default_factory=list)
    # запас кольца из Scan: Pristine / Major / Common / Low / Depleted
    reserve_level: str | None = None
    # плотность кольца (формула edtools): чем выше, тем плотнее камень
    ring_density: float | None = None
    was_discovered: bool = False
    was_mapped: bool = False
    was_footfalled: bool = False
    bio_signals: int | None = None
    geo_signals: int | None = None
    mining_locations: int | None = None  # Planetary Mining Location, штук на теле
    # hotspot в кольцах после DSS: {"Alexandrite": 1, "Musgravite": 2}
    hotspots: dict[str, int] = field(default_factory=dict)
    genuses: dict[str, int] = field(default_factory=dict)
    dss_scanned: bool = False
    dss_remote: bool = False
    # DSS только колец/пояса (газовый гигант): поверхность планеты не картографировали
    rings_mapped: bool = False
    signals_known: bool = False
    signals_local: bool = False  # сигналы пришли из нашего журнала, не из EDSM/Spansh
    organisms: dict[str, Organic] = field(default_factory=dict)
    # точки биологии с координатами: кодекс и композиционный сканер (CodexEntry)
    bio_spots: list[dict] = field(default_factory=list)
    # данные от других командиров (EDSM/Spansh, т.е. EDDN)
    remote: bool = False
    source: str | None = None
    discovered_by: str | None = None
    mapped_by: str | None = None

    # ------------------------------------------------------------- удобное
    @property
    def is_landable(self) -> bool:
        return self.landable

    @property
    def bio_total(self) -> int:
        return self.bio_signals or 0

    @property
    def bio_analysed(self) -> int:
        return sum(1 for o in self.organisms.values() if o.analysed)

    @property
    def bio_started(self) -> int:
        return sum(1 for o in self.organisms.values() if o.samples > 0)

    @property
    def terraformable(self) -> bool:
        """TerraformState из Scan / EDSM: только явное «Terraformable»."""
        return (self.terraform_state or "").strip().lower() == "terraformable"

    @property
    def atmosphere_type(self) -> str | None:
        """Тип атмосферы в нотации критериев: "thin neon atmosphere" -> "Neon"."""
        for source in (self.atmosphere_type_hint, self.atmosphere):
            if source is None:
                continue
            raw = str(source).strip()
            text = raw.lower().replace("-", " ").replace(" atmosphere", "").strip()
            if not text or text in _ATMOSPHERE_EMPTY:
                continue
            words = [
                w
                for w in raw.replace("-", " ").split()
                if w.lower() not in _ATMOSPHERE_DENSITY and w.lower() != "atmosphere"
            ]
            if not words:
                continue
            # NeonRich / CarbonDioxide из журнала — одно слово, не пересобирать
            if len(words) == 1:
                word = words[0]
                return word if word[:1].isupper() else word.capitalize()
            return "".join(w.capitalize() for w in words)
        return None

    @property
    def atmosphere_density(self) -> str | None:
        """Степень плотности из журнальной строки: "hot thick ... atmosphere" -> "Hot thick"."""
        for source in (self.atmosphere, self.atmosphere_type_hint):
            if not source:
                continue
            words = str(source).lower().replace("-", " ").replace(" atmosphere", "").split()
            found = [w for w in words if w in _ATMOSPHERE_DENSITY]
            if found and found != ["no"]:
                return " ".join(w.capitalize() if i == 0 else w for i, w in enumerate(found))
        return None

    @property
    def atmosphere_label(self) -> str | None:
        """«Thin Neon», «Thick Carbon dioxide rich» — для колонки таблицы тел."""
        gas = self.atmosphere_type
        if not gas:
            return None
        # CarbonDioxideRich из журнала → «Carbon dioxide rich», как пишет игра
        words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", gas).split()
        name = " ".join((w[:1].upper() + w[1:].lower()) if i == 0 else w.lower() for i, w in enumerate(words))
        density = self.atmosphere_density
        return f"{density} {name}" if density else name

    def to_persist(self) -> dict:
        data = {k: v for k, v in self.__dict__.items() if k != "organisms"}
        data["organisms"] = [o.to_persist() for o in self.organisms.values()]
        return data

    @classmethod
    def from_persist(cls, data: dict) -> "Body":
        body = cls(body_id=int(data.get("body_id") or 0), name=data.get("name") or "")
        for key, value in data.items():
            if key in ("body_id", "name", "organisms"):
                continue
            if hasattr(body, key):
                setattr(body, key, value)
        for raw in data.get("organisms") or []:
            org = Organic.from_persist(raw)
            body.organisms[org.key] = org
        return body

    def merge_from(self, other: "Body") -> None:
        """Подмешать кэш: координаты проб и bio_spots переживают перезапуск."""
        if not self.name and other.name:
            self.name = other.name
        for attr in (
            "planet_class",
            "star_type",
            "atmosphere",
            "atmosphere_type_hint",
            "volcanism",
            "terraform_state",
            "discovered_by",
            "mapped_by",
            "source",
        ):
            if not getattr(self, attr) and getattr(other, attr):
                setattr(self, attr, getattr(other, attr))
        for attr in ("radius", "mass_em", "stellar_mass", "distance_ls", "surface_temp", "surface_gravity", "surface_pressure"):
            if not getattr(self, attr) and getattr(other, attr):
                setattr(self, attr, getattr(other, attr))
        if not self.materials and other.materials:
            self.materials = dict(other.materials)
        if not self.atmosphere_composition and other.atmosphere_composition:
            self.atmosphere_composition = dict(other.atmosphere_composition)
        if not self.parent_ids and other.parent_ids:
            self.parent_ids = list(other.parent_ids)
        if other.landable:
            self.landable = True
        if other.has_rings:
            self.has_rings = True
        if other.reserve_level and not self.reserve_level:
            self.reserve_level = other.reserve_level
        if other.ring_density and not self.ring_density:
            self.ring_density = other.ring_density
        for kind in other.ring_types:
            if kind not in self.ring_types:
                self.ring_types.append(kind)
        if other.dss_scanned:
            self.dss_scanned = True
        if other.rings_mapped:
            self.rings_mapped = True
        if other.signals_local:
            self.signals_local = True
        if other.signals_known:
            self.signals_known = True
        if other.bio_signals is not None:
            self.bio_signals = max(int(self.bio_signals or 0), int(other.bio_signals or 0)) or other.bio_signals
        if other.geo_signals is not None and self.geo_signals is None:
            self.geo_signals = other.geo_signals
        if other.mining_locations is not None and self.mining_locations is None:
            self.mining_locations = other.mining_locations
        if other.hotspots:
            merged_hs = dict(self.hotspots)
            for name, count in other.hotspots.items():
                merged_hs[name] = max(int(merged_hs.get(name) or 0), int(count or 0))
            self.hotspots = merged_hs
            self.has_rings = True
        if other.genuses:
            merged = dict(self.genuses)
            merged.update(other.genuses)
            self.genuses = merged
        for spot in other.bio_spots or []:
            self._merge_bio_spot(spot)
        for key, corg in other.organisms.items():
            org = self.organisms.get(key)
            if org is None:
                self.organisms[key] = Organic.from_persist(corg.to_persist())
                continue
            org.samples = max(int(org.samples or 0), int(corg.samples or 0))
            if corg.analysed:
                org.analysed = True
            for field_name in (
                "genus",
                "species",
                "variant",
                "genus_local",
                "species_local",
                "variant_local",
            ):
                if not getattr(org, field_name) and getattr(corg, field_name):
                    setattr(org, field_name, getattr(corg, field_name))
            if corg.was_logged is not None and org.was_logged is None:
                org.was_logged = corg.was_logged
            for pos in corg.sample_pos:
                self._merge_sample_pos(org, float(pos[0]), float(pos[1]))
            if corg.last_ts > org.last_ts:
                org.last_ts = corg.last_ts

    def _merge_bio_spot(self, spot: dict) -> None:
        try:
            lat, lon = float(spot["lat"]), float(spot["lon"])
        except (KeyError, TypeError, ValueError):
            return
        radius = self.radius or 0.0
        for existing in self.bio_spots:
            if surface_distance(lat, lon, float(existing["lat"]), float(existing["lon"]), radius) < 30:
                return
        self.bio_spots.append(
            {
                "lat": lat,
                "lon": lon,
                "genus": spot.get("genus"),
                "name": spot.get("name") or "био",
            }
        )

    @staticmethod
    def _merge_sample_pos(organic: Organic, lat: float, lon: float) -> None:
        for plat, plon in organic.sample_pos:
            if abs(plat - lat) < 1e-5 and abs(plon - lon) < 1e-5:
                return
        organic.sample_pos.append((lat, lon))


@dataclass
class Carrier:
    """Свой флотоносец командира. Чужие носители из FSS сюда не попадают."""

    carrier_id: int | None = None
    callsign: str | None = None
    name: str | None = None
    system: str | None = None
    address: int | None = None
    body_id: int | None = None
    star_pos: tuple[float, float, float] | None = None
    # координаты взяты из id64 системы (центр коробки): расстояние приблизительное
    pos_approx: bool = False
    # отложенный прыжок: после DepartureTime локация обновится сама
    jump_from_system: str | None = None
    jump_dest_system: str | None = None
    jump_dest_address: int | None = None
    jump_dest_body_id: int | None = None
    jump_departure: float | None = None
    # unix: до этого момента носитель «остывает» после прыжка (~5 мин)
    jump_cooldown_until: float | None = None
    # тритий в топливном отсеке носителя (CarrierStats/CarrierDepositFuel), тонн
    fuel_level: float | None = None
    fuel_capacity: float | None = None
    # занятая ёмкость трюма из SpaceUsage — для оценки расхода на прыжок
    cargo_used: float | None = None

    @property
    def known(self) -> bool:
        return bool(self.carrier_id or self.callsign or self.system)

    @property
    def jump_pending(self) -> bool:
        """Заложен прыжок (CarrierJumpRequest), ещё не ушёл."""
        return bool(self.jump_dest_system)

    def jump_remaining(self, now: float | None = None) -> float | None:
        """Секунд до прыжка (0 — вот-вот); None — прыжок не заложен."""
        if not self.jump_pending or self.jump_departure is None:
            return None
        left = float(self.jump_departure) - (time.time() if now is None else now)
        return max(0.0, left)

    def cooldown_remaining(self, now: float | None = None) -> float | None:
        """Секунд остывания после прыжка; None — не остывает / уже готово."""
        until = self.jump_cooldown_until
        if until is None:
            return None
        left = float(until) - (time.time() if now is None else now)
        if left <= 0:
            return None
        return left


@dataclass
class System:
    address: int | None = None
    name: str | None = None
    star_pos: tuple[float, float, float] | None = None
    body_count: int | None = None
    nonbody_count: int | None = None  # сигналы FSS (USS и т.п.) после хонка
    fss_progress: float | None = None  # 0..1 из FSSDiscoveryScan
    population: int | None = None
    bodies: dict[int, Body] = field(default_factory=dict)
    # суммарные оценки системы (EDSM/Spansh) и источники догрузки
    remote_sources: list[str] = field(default_factory=list)
    remote_scan_value: int | None = None
    remote_mapped_value: int | None = None
    # звезда системы не была открыта до нашего скана
    discovered_by_me: bool = False

    def body(self, body_id: int | None) -> Body | None:
        if body_id is None:
            return None
        return self.bodies.get(body_id)

    def body_by_name(self, name: str | None) -> Body | None:
        if not name:
            return None
        for body in self.bodies.values():
            if body.name == name:
                return body
        return None

    def main_star(self) -> Body | None:
        for candidate in (self.bodies.get(0), ):
            if candidate and candidate.is_star:
                return candidate
        stars = [b for b in self.bodies.values() if b.is_star]
        if not stars:
            return None
        return min(stars, key=lambda b: (len(b.parent_ids), -b.stellar_mass or 0))

    def parents_of(self, body: Body) -> list[Body]:
        return [self.bodies[pid] for pid in body.parent_ids if pid in self.bodies]

    @property
    def bio_bodies(self) -> list[Body]:
        return [b for b in self.bodies.values() if (b.bio_signals or 0) > 0]

    def to_persist(self) -> dict:
        return {
            "address": self.address,
            "name": self.name,
            "star_pos": list(self.star_pos) if self.star_pos else None,
            "body_count": self.body_count,
            "nonbody_count": self.nonbody_count,
            "fss_progress": self.fss_progress,
            "population": self.population,
            "remote_sources": list(self.remote_sources),
            "remote_scan_value": self.remote_scan_value,
            "remote_mapped_value": self.remote_mapped_value,
            "discovered_by_me": bool(self.discovered_by_me),
            "bodies": [b.to_persist() for b in self.bodies.values()],
        }

    def route_stats(self) -> tuple[int, int, int]:
        """(звёзды, планеты, всего) по известным телам — для колонки «Тела» маршрута.

        Кольца и Belt Cluster не считаем: EDSM их тоже не относит к звёздам/планетам.
        """
        stars = 0
        planets = 0
        for body in self.bodies.values():
            if is_ring_body(body.name) or is_belt_body(body.name):
                continue
            if body.is_star:
                stars += 1
            else:
                planets += 1
        return stars, planets, stars + planets

    def fss_known_count(self) -> int:
        """Сколько тел известно для сравнения с FSS BodyCount.

        В журнал часто попадают Belt Cluster и «… Ring» отдельными Scan — их нет
        (или не так считают) в BodyCount хонка, из‑за чего в шапке вылезало 13/12.
        """
        return self.route_stats()[2]

    @classmethod
    def from_persist(cls, data: dict) -> "System":
        pos = data.get("star_pos")
        system = cls(
            address=data.get("address"),
            name=data.get("name"),
            star_pos=(float(pos[0]), float(pos[1]), float(pos[2])) if pos else None,
            body_count=data.get("body_count"),
            nonbody_count=data.get("nonbody_count"),
            fss_progress=data.get("fss_progress"),
            population=data.get("population"),
            remote_sources=list(data.get("remote_sources") or []),
            remote_scan_value=data.get("remote_scan_value"),
            remote_mapped_value=data.get("remote_mapped_value"),
            discovered_by_me=bool(data.get("discovered_by_me")),
        )
        for raw in data.get("bodies") or []:
            body = Body.from_persist(raw)
            system.bodies[body.body_id] = body
        return system

    def merge_from(self, other: "System") -> None:
        """Кэш на диск → живое состояние. Не затирает уже прочитанный журнал."""
        if not self.name and other.name:
            self.name = other.name
        if self.star_pos is None and other.star_pos is not None:
            self.star_pos = other.star_pos
        if self.body_count is None and other.body_count is not None:
            self.body_count = other.body_count
        if self.nonbody_count is None and other.nonbody_count is not None:
            self.nonbody_count = other.nonbody_count
        if self.fss_progress is None and other.fss_progress is not None:
            self.fss_progress = other.fss_progress
        if other.remote_sources:
            seen = set(self.remote_sources)
            for src in other.remote_sources:
                if src not in seen:
                    self.remote_sources.append(src)
                    seen.add(src)
        self.remote_scan_value = self.remote_scan_value or other.remote_scan_value
        self.remote_mapped_value = self.remote_mapped_value or other.remote_mapped_value
        if other.discovered_by_me:
            self.discovered_by_me = True
        for body_id, cached in other.bodies.items():
            live = self.bodies.get(body_id)
            if live is None:
                self.bodies[body_id] = Body.from_persist(cached.to_persist())
            else:
                live.merge_from(cached)


@dataclass
class Status:
    raw: dict = field(default_factory=dict)
    flags: int = 0
    flags2: int = 0
    fuel_main: float = 0.0
    fuel_reserve: float = 0.0
    cargo: float = 0.0
    pips: tuple[int, int, int] = (0, 0, 0)
    fire_group: int = 0
    lat: float | None = None
    lon: float | None = None
    altitude: float | None = None
    heading: float | None = None
    planet_radius: float | None = None
    temperature: float | None = None
    gravity: float | None = None
    oxygen: float | None = None
    body_name: str | None = None
    body_id: int | None = None
    destination_name: str | None = None
    destination_body: int | None = None
    destination_system: int | None = None
    # номер точки планетарной добычи (Rhino) из Destination.Name:
    # `$PlanetaryMiningLocation_Name;:#index=7;`. Игра больше нигде не отдаёт,
    # к какой именно из точек на теле ведёт цель, — только здесь.
    destination_pml_index: str | None = None
    balance: int | None = None
    gui_focus: int = 0
    legal_state: str | None = None
    ts: float = 0.0

    def update(self, data: dict) -> None:
        self.raw = data
        self.flags = int(data.get("Flags") or 0)
        self.flags2 = int(data.get("Flags2") or 0)
        fuel = data.get("Fuel") or {}
        if isinstance(fuel, dict):
            self.fuel_main = float(fuel.get("FuelMain") or 0.0)
            # В Status.json поле называется FuelReservoir; FuelReserve — устаревший ключ.
            self.fuel_reserve = float(
                fuel.get("FuelReservoir") if fuel.get("FuelReservoir") is not None else fuel.get("FuelReserve") or 0.0
            )
        self.cargo = float(data.get("Cargo") or 0.0)
        pips = data.get("Pips")
        if isinstance(pips, (list, tuple)) and len(pips) >= 3:
            try:
                self.pips = (int(pips[0]), int(pips[1]), int(pips[2]))
            except (TypeError, ValueError):
                self.pips = (0, 0, 0)
        else:
            self.pips = (0, 0, 0)
        try:
            self.fire_group = int(data.get("FireGroup") or 0)
        except (TypeError, ValueError):
            self.fire_group = 0
        self.lat = _f(data.get("Latitude"))
        self.lon = _f(data.get("Longitude"))
        self.altitude = _f(data.get("Altitude"))
        self.heading = _f(data.get("Heading"))
        self.planet_radius = _f(data.get("PlanetRadius"))
        self.temperature = _f(data.get("Temperature"))
        self.gravity = _f(data.get("Gravity"))
        self.oxygen = _f(data.get("Oxygen"))
        self.body_name = data.get("BodyName")
        self.body_id = data.get("BodyID")
        dest = data.get("Destination")
        if isinstance(dest, dict):
            self.destination_name = dest.get("Name")
            body = dest.get("Body")
            self.destination_body = int(body) if isinstance(body, int) else None
            system = dest.get("System")
            self.destination_system = int(system) if isinstance(system, int) else None
            self.destination_pml_index = pml_index(dest.get("Name"))
        else:
            self.destination_name = None
            self.destination_body = None
            self.destination_system = None
            self.destination_pml_index = None
        self.balance = data.get("Balance")
        self.gui_focus = int(data.get("GuiFocus") or 0)
        self.legal_state = data.get("LegalState")
        self.ts = time.time()

    def flag(self, bit: int) -> bool:
        return bool(self.flags & bit)

    def flag2(self, bit: int) -> bool:
        return bool(self.flags2 & bit)

    @property
    def docked(self) -> bool:
        return self.flag(FLAG_DOCKED)

    @property
    def landed(self) -> bool:
        return self.flag(FLAG_LANDED)

    @property
    def supercruise(self) -> bool:
        return self.flag(FLAG_SUPERCRUISE)

    @property
    def srv(self) -> bool:
        return self.flag(FLAG_IN_SRV)

    @property
    def srv_handbrake(self) -> bool:
        return self.flag(FLAG_SRV_HANDBRAKE)

    @property
    def srv_turret(self) -> bool:
        return self.flag(FLAG_SRV_TURRET)

    @property
    def srv_turret_retracted(self) -> bool:
        return self.flag(FLAG_SRV_TURRET_RETRACTED)

    @property
    def srv_drive_assist(self) -> bool:
        return self.flag(FLAG_SRV_DRIVE_ASSIST)

    @property
    def srv_high_beam(self) -> bool:
        return self.flag(FLAG_SRV_HIGH_BEAM)

    @property
    def in_ship(self) -> bool:
        return self.flag(FLAG_IN_MAINSHIP) or self.flag(FLAG_IN_FIGHTER)

    @property
    def fsd_charging(self) -> bool:
        return self.flag(FLAG_FSD_CHARGING)

    @property
    def low_fuel(self) -> bool:
        return self.flag(FLAG_LOW_FUEL)

    @property
    def scooping(self) -> bool:
        return self.flag(FLAG_SCOOPING)

    @property
    def has_lat_long(self) -> bool:
        return self.flag(FLAG_HAS_LAT_LONG) or self.lat is not None

    @property
    def glide(self) -> bool:
        return self.flag2(FLAG2_GLIDE)

    @property
    def on_foot(self) -> bool:
        return (
            not self.docked
            and not self.supercruise
            and not self.srv
            and not self.flag(FLAG_IN_MAINSHIP)
            and not self.flag(FLAG_IN_FIGHTER)
            and self.lat is not None
        )


def _f(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _event_body_name(e: dict) -> str | None:
    """Имя тела из события. ScanOrganic пишет в Body числовой BodyID — это не имя."""
    for key in ("BodyName", "Body"):
        value = e.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _event_body_id(e: dict) -> int | None:
    """BodyID; в ScanOrganic тот же id иногда лежит в поле Body."""
    for key in ("BodyID", "Body"):
        value = e.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value == int(value):
            return int(value)
        if isinstance(value, str) and value.strip().lstrip("-").isdigit():
            return int(value)
    return None


def _journal_ts(value: Any) -> float | None:
    """ISO-время журнала (…Z) → unix. Нужно для DepartureTime носителя."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def parse_materials(raw: Any) -> dict[str, float]:
    """Журнал отдаёт материалы списком {Name, Percent}, старые события — словарём."""
    return _parse_named_percents(raw)


def parse_atmosphere_composition(raw: Any) -> dict[str, float]:
    """Состав атмосферы: в Scan почти всегда список [{Name, Percent}, ...]."""
    return _parse_named_percents(raw)


def _parse_named_percents(raw: Any) -> dict[str, float]:
    rows: list = []
    if isinstance(raw, dict):
        rows = [{"Name": key, "Percent": value} for key, value in raw.items()]
    elif isinstance(raw, list):
        rows = raw
    found: dict[str, float] = {}
    for item in rows:
        if not isinstance(item, dict):
            continue
        name = item.get("Name") if item.get("Name") is not None else item.get("name")
        percent = item.get("Percent") if "Percent" in item else item.get("percent")
        if not name:
            continue
        value = _f(percent)
        if value is None:
            continue
        # критерии BioCriteria ждут Neon / Technetium, журнал часто пишет neon / technetium
        key = str(name)
        if key and key[0].islower():
            key = key[0].upper() + key[1:]
        found[key] = value
    return found


@dataclass
class GameState:
    cmdr: str | None = None
    fid: str | None = None
    ship: str | None = None
    ship_name: str | None = None
    # максимальный прыжок из Loadout: нужен для ранга «цена × достижимость»
    jump_range: float = 0.0
    cargo_capacity: int = 0
    # флаги из Loadout.Modules: ангар ТРП и инструменты добычи
    has_vehicle_hangar: bool = False
    has_mining_laser: bool = False
    has_mining_tools: bool = False
    # текущий / последний высаженный ТРП (LaunchSRV)
    srv_type: str | None = None
    srv_type_localised: str | None = None
    game_mode: str | None = None
    mode: str = "Ship"  # Ship | SRV | OnFoot
    system: System = field(default_factory=System)
    current_body_id: int | None = None
    current_body_name: str | None = None
    # тело, по которому только что пришли сигналы (FSS/DSS) — карточка слева
    last_fss_body_id: int | None = None
    status: Status = field(default_factory=Status)
    route: Route = field(default_factory=Route)
    carrier: Carrier = field(default_factory=Carrier)
    # какую вкладку окна показать: route на разгоне к прыжку, bodies в системе
    view_tab: str = "bodies"
    # носитель сменил систему, а координат в журнале нет — их доберёт сеть
    carrier_pos_pending: bool = False
    # корабль в атмосфере / у поверхности — верхний HUD приглушаем
    in_atmosphere: bool = False
    # сразу сохранить систему (после пробы био с координатами)
    persist_needed: bool = False
    _jump_tab_latched: bool = False
    _was_in_supercruise: bool = False
    fsd_target: str | None = None
    fsd_target_class: str | None = None
    # система текущего гиперпрыжка (StartJump). FSDTarget по маршруту приходит
    # в середине отсчёта уже на СЛЕДУЮЩУЮ систему — стрелку он подменять не должен.
    jump_dest: str | None = None
    # сколько опросов Status подряд прыжок уже не идёт — чтобы снять стрелку после отмены
    _jump_idle_polls: int = 0
    # окно био закрыто с начала прыжка, пока в новой системе не будет своего FSS
    bio_hidden_until_fss: bool = False
    # после взлёта / снятия лока: сводка био по системе, пока не залочат планету
    # (игра часто оставляет Destination на старой планете)
    bio_force_system: bool = False
    _bio_ignored_dest_body: int | None = None
    # тело, чью карточку в FSS больше не держим: лок сняли — нужна сводка
    _bio_ignore_fss_id: int | None = None
    # Destination.Body прошлого опроса Status — чтобы поймать снятие лока
    _bio_prev_dest_body: int | None = None
    jumps_in_route: int | None = None
    # журнал прислал NavRoute без списка — надо перечитать NavRoute.json
    navroute_stale: bool = False
    jump_dist: float = 0.0
    session_jumps: int = 0
    session_new_systems: int = 0
    last_jump_ts: float = 0.0
    avg_jump_sec: float = 0.0
    # счётчики сессии для вкладки «Статистика»
    session_distance_ly: float = 0.0
    session_scans: int = 0
    session_new_bodies: int = 0
    session_mapped: int = 0
    session_bio_analyzed: int = 0
    session_started: float = field(default_factory=time.time)
    last_event_ts: float = 0.0
    last_event: str | None = None
    # текущий трек из события Music: по нему видно, открыт ли экран-меню игры
    music_track: str = ""
    # живые метрики добычи: качество камня, выработка, трюм
    mining: MiningMetrics = field(default_factory=MiningMetrics)
    game_running: bool = False
    # Legacy (Elite Dangerous 3.8, Horizons/Beyond) — без Odyssey-бонусов и био-прогноза
    legacy: bool = False
    game_version: str | None = None
    build: str | None = None
    organic_alert: str | None = None
    organic_alert_ts: float = 0.0
    # стоимость данных за сессию (cr)
    session_scan_value: int = 0  # сканы тел с множителями первооткрывателя
    session_map_value: int = 0  # добавка за DSS (картография)
    session_organic_estimate: int = 0  # оценка сданной биологии
    session_sold: int = 0  # реально проданные данные (SellExplorationData)
    session_organic_sold: int = 0  # реально проданная биология (SellOrganicData)
    _jump_times: list[float] = field(default_factory=list)
    _valued_bodies: dict[tuple[int, int], tuple[int, int]] = field(default_factory=dict)
    _new_systems: set[int] = field(default_factory=set)
    _star_pos: dict[int, tuple[float, float, float]] = field(default_factory=dict)
    _star_names: dict[str, tuple[float, float, float]] = field(default_factory=dict)
    # кто открыл систему (имя lower → командир; None = в базе нет имени)
    _discoverers: dict[str, str | None] = field(default_factory=dict)
    _systems_by_me: set[str] = field(default_factory=set)
    # чужие био-точки Canonn: [(короткое имя тела, lat, lon, подпись)]
    canonn_bio: list[tuple[str, float, float, str]] = field(default_factory=list)
    # имя системы → (stars, planets, bodies, missing) из EDSM для Route
    _body_stats: dict[str, tuple[int | None, int | None, int | None, bool]] = field(
        default_factory=dict
    )
    # имя системы → (stars, planets, bodies) из своего кэша на диске / живого журнала
    _local_stats: dict[str, tuple[int, int, int]] = field(default_factory=dict)
    # имя системы → сумма Biological из Spansh dump (для колонки Route)
    _bio_stats: dict[str, int] = field(default_factory=dict)

    # ------------------------------------------------------------- события
    def apply(self, event: dict) -> None:
        name = event.get("event") or ""
        handler = getattr(self, f"_on_{name.lower()}", None)
        self.last_event = name
        self.last_event_ts = time.time()
        if name.startswith("Scan") or name in ("LoadGame", "Location", "FSDJump"):
            self.game_running = True
        # Границы сеанса Rhino для статистики «минерал × элемент»: элемент из
        # `MaterialCollected` не содержит ссылки на залежь, поэтому привязывать
        # его к `MiningRefined` можно только внутри одного сеанса копки.
        # Границы — те же, что переходы, после которых связь заведомо рвётся.
        if name in miningstats.MINING_SESSION_BREAKS:
            self.mining.boundary(name)
        if handler is not None:
            handler(event)

    # --- запуск/система
    # --- сессии
    def reset_session(self, started: float | None = None) -> None:
        """Новый вход в игру (новый файл журнала) — счётчики сессии с нуля.

        Без этого статистика новой сессии приписывала себе продажи и сканы
        предыдущей: игра меняет файл журнала, а счётчики в GameState оставались.
        """
        now = time.time() if started is None else float(started)
        self.session_started = now
        self.session_jumps = 0
        self.session_new_systems = 0
        self.session_distance_ly = 0.0
        self.session_scans = 0
        self.session_new_bodies = 0
        self.session_mapped = 0
        self.session_bio_analyzed = 0
        self.session_scan_value = 0
        self.session_map_value = 0
        self.session_organic_estimate = 0
        self.session_sold = 0
        self.session_organic_sold = 0
        self.last_jump_ts = 0.0
        self.avg_jump_sec = 0.0
        self._jump_times.clear()
        self._new_systems.clear()
        self._valued_bodies.clear()
        self.mining.reset()
        self.mining.started = now

    def _on_fileheader(self, e: dict) -> None:
        self._apply_version(e)
        # начало сессии берём из отметки времени самой игры
        self.reset_session(_journal_timestamp(e))

    # ------------------------------------------------------- где мы находимся
    @property
    def in_game(self) -> bool:
        """Игра запущена и идёт сессия, а не главное меню/лобби."""
        if not self.game_running:
            return False
        return (self.music_track or "") != "MainMenu"

    @property
    def grounded(self) -> bool:
        """Игрок не в космосе: на поверхности, в ТРП или пешком."""
        status = self.status
        return bool(status.landed or status.srv or status.on_foot)

    @property
    def in_space(self) -> bool:
        """В игре и в космосе — только тогда верхний дашборд виден целиком."""
        return self.in_game and not self.grounded and not self.status.docked

    def _on_loadgame(self, e: dict) -> None:
        self.cmdr = e.get("Commander")
        self.fid = e.get("FID")
        self.ship = e.get("Ship")
        self.ship_name = e.get("ShipName")
        self.game_mode = e.get("GameMode")
        self.game_running = True
        self.music_track = ""  # новый вход в игру — экранов-меню ещё нет
        self.reset_session()  # новый вход — новые счётчики сессии
        self._apply_version(e)
        if e.get("Fuel") is not None:
            self.status.fuel_main = float(e.get("Fuel") or 0.0)

    def _apply_version(self, e: dict) -> None:
        """Legacy (3.8) или Live/Odyssey (4.x) — по версии игры в Fileheader/LoadGame."""
        version = e.get("gameversion") or e.get("GameVersion")
        if version:
            self.game_version = str(version)
            self.legacy = str(version).startswith("3.")
        build = e.get("build")
        if build:
            self.build = str(build)

    @property
    def odyssey(self) -> bool:
        return not self.legacy

    def _on_loadout(self, e: dict) -> None:
        self.ship = e.get("Ship") or self.ship
        if e.get("ShipName") is not None:
            self.ship_name = e.get("ShipName") or self.ship_name
        try:
            self.jump_range = float(e.get("MaxJumpRange") or self.jump_range or 0.0)
        except (TypeError, ValueError):
            pass
        try:
            self.cargo_capacity = int(e.get("CargoCapacity") or 0)
        except (TypeError, ValueError):
            self.cargo_capacity = 0
        modules = e.get("Modules")
        if not isinstance(modules, list):
            modules = []
        self.has_vehicle_hangar = loadout_has_vehicle_hangar(modules)
        self.has_mining_laser = loadout_has_mining_laser(modules)
        self.has_mining_tools = loadout_has_mining_tools(modules)

    @property
    def srv_label(self) -> str:
        """Короткое имя текущего ТРП для HUD (`Rhino` / `Scarab` / …)."""
        return srv_type_label(self.srv_type, self.srv_type_localised)

    def _on_launchsrv(self, e: dict) -> None:
        """Высадка в ТРП: тип (Scarab / Scorpion / Rhino) и режим SRV."""
        self.srv_type = str(e.get("SRVType") or "").strip() or None
        local = e.get("SRVType_Localised")
        self.srv_type_localised = str(local).strip() if isinstance(local, str) and local.strip() else None
        self.mode = "SRV"

    def _on_docksrv(self, e: dict) -> None:
        """Возврат ТРП на корабль. Тип оставляем — это последний высаженный ТРП."""
        srv_type = str(e.get("SRVType") or "").strip()
        if srv_type:
            self.srv_type = srv_type
        local = e.get("SRVType_Localised")
        if isinstance(local, str) and local.strip():
            self.srv_type_localised = local.strip()
        self.mode = "Ship"

    def _on_shutdown(self, _e: dict) -> None:
        self.game_running = False
        # после выхода из игры трек не должен держать панели приглушёнными
        self.music_track = ""

    def _on_music(self, e: dict) -> None:
        """Трек музыки: по нему узнаём открытые экраны (Carrier Management, карты)."""
        track = e.get("MusicTrack")
        if isinstance(track, str) and track:
            self.music_track = track

    # --- добыча: качество камня (ProspectedAsteroid), выработка (MiningRefined/Cargo)
    def _on_prospectedasteroid(self, e: dict) -> None:
        self.mining.apply(dict(e, event="ProspectedAsteroid"))

    def _on_miningrefined(self, e: dict) -> None:
        self.mining.apply(dict(e, event="MiningRefined"), surface=self._surface_mining_context())

    def _on_materialcollected(self, e: dict) -> None:
        """Сырьё со дна: по нему строится матрица «минерал × элемент».

        Обработчика не было вовсе — события приходили и терялись, поэтому
        статистика по элементам никогда бы не заполнилась.
        """
        self.mining.apply(dict(e, event="MaterialCollected"))

    def _surface_mining_context(self) -> dict | None:
        """Координаты для залежи Rhino/SRV: только на поверхности с lat/lon."""
        st = self.status
        if st.supercruise or st.docked:
            return None
        if not st.has_lat_long or st.lat is None or st.lon is None:
            return None
        # Large Planetary Vehicle / Scarab: IN_SRV; запасной критерий — низкая высота
        if not (st.srv or (st.altitude is not None and st.altitude < 500.0)):
            return None
        body_id = st.body_id if st.body_id is not None else self.current_body_id
        return {
            "lat": float(st.lat),
            "lon": float(st.lon),
            "radius": float(st.planet_radius or 0.0),
            "system": self.system.name or "",
            "body": st.body_name or self.current_body_name or "",
            "body_id": body_id,
        }

    def _on_cargo(self, e: dict) -> None:
        self.mining.apply(dict(e, event="Cargo"))

    def _on_marketsell(self, e: dict) -> None:
        self.mining.apply(dict(e, event="MarketSell"))

    def _set_system(self, e: dict) -> None:
        pos = e.get("StarPos")
        address = e.get("SystemAddress")
        name = e.get("StarSystem")
        changed = address is not None and address != self.system.address
        if changed:
            self.system = System(address=address, name=name)
            self.current_body_id = None
            self.current_body_name = None
            self.last_fss_body_id = None
        self.system.address = address or self.system.address
        self.system.name = name or self.system.name
        if isinstance(pos, (list, tuple)) and len(pos) == 3:
            self.system.star_pos = (float(pos[0]), float(pos[1]), float(pos[2]))
            self._remember_star(self.system.address, self.system.name, self.system.star_pos)
            # точные координаты из журнала — в кэш, чтобы маршрут носителя их не пересчитывал
            if self.system.name:
                try:
                    syspos.remember(self.system.name, self.system.star_pos)
                except Exception:
                    pass
        if e.get("Population") is not None:
            self.system.population = e.get("Population")
        if e.get("FuelLevel") is not None:
            self.status.fuel_main = float(e.get("FuelLevel") or 0.0)
        body = e.get("Body")
        if body:
            self.current_body_name = body
            if e.get("BodyID") is not None:
                self.current_body_id = e.get("BodyID")

    def _on_location(self, e: dict) -> None:
        self._set_system(e)
        self.view_tab = "bodies"
        self._jump_tab_latched = False
        if e.get("Docked"):
            self.mode = "Ship"

    def _on_carrierjump(self, e: dict) -> None:
        """Прыжок носителя, на котором мы сидим: прибытие в систему и новая точка носителя."""
        self._on_location(e)
        cid = e.get("MarketID") or e.get("CarrierID")
        own = self.carrier.carrier_id
        callsign = (self.carrier.callsign or "").lower()
        station = (e.get("StationName") or "").lower()
        if own and cid and int(cid) != int(own) and station != callsign:
            return
        if not own and station != callsign and not e.get("CarrierID"):
            return
        self.bio_hidden_until_fss = True
        self._consume_jump_fuel(e.get("SystemAddress"), e.get("StarPos"))
        self._clear_carrier_jump()
        self._arm_carrier_cooldown(_journal_ts(e.get("timestamp")))
        self._move_carrier(e.get("StarSystem"), e.get("SystemAddress"), e.get("BodyID"), e.get("StarPos"))

    def _on_fsdjump(self, e: dict) -> None:
        self._set_system(e)
        self.view_tab = "bodies"
        self._jump_tab_latched = False
        now = time.time()
        if self.last_jump_ts:
            self._jump_times.append(now - self.last_jump_ts)
            self._jump_times = self._jump_times[-10:]
            self.avg_jump_sec = sum(self._jump_times) / len(self._jump_times)
        self.last_jump_ts = now
        self.session_jumps += 1
        self.jump_dist = float(e.get("JumpDist") or 0.0)
        self.session_distance_ly += self.jump_dist
        if e.get("FuelLevel") is not None:
            self.status.fuel_main = float(e.get("FuelLevel") or 0.0)
        self.current_body_id = None
        self.current_body_name = None
        star_class = e.get("StarClass")
        if star_class:
            self.stamp_route_star_class(e.get("StarSystem") or self.system.name, str(star_class))
        self.fsd_target = None
        self.fsd_target_class = None
        self.jump_dest = None
        self._jump_idle_polls = 0
        self.bio_hidden_until_fss = True
        self.bio_force_system = False
        self._bio_ignored_dest_body = None
        self._bio_ignore_fss_id = None
        self._bio_prev_dest_body = None

    def _on_startjump(self, e: dict) -> None:
        """Гиперпрыжок — смотрим маршрут. Разгон в суперкруиз вкладку не трогает."""
        if (e.get("JumpType") or "").lower() == "hyperspace":
            self.view_tab = "route"
            self._jump_tab_latched = True
            self.bio_hidden_until_fss = True
            dest = e.get("StarSystem")
            if dest:
                self.jump_dest = str(dest)
                self.fsd_target = self.jump_dest

    def _on_carrierlocation(self, e: dict) -> None:
        self.carrier.carrier_id = e.get("CarrierID") or self.carrier.carrier_id
        # после офлайн-прыжка игра шлёт CarrierLocation в новую систему — списываем тритий
        arrived = False
        if self.carrier.jump_pending:
            self._consume_jump_fuel(e.get("SystemAddress"), e.get("StarPos"))
            arrived = True
        self._clear_carrier_jump()
        if arrived:
            self._arm_carrier_cooldown(_journal_ts(e.get("timestamp")))
        self._move_carrier(e.get("StarSystem"), e.get("SystemAddress"), e.get("BodyID"), e.get("StarPos"))

    def _on_carrierjumprequest(self, e: dict) -> None:
        """Носитель заложил прыжок. После DepartureTime локация обновится сама (без CarrierLocation)."""
        if not self._is_own_carrier(e):
            return
        dest = e.get("SystemName") or e.get("StarSystem") or e.get("Body")
        if isinstance(dest, (int, float)):
            dest = None
        self.carrier.jump_from_system = self.carrier.system
        self.carrier.jump_dest_system = str(dest) if dest else None
        address = e.get("SystemAddress")
        self.carrier.jump_dest_address = int(address) if address is not None else None
        body = e.get("BodyID")
        self.carrier.jump_dest_body_id = int(body) if body is not None else None
        dep = _journal_ts(e.get("DepartureTime"))
        # без времени в журнале не двигаем сразу — иначе «прыжок» пропадает из UI
        self.carrier.jump_departure = dep if dep is not None else time.time() + 15 * 60
        # заложили следующий — остывание уже не актуально
        self.carrier.jump_cooldown_until = None
        self.apply_due_carrier_jump()

    def _on_carrierjumpcancelled(self, e: dict) -> None:
        if not self._is_own_carrier(e):
            return
        self._clear_carrier_jump()

    def _is_own_carrier(self, e: dict) -> bool:
        cid = e.get("CarrierID") or e.get("MarketID")
        own = self.carrier.carrier_id
        if own and cid is not None:
            try:
                return int(cid) == int(own)
            except (TypeError, ValueError):
                return False
        return bool(own) or cid is not None

    def _clear_carrier_jump(self) -> None:
        self.carrier.jump_from_system = None
        self.carrier.jump_dest_system = None
        self.carrier.jump_dest_address = None
        self.carrier.jump_dest_body_id = None
        self.carrier.jump_departure = None

    def _arm_carrier_cooldown(self, arrived_at: float | None = None) -> None:
        """Старт 5‑минутного остывания после прибытия носителя."""
        at = float(arrived_at) if arrived_at is not None else time.time()
        self.carrier.jump_cooldown_until = at + CARRIER_JUMP_COOLDOWN_SEC

    def _consume_jump_fuel(self, dest_address=None, dest_pos=None) -> int | None:
        """Списать тритий за завершённый прыжок (оценка по формуле Spansh)."""
        if self.carrier.fuel_level is None or self.carrier.cargo_used is None:
            return None
        start = self.carrier.star_pos
        if start is None and self.carrier.address is not None:
            start = self._star_pos.get(int(self.carrier.address)) or galaxy.id64_position(self.carrier.address)
        end = None
        if isinstance(dest_pos, (list, tuple)) and len(dest_pos) == 3:
            try:
                end = (float(dest_pos[0]), float(dest_pos[1]), float(dest_pos[2]))
            except (TypeError, ValueError):
                end = None
        address = dest_address if dest_address is not None else self.carrier.jump_dest_address
        if end is None and address is not None:
            end = self._star_pos.get(int(address)) or galaxy.id64_position(address)
        if not start or not end:
            return None
        cost = jump_tritium_cost(math.dist(start, end), self.carrier.cargo_used, self.carrier.fuel_level)
        self.carrier.fuel_level = max(0.0, float(self.carrier.fuel_level) - cost)
        return cost

    def apply_due_carrier_jump(self) -> bool:
        """Если время отбытия прошло — переносим носитель в целевую систему."""
        dep = self.carrier.jump_departure
        if dep is None or not self.carrier.jump_dest_system:
            return False
        # небольшой запас на рассинхрон часов; раньше ждали 30 с — UI уже показывал 0:00,
        # а звук/смена системы опаздывали на полминуты
        if time.time() < float(dep) + 2.0:
            return False
        system = self.carrier.jump_dest_system
        address = self.carrier.jump_dest_address
        body_id = self.carrier.jump_dest_body_id
        self._consume_jump_fuel(address, None)
        self._clear_carrier_jump()
        # остывание от фактического DepartureTime, а не от момента тика
        self._arm_carrier_cooldown(dep)
        self._move_carrier(system, address, body_id, None)
        return True

    def _move_carrier(self, system: str | None, address, body_id, star_pos) -> None:
        """Новая система носителя. Старые координаты больше не годятся: в CarrierLocation их нет."""
        moved = False
        if address is not None and self.carrier.address is not None and int(address) != int(self.carrier.address):
            moved = True
        elif system and self.carrier.system and str(system).lower() != self.carrier.system.lower():
            moved = True
        if moved:
            self.carrier.star_pos = None
            self.carrier.pos_approx = False
        if system:
            self.carrier.system = system
        if address is not None:
            self.carrier.address = int(address)
        if body_id is not None:
            self.carrier.body_id = body_id
        if isinstance(star_pos, (list, tuple)) and len(star_pos) == 3:
            self.carrier.star_pos = (float(star_pos[0]), float(star_pos[1]), float(star_pos[2]))
            self.carrier.pos_approx = False
        self._adopt_carrier_pos()
        self.carrier_pos_pending = self.carrier.star_pos is None and bool(self.carrier.system or self.carrier.address is not None)

    def _on_carrierstats(self, e: dict) -> None:
        self.carrier.carrier_id = e.get("CarrierID") or self.carrier.carrier_id
        if e.get("Callsign"):
            self.carrier.callsign = e.get("Callsign")
        if e.get("Name"):
            self.carrier.name = e.get("Name")
        used = space_usage_used(e.get("SpaceUsage"))
        if used is not None:
            self.carrier.cargo_used = used
        if e.get("FuelLevel") is not None:
            self.carrier.fuel_level = float(e.get("FuelLevel") or 0.0)
            # в CarrierStats нет FuelCapacity: у носителя бак 1000 т
            self.carrier.fuel_capacity = float(e.get("FuelCapacity") or CARRIER_FUEL_CAP)
        elif e.get("FuelCapacity") is not None:
            self.carrier.fuel_capacity = float(e.get("FuelCapacity") or 0.0)

    def _on_carrierdepositfuel(self, e: dict) -> None:
        """Дозалив трития в отсек: Total — сколько стало после дозалива."""
        if e.get("Total") is not None:
            self.carrier.fuel_level = float(e.get("Total") or 0.0)
            if not self.carrier.fuel_capacity:
                self.carrier.fuel_capacity = CARRIER_FUEL_CAP

    def _remember_star(
        self,
        address: int | None,
        name: str | None,
        pos: tuple[float, float, float] | None,
    ) -> None:
        if not pos:
            return
        if address is not None:
            self._star_pos[int(address)] = pos
        if name:
            self._star_names[name.lower()] = pos
        self._adopt_carrier_pos()

    def set_carrier_pos_approx(self, pos: tuple[float, float, float] | None) -> None:
        """Приблизительные координаты из id64, пока точных (EDSM/Spansh/журнал) нет."""
        if not pos or self.carrier.star_pos is not None:
            return
        self.carrier.star_pos = (float(pos[0]), float(pos[1]), float(pos[2]))
        self.carrier.pos_approx = True
        # carrier_pos_pending не трогаем: точные координаты по-прежнему ищутся

    def carrier_distance_is_approx(self) -> bool:
        """Расстояние до карриера посчитано по приблизительным координатам (id64)."""
        return bool(self.carrier.pos_approx and self.carrier.star_pos)

    def _adopt_carrier_pos(self) -> None:
        if self.carrier.star_pos and not self.carrier.pos_approx:
            return
        pos = None
        if self.carrier.address is not None:
            pos = self._star_pos.get(int(self.carrier.address))
        if pos is None and self.carrier.system:
            pos = self._star_names.get(self.carrier.system.lower())
        if pos is None:
            for hop in self.route.hops:
                same_addr = self.carrier.address is not None and hop.address == self.carrier.address
                same_name = bool(self.carrier.system) and hop.system.lower() == self.carrier.system.lower()
                if (same_addr or same_name) and hop.star_pos:
                    pos = hop.star_pos
                    break
        if pos is not None:
            self.carrier.star_pos = pos
            self.carrier.pos_approx = False
            self.carrier_pos_pending = False

    def carrier_star_pos(self) -> tuple[float, float, float] | None:
        self._adopt_carrier_pos()
        return self.carrier.star_pos

    def carrier_distance_ly(self) -> float | None:
        """None — носителя нет или нет координат. 0 — он в текущей системе."""
        if not self.carrier.known:
            return None
        here = self.system.address is not None and self.carrier.address is not None and int(
            self.system.address
        ) == int(self.carrier.address)
        if not here and self.carrier.system and self.system.name:
            here = self.carrier.system.lower() == self.system.name.lower()
        if here:
            return 0.0
        pos = self.carrier_star_pos()
        if not pos or not self.system.star_pos:
            return None
        return math.dist(pos, self.system.star_pos)

    def _on_navroute(self, e: dict) -> None:
        if self.route.locked or self.jumping_away:
            return
        # Игра часто пишет в журнал только {"event":"NavRoute"} без массива Route.
        # Полный список систем лежит в NavRoute.json — его перечитает журнал-вотчер.
        if e.get("Route"):
            self.route = Route.from_navroute(e)
            self.navroute_stale = False
            self.sync_route_discoverers()
        else:
            self.navroute_stale = True

    def _on_navrouteclear(self, _e: dict) -> None:
        if self.route.locked or self.jumping_away:
            return
        if self.route.source == "game":
            self.route = Route()

    def _on_fsdtarget(self, e: dict) -> None:
        # По построенному маршруту игра пишет FSDTarget через несколько секунд
        # после StartJump уже на систему ПОСЛЕ текущей. Пока прыжок идёт,
        # стрелка держится на StarSystem из StartJump.
        if self.jump_dest and self._hyperspace_jump_active():
            return
        if self.jump_dest:
            # отсчёт сняли, система не сменилась — био снова можно показать
            self.bio_hidden_until_fss = False
        self.jump_dest = None
        self.fsd_target = e.get("Name")
        self.fsd_target_class = e.get("StarClass")
        self.jumps_in_route = e.get("RemainingJumpsInRoute")

    def _hyperspace_jump_active(self) -> bool:
        return self.status.fsd_charging or self.status.flag(FLAG_FSD_JUMP)

    @property
    def jumping_away(self) -> bool:
        """Зарядка FSD в другую систему (или уже прыгаем): био этой системы не нужно."""
        return self._hyperspace_spool() or self.status.flag(FLAG_FSD_JUMP)

    # --- тела и биология
    def _on_scan(self, e: dict) -> None:
        body_id = e.get("BodyID")
        if body_id is None:
            return
        # статистика сессии: всего сканов и сколько тел никто до нас не находил
        self.session_scans += 1
        if e.get("WasDiscovered") is False:
            self.session_new_bodies += 1
        body = self.system.bodies.get(body_id)
        if body is None:
            body = Body(body_id=body_id, name=e.get("BodyName") or "")
            self.system.bodies[body_id] = body
        body.name = e.get("BodyName") or body.name
        # EDSM/EDDN могли подложить тело раньше с remote=True — свой Scan
        # делает его локальным, иначе Route «Тела» залипает на 0/N.
        body.remote = False
        if body.source in (None, "EDSM", "Spansh", "EDDN"):
            body.source = "journal"
        if e.get("StarType"):
            body.is_star = True
            body.star_type = e.get("StarType")
            body.sub_class = e.get("Subclass")
            body.stellar_mass = float(e.get("StellarMass") or 0.0)
        body.planet_class = e.get("PlanetClass") or body.planet_class
        if e.get("Radius") is not None:
            body.radius = float(e.get("Radius") or 0.0)
        if e.get("MassEM") is not None:
            body.mass_em = float(e.get("MassEM") or 0.0)
        body.surface_temp = _f(e.get("SurfaceTemperature")) or body.surface_temp
        body.surface_gravity = _f(e.get("SurfaceGravity")) or body.surface_gravity
        body.surface_pressure = _f(e.get("SurfacePressure"))
        if e.get("Atmosphere") is not None:
            body.atmosphere = e.get("Atmosphere")
        # AtmosphereType из журнала точнее, чем разбор строки Atmosphere
        if e.get("AtmosphereType"):
            body.atmosphere_type_hint = str(e.get("AtmosphereType"))
        comp = parse_atmosphere_composition(e.get("AtmosphereComposition"))
        if comp:
            body.atmosphere_composition = comp
        body.volcanism = e.get("Volcanism") or body.volcanism
        mats = parse_materials(e.get("Materials"))
        if mats:
            body.materials = mats
        if e.get("Landable") is not None:
            body.landable = bool(e.get("Landable"))
        body.distance_ls = _f(e.get("DistanceFromArrivalLS")) or body.distance_ls
        body.semi_major_axis = _f(e.get("SemiMajorAxis")) or body.semi_major_axis
        parents = e.get("Parents")
        if isinstance(parents, list):
            ids: list[int] = []
            for parent in parents:
                if isinstance(parent, dict):
                    for value in parent.values():
                        if isinstance(value, int):
                            ids.append(value)
            body.parent_ids = ids
        if body.is_star and body.star_type and (body_id == 0 or not body.parent_ids):
            self.stamp_route_star_class(self.system.name, str(body.star_type))
        body.terraform_state = e.get("TerraformState") or body.terraform_state
        rings = e.get("Rings")
        # Пояс у звезды в журнале висит на самой звезде, но добывают его в кластерах.
        # Значок пояса — у планет с кольцами и у тел «Belt Cluster», не у звезды.
        if body.is_star or body.star_type:
            body.has_rings = False
        elif isinstance(rings, list):
            body.has_rings = _mineable_belt(rings, body.name)
            body.ring_types = _ring_type_names(rings)
            body.ring_density = _best_ring_density(rings)
        elif is_belt_body(body.name):
            body.has_rings = True
        reserve = e.get("ReserveLevel")
        if isinstance(reserve, str) and reserve:
            body.reserve_level = reserve[len("eReserveLevel_"):] if reserve.startswith("eReserveLevel_") else reserve
        if e.get("WasDiscovered") is not None:
            body.was_discovered = bool(e.get("WasDiscovered"))
        self._note_first_discovery(e)
        if e.get("WasMapped") is not None:
            body.was_mapped = bool(e.get("WasMapped"))
        if e.get("WasFootfalled") is not None:
            body.was_footfalled = bool(e.get("WasFootfalled"))
        if e.get("BodyCount") is not None:
            self.system.body_count = e.get("BodyCount")
        if is_ring_body(body.name):
            self._merge_ring_hotspots_to_parent(body)
        self._account_scan(body_id)

    def _note_first_discovery(self, e: dict) -> None:
        """Звезда с WasDiscovered=false — эту систему открыли мы."""
        if e.get("WasDiscovered") is not False or not e.get("StarType"):
            return
        address = e.get("SystemAddress") or self.system.address
        if address is None:
            return
        address = int(address)
        if self.system.address is not None and int(self.system.address) != address:
            return
        self.system.discovered_by_me = True
        if address not in self._new_systems:
            self._new_systems.add(address)
            self.session_new_systems = len(self._new_systems)
        name = e.get("StarSystem") or self.system.name
        if name:
            self.note_system_discoverer(str(name), None, by_me=True)

    def note_system_discoverer(
        self,
        system: str,
        commander: str | None,
        *,
        by_me: bool = False,
        cmdr: str | None = None,
    ) -> None:
        """Запомнить первооткрывателя системы и проставить на хопы маршрута."""
        key = system.strip().lower()
        if not key:
            return
        who = (commander or "").strip() or None
        me = (cmdr or self.cmdr or "").strip().lower()
        if by_me or (who and me and who.lower() == me):
            self._systems_by_me.add(key)
            self._discoverers[key] = who or self.cmdr
        elif key not in self._systems_by_me:
            self._discoverers[key] = who
        self.sync_route_discoverers()

    def discoverer_of(self, system: str) -> str | None:
        """Имя первооткрывателя системы по EDSM (или сам командир)."""
        key = system.lower()
        if key in self._systems_by_me:
            return self.cmdr or None
        return self._discoverers.get(key)

    def stamp_route_star_class(self, system: str | None, star_class: str | None) -> None:
        """Проставить класс звезды на hop'ах маршрута (FSDJump / Scan)."""
        name = (system or "").strip()
        klass = (star_class or "").strip()
        if not name or not klass or not self.route.hops:
            return
        key = name.lower()
        for hop in self.route.hops:
            if hop.system.lower() == key:
                hop.star_class = klass

    def sync_route_discoverers(self) -> None:
        for hop in self.route.hops:
            key = hop.system.lower()
            if key in self._systems_by_me:
                hop.discovered_by_me = True
                if not hop.discovered_by and self.cmdr:
                    hop.discovered_by = self.cmdr
            elif key in self._discoverers:
                hop.discovered_by_me = False
                hop.discovered_by = self._discoverers[key]
            stats = self._body_stats.get(key)
            local = self._local_stats.get(key)
            if local is not None and local[2] > 0:
                # свой кэш (журнал + сохранённые сканы) свежее запроса EDSM «до визита»
                if stats is None or stats[3] or local[2] >= (stats[2] or 0):
                    stats = (local[0], local[1], local[2], False)
            if stats is not None:
                stars, planets, bodies, missing = stats
                hop.edsm_stars = stars
                hop.edsm_planets = planets
                hop.edsm_bodies = bodies
                hop.edsm_missing = bool(missing)
            if key in self._bio_stats:
                hop.spansh_bio = int(self._bio_stats[key])

    def note_system_bio(self, system: str, bio_signals: int) -> None:
        """Biological из Spansh dump → хопы маршрута."""
        key = system.strip().lower()
        if not key:
            return
        self._bio_stats[key] = max(0, int(bio_signals))
        for hop in self.route.hops:
            if hop.system.lower() == key:
                hop.spansh_bio = self._bio_stats[key]

    def note_local_system(self, system: "System") -> None:
        """Система из своего кэша/журнала → хопы маршрута (состав и «открыл я»)."""
        key = (system.name or "").strip().lower()
        if not key or not system.bodies:
            return
        stars, planets, bodies = system.route_stats()
        self._local_stats[key] = (stars, planets, bodies)
        if system.discovered_by_me:
            self.note_system_discoverer(system.name, None, by_me=True)
        else:
            self.sync_route_discoverers()

    def note_system_body_stats(
        self,
        system: str,
        *,
        stars: int | None = None,
        planets: int | None = None,
        bodies: int | None = None,
        missing: bool = False,
    ) -> None:
        """Состав системы с EDSM → хопы маршрута."""
        key = system.strip().lower()
        if not key:
            return
        self._body_stats[key] = (stars, planets, bodies, missing)
        self.sync_route_discoverers()

    def _on_fssdiscoveryscan(self, e: dict) -> None:
        """Хонк FSS: точное число тел и сигналов в текущей системе."""
        if e.get("SystemAddress") is not None and self.system.address is not None:
            if int(e["SystemAddress"]) != int(self.system.address):
                return
        if e.get("SystemName") and not self.system.name:
            self.system.name = e.get("SystemName")
        if e.get("BodyCount") is not None:
            try:
                self.system.body_count = int(e["BodyCount"])
            except (TypeError, ValueError):
                pass
        if e.get("NonBodyCount") is not None:
            try:
                self.system.nonbody_count = int(e["NonBodyCount"])
            except (TypeError, ValueError):
                pass
        if e.get("Progress") is not None:
            try:
                self.system.fss_progress = float(e["Progress"])
            except (TypeError, ValueError):
                pass
        self.view_tab = "bodies"

    def _on_fssallbodiesfound(self, e: dict) -> None:
        """Все тела системы просканированы в FSS — прогресс 100%."""
        if e.get("SystemAddress") is not None and self.system.address is not None:
            if int(e["SystemAddress"]) != int(self.system.address):
                return
        if e.get("Count") is not None and self.system.body_count is None:
            try:
                self.system.body_count = int(e["Count"])
            except (TypeError, ValueError):
                pass
        self.system.fss_progress = 1.0

    def _account_scan(self, body_id: int | None = None, mapped: bool = False) -> None:
        """Считает стоимость тела: скан сразу, картографию — по факту DSS."""
        body = self.system.body(body_id)
        if body is None:
            return
        breakdown = body_values(body, odyssey=self.odyssey)
        if breakdown is None:
            return
        key = (self.system.address or 0, body.body_id)
        scan_done, map_done = self._valued_bodies.get(key, (0, 0))
        if breakdown.scan > scan_done:
            self.session_scan_value += breakdown.scan - scan_done
            scan_done = breakdown.scan
        if mapped:
            delta = max(0, (breakdown.mapped - breakdown.scan) - map_done)
            if delta:
                self.session_map_value += delta
                map_done += delta
        self._valued_bodies[key] = (scan_done, map_done)

    def _signals_target(self, body: Body) -> Body:
        """Куда писать сигналы: hotspot кольца — на планету-носителя."""
        if is_ring_body(body.name):
            parent = self._planet_for_ring_body(body)
            if parent is not None:
                return parent
        return body

    def _merge_ring_hotspots_to_parent(self, ring: Body) -> Body | None:
        """Переносит hotspot с кольца на планету; возвращает родителя или None."""
        if not is_ring_body(ring.name) or not ring.hotspots:
            return self._planet_for_ring_body(ring) if is_ring_body(ring.name) else None
        parent = self._planet_for_ring_body(ring)
        if parent is None:
            return None
        for name, count in ring.hotspots.items():
            parent.hotspots[name] = max(int(parent.hotspots.get(name) or 0), int(count or 0))
        ring.hotspots.clear()
        parent.has_rings = True
        return parent

    def _on_fssbodysignals(self, e: dict) -> None:
        body = self._ensure_body(e)
        if body is None:
            return
        target = self._signals_target(body)
        _apply_signal_counts(target, e.get("Signals") or [])
        target.signals_known = True
        target.signals_local = True
        self._note_local_bio(target)
        if target is not body and is_ring_body(body.name):
            body.signals_known = True
            body.signals_local = True
        self.last_fss_body_id = target.body_id

    def _saa_is_rings_only(self, body: Body, e: dict) -> bool:
        """True, если событие — DSS колец/пояса, а не картография поверхности планеты."""
        if is_ring_body(body.name) or is_belt_body(body.name):
            return True
        # EfficiencyTarget=0 типичен для кольца; у планет обычно 6–7.
        try:
            efficiency = int(e.get("EfficiencyTarget")) if e.get("EfficiencyTarget") is not None else None
        except (TypeError, ValueError):
            efficiency = None
        planet = (body.planet_class or "").lower()
        gas = "gas giant" in planet
        if efficiency == 0 and (body.has_rings or gas):
            return True
        signals = e.get("Signals")
        if isinstance(signals, list) and signals:
            has_bio_geo = False
            has_mineral = False
            for sig in signals:
                if not isinstance(sig, dict):
                    continue
                kind = (sig.get("Type") or "").lower()
                local = (sig.get("Type_Localised") or "").lower()
                if "biological" in kind or "geological" in kind:
                    has_bio_geo = True
                elif "planetarymining" in kind or "mining location" in local:
                    has_bio_geo = True
                elif _hotspot_name(sig):
                    has_mineral = True
            if has_mineral and not has_bio_geo and not (e.get("Genuses") or []) and (body.has_rings or gas):
                return True
        return False

    def _on_saasignalsfound(self, e: dict) -> None:
        body = self._ensure_body(e)
        if body is None:
            return
        target = self._signals_target(body)
        rings_only = self._saa_is_rings_only(body, e)
        body.signals_known = True
        body.signals_local = True
        if rings_only:
            # Кольцо/пояс: минералы на планете, ✔ DSS поверхности не ставим.
            if is_ring_body(body.name) or is_belt_body(body.name):
                body.dss_scanned = True
            target.rings_mapped = True
            target.has_rings = True
        else:
            body.dss_scanned = True
        _apply_signal_counts(target, e.get("Signals") or [], merge_bio=True)
        if target is not body:
            target.signals_known = True
            target.signals_local = True
            target.has_rings = True
        else:
            genuses = e.get("Genuses") or []
            if genuses:
                body.genuses = {}
                for item in genuses:
                    genus = item.get("Genus")
                    if genus:
                        body.genuses[str(genus)] = int(item.get("Count") or 1)
        self.last_fss_body_id = target.body_id
        self._note_local_bio(target)
        self._account_scan(body.body_id, mapped=True)

    def _note_local_bio(self, body: Body) -> None:
        """Свой FSS/DSS с биологией снова открывает окно био после прыжка."""
        if (body.bio_signals or 0) > 0 or body.genuses:
            self.bio_hidden_until_fss = False

    def bio_panel_suppressed(self) -> bool:
        """Прыжок в другую систему прячет окно био до нового FSS."""
        if self.bio_hidden_until_fss or self.jump_dest:
            return True
        if self.status.flag(FLAG_FSD_JUMP):
            return True
        return self._hyperspace_spool()

    def _on_saascancomplete(self, e: dict) -> None:
        self.session_mapped += 1
        body = self._ensure_body(e)
        if body is None:
            return
        rings_only = self._saa_is_rings_only(body, e)
        if rings_only:
            if is_ring_body(body.name) or is_belt_body(body.name):
                body.dss_scanned = True
                parent = self._merge_ring_hotspots_to_parent(body)
                if parent is not None:
                    parent.rings_mapped = True
                    parent.has_rings = True
                else:
                    body.rings_mapped = True
            else:
                # Игра иногда вешает кольцевой DSS на BodyID газового гиганта.
                body.rings_mapped = True
                body.has_rings = True
                # Не ставим dss_scanned — поверхность гиганта не картографировали.
            self._account_scan(body.body_id, mapped=True)
            return
        body.dss_scanned = True
        self._merge_ring_hotspots_to_parent(body)
        self._account_scan(body.body_id, mapped=True)

    def _on_sellexplorationdata(self, e: dict) -> None:
        try:
            self.session_sold += int(e.get("TotalEarnings") or 0)
        except (TypeError, ValueError):
            pass

    def _on_multisellexplorationdata(self, e: dict) -> None:
        for system in e.get("Systems") or []:
            try:
                self.session_sold += int(system.get("Earned") or system.get("Earnings") or 0)
            except (TypeError, ValueError):
                continue

    def _on_sellorganicdata(self, e: dict) -> None:
        total = 0
        for item in e.get("BioData") or []:
            try:
                total += int(item.get("Value") or 0) + int(item.get("Bonus") or 0)
            except (TypeError, ValueError):
                continue
        self.session_organic_sold += total

    def _on_scanorganic(self, e: dict) -> None:
        body = self._ensure_body(e)
        if body is None:
            return
        genus = e.get("Genus")
        species = e.get("Species")
        variant = e.get("Variant")
        key = species or genus or "unknown"
        organic = body.organisms.get(key)
        if organic is None:
            organic = Organic(key=key)
            body.organisms[key] = organic
        organic.genus = genus or organic.genus
        organic.species = species or organic.species
        organic.variant = variant or organic.variant
        organic.genus_local = e.get("Genus_Localised") or organic.genus_local
        organic.species_local = e.get("Species_Localised") or organic.species_local
        organic.variant_local = e.get("Variant_Localised") or organic.variant_local
        if "WasLogged" in e:
            organic.was_logged = bool(e.get("WasLogged"))
        scan_type = (e.get("ScanType") or "").lower()
        # координаты: Status в момент скана; в событии их нет — при replay берём из кэша
        lat = _f(e.get("Latitude"))
        lon = _f(e.get("Longitude"))
        if lat is None or lon is None:
            lat, lon = self.status.lat, self.status.lon
        if scan_type == "log":
            organic.samples = max(organic.samples, 1)
            self._alert(t("hud.alert_first", genus=organic.genus_en))
        elif scan_type == "sample":
            organic.samples = max(organic.samples, 2)
            self._alert(t("hud.alert_second", genus=organic.genus_en))
        elif scan_type in ("analyse", "analyze"):
            organic.samples = 3
            organic.analysed = True
            self.session_bio_analyzed += 1
            self.session_organic_estimate += organic.payout
            self._alert(t("hud.alert_done", genus=organic.genus_en))
        if lat is not None and lon is not None and scan_type in ("log", "sample"):
            Body._merge_sample_pos(organic, float(lat), float(lon))
            self._add_bio_spot(body, float(lat), float(lon), genus, organic.genus_en or "био")
        # прогресс проб (счётчик и координаты) всегда пишем на диск — переживает выход из игры/EDHUD
        self.persist_needed = True
        organic.last_ts = time.time()

    def _on_codexentry(self, e: dict) -> None:
        """Координата организма: кодекс пишет её при скане на теле."""
        lat, lon = _f(e.get("Latitude")), _f(e.get("Longitude"))
        if lat is None or lon is None:
            return
        name = e.get("Name") or ""
        category = e.get("Category") or ""
        sub = e.get("SubCategory") or ""
        if "Codex_Ent_" not in name and "Biology" not in category and "Organic" not in sub:
            return
        address = e.get("SystemAddress")
        if address is not None and self.system.address is not None and int(address) != int(self.system.address):
            return
        body = self._ensure_body(
            {
                "BodyID": e.get("BodyID"),
                "BodyName": e.get("BodyName") or "",
                "SystemAddress": address,
            }
        )
        if body is None:
            return
        genus = codex.genus_key_from_name(name)
        if not genus:
            return
        label = e.get("Name_Localised") or codex.display_name(name)
        self._add_bio_spot(body, lat, lon, genus, label)

    def _add_bio_spot(self, body: Body, lat: float, lon: float, genus: str | None, label: str) -> None:
        radius = body.radius or self.status.planet_radius or 0.0
        for spot in body.bio_spots:
            if surface_distance(lat, lon, float(spot["lat"]), float(spot["lon"]), radius) < 30:
                return
        body.bio_spots.append(
            {"lat": float(lat), "lon": float(lon), "genus": genus, "name": label}
        )

    def _on_died(self, _e: dict) -> None:
        # при смерти прогресс проб сбрасывается
        for organic in self._current_body_organisms():
            if not organic.analysed:
                organic.samples = 0
                organic.sample_pos.clear()

    _on_resurrect = _on_died

    # --- перемещения/режим
    def _arm_bio_system_overview(self, body_id: int | None = None) -> None:
        """Взлёт / уход с тела: слева снова все био, пока не будет нового лока планеты."""
        ignored = body_id
        if ignored is None:
            ignored = self.status.destination_body
        if ignored is None:
            ignored = self.current_body_id
        if ignored is None:
            ignored = self.status.body_id
        self.bio_force_system = True
        self._bio_ignored_dest_body = int(ignored) if ignored is not None else None

    def reset_bio_overview(self) -> None:
        """Ручной сброс: слева снова все био системы, даже если FSS/лок держат планету."""
        self._bio_ignore_fss_id = self.last_fss_body_id
        self.bio_force_system = True
        # залоченная планета / «рядом с телом» не должны сразу вернуть карточку
        ignored = self.status.destination_body
        if ignored is None:
            ignored = self.current_body_id
        if ignored is None:
            ignored = self.status.body_id
        self._bio_ignored_dest_body = int(ignored) if ignored is not None else None

    def _note_bio_destination(self) -> None:
        """Лок планеты сняли → сводка всех био (даже если в FSS висит карточка этого тела)."""
        previous = self._bio_prev_dest_body
        current = self.status.destination_body
        self._bio_prev_dest_body = current
        if current == previous:
            return
        # лок поставили — карточку держим снова
        if current:
            self._bio_ignore_fss_id = None
            return
        if previous is None or previous == 0:
            return
        # лок снят — карточку этого тела в FSS больше не показываем
        body = self.system.body(previous)
        if body is None or body.is_star or body.star_type:
            return
        self._bio_ignore_fss_id = int(previous)

    def _sync_bio_system_overview(self) -> None:
        """Снять «сводку после взлёта», когда залочили другую био-планету."""
        if not self.bio_force_system:
            return
        body_id = self.status.destination_body
        # нет цели / лок звезды (Body 0) — сводка остаётся, ждём новый лок планеты
        if body_id is None or body_id == 0:
            self._bio_ignored_dest_body = None
            return
        body = self.system.body(body_id)
        if body is None or body.is_star or body.star_type or is_belt_body(body.name) or is_ring_body(body.name):
            self._bio_ignored_dest_body = None
            return
        if body_id == self._bio_ignored_dest_body:
            return
        self.bio_force_system = False
        self._bio_ignored_dest_body = None
        self._bio_ignore_fss_id = None

    def _on_supercruiseentry(self, _e: dict) -> None:
        self.mode = "Ship"
        self._arm_bio_system_overview()

    def _on_supercruiseexit(self, e: dict) -> None:
        self.mode = "Ship"
        name = _event_body_name(e)
        body_id = _event_body_id(e)
        if name:
            self.current_body_name = name
        if body_id is not None:
            self.current_body_id = body_id

    def _on_approachbody(self, e: dict) -> None:
        name = _event_body_name(e)
        body_id = _event_body_id(e)
        if name:
            self.current_body_name = name
        if body_id is not None:
            self.current_body_id = body_id
        # bio_force_system снимает _sync_bio_system_overview при новом локе планеты

    def _on_leavebody(self, e: dict) -> None:
        left = _event_body_id(e)
        self._arm_bio_system_overview(left)
        self.current_body_id = None
        self.current_body_name = None
        self.in_atmosphere = False

    def _on_touchdown(self, e: dict) -> None:
        self.mode = "Ship" if not e.get("OnFoot") else "OnFoot"
        self.in_atmosphere = True
        self.bio_force_system = False
        self._bio_ignored_dest_body = None
        self._on_approachbody(e)

    def _on_liftoff(self, e: dict) -> None:
        self.mode = "Ship"
        self._arm_bio_system_overview(_event_body_id(e))

    def _on_disembark(self, _e: dict) -> None:
        self.mode = "OnFoot"

    def _on_embark(self, _e: dict) -> None:
        self.mode = "Ship"

    def _on_docked(self, _e: dict) -> None:
        self.mode = "Ship"

    # ------------------------------------------------------------- статус
    def apply_status(self, data: dict) -> None:
        self.status.update(data)
        if self.status.body_id is not None and self.status.body_id != self.current_body_id:
            if self.system.body(self.status.body_id):
                self.current_body_id = self.status.body_id
                self.current_body_name = self.status.body_name or self.current_body_name
        if self.status.body_name and not self.current_body_name:
            self.current_body_name = self.status.body_name
        # Режим: Status надёжнее разовых событий, если LaunchSRV пропустили.
        if self.status.srv:
            self.mode = "SRV"
        elif self.status.on_foot:
            self.mode = "OnFoot"
        elif self.status.in_ship or self.status.landed or self.status.docked:
            self.mode = "Ship"
        self._sync_atmosphere()
        self._note_bio_destination()
        self._sync_bio_system_overview()
        self._sync_travel_tab()
        self._sync_jump_arrow()
        if self.status.supercruise:
            self._was_in_supercruise = True
        elif not self.status.fsd_charging:
            self._was_in_supercruise = False

    def _sync_atmosphere(self) -> None:
        """Glide/посадка → в атмосфере; выход в SC / LeaveBody / высотный орбитальный круиз → нет."""
        st = self.status
        if st.supercruise or st.docked:
            self.in_atmosphere = False
            return
        if st.glide or st.landed:
            self.in_atmosphere = True
            return
        if st.has_lat_long and st.altitude is not None and st.altitude < ATMOSPHERE_ALT_M:
            self.in_atmosphere = True
            return
        if self.in_atmosphere and st.has_lat_long and st.altitude is not None:
            if st.altitude >= ATMOSPHERE_ALT_M:
                self.in_atmosphere = False
            return
        if self.in_atmosphere and not st.has_lat_long:
            self.in_atmosphere = False

    def _sync_travel_tab(self) -> None:
        """Route на разгоне к другой системе; Bodies в FSS/DSS / после отмены зарядки."""
        focus = self.status.gui_focus
        if focus in (9, 10):  # FSS / SAA (DSS)
            self.view_tab = "bodies"
            self._jump_tab_latched = False
            return
        spool = self._hyperspace_spool()
        if spool:
            if not self._jump_tab_latched:
                self.view_tab = "route"
                self._jump_tab_latched = True
            return
        # туннель гиперпрыжка: вкладку снимет FSDJump/Location, не Status
        if self.status.flag(FLAG_FSD_JUMP):
            return
        was_latched = self._jump_tab_latched
        if not self.status.fsd_charging:
            self._jump_tab_latched = False
        # отмена зарядки (кнопку прыжка отпустили) — обратно на Bodies
        if was_latched:
            self.view_tab = "bodies"

    def _sync_jump_arrow(self) -> None:
        """Стрелка с первого опроса Status, не дожидаясь StartJump/FSDTarget.

        Журнал иногда пишет цель только через несколько секунд после кнопки,
        и тогда это уже следующая система маршрута. Адрес в Status — сразу.
        """
        in_jump = self._hyperspace_spool() or self.status.flag(FLAG_FSD_JUMP)
        if in_jump:
            self._jump_idle_polls = 0
            if not self.jump_dest:
                name = self.route_destination_name()
                if name:
                    self.jump_dest = name
            return
        if not self.jump_dest:
            self._jump_idle_polls = 0
            return
        self._jump_idle_polls += 1
        if self._jump_idle_polls >= 3:
            self.jump_dest = None
            self._jump_idle_polls = 0

    def route_destination_name(self) -> str | None:
        """Система маршрута, совпадающая с Destination из Status.json."""
        address = self.status.destination_system
        label = (self.status.destination_name or "").strip().lower()
        if isinstance(address, int):
            for hop in self.route.hops:
                if hop.address is not None and int(hop.address) == int(address):
                    return hop.system
        if not label:
            return None
        for hop in self.route.hops:
            if hop.system.lower() == label:
                return hop.system
        for hop in self.route.hops:
            if label.startswith(hop.system.lower() + " "):
                return hop.system
        return None

    def jump_arrow_system(self) -> str | None:
        """Куда рисовать стрелку: текущий прыжок, иначе заранее выбранная цель."""
        if self.jump_dest:
            return self.jump_dest
        if self._hyperspace_spool() or self.status.flag(FLAG_FSD_JUMP):
            found = self.route_destination_name()
            if found:
                return found
        target = (self.fsd_target or "").strip()
        return target or None

    def _hyperspace_spool(self) -> bool:
        """Charging FSD к другой системе → вкладка Route (и из обычного космоса)."""
        if not self.status.fsd_charging:
            return False
        dest = self.status.destination_system
        here = self.system.address
        if not isinstance(dest, int):
            return False
        # до первого Location/FSDJump адрес системы ещё может быть пуст — всё равно Route
        if here is None:
            return True
        return int(dest) != int(here)

    def _body_by_destination_name(self, dest: str) -> Body | None:
        """Ищет тело по имени Destination (полное или короткий хвост)."""
        key = dest.strip().lower()
        if not key:
            return None
        for candidate in self.system.bodies.values():
            name = (candidate.name or "").lower()
            if key == name or name.endswith(" " + key) or name.endswith(key):
                return candidate
        return None

    def dss_target_body(self) -> Body | None:
        """Тело, к которому летим / у которого стоим — кандидат на DSS.

        Для колец Destination часто «… B 4 B Ring» с BodyID кольца, которого
        ещё нет в journal до SAAScanComplete — тогда берём планету-носителя.
        """
        st = self.status
        body = self.system.body(st.destination_body) or self.system.body(st.body_id)
        if body is not None:
            if is_ring_body(body.name):
                parent = self._planet_for_ring_body(body)
                if parent is not None:
                    return parent
            return body
        dest = (st.destination_name or "").strip()
        if not dest:
            return None
        found = self._body_by_destination_name(dest)
        if found is not None:
            if is_ring_body(found.name):
                return self._planet_for_ring_body(found) or found
            return found
        parent_name = ring_parent_name(dest)
        if parent_name:
            return self._body_by_destination_name(parent_name)
        return None

    def _planet_for_ring_body(self, body: Body) -> Body | None:
        """Планета, которой принадлежит кольцо (по Parents или имени)."""
        for parent_id in body.parent_ids or []:
            parent = self.system.body(parent_id)
            if (
                parent is not None
                and not parent.is_star
                and not is_ring_body(parent.name)
                and not is_belt_body(parent.name)
            ):
                return parent
        parent_name = ring_parent_name(body.name)
        if parent_name:
            return self._body_by_destination_name(parent_name)
        return None

    def dss_probe_body(self) -> Body | None:
        """Тело, к которому относится высота в Status.

        Destination может быть другой планетой в системе. Высота и PlanetRadius
        относятся к телу, у которого корабль сейчас, иначе «Тормози» звучит не там.
        """
        st = self.status
        body = self.system.body(st.body_id) if st.body_id is not None else None
        if body is None and st.body_name:
            body = self._body_by_destination_name(st.body_name)
        if body is None:
            body = self.dss_target_body()
        elif is_ring_body(body.name):
            body = self._planet_for_ring_body(body) or body
        if body is not None and is_ring_body(body.name):
            body = self._planet_for_ring_body(body) or body
        return body

    def dss_in_probe_range(self) -> bool:
        """Суперкруиз и высота уже не больше дистанции запуска проб DSS.

        Без Altitude не говорим: открытый прицел DSS сам по себе не значит,
        что корабль подошёл к планете.
        """
        if not self.status.supercruise:
            return False
        alt = self.status.altitude
        if alt is None:
            return False
        body = self.dss_probe_body()
        if body is None or body.is_star or body.dss_scanned:
            return False
        radius = self.status.planet_radius or body.radius or 0.0
        limit = dss_probe_altitude_m(radius)
        alt_f = float(alt)
        if alt_f > limit:
            return False
        floor = min(200_000.0, limit * _DSS_PROBE_FLOOR)
        return alt_f > floor

    # ------------------------------------------------------------- помощники
    def _ensure_body(self, e: dict) -> Body | None:
        body_id = _event_body_id(e)
        name = _event_body_name(e)
        if body_id is None:
            body_id = self.current_body_id
        if body_id is None and name and self.current_body_name == name:
            body_id = self.current_body_id
        if body_id is None:
            return None
        body = self.system.bodies.get(body_id)
        if body is None:
            body = Body(body_id=body_id, name=name or f"Body {body_id}")
            if self.current_body_id == body_id and isinstance(self.current_body_name, str):
                body.name = self.current_body_name
            self.system.bodies[body_id] = body
        if name:
            body.name = name
        elif not isinstance(body.name, str) or not body.name:
            if isinstance(self.current_body_name, str) and self.current_body_name:
                body.name = self.current_body_name
            else:
                body.name = f"Body {body_id}"
        return body

    def _alert(self, text: str) -> None:
        self.organic_alert = text
        self.organic_alert_ts = time.time()

    def _current_body_organisms(self) -> list[Organic]:
        body = self.current_body()
        return list(body.organisms.values()) if body else []

    def current_body(self) -> Body | None:
        body = self.system.body(self.current_body_id)
        if body is not None:
            return body
        return self.system.body_by_name(self.current_body_name)

    def body_for_status(self) -> Body | None:
        return self.system.body(self.status.body_id) or self.current_body()

    def hud_focus_body(self) -> Body | None:
        """Тело для строки BODY/STAR оверлея.

        В гиперпрыжке Status часто ещё держит BodyID планеты отлёта —
        показываем главную звезду системы, откуда улетаем. То же при локе звезды.
        """
        if self.jumping_away or self.jump_dest:
            return self.system.main_star()
        dest_id = self.status.destination_body
        if dest_id == 0:
            return self.system.main_star()
        if dest_id is not None:
            locked = self.system.body(dest_id)
            if locked is not None:
                return locked
        return self.body_for_status() or self.current_body()

    def current_system_name(self) -> str | None:
        return self.system.name

    @property
    def position(self) -> tuple[float, float, float] | None:
        return self.system.star_pos

    @property
    def in_bio_range(self) -> bool:
        body = self.body_for_status()
        return bool(body and (body.bio_signals or 0) > 0)

    def active_organic(self) -> Organic | None:
        """Организм, который сейчас сканируется/сдан (для колониальной дистанции)."""
        body = self.body_for_status()
        if not body:
            return None
        active = [o for o in body.organisms.values() if not o.analysed and o.samples > 0]
        if not active:
            return None
        return max(active, key=lambda o: o.last_ts)

    def sample_plan(self) -> SamplePlan | None:
        """Курсы для второй и третьей пробы. Широта есть и пешком, и в SRV, и над планетой."""
        organic = self.active_organic()
        lat, lon = self.status.lat, self.status.lon
        if organic is None or lat is None or lon is None or not organic.sample_pos:
            return None
        body = self.body_for_status()
        radius = self.status.planet_radius or (body.radius if body else 0.0) or 0.0
        need = codex.sample_range(organic.genus)
        heading = self.status.heading
        guides: list[SampleGuide] = []
        closest_gap: tuple[float, float] | None = None  # (distance, bearing to sample)
        for index, (slat, slon) in enumerate(organic.sample_pos, start=1):
            dist = surface_distance(float(lat), float(lon), slat, slon, radius)
            bearing = surface_bearing(float(lat), float(lon), slat, slon) if dist >= 20 else None
            guides.append(
                SampleGuide(
                    kind="sample",
                    title=t("hud.sample_n", n=index),
                    distance_m=dist,
                    need_m=need,
                    bearing=bearing,
                    turn=turn_deg(bearing, heading) if bearing is not None else None,
                    ready=dist >= need,
                )
            )
            if dist < need and (closest_gap is None or dist < closest_gap[0]):
                closest_gap = (dist, bearing if bearing is not None else -1.0)
        ready = all(guide.ready for guide in guides)
        if closest_gap is not None and closest_gap[1] >= 0:
            away = (closest_gap[1] + 180.0) % 360.0
            guides.append(
                SampleGuide(
                    kind="away",
                    title=t("hud.further"),
                    distance_m=max(0.0, need - closest_gap[0]),
                    need_m=need,
                    bearing=away,
                    turn=turn_deg(away, heading),
                    ready=False,
                )
            )
        if body is not None:
            spots = self._valid_spots(body, organic, radius, need, float(lat), float(lon))
            for spot, dist, bearing in spots[:3]:
                guides.append(
                    SampleGuide(
                        kind="spot",
                        title=str(spot.get("name") or t("hud.specimen")),
                        distance_m=dist,
                        need_m=need,
                        bearing=bearing,
                        turn=turn_deg(bearing, heading),
                        ready=True,
                    )
                )
        return SamplePlan(
            name=organic.genus_en or "био",
            scans=organic.scans_text,
            need_m=need,
            ready=ready,
            guides=tuple(guides),
        )

    def _valid_spots(
        self,
        body: Body,
        organic: Organic,
        radius: float,
        need: int,
        lat: float,
        lon: float,
    ) -> list[tuple[dict, float, float]]:
        """Отмеченные образцы того же рода, уже дальше колонии от всех проб."""
        genus = organic.genus
        found: list[tuple[dict, float, float]] = []
        for spot in body.bio_spots:
            spot_genus = spot.get("genus")
            if genus and spot_genus and spot_genus != genus:
                continue
            slat, slon = float(spot["lat"]), float(spot["lon"])
            if any(
                surface_distance(slat, slon, plat, plon, radius) < 30
                for plat, plon in organic.sample_pos
            ):
                continue
            if any(
                surface_distance(slat, slon, plat, plon, radius) < need
                for plat, plon in organic.sample_pos
            ):
                continue
            dist = surface_distance(lat, lon, slat, slon, radius)
            found.append((spot, dist, surface_bearing(lat, lon, slat, slon)))
        found.sort(key=lambda item: item[1])
        return found

    def colony_distance(self) -> tuple[float, int] | None:
        """(расстояние от последней пробы, требуемый интервал) в метрах."""
        organic = self.active_organic()
        if not organic or not organic.sample_pos:
            return None
        lat, lon = self.status.lat, self.status.lon
        if lat is None or lon is None:
            return None
        body = self.body_for_status()
        radius = self.status.planet_radius or (body.radius if body else 0.0) or 0.0
        last_lat, last_lon = organic.sample_pos[-1]
        dist = surface_distance(float(lat), float(lon), last_lat, last_lon, radius)
        return dist, codex.sample_range(organic.genus)

    def near_surface(self) -> bool:
        """Пешком, в SRV или кораблём над поверхностью — есть широта/долгота."""
        return (
            self.status.lat is not None
            and self.status.lon is not None
            and not self.status.supercruise
            and not self.status.docked
        )

    def set_canonn_bio(self, points) -> None:
        """Чужие био-точки от Canonn: [(короткое имя тела, lat, lon, подпись)]."""
        self.canonn_bio = list(points or ())

    def _add_prior_blips(self, body, blips, lat, lon, radius, heading) -> None:
        """Точки, нанесённые другими командирами (Canonn) — «prior scans».

        Игра координат образцов не публикует, поэтому единственный способ
        показать «где искать» — чужая карта. Берём только рядом (1.5 км),
        иначе радар уезжает в километровый масштаб и теряет смысл.
        """
        points = getattr(self, "canonn_bio", None)
        if not points:
            return
        prefix = f"{self.system.name} " if self.system.name else ""
        found: list[tuple[float, RadarBlip]] = []
        for body_short, plat, plon, label in points:
            if body.name not in (f"{prefix}{body_short}", body_short) and not body.name.endswith(
                f" {body_short}"
            ):
                continue
            dist = surface_distance(lat, lon, plat, plon, radius)
            if dist > 1500.0:
                continue
            bearing = surface_bearing(lat, lon, plat, plon)
            found.append(
                (
                    dist,
                    RadarBlip(
                        kind="prior",
                        label=label,
                        distance_m=dist,
                        bearing=bearing,
                        turn=turn_deg(bearing, heading),
                        ready=True,
                    ),
                )
            )
        found.sort(key=lambda item: item[0])
        blips.extend(blip for _dist, blip in found[:6])

    def radar_view(self) -> RadarView | None:
        """Радар ближайших биоточек: свой род после первой пробы, иначе любые."""
        if not self.near_surface():
            return None
        body = self.body_for_status()
        if body is None or (body.bio_signals or 0) <= 0:
            return None
        lat, lon = float(self.status.lat), float(self.status.lon)
        radius = self.status.planet_radius or body.radius or 0.0
        heading = self.status.heading
        organic = self.active_organic()
        blips: list[RadarBlip] = []

        if organic is not None and organic.sample_pos:
            need = codex.sample_range(organic.genus)
            gaps = [
                (index, surface_distance(lat, lon, slat, slon, radius), surface_bearing(lat, lon, slat, slon))
                for index, (slat, slon) in enumerate(organic.sample_pos, start=1)
            ]
            nearest_index = min(gaps, key=lambda item: item[1])[0] if gaps else None
            closest_gap: tuple[float, float] | None = None
            for index, dist, bearing in gaps:
                # Дальние пробы для интервала не важны и только прижимались
                # к ободу: оставляем ближайшую, остальные — если в пределах need.
                if dist > need and index != nearest_index:
                    continue
                blips.append(
                    RadarBlip(
                        kind="sample",
                        label=t("hud.sample_n", n=index),
                        distance_m=dist,
                        bearing=bearing,
                        turn=turn_deg(bearing, heading),
                        ready=dist >= need,
                        index=index,
                    )
                )
                if dist < need and (closest_gap is None or dist < closest_gap[0]):
                    closest_gap = (dist, bearing)
            if closest_gap is not None:
                away = (closest_gap[1] + 180.0) % 360.0
                blips.append(
                    RadarBlip(
                        kind="away",
                        label=t("hud.further"),
                        distance_m=max(0.0, need - closest_gap[0]),
                        bearing=away,
                        turn=turn_deg(away, heading),
                        ready=False,
                    )
                )
            for spot, dist, bearing in self._valid_spots(body, organic, radius, need, lat, lon)[:6]:
                blips.append(
                    RadarBlip(
                        kind="spot",
                        label=str(spot.get("name") or t("hud.specimen")),
                        distance_m=dist,
                        bearing=bearing,
                        turn=turn_deg(bearing, heading),
                        ready=True,
                    )
                )
            # те же роды внутри колонии — видно, но «мало»
            for spot in body.bio_spots:
                spot_genus = spot.get("genus")
                if organic.genus and spot_genus and spot_genus != organic.genus:
                    continue
                slat, slon = float(spot["lat"]), float(spot["lon"])
                if any(surface_distance(slat, slon, plat, plon, radius) < 30 for plat, plon in organic.sample_pos):
                    continue
                if all(surface_distance(slat, slon, plat, plon, radius) >= need for plat, plon in organic.sample_pos):
                    continue
                dist = surface_distance(lat, lon, slat, slon, radius)
                bearing = surface_bearing(lat, lon, slat, slon)
                if any(abs(b.distance_m - dist) < 15 and b.kind == "spot" for b in blips):
                    continue
                blips.append(
                    RadarBlip(
                        kind="other",
                        label=str(spot.get("name") or t("hud.near")),
                        distance_m=dist,
                        bearing=bearing,
                        turn=turn_deg(bearing, heading),
                        ready=False,
                    )
                )
            self._add_prior_blips(body, blips, lat, lon, radius, heading)
            ready = all(b.ready for b in blips if b.kind == "sample")
            span = max((b.distance_m for b in blips if b.kind != "away"), default=float(need))
            range_m = min(5000.0, max(float(need) * 1.35, span * 1.15, 250.0))
            title = t("hud.radar", genus=organic.genus_en, scans=organic.scans_text, need=need)
            closest = min((b.distance_m for b in blips if b.kind == "sample"), default=None)
            if closest is not None and closest < need:
                title += t(
                    "hud.radar_away", dist=f"{need - closest:,.0f}".replace(",", " ")
                )
            if heading is None:
                title += t("hud.radar_no_heading")
            priors = sum(1 for b in blips if b.kind == "prior")
            if priors:
                title += t("hud.radar_canonn", n=priors)
            return RadarView(
                title=title,
                range_m=range_m,
                need_m=need,
                heading=heading,
                ready=ready,
                blips=tuple(blips),
            )

        # ещё нет пробы — любые ближайшие отмеченные точки
        for spot in body.bio_spots:
            slat, slon = float(spot["lat"]), float(spot["lon"])
            dist = surface_distance(lat, lon, slat, slon, radius)
            bearing = surface_bearing(lat, lon, slat, slon)
            blips.append(
                RadarBlip(
                    kind="spot",
                    label=str(spot.get("name") or t("hud.bio_short")),
                    distance_m=dist,
                    bearing=bearing,
                    turn=turn_deg(bearing, heading),
                    ready=True,
                )
            )
        blips.sort(key=lambda item: item.distance_m)
        blips = blips[:8]
        self._add_prior_blips(body, blips, lat, lon, radius, heading)
        if not blips:
            # радар всё равно показываем: иначе кажется, что «пропал» после глида
            if organic is not None and organic.samples_done > 0:
                need = codex.sample_range(organic.genus)
                return RadarView(
                    title=t("hud.radar_no_pos", genus=organic.genus_en, scans=organic.scans_text, need=need),
                    range_m=float(max(need, 300)),
                    need_m=need,
                    heading=heading,
                    ready=False,
                    blips=(),
                )
            names = [codex.display_name(key) for key in list(body.genuses)[:2]]
            hint = ", ".join(names) if names else t("hud.bio_short")
            return RadarView(
                title=t("hud.radar_empty", hint=hint),
                range_m=500.0,
                need_m=0,
                heading=heading,
                ready=False,
                blips=(),
            )
        span = blips[-1].distance_m if blips else 300.0
        range_m = min(5000.0, max(span * 1.2, 300.0))
        priors = sum(1 for b in blips if b.kind == "prior")
        title = t("hud.radar_near")
        if priors:
            title += t("hud.radar_canonn", n=priors)
        return RadarView(
            title=title,
            range_m=range_m,
            need_m=0,
            heading=heading,
            ready=True,
            blips=tuple(blips),
        )
