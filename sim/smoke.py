"""Smoke test: 20 parallel battles, scripted bot vs scripted bot, to the end."""
import time

import numpy as np
from crforge_env import ScriptedBot, VectorBattle

import os
INSTALL = os.environ.get("ARENA_ENGINE_INSTALL", r"X:\Projects\cochack\engine\env\build\install\env")
TABLES = os.environ.get("ARENA_TABLES", r"X:\DevCache\engine\tables\17.456.261206")
DECK = ["Knight", "Archer", "Musketeer", "Giant", "MiniPekka", "Fireball", "Arrows", "Zap"]
N = 20

v = VectorBattle(N, 4, install=INSTALL, tables=TABLES)
s = v.schema
print("data version", v.data_version, "| cards in vocabulary", v.vocabulary_size)
print("header fields:", sorted(set(f for f in s.header_fields if f != "reserved")))
print("entity fields:", [f for f in s.entity_fields if f != "reserved"])
print("info fields:", list(s.info_fields))
print("scales:", s.scales, "| grid", s.cols, "x", s.rows, "| actions", s.actions)
print("config:", v.metadata.get("config"))

bots = [ScriptedBot(), ScriptedBot()]
for b in bots:
    b.bind(v)
rng = np.random.default_rng(0)
v.reset(list(range(N)), DECK, DECK)  # autoreset on: a done battle restarts on the next step
steps, t0 = 0, time.perf_counter()
finished = np.zeros(N, bool)
results = {}
while not finished.all() and steps < 3000:
    for i in range(N):
        for seat in (0, 1):
            v.actions[i, seat] = bots[seat](v.observations[i, seat], v.masks[i, seat], rng)
    v.step()
    steps += 1
    for i in np.flatnonzero((v.dones != 0) & ~finished):
        finished[i] = True
        results[i] = (s.field(v.observations[i, 0], "result"), v.info(i))
dt = time.perf_counter() - t0
print(f"{steps} decisions x {N} battles in {dt:.1f} s ({steps * N / dt:.0f} battle-decisions/s)")
codes = {c: n for n, c in s.results.items()}
print("seat-0 results:", {codes.get(r, r): sum(1 for x, _ in results.values() if x == r) for r in set(x for x, _ in results.values())})
i0 = next(iter(results))
print("sample info:", results[i0][1])
obs = v.observations[i0, 0]
print("sample header:", {k: (s.field(obs, k).tolist() if hasattr(s.field(obs, k), "tolist") else s.field(obs, k))
                         for k in ("tick", "elixir", "result", "hand_card", "entity_count") if k in s.header})
print("sample entities (first 3):", {k: c[:3].tolist() for k, c in s.columns(obs).items()})
v.close()
