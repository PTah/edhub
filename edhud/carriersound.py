"""Звуки событий карриера: встроенные WAV или файл игрока.

Четыре события (готовится к прыжку / прыжок / прибытие / конец кулдауна)
озвучиваются короткими WAV. Встроенные сэмплы лежат в `data/sounds/`:
prepare/arrive — из bell.mp3 / applause.mp3, jump/cooldown — из
`tools/make_carrier_sounds.py`. Любое событие можно заменить своим файлом:
путь задаётся в настройках и перекрывает встроенный.

Воспроизведение — `winsound` (Windows, без зависимостей). WAV читается и
приводится к 16 бит/моно: `winsound` не умеет стерео и нестандартные разрядности,
поэтому нормализация надёжнее, чем надеяться на формат файла игрока.
"""
from __future__ import annotations

import io
import sys
import threading
import wave
from pathlib import Path

# ключи событий: совпадают с полями конфига и именами встроенных файлов
PREPARE = "prepare"
JUMP = "jump"
ARRIVE = "arrive"
COOLDOWN = "cooldown"
ALL_SOUNDS = (PREPARE, JUMP, ARRIVE, COOLDOWN)

BUILTIN_NAMES = {
    PREPARE: "carrier_prepare.wav",
    JUMP: "carrier_jump.wav",
    ARRIVE: "carrier_arrive.wav",
    COOLDOWN: "carrier_cooldown.wav",
}


def sounds_dir() -> Path:
    """Каталог встроенных звуков (в exe — внутри распакованного бандла)."""
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle) / "data" / "sounds"
    return Path(__file__).resolve().parent.parent / "data" / "sounds"


def builtin_path(key: str) -> Path:
    return sounds_dir() / BUILTIN_NAMES.get(key, "")


def resolve_path(key: str, custom: str | None) -> Path | None:
    """Файл, который надо проиграть: свой (если задан и существует) или встроенный."""
    if custom:
        path = Path(custom).expanduser()
        if path.is_file():
            return path
    path = builtin_path(key)
    return path if path.is_file() else None


def _pcm16_mono(raw: bytes) -> tuple[bytes, int] | None:
    """Любой WAV → 16 бит, моно, тот же sample rate. None — файл не WAV."""
    try:
        with wave.open(io.BytesIO(raw), "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            rate = handle.getframerate()
            frames = handle.readframes(handle.getnframes())
    except (wave.Error, EOFError, ValueError):
        return None
    if not frames or rate <= 0:
        return None
    if width == 1:  # 8 бит — беззнаковый
        samples = [((b - 128) << 8) for b in frames]
    elif width == 2:
        samples = list(struct_unpack_i16(frames))
    elif width == 3:
        samples = [
            int.from_bytes(frames[i : i + 3], "little", signed=True) >> 8
            for i in range(0, len(frames) - 2, 3)
        ]
    elif width == 4:
        samples = [
            int.from_bytes(frames[i : i + 4], "little", signed=True) >> 16
            for i in range(0, len(frames) - 3, 4)
        ]
    else:
        return None
    if channels > 1:
        mixed: list[int] = []
        for index in range(0, len(samples) - channels + 1, channels):
            mixed.append(sum(samples[index : index + channels]) // channels)
        samples = mixed
    return struct_pack_i16(samples), rate


def struct_unpack_i16(data: bytes):  # небольшая обёртка без лишних импортов снаружи
    import array

    values = array.array("h")
    values.frombytes(data[: len(data) - (len(data) % 2)])
    if sys.byteorder == "big":
        values.byteswap()
    return values


def struct_pack_i16(samples: list[int]) -> bytes:
    import array

    values = array.array("h", [max(-32768, min(32767, int(s))) for s in samples])
    if sys.byteorder == "big":
        values.byteswap()
    return values.tobytes()


def _wav_pcm16_mono(pcm: bytes, rate: int) -> bytes:
    """Сырой PCM 16-bit mono → полный WAV (для winsound.SND_MEMORY нужен заголовок)."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(int(rate))
        handle.writeframes(pcm)
    return buffer.getvalue()


def _play_file(path: Path) -> None:
    if sys.platform != "win32":
        return
    import winsound

    try:
        raw = path.read_bytes()
    except OSError:
        return
    # всегда прогоняем через нормализацию: winsound капризен к стерео/24 битам.
    # SND_MEMORY принимает только образ целого WAV — не сырой PCM.
    normalized = _pcm16_mono(raw)
    if normalized is None:
        return
    pcm, rate = normalized
    wav = _wav_pcm16_mono(pcm, rate)
    winsound.PlaySound(wav, winsound.SND_MEMORY | winsound.SND_NODEFAULT)


class CarrierSounds(threading.Thread):
    """Очередь звуков в фоне: журнал не должен ждать окончания сэмпла.

    ВАЖНО: имена атрибутов не должны совпадать с внутренними полями
    `threading.Thread`. Раньше здесь были `self._started: bool` и
    `self._stop: Event`, и они перекрывали служебные `Thread._started()` и
    `Thread._stop()`: `start()` падал с `'bool' object has no attribute
    '_stop'`, исключение вылетало из `tick()` и обрывало кадр — верхний
    оверлей перестал обновляться. Поэтому префикс `_sound_`.
    """

    def __init__(self) -> None:
        super().__init__(name="edhud-carrier-sounds", daemon=True)
        self._queue: list[tuple[str, str | None]] = []
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._sound_quit = threading.Event()
        self._sound_running = False

    def start(self) -> None:  # type: ignore[override]
        if self._sound_running:
            return
        self._sound_running = True
        super().start()

    def stop(self) -> None:
        self._sound_quit.set()
        self._wake.set()

    def play(self, key: str, custom: str | None = None) -> None:
        """Поставить звук в очередь (вызывается из потока журнала)."""
        if key not in BUILTIN_NAMES:
            return
        with self._lock:
            # не копим одинаковые: «прыжок» и «прибытие» могут прийти парой
            if (key, custom) in self._queue:
                return
            del self._queue[:-3]  # держим не больше 4 в очереди
            self._queue.append((key, custom))
        if not self._sound_running:
            self.start()
        self._wake.set()

    def _worker(self) -> None:
        while not self._sound_quit.is_set():
            self._wake.wait(0.5)
            self._wake.clear()
            while True:
                with self._lock:
                    if not self._queue:
                        break
                    key, custom = self._queue.pop(0)
                path = resolve_path(key, custom)
                if path is None:
                    continue
                try:
                    _play_file(path)
                except Exception:
                    continue

    def run(self) -> None:  # pragma: no cover - поток
        self._worker()
