"""Звуки карриера: переходы событий и нормализация WAV."""
from __future__ import annotations

import io
import os
import struct
import sys
import unittest
import wave
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from edhud import carriersound, carrierevents  # noqa: E402


class FakeCarrier:
    def __init__(self, **kwargs) -> None:
        self.known = True
        self.system: str | None = None
        self.jump_dest_system: str | None = None
        self.jump_departure: float | None = None
        self.jump_cooldown_until: float | None = None
        for key, value in kwargs.items():
            setattr(self, key, value)


def make_tracker(enabled: bool = True) -> carrierevents.CarrierEventTracker:
    from types import SimpleNamespace

    tracker = carrierevents.CarrierEventTracker()
    tracker.configure(
        SimpleNamespace(
            carrier_sounds_enabled=enabled,
            carrier_sound_prepare=True,
            carrier_sound_jump=True,
            carrier_sound_arrive=True,
            carrier_sound_cooldown=True,
            carrier_sound_prepare_file="",
            carrier_sound_jump_file="",
            carrier_sound_arrive_file="",
            carrier_sound_cooldown_file="",
        )
    )
    tracker.arm()
    return tracker


class CarrierEventTests(unittest.TestCase):
    def test_disabled_plays_nothing(self) -> None:
        tracker = make_tracker(enabled=False)
        carrier = FakeCarrier()
        tracker.poll(carrier, now=1000.0)
        carrier.jump_dest_system = "Somewhere"
        carrier.jump_departure = 1900.0
        self.assertEqual(tracker.poll(carrier, now=1001.0), [])

    def test_jump_request_plays_prepare_once(self) -> None:
        tracker = make_tracker()
        carrier = FakeCarrier()
        tracker.poll(carrier, now=1000.0)

        carrier.jump_dest_system = "Target"
        carrier.jump_departure = 1900.0
        self.assertEqual(tracker.poll(carrier, now=1001.0), [carriersound.PREPARE])
        # тот же прыжок на следующем тике — тишина
        self.assertEqual(tracker.poll(carrier, now=1002.0), [])

    def test_new_departure_plays_prepare_again(self) -> None:
        tracker = make_tracker()
        carrier = FakeCarrier(jump_dest_system="Target", jump_departure=1900.0)
        tracker.poll(carrier, now=1000.0)
        carrier.jump_departure = 2000.0
        self.assertEqual(tracker.poll(carrier, now=1001.0), [carriersound.PREPARE])

    def test_departure_plays_jump_and_arrival(self) -> None:
        tracker = make_tracker()
        carrier = FakeCarrier(system="From", jump_dest_system="To", jump_departure=1100.0)
        tracker.poll(carrier, now=1000.0)

        # момент отправления прошёл: прыжок + прибытие в новую систему
        carrier.jump_dest_system = None
        carrier.jump_departure = None
        carrier.system = "To"
        carrier.jump_cooldown_until = 1400.0
        sounds = tracker.poll(carrier, now=1101.0)
        self.assertIn(carriersound.JUMP, sounds)
        self.assertIn(carriersound.ARRIVE, sounds)

    def test_jump_at_countdown_zero_while_still_pending(self) -> None:
        """Ревун в T=0, пока UI ещё показывает «готовится», pending не снят."""
        tracker = make_tracker()
        carrier = FakeCarrier(system="From", jump_dest_system="To", jump_departure=1100.0)
        tracker.poll(carrier, now=1000.0)
        self.assertEqual(tracker.poll(carrier, now=1099.0), [])
        self.assertEqual(tracker.poll(carrier, now=1100.0), [carriersound.JUMP])
        # пока pending висит — больше не орём
        self.assertEqual(tracker.poll(carrier, now=1101.0), [])
        self.assertEqual(tracker.poll(carrier, now=1120.0), [])
        # снятие pending + смена системы → только прибытие (прыжок уже был)
        carrier.jump_dest_system = None
        carrier.jump_departure = None
        carrier.system = "To"
        carrier.jump_cooldown_until = 1400.0
        self.assertEqual(tracker.poll(carrier, now=1122.0), [carriersound.ARRIVE])

    def test_no_sounds_when_nothing_changed(self) -> None:
        tracker = make_tracker()
        carrier = FakeCarrier(system="Here", jump_cooldown_until=1400.0)
        self.assertEqual(tracker.poll(carrier, now=1000.0), [])
        self.assertEqual(tracker.poll(carrier, now=1001.0), [])

    def test_cooldown_end_plays_steam_once(self) -> None:
        tracker = make_tracker()
        carrier = FakeCarrier(system="Here", jump_cooldown_until=1400.0)
        tracker.poll(carrier, now=1000.0)
        # поле может оставаться в прошлом — звук один раз при пересечении порога
        self.assertEqual(tracker.poll(carrier, now=1400.0), [carriersound.COOLDOWN])
        self.assertEqual(tracker.poll(carrier, now=1401.0), [])
        self.assertEqual(tracker.poll(carrier, now=1500.0), [])

    def test_arm_prevents_replay_of_old_state(self) -> None:
        """После replay журнала старый прыжок не должен звучать."""
        carrier = FakeCarrier(system="A", jump_dest_system="B", jump_departure=1100.0)
        # ещё не arm — состояние только запоминается
        tracker2 = carrierevents.CarrierEventTracker()
        from types import SimpleNamespace

        tracker2.configure(
            SimpleNamespace(
                carrier_sounds_enabled=True,
                carrier_sound_prepare=True,
                carrier_sound_jump=True,
                carrier_sound_arrive=True,
                carrier_sound_cooldown=True,
                carrier_sound_prepare_file="",
                carrier_sound_jump_file="",
                carrier_sound_arrive_file="",
                carrier_sound_cooldown_file="",
            )
        )
        self.assertEqual(tracker2.poll(carrier, now=1000.0), [])
        tracker2.arm()
        self.assertEqual(tracker2.poll(carrier, now=1001.0), [])
        # DepartureTime уже в прошлом на момент arm — не орём задним числом
        self.assertEqual(tracker2.poll(carrier, now=1200.0), [])

    def test_unknown_carrier_is_silent(self) -> None:
        tracker = make_tracker()
        carrier = FakeCarrier()
        carrier.known = False
        carrier.jump_dest_system = "X"
        carrier.jump_departure = 1100.0
        self.assertEqual(tracker.poll(carrier, now=1000.0), [])


class SoundThreadTests(unittest.TestCase):
    """Поток звуков не должен ломаться о внутренние поля threading.Thread."""

    def test_does_not_shadow_thread_internals(self) -> None:
        """`_started`/`_stop` в Thread — служебные: свои поля зовём иначе."""
        import threading

        from edhud import carriersound

        sounds = carriersound.CarrierSounds()
        # своё состояние — под отдельными именами
        self.assertTrue(isinstance(sounds._sound_quit, threading.Event))
        self.assertIsInstance(sounds._sound_running, bool)
        # служебные члены Thread остались нетронутыми типами
        self.assertTrue(callable(sounds._stop))
        self.assertIsInstance(sounds._started, threading.Event)
        # и поток реально запускается без AttributeError
        sounds.start()
        try:
            self.assertTrue(sounds.is_alive() or sounds._sound_running)
        finally:
            sounds.stop()
            sounds.join(timeout=2.0)

    def test_play_starts_thread_and_drains_queue(self) -> None:
        """Регресс: `start()` падал с AttributeError и обрывал кадр приложения."""
        import time
        from unittest import mock

        from edhud import carriersound

        played: list[str] = []
        sounds = carriersound.CarrierSounds()
        with mock.patch.object(
            carriersound, "_play_file", side_effect=lambda path: played.append(path.name)
        ):
            try:
                sounds.play(carriersound.PREPARE)
                sounds.play(carriersound.ARRIVE)
                deadline = time.time() + 3.0
                while len(played) < 2 and time.time() < deadline:
                    time.sleep(0.05)
            finally:
                sounds.stop()
                sounds.join(timeout=2.0)
        self.assertEqual(played[:2], ["carrier_prepare.wav", "carrier_arrive.wav"])
        self.assertFalse(sounds.is_alive(), "поток звуков не завершился после stop()")


class SoundResolveTests(unittest.TestCase):
    def test_builtin_files_exist(self) -> None:
        for key in carriersound.ALL_SOUNDS:
            path = carriersound.resolve_path(key, None)
            self.assertIsNotNone(path, key)
            assert path is not None
            self.assertTrue(path.is_file(), key)
            self.assertGreater(path.stat().st_size, 1000, key)

    def test_custom_file_wins(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            custom = Path(tmp) / "mine.wav"
            custom.write_bytes(b"RIFF")
            self.assertEqual(carriersound.resolve_path(carriersound.JUMP, str(custom)), custom)

    def test_missing_custom_falls_back_to_builtin(self) -> None:
        path = carriersound.resolve_path(carriersound.JUMP, "/no/such/file.wav")
        self.assertEqual(path, carriersound.builtin_path(carriersound.JUMP))


class WaveNormalizeTests(unittest.TestCase):
    @staticmethod
    def _wav(channels: int, width: int, frames: bytes, rate: int = 22050) -> bytes:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as handle:
            handle.setnchannels(channels)
            handle.setsampwidth(width)
            handle.setframerate(rate)
            handle.writeframes(frames)
        return buffer.getvalue()

    def test_stereo_is_mixed_to_mono(self) -> None:
        frames = struct.pack("<hhhh", 1000, 3000, -1000, -3000)
        data, rate = carriersound._pcm16_mono(self._wav(2, 2, frames))
        self.assertEqual(rate, 22050)
        values = struct.unpack("<hh", data)
        self.assertEqual(values, (2000, -2000))

    def test_24bit_is_converted(self) -> None:
        frames = b"".join(
            int(value).to_bytes(3, "little", signed=True) for value in (100000, -100000)
        )
        data, _rate = carriersound._pcm16_mono(self._wav(1, 3, frames))
        values = struct.unpack("<hh", data)
        self.assertEqual(values[0], 100000 >> 8)
        self.assertEqual(values[1], -100000 >> 8)

    def test_garbage_returns_none(self) -> None:
        self.assertIsNone(carriersound._pcm16_mono(b"not a wav at all"))

    def test_roundtrip_is_valid_wav(self) -> None:
        frames = struct.pack("<hhhh", 100, 200, 300, 400)
        original = self._wav(2, 2, frames, rate=44100)
        data, rate = carriersound._pcm16_mono(original)
        self.assertEqual(rate, 44100)
        wav = carriersound._wav_pcm16_mono(data, rate)
        self.assertTrue(wav.startswith(b"RIFF"))
        with wave.open(io.BytesIO(wav), "rb") as check:
            self.assertEqual(check.getnchannels(), 1)
            self.assertEqual(check.getsampwidth(), 2)
            self.assertEqual(check.getframerate(), 44100)

    def test_empty_custom_uses_builtin(self) -> None:
        """Пустое поле в настройках → встроенный сэмпл, не «тишина»."""
        for key in carriersound.ALL_SOUNDS:
            self.assertEqual(
                carriersound.resolve_path(key, ""),
                carriersound.builtin_path(key),
            )
            self.assertEqual(
                carriersound.resolve_path(key, None),
                carriersound.builtin_path(key),
            )

    @unittest.skipUnless(sys.platform == "win32", "winsound только на Windows")
    def test_builtin_play_does_not_raise(self) -> None:
        """Регресс: раньше в SND_MEMORY уходил сырой PCM без заголовка.

        Сам звук в тестах не проигрывается: `winsound` пишет прямо в колонки,
        и прогон набора оборачивался корабельным колоколом из динамиков.
        Проверяем подготовку данных (нормализация + заголовок WAV), а вызов
        `PlaySound` подменяем — важно, что туда уходит целый WAV.
        """
        import winsound
        from unittest import mock

        path = carriersound.builtin_path(carriersound.PREPARE)
        self.assertTrue(path.is_file(), path)
        played: list[bytes] = []

        def fake_play_sound(data, flags):
            played.append(bytes(data))

        with mock.patch.object(winsound, "PlaySound", side_effect=fake_play_sound):
            carriersound._play_file(path)

        self.assertEqual(len(played), 1, "звук должен быть подготовлен")
        wav = played[0]
        self.assertTrue(wav.startswith(b"RIFF"))
        with wave.open(io.BytesIO(wav), "rb") as check:
            self.assertEqual(check.getnchannels(), 1)
            self.assertEqual(check.getsampwidth(), 2)
            self.assertGreater(check.getnframes(), 0)


if __name__ == "__main__":
    unittest.main()
