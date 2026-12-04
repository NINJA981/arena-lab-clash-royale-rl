"""Page 3: Deck Combinations & Maximum Win Percentage."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard.arena_lab import (
    compute_deck_combination_stats,
    load_arena_lab_dataset,
    load_self_eval_cache,
)

st.set_page_config(page_title="Deck Matchups & Max Win %", layout="wide")
st.title("Deck Combinations & Maximum Win Percentage")
st.caption("Evaluates maximum achievable win % for Model 1 and Model 2 across opponent archetypes and deck combinations.")

ds = load_arena_lab_dataset(prefer_live=True)
deck_stats = compute_deck_combination_stats(ds)
self_eval = load_self_eval_cache()

c1, c2, c3 = st.columns(3)
c1.metric("Model 1 Overall Win %", f"{deck_stats['overall_blue_win_rate']:.1%}")
c2.metric("Model 1 Best 20-Game Batch", f"{deck_stats['max_batch_win_rate']:.1%}")
c3.metric("Model 1 Worst 20-Game Batch", f"{deck_stats['min_batch_win_rate']:.1%}")

st.subheader("Model 1: Win % vs Enemy Archetype")
st.dataframe(deck_stats["archetype_summary"], width="stretch", hide_index=True)

col1, col2 = st.columns(2)
with col1:
    st.subheader("Best Matchups (Enemy Cards Model 1 Beats Most)")
    st.dataframe(deck_stats["opponent_card_matchups"].head(15), width="stretch", hide_index=True)
with col2:
    st.subheader("Hardest Matchups (Enemy Cards Model 1 Struggles Against)")
    st.dataframe(deck_stats["opponent_card_matchups"].tail(15).sort_values("blue_win_rate"), width="stretch", hide_index=True)

if self_eval:
    st.subheader("Model 2: Opponent Deck Sweep")
    opp_df = pd.DataFrame(self_eval["opponent_sweep"]).sort_values("win_rate", ascending=False)
    st.dataframe(opp_df[["opponent_deck", "n_games", "win_rate", "crowns_for", "crowns_against", "cards_per_game"]], width="stretch", hide_index=True)

    st.subheader("Model 2: Player Deck Variants (1-Card Swaps)")
    pl_df = pd.DataFrame(self_eval["player_sweep"]).sort_values("win_rate", ascending=False)
    best_row = pl_df.iloc[0]
    st.success(f"Max win rate in Model 2 deck sweep: **{best_row['win_rate']:.1%}** with `{best_row['player_deck']}`")
    st.dataframe(pl_df[["player_deck", "n_games", "win_rate", "crowns_for", "crowns_against", "cards_per_game"]], width="stretch", hide_index=True)
