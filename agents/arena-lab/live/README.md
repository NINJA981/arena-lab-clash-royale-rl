# Live path

Training Camp / Friendly Battles only.

Expected pipeline:

1. Capture frame + HUD signals → `GameView` (`bridge/contracts.py`)
2. `ObsBuilder` → model input
3. Policy → `Play(slot, tx, ty)` or wait
4. Calibrated tap → device
5. Append telemetry line for the dashboard

Entry points live under `bridge/` (`run_live.py`, `run_sim_demo.py`) until device calibration assets are committed.
