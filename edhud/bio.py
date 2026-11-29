# Edited by nc.ai 0.8.8.0 on macbook 2026-10-17 20:14:01
# Edited by nc.ai 1.2.11 on Papasha 2026-11-14 17:16:35
# Edited by nc.ai 1.2.15 on new-admin-pc 2026-11-17 16:11:45
"""Предсказание биологии (порт движка SrvSurvey BioCriteria/BioPredictor).

Данные критериев — data/bio-criteria/*.json (SrvSurvey, GPLv3). Формат:
дерево условий, клауза = `<свойство> [значения]`, где
  * `temp [146 ~ 196]`      — числовой диапазон,
  * `atmosType [Neon]`      — одно из значений,
  * `mats &[Carbon,Sulphur]`— все значения присутствуют,
  * `mats ![Iron,Nickel]`   — ни одного из значений,
  * `atmosComp [Neon >= 99]`— доля газа в атмосфере не меньше N %,
  * `# текст`               — комментарий.
Родительские узлы задают genus/species/variant, дети наследуют условия.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable

from . import codex, config, galaxy, regions, values

# Свойства критериев -> поля Scan-события (SrvSurvey BioCriteria.Map.properties)
MAP_PROPS = {
    "body": "PlanetClass",
    "gravity": "SurfaceGravity",
    "temp": "SurfaceTemperature",
    "pressure": "SurfacePressure",
    "atmosphere": "Atmosphere",
    "atmosType": "AtmosphereType",
    "atmosComp": "AtmosphereComposition",
    "matsComp": "Materials",
    "dist": "DistanceFromArrivalLS",
    "volcanism": "Volcanism",
    "mats": "Materials",
    "regions": "Region",
    "star": "Star",
    "parentStar": "ParentStar",
    "primaryStar": "PrimaryStar",
    "nebulae": "Nebulae",
    "guardian": "Guardian",
}

# Короткие коды классов тел -> префикс PlanetClass из журнала
BODY_CLASS_CODES = {
    "Icy": "Icy body",
    "Rocky": "Rocky body",
    "RockyIce": "Rocky ice ",
    "HMC": "High metal content ",
    "MRB": "Metal rich body",
}

# минимальная доля материала, чтобы считать его «присутствующим» (%)
MATS_MIN = 0.25

COMMENT = -1
IS, ALL, NOT, RANGE, COMPOSITION = 0, 1, 2, 3, 4

_CLAUSE_RE = re.compile(r"\s*(\w+)\s*[&!$]?\[(.+)\]")
_COMPO_RE = re.compile(r"([\w\s]+)(>=)\s*([\.\d]+)")


@dataclass
class Clause:
    raw: str
    prop: str
    op: int
    values: list[str] | None = None
    minimum: float | None = None
    maximum: float | None = None
    compositions: dict[str, float] | None = None

    @classmethod
    def parse(cls, text: str) -> "Clause | None":
        text = (text or "").strip()
        if not text or text.startswith("#"):
            return None
        m = _CLAUSE_RE.match(text)
        if not m:
            raise ValueError(f"плохая клауза критерия: {text!r}")
        prop, tail = m.group(1), m.group(2)
        clause = cls(raw=text, prop=prop, op=IS)

        if "~" in tail:
            clause.op = RANGE
            lo, _, hi = tail.partition("~")
            clause.minimum = float(lo.strip()) if lo.strip() else None
            clause.maximum = float(hi.strip()) if hi.strip() else None
            return clause

        if ">=" in tail:
            clause.op = COMPOSITION
            clause.compositions = {}
            for part in (p.strip() for p in tail.split("|")):
                if not part:
                    continue
                cm = _COMPO_RE.match(part)
                if not cm:
                    raise ValueError(f"плохая composition-клауза: {part!r}")
                clause.compositions[cm.group(1).strip()] = float(cm.group(3))
            return clause

        if "![" in text:
            clause.op = NOT
        elif "&[" in text or "$[" in text:
            clause.op = ALL
        values = [v.strip() for v in tail.split(",") if v.strip()]
        if prop == "body":
            values = [BODY_CLASS_CODES.get(v, v) for v in values]
        if not values:
            raise ValueError(f"пустой список значений: {text!r}")
        clause.values = values
        return clause


@dataclass
class Criteria:
    genus: str | None = None
    species: str | None = None
    variant: str | None = None
    query: list[Clause] = field(default_factory=list)
    children: list["Criteria"] = field(default_factory=list)
    common_children: list["Criteria"] = field(default_factory=list)
    use_common_children: bool = False

    @classmethod
    def from_dict(cls, data: dict) -> "Criteria":
        node = cls(
            genus=data.get("genus"),
            species=data.get("species"),
            variant=data.get("variant"),
            use_common_children=bool(data.get("useCommonChildren")),
        )
        for raw in data.get("query") or []:
            try:
                clause = Clause.parse(raw)
            except ValueError:
                continue
            if clause is not None:
                node.query.append(clause)
        node.children = [cls.from_dict(child) for child in data.get("children") or []]
        node.common_children = [cls.from_dict(child) for child in data.get("commonChildren") or []]
        return node


@lru_cache(maxsize=1)
def load_criteria() -> tuple[Criteria, ...]:
    folder = config.data_dir() / "bio-criteria"
    nodes: list[Criteria] = []
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and (data.get("query") or data.get("children")):
            nodes.append(Criteria.from_dict(data))
    return tuple(nodes)


def _species_phrase(genus: str, species: str) -> str:
    """Вид без дублирования рода: 'Brain Trees' + 'Roseum Brain Tree'."""
    stem = genus.lower().rstrip("s")
    if stem and stem in species.lower():
        return species
    return f"{genus} {species}"


def species_label(genus: str, species: str, variant: str = "") -> str:
    """Подпись организма: вид (без дубля рода) и вариант через « - »."""
    phrase = _species_phrase(genus, species)
    return f"{phrase} - {variant}" if variant else phrase


@dataclass(frozen=True)
class Prediction:
    genus: str
    species: str
    variant: str

    @property
    def label(self) -> str:
        return species_label(self.genus, self.species, self.variant)

    @property
    def short(self) -> str:
        return _species_phrase(self.genus, self.species)

    @property
    def reward(self) -> int:
        return codex.reward_for(self.genus, self.species, self.variant)


# --------------------------------------------------------------------- матчинг
def _as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, dict):
        return [str(k) for k in value]
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value]
    return [str(value)]


def _clause_ok(clause: Clause, props: dict) -> bool:
    prop = MAP_PROPS.get(clause.prop, clause.prop)
    if prop not in props:
        return False
    value = props.get(prop)

    if clause.op == RANGE:
        if value is None:
            return False
        try:
            number = float(value)
        except (TypeError, ValueError):
            return False
        if clause.minimum is not None and number < clause.minimum:
            return False
        if clause.maximum is not None and number > clause.maximum:
            return False
        return True

    if clause.op == COMPOSITION:
        if not isinstance(value, dict):
            return False
        # в одной клаузе составы объединяются через ИЛИ (в отличие от остальных клауз)
        return any(
            float(value.get(key) or 0.0) >= threshold
            for key, threshold in (clause.compositions or {}).items()
        )

    values = clause.values or []

    if prop == "Region":
        body_region = value
        if body_region in (None, "", 0):
            return False
        current = int(body_region)
        allowed: set[int] = set()
        for raw in values:
            if raw.isdigit():
                allowed.add(int(raw))
            else:
                group = regions.group_regions(raw)
                if group:
                    allowed.update(group)
        hit = current in allowed
        return hit if clause.op != NOT else not hit

    if prop == "Materials" and clause.prop == "mats":
        materials = {str(k).lower(): float(v) for k, v in (value or {}).items()}
        present = {name for name, amount in materials.items() if amount > MATS_MIN}
        wanted = {v.lower() for v in values}
        if clause.op == ALL:
            return wanted.issubset(present)
        if clause.op == NOT:
            return not (wanted & present)
        return bool(wanted & present)

    if prop == "Volcanism":
        text = (str(value) if value is not None else "None") or "None"
        if values and values[0].lower() == "any":
            hit = text.lower() != "none"
        else:
            hit = any(v.lower() in text.lower() for v in values)
        return hit if clause.op != NOT else not hit

    body_values = _as_list(value)
    if not body_values:
        return False

    if prop == "PlanetClass":
        hit = any(bv.lower().startswith(v.lower()) for bv in body_values for v in values)
        return hit if clause.op != NOT else not hit

    lowered = [bv.lower() for bv in body_values]
    wanted = [v.lower() for v in values]
    if clause.op == ALL:
        return all(any(w == bv for bv in lowered) for w in wanted)
    if clause.op == NOT:
        return not any(w == bv for bv in lowered for w in wanted)
    if prop in ("Star", "ParentStar", "PrimaryStar"):
        return any(w == bv for bv in lowered for w in wanted)
    return any(w == bv for bv in lowered for w in wanted)


def _query_ok(query: Iterable[Clause], props: dict, ignore_regions: bool = False) -> bool:
    return all(
        _clause_ok(clause, props)
        for clause in query
        if not (ignore_regions and clause.prop == "regions")
    )


def _walk(
    node: Criteria,
    props: dict,
    genus: str | None,
    species: str | None,
    variant: str | None,
    common: list[Criteria],
    out: list[Prediction],
    ignore_regions: bool = False,
) -> None:
    common = node.common_children or common
    genus = node.genus or genus
    species = node.species or species
    variant = node.variant or variant

    if not _query_ok(node.query, props, ignore_regions):
        return
    children = common if node.use_common_children else node.children
    # Лист без варианта тоже даёт предсказание: в критериях у части родов
    # (Brain Trees, Anemone, Bark Mounds…) `variant: ""`, и раньше такой
    # вид отбрасывался — безвоздушные тела оставались «не расшифрованы».
    if genus and species and (variant or not children):
        prediction = Prediction(genus=genus, species=species, variant=variant or "")
        if prediction not in out:
            out.append(prediction)

    for child in children or []:
        _walk(child, props, genus, species, variant, common, out, ignore_regions)


def predict(
    props: dict,
    known_genuses: set[str] | None = None,
    ignore_regions: bool = False,
) -> list[Prediction]:
    """Предсказания genus/species/variant для набора свойств тела.

    Если набор родов уже известен (DSS/`SAASignalsFound`), остальные ветки не
    рассматриваются — как в SrvSurvey. `ignore_regions` отключает клаузы
    `regions [ … ]`: после DSS род подтверждён игрой, и региональная статистика
    кодекса не должна выбрасывать вид, подходящий по климату.
    """
    out: list[Prediction] = []
    for node in load_criteria():
        _walk(node, props, None, None, None, [], out, ignore_regions)
    if known_genuses:
        # «Brain Trees» в критериях и «Brain Tree» в кодексе — один род:
        # сравниваем без хвостового «s», иначе DSS-фильтр выкидывает всё
        lowered = {g.lower().rstrip("s") for g in known_genuses}
        return [p for p in out if p.genus.lower().rstrip("s") in lowered]
    return out


# --------------------------------------------------------------------- свойства
def flatten_star_type(star_type: str | None) -> str | None:
    """Схлопывает `K_RedGiant` -> `K`, `DAV` -> `D`, `K5` -> `K` (SrvSurvey Util.flattenStarType)."""
    if not star_type:
        return None
    if star_type[0] in "DWC":
        return star_type[0]
    if len(star_type) > 1 and (star_type[1] == "_" or star_type[1].isdigit()):
        return star_type[0]
    return star_type


def _ancestors(body, system) -> list:
    chain = []
    seen: set[int] = set()
    for parent in system.parents_of(body):
        if parent.body_id in seen:
            continue
        seen.add(parent.body_id)
        chain.append(parent)
        chain.extend(_ancestors(parent, system))
    return chain


def _brightest_star_type(body, system) -> str | None:
    ancestors = _ancestors(body, system)
    stars = [a for a in ancestors if a.is_star]
    if not stars:
        main = system.main_star()
        return flatten_star_type(main.star_type) if main else None

    def brightness(star) -> float:
        dist_sq = (body.semi_major_axis or 0.0) ** 2
        for node in _ancestors(body, system):
            dist_sq += (node.semi_major_axis or 0.0) ** 2
            if node.body_id == star.body_id:
                break
        dist = math.sqrt(dist_sq) if dist_sq > 0 else 0.0
        if dist <= 0:
            return 0.0
        temp = star.surface_temp or 0.0
        value = (star.radius or 0.0) * temp * temp / dist
        return value * value

    best = max(stars, key=brightness)
    return flatten_star_type(best.star_type)


def nebulae_distance(pos: tuple[float, float, float] | None, cache_dir=None) -> float | None:
    """Расстояние до ближайшей каталогизированной туманности (св. лет).

    Каталог кэширует edhud/galaxy.py (данные с edastro.com, как в SrvSurvey).
    Без сети и кэша возвращается None — критерии с `nebulae` просто не сработают.
    """
    return galaxy.nearest_nebula(pos)


def build_props(body, system, nebulae: float | None = None, guardian: bool = False) -> dict | None:
    """Словарь свойств тела для движка критериев (или None, если не посчитать)."""
    if body is None:
        return None
    # биосигналы только на посадочных; FSSBodySignals иногда раньше флага Landable
    if not body.landable and not (body.bio_signals or 0) and not body.genuses:
        return None
    star = _brightest_star_type(body, system)
    if not star:
        return None
    main_star = system.main_star()
    pos = system.star_pos
    region = regions.region_id(pos[0], pos[2]) if pos else None
    atmosphere = (body.atmosphere or "").replace(" atmosphere", "")
    # В критериях безвоздушное тело — это atmosType [None] (строка), а не
    # «нет данных». Различаем: атмосфера пустая строка — просканировано и её нет,
    # None — тело ещё не сканировали, ничего не утверждаем.
    atmos_type = body.atmosphere_type
    if atmos_type is None and body.atmosphere is not None:
        atmos_type = "None"
    composition = dict(body.atmosphere_composition or {})
    # как в SrvSurvey: один газ → 100%; иначе доминирующий газ = AtmosphereType → 100%
    if len(composition) == 1:
        composition[next(iter(composition))] = 100.0
    else:
        if atmos_type and composition:
            dominant = max(composition.items(), key=lambda item: item[1])
            if dominant[0].lower() == atmos_type.lower() and dominant[1] >= 50.0:
                composition[dominant[0]] = 100.0
    return {
        "PlanetClass": body.planet_class or "",
        "SurfaceGravity": (body.surface_gravity or 0.0) / 10.0,
        "SurfaceTemperature": body.surface_temp,
        "SurfacePressure": (body.surface_pressure or 0.0) / 100000.0,
        "Atmosphere": atmosphere,
        "AtmosphereType": atmos_type,
        "AtmosphereComposition": composition,
        "DistanceFromArrivalLS": body.distance_ls,
        "Volcanism": body.volcanism or "None",
        "Materials": body.materials or {},
        "Region": str(region) if region else None,
        "Star": [star],
        "PrimaryStar": flatten_star_type(main_star.star_type) if main_star else None,
        "Nebulae": nebulae,
        "Guardian": "true" if guardian else "false",
    }


def forecast_names(body, system, limit: int = 4) -> list[str]:
    """Список организмов: до DSS — роды/виды по критериям; после DSS — виды и цвет.

    Как в SrvSurvey: `SAASignalsFound` фиксирует роды, дальше BioCriteria
    сужает до species/variant. Если прогноза нет — показываем хотя бы роды DSS.
    """
    if body is None:
        return []
    predictions = predict_for_body(body, system, limit=max(64, limit * 8))
    if not predictions:
        if body.genuses:
            return [codex.display_name(key) for key in body.genuses][:limit]
        return []

    by_genus: dict[str, dict[str, list[str]]] = {}
    order: list[str] = []
    for prediction in predictions:
        if prediction.genus not in by_genus:
            by_genus[prediction.genus] = {}
            order.append(prediction.genus)
        variants = by_genus[prediction.genus].setdefault(prediction.species, [])
        if prediction.variant and prediction.variant not in variants:
            variants.append(prediction.variant)

    names: list[str] = []
    after_dss = bool(body.genuses)
    for genus in order:
        species_map = by_genus[genus]
        # после DSS (или один вид у рода) — пишем вид и цвет, не голый род
        if after_dss or len(species_map) == 1:
            for species, variants in species_map.items():
                phrase = _species_phrase(genus, species)
                if len(variants) == 1:
                    names.append(f"{phrase} - {variants[0]}")
                else:
                    names.append(phrase)
        else:
            names.append(genus)
    if after_dss:
        # род из DSS не должен пропасть из списка, даже если вид не предсказан
        covered = {genus.lower().rstrip("s") for genus in order}
        for key in body.genuses:
            name = codex.display_name(key)
            if name.lower().rstrip("s") in covered or name in names:
                continue
            names.append(name)
    return names[:limit]


def predict_for_body(body, system, limit: int = 24) -> list[Prediction]:
    """Предсказания для тела с учётом уже известных (DSS) родов."""
    props = build_props(
        body,
        system,
        nebulae=galaxy.nearest_nebula(system.star_pos),
        guardian=galaxy.within_guardian_bubble(system.star_pos),
    )
    if not props:
        return []
    known = {codex.display_name(key) for key in (body.genuses or {})}
    predictions = predict(props, known_genuses=known or None)
    if known:
        covered = {p.genus.lower().rstrip("s") for p in predictions}
        missing = {genus for genus in known if genus.lower().rstrip("s") not in covered}
        if missing:
            # DSS уже показал род в игре: вид, подходящий по климату, не должен
            # теряться из-за клаузы regions (это статистика находок в кодексе).
            relaxed = predict(props, known_genuses=missing, ignore_regions=True)
            predictions.extend(p for p in relaxed if p not in predictions)
    return predictions[:limit]


# --------------------------------------------------------------------- ценность (EDEXO-inspired)
# First Logged ×5 — тот же множитель, что в model.FIRST_LOGGED_MULTIPLIER
_FIRST_FOOTFALL = 5


@dataclass(frozen=True)
class GenusWorth:
    genus: str
    minimum: int
    expected: int
    maximum: int
    chance: float = 1.0  # P(род на теле), 0..1


@dataclass(frozen=True)
class SpeciesChance:
    """Вид с эвристической вероятностью (не калибровка EDEXO).

    До DSS: P(род) = min(1, signals / N_кандидатов), внутри рода — равномерно
    по видам. После DSS: P(род)=1 для известных, виды — равномерно.
    """

    genus: str
    species: str
    variant: str
    reward: int
    chance: float  # 0..1
    genus_chance: float = 1.0

    @property
    def label(self) -> str:
        return species_label(self.genus, self.species, self.variant)

    @property
    def expected_payout(self) -> int:
        return int(round(self.reward * self.chance))


@dataclass(frozen=True)
class BioWorth:
    """Ожидаемая выплата Vista Genomics за тело (идея EDEXO «Worth the trip»).

    ``expected`` — Σ P(вид)×цена (эвристика); ``minimum``/``maximum`` — вилка
    по родам при данном числе сигналов. Не копия модели EDEXO.
    """

    minimum: int
    expected: int
    maximum: int
    signals: int
    first_footfall: bool
    genera: tuple[GenusWorth, ...] = ()
    species: tuple[SpeciesChance, ...] = ()

    @property
    def mid(self) -> int:
        return self.expected

    def with_first_footfall(self) -> "BioWorth":
        if self.first_footfall or not (self.minimum or self.expected or self.maximum):
            return self
        return BioWorth(
            minimum=self.minimum * _FIRST_FOOTFALL,
            expected=self.expected * _FIRST_FOOTFALL,
            maximum=self.maximum * _FIRST_FOOTFALL,
            signals=self.signals,
            first_footfall=True,
            genera=tuple(
                GenusWorth(
                    g.genus,
                    g.minimum * _FIRST_FOOTFALL,
                    g.expected * _FIRST_FOOTFALL,
                    g.maximum * _FIRST_FOOTFALL,
                    g.chance,
                )
                for g in self.genera
            ),
            # цены видов оставляем базовыми; ×5 уже в expected/minimum/maximum
            species=self.species,
        )


def _species_maps(
    predictions: list[Prediction],
) -> dict[str, dict[str, tuple[int, str]]]:
    """Род → вид → (минимальная цена вида, вариант-пример)."""
    by_genus: dict[str, dict[str, tuple[int, str]]] = {}
    for prediction in predictions:
        reward = prediction.reward or 0
        if not reward:
            continue
        species_map = by_genus.setdefault(prediction.genus, {})
        prev = species_map.get(prediction.species)
        if prev is None or reward < prev[0]:
            species_map[prediction.species] = (reward, prediction.variant or "")
    return by_genus


def _species_reward_bounds(predictions: list[Prediction]) -> dict[str, tuple[int, int, int]]:
    """Род → (min, avg, max) по уникальным видам."""
    out: dict[str, tuple[int, int, int]] = {}
    for genus, species_map in _species_maps(predictions).items():
        rewards = [item[0] for item in species_map.values()]
        if not rewards:
            continue
        out[genus] = (min(rewards), int(round(sum(rewards) / len(rewards))), max(rewards))
    return out


def _ff_open(body) -> bool:
    if getattr(body, "was_footfalled", False):
        return False
    if getattr(body, "remote", False):
        return False
    organisms = getattr(body, "organisms", None) or {}
    for organic in organisms.values():
        if getattr(organic, "samples", 0) or getattr(organic, "analysed", False):
            return False
    return bool(getattr(body, "landable", False) or (getattr(body, "bio_signals", 0) or 0) > 0)


def _build_chances(
    by_genus: dict[str, dict[str, tuple[int, str]]],
    genus_chance: dict[str, float],
) -> tuple[GenusWorth, ...]:
    genera: list[GenusWorth] = []
    for genus, species_map in by_genus.items():
        rewards = [item[0] for item in species_map.values()]
        if not rewards:
            continue
        p = float(genus_chance.get(genus, 0.0))
        lo, hi = min(rewards), max(rewards)
        mid = int(round(sum(rewards) / len(rewards)))
        genera.append(GenusWorth(genus, lo, mid, hi, p))
    genera.sort(key=lambda g: (g.chance * g.maximum, g.maximum), reverse=True)
    return tuple(genera)


def _build_species_chances(
    by_genus: dict[str, dict[str, tuple[int, str]]],
    genus_chance: dict[str, float],
) -> tuple[SpeciesChance, ...]:
    rows: list[SpeciesChance] = []
    for genus, species_map in by_genus.items():
        g_p = float(genus_chance.get(genus, 0.0))
        if g_p <= 0 or not species_map:
            continue
        n = len(species_map)
        for species, (reward, variant) in species_map.items():
            chance = g_p / n
            rows.append(
                SpeciesChance(
                    genus=genus,
                    species=species,
                    variant=variant,
                    reward=reward,
                    chance=chance,
                    genus_chance=g_p,
                )
            )
    rows.sort(key=lambda s: (s.chance * s.reward, s.reward), reverse=True)
    return tuple(rows)


def body_bio_worth(body, system, *, apply_first_footfall: bool = False) -> BioWorth | None:
    """Вилка / ожидание био-выплаты за тело. None — нечего оценивать."""
    signals = int(getattr(body, "bio_signals", 0) or 0)
    if signals <= 0 and not getattr(body, "genuses", None):
        return None

    organisms = getattr(body, "organisms", None) or {}
    analysed = [
        org
        for org in organisms.values()
        if getattr(org, "analysed", False) and getattr(org, "payout", 0)
    ]
    if analysed and signals > 0 and len(analysed) >= signals:
        total = sum(int(org.payout) for org in analysed)
        worth = BioWorth(total, total, total, signals, False)
        return worth.with_first_footfall() if apply_first_footfall and _ff_open(body) else worth

    known_payout = sum(
        int(org.payout)
        for org in organisms.values()
        if getattr(org, "payout", 0) and (getattr(org, "samples", 0) or getattr(org, "analysed", False))
    )
    sampled = {
        (getattr(org, "genus_en", "") or "").lower().rstrip("s")
        for org in organisms.values()
        if getattr(org, "genus_en", None) and (getattr(org, "samples", 0) or getattr(org, "analysed", False))
    }

    predictions = predict_for_body(body, system, limit=64)
    by_genus_all = _species_maps(predictions)
    bounds = _species_reward_bounds(predictions)
    dss_names = [codex.display_name(key) for key in (getattr(body, "genuses", None) or {})]

    genus_chance: dict[str, float] = {}
    if dss_names:
        for name in dss_names:
            if name.lower().rstrip("s") in sampled:
                continue
            genus_chance[name] = 1.0
            # DSS-род без видов в критериях — пустая карта
            by_genus_all.setdefault(name, {})
        active = {g: m for g, m in by_genus_all.items() if g in genus_chance}
        slots = len(genus_chance)
        selected = _build_chances(active, genus_chance)
        species = _build_species_chances(active, genus_chance)
        if slots:
            min_sum = sum(g.minimum for g in selected)
            max_sum = sum(g.maximum for g in selected)
        else:
            min_sum = max_sum = 0
        expected = known_payout + sum(s.expected_payout for s in species)
        if not expected and selected:
            expected = known_payout + sum(g.expected for g in selected)
        minimum = known_payout + min_sum
        maximum = known_payout + max_sum
    else:
        remaining = {g: m for g, m in by_genus_all.items() if g.lower().rstrip("s") not in sampled}
        slots = max(0, signals - len(sampled))
        k = len(remaining)
        if not remaining or slots <= 0:
            selected = ()
            species = ()
            minimum = maximum = expected = known_payout
        else:
            # равномерная модель: N сигналов из K кандидатов → P(род)=N/K
            p_genus = min(1.0, slots / k)
            genus_chance = {g: p_genus for g in remaining}
            selected = _build_chances(remaining, genus_chance)
            species = _build_species_chances(remaining, genus_chance)
            by_min = sorted(bounds[g][0] for g in remaining if g in bounds)
            by_max = sorted((bounds[g][2] for g in remaining if g in bounds), reverse=True)
            minimum = known_payout + sum(by_min[:slots])
            maximum = known_payout + sum(by_max[:slots])
            # Σ P×цена ≈ slots × среднее по родам
            expected = known_payout + sum(s.expected_payout for s in species)

    if not (minimum or expected or maximum or signals):
        return None
    worth = BioWorth(
        minimum=minimum,
        expected=expected,
        maximum=maximum,
        signals=signals or len(selected),
        first_footfall=False,
        genera=tuple(selected),
        species=species,
    )
    return worth.with_first_footfall() if apply_first_footfall and _ff_open(body) else worth


def species_chances(body, system, *, apply_first_footfall: bool = False) -> list[SpeciesChance]:
    """Список видов с эвристическим шансом (для вкладки Worth)."""
    worth = body_bio_worth(body, system, apply_first_footfall=apply_first_footfall)
    if worth is None:
        return []
    return list(worth.species)


def system_bio_ranking(system, *, apply_first_footfall: bool = True) -> list[tuple[object, BioWorth]]:
    """Тела системы с био, от самых ценных к менее (для triage)."""
    ranked: list[tuple[object, BioWorth]] = []
    for body in getattr(system, "bodies", {}).values():
        if (getattr(body, "bio_signals", 0) or 0) <= 0 and not getattr(body, "genuses", None):
            continue
        worth = body_bio_worth(body, system, apply_first_footfall=apply_first_footfall)
        if worth is None:
            continue
        ranked.append((body, worth))
    ranked.sort(key=lambda item: (item[1].expected, item[1].maximum, item[1].minimum), reverse=True)
    return ranked


def _worth_millions(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + " M"
    if n >= 1_000:
        return f"{n / 1_000:.0f} K"
    return str(n)


def format_bio_worth(worth: BioWorth | None, *, short: bool = False) -> str:
    """Текст вилки: ``≈ 12–45 M`` или ``≈ 20 M``."""
    if worth is None or not (worth.minimum or worth.expected or worth.maximum):
        return ""
    lo, hi = worth.minimum, worth.maximum
    if lo == hi:
        text = _worth_millions(lo) if short and lo >= 1_000 else values.credits(lo)
        return f"≈ {text}"
    if short and hi >= 1_000_000:
        return f"≈ {_worth_millions(lo)}–{_worth_millions(hi)}"
    return f"≈ {values.credits(lo)}–{values.credits(hi)}"
