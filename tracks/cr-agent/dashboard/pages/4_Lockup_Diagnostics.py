"""Page 4: Elixir & Tempo Lockup Diagnostics."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard.arena_lab import (
    compute_lockup_diagnostics,
    load_arena_lab_dataset,
    load_self_eval_cache,
)

st.set_page_config(page_title="Lockup Diagnostics", layout="wide")
st.title("Elixir & Tempo Lockup Diagnostics")
st.caption("Measures elixir-cap stalls (>= 9.5 elixir) and long play gaps (> 8s) in Model 1 and Model 2.")

ds = load_arena_lab_dataset(prefer_live=True)
lk = compute_lockup_diagnostics(ds)
self_eval = load_self_eval_cache()

c1, c2, c3, c4 = st.columns(4)
c1.metric("Model 1 At-Cap Plays (>=9.5)", f"{lk['at_cap_share']:.1%}")
c2.metric("Long Play Gaps (>8s)", f"{lk['long_gap_share']:.1%}")
c3.metric("Win % Without Lockup", f"{lk['win_rate_without_lockup']:.1%}")
c4.metric("Win % With Lockup", f"{lk['win_rate_with_lockup']:.1%}", f"{(lk['win_rate_with_lockup'] - lk['win_rate_without_lockup']) * 100:+.1f} pts")

st.write(f"Median gap between plays: **{lk['median_gap_s']:.2f}s** | 95th percentile gap: **{lk['p95_gap_s']:.2f}s** | Battles flagged with lockup: **{lk['lockup_battle_share']:.1%}**")

if self_eval:
    st.subheader("Model 2 Lockup Rates During Self-Evaluation")
    sdf = pd.DataFrame(self_eval["self_eval_group"])
    st.dataframe(
        sdf[["name", "win_rate", "cap_step_share", "cap_wait_lockup_rate", "mean_max_consec_cap_wait_s"]],
        width="stretch",
        hide_index=True,
    )

st.subheader("Worst Lockup Battles in Model 1")
worst = lk["per_battle"].sort_values(["long_gaps", "cap_rate"], ascending=False).head(20)
st.dataframe(
    worst[["batch", "battle", "outcome", "crowns_blue", "crowns_red", "plays", "cap_plays", "long_gaps", "max_gap_s", "cap_rate"]],
    width="stretch",
    hide_index=True,
)
