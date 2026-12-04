"""PPO from random weights against the scripted bot. Logs CSV + checkpoints.

    python -m crbot.train --iters 150
"""
import argparse
import csv
import os
import random
import time

import numpy as np
import torch

from .model import PolicyNet, hand_tensor, n_params
from .sim import ClashSim, ScriptedBot, W


def make_envs(n, seed0):
    sims = [ClashSim(seed0 + i) for i in range(n)]
    bots = [ScriptedBot(s, 1, aggression=random.Random(seed0 + i).uniform(0.15, 0.4), seed=seed0 + i)
            for i, s in enumerate(sims)]
    return sims, bots


def batch_obs(sims):
    obs = [s.observe() for s in sims]
    g = torch.from_numpy(np.stack([o[0] for o in obs]))
    v = torch.from_numpy(np.stack([o[1] for o in obs]))
    m = torch.from_numpy(np.stack([o[2] for o in obs]))
    return g, v, m, hand_tensor(sims)


def to_action(a):
    card, tile = int(a[0]), int(a[1])
    return None if card >= 4 else (card, tile % W, tile // W)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iters", type=int, default=150)
    ap.add_argument("--envs", type=int, default=16)
    ap.add_argument("--steps", type=int, default=128)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="runs/main")
    ap.add_argument("--ckpt_every", type=int, default=10)
    a = ap.parse_args()

    torch.manual_seed(a.seed); np.random.seed(a.seed); random.seed(a.seed)
    os.makedirs(a.out, exist_ok=True)
    net = PolicyNet()
    opt = torch.optim.Adam(net.parameters(), lr=3e-4, eps=1e-5)
    print(f"params: {n_params(net):,}  (limit 10,000,000)  — random init, no pretrained weights")

    sims, bots = make_envs(a.envs, a.seed * 1000)
    ep_ret = np.zeros(a.envs); recent = []; wins = []
    log = open(f"{a.out}/log.csv", "w", newline="")
    w = csv.writer(log)
    w.writerow(["iter", "steps", "mean_return", "win_rate", "policy_loss", "value_loss", "entropy", "sps"])
    torch.save(net.state_dict(), f"{a.out}/ckpt_000.pt")
    total = 0

    for it in range(1, a.iters + 1):
        t0 = time.time()
        B, T = a.envs, a.steps
        G = torch.zeros(T, B, *sims[0].observe()[0].shape); V = torch.zeros(T, B, sims[0].observe()[1].shape[0])
        M = torch.zeros(T, B, 5, dtype=torch.bool); HC = torch.zeros(T, B, 4, dtype=torch.long)
        A = torch.zeros(T, B, 2, dtype=torch.long); LP = torch.zeros(T, B); VAL = torch.zeros(T, B)
        R = torch.zeros(T, B); D = torch.zeros(T, B)
        for t in range(T):
            g, v, m, hc = batch_obs(sims)
            with torch.no_grad():
                act, lp, _, val = net.act(g, v, m, hc)
            G[t], V[t], M[t], HC[t], A[t], LP[t], VAL[t] = g, v, m, hc, act, lp, val
            for i, (s, b) in enumerate(zip(sims, bots)):
                r = s.step(to_action(act[i]), b.act())
                R[t, i] = r; ep_ret[i] += r
                if s.done:
                    D[t, i] = 1; recent.append(ep_ret[i]); wins.append(float(s.winner == 0))
                    ep_ret[i] = 0
                    s.reset(); bots[i].p = random.uniform(0.15, 0.4)
        total += T * B
        with torch.no_grad():
            g, v, m, hc = batch_obs(sims)
            last = net.act(g, v, m, hc)[3]
        adv = torch.zeros(T, B); gae = 0
        for t in reversed(range(T)):
            nv = last if t == T - 1 else VAL[t + 1]
            delta = R[t] + 0.99 * nv * (1 - D[t]) - VAL[t]
            gae = delta + 0.99 * 0.95 * (1 - D[t]) * gae
            adv[t] = gae
        ret = adv + VAL
        fl = lambda x: x.reshape(T * B, *x.shape[2:])
        bg, bv, bm, bhc, ba, blp, badv, bret = map(fl, (G, V, M, HC, A, LP, adv, ret))
        pl_s = vl_s = en_s = 0.0; n = 0
        for _ in range(4):
            perm = torch.randperm(T * B)
            for k in range(0, T * B, 512):
                idx = perm[k:k + 512]
                _, lp, ent, val = net.act(bg[idx], bv[idx], bm[idx], bhc[idx], action=ba[idx])
                ratio = (lp - blp[idx]).exp()
                ad = (badv[idx] - badv[idx].mean()) / (badv[idx].std() + 1e-8)
                pl = -torch.min(ratio * ad, ratio.clamp(0.8, 1.2) * ad).mean()
                vl = 0.5 * (val - bret[idx]).pow(2).mean()
                loss = pl + 0.5 * vl - 0.01 * ent.mean()
                opt.zero_grad(); loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 0.5); opt.step()
                pl_s += pl.item(); vl_s += vl.item(); en_s += ent.mean().item(); n += 1
        mr = float(np.mean(recent[-32:])) if recent else 0.0
        wr = float(np.mean(wins[-32:])) if wins else 0.0
        sps = T * B / (time.time() - t0)
        w.writerow([it, total, f"{mr:.4f}", f"{wr:.3f}", f"{pl_s/n:.4f}", f"{vl_s/n:.4f}", f"{en_s/n:.3f}", f"{sps:.0f}"])
        log.flush()
        print(f"it {it:4d} steps {total:8d} ret {mr:+.3f} win {wr:.2f} ent {en_s/n:.2f} sps {sps:.0f}", flush=True)
        if it % a.ckpt_every == 0 or it == a.iters:
            torch.save(net.state_dict(), f"{a.out}/ckpt_{it:03d}.pt")
    torch.save(net.state_dict(), f"{a.out}/final.pt")


if __name__ == "__main__":
    main()
