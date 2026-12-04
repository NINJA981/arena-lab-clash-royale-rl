# bridge: GameView -> battle engine v4 observation -> model -> Play

Owner of `./contracts.py` (`Unit`, `GameView`, `Play`, the `decisions.jsonl` shape).

## Setup (every shell)
```powershell
$env:ARENA_ENGINE_INSTALL='<engine-install>'; $env:ARENA_TABLES='<tables>'   # optional: ARENA_JAVA_HOME, ARENA_TMP
$py='python'
```
No extra packages. The live loop needs no JVM (schema from the checkpoint's metadata, card/row facts from `facts.json`); the sim scripts start battle engine.

## Run
| What | Command |
|---|---|
| Rebuild `facts.json` (costs, rows, tower hp, deploy zones, the battle engine's default header; ~15 s) | `& $py bridge\facts.py` |
| Round-trip test (characters only, as a detector sees) | `& $py bridge\roundtrip.py --battles 4 --steps 600 [--checkpoint <pt>]` |
| Round-trip with spells as units too | add `--effects` |
| Sim demo -> `bridge/decisions.jsonl` | `& $py bridge\run_sim_demo.py --checkpoint runs\exp3_small_hog_mix\best.pt --battles 3 [--realtime] [--opponent scripted\|random]` |
| Live loop, dry run (stubs until agents 1-3 deliver) | `& $py bridge\run_live.py --checkpoint <pt> [--seconds 10]` |
| Live with taps (Training Camp only) | `& $py bridge\run_live.py --checkpoint <pt> --live --serial <adb-serial>` |

`run_live.py` imports `vision.state` (`grab`, `read_state`), `vision.detector` (`detect`) and `control` (`Tapper`) when present, else stubs them. It taps **only** with `--live` and a real `control.Tapper` and real vision (it exits otherwise), only when `view.screen == "battle"`, at most one play per 0.5 s.

## Files
- `obs.py`: `ObsBuilder` (keeps per-battle memory) and `obs_from_view(view, schema, vocab, ...) -> (int32[7024], bool[2307])`. Call `builder.note_play(play, card, t)` after each play sent.
- `actions.py`: action index <-> `Play` (0 wait; `1 + slot*576 + ty*18 + tx`; 2305/2306 abilities; checked against the battle engine's `Schema.play/decode` and docs "The action"), top-k, heatmap `heat[ty][tx]` (32x18, ty 0 = our back line, draw at the bottom).
- `policy.py`: loads a `train.py` checkpoint (`Policy` + `args`; metadata from the checkpoint, its run folder, or exp1's).
- `decisions.py`: writes the contract's lines (+ extras `source`, `model`, `params`, `battle`).
- `sim_view.py`: `view_from_sim` — a battle engine seat as the screen shows it.
- `roundtrip.py`, `run_sim_demo.py`, `run_live.py`, `facts.py`, `common.py`.

## Round-trip results (4 battles x 600 decisions x 2 seats, ScriptedBot both sides, Hog 2.6)
Model-read header fields exact (characters-only view): **28 of 31** — elixir, elixir_reserved, hand_card, hand_cost, hand_pending, hand_refill_ms, next_card, deck, all 12 tower hp/max, crowns x2, time_ms, section_left_ms, full_bar_ms, overtime, play_open_in_ticks, pending_count: **100%**. Not exact: `enemy_seen` 66%, `enemy_elixir` 38% (MAE 0.73 elixir), `entity_count` 56% — all three because a characters-only detector never sees spells. With `--effects` (spells visible): 30/31, only `enemy_elixir` 56% (MAE 0.09 elixir).

Entity rows: recall and precision 100%; row, kind, side, x, y, max_hp 100%; dx/dy 99.96%; flags 99.9%; state 92% (attacking vs standing guessed); hp 85% (vision has no hp: assumed full).

Mask: slot open/closed 100%; tiles IoU 1.000 (Hog 2.6), 0.998 (default deck). In `run_sim_demo` 0 plays out of ~140 were refused by the battle engine's own mask.

Model on true vs rebuilt observation: exp1_vs_random `policy.pt` (trained) total variation 0.003, argmax agrees 99.3%; exp3 `best.pt` (update 0) TV 0.0001, argmax 98.1%. Reports: `roundtrip_report.json`, `roundtrip_effects.json`, `roundtrip_exp1.json`.

## What vision cannot give (and what the bridge puts there)
- Own unit hp / enemy hp: max_hp (full). Units' targets, timers, buffs, aims, shield: the battle engine's "none" defaults.
- Unit `state`: deploying for 0.75 s after first seen, moving if it moved, attacking if still and near an opposing unit/tower, else standing.
- `elixir_reserved`, pending rows, `hand_pending`, `hand_refill_ms`, `queue`: from the plays the bridge itself sent (battle engine semantics: a play waits 20 ticks; the screen's elixir + waiting costs = the battle engine's `elixir`).
- `enemy_seen`, enemy play rows, `enemy_play_count`, `enemy_elixir`: counted from new enemy units (one play per card per frame); spells only if the detector reports them. Enemy play point = where the unit was first seen.
- Overtime: inferred when the clock restarts; without a clock, from elapsed time.
- `seat` 0, `deck_level` 11, entity `level` 11, tower max hp at level 11 (4824/3052): Training Camp levels differ, the model reads fractions.
- `tick`, `episode_step`, ids: from the clock / frame count (not read by the model).

## Open issues
- Real Clash Royale deducts elixir at the drop and swaps the hand card at once; the bridge maps that to the battle engine's 1 s pending, but the phone timing is untested.
- Hand slot order must be left to right as the battle engine's `hand_card`; tower "left" = x 3500 in our frame (verified in the round trip).
- `strategy` is always null (no strategy actions in the model yet).
- Module names for agents 1-3 are guesses (`vision.state.read_state`, `vision.detector.detect`, `control.Tapper`); adjust `run_live.find` lists when they land.
