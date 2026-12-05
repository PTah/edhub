#!/usr/bin/env python3
"""Генерация встроенных звуков карриера (WAV, без внешних зависимостей).

prepare/arrive в репозитории уже заменены на bell.mp3 / applause.mp3
(конвертация в mono 16-bit 44.1 kHz). Этот скрипт по умолчанию пишет только
синтетические jump/cooldown; prepare/arrive — с флагом --synth-all.

    python tools/make_carrier_sounds.py
    python tools/make_carrier_sounds.py --synth-all

Пишет в `data/sounds/`:
  carrier_prepare.wav  — двойная корабельная склянка (готовится к прыжку)
  carrier_jump.wav     — корабельный ревун (прыжок)
  carrier_arrive.wav   — аплодисменты (проявился в новой системе)
  carrier_cooldown.wav — выпуск пара (кулдаун окончен)
"""
from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

RATE = 44100
OUT = Path(__file__).resolve().parent.parent / "data" / "sounds"


def _write(name: str, samples: list[float], peak: float = 0.85) -> None:
    top = max((abs(s) for s in samples), default=1.0) or 1.0
    scale = peak / top
    data = b"".join(
        struct.pack("<h", int(max(-1.0, min(1.0, s * scale)) * 32767)) for s in samples
    )
    OUT.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT / name), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(data)


def _decay(n: int, tau: float) -> list[float]:
    return [math.exp(-i / (tau * RATE)) for i in range(n)]


def _bell(freq: float, dur: float, *, tau: float = 0.22, partials=(1.0, 2.0, 3.01, 4.2)) -> list[float]:
    """Колокольный тон: несколько негармонических партиалов с разным затуханием."""
    n = int(dur * RATE)
    out = [0.0] * n
    for index, mult in enumerate(partials):
        amp = 1.0 / (index + 1) ** 1.6
        decay = math.exp(-1.0 / (tau * (1.0 + 0.35 * index)))
        phase = 2.0 * math.pi * freq * mult / RATE
        grow = 1.0
        for i in range(n):
            # мягкая атака 4 мс, чтобы не было щелчка
            if i < 176:
                grow = i / 176.0
            out[i] += amp * grow * (decay ** i) * math.sin(phase * i)
    return out


def _mix(base: list[float], extra: list[float], offset: float = 0.0) -> list[float]:
    start = int(offset * RATE)
    need = start + len(extra)
    if len(base) < need:
        base.extend([0.0] * (need - len(base)))
    for i, value in enumerate(extra):
        base[start + i] += value
    return base


def carrier_prepare() -> list[float]:
    """Двойная склянка: «дон» и через 0.34 с «дон» на кварту выше."""
    out = _bell(523.25, 1.5, tau=0.30, partials=(1.0, 2.0, 2.98, 4.15, 5.4))
    second = _bell(784.0, 1.5, tau=0.26, partials=(1.0, 2.0, 3.02, 4.2, 5.5))
    return _mix(out, second, 0.34)


def carrier_jump() -> list[float]:
    """Ревун: низкий гудок с биениями и подъёмом частоты, как сирена."""
    dur = 2.6
    n = int(dur * RATE)
    out = [0.0] * n
    phase = 0.0
    for i in range(n):
        t = i / RATE
        # 118 Hz → 190 Hz: тревожный подъём
        freq = 118.0 + 72.0 * min(1.0, t / dur) ** 0.7
        # лёгкая вибрация «как у сирены»
        freq += 3.2 * math.sin(2 * math.pi * 5.4 * t)
        phase += 2.0 * math.pi * freq / RATE
        # пила+квадрат дают металлический «корабельный» тембр
        saw = 2.0 * ((phase / (2 * math.pi)) % 1.0) - 1.0
        square = 1.0 if math.sin(phase) >= 0 else -1.0
        sub = math.sin(phase * 0.5)
        env = min(1.0, t / 0.18) * (1.0 if t < dur - 0.45 else max(0.0, (dur - t) / 0.45))
        out[i] = env * (0.55 * saw + 0.2 * square + 0.35 * sub)
    # лёгкий шумовой «выдох» в начале — ревун оживает
    rnd = random.Random(7)
    for i in range(int(0.25 * RATE)):
        out[i] += 0.10 * (rnd.random() * 2 - 1) * (1 - i / (0.25 * RATE))
    return out


def carrier_arrive() -> list[float]:
    """Аплодисменты: сумма случайных хлопков с разбросом по времени и тембру."""
    dur = 2.4
    n = int(dur * RATE)
    out = [0.0] * n
    rnd = random.Random(42)
    # нарастание, затем спад — как зал аплодисментов
    def envelope(t: float) -> float:
        if t < 0.25:
            return t / 0.25
        return max(0.0, 1.0 - (t - 0.25) / (dur - 0.25)) ** 1.3

    for _ in range(190):
        start = rnd.uniform(0.0, dur - 0.12)
        at = int(start * RATE)
        clap_len = int(rnd.uniform(0.03, 0.085) * RATE)
        bright = rnd.uniform(0.35, 1.0)
        amp = rnd.uniform(0.25, 1.0) * envelope(start)
        # хлопок — короткий шумовой всплеск с быстрым спадом и лёгким «телом»
        for i in range(clap_len):
            k = i / clap_len
            noise = rnd.random() * 2 - 1
            body = math.sin(2 * math.pi * rnd.uniform(150, 320) * i / RATE)
            out[at + i] += amp * (noise * bright + 0.35 * body) * (1 - k) ** 2.1
    # общий «зал»: плотный шумовой слой под хлопками
    rnd2 = random.Random(11)
    for i in range(n):
        t = i / RATE
        out[i] += 0.045 * (rnd2.random() * 2 - 1) * envelope(t)
    return out


def carrier_cooldown() -> list[float]:
    """Выпуск пара: длинный шумовой «пшшш» с затуханием и лёгким свистом."""
    dur = 1.9
    n = int(dur * RATE)
    out = [0.0] * n
    rnd = random.Random(99)
    low = 0.0
    for i in range(n):
        t = i / RATE
        # белый шум, сглаженный ФНЧ — получается «пар», а не «шипение телевизора»
        white = rnd.random() * 2 - 1
        low += 0.16 * (white - low)
        env = min(1.0, t / 0.06) * math.exp(-t / 0.55)
        # свист пара: узкий шум в верхней полосе
        hiss = white * 0.55
        out[i] = env * (0.55 * low + 0.45 * hiss)
    # «пшшш» с металлическим оттенком: резонанс на 2.3 кГц
    phase = 0.0
    for i in range(n):
        t = i / RATE
        phase += 2.0 * math.pi * 2300.0 / RATE
        env = min(1.0, t / 0.04) * math.exp(-t / 0.42)
        out[i] += 0.12 * env * math.sin(phase) * (0.6 + 0.4 * math.sin(2 * math.pi * 7 * t))
    return out


def main(argv: list[str] | None = None) -> None:
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    synth_all = "--synth-all" in args
    _write("carrier_jump.wav", carrier_jump())
    _write("carrier_cooldown.wav", carrier_cooldown())
    if synth_all:
        _write("carrier_prepare.wav", carrier_prepare())
        _write("carrier_arrive.wav", carrier_arrive())
    for name in ("carrier_prepare", "carrier_jump", "carrier_arrive", "carrier_cooldown"):
        path = OUT / f"{name}.wav"
        if path.is_file():
            print(f"{path}  {path.stat().st_size / 1024:.0f} KB")
        else:
            print(f"{path}  MISSING")


if __name__ == "__main__":
    main()
