# Edited by nc.ai 0.8.8.0 on macbook 2026-10-17 20:13:24
# Edited by nc.ai 1.2.9 on new-admin-pc 2026-11-13 14:26:12
# Edited by nc.ai 1.2.11 on Papasha 2026-11-14 17:43:00
"""Связка: журналы -> состояние -> HUD (tkinter-оверлей или терминал)."""
from __future__ import annotations

import os
import queue
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import quote

from . import config as config_mod
from . import (
    applog,
    canonn,
    carrierevents,
    carriersound,
    demo,
    eddn,
    eddn_upload,
    edsm_upload,
    extensions,
    galaxy,
    hangwatch,
    hudmodel,
    icon,
    inara_upload,
    prices,
    remote,
    spansh,
    tray,
)
from .alerts import Alert, AlertEngine
from .config import Config
from .hotkeys import Hotkeys
from .journal import JournalWatcher
from .model import GameState
from .route import Route
from .belts import BeltStore
from .carrier import CarrierFuelStore
from .deposits import DepositStore
from .hotspots import HotspotStore
from .sites import SiteStore, TrackRecorder
from .spanshdb import SpanshIndex
from .stats import StatsStore
from .store import SystemStore
from .tui import run_tui
from .i18n import apply_config_language, language, t
from .voice import Voice

SAVE_INTERVAL = 20.0
GAME_ALIVE_SEC = 180.0  # Status.json пишется каждую секунду, пока игра запущена
UPDATE_STALL_SEC = 15.0  # столько молчания сервера — уже повод сказать «висит»


def _place_update_window(win, parent) -> None:
    """Поставить окно загрузки на экран целиком: не за краем, поверх родителя."""
    try:
        win.update_idletasks()
        width = max(win.winfo_reqwidth(), 430)
        height = max(win.winfo_reqheight(), 180)
        screen_w = win.winfo_screenwidth()
        screen_h = win.winfo_screenheight()
        x = y = None
        if parent is not None:
            try:
                if parent.winfo_viewable():
                    x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
                    y = parent.winfo_rooty() + (parent.winfo_height() - height) // 3
            except Exception:
                x = y = None
        if x is None or y is None:
            x = (screen_w - width) // 2
            y = (screen_h - height) // 3
        x = max(0, min(int(x), max(0, screen_w - width - 8)))
        y = max(0, min(int(y), max(0, screen_h - height - 72)))
        win.geometry(f"{width}x{height}+{x}+{y}")
        win.deiconify()
        win.lift()
        try:
            win.focus_force()
        except Exception:
            pass
    except Exception:
        pass


def _system_discoverer_from_remote(result) -> str | None:
    """Первооткрыватель системы: сначала главная звезда, иначе любое тело с discovery."""
    bodies = getattr(result, "bodies", None) or {}
    rows = list(bodies.values()) if isinstance(bodies, dict) else list(bodies)
    for body in rows:
        if (getattr(body, "star_type", None) or getattr(body, "is_star", False)) and getattr(
            body, "discovered_by", None
        ):
            return str(body.discovered_by)
    for body in rows:
        who = getattr(body, "discovered_by", None)
        if who:
            return str(who)
    return None


class App:
    def __init__(
        self,
        cfg: Config,
        ui: str = "overlay",
        expanded: bool | None = None,
        journal_dir: str | Path | None = None,
        demo_speed: float | None = None,
    ) -> None:
        self.cfg = cfg
        # Конфиг, загруженный из настоящего config.json, приложение сохраняет при
        # выходе. Тестовый App с Config() не должен трогать настройки пользователя.
        self.owns_config = bool(getattr(cfg, "from_disk", False))
        apply_config_language(cfg.language)
        self.ui = ui
        self.expanded = cfg.expanded if expanded is None else expanded
        self.journal_dir = Path(journal_dir) if journal_dir else cfg.resolved_journal_dir()
        self.state = GameState()
        self.state.mining.target = cfg.mining_target or ""
        self.store = SystemStore()
        self.store.on_save = self.state.note_local_system
        # остаток трития носителя: игра рассказывает его только в CarrierStats,
        # поэтому последнее известное значение держим в carrier.json; прыжки
        # после последнего Stats (в т.ч. офлайн) досчитываем по журналу
        self.carrier_fuel = CarrierFuelStore()
        self.carrier_fuel.find_in_journals(self.journal_dir)
        self.carrier_fuel.reconcile_from_journals(self.journal_dir)
        self.carrier_fuel.seed(self.state.carrier)
        self._route_local_seen: set[str] = set()
        self.belt_store = BeltStore()
        self.hotspot_store = HotspotStore()
        # залежи поверхности (Rhino): узнаём только после копки, зато с lat/lon
        self.deposit_store = DepositStore()
        # участки планетарной добычи: центр/граница и пройденный трек ТРП
        self.site_store = SiteStore()
        self.track_recorder = TrackRecorder(self.site_store)
        self._sites_saved_at = 0.0
        self.stats = StatsStore()
        self.spansh_index = SpanshIndex()
        self.prices = prices.MarketIndex()
        self.price_feed: prices.PriceFeed | None = None
        self.remote_client = self._make_remote_client()
        self.watcher: JournalWatcher | None = None
        self.overlay = None
        self.mainwindow = None
        self.extensions: list = []
        self.hotkeys: Hotkeys | None = None
        self.tray: tray.TrayIcon | None = None
        self.demo_player: demo.DemoPlayer | None = None
        self.demo_speed = demo_speed
        self.eddn: eddn.EddnListener | None = None
        self.voice = Voice(rate=int(cfg.voice_rate or 0), lang=language())
        self._update_busy = False
        self.alerts = AlertEngine(on_alert=self._on_alert)
        self.alerts.configure(cfg)
        # звуки карриера: готовится / прыжок / прибытие / конец кулдауна
        self.carrier_sounds = carriersound.CarrierSounds()
        self.carrier_events = carrierevents.CarrierEventTracker()
        self.carrier_events.configure(cfg)
        from . import __version__

        self.edsm = edsm_upload.EdsmUploader(lambda: self.cfg, __version__)
        self.eddn_upload = eddn_upload.EddnUploader(lambda: self.cfg, __version__)
        self.inara = inara_upload.InaraUploader(lambda: self.cfg, __version__)
        self._eddn_filter = eddn.SetFilter()
        self._eddn_messages: queue.Queue = queue.Queue(maxsize=512)
        self._cached_for: int | None = None
        self._remote_for: int | None = None
        self._remote_results: queue.Queue = queue.Queue()
        self._last_save = 0.0
        self._stop = threading.Event()
        self._settings_open = False
        self._voice_alert: str | None = None
        self._carrier_lookup: str | None = None
        self._carrier_lookup_at = 0.0
        self._route_disc_busy = False
        self._route_disc_key: tuple | None = None
        self._route_bio_busy = False
        self._route_bio_key: tuple | None = None
        self._fullscreen_warned = False
        # Лог сессии: имя файла — дата и время старта, в полночь ротация.
        # Каталог из настроек (log_dir), по умолчанию — рядом с данными.
        self.log = applog.SessionLog(applog.resolve_dir(getattr(cfg, "log_dir", "")))
        self._started_at = time.monotonic()

    def _make_remote_client(self) -> remote.RemoteClient | None:
        if not self.cfg.remote_enabled:
            return None
        return remote.RemoteClient(
            ttl=float(self.cfg.remote_ttl_sec),
            timeout=float(self.cfg.remote_timeout),
            edsm_api_key=self.cfg.edsm_api_key or "",
            edsm_commander=self.cfg.edsm_commander or "",
        )

    # ------------------------------------------------------------------ setup
    def prepare(self) -> bool:
        if self.journal_dir is None:
            # всё равно стартуем: трей + настройки позволят указать каталог
            candidates = config_mod.journal_dir_candidates()
            self.journal_dir = candidates[0] if candidates else config_mod.app_dir() / "journals"
        try:
            self.journal_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return False
        return True

    def _cleanup_leftovers(self) -> None:
        """Убрать мусор прошлых запусков и записать, что именно убрали.

        Старые загрузки обновлений, брошенные распаковки onefile в `%TEMP%` —
        всё это копилось молча. Делаем при старте (а не где-то в цикле),
        потому что именно после падения эти каталоги и остаются. Ошибки
        чистки не мешают запуску.
        """
        try:
            from . import update as update_mod
        except Exception:  # noqa: BLE001 — без чистки программа обязана работать
            return
        report: list[str] = []
        try:
            before = update_mod.leftovers()
            if before:
                update_mod.cleanup_staging()
                report.append(", ".join(f"{kind}: {count}" for kind, count in before.items()))
        except Exception as exc:  # noqa: BLE001
            self.log.error("чистка прошлых запусков не удалась", exc)
            return
        if report:
            self.log.info("убрано при старте: " + "; ".join(report))

    def load_locked_route(self) -> None:
        path = self.cfg.locked_route
        if not path:
            return
        route_path = Path(path).expanduser()
        if not route_path.exists():
            return
        try:
            self.state.route = Route.load(route_path)
            self.state.route.locked = True
            self.state.sync_route_discoverers()
        except (OSError, ValueError, KeyError):
            pass

    def start(self) -> None:
        assert self.journal_dir is not None
        self.log.start(
            f"старт EDHUD {applog.app_version()} "
            f"({applog.platform_text()}); журналы: {self.journal_dir}; "
            f"каталог логов: {self.log.directory}; pid {os.getpid()}"
        )
        self._cleanup_leftovers()
        self.load_locked_route()
        if self.demo_speed is not None:
            self.demo_player = demo.DemoPlayer(self.journal_dir, self.demo_speed)
            self.demo_player.start()
        self.watcher = JournalWatcher(
            self.journal_dir,
            self.state,
            poll_journal=self.cfg.journal_poll_sec,
            poll_status=self.cfg.status_poll_sec,
            on_event=self._on_event,
            on_status=self._on_status,
            on_catchup_done=self._on_journal_catchup,
            error_log=self.log.path or (config_mod.app_dir() / "edhud.log"),
        )
        self.watcher.start()
        if self.cfg.voice_enabled:
            self.voice.start()
        self._warm_nebulae()
        self._start_eddn()
        self._start_price_feed()

    def _start_price_feed(self) -> None:
        """Индекс цен на добычу: поток EDDN commodity (журнал Market — по событию)."""
        if not (getattr(self.cfg, "prices_eddn", True) and self.cfg.allow_network):
            return
        try:
            self.price_feed = prices.PriceFeed(self.prices)
            self.price_feed.start()
        except Exception:  # noqa: BLE001 — без цен программа работать обязана
            self.price_feed = None

    def _start_eddn(self) -> None:
        """Подписка на живой EDDN (нужен только текущий прыжок/система)."""
        if not (self.cfg.eddn_enabled and self.cfg.allow_network):
            return
        self.eddn = eddn.EddnListener(
            endpoint=self.cfg.eddn_endpoint,
            on_message=self._on_eddn_message,
            system_filter=self._eddn_filter,
        )
        self.eddn.start()

    def _on_eddn_message(self, message: dict) -> None:
        try:
            self._eddn_messages.put_nowait(message)
        except queue.Full:
            pass

    def _warm_nebulae(self) -> None:
        """Каталог туманностей нужен критериям `nebulae [...]` — качаем в фоне."""
        if not (self.cfg.nebulae_enabled and self.cfg.allow_network):
            return

        def work() -> None:
            try:
                galaxy.download_nebulae()
            except Exception:
                pass

        threading.Thread(target=work, name="edhud-nebulae", daemon=True).start()

    def _on_journal_catchup(self) -> None:
        """После replay: голос, кэш проб с координатами, снимок на диск, выгрузка на EDSM."""
        self.alerts.arm()
        self.carrier_events.arm()
        self._cached_for = None
        self.sync_system()
        self.state.persist_needed = False
        self._save_system_now()
        self.edsm.enable_live(self.journal_dir)
        errors = len(getattr(self.watcher, "errors", []) or [])
        self._log(
            f"старт: система {self.state.system.name or '—'} "
            f"({self.state.system.address or '—'}), тел {len(self.state.system.bodies)}, "
            f"файл {getattr(self.watcher, '_file', None) and self.watcher._file.name}, "
            f"ошибок чтения {errors}"
        )

    def _log(self, text: str) -> None:
        """Строка в лог сессии — чтобы «застрявшая» система была видна постфактум."""
        self.log.info(text)

    def _on_alert(self, alert: Alert) -> None:
        if alert.overlay:
            self._voice_alert = alert.overlay
        if self.cfg.voice_enabled:
            self.voice.speak(alert.text)

    def _save_system_now(self) -> None:
        if not self.state.system.address or not self.state.system.bodies:
            return
        if self.watcher is not None and self.watcher.catchup_pending:
            return
        self.store.save(self.state.system)
        self._last_save = time.time()

    def _on_event(self, event: dict) -> None:
        self.alerts.handle(event, self.state)
        self.edsm.note(event, self.state)
        self.eddn_upload.note(event, self.state)
        self.inara.note(event, self.state)
        if event.get("event") == "Market":
            pos = self.state.system.star_pos
            coords = (float(pos[0]), float(pos[1]), float(pos[2])) if pos and len(pos) == 3 else None
            if self.prices.ingest_market_event(event, coords):
                self.prices.save()
        if event.get("event") in ("FSDJump", "Location", "CarrierJump"):
            self._load_canonn(event.get("StarSystem") or self.state.system.name)
        if self.state.persist_needed:
            self.state.persist_needed = False
            self._save_system_now()
        if event.get("event") != "FSDJump":
            return
        sphere = self.state.route.source == "sphere"
        if not (self.cfg.copy_next_system or sphere) or self.overlay is None:
            return
        if self.state.route.source == "game":
            return
        hop = self.state.route.next_hop(self.state.system.name)
        if hop is not None:
            self.overlay.copy_to_clipboard(hop.system)

    def _load_canonn(self, system: str | None) -> None:
        """Чужие био-точки Canonn (prior scans) для радара — в фоне."""
        if not system or not getattr(self.cfg, "canonn_radar", True):
            return
        if not getattr(self.cfg, "allow_network", True):
            return
        if getattr(self, "_canonn_for", None) == system:
            return
        self._canonn_for = system

        def run() -> None:
            payload = canonn.fetch_system_poi(system, getattr(self.cfg, "edsm_commander", "") or "")
            points = canonn.parse_bio_points(payload)
            if points or payload is not None:
                self.state.set_canonn_bio(points)

        threading.Thread(target=run, name="edhud-canonn", daemon=True).start()

    def _on_status(self) -> None:
        self.alerts.handle_status(self.state)

    def _poll_carrier_sounds(self) -> None:
        """Переходы состояния носителя → звуки. Тихо ничего не делает выключенным."""
        tracker = getattr(self, "carrier_events", None)
        if tracker is None or not tracker.enabled:
            return
        if self.watcher is not None and self.watcher.catchup_pending:
            return
        try:
            keys = tracker.poll(self.state.carrier)
        except Exception:
            return
        for key in keys:
            self.carrier_sounds.play(key, tracker.files.get(key))

    # ------------------------------------------------------------------- loop
    def tick(self) -> None:
        # Отметка для сторожа зависаний: кадр дошёл до этого места — значит
        # главный цикл жив. Иначе сторож решит, что мы встали (см. hangwatch).
        hangwatch.beat()
        try:
            self.sync_system()
            self.collect_remote()
            self.collect_eddn()
            # кольца, которые просканировали, — в свою базу хотспотов
            self.hotspot_store.harvest(self.state)
            # тонны с поверхности (MiningRefined + lat/lon) — в базу залежей
            if self.deposit_store.absorb(self.state):
                self.deposit_store.save_if_dirty()
            # трек ТРП по участку: только на поверхности, только в ТРП
            self._track_survey()
            # остаток трития носителя переживает перезапуск (carrier.json)
            self.carrier_fuel.remember(self.state.carrier)
            # сначала дотягиваем прыжок по DepartureTime — потом звуки видят новый state
            self.state.apply_due_carrier_jump()
            # звуки карриера: готовится / прыгнул / прибыл / остыл
            self._poll_carrier_sounds()
            # статистика сессии (по файлу журнала) — раз в полминуты на диск
            self.stats.note(self.watcher.current_file if self.watcher else None, self.state)
            self._lookup_carrier_pos()
            self._lookup_route_discoverers()
            self._lookup_route_bio()
            self.autosave()
        except Exception:
            self._note_tick_error()

        # Оверлей и окно обновляются РАЗДЕЛЬНО и каждый в своём try: раньше
        # они стояли в одном блоке, и падение отрисовки HUD (например, ошибка
        # текста) не давало обновиться вкладкам Bodies/Route и автопереключению.
        self._paint_overlay()
        self._paint_window()

    def _paint_overlay(self) -> None:
        """Верхний HUD: своя ошибка не должна трогать окно и вкладки."""
        if self.overlay is None:
            return
        try:
            view = hudmodel.build_view(
                self.state,
                self.cfg,
                expanded=self.expanded,
                hint=self.hint(),
                deposit_store=self.deposit_store,
                site_store=self.site_store,
            )
            if self._voice_alert and not view.alert:
                view.alert = self._voice_alert
                self._voice_alert = None
            self.overlay.set_view(view)
            self.overlay.set_bio(hudmodel.build_bio_board(self.state))
            self.overlay.set_planet_dim(self.state.in_atmosphere)
            # на станции/авианосце HUD и био-панель не мешают
            self.overlay.set_docked(self.state.status.docked)
            # вне игры (не запущена / главное меню) — панели прячем целиком
            self.overlay.set_in_game(self.state.in_game and self._game_alive())
            # на поверхности планеты/пешком верхний дашборд приглушаем
            self.overlay.set_grounded(self.state.grounded)
            # открыто меню игры (карта, Carrier Management) — панели почти невидимы
            self.overlay.set_gui_focus(self.state.status.gui_focus, self.state.music_track)
            # exclusive мог пойматься до in_game — догоняем one-shot из тика
            self._maybe_warn_exclusive_fullscreen()
        except Exception:
            self._note_tick_error("overlay")

    def _paint_window(self) -> None:
        """Окно Summary: Bodies/Route, вкладки и автопереключение."""
        if self.mainwindow is None:
            return
        try:
            self.mainwindow.update_state(self.state)
        except Exception:
            self._note_tick_error("window")

    def _note_tick_error(self, where: str = "tick") -> None:
        """Ошибка кадра не должна останавливать окно: иначе нет ни трея, ни выхода.

        У каждой части (`tick`, `overlay`, `window`) свой лимит записи, иначе
        падение HUD «съедало» бы окно лога на 30 секунд и настоящая причина
        ошибки окна в лог бы не попала.
        """
        now = time.time()
        seen = getattr(self, "_tick_error_at", None)
        if not isinstance(seen, dict):
            seen = {}
            self._tick_error_at = seen
        if now - float(seen.get(where, 0.0)) < 30:
            return
        seen[where] = now
        try:
            import traceback

            self.log.info(f"[{where}]\n" + traceback.format_exc().rstrip())
        except Exception:  # noqa: BLE001 — диагностика не должна ронять кадр
            pass

    def _sync_local_route(self, limit: int = 60) -> None:
        """Хопы маршрута, которые уже есть в своём кэше систем: состав и «открыл я» оттуда."""
        loaded = 0
        for hop in self.state.route.hops:
            key = hop.system.lower()
            if key in self._route_local_seen:
                continue
            self._route_local_seen.add(key)
            address = hop.address or self.store.find_address(hop.system)
            cached = self.store.load(address, hop.system) if address else None
            if cached is not None:
                self.state.note_local_system(cached)
            loaded += 1
            if loaded >= limit:
                break

    def _lookup_route_discoverers(self) -> None:
        """Для хопов маршрута без первооткрывателя — спросить EDSM (пакетами)."""
        self._sync_local_route()
        if not self.cfg.allow_network or not self.cfg.remote_enabled:
            return
        if self._route_disc_busy:
            return
        pending: list[str] = []
        for hop in self.state.route.hops:
            key = hop.system.lower()
            need_disc = key not in self.state._systems_by_me and key not in self.state._discoverers
            need_stats = key not in self.state._body_stats and key not in self.state._local_stats
            if not need_disc and not need_stats:
                continue
            pending.append(hop.system)
        route_key = tuple(h.system.lower() for h in self.state.route.hops)
        if not pending:
            self._route_disc_key = route_key
            return
        if route_key == self._route_disc_key and not pending:
            return
        batch = pending[:5]
        self._route_disc_busy = True

        def work() -> None:
            results: list[tuple[str, str | None | bool, object | None]] = []
            for name in batch:
                try:
                    who, stats = remote.system_route_info(name)
                    results.append((name, who, stats))
                except Exception:
                    results.append((name, None, None))

            def apply() -> None:
                self._route_disc_busy = False
                me = self.cfg.edsm_commander or self.state.cmdr
                for name, who, stats in results:
                    if who is False:
                        self.state.note_system_discoverer(name, None, cmdr=me)
                    elif isinstance(who, str):
                        self.state.note_system_discoverer(name, who, cmdr=me)
                    if stats is not None:
                        self.state.note_system_body_stats(
                            name,
                            stars=stats.stars if not stats.missing else None,
                            planets=stats.planets if not stats.missing else None,
                            bodies=stats.bodies if not stats.missing else None,
                            missing=bool(stats.missing),
                        )
                self.state.sync_route_discoverers()
                if len(pending) <= len(batch):
                    self._route_disc_key = route_key

            self._ui(apply)

        threading.Thread(target=work, name="edhud-route-disc", daemon=True).start()

    def _lookup_route_bio(self) -> None:
        """Для хопов маршрута без spansh_bio — спросить Spansh dump (пакетами)."""
        if not self.cfg.allow_network or not self.cfg.remote_enabled:
            return
        if self._route_bio_busy:
            return
        pending: list[tuple[str, int | None]] = []
        for hop in self.state.route.hops:
            key = hop.system.lower()
            if key in self.state._bio_stats or hop.spansh_bio is not None:
                continue
            if hop.address is None:
                continue
            pending.append((hop.system, hop.address))
        route_key = tuple(h.system.lower() for h in self.state.route.hops)
        if not pending:
            self._route_bio_key = route_key
            return
        batch = pending[:5]
        self._route_bio_busy = True

        def work() -> None:
            from . import biosearch

            results: list[tuple[str, int | None]] = []
            for name, address in batch:
                try:
                    count = biosearch.system_bio_signals(address, name)
                except Exception:
                    count = None
                results.append((name, count))

            def apply() -> None:
                self._route_bio_busy = False
                for name, count in results:
                    if count is None:
                        continue
                    self.state.note_system_bio(name, count)
                if len(pending) <= len(batch):
                    self._route_bio_key = route_key

            self._ui(apply)

        threading.Thread(target=work, name="edhud-route-bio", daemon=True).start()

    def _lookup_carrier_pos(self) -> None:
        """CarrierLocation/прыжок носителя без StarPos — координаты с EDSM/Spansh."""
        self.state.apply_due_carrier_jump()
        if not self.state.carrier_pos_pending:
            return
        name = self.state.carrier.system
        address = self.state.carrier.address
        if self.state.carrier.star_pos is None and address is not None:
            # сразу показываем приблизительное расстояние по id64: система, куда прыгнул
            # карриер, может быть ни в EDSM, ни в Spansh (там никто не был)
            self.state.set_carrier_pos_approx(galaxy.id64_position(address))
        if not self.cfg.allow_network:
            return
        if not name and address is None:
            return
        key = (name or "").lower() or str(address)
        now = time.time()
        if key == self._carrier_lookup and now - self._carrier_lookup_at < 45:
            return
        self._carrier_lookup = key
        self._carrier_lookup_at = now

        def work() -> None:
            try:
                pos = remote.system_coordinates(name, address=address)
            except Exception:  # сеть недоступна — повторим по таймауту, не штормом
                pos = None

            def apply() -> None:
                current = (self.state.carrier.system or "").lower()
                same_name = bool(name) and current == name.lower()
                same_addr = (
                    address is not None
                    and self.state.carrier.address is not None
                    and int(address) == int(self.state.carrier.address)
                )
                if not (same_name or same_addr):
                    self._carrier_lookup = None
                    return
                if not pos:
                    # ключ НЕ сбрасываем: иначе следующий тик (5 раз в секунду)
                    # снова стартует поток с сетевым запросом — шторм потоков.
                    # Повтор будет через 45 с по гейту выше.
                    self._carrier_lookup_at = time.time()
                    return
                self.state.carrier.star_pos = pos
                self.state.carrier.pos_approx = False
                self.state.carrier_pos_pending = False
                self.state._remember_star(self.state.carrier.address, self.state.carrier.system, pos)

            self._ui(apply)

        threading.Thread(target=work, name="edhud-carrier-pos", daemon=True).start()

    def hint(self) -> str | None:
        hints: list[str] = []
        if self.state.legacy:
            hints.append(t("hint.legacy"))
        if (
            self.overlay is not None
            and self.cfg.warn_fullscreen
            and getattr(self.overlay, "fullscreen", None) is True
        ):
            hints.append(t("hint.fullscreen"))
        return " · ".join(hints) if hints else None

    def _on_exclusive_fullscreen(self, state: bool | None) -> None:
        """Сброс сессии при выходе; вход — попытка one-shot (см. _maybe_warn_exclusive)."""
        if state is not True:
            self._fullscreen_warned = False
            return
        self._maybe_warn_exclusive_fullscreen()

    def _maybe_warn_exclusive_fullscreen(self) -> None:
        """Один раз за сессию exclusive: трей + голос (оверлей в exclusive не виден)."""
        if self._fullscreen_warned or not self.cfg.warn_fullscreen:
            return
        if self.overlay is None or getattr(self.overlay, "fullscreen", None) is not True:
            return
        if not (self.state.in_game and self._game_alive()):
            return
        self._fullscreen_warned = True
        if self.tray is not None:
            try:
                self.tray.notify(t("tray.fullscreen_title"), t("tray.fullscreen_body"))
            except Exception:
                pass
        if self.cfg.voice_enabled:
            try:
                self.voice.speak(t("voice.fullscreen_borderless"))
            except Exception:
                pass

    def sync_system(self) -> None:
        """Кэш своих систем + запуск догрузки от других командиров."""
        address = self.state.system.address
        if not address or address == self._cached_for:
            return
        cached = self.store.load(address, self.state.system.name)
        if cached is not None:
            # merge, не setdefault: журнал уже создал тело без sample_pos
            self.state.system.merge_from(cached)
        self._cached_for = address
        self._eddn_filter.update(
            names={self.state.system.name} if self.state.system.name else set(),
            addresses={address},
        )
        self._start_remote(address, self.state.system.name)

    def _start_remote(self, address: int, name: str | None) -> None:
        if self.remote_client is None or not name:
            return
        if self.state.legacy and not self.cfg.remote_in_legacy:
            return  # EDSM — только Live; в Legacy догрузка отключена
        if self._remote_for == address:
            return
        self._remote_for = address

        def work() -> None:
            try:
                result = self.remote_client.fetch(name, address)
            except Exception:
                result = None
            if result is not None:
                self._remote_results.put(result)

        threading.Thread(target=work, name="edhud-remote", daemon=True).start()

    def _game_alive(self) -> bool:
        """Игра действительно запущена: Status.json обновляется каждую секунду.

        Журнал заканчивается `Shutdown` только при аккуратном выходе, поэтому
        `game_running` из одного журнала врёт; свежесть Status.json — надёжнее.
        """
        if self.demo_speed is not None:
            return True
        watcher = getattr(self, "watcher", None)
        mtime = watcher.status_mtime if watcher is not None else 0.0
        if not mtime:
            return False
        return (time.time() - mtime) < GAME_ALIVE_SEC

    def collect_remote(self) -> None:
        while True:
            try:
                result = self._remote_results.get_nowait()
            except queue.Empty:
                return
            current = self.state.system.address
            if current and result.address and result.address != current:
                continue  # система уже сменилась
            added = remote.merge_into_system(self.state.system, result)
            who = _system_discoverer_from_remote(result)
            if who and self.state.system.name:
                self.state.note_system_discoverer(
                    self.state.system.name,
                    who,
                    cmdr=self.cfg.edsm_commander or self.state.cmdr,
                )
            if added:
                self.store.save(self.state.system)

    def collect_eddn(self) -> None:
        """Применяет сообщения EDDN к текущей системе (только в главном потоке)."""
        changed = False
        while True:
            try:
                message = self._eddn_messages.get_nowait()
            except queue.Empty:
                break
            if remote.apply_eddn(self.state.system, message):
                changed = True
        if changed:
            self.store.save(self.state.system)

    def _track_survey(self) -> None:
        """Записать точку трека ТРП в участок, если командир действительно едет.

        Требования те же, что у игры для записи трека: ТРП, поверхность
        (есть широта/долгота), не открыто меню (`GuiFocus`), не прыжок.
        Участок берётся по цели PML из `Status.json`; если цели нет —
        единственный известный участок этого тела с записанным центром.
        """
        state = self.state
        status = state.status
        store = self.site_store
        store.current_body_id = status.body_id or state.current_body_id
        if not status.srv or not status.has_lat_long or status.supercruise or status.docked:
            if self.track_recorder.recording:
                self.track_recorder.stop()
                self._save_sites(force=True)
            return
        if status.gui_focus:
            return
        site = store.ensure_from_status(state)
        if site is None or not site.center:
            if self.track_recorder.recording:
                self.track_recorder.gap()
            return
        if not self.track_recorder.start(site):
            return
        radius = float(status.planet_radius or 0.0) or float(site.center.get("radius") or 0.0)
        if self.track_recorder.feed(float(status.lat), float(status.lon), radius):
            self._save_sites()

    def _save_sites(self, *, force: bool = False) -> None:
        """Сохранять трек не чаще раза в `SAVE_INTERVAL`, иначе — по требованию."""
        now = time.time()
        if not self.site_store.dirty:
            return
        if not force and now - self._sites_saved_at < SAVE_INTERVAL:
            return
        if self.site_store.save():
            self._sites_saved_at = now

    def autosave(self) -> None:
        if self.watcher is not None and self.watcher.catchup_pending:
            return
        now = time.time()
        if now - self._last_save < SAVE_INTERVAL:
            return
        if self.state.system.address and self.state.system.bodies:
            self.store.save(self.state.system)
            self._last_save = now

    # -------------------------------------------------------------------- UI
    def _ui(self, fn) -> None:
        """Выполнить действие в потоке tkinter."""
        if self.overlay is None:
            return
        try:
            self.overlay.root.after(0, fn)
        except Exception:
            fn()

    def _start_overlay(self) -> None:
        from .overlay import Overlay

        self.overlay = Overlay(
            self.cfg,
            on_expanded=self.toggle_expanded,
            on_click_through=self.toggle_click_through,
            on_visible=self.toggle_visible,
            on_quit=self.request_quit,
            on_settings=self.open_settings,
            system_name_provider=lambda: self.state.system.name,
            system_address_provider=lambda: self.state.system.address,
            carrier_system_provider=lambda: self.state.carrier.system,
            on_copy_carrier=self.copy_system_name,
            on_fullscreen=self._on_exclusive_fullscreen,
        )
        bindings = {
            0x77: lambda: self._ui(self.toggle_expanded),  # F8
            0x78: lambda: self._ui(self.toggle_click_through),  # F9
            0x79: lambda: self._ui(self.toggle_visible),  # F10
            0x7A: lambda: self._ui(self.reset_bio_view),  # F11
            0x7B: lambda: self._ui(self.request_quit),  # F12
        }
        self.hotkeys = Hotkeys(bindings)
        self.hotkeys.start()
        from .mainwindow import MainWindow

        self.extensions = extensions.load(self)
        self.mainwindow = MainWindow(
            self.overlay.root,
            extensions=self.extensions,
            cfg=self.cfg,
            belt_store=self.belt_store,
            hotspot_store=self.hotspot_store,
            deposit_store=self.deposit_store,
            site_store=self.site_store,
            spansh_index=self.spansh_index if self.cfg.spansh_db else None,
            price_index=self.prices,
            system_store=self.store,
            on_copy_system=self.copy_system_name,
            on_copy_carrier=self.copy_system_name,
            on_plot_to_carrier=self.plot_route_to_carrier,
            on_load_sphere_route=self.load_sphere_route,
            on_load_carrier_route=self.load_carrier_route,
            on_persist_carrier_route=self.persist_carrier_route,
        )
        self.mainwindow.apply_look(self.cfg)
        self.mainwindow.show()
        self.restore_carrier_route()
        self._start_tray()

    def _start_tray(self) -> None:
        from . import __version__

        self.tray = tray.TrayIcon(
            on_command=self._on_tray_command,
            tip=t("tray.tip", version=__version__),
            state_provider=self._tray_state,
        )
        self.tray.start()

    def _tray_state(self) -> dict:
        visible = True
        if self.overlay is not None:
            visible = bool(getattr(self.overlay, "_visible", True))
        main_visible = bool(
            self.mainwindow is not None and getattr(self.mainwindow, "_visible", False)
        )
        return {
            "visible": visible,
            "main_visible": main_visible,
            "expanded": self.expanded,
            "click_through": bool(self.cfg.click_through),
        }

    def _on_tray_command(self, command_id: int) -> None:
        # из потока трея — в UI
        mapping = {
            tray.ID_TOGGLE_VISIBLE: self.toggle_visible,
            tray.ID_TOGGLE_MAIN: self.toggle_mainwindow,
            tray.ID_TOGGLE_EXPANDED: self.toggle_expanded,
            tray.ID_TOGGLE_CLICK: self.toggle_click_through,
            tray.ID_BIO_OVERVIEW: self.reset_bio_view,
            tray.ID_OPEN_SPANSH: self.open_spansh_system,
            tray.ID_OPEN_EDSM: self.open_edsm_system,
            tray.ID_OPEN_MAP: self.open_spansh_map,
            tray.ID_SETTINGS: self.open_settings,
            tray.ID_CHECK_UPDATE: lambda: self.check_updates(interactive=True),
            tray.ID_OPEN_CONFIG: self.open_config_folder,
            tray.ID_QUIT: self.request_quit,
        }
        action = mapping.get(command_id)
        if action:
            self._ui(action)

    def toggle_mainwindow(self) -> None:
        if self.mainwindow is not None:
            self.mainwindow.toggle()

    def toggle_expanded(self) -> None:
        self.expanded = not self.expanded
        self.cfg.expanded = self.expanded

    def reset_bio_view(self) -> None:
        """F11: вернуть панель био к сводке всех планет системы."""
        self.state.reset_bio_overview()
        if self.overlay is not None:
            self.overlay.set_bio(hudmodel.build_bio_board(self.state))

    def toggle_click_through(self) -> None:
        self.cfg.click_through = not self.cfg.click_through
        if self.overlay is not None:
            self.overlay.cfg.click_through = self.cfg.click_through
            self.overlay._apply_click_through()
            if self.overlay._view is not None:
                self.overlay._draw(self.overlay._view)

    def toggle_visible(self) -> None:
        if self.overlay is not None:
            self.overlay.toggle_visible()

    def open_spansh_system(self) -> None:
        address = self.state.system.address
        name = self.state.system.name
        if address:
            url = f"https://spansh.co.uk/system/{int(address)}"
        elif name:
            url = f"https://spansh.co.uk/system/{quote(str(name))}"
        else:
            url = "https://spansh.co.uk/"
        webbrowser.open(url)

    def open_edsm_system(self) -> None:
        name = self.state.system.name
        if name:
            url = f"https://www.edsm.net/en/system?systemName={quote(str(name))}"
        else:
            url = "https://www.edsm.net/"
        webbrowser.open(url)

    def open_spansh_map(self) -> None:
        webbrowser.open("https://spansh.co.uk/plotter")

    def copy_system_name(self, name: str | None = None) -> None:
        """Скопировать имя системы в буфер (двойной клик по заголовку / карриеру)."""
        text = (name or "").strip()
        if not text:
            return
        if self.overlay is not None:
            self.overlay.copy_to_clipboard(text)
        elif self.mainwindow is not None:
            self.mainwindow._copy_text(text)

    def load_sphere_route(self, tour) -> int:
        """Обход шара → залоченный маршрут EDHUD; следующая система сразу в буфер.

        Прокладки в игре нет: следующую цель вставляют в поиск карты галактики.
        Возвращает число систем в маршруте (0 — нечего грузить).
        """
        route = Route.from_sphere(tour or [])
        if len(route.hops) < 2:
            return 0
        self.state.route = route
        self.state.sync_route_discoverers()
        self.state.view_tab = "route"
        hop = route.next_hop(self.state.system.name)
        if hop is not None:
            self.copy_system_name(hop.system)
        return len(route.hops)

    def load_carrier_route(self, route) -> int:
        """Маршрут флотоносца (Spansh FC) → залоченный Route/HUD + следующая в буфер."""
        if route is None or len(getattr(route, "hops", []) or []) < 2:
            return 0
        self.state.route = route
        self.state.route.locked = True
        self.state.sync_route_discoverers()
        self.state.view_tab = "route"
        # для носителя «следующая» — относительно системы носителя, иначе корабля
        here = self.state.carrier.system or self.state.system.name
        hop = route.next_hop(here)
        if hop is not None:
            self.copy_system_name(hop.system)
        if self.mainwindow is not None:
            try:
                self.mainwindow.nb.select(self.mainwindow.tab_route)
            except Exception:
                pass
        return len(route.hops)

    def persist_carrier_route(self, payload: dict | None) -> None:
        """Диск: активный маршрут вкладки Carrier route (или очистка после финиша)."""
        from . import carrierroute

        if payload is None:
            carrierroute.clear_carrier_route_persist()
            return
        carrierroute.save_carrier_route_persist(payload)

    def restore_carrier_route(self) -> None:
        """После старта вернуть незавершённый маршрут носителя в таблицу."""
        from . import carrierroute

        if self.mainwindow is None:
            return
        tab = getattr(self.mainwindow, "carrier_tab", None)
        if tab is None:
            return
        data = carrierroute.load_carrier_route_persist()
        if not data:
            return
        parsed = carrierroute.CarrierRouteResult.from_persist(data)
        if parsed is None:
            carrierroute.clear_carrier_route_persist()
            return
        if carrierroute.carrier_reached_destination(
            parsed.jumps,
            system=self.state.carrier.system,
            address=self.state.carrier.address,
        ):
            carrierroute.clear_carrier_route_persist()
            return
        tab.restore(data)
        tab.set_state(self.state)

    def plot_route_to_carrier(self) -> None:
        """Маршрут Spansh до карриера в EDHUD (не прокладка в игре; из шапки убран)."""
        start = self.state.system.name
        target = self.state.carrier.system
        if not start or not target:
            self._voice_alert = t("voice.no_route")
            return
        if start.lower() == target.lower():
            self._voice_alert = t("voice.carrier_here")
            return
        if not self.cfg.allow_network:
            self._voice_alert = t("voice.offline")
            return
        if getattr(self, "_plot_busy", False):
            return
        self._plot_busy = True
        self._voice_alert = t("voice.plotting", target=target)
        if self.mainwindow is not None:
            try:
                self.mainwindow.route_info.configure(text=t("win.plotting", target=target))
                self.mainwindow.nb.select(self.mainwindow.tab_route)
            except Exception:
                pass

        def work() -> None:
            error = None
            route = None
            try:
                # 50 ly — типичный исследовательский прыжок; длинные «ноги» = нейтронки Spansh
                route = spansh.plot_route(start, target, range_ly=50.0, efficiency=60.0)
            except Exception as exc:
                error = str(exc)

            def apply() -> None:
                self._plot_busy = False
                if route is not None and route.hops:
                    self.state.route = route
                    self.state.route.locked = True
                    self.state.sync_route_discoverers()
                    self.state.view_tab = "route"
                    jumps = route.total_jumps
                    self._voice_alert = t(
                        "voice.plotted", count=len(route.hops), jumps=jumps
                    )
                else:
                    self._voice_alert = t("voice.plot_fail", error=error or t("voice.empty"))
                    if self.mainwindow is not None:
                        try:
                            self.mainwindow.route_info.configure(
                                text=t("win.plot_fail", error=error or t("voice.empty"))
                            )
                        except Exception:
                            pass

            self._ui(apply)

        threading.Thread(target=work, name="edhud-plot-carrier", daemon=True).start()

    def open_config_folder(self) -> None:
        path = config_mod.app_dir()
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except OSError:
            webbrowser.open(path.as_uri())

    def open_settings(self) -> None:
        if self._settings_open or self.overlay is None:
            return
        from .settings import SettingsDialog

        self._settings_open = True

        def on_saved(cfg: Config) -> None:
            self.cfg = cfg
            self._apply_settings()

        def on_close() -> None:
            self._settings_open = False

        dlg = SettingsDialog(
            self.overlay.root,
            self.cfg,
            on_saved=on_saved,
            on_live=self._apply_window_layout,
            on_check_updates=lambda parent: self.check_updates(interactive=True, parent=parent),
            stats=self.stats,
        )
        dlg.win.bind("<Destroy>", lambda e: on_close() if e.widget is dlg.win else None)

    def _apply_window_layout(self, cfg: Config | None = None) -> None:
        """Позиции и прозрачность окон — сразу из настроек / стрелок."""
        if cfg is not None:
            self.cfg = cfg
        if self.overlay is not None:
            self.overlay.cfg = self.cfg
            try:
                self.overlay.move_to(self.cfg.overlay_x, self.cfg.overlay_y)
                self.overlay.apply_opacity()
                self.overlay.bio.cfg = self.cfg
                self.overlay.bio.move_to(self.cfg.bio_x, self.cfg.bio_y)
                self.overlay.bio.apply_opacity()
            except Exception:
                pass
        if self.mainwindow is not None:
            self.mainwindow.cfg = self.cfg
            self.mainwindow.set_spansh_index(self.spansh_index if self.cfg.spansh_db else None)
            try:
                self.mainwindow.move_to(self.cfg.main_x, self.cfg.main_y)
                self.mainwindow.apply_opacity()
            except Exception:
                pass

    def _apply_settings(self) -> None:
        """Применить сохранённые настройки на лету."""
        self.remote_client = self._make_remote_client()
        new_journal = self.cfg.resolved_journal_dir()
        if new_journal and new_journal != self.journal_dir:
            self.journal_dir = new_journal
            if self.watcher is not None:
                self.watcher.stop()
                self.alerts.armed = False
                self.watcher = JournalWatcher(
                    self.journal_dir,
                    self.state,
                    poll_journal=self.cfg.journal_poll_sec,
                    poll_status=self.cfg.status_poll_sec,
                    on_event=self._on_event,
                    on_catchup_done=self._on_journal_catchup,
                    error_log=self.log.path or (config_mod.app_dir() / "edhud.log"),
                )
                self.watcher.start()
        self.alerts.configure(self.cfg)
        self.carrier_events.configure(self.cfg)
        apply_config_language(self.cfg.language)
        self.voice.rate = int(self.cfg.voice_rate or 0)
        self.voice.lang = language()
        if self.cfg.voice_enabled:
            self.voice.start()
        if self.overlay is not None:
            self.overlay.cfg = self.cfg
            try:
                self.overlay.apply_opacity()
                self.overlay.bio.cfg = self.cfg
                self.overlay.bio.apply_opacity()
            except Exception:
                pass
            self.overlay._apply_click_through()
            self.overlay._place_window()
            if self.cfg.bio_x is not None or self.cfg.bio_y is not None:
                self.overlay.bio.move_to(self.cfg.bio_x, self.cfg.bio_y)
            self.overlay.refresh_look()
            self.overlay.rebuild_menu()
        if self.mainwindow is not None:
            self.mainwindow.apply_look(self.cfg)
        self._apply_window_layout()
        # EDDN: перезапуск при смене флага
        want_eddn = bool(self.cfg.eddn_enabled and self.cfg.allow_network)
        if want_eddn and self.eddn is None:
            self._start_eddn()
        elif not want_eddn and self.eddn is not None:
            self.eddn.stop()
            self.eddn = None

    def check_updates(self, interactive: bool = False, parent=None) -> None:
        """Проверка релиза GitHub. В авторежиме молчит, если новой версии нет."""
        if self._update_busy or self.overlay is None:
            return
        self._update_busy = True
        owner = parent

        def work() -> None:
            from . import update as upd

            try:
                info = upd.check()
            except Exception as exc:
                info = upd.UpdateInfo(current=upd.current_version(), error=str(exc))

            def show() -> None:
                self._update_busy = False
                self._present_update(info, interactive, owner)

            self._ui(show)

        threading.Thread(target=work, name="edhud-update-check", daemon=True).start()

    def _present_update(self, info, interactive: bool, parent) -> None:
        from tkinter import messagebox

        from . import update as upd

        host = parent if parent is not None else (self.overlay.root if self.overlay else None)
        if info.error:
            if interactive:
                messagebox.showerror("EDHUD", t("update.error", error=info.error), parent=host)
            return
        if not info.available:
            if interactive:
                messagebox.showinfo("EDHUD", t("update.none", current=info.current), parent=host)
            return
        notes = (info.notes or "").strip()
        if len(notes) > 700:
            notes = notes[:700].rstrip() + "…"
        if not messagebox.askyesno(
            t("update.title"),
            t("update.available", latest=info.latest, current=info.current, notes=notes or "—"),
            parent=host,
        ):
            return
        if upd.install_kind() == "source":
            if messagebox.askyesno("EDHUD", t("update.source"), parent=host):
                webbrowser.open(info.url or upd.RELEASE_PAGE)
            return
        if not info.asset_url:
            messagebox.showerror("EDHUD", t("update.no_asset", latest=info.latest), parent=host)
            return
        self._download_update(info, host)

    def _download_update(self, info, parent) -> None:
        import tkinter as tk
        from tkinter import messagebox, ttk

        from . import update as upd

        win = tk.Toplevel(parent)
        win.title(f"{t('update.title')} — {info.asset_name or 'EDHUD'}")
        icon.apply_icon(win)
        # окно обычное: с заголовком, рамкой, его можно тянуть и увеличивать
        try:
            win.overrideredirect(False)
            win.attributes("-toolwindow", False)
        except tk.TclError:
            pass
        win.resizable(True, True)
        win.minsize(430, 180)
        win.attributes("-topmost", True)
        if parent is not None:
            try:
                win.transient(parent)
            except tk.TclError:
                pass

        body = ttk.Frame(win, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(
            body, text=t("update.downloading", name=info.asset_name or "EDHUD"), justify="left"
        ).pack(anchor="w")
        bar = ttk.Progressbar(body, mode="indeterminate", maximum=100)
        bar.pack(fill="x", pady=(10, 8))
        bar.start(14)
        detail = ttk.Label(body, text=t("update.starting"), justify="left")
        detail.pack(anchor="w")
        warn = ttk.Label(body, text="", foreground="#c04000", wraplength=400, justify="left")
        warn.pack(anchor="w", pady=(8, 0))
        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(12, 0))
        self._update_state = {
            "done": 0,
            "total": 0,
            "started": time.monotonic(),
            "last": time.monotonic(),
            "cancel": False,
            "finished": False,
        }
        state = self._update_state
        cancel_button = ttk.Button(buttons, text=t("update.cancel"), command=lambda: ask_cancel())
        cancel_button.pack(side="right")

        def paint() -> None:
            done = int(state["done"])
            total = int(state["total"])
            elapsed = max(0.0, time.monotonic() - float(state["started"]))
            speed = upd.speed_bps(done, elapsed)
            if total:
                if str(bar.cget("mode")) != "determinate":
                    bar.stop()
                    bar.configure(mode="determinate")
                bar["value"] = min(100.0, done * 100.0 / total)
                text = t(
                    "update.progress_total",
                    done=upd.format_bytes(done),
                    total=upd.format_bytes(total),
                )
            else:
                text = t("update.progress", done=upd.format_bytes(done))
            if speed:
                text += " · " + t("update.speed", speed=upd.format_bytes(int(speed)))
            text += " · " + t("update.elapsed", sec=int(elapsed))
            try:
                detail.configure(text=text)
            except tk.TclError:
                pass

        def progress(done: int, total: int) -> None:
            state["done"] = done
            state["total"] = total or 0
            state["last"] = time.monotonic()
            self._ui(paint)

        def step(key: str) -> None:
            text = t(f"update.step_{key}") if key else ""
            self._ui(lambda: warn.configure(text=text))

        def tick() -> None:
            """Раз в секунду: если данные не приходят — пишем, что сервер молчит."""
            if state["finished"]:
                return
            idle = time.monotonic() - float(state["last"])
            if not state["cancel"]:
                if idle >= 15:
                    warn.configure(text=t("update.stalled", sec=int(idle)))
                elif warn.cget("text"):
                    warn.configure(text="")
            try:
                win.after(1000, tick)
            except tk.TclError:
                pass

        def ask_cancel() -> None:
            if state["finished"]:
                return
            if not messagebox.askyesno("EDHUD", t("update.cancel_ask"), parent=win):
                return
            state["cancel"] = True
            cancel_button.configure(state="disabled")
            warn.configure(text=t("update.cancelling"))

        def finish() -> None:
            state["finished"] = True
            try:
                bar.stop()
                win.destroy()
            except tk.TclError:
                pass

        def work() -> None:
            try:
                payload = upd.stage_update(
                    info,
                    progress=progress,
                    cancel=lambda: bool(state["cancel"]),
                    status=step,
                )
                upd.spawn_helper(payload)
            except upd.UpdateCancelled:
                def cancelled() -> None:
                    finish()
                    messagebox.showinfo("EDHUD", t("update.cancelled"), parent=parent)

                self._ui(cancelled)
                return
            except Exception as exc:
                def fail() -> None:
                    finish()
                    messagebox.showerror("EDHUD", t("update.failed", error=exc), parent=parent)

                self._ui(fail)
                return

            def restart() -> None:
                # Подменщик уже ждёт наш выход. Диалог «Ок» держал процесс
                # живым, а после кнопки окно закрывалось и никто его не поднимал.
                try:
                    warn.configure(text="")
                    detail.configure(text=t("update.restarting"))
                    win.update_idletasks()
                except tk.TclError:
                    pass
                self._exit_for_update()

            self._ui(restart)

        win.protocol("WM_DELETE_WINDOW", ask_cancel)
        _place_update_window(win, parent)
        win.after(1000, tick)
        threading.Thread(target=work, name="edhud-update-download", daemon=True).start()

    def _exit_for_update(self) -> None:
        """Отпустить exe сразу. Подменщик сам подменит файлы и запустит EDHUD."""
        self._stop.set()
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:
                pass
        try:
            self.voice.stop()
        except Exception:
            pass
        os._exit(0)

    def request_quit(self) -> None:
        """Корректный выход: остановить потоки и закрыть окно tkinter."""
        self._stop.set()
        if self.tray is not None:
            self.tray.stop()
        self.voice.stop()
        if self.mainwindow is not None:
            try:
                self.mainwindow.destroy()
            except Exception:
                pass
        if self.overlay is not None:
            try:
                self.overlay.root.after(0, self.overlay.destroy)
            except Exception:
                self.overlay.destroy()

    def run(self) -> int:
        if not self.prepare():
            print(t("app.no_journal"))
            print(t("app.no_journal_2"))
            print(t("app.no_journal_3"))
            return 2
        if self.ui == "tui":
            self.start()
            try:
                run_tui(self.state, self.cfg, expanded=self.expanded)
            finally:
                self.shutdown()
            return 0

        self._start_overlay()
        self.start()
        assert self.overlay is not None

        def loop() -> None:
            if self._stop.is_set():
                return
            self.tick()
            if self.overlay is not None and not self._stop.is_set():
                self.overlay.root.after(200, loop)

        loop()
        if (
            str(getattr(self.cfg, "update_check", "auto") or "auto") != "manual"
            and os.environ.get("EDHUD_SKIP_UPDATE") != "1"
        ):
            self.overlay.root.after(4000, lambda: self.check_updates(interactive=False))
        try:
            self.overlay.run()
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()
        return 0

    def shutdown(self) -> None:
        self._stop.set()
        extensions.stop_all(self.extensions)
        # дописать найденные системы каталога: следующий запуск пойдёт без сети
        try:
            from . import syscatalog

            syscatalog.save()
        except Exception:
            pass
        if self.watcher is not None:
            self.watcher.stop()
        if self.demo_player is not None:
            self.demo_player.stop()
        if self.eddn is not None:
            self.eddn.stop()
        if self.price_feed is not None:
            self.price_feed.stop()
        if self.hotkeys is not None:
            self.hotkeys.stop()
        if self.tray is not None:
            self.tray.stop()
        self.voice.stop()
        if getattr(self, "carrier_sounds", None) is not None:
            self.carrier_sounds.stop()
        if self.mainwindow is not None:
            try:
                self.mainwindow.destroy()
            except Exception:
                pass
        if self.state.system.address and self.state.system.bodies:
            self.store.save(self.state.system)
        # последний отрезок трека ТРП: он сохраняется не чаще раза в
        # SAVE_INTERVAL, и без этой записи терялись последние секунды езды
        try:
            self.track_recorder.stop()
            if self.site_store.dirty:
                self.site_store.save()
        except Exception:
            pass
        # последний снимок статистики сессии
        self.stats.note(self.watcher.current_file if self.watcher else None, self.state, save_interval=0)
        # Настройки сохраняем ТОЛЬКО если приложение владеет конфигом.
        # Раньше тесты (App(...) + shutdown()) писали дефолты в настоящий
        # %LOCALAPPDATA%\EliteDangerousHUD\config.json и стирали настройки.
        if getattr(self, "owns_config", True):
            try:
                self.cfg.save()
            except OSError:
                pass
        # Последняя строка лога: по ней видно, что выход был штатным, а не
        # падением. Без неё «само закрылось» не отличить от «нажали Выйти».
        try:
            self.log.close(
                f"корректный выход: работали {applog.uptime_text(time.monotonic() - self._started_at)}, "
                f"система {self.state.system.name or '—'}"
            )
        except Exception:  # noqa: BLE001 — выход не должен падать из-за лога
            pass


def dump(journal_dir: str | Path) -> list[str]:
    """Печатает текущее состояние HUD по журналам (без окна)."""
    from .journal import load_snapshot

    state = load_snapshot(Path(journal_dir))
    cfg = Config()
    view = hudmodel.build_view(state, cfg, expanded=True)
    lines = [
        f"командир: {state.cmdr or '—'} · корабль: {state.ship or '—'}",
        f"система: {state.system.name or '—'} ({state.system.address or '—'}), тел: {len(state.system.bodies)}",
        "",
    ]
    return lines + view.plain()
