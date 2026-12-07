"""Окна процессов EDHUD: показать, кто из них реально рисует окна.

Процессы отбираются по пути к exe (QueryFullProcessImageNameW), а не по
заголовкам окон: у любой onefile-сборки PyInstaller есть окно
`PyInstaller Onefile Hidden Window`, поэтому по имени класса чужие программы
попадали в отчёт.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import sys
from pathlib import Path

kernel = ctypes.windll.kernel32
user = ctypes.windll.user32

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TH32CS_SNAPPROCESS = 0x00000002


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", w.DWORD),
        ("cntUsage", w.DWORD),
        ("th32ProcessID", w.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", w.DWORD),
        ("cntThreads", w.DWORD),
        ("th32ParentProcessID", w.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", w.DWORD),
        ("szExeFile", w.WCHAR * 260),
    ]


def image_path(pid: int) -> str:
    handle = kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = w.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if not kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return ""
        return buf.value
    finally:
        kernel.CloseHandle(handle)


def processes() -> list[tuple[int, int, int]]:
    """(pid, parent, threads) для всех процессов из снимка."""
    snap = kernel.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    out = []
    ok = kernel.Process32FirstW(snap, ctypes.byref(entry))
    while ok:
        out.append((entry.th32ProcessID, entry.th32ParentProcessID, entry.cntThreads))
        ok = kernel.Process32NextW(snap, ctypes.byref(entry))
    kernel.CloseHandle(snap)
    return out


def windows_of(pid: int) -> list[tuple[str, str, bool]]:
    EnumProc = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    found: list[tuple[str, str, bool]] = []

    def cb(hwnd, _lparam):
        owner = w.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value != pid:
            return True
        n = user.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(n + 1)
        user.GetWindowTextW(hwnd, title, n + 1)
        cls = ctypes.create_unicode_buffer(256)
        user.GetClassNameW(hwnd, cls, 256)
        found.append((title.value or "<без имени>", cls.value, bool(user.IsWindowVisible(hwnd))))
        return True

    user.EnumWindows(EnumProc(cb), 0)
    return found


def main(argv: list[str]) -> int:
    target = Path(argv[1] if len(argv) > 1 else "EDHUD.exe").name.lower()
    rows = []
    for pid, parent, threads in processes():
        path = image_path(pid)
        if Path(path).name.lower() != target:
            continue
        rows.append((pid, parent, threads, path))

    if not rows:
        print(f"{target}: процессов нет")
        return 0

    print(f"{target}: процессов {len(rows)}")
    for pid, parent, threads, path in rows:
        wins = windows_of(pid)
        visible = [t for t, _c, v in wins if v]
        print(f"\n  PID {pid}  родитель {parent}  потоков {threads}")
        print(f"      exe: {path}")
        print(f"      видимых окон: {len(visible)} {visible}")
        for title, cls, vis in wins:
            if vis or cls == "TkTopLevel":
                mark = "ВИДИМОЕ" if vis else "скрытое"
                print(f"      {mark:8} {title!r} [{cls}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
