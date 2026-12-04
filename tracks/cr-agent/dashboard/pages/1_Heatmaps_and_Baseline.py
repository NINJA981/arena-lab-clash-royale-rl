"""Page 1: Model 1 Heatmaps & Simulated Baseline."""
from __future__ import annotations

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

from dashboard.arena_lab import compute_baseline_summary, load_arena_lab_dataset

st.set_page_config(page_title="Model 1 Heatmaps & Baseline", layout="wide")
st.title("Model 1: Heatmaps & Simulated Baseline")
st.caption("Analytic dataset heatmaps (deployments, unit presence, snapshot growth) and simulated baseline metrics.")

prefer_live = st.sidebar.checkbox("Fetch live analytic dataset", value=True)
if st.sidebar.button("Refresh Model 1 dataset"):
    st.cache_data.clear()

ds = load_arena_lab_dataset(prefer_live=prefer_live)
base = compute_baseline_summary(ds)

st.info(f"Dataset source: **Model 1 Analytic Service** | Engine version: `{ds.metadata.get('data_version', '-')}`")

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Model 1 battles", f"{base['n_battles']}")
c2.metric("Model 1 win rate", f"{base['win_rate']:.1%}")
c3.metric("Avg crowns (for / against)", f"{base['crowns_for']:.2f} / {base['crowns_against']:.2f}")
c4.metric("Avg plays / game", f"{base['cards_per_game']:.1f}")
c5.metric("Avg duration", f"{base['avg_duration_s']:.1f}s")

st.caption(f"Model 1 deck: `{base['blue_deck']}`")

layer = st.selectbox("Heatmap layer", ["deploy_blue", "deploy_red", "presence_blue", "presence_red"])
grid = np.array(ds.heatmaps[layer], dtype=float)
rows, cols = grid.shape
hm_df = pd.DataFrame([(c, r, float(grid[r, c])) for r in range(rows) for c in range(cols)], columns=["col", "row", "value"])
hm_df["share"] = hm_df["value"] / max(1.0, hm_df["value"].sum())

scheme = "blues" if "blue" in layer else "reds"
chart = (
    alt.Chart(hm_df)
    .mark_rect(stroke="#00000018", strokeWidth=0.5)
    .encode(
        x=alt.X("col:O", title="Arena Column (0-17)"),
        y=alt.Y("row:O", title="Arena Row (0 = Blue backline, 31 = Red backline)", sort="descending"),
        color=alt.condition("datum.value > 0", alt.Color("value:Q", scale=alt.Scale(scheme=scheme)), alt.value("#111622")),
        tooltip=["col:O", "row:O", alt.Tooltip("value:Q", format=".1f"), alt.Tooltip("share:Q", format=".2%")],
    )
    .properties(height=540, width=360)
)
st.altair_chart(chart, width="content")

if ds.snapshots:
    st.subheader("Snapshot Growth Over Batches")
    snap_rows = []
    for s in ds.snapshots:
        g = np.array(s.get(layer, ds.heatmaps[layer]), dtype=float)
        snap_rows.append({"batch": s.get("batch", len(snap_rows) + 1), "total": float(g.sum()), "max_tile": float(g.max())})
    sdf = pd.DataFrame(snap_rows)
    st.line_chart(sdf.set_index("batch")[["total", "max_tile"]])
