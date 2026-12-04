"""Sim-as-device demo: a checkpoint plays seat 0 against the ScriptedBot, and every decision goes
through the bridge exactly as live (sim state -> GameView -> obs -> model -> Play) into decisions.jsonl.

    python bridge/run_sim_demo.py --checkpoint models/ppo/best.pt \
        [--battles 3] [--realtime] [--greedy] [--out bridge/decisions.jsonl]

--realtime paces decisions at the game's speed (4 per second), so the dashboard looks live.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np  # noqa: E402
from common import INSTALL, TABLES, load_facts, set_env  # noqa: E402

from actions import decode, encode  # noqa: E402
from contracts import Play  # noqa: E402
from decisions import DecisionLog  # noqa: E402
from obs import ObsBuilder  # noqa: E402
from sim_view import view_from_sim  # noqa: E402


def main(argv=None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--checkpoint", default=str(Path(__file__).resolve().parents[1] / "models" / "ppo" / "best.pt"))
    p.add_argument("--battles", type=int, default=3, help="battles played one after another")
    p.add_argument("--opponent", default="scripted", choices=["scripted", "random", "wait"])
    p.add_argument("--opponent-deck", default=None, help="default: the checkpoint's deck")
    p.add_argument("--out", default=str(Path(__file__).resolve().parent / "decisions.jsonl"))
    p.add_argument("--realtime", action="store_true", help="4 decisions a second, like the game")
    p.add_argument("--greedy", action="store_true", help="argmax instead of sampling")
    p.add_argument("--effects", action="store_true", help="the 'vision' also sees spells")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--verbose", action="store_true", help="print each refused play")
    p.add_argument("--device", default="cpu")
    args = p.parse_args(argv)
    set_env()
    from crforge_env import ScriptedBot, VectorBattle, random_opponent, wait_opponent

    from policy import ModelPolicy

    policy = ModelPolicy(args.checkpoint, args.device)
    facts = load_facts()
    costs = {c: d["cost"] for c, d in facts["cards"].items()}
    deck = policy.deck
    opp_deck = args.opponent_deck.split(",") if args.opponent_deck else deck
    log = DecisionLog(args.out)
    rng = np.random.default_rng(args.seed)
    print(f"{policy.name} (update {policy.update}, {policy.parameters:,} parameters) vs "
          f"{args.opponent}; deck {','.join(deck)}; writing {args.out}", flush=True)  # fmt: skip
    results = []
    with VectorBattle(1, 1, install=INSTALL, tables=TABLES) as v:
        s = v.schema
        assert policy.vocab == v.vocabulary, "checkpoint vocabulary differs from the tables'"
        if args.opponent == "scripted":
            opponent = ScriptedBot().bind(v)
        else:
            opponent = random_opponent if args.opponent == "random" else wait_opponent
        v.set_autoreset(False)
        builder = ObsBuilder(s, v.vocabulary, deck=deck, facts=facts)
        for battle in range(args.battles):
            v.reset([args.seed * 1000 + battle], deck, opp_deck)
            builder.reset()
            refused = plays = steps = 0
            t_wall = time.perf_counter()
            while not v.dones[0]:
                t0 = time.perf_counter()
                view = view_from_sim(v, 0, 0, costs, effects=args.effects)
                t1 = time.perf_counter()
                obs, mask = builder.build(view)
                probs = policy.probs(obs, mask)
                action = policy.act(probs, rng, greedy=args.greedy)
                t2 = time.perf_counter()
                d = decode(action, s.hand_slots)
                given = 0
                if isinstance(d, Play):
                    if v.masks[0, 0, encode(d)]:
                        given = encode(d)
                        builder.note_play(d, view.hand[d.slot], view.t)
                        plays += 1
                    else:
                        refused += 1  # the bridge's mask opened a tile the engine's did not
                        if args.verbose:
                            tm = v.masks[0, 0, 1 : s.first_ability].reshape(s.hand_slots, -1)
                            print(f"  refused {view.hand[d.slot]}@{d.tx},{d.ty} slot open in "
                                  f"engine: {bool(tm[d.slot].any())}, elixir {view.elixir:.2f}, "
                                  f"t {view.t:.2f}")  # fmt: skip
                strategy = None
                log.record(view.t, view, probs, action if given or d is None else 0,
                           {"vision": (t1 - t0) * 1000, "model": (t2 - t1) * 1000, "tap": 0.0},
                           strategy, extra={"source": "sim", "battle": battle,
                                            "model": policy.name, "params": policy.parameters})  # fmt: skip
                o_act = opponent(v.observations[0, 1], v.masks[0, 1], rng)
                v.step([given, o_act])
                steps += 1
                if args.realtime:
                    time.sleep(max(0.0, steps * 0.25 - (time.perf_counter() - t_wall)))
            info = v.info(0)
            won = {0: "won", 1: "lost"}.get(info["winner"], "draw/cut")
            results.append(won)
            print(f"battle {battle}: {won} {info['crowns_0']}-{info['crowns_1']} crowns, "
                  f"{steps} decisions, {plays} plays, {refused} refused by the engine's mask",
                  flush=True)  # fmt: skip
    log.close()
    print("results:", {r: results.count(r) for r in set(results)})


if __name__ == "__main__":
    main()
