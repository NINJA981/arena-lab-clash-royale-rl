"""Live battle + decision visualizer.   streamlit run crbot/dashboard.py"""
import glob
import os
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
import torch

from crbot.model import PolicyNet, n_params
from crbot.sim import CARD_NAMES, H, W, ClashSim, ScriptedBot
from crbot.train import batch_obs, to_action

st.set_page_config(page_title="CR from-scratch agent", layout="wide")
st.title("Clash Royale agent: from-scratch PPO")

runs = sorted(glob.glob("runs/*/"))
run = st.sidebar.selectbox("Run", runs, index=len(runs) - 1 if runs else 0)
ckpts = sorted(glob.glob(f"{run}ckpt_*.pt"))
ck = st.sidebar.select_slider("Checkpoint", [os.path.basename(c) for c in ckpts], value=os.path.basename(ckpts[-1]))
speed = st.sidebar.slider("Delay per step (s)", 0.0, 0.5, 0.08)
seed = st.sidebar.number_input("Match seed", 0, 99999, 1)
net = PolicyNet(); net.load_state_dict(torch.load(f"{run}{ck}")); net.eval()
st.sidebar.metric("Parameters", f"{n_params(net):,}", "limit 10M")

c_live, c_side = st.columns([3, 2])
curve_box = st.empty()
log_path = f"{run}log.csv"
if os.path.exists(log_path):
    df = pd.read_csv(log_path)
    curve_box.line_chart(df.set_index("steps")[["mean_return", "win_rate"]])


def draw(sim, heat, chosen):
    fig, ax = plt.subplots(figsize=(4.2, 7.4))
    ax.imshow(heat, cmap="magma", alpha=0.8, extent=(0, W, H, 0), vmin=0)
    ax.axhspan(15, 17, color="#3b82f6", alpha=0.35)
    for t in sim.towers:
        ax.add_patch(plt.Rectangle((t.x - 1, t.y - 1), 2, 2, color="#22c55e" if t.team == 0 else "#ef4444",
                                   alpha=0.9 if t.alive else 0.15))
        ax.text(t.x, t.y, f"{max(t.hp, 0):.0f}", ha="center", va="center", fontsize=6, color="w")
    for u in sim.units:
        ax.scatter(u.x, u.y, c="#22c55e" if u.team == 0 else "#ef4444", s=45, edgecolors="w", zorder=3)
    if chosen is not None:
        ax.scatter(chosen[0] + .5, chosen[1] + .5, marker="x", c="cyan", s=140, zorder=4)
    ax.set_xlim(0, W); ax.set_ylim(H, 0); ax.set_xticks([]); ax.set_yticks([])
    fig.tight_layout(); return fig


if st.button("▶ Play live match", type="primary"):
    sim = ClashSim(int(seed)); bot = ScriptedBot(sim, 1, 0.25, seed=int(seed))
    arena, info = c_live.empty(), c_side.empty()
    lat = []
    while not sim.done:
        g, v, m, hc = batch_obs([sim])
        t0 = time.perf_counter()
        with torch.no_grad():
            cl, tl, val = net._dists(g, v, m, hc)
        act, *_ = net.act(g, v, m, hc, greedy=True)
        lat.append((time.perf_counter() - t0) * 1000)
        probs = torch.softmax(cl, -1)[0].numpy()
        card = int(act[0, 0]); heat = np.zeros((H, W))
        if card < 4:
            heat = torch.softmax(tl[0, card], -1).reshape(H, W).numpy()
        a = to_action(act[0])
        sim.step(a, bot.act())
        arena.pyplot(draw(sim, heat, None if a is None else (a[1], a[2]))); plt.close("all")
        names = [CARD_NAMES[c] for c in sim.players[0].hand] + ["wait"]
        with info.container():
            st.metric("Elixir", f"{sim.players[0].elixir:.1f}", f"t={sim.t:.0f}s")
            st.metric("Inference latency", f"{lat[-1]:.1f} ms", f"avg {np.mean(lat):.1f} ms")
            st.metric("Value estimate", f"{float(val[0]):+.2f}")
            st.bar_chart(pd.DataFrame({"confidence": probs}, index=names))
            st.write(f"Crowns  you {sim.crowns(0)} – {sim.crowns(1)} bot")
        time.sleep(speed)
    st.success({0: "Agent wins", 1: "Bot wins", -1: "Draw"}[sim.winner])
