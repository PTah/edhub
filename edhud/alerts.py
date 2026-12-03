# Edited by nc.ai 1.2.11 on Papasha 2026-11-14 14:35:25
"""Детектор голосовых событий: био, открытия, FSS-сигналы, редкие звёзды."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from . import values
from .i18n import t
from .model import GameState, format_dss_range

# Scan.StarType → ключ фразы voice.rare_*
_RARE_STAR_KEYS = {
    "N": "voice.rare_neutron",
    "NS": "voice.rare_neutron",
    "BH": "voice.rare_bh",
    "H": "voice.rare_bh",
    "SupermassiveBlackHole": "voice.rare_bh",
}

_NSP_HINTS = (
    "crystal",
    "mollusc",
    "peduncle",
    "void heart",
    "voidheart",
    "lagrange",
    "anomal",
    "stellar phenomena",
    "organic structures",
    "notable stellar",
)


@dataclass
class Alert:
    kind: str  # bio | first_discovery | dss_range | expensive_planet | poi | rare_star | tourist
    text: str
    overlay: str | None = None


def rare_star_voice_key(star_type: str | None) -> str | None:
    """Ключ i18n для редкой звезды или None."""
    code = (star_type or "").strip()
    if not code:
        return None
    if code in _RARE_STAR_KEYS:
        return _RARE_STAR_KEYS[code]
    if code[0] == "W":
        return "voice.rare_wr"
    # белые карлики: D, DA, DB, DC, … (короткие коды)
    if code[0] == "D" and len(code) <= 4 and code.isalpha():
        return "voice.rare_wd"
    return None


def classify_fss_signal(event: dict) -> tuple[str, str] | None:
    """Вернуть (bucket, subtype) для FSSSignalDiscovered или None.

    bucket: poi | tourist
    subtype: codex | megaship | thargoid | guardian | notable
    """
    signal_type = str(event.get("SignalType") or "")
    uss = str(event.get("USSType") or "")
    name = str(event.get("SignalName_Localised") or event.get("SignalName") or "")
    blob = f"{signal_type} {uss} {name}".lower()

    if signal_type == "TouristBeacon":
        return "tourist", "tourist"
    if signal_type in ("Megaship", "StationMegaShip") or "generation ship" in blob:
        return "poi", "megaship"
    if signal_type == "Codex":
        return "poi", "codex"
    if "thargoid" in blob or "nonhuman" in blob or "non-human" in blob or "nhss" in blob:
        return "poi", "thargoid"
    if "guardian" in blob:
        return "poi", "guardian"
    if signal_type == "USS" and ("thargoid" in uss.lower() or "nonhuman" in uss.lower()):
        return "poi", "thargoid"
    return None


def is_nsp_codex_entry(event: dict) -> bool:
    """CodexEntry про NSP / кристаллы / моллюсков (не обычная планетарная биология)."""
    name = str(event.get("Name") or "")
    loc = str(event.get("Name_Localised") or "")
    sub = str(event.get("SubCategory_Localised") or event.get("SubCategory") or "")
    cat = str(event.get("Category_Localised") or event.get("Category") or "")
    blob = f"{name} {loc} {sub} {cat}".lower()
    if any(hint in blob for hint in _NSP_HINTS):
        return True
    return False


@dataclass
class AlertEngine:
    """Пока armed=False (replay журнала) события копятся в seen, но не озвучиваются."""

    armed: bool = False
    voice_enabled: bool = True
    voice_bio: bool = True
    voice_first_discovery: bool = True
    voice_dss_range: bool = False  # отключено: зона DSS на практике не работала
    voice_expensive_planets: bool = True
    expensive_planet_credits: int = 2_500_000
    voice_expensive_planet_value: bool = False
    voice_poi_signals: bool = True
    voice_rare_stars: bool = True
    voice_tourist_beacon: bool = False
    _bio_seen: set[tuple[int, int]] = field(default_factory=set)
    _system_seen: set[int] = field(default_factory=set)
    _dss_ready_seen: set[tuple[int, int]] = field(default_factory=set)
    _expensive_seen: set[tuple[int, int]] = field(default_factory=set)
    _poi_seen: set[tuple] = field(default_factory=set)
    _rare_star_seen: set[tuple[int, int]] = field(default_factory=set)
    _tourist_seen: set[tuple] = field(default_factory=set)
    on_alert: Callable[[Alert], None] | None = None

    def configure(self, cfg) -> None:
        self.voice_enabled = bool(getattr(cfg, "voice_enabled", True))
        self.voice_bio = bool(getattr(cfg, "voice_bio", True))
        self.voice_first_discovery = bool(getattr(cfg, "voice_first_discovery", True))
        # «тормози — зона DSS» больше не включается: галка убрана из настроек
        self.voice_dss_range = False
        self.voice_expensive_planets = bool(getattr(cfg, "voice_expensive_planets", True))
        self.voice_expensive_planet_value = bool(
            getattr(cfg, "voice_expensive_planet_value", False)
        )
        self.voice_poi_signals = bool(getattr(cfg, "voice_poi_signals", True))
        self.voice_rare_stars = bool(getattr(cfg, "voice_rare_stars", True))
        self.voice_tourist_beacon = bool(getattr(cfg, "voice_tourist_beacon", False))
        try:
            self.expensive_planet_credits = max(
                0, int(getattr(cfg, "expensive_planet_credits", 2_500_000) or 0)
            )
        except (TypeError, ValueError):
            self.expensive_planet_credits = 2_500_000

    def arm(self) -> None:
        self.armed = True

    def reset_system(self) -> None:
        """При смене системы можно оставить seen — ключи включают address."""
        pass

    def handle(self, event: dict, state: GameState) -> list[Alert]:
        if not event:
            return []
        name = event.get("event") or ""
        fired: list[Alert] = []
        if name in ("FSSBodySignals", "SAASignalsFound"):
            alert = self._check_bio(event, state)
            if alert:
                fired.append(alert)
        elif name == "Scan":
            alert = self._check_discovery(event, state)
            if alert:
                fired.append(alert)
            alert = self._check_expensive_planet(event, state)
            if alert:
                fired.append(alert)
            alert = self._check_rare_star(event, state)
            if alert:
                fired.append(alert)
        elif name == "FSSSignalDiscovered":
            alert = self._check_fss_signal(event, state)
            if alert:
                fired.append(alert)
        elif name == "CodexEntry":
            alert = self._check_nsp_codex(event, state)
            if alert:
                fired.append(alert)
        for alert in fired:
            if self.on_alert:
                try:
                    self.on_alert(alert)
                except Exception:
                    pass
        return fired

    def handle_status(self, state: GameState) -> list[Alert]:
        """Проверка Status.json: зона запуска DSS-проб."""
        alert = self._check_dss_range(state)
        if not alert:
            return []
        if self.on_alert:
            try:
                self.on_alert(alert)
            except Exception:
                pass
        return [alert]

    def _check_bio(self, event: dict, state: GameState) -> Alert | None:
        body_id = event.get("BodyID")
        address = state.system.address
        if body_id is None or address is None:
            return None
        # считаем сигналы из события (надёжнее, чем ждать merge)
        count = 0
        for sig in event.get("Signals") or []:
            kind = (sig.get("Type") or "").lower()
            if "biological" in kind:
                count = max(count, int(sig.get("Count") or 0))
        if count <= 0:
            body = state.system.bodies.get(body_id)
            count = int(body.bio_signals or 0) if body else 0
        if count <= 0:
            return None
        key = (int(address), int(body_id))
        if key in self._bio_seen:
            return None
        self._bio_seen.add(key)
        if not (self.armed and self.voice_enabled and self.voice_bio):
            return None
        body = state.system.bodies.get(body_id)
        body_name = (body.name if body else None) or event.get("BodyName") or t("voice.body")
        # «Smojai AB-C d1 4 a» → «4 a»: последний токен («a») сам по себе неинформативен
        tokens = body_name.split()
        short = " ".join(tokens[-2:]) if tokens else t("voice.body")
        # Оповещаем только о факте находки: без перечисления видов и без счётчика.
        text = t("voice.bio", short=short)
        overlay = f"{t('col.bio').lower()}: {body_name}"
        return Alert(kind="bio", text=text, overlay=overlay)

    def _check_discovery(self, event: dict, state: GameState) -> Alert | None:
        # Фраза про систему — только если не открыта сама звезда.
        # Первая неоткрытая планета в уже известной системе её не произносит.
        if event.get("WasDiscovered") is not False or not event.get("StarType"):
            return None
        address = state.system.address or event.get("SystemAddress")
        if address is None:
            return None
        address = int(address)
        if address in self._system_seen:
            return None
        self._system_seen.add(address)
        if not (self.armed and self.voice_enabled and self.voice_first_discovery):
            return None
        system = state.system.name or event.get("StarSystem") or t("voice.system")
        text = t("voice.discovered")
        return Alert(kind="first_discovery", text=text, overlay=t("voice.discovered_overlay", system=system))

    def _check_dss_range(self, state: GameState) -> Alert | None:
        if not (self.armed and self.voice_enabled and self.voice_dss_range):
            return None
        if not state.dss_in_probe_range():
            return None
        body = state.dss_probe_body()
        address = state.system.address or state.status.destination_system
        if body is None or address is None or body.body_id is None:
            return None
        key = (int(address), int(body.body_id))
        if key in self._dss_ready_seen:
            return None
        self._dss_ready_seen.add(key)
        radius = state.status.planet_radius or body.radius
        rng = format_dss_range(radius)
        short = (body.name or t("voice.body")).split()[-1]
        text = t("voice.brake")
        return Alert(kind="dss_range", text=text, overlay=t("voice.dss_overlay", short=short, rng=rng))

    def _check_expensive_planet(self, event: dict, state: GameState) -> Alert | None:
        if event.get("StarType"):
            return None
        body_id = event.get("BodyID")
        address = state.system.address or event.get("SystemAddress")
        if body_id is None or address is None:
            return None
        key = (int(address), int(body_id))
        if key in self._expensive_seen:
            return None
        body = state.system.bodies.get(int(body_id))
        if body is None:
            return None
        breakdown = values.body_values(body, odyssey=bool(getattr(state, "odyssey", True)))
        if breakdown is None:
            return None
        payout = int(breakdown.mapped)
        threshold = int(self.expensive_planet_credits or 0)
        if payout < threshold:
            return None
        self._expensive_seen.add(key)
        if not (self.armed and self.voice_enabled and self.voice_expensive_planets):
            return None
        short = (body.name or event.get("BodyName") or t("voice.planet")).split()[-1]
        amount = values.credits(payout)
        if self.voice_expensive_planet_value:
            text = t("voice.expensive_with_value", amount=amount)
        else:
            text = t("voice.expensive")
        return Alert(
            kind="expensive_planet",
            text=text,
            overlay=t("voice.expensive_overlay", short=short, amount=amount),
        )

    def _signal_label(self, event: dict) -> str:
        raw = (
            event.get("SignalName_Localised")
            or event.get("Name_Localised")
            or event.get("SignalName")
            or event.get("Name")
            or ""
        )
        text = str(raw).strip()
        if text.startswith("$") and text.endswith(";"):
            text = text.strip("$;").replace("_", " ")
        return text or t("voice.system")

    def _check_fss_signal(self, event: dict, state: GameState) -> Alert | None:
        classified = classify_fss_signal(event)
        if classified is None:
            return None
        bucket, subtype = classified
        address = state.system.address or event.get("SystemAddress") or 0
        label = self._signal_label(event)
        key = (int(address), bucket, subtype, label.lower())
        seen = self._tourist_seen if bucket == "tourist" else self._poi_seen
        if key in seen:
            return None
        seen.add(key)
        if bucket == "tourist":
            if not (self.armed and self.voice_enabled and self.voice_tourist_beacon):
                return None
            text = t("voice.tourist", name=label)
            return Alert(kind="tourist", text=text, overlay=text)
        if not (self.armed and self.voice_enabled and self.voice_poi_signals):
            return None
        if subtype == "codex":
            text = t("voice.poi_codex", name=label)
        elif subtype == "megaship":
            text = t("voice.poi_megaship", name=label)
        elif subtype == "thargoid":
            text = t("voice.poi_thargoid")
        elif subtype == "guardian":
            text = t("voice.poi_guardian", name=label)
        else:
            text = t("voice.poi_notable", name=label)
        return Alert(kind="poi", text=text, overlay=text)

    def _check_nsp_codex(self, event: dict, state: GameState) -> Alert | None:
        if not is_nsp_codex_entry(event):
            return None
        address = state.system.address or event.get("SystemAddress") or 0
        label = self._signal_label(event)
        key = (int(address), "poi", "codex", label.lower())
        if key in self._poi_seen:
            return None
        self._poi_seen.add(key)
        if not (self.armed and self.voice_enabled and self.voice_poi_signals):
            return None
        text = t("voice.poi_codex", name=label)
        return Alert(kind="poi", text=text, overlay=text)

    def _check_rare_star(self, event: dict, state: GameState) -> Alert | None:
        star_type = event.get("StarType")
        voice_key = rare_star_voice_key(str(star_type) if star_type else None)
        if voice_key is None:
            return None
        body_id = event.get("BodyID")
        address = state.system.address or event.get("SystemAddress")
        if body_id is None or address is None:
            return None
        key = (int(address), int(body_id))
        if key in self._rare_star_seen:
            return None
        self._rare_star_seen.add(key)
        if not (self.armed and self.voice_enabled and self.voice_rare_stars):
            return None
        kind = t(voice_key)
        name = event.get("BodyName") or state.system.name or t("voice.system")
        text = kind
        return Alert(
            kind="rare_star",
            text=text,
            overlay=t("voice.rare_star_overlay", kind=kind, name=name),
        )
