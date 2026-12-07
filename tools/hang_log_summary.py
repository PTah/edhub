"""Что делал главный поток в каждом 20-секундном дампе hang_trace.log."""

from __future__ import annotations

import io
import sys
from collections import Counter

p = sys.argv[1] if len(sys.argv) > 1 else (
    r"C:\Users\papat\AppData\Local\EliteDangerousHUD\hang_trace.log"
)
lines = io.open(p, encoding="utf-8", errors="replace").read().splitlines()

sessions: list[dict] = []
cur = None
for line in lines:
    if line.startswith("=== EDHUD"):
        cur = {"head": line, "timeouts": 0, "blocks": [], "last_block_complete": None}
        sessions.append(cur)
        continue
    if cur is None:
        continue
    if line.startswith("Thread "):
        cur["blocks"].append([line])
    elif "Timeout" in line:
        cur["timeouts"] += 1
        cur["last_block_complete"] = len(cur["blocks"])
    elif cur["blocks"]:
        cur["blocks"][-1].append(line)

for s in sessions:
    print("==", s["head"], "| дампов:", s["timeouts"], "| описано стеков:", len(s["blocks"]))
    # стек главного потока = блок, где встречается run.pyw
    main = [b for b in s["blocks"] if any("run.pyw" in x for x in b)]
    top = Counter()
    for b in main:
        frames = [x.strip()[5:] for x in b[1:] if x.strip().startswith("File")]
        if not frames:
            continue
        # первая строка после заголовка — самый внутренний кадр
        top[frames[0]] += 1
    print("  всего дампов главного потока:", len(main))
    for frame, n in top.most_common(10):
        print(f"   {n:>3}x  {frame}")
