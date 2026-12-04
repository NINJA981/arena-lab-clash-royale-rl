"""Page 2: Self-Evaluation Group & Lag Analysis (Model 2 vs Model 1)."""
from __future__ import annotations

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

from dashboard.arena_lab import (
    compute_baseline_summary,
    compute_heatmap_lag,
    load_arena_lab_dataset,
    load_self_eval_cache,
)

st.set_page_config(page_title="Self-Eval & Lag (Model 1 vs Model 2)", layout="wide")
st.title("Self-Evaluation Group & Lag Analysis")
st.caption("Compares Model 2 (Policy) against Model 1 (Simulated Baseline) across win rate, crowns, tempo, and spatial deployment.")

ds = load_arena_lab_dataset(prefer_live=True)
base = compute_baseline_summary(ds)
self_eval = load_self_eval_cache()

if not self_eval:
    st.warning("Self-evaluation cache (`runs/self_eval_arena_lab.json`) is not generated yet. Run `python -m agent.eval_arena_lab`.")
else:
    grp = pd.DataFrame(self_eval["self_eval_group"])
    grp["lag_vs_model1_pts"] = (grp["win_rate"] - base["win_rate"]) * 100.0

    c1, c2, c3, c4 = st.columns(4)
    mirror = grp.iloc[0]
    c1.metric("Model 1 (Baseline) Win %", f"{base['win_rate']:.1%}")
    c2.metric("Model 2 (Policy) Win %", f"{mirror['win_rate']:.1%}", f"{mirror['lag_vs_model1_pts']:+.1f} pts vs Model 1")
    c3.metric("Model 2 Crowns (For / Against)", f"{mirror['crowns_for']:.2f} / {mirror['crowns_against']:.2f}", f"{(mirror['crowns_for'] - base['crowns_for']):+.2f} vs Model 1")
    c4.metric("Model 2 Cards / Game", f"{mirror['cards_per_game']:.1f}", f"{(mirror['cards_per_game'] - base['cards_per_game']):+.1f} vs Model 1")

    st.subheader("Self-Evaluation Group Breakdown")
    st.dataframe(
        grp[["name", "n_games", "win_rate", "lag_vs_model1_pts", "loss_rate", "draw_rate", "crowns_for", "crowns_against", "cards_per_game", "cap_wait_lockup_rate"]],
        width="stretch",
        hide_index=True,
    )

    st.subheader("Spatial Heatmap Divergence (Model 2 minus Model 1)")
    lag = compute_heatmap_lag(np.array(self_eval["mirror_heatmap"]), np.array(ds.heatmaps["deploy_blue"]))
    m1, m2 = st.columns(2)
    m1.metric("Heatmap L1 Distance", f"{lag['l1_distance']:.3f}")
    m2.metric("Spatial Cosine Similarity", f"{lag['cosine_similarity']:.3f}")

    diff = lag["diff_prob"]
    diff_df = pd.DataFrame([(c, r, float(diff[r, c])) for r in range(32) for c in range(18)], columns=["col", "row", "diff"])
    diff_chart = (
        alt.Chart(diff_df)
        .mark_rect(stroke="#00000018", strokeWidth=0.5)
        .encode(
            x=alt.X("col:O", title="Col"),
            y=alt.Y("row:O", title="Row (0 = Blue backline)", sort="descending"),
            color=alt.Color("diff:Q", title="Model 2 - Model 1", scale=alt.Scale(scheme="redblue", domainMid=0)),
            tooltip=["col:O", "row:O", alt.Tooltip("diff:Q", format="+.4f")],
        )
        .properties(height=520, width=360)
    )
    z_df = pd.DataFrame(
        [
            {"zone": k, "model_2_share": lag["agent_zones"][k], "model_1_share": lag["baseline_zones"][k], "lag_pts": lag["zone_lag"][k] * 100.0}
            for k in lag["zone_lag"]
        ]
    )
    col_a, col_b = st.columns([1, 1])
    with col_a:
        st.altair_chart(diff_chart, width="content")
    with col_b:
        st.dataframe(z_df, width="stretch", hide_index=True)
