"""Evaluate checkpoints + random baseline vs the scripted bot; write curves.

    python -m crbot.evaluate --run runs/main --games 40
"""
import argparse
import glob
import json
import os
import random

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch

from .model import PolicyNet
from .sim import ClashSim, ScriptedBot, random_agent_action
from .train import batch_obs, to_action


def play_games(policy, n, seed0=10_000):
    """policy: None => random baseline, else PolicyNet (greedy-ish sampled). Returns win/draw/loss + crown diff."""
    res, rng = [], random.Random(seed0)
    for g in range(n):
        s = ClashSim(seed0 + g); bot = ScriptedBot(s, 1, 0.25, seed=seed0 + g)
        while not s.done:
            if policy is None:
                a = random_agent_action(s, rng)
            else:
                gr, v, m, hc = batch_obs([s])
                with torch.no_grad():
                    act, *_ = policy.act(gr, v, m, hc)
                a = to_action(act[0])
            s.step(a, bot.act())
        res.append((s.winner, s.crowns(0) - s.crowns(1)))
    w = [r[0] for r in res]
    return dict(win=w.count(0) / n, draw=w.count(-1) / n, loss=w.count(1) / n,
                crown_diff=float(np.mean([r[1] for r in res])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="runs/main")
    ap.add_argument("--games", type=int, default=40)
    a = ap.parse_args()
    out = {"random_baseline": play_games(None, a.games)}
    print("random baseline:", out["random_baseline"])
    rows = []
    for f in sorted(glob.glob(f"{a.run}/ckpt_*.pt")):
        it = int(os.path.basename(f)[5:8])
        net = PolicyNet(); net.load_state_dict(torch.load(f)); net.eval()
        r = play_games(net, a.games); r["iter"] = it; rows.append(r)
        print(f"ckpt {it:3d}: win {r['win']:.2f} loss {r['loss']:.2f} crown_diff {r['crown_diff']:+.2f}", flush=True)
    df = pd.DataFrame(rows); df.to_csv(f"{a.run}/eval.csv", index=False)
    json.dump(out, open(f"{a.run}/baseline.json", "w"))

    log = pd.read_csv(f"{a.run}/log.csv")
    fig, ax = plt.subplots(1, 3, figsize=(15, 4))
    ax[0].plot(log.steps, log.mean_return); ax[0].set(title="Training return (shaped)", xlabel="env steps")
    ax[1].plot(log.steps, log.entropy); ax[1].set(title="Policy entropy", xlabel="env steps")
    ax[2].plot(df.iter, df.win, marker="o", label="trained (greedy eval)")
    ax[2].axhline(out["random_baseline"]["win"], color="r", ls="--", label="random baseline")
    ax[2].set(title=f"Win-rate vs scripted bot ({a.games} games/ckpt)", xlabel="PPO iteration", ylim=(0, 1)); ax[2].legend()
    plt.tight_layout(); plt.savefig(f"{a.run}/curves.png", dpi=120)
    print("saved", f"{a.run}/curves.png")


if __name__ == "__main__":
    main()
