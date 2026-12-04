"""Simulation server: 20 parallel battles streamed live to the browser UI.

Run:  python sim/server.py
Then open http://127.0.0.1:8765
Uses numpy + the local battle-engine Python bridge; torch loads only when a checkpoint is selected.
Set ARENA_ENGINE_INSTALL and ARENA_TABLES if needed.
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

os.environ.setdefault("JAVA_HOME", r"X:\DevCache\jdk-21")
from crforge_env import ScriptedBot, VectorBattle  # noqa: E402

from analytics import Analytics  # noqa: E402

INSTALL = os.environ.get("ARENA_ENGINE_INSTALL", r"X:\Projects\cochack\engine\env\build\install\env")
TABLES = os.environ.get("ARENA_TABLES", r"X:\DevCache\engine\tables\17.456.261206")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNS = ROOT / "runs"
sys.path.insert(0, str(ROOT))
N_BATTLES = 20
PORT = 8765

PRESETS = {
    "Giant Beatdown": ["Giant", "Knight", "Archer", "Musketeer", "MiniPekka", "Fireball", "Arrows", "Zap"],
    "Hog 2.6": ["HogRider", "Musketeer", "IceGolemite", "IceSpirits", "Skeletons", "Cannon", "Fireball", "Log"],
    "Golem Beatdown": ["Golem", "BabyDragon", "DarkWitch", "MegaMinion", "AxeMan", "Lightning", "Tornado", "Zap"],
    "X-Bow": ["Xbow", "Tesla", "Archer", "Knight", "IceSpirits", "Skeletons", "Fireball", "Log"],
    "LavaLoon": ["LavaHound", "Balloon", "MegaMinion", "Minions", "SkeletonWarriors", "Tombstone", "Fireball", "Zap"],
    "Royal Giant": ["RoyalGiant", "Fisherman", "Hunter", "ElectroSpirit", "Skeletons", "Cannon", "Lightning", "Log"],
    "P.E.K.K.A Bridge": ["Pekka", "BattleRam", "ElectroWizard", "Ghost", "Minions", "Wizard", "Poison", "Zap"],
    "Graveyard Freeze": ["Graveyard", "Freeze", "IceWizard", "BabyDragon", "Valkyrie", "Tombstone", "Poison", "Log"],
}
_EXCLUDE = re.compile(r"CHAR_DISABLED|^Super|_Chess|Spooky|^MergeMaiden_|PrinceBuff|GiantBuffer|^Global")
CHAMPIONS = {"ArcherQueen", "GoldenKnight", "SkeletonKing", "MightyMiner", "Monk", "LittlePrince", "BossBandit",
             "Goblinstein", "BarbarianKing"}
SPEEDS = {"1x": 4.0, "4x": 16.0, "16x": 64.0, "max": 0.0}  # decisions per second per battle (0 = unlimited)


def pretty(name: str) -> str:
    name = {"Xbow": "X-Bow", "Pekka": "P.E.K.K.A", "MiniPekka": "Mini P.E.K.K.A", "AxeMan": "Lumberjack",
            "DarkWitch": "Night Witch", "IceGolemite": "Ice Golem", "SkeletonWarriors": "Guards",
            "Assassin": "Bandit", "Ghost": "Royal Ghost", "MovingCannon": "Cannon Cart",
            "AngryBarbarians": "Elite Barbarians", "RageBarbarian": "Rage Barbarian", "Log": "The Log",
            "BarbLog": "Barbarian Barrel", "DarkMagic": "Void", "Elixir Collector": "Elixir Collector",
            "ZapMachine": "Sparky", "MiniSparkys": "Zappies", "BlowdartGoblin": "Dart Goblin",
            "SpearGoblins": "Spear Goblins", "MinionHorde": "Minion Horde", "SkeletonBalloon": "Skeleton Barrel",
            "BattleHealer": "Battle Healer", "BossBandit": "Boss Bandit", "WitchMother": "Mother Witch",
            "GoblinGiant": "Goblin Giant"}.get(name, name)
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).replace("_", " ")


# ------------------------------------------------------------------ policies
class RandomPolicy:
    """A random legal play now and then, otherwise wait."""

    def __init__(self, play_prob: float = 0.08):
        self.play_prob = play_prob

    def bind(self, vector):  # same interface as ScriptedBot
        pass

    def __call__(self, observation, mask, rng):
        if rng.random() > self.play_prob:
            return 0
        legal = np.flatnonzero(mask[1:]) + 1
        return int(rng.choice(legal)) if len(legal) else 0


class IdlePolicy:
    def bind(self, vector):
        pass

    def __call__(self, observation, mask, rng):
        return 0


class TrainedPolicy:
    """Frozen train.py Policy checkpoint, same (observation, mask, rng) -> action shape as ScriptedBot."""

    def __init__(self, path: Path, vector):
        import torch
        from train import Policy, as_player

        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        ck = torch.load(path, map_location=device, weights_only=False)
        args = ck.get("args") or {}
        entities = int(ck.get("entities", args.get("entities", 64)))
        entities = min(entities, vector.schema.max_entities)
        model = Policy(
            vector.schema,
            vector.vocabulary_size,
            entities,
            width=int(args.get("width", 256)),
            depth=int(args.get("depth", 1)),
            entity_width=int(args.get("entity_width", 64)),
            head_width=int(args.get("head_width", 128)),
        ).to(device).eval()
        model.load_state_dict(ck["model"])
        obs_ints = vector.schema.header_ints + entities * vector.schema.entity_ints
        self._play = as_player(model, obs_ints, device)
        deck = args.get("deck") or ""
        self.deck = [c.strip() for c in deck.split(",") if c.strip()] if isinstance(deck, str) else list(deck)
        self.info = {
            "path": str(path.relative_to(RUNS)).replace("\\", "/"),
            "run": path.parent.name,
            "file": path.name,
            "update": ck.get("update"),
            "parameters": ck.get("parameters"),
            "entities": entities,
            "device": str(device),
            "deck": [pretty(c) for c in self.deck],
        }

    def bind(self, vector):
        pass

    def __call__(self, observation, mask, rng):
        return self._play(observation, mask, rng)


_TRAINED: dict[str, TrainedPolicy] = {}


def list_checkpoints() -> list[dict]:
    """Newest checkpoints first: best.pt, policy.pt, then checkpoint_*.pt per run."""
    found: list[Path] = []
    if not RUNS.is_dir():
        return []
    for run in RUNS.iterdir():
        if not run.is_dir():
            continue
        for name in ("best.pt", "policy.pt"):
            p = run / name
            if p.is_file():
                found.append(p)
        found.extend(sorted(run.glob("checkpoint_*.pt"), reverse=True))
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    out = []
    for p in found:
        rel = str(p.relative_to(RUNS)).replace("\\", "/")
        out.append({"id": rel, "label": f"{p.parent.name} / {p.name}", "mtime": int(p.stat().st_mtime)})
    return out


def load_trained(rel: str, vector) -> TrainedPolicy:
    rel = rel.replace("\\", "/").lstrip("/")
    path = (RUNS / rel).resolve()
    if not str(path).startswith(str(RUNS.resolve())) or not path.is_file():
        raise FileNotFoundError(f"checkpoint not found: {rel}")
    key = str(path)
    if key not in _TRAINED:
        _TRAINED[key] = TrainedPolicy(path, vector)
    return _TRAINED[key]


def wilson(wins: int, n: int, z: float = 1.96) -> dict:
    """95% Wilson score interval for a binomial win rate."""
    if n <= 0:
        return {"p": None, "lo": None, "hi": None, "n": 0}
    phat = wins / n
    z2 = z * z
    den = 1.0 + z2 / n
    centre = (phat + z2 / (2 * n)) / den
    margin = z * math.sqrt((phat * (1 - phat) + z2 / (4 * n)) / n) / den
    return {"p": round(phat, 4), "lo": round(max(0.0, centre - margin), 4),
            "hi": round(min(1.0, centre + margin), 4), "n": n}


POLICIES = {"scripted": ScriptedBot, "random": RandomPolicy, "idle": IdlePolicy}
POLICY_LABELS = {
    "scripted": "Scripted bot (engine)",
    "random": "Random legal plays",
    "idle": "Idle (never plays)",
    "trained": "Trained model",
}


# ------------------------------------------------------------------ simulation
class Simulation:
    def __init__(self):
        self.lock = threading.Lock()
        self.vector = VectorBattle(N_BATTLES, max(1, (os.cpu_count() or 4) // 2), install=INSTALL, tables=TABLES)
        v = self.vector
        self.s = v.schema
        self.names = v.vocabulary
        types = v.card_types()
        self.card_type = {v.vocabulary[i]: t for i, t in types.items()}
        self.pool = sorted(n for n in self.card_type if not _EXCLUDE.search(n))
        self.presets = {k: d for k, d in PRESETS.items() if all(c in self.card_type for c in d)}
        self.rng = np.random.default_rng()
        self.cfg = {
            "blue": {"policy": "scripted", "deck": "Giant Beatdown", "custom": [],
                     "checkpoint": None, "deck_locked": False, "model": None},
            "red": {"policy": "scripted", "deck": "Random", "custom": [],
                    "checkpoint": None, "deck_locked": False, "model": None},
            "speed": "4x",
        }
        self.running = True
        self.reset_requested = True
        self.batch = 0
        self.history: deque = deque(maxlen=400)       # finished battles, newest last
        self.totals = {"battles": 0, "blue": 0, "red": 0, "draw": 0, "faults": 0, "crowns_blue": 0, "crowns_red": 0}
        self.rate = 0.0
        self.banned: dict[str, str] = {}          # cards the engine refused, kept out of random decks
        self.fault_log: deque = deque(maxlen=30)
        self.an = Analytics(self.s.rows, self.s.cols, HERE.parent / "data" / "sim_runs", {
            "simulator": "arena-lab", "data_version": v.data_version, "content_sha": v.content_sha,
            "vocabulary_hash": v.vocabulary_hash, "config": v.metadata.get("config"), "battles_per_batch": N_BATTLES,
            "presence_sampling": "every 4 decisions = 1 s of match time"})
        self._occ = 0
        self.snapshot = "{}"
        self.version = 0

    # ---- config
    def _make_policy(self, side: str):
        c = self.cfg[side]
        if c["policy"] == "trained":
            if not c.get("checkpoint"):
                raise RuntimeError(f"{side}: trained policy needs a checkpoint")
            return load_trained(c["checkpoint"], self.vector)
        return POLICIES[c["policy"]]()

    def _clear_match_stats(self):
        """Drop totals/history so a new matchup does not inherit the previous win rate."""
        self.history.clear()
        self.totals = dict.fromkeys(self.totals, 0)
        self.an.reset()

    def _deck_for(self, side: str) -> list[str]:
        c = self.cfg[side]
        if c.get("deck_locked") and len(c.get("custom") or []) == 8:
            return list(c["custom"])
        if c["deck"] == "Random":
            champs = [n for n in self.pool if n in CHAMPIONS]
            others = [n for n in self.pool if n not in CHAMPIONS]
            k = 1 if champs and random.random() < 8 * len(champs) / len(self.pool) else 0  # at most one
            deck = random.sample(champs, k) + random.sample(others, 8 - k)
            random.shuffle(deck)
            return deck
        if c["deck"] == "Custom" and len(c["custom"]) == 8:
            return list(c["custom"])
        return list(self.presets.get(c["deck"], next(iter(self.presets.values()))))

    def _new_batch(self):
        if self.batch:
            self.an.snapshot(self.batch)
        self.bstats = [[0, 0, 0, 0] for _ in range(N_BATTLES)]  # plays blue, plays red, elixir blue, elixir red
        v = self.vector
        self.decks = [[self._deck_for("blue") for _ in range(N_BATTLES)], [self._deck_for("red") for _ in range(N_BATTLES)]]
        self.seeds = [int(x) for x in self.rng.integers(0, 2**31 - 1, N_BATTLES)]
        v.reset(self.seeds, self.decks[0], self.decks[1])
        self.policies = [self._make_policy("blue"), self._make_policy("red")]
        for p in self.policies:
            p.bind(v)
        self.frozen: list[dict | None] = [None] * N_BATTLES
        self.events = [deque(maxlen=8) for _ in range(N_BATTLES)]
        self.batch += 1
        self.batch_started = time.time()

    # ---- main loop
    def run(self):
        last_snap, steps, t_rate = 0.0, 0, time.time()
        while True:
            with self.lock:
                if self.reset_requested:
                    self._new_batch()
                    self.reset_requested = False
                running, speed = self.running, SPEEDS[self.cfg["speed"]]
            if not running:
                self._publish()
                time.sleep(0.1)
                continue
            t0 = time.time()
            with self.lock:
                self._step()
            steps += 1
            now = time.time()
            if now - t_rate >= 1.0:
                self.rate, steps, t_rate = steps / (now - t_rate), 0, now
            if now - last_snap >= 0.09:
                self._publish()
                last_snap = now
            if speed:
                time.sleep(max(0.0, 1.0 / speed - (time.time() - t0)))

    def _step(self):
        v, s = self.vector, self.s
        hand = s.header["hand_card"]
        for i in range(N_BATTLES):
            if self.frozen[i] is not None:
                v.actions[i] = 0
                continue
            for seat in (0, 1):
                a = self.policies[seat](v.observations[i, seat], v.masks[i, seat], self.rng)
                v.actions[i, seat] = a
                if 0 < a < s.first_ability:
                    slot, col, row = s.decode(int(a))
                    obs = v.observations[i, seat]
                    card = int(obs[hand[slot]])
                    cost = int(obs[s.header["hand_cost"][slot]])  # plain elixir, unlike the elixir bar
                    elixir = round(int(obs[s.header["elixir"][0]]) / 10000, 1)
                    tick = int(v.observations[i, 0, s.header["tick"][0]])
                    own_row = row
                    if seat == 1:  # red's frame is mirrored: show its plays in blue's frame
                        col, row = s.cols - 1 - col, s.rows - 1 - row
                    self.events[i].append([seat, card, col, row, tick])
                    name = self.names[card]
                    self.an.play(self.batch, i + 1, self.seeds[i], seat, name, self.card_type.get(name, "troop"),
                                 col, row, own_row, tick, cost, elixir)
                    self.bstats[i][seat] += 1
                    self.bstats[i][2 + seat] += cost
        self._occ += 1
        if self._occ % 4 == 0:  # unit presence, once per second of match time
            e, alive = s.entity, s.flags.get("alive", 0)
            for i in range(N_BATTLES):
                if self.frozen[i] is not None:
                    continue
                rows = s.entities(v.observations[i, 0])
                m = rows[:, e["kind"]] == s.kinds["character"]
                if alive:
                    m &= (rows[:, e["flags"]] & alive) != 0
                if m.any():
                    self.an.presence(rows[m, e["side"]], rows[m, e["x"]], rows[m, e["y"]], s.tile_units)
        v.step()
        for i in np.flatnonzero(v.dones != 0):
            if self.frozen[i] is None:
                self._finish(int(i))
        if all(f is not None for f in self.frozen):
            self._new_batch()

    def _finish(self, i: int):
        info = self.vector.info(i)
        winner = info["winner"]
        fault = info["fault"] != 0
        outcome = "fault" if fault else ("blue" if winner == 0 else "red" if winner == 1 else "draw")
        if fault:
            self._note_fault(i)
        snap = self._battle(i)
        snap["result"] = outcome
        snap["crowns"] = [info["crowns_0"], info["crowns_1"]]
        self.frozen[i] = snap
        t = self.totals
        t["battles"] += 1
        t["faults" if fault else outcome] += 1
        t["crowns_blue"] += info["crowns_0"]
        t["crowns_red"] += info["crowns_1"]
        self.history.append({"o": outcome, "c": [info["crowns_0"], info["crowns_1"]], "t": info["tick"] * 50 // 1000,
                             "b": self.batch, "d": [self.decks[0][i], self.decks[1][i]]})
        if not fault:
            st = self.bstats[i]
            self.an.finish({"batch": self.batch, "battle": i + 1, "seed": self.seeds[i], "outcome": outcome,
                            "crowns_blue": info["crowns_0"], "crowns_red": info["crowns_1"],
                            "duration_s": round(info["tick"] * 50 / 1000, 2), "overtime": int(snap["ot"]),
                            "plays_blue": st[0], "plays_red": st[1], "elixir_blue": st[2], "elixir_red": st[3],
                            "deck_blue": list(self.decks[0][i]), "deck_red": list(self.decks[1][i])}, self.card_type)

    def _note_fault(self, i: int):
        """A refused battle: name the card the engine refused and keep it out of random decks."""
        fl = self.vector.fault(i)
        text = f"{fl.exception} {fl.message}" if fl else ""
        deck = set(self.decks[0][i]) | set(self.decks[1][i])
        tokens = re.findall(r"[A-Za-z_]+", text)
        stem = lambda c: c[:-1] if c.endswith("s") and len(c) > 4 else c  # noqa: E731  TriWizards -> TriWizard
        culprits = sorted(c for c in deck if any(t == c or t.startswith(stem(c)) for t in tokens))
        for c in culprits:
            if c in self.pool:
                self.pool.remove(c)
            self.banned[c] = (fl.message if fl else "")[:200]
        self.fault_log.append({"battle": i + 1, "batch": self.batch, "kind": fl.kind if fl else "?",
                               "cards": [pretty(c) for c in culprits], "message": (fl.message if fl else "")[:240]})

    # ---- snapshots
    def _battle(self, i: int) -> dict:
        v, s = self.vector, self.s
        o0, o1 = v.observations[i, 0], v.observations[i, 1]
        f = lambda o, k: s.field(o, k)  # noqa: E731
        cols = s.columns(o0)
        alive_bit = s.flags.get("alive", 0)
        ents = []
        for k in range(len(cols["id"])):
            kind = int(cols["kind"][k])
            if kind == s.kinds["character"] and alive_bit and not (int(cols["flags"][k]) & alive_bit):
                continue
            hp, mhp = int(cols["hp"][k]), int(cols["max_hp"][k])
            ents.append([kind, int(cols["side"][k]), int(cols["x"][k]) // 10, int(cols["y"][k]) // 10,
                         round(hp / mhp, 3) if hp >= 0 and mhp > 0 else -1, int(cols["row"][k]), int(cols["radius"][k]) // 10])
        towers = lambda o, who: [int(f(o, f"{who}_{t}_hp")) for t in ("left", "king", "right")]  # noqa: E731
        maxes = lambda o, who: [int(f(o, f"{who}_{t}_max_hp")) for t in ("left", "king", "right")]  # noqa: E731
        return {
            "i": i, "seed": self.seeds[i], "ms": int(f(o0, "time_ms")), "ot": int(f(o0, "overtime")),
            "elixir": [round(f(o0, "elixir") / 10000, 2), round(f(o1, "elixir") / 10000, 2)],
            "crowns": [int(f(o0, "crowns")), int(f(o0, "crowns_enemy"))],
            "towers": [towers(o0, "own"), towers(o0, "enemy")], "towers_max": [maxes(o0, "own"), maxes(o0, "enemy")],
            "hands": [[int(c) for c in f(o0, "hand_card")], [int(c) for c in f(o1, "hand_card")]],
            "costs": [[int(c) for c in f(o0, "hand_cost")], [int(c) for c in f(o1, "hand_cost")]],
            "next": [int(f(o0, "next_card")), int(f(o1, "next_card"))],
            "ents": ents, "log": list(self.events[i]), "result": None,
        }

    def _publish(self):
        with self.lock:
            battles = [self.frozen[i] or self._battle(i) for i in range(N_BATTLES)]
            ids = {e[5] for b in battles for e in b["ents"]} | {c for b in battles for h in b["hands"] for c in h} \
                | {e[1] for b in battles for e in b["log"]} | {b["next"][0] for b in battles} | {b["next"][1] for b in battles}
            t = self.totals
            decided = t["battles"] - t["faults"]
            data = {
                "running": self.running, "batch": self.batch, "cfg": self.cfg, "rate": round(self.rate, 1),
                "speed_ok": SPEEDS[self.cfg["speed"]], "batch_done": sum(f is not None for f in self.frozen),
                "totals": self.totals, "history": list(self.history)[-200:], "battles": battles,
                "wilson": {"blue": wilson(t["blue"], decided), "red": wilson(t["red"], decided)},
                "names": {int(k): pretty(self.names[k]) for k in ids if 0 <= k < len(self.names)},
                "decks": [[pretty(c) for c in self.decks[0][0]], [pretty(c) for c in self.decks[1][0]]],
                "banned": [pretty(c) for c in sorted(self.banned)], "faults": list(self.fault_log)[-6:],
                "pool": len(self.pool),
            }
        self.snapshot = json.dumps(data, separators=(",", ":"))
        self.version += 1

    def meta(self) -> dict:
        return {
            "presets": {k: [pretty(c) for c in d] for k, d in self.presets.items()},
            "cards": [{"id": n, "name": pretty(n), "type": self.card_type[n]} for n in self.pool],
            "policies": POLICY_LABELS, "speeds": list(SPEEDS), "n": N_BATTLES,
            "checkpoints": list_checkpoints(),
            "data_version": self.vector.data_version, "arena": [self.s.width_units // 10, self.s.height_units // 10],
        }

    def control(self, msg: dict) -> dict:
        with self.lock:
            cmd = msg.get("cmd")
            if cmd == "run":
                self.running = True
            elif cmd == "pause":
                self.running = False
            elif cmd == "restart":
                self.reset_requested = True
            elif cmd == "clear":
                self._clear_match_stats()
            elif cmd == "speed" and msg.get("value") in SPEEDS:
                self.cfg["speed"] = msg["value"]
            elif cmd == "side" and msg.get("side") in ("blue", "red"):
                side = self.cfg[msg["side"]]
                changed = False
                if msg.get("policy") in (*POLICIES, "trained"):
                    if side["policy"] != msg["policy"]:
                        changed = True
                    side["policy"] = msg["policy"]
                    if msg["policy"] != "trained":
                        side["checkpoint"] = None
                        side["deck_locked"] = False
                        side["model"] = None
                if msg.get("checkpoint"):
                    try:
                        trained = load_trained(msg["checkpoint"], self.vector)
                    except Exception as e:
                        return {"ok": False, "error": str(e)}
                    if any(c not in self.card_type for c in trained.deck):
                        missing = [c for c in trained.deck if c not in self.card_type]
                        return {"ok": False, "error": f"checkpoint deck has unknown cards: {missing}"}
                    side["policy"] = "trained"
                    side["checkpoint"] = trained.info["path"]
                    side["custom"] = list(trained.deck)
                    side["deck"] = "Custom"
                    side["deck_locked"] = True
                    side["model"] = trained.info
                    changed = True
                elif msg.get("policy") == "trained" and not side.get("checkpoint"):
                    cps = list_checkpoints()
                    if not cps:
                        return {"ok": False, "error": "no checkpoints in runs/"}
                    try:
                        trained = load_trained(cps[0]["id"], self.vector)
                    except Exception as e:
                        return {"ok": False, "error": str(e)}
                    side["checkpoint"] = trained.info["path"]
                    side["custom"] = list(trained.deck)
                    side["deck"] = "Custom"
                    side["deck_locked"] = True
                    side["model"] = trained.info
                    changed = True
                if not side.get("deck_locked"):
                    if msg.get("deck") in (*self.presets, "Random", "Custom"):
                        if side["deck"] != msg["deck"]:
                            changed = True
                        side["deck"] = msg["deck"]
                    custom = msg.get("custom")
                    if isinstance(custom, list) and len(custom) == 8 and all(c in self.card_type for c in custom):
                        side["custom"], side["deck"] = list(custom), "Custom"
                        changed = True
                if changed:
                    self._clear_match_stats()
                self.reset_requested = True
            else:
                return {"ok": False, "error": f"unknown command {msg!r}"}
        return {"ok": True}


# ------------------------------------------------------------------ http
SIM: Simulation


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, (HERE / "ui" / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path.split("#")[0] in ("/docs", "/docs.html"):
            self._send(200, (HERE / "ui" / "docs.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path.startswith("/ui/") and self.path.endswith(".js"):
            f = HERE / "ui" / Path(self.path).name  # basename only: nothing outside ui/
            if f.is_file():
                self._send(200, f.read_bytes(), "text/javascript; charset=utf-8")
            else:
                self._send(404, b"not found", "text/plain")
        elif self.path == "/api/meta":
            self._send(200, json.dumps(SIM.meta()).encode(), "application/json")
        elif self.path == "/api/analytics":
            with SIM.lock:
                body = json.dumps(SIM.an.summary(pretty), separators=(",", ":")).encode()
            self._send(200, body, "application/json")
        elif self.path == "/api/snapshots":
            with SIM.lock:
                body = json.dumps(SIM.an.snapshots_json(), separators=(",", ":")).encode()
            self._send(200, body, "application/json")
        elif self.path.startswith("/api/export/"):
            name = self.path.rsplit("/", 1)[1]
            with SIM.lock:
                out = SIM.an.export(name)
            if out is None:
                return self._send(404, b"no such file", "text/plain")
            body, ctype = out
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Disposition", f'attachment; filename="arena-lab-{name}"')
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            seen = -1
            try:
                while True:
                    if SIM.version != seen:
                        seen = SIM.version
                        self.wfile.write(b"data: " + SIM.snapshot.encode() + b"\n\n")
                        self.wfile.flush()
                    time.sleep(0.05)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        if self.path != "/api/control":
            return self._send(404, b"not found", "text/plain")
        try:
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            out = SIM.control(msg)
        except Exception as e:  # report, never kill the server
            out = {"ok": False, "error": str(e)}
        self._send(200, json.dumps(out).encode(), "application/json")


def main():
    global SIM
    SIM = Simulation()
    threading.Thread(target=SIM.run, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.daemon_threads = True
    print(f"engine {SIM.vector.data_version}: {N_BATTLES} battles, {len(SIM.pool)} cards. UI at http://127.0.0.1:{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
