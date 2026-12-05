"""Отслеживание событий флотоносца: готовится к прыжку / прыгнул / прибыл / остыл.

Отдельно от `alerts` (там голос по исследованию) и от `model` (там состояние):
здесь только «когда играть звук». Все переходы сравниваются с прошлым тиком,
поэтому звук не повторяется на каждом опросе.
"""
from __future__ import annotations

import time

from . import carriersound


class CarrierEventTracker:
    """Сравнивает состояние носителя с прошлым и отдаёт ключи звуков."""

    def __init__(self) -> None:
        self._pending: bool = False
        self._departure: float | None = None
        self._cooldown_until: float | None = None
        self._system: str | None = None
        self._armed = False
        # один раз на каждый DepartureTime / каждый конец кулдауна
        self._jump_sounded_for: float | None = None
        self._cooldown_sounded_for: float | None = None

    def configure(self, cfg) -> None:
        self.enabled = bool(getattr(cfg, "carrier_sounds_enabled", False))
        self.on_prepare = bool(getattr(cfg, "carrier_sound_prepare", True))
        self.on_jump = bool(getattr(cfg, "carrier_sound_jump", True))
        self.on_arrive = bool(getattr(cfg, "carrier_sound_arrive", True))
        self.on_cooldown = bool(getattr(cfg, "carrier_sound_cooldown", True))
        self.files = {
            carriersound.PREPARE: getattr(cfg, "carrier_sound_prepare_file", "") or "",
            carriersound.JUMP: getattr(cfg, "carrier_sound_jump_file", "") or "",
            carriersound.ARRIVE: getattr(cfg, "carrier_sound_arrive_file", "") or "",
            carriersound.COOLDOWN: getattr(cfg, "carrier_sound_cooldown_file", "") or "",
        }

    enabled: bool = False
    on_prepare: bool = True
    on_jump: bool = True
    on_arrive: bool = True
    on_cooldown: bool = True
    files: dict[str, str]

    def arm(self) -> None:
        """Включить после replay журнала: старое прошлое не озвучиваем."""
        self._armed = True
        # уже идущий кулдаун/ожидание прыжка не озвучиваем задним числом
        if self._departure is not None and self._pending:
            self._jump_sounded_for = float(self._departure)
        if self._cooldown_until is not None:
            self._cooldown_sounded_for = float(self._cooldown_until)

    def _allowed(self, key: str) -> bool:
        if not self.enabled:
            return False
        flag = {
            carriersound.PREPARE: self.on_prepare,
            carriersound.JUMP: self.on_jump,
            carriersound.ARRIVE: self.on_arrive,
            carriersound.COOLDOWN: self.on_cooldown,
        }.get(key, False)
        return bool(flag)

    def poll(self, carrier, now: float | None = None) -> list[str]:
        """Проверить состояние носителя; вернуть звуки, которые надо сыграть."""
        now = time.time() if now is None else now
        pending = bool(getattr(carrier, "jump_dest_system", None))
        departure = getattr(carrier, "jump_departure", None)
        cooldown = getattr(carrier, "jump_cooldown_until", None)
        system = getattr(carrier, "system", None)

        if not getattr(carrier, "known", False):
            self._remember(pending, departure, cooldown, system)
            return []

        sounds: list[str] = []
        was_pending = self._pending
        was_departure = self._departure
        was_cooldown = self._cooldown_until
        was_system = self._system

        if self._armed:
            # 1) заложили прыжок — «двойная склянка»
            if pending and (not was_pending or departure != was_departure):
                sounds.append(carriersound.PREPARE)
                # новый DepartureTime — можно снова озвучить прыжок в T=0
                if departure is not None:
                    self._jump_sounded_for = None

            # 2) таймер до старта стал 0 (ещё pending) ИЛИ pending сняли после отправления
            dep_for_jump = None
            if pending and departure is not None and float(now) >= float(departure):
                dep_for_jump = float(departure)
            elif (
                was_pending
                and not pending
                and was_departure is not None
                and float(now) >= float(was_departure) - 1.0
            ):
                dep_for_jump = float(was_departure)
            if dep_for_jump is not None and self._jump_sounded_for != dep_for_jump:
                sounds.append(carriersound.JUMP)
                self._jump_sounded_for = dep_for_jump

            # 3) носитель оказался в другой системе — «аплодисменты»
            if was_system and system and str(system).casefold() != str(was_system).casefold():
                sounds.append(carriersound.ARRIVE)

            # 4) кулдаун закончился — один раз на этот cooldown_until
            cool = was_cooldown if was_cooldown is not None else None
            if cool is None and cooldown is not None and float(cooldown) <= float(now):
                # кулдаун уже истёк в момент появления — не орём (replay/arm)
                cool = None
            if (
                cool is not None
                and float(now) >= float(cool)
                and self._cooldown_sounded_for != float(cool)
            ):
                sounds.append(carriersound.COOLDOWN)
                self._cooldown_sounded_for = float(cool)

        self._remember(pending, departure, cooldown, system)
        return [key for key in sounds if self._allowed(key)]

    def _remember(self, pending, departure, cooldown, system) -> None:
        self._pending = bool(pending)
        self._departure = float(departure) if departure is not None else None
        self._cooldown_until = float(cooldown) if cooldown is not None else None
        self._system = system
