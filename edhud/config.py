# Edited by nc.ai 0.8.8.0 on macbook 2026-10-17 20:13:17
# Edited by nc.ai 1.2.11 on Papasha 2026-11-14 17:42:54
"""Конфигурация приложения и пути к данным/журналам.

Логика поиска каталога журналов повторяет то, что делает EDMarketConnector
(config/windows.py: FOLDERID_SavedGames / "Frontier Developments" / "Elite Dangerous"),
с добавлением macOS/Linux (Proton) вариантов.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

APP_NAME = "EDHUD"
RELEASES_URL = "https://github.com/PTah/edhub/releases"
README_URL = "https://github.com/PTah/edhub#readme"

# Прозрачность верхнего HUD и панели био, когда в игре открыто меню (карта,
# сервисы станции, управление авианосцем): почти невидимо, но окно живо.
MENU_ALPHA = 0.10

# Тёмная палитра оверлея и окна. row/sel — таблица тел, ink/paper — ячейка PML.
DARK_COLORS: dict[str, str] = {
    "bg": "#05070a",
    "panel": "#0b1018",
    "fg": "#ff7100",
    "dim": "#7a5220",
    "text": "#e6e6e6",
    "muted": "#8a94a6",
    "accent": "#54dfed",
    "ok": "#7ddb6a",
    "warn": "#ffd24a",
    "gold": "#ffd700",
    "bad": "#ff5f56",
    "shadow": "#000000",
    "row": "#161616",
    "sel": "#2a1a0a",
    "ink": "#000000",
    "paper": "#f2f2f2",
}

LIGHT_COLORS: dict[str, str] = {
    "bg": "#f4f1ea",
    "panel": "#fffdf8",
    "fg": "#c2410c",
    "dim": "#a8a29e",
    "text": "#1c1917",
    "muted": "#57534e",
    "accent": "#0e7490",
    "ok": "#15803d",
    "warn": "#a16207",
    "gold": "#8a6d00",
    "bad": "#b91c1c",
    "shadow": "#000000",
    "row": "#ffffff",
    "sel": "#ffedd5",
    "ink": "#000000",
    "paper": "#e7e5e4",
}

DEFAULT_COLORS: dict[str, str] = DARK_COLORS

THEMES = {"dark": DARK_COLORS, "light": LIGHT_COLORS}


def palette(name: str | None) -> dict[str, str]:
    """Полная палитра темы. Неизвестное имя — тёмная."""
    source = THEMES.get(name or "", DARK_COLORS)
    return dict(source)


def app_dir() -> Path:
    """Каталог для настроек и кэша."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        return base / "EliteDangerousHUD"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "EliteDangerousHUD"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "edhud"


def data_dir() -> Path:
    """Каталог с вендоренными данными (bio-criteria, регионы, кодекс)."""
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle) / "data"
    return Path(__file__).resolve().parent.parent / "data"


def config_path() -> Path:
    return app_dir() / "config.json"


def write_json_atomic(path: Path, payload, *, indent: int | None = 1) -> bool:
    """Записать JSON так, чтобы сбой не оставил полфайла.

    Игра и наши базы (`deposits.json`, `sites.json`, `stats.json`) пишутся
    целиком на каждом изменении. `write_text` при падении процесса или
    заполненном диске оставляет обрезанный JSON — и весь накопленный каталог
    пропадает. Пишем во временный файл рядом и подменяем одним `replace`,
    который на NTFS атомарен.
    """
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        text = json.dumps(payload, ensure_ascii=False, indent=indent, allow_nan=False)
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
        return True
    except (OSError, ValueError, TypeError):
        # временный файл не должен копиться рядом с базой
        try:
            Path(str(target) + ".tmp").unlink()
        except OSError:
            pass
        return False


# ------------------------------------------------------------------ бэкапы
# Сколько последних версий настроек держим. Каталог — `cfg_backup` рядом с
# config.json, то есть в рабочей папке приложения.
CFG_BACKUPS = 7
BACKUP_DIRNAME = "cfg_backup"
# Ключи, изменение которых НЕ создаёт новый бэкап: чистый шум от перетаскивания
# окна и правки ширины колонок. Конфиг сохраняется на каждое такое изменение
# (каждые 400 мс), поэтому без фильтра семь слотов вытеснились бы за секунды.
COSMETIC_KEYS = (
    "main_geometry",
    "main_x",
    "main_y",
    "settings_geometry",
    "bodies_columns",
    "route_columns",
    "sphere_columns",
    "mining_columns",
    "carrier_columns",
    "bodies_sort",
    "bodies_sort_desc",
)


def backup_dir(path: Path | None = None) -> Path:
    """Каталог бэкапов настроек рядом с конфигом."""
    return (path or config_path()).parent / BACKUP_DIRNAME


def _backup_names() -> list[str]:
    return [f"config-{index}.json" for index in range(CFG_BACKUPS)]


def _parse_config(raw: bytes) -> dict | None:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _essential(data: dict | None) -> dict | None:
    """Настройки без «косметики»: по ним видно, изменилось ли что-то по сути."""
    if not isinstance(data, dict):
        return None
    picked: dict = {}
    for key, value in data.items():
        if key in COSMETIC_KEYS:
            continue
        if isinstance(value, dict):
            picked[key] = tuple(sorted((str(k), str(v)) for k, v in value.items()))
        elif isinstance(value, list):
            picked[key] = tuple(str(item) for item in value)
        else:
            picked[key] = value
    return picked


def _backup_files(directory: Path) -> list[tuple[int, float, Path]]:
    found: list[tuple[int, float, Path]] = []
    for name in _backup_names():
        path = directory / name
        try:
            found.append((int(name.split("-")[1].split(".")[0]), path.stat().st_mtime, path))
        except (OSError, ValueError, IndexError):
            continue
    found.sort(key=lambda item: item[1])
    return found


def backup_config(path: Path | None = None) -> Path | None:
    """Сохранить текущий конфиг в cfg_backup/, держать CFG_BACKUPS версий.

    Ротация по времени: самый старый файл уходит, освободившийся номер
    занимает свежая копия. Две тонкости, без которых бэкапы бесполезны:

    * одинаковые состояния не дублируются — иначе перетаскивание окна
      (сохранение каждые 400 мс) вытеснило бы все семь слотов за секунды;
    * если изменилось что-то важное (ключ API, сеть, тема), копия делается
      всегда, даже если по остальным полям совпадает.
    """
    source = path or config_path()
    directory = backup_dir(source)
    try:
        if not source.is_file() or source.stat().st_size <= 0:
            return None
        raw = source.read_bytes()
    except OSError:
        return None
    current = _parse_config(raw)
    if current is None:
        # битый файл не бэкапим: он бы занял слот
        return None
    existing = _backup_files(directory)
    if existing:
        newest = existing[-1][2]
        try:
            previous_raw = newest.read_bytes()
        except OSError:
            previous_raw = b""
        if previous_raw == raw:
            return None
        if _essential(_parse_config(previous_raw)) == _essential(current):
            # поменялась только раскладка/геометрия — обновляем последнюю копию,
            # не занимая новый слот
            try:
                newest.write_bytes(raw)
                os.utime(newest, None)
            except OSError:
                return None
            return newest
    directory.mkdir(parents=True, exist_ok=True)
    # свободный номер: сначала неиспользованные, иначе номер самого старого
    used = {number for number, _mtime, _path in existing}
    free = next((n for n in range(CFG_BACKUPS) if n not in used), None)
    if free is None:
        if len(existing) >= CFG_BACKUPS:
            _number, _mtime, oldest = existing[0]
            free = _number
            try:
                oldest.unlink()
            except OSError:
                return None
        else:
            free = 0
    target = directory / _backup_names()[free]
    tmp = target.with_suffix(".tmp")
    try:
        tmp.write_bytes(raw)
        tmp.replace(target)
    except OSError:
        return None
    return target


def backup_list(path: Path | None = None) -> list[Path]:
    """Бэкапы от старых к новым (для диагностики и восстановления)."""
    return [item[2] for item in _backup_files(backup_dir(path))]


def journal_dir_candidates() -> list[Path]:
    home = Path.home()
    saved = "Frontier Developments/Elite Dangerous"
    cands: list[Path] = []
    if sys.platform == "win32":
        base = os.environ.get("USERPROFILE")
        if base:
            cands.append(Path(base) / "Saved Games" / saved)
    cands.append(home / "Saved Games" / saved)
    cands.append(home / "Library/Application Support" / saved)
    # Steam / Proton
    steam_roots = [
        home / ".steam/steam",
        home / ".local/share/Steam",
        home / ".var/app/com.valvesoftware.Steam/data/Steam",
    ]
    for root in steam_roots:
        cands.append(
            root
            / "steamapps/compatdata/359320/pfx/drive_c/users/steamuser/Saved Games"
            / saved
        )
    return cands


def find_journal_dir() -> Path | None:
    for cand in journal_dir_candidates():
        try:
            if cand.is_dir() and any(cand.glob("Journal*.log")):
                return cand
        except OSError:
            continue
    for cand in journal_dir_candidates():
        if cand.is_dir():
            return cand
    return None


@dataclass
class Config:
    journal_dir: str | None = None
    # оверлей
    click_through: bool = True
    opacity: float = 0.90  # верхний HUD
    bio_opacity: float = 0.90  # био + локатор
    main_opacity: float = 1.0  # окно Route/Bodies
    width: int = 1180
    top_offset: int = 6
    font_family: str = "Consolas"
    font_size: int = 11
    ui_font_family: str = "Segoe UI"
    ui_font_size: int = 9
    theme: str = "dark"
    # интерфейс: "" = как у Windows; "ru" / "en" — принудительно
    language: str = ""
    expanded: bool = False
    show_predictions: bool = True
    max_predictions: int = 6
    # таблица Bodies: показывать Belt Cluster (астероидные поля)
    show_belt_clusters: bool = True
    # таблица Bodies: сортировка по клику на шапку. "" — порядок по умолчанию
    # (звёзды, затем богатые био), иначе "name" | "value" | "dist"
    bodies_sort: str = ""
    # 1 — по возрастанию (A→Z, дешёвые раньше), -1 — по убыванию
    bodies_sort_desc: int = 1
    # верхний HUD: био, которое до вас нашли другие (EDSM/Spansh/EDDN)
    show_remote_bio: bool = False
    # верхний HUD: кроме маршрута/карриера/системы показывать блок «скан + сессия»
    hud_show_stats: bool = True
    # вкладка «Добыча»: радиус поиска у Spansh и живой индекс цен из EDDN
    mining_radius_ly: float = 25.0
    # вкладка Worth: радиус поиска систем с Biological (Spansh), св. лет
    worth_bio_radius_ly: float = 200.0
    prices_eddn: bool = True
    # база хотспотов колец из дампа Spansh: по умолчанию НЕ качаем (гигабайты)
    spansh_db: bool = False
    spansh_dump: str = "galaxy_1day"
    spansh_db_updated: str | None = None
    # счётчики добычи: качество камня и выработка (ProspectedAsteroid / MiningRefined)
    mining_metrics: bool = True
    # целевой минерал для счётчика «% в камне» (ставится из вкладки «Добыча»)
    mining_target: str = ""
    hide_delay_sec: float = 0.0
    overlay_x: int | None = None
    overlay_y: int | None = None
    bio_x: int | None = None
    bio_y: int | None = None
    main_x: int | None = None
    main_y: int | None = None
    copy_next_system: bool = False
    # поведение
    journal_poll_sec: float = 0.25
    status_poll_sec: float = 0.5
    allow_network: bool = True
    # догрузка тел от других командиров (EDSM + Spansh/EDDN)
    remote_enabled: bool = True
    remote_ttl_sec: int = 6 * 3600
    remote_timeout: float = 10.0
    remote_in_legacy: bool = False
    # EDSM: без ключа читаем публичные тела; с ключом ещё отправляем журнал
    edsm_api_key: str = ""
    edsm_commander: str = ""
    # EDDN: слушаем live-фид; отдельно умеем отправлять туда свои события
    eddn_upload: bool = False
    # INARA: personal API key + имя командира (travel-лог, системы)
    inara_api_key: str = ""
    inara_commander: str = ""
    # радар био: показывать чужие точки из Canonn POI (prior scans)
    canonn_radar: bool = True
    # голос (Windows SAPI: русский или английский — по языку Windows)
    # обновления: auto — проверка релиза GitHub при запуске, manual — только из настроек
    update_check: str = "auto"
    # каталог логов. Пусто — рядом с данными приложения (как раньше).
    log_dir: str = ""
    voice_enabled: bool = True
    voice_bio: bool = True
    voice_first_discovery: bool = True
    voice_dss_range: bool = False  # функция «тормози — зона DSS» отключена (не работала)
    voice_expensive_planets: bool = True
    expensive_planet_credits: int = 2_500_000
    # озвучивать ли сумму картографии вместе с «дорогая планета» (по умолчанию нет)
    voice_expensive_planet_value: bool = False
    # FSS/Codex: NSP, мегашипы, таргоиды / Стражи / NHSS
    voice_poi_signals: bool = True
    # Scan: нейтронка / ЧД / Вольф—Райе / белый карлик
    voice_rare_stars: bool = True
    # FSS: туристический маяк
    voice_tourist_beacon: bool = False
    voice_rate: int = 0  # SAPI Rate -10..10
    # звуки карриера (по умолчанию выключены): готовится / прыжок / прибытие / кулдаун
    carrier_sounds_enabled: bool = False
    carrier_sound_prepare: bool = True
    carrier_sound_jump: bool = True
    carrier_sound_arrive: bool = True
    carrier_sound_cooldown: bool = True
    # свой файл вместо встроенного (пусто — встроенный звук)
    carrier_sound_prepare_file: str = ""
    carrier_sound_jump_file: str = ""
    carrier_sound_arrive_file: str = ""
    carrier_sound_cooldown_file: str = ""
    # живой фид EDDN (ZeroMQ); pyzmq не обязателен — есть встроенный ZMTP-клиент
    eddn_enabled: bool = True
    eddn_endpoint: str = "tcp://eddn.edcd.io:9500"
    # каталог туманностей для критериев биологии
    nebulae_enabled: bool = True
    # Windows: держать окно поверх всех и подсказывать про fullscreen
    keep_topmost: bool = True
    warn_fullscreen: bool = True
    locked_route: str | None = None
    # окно Route/Bodies: геометрия и ширины колонок
    main_geometry: str | None = None
    # окно настроек: запомненные размер и положение
    settings_geometry: str | None = None
    bodies_columns: dict[str, int] = field(default_factory=dict)
    route_columns: dict[str, int] = field(default_factory=dict)
    sphere_columns: dict[str, int] = field(default_factory=dict)
    mining_columns: dict[str, int] = field(default_factory=dict)
    carrier_columns: dict[str, int] = field(default_factory=dict)
    # шрифт интерфейса, при котором записаны ширины колонок: по нему ширины
    # пересчитываются под новый кегль, иначе крупный шрифт не влезает в колонки
    layout_font_family: str = ""
    layout_font_size: int = 0
    colors: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_COLORS))
    # служебное: конфиг прочитан с диска (значит, приложение вправе его сохранять).
    # Не сериализуется в файл — см. to_dict().
    from_disk: bool = field(default=False, compare=False)
    # разовые значения из командной строки (--offline и т.п.): НЕ пишутся в файл,
    # иначе один запуск с флагом навсегда меняет настройки пользователя.
    ephemeral: dict = field(default_factory=dict, compare=False)
    # значения, прочитанные с диска: сюда откатываются CLI-переопределения
    _disk_values: dict = field(default_factory=dict, compare=False)

    # ---------------------------------------------------------------- пути
    def resolved_journal_dir(self) -> Path | None:
        if self.journal_dir:
            p = Path(self.journal_dir).expanduser()
            return p if p.is_dir() else None
        return find_journal_dir()

    # ---------------------------------------------------------------- IO
    def to_dict(self) -> dict:
        data = asdict(self)
        # служебные поля не пишем в файл
        for service in ("from_disk", "ephemeral", "_disk_values"):
            data.pop(service, None)
        overrides = self.ephemeral or {}
        # значения из командной строки возвращаем к тому, что лежит на диске:
        # `--offline` не должен выключать сеть в настройках навсегда
        if isinstance(overrides, dict):
            for key in overrides:
                if key in self._disk_values:
                    data[key] = self._disk_values[key]
                else:
                    data.pop(key, None)
        return data

    def merged(self, data: dict) -> "Config":
        known = {f.name for f in fields(self)}
        for key, value in data.items():
            if key == "colors" and isinstance(value, dict):
                colors = dict(DEFAULT_COLORS)
                colors.update({k: str(v) for k, v in value.items()})
                self.colors = colors
            elif key in (
                "bodies_columns",
                "route_columns",
                "sphere_columns",
                "mining_columns",
                "carrier_columns",
            ) and isinstance(value, dict):
                cleaned: dict[str, int] = {}
                for name, raw in value.items():
                    try:
                        cleaned[str(name)] = int(raw)
                    except (TypeError, ValueError):
                        continue
                setattr(self, key, cleaned)
            elif key in known:
                setattr(self, key, value)
        return self

    def save(self, path: Path | None = None) -> Path:
        path = path or config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        # Перед перезаписью держим копию: настройки (ключи EDSM/INARA, раскладка,
        # тема) восстановить иначе нельзя. Копии кладём в cfg_backup/ рядом с
        # конфигом, храним CFG_BACKUPS последних версий (см. backup_config).
        try:
            backup_config(path)
        except OSError:
            pass
        # атомарно: сбой посреди записи иначе оставит конфиг без ключей и темы
        if not write_json_atomic(path, self.to_dict(), indent=2):
            raise OSError(f"не удалось записать настройки: {path}")
        return path

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        cfg = cls()
        path = path or config_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cfg
        if isinstance(data, dict):
            cfg.merged(data)
            # признак «настройки пришли с диска»: такой конфиг можно сохранять
            cfg.from_disk = True
            # запоминаем, что лежит на диске: сюда откатываются CLI-флаги
            cfg._disk_values = {key: value for key, value in data.items()}
        return cfg

    # ---------------------------------------------------------------- цвета
    def color(self, key: str) -> str:
        return self.colors.get(key) or DEFAULT_COLORS.get(key, "#ffffff")


def journal_dir_for_rebuild(explicit: str | None, cfg: Config | None = None) -> Path | None:
    """Папка журналов для пересчёта статистики.

    Пустое поле в настройках — это автопоиск, им же пользуется живой режим.
    Явный путь, которого нет на диске, не подменяем угадыванием.
    """
    text = (explicit or "").strip()
    if text:
        path = Path(text).expanduser()
        return path if path.is_dir() else None
    if cfg is not None:
        return cfg.resolved_journal_dir()
    return find_journal_dir()
