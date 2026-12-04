"""Evaluate a checkpoint against naive opponents, on fixed held-out seeds.

Opponents (the enemy side of every game):
  random  - uniformly random legal action every step (plays a card whenever one is affordable)
  idle    - never plays a card (always "wait")
  bot     - the simulator's built-in scripted bot (same as agent.common.evaluate)

Seeds start at EVAL_SEED0 (never used in training). Writes runs/<--out> (default runs/eval_baselines.json).

  .venv/bin/python -m agent.eval_baselines --ckpt checkpoints/ppo/final.pt --games 1000
  .venv/bin/python -m agent.eval_baselines --ckpt init --games 1000 --out eval_baselines_init.json
"""
from __future__ import annotations

import argparse
import json
import math
import time

import numpy as np
import torch

from agent.common import EVAL_SEED0, EVAL_TEMPS, RUNS, evaluate, load_policy
from sim.env import CREnv, random_masked_actions


def wilson(w: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = w / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / d, (c + h) / d)


@torch.no_grad()
def vs_scripted_enemy(policy, kind: str, n_games: int, workers: int, seed0: int) -> dict:
    dev = next(policy.parameters()).device
    rng = np.random.default_rng(seed0)
    results = [None] * n_games
    with CREnv(n_games, workers, enemy="policy") as env:
        obs, mask = env.reset(seeds=[seed0 + i for i in range(n_games)])
        active = np.ones(n_games, dtype=bool)
        while active.any():
            a, _, _ = policy.act(torch.from_numpy(obs).to(dev), torch.from_numpy(mask).to(dev), **EVAL_TEMPS)
            if kind == "random":
                ea = random_masked_actions(env.enemy_mask, rng)
            else:  # idle
                ea = np.zeros(n_games, dtype=np.int64)
            obs, mask, _, done, infos = env.step(a.cpu().numpy(), ea)
            for i in np.flatnonzero(active & done):
                results[i] = infos[i]
                active[i] = False
    w = sum(r["winner"] == "player" for r in results)
    l = sum(r["winner"] == "enemy" for r in results)
    return {
        "win_rate": w / n_games,
        "loss_rate": l / n_games,
        "draw_rate": (n_games - w - l) / n_games,
        "crowns_for": float(np.mean([r["crowns"][0] for r in results])),
        "crowns_against": float(np.mean([r["crowns"][1] for r in results])),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="checkpoints/ppo/final.pt", help='checkpoint path, or "init" for the untrained model')
    ap.add_argument("--out", default="eval_baselines.json", help="file name under runs/")
    ap.add_argument("--games", type=int, default=500)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--opponents", default="random,idle,bot")
    a = ap.parse_args()

    if a.ckpt == "init":  # control: the untrained network, built exactly as agent/train_bc.py builds it
        from agent.model import Policy, device
        torch.manual_seed(0)
        policy, meta = Policy().to(device()).eval(), {"phase": "random init", "seed": 0}
    else:
        policy, meta = load_policy(a.ckpt)
    n_params = sum(p.numel() for p in policy.parameters())
    out = {"checkpoint": a.ckpt, "meta": meta, "n_params": n_params, "games_per_opponent": a.games,
           "seed0": EVAL_SEED0, "decoding": EVAL_TEMPS, "results": {}}
    print(f"{a.ckpt}: {n_params:,} parameters, {a.games} games per opponent, seeds {EVAL_SEED0}..")
    for opp in a.opponents.split(","):
        t0 = time.time()
        if opp == "bot":
            r = evaluate(policy, n_games=a.games, workers=a.workers)
            r.pop("heatmap", None)
        else:
            r = vs_scripted_enemy(policy, opp, a.games, a.workers, EVAL_SEED0)
        w = round(r["win_rate"] * a.games)
        lo, hi = wilson(w, a.games)
        r.update(wins=w, games=a.games, wilson95=[round(lo, 4), round(hi, 4)], seconds=round(time.time() - t0, 1))
        out["results"][opp] = r
        print(f"  vs {opp:6s}  {w}/{a.games} = {r['win_rate']:.1%}  (95% CI {lo:.1%}-{hi:.1%})  "
              f"draws {r['draw_rate']:.1%}  crowns {r['crowns_for']:.2f}-{r['crowns_against']:.2f}  ({r['seconds']}s)")
    RUNS.mkdir(exist_ok=True)
    (RUNS / a.out).write_text(json.dumps(out, indent=1))
    print(f"wrote runs/{a.out}")


if __name__ == "__main__":
    main()
