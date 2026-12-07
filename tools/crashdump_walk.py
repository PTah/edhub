"""Разбор минидампа EDHUD.exe: адрес падения + кандидаты возврата из стека.

Только чтение дампа, ничего не запускает и не показывает окон.

    python tools/crashdump_walk.py "C:\\Users\\...\\EDHUD.exe.31944.dmp"
"""

from __future__ import annotations

import bisect
import os
import struct
import sys

import pefile
from minidump.minidumpfile import MinidumpFile


def _exports(path: str) -> list[tuple[int, str]]:
    pe = pefile.PE(path, fast_load=True)
    pe.parse_data_directories(
        directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"]]
    )
    out = []
    for e in pe.DIRECTORY_ENTRY_EXPORT.symbols:
        if e.address:
            name = e.name.decode() if e.name else f"ord{e.ordinal}"
            out.append((e.address, name))
    out.sort()
    return out


def _read(mf, rva: int, size: int) -> bytes | None:
    try:
        return mf.get_reader().read(rva, size)
    except Exception:
        return None


def main(argv: list[str]) -> int:
    path = argv[1]
    mf = MinidumpFile.parse(path)
    mods = [(m.baseaddress, m.baseaddress + m.size, m.name) for m in mf.modules.modules]

    def module_of(addr: int):
        for b, e, n in mods:
            if b <= addr < e:
                return n, addr - b
        return None

    ex = mf.exception.exception_records[0]
    rec = ex.ExceptionRecord
    addr = rec.ExceptionAddress
    print("exception:", rec.ExceptionCode, "flags", hex(rec.ExceptionFlags))
    print("address:", hex(addr), module_of(addr))
    print("info:", rec.ExceptionInformation)

    pythondll = None
    for b, e, n in mods:
        if n.lower().endswith("python312.dll"):
            pythondll = n
    if pythondll is None or not os.path.exists(pythondll):
        # Temp-каталог PyInstaller уже удалён — берём локальный Python той же версии
        for cand in (
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Python\Python312\python312.dll"),
            r"C:\Python312\python312.dll",
        ):
            if os.path.exists(cand):
                print(f"(символы из {cand})")
                pythondll = cand
                break
    exports = _exports(pythondll) if pythondll else []
    exp_addr = [a for a, _ in exports]

    def sym(off: int) -> str:
        i = bisect.bisect_right(exp_addr, off) - 1
        if i < 0:
            return "?"
        return f"{exports[i][1]}+0x{off - exports[i][0]:x}"

    tid = getattr(ex, "ThreadId", None)
    if tid is None:
        tid = mf.exception.ThreadId
    print("thread:", hex(tid))
    thread = None
    for t in mf.threads.threads:
        if t.ThreadId == tid:
            thread = t
            break
    if thread is None:
        print("thread not found")
        return 1

    st = thread.Stack
    data = _read(mf, st.StartOfMemoryRange, st.MemoryLocation.DataSize)
    if data is None:
        print("stack unreadable")
        return 1
    base = st.StartOfMemoryRange
    print(f"stack {hex(base)}..{hex(base + len(data))}")
    print("--- return addresses ---")
    seen: set[int] = set()
    for i in range(0, len(data) - 8, 8):
        v = struct.unpack_from("<Q", data, i)[0]
        info = module_of(v)
        if not info:
            continue
        name, off = info
        key = (v)
        if key in seen:
            continue
        seen.add(key)
        extra = ""
        if "python312" in name.lower():
            extra = " " + sym(off)
        print(f"{hex(base + i)} -> {name.split(chr(92))[-1]}+0x{off:x}{extra}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
