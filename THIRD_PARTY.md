# Third-party components

| Component | Used by | How | Licence |
|---|---|---|---|
| Open-source Clash Royale clone (simulator + its built-in scripted bot) | `agents/cr-agent` | Training/eval environment and imitation teacher. Used **unmodified**, not shipped; fetched by `npm run setup:sim -- <url>` (pinned commit `23b483e5`) | upstream's |
| Hasty-CR (`tools/league/model.py`) | `agents/cr-agent` | Architecture **ideas** only (token board, card pointer + wait logit, 18×32 tile head). No code or weights | MIT |
| RoyaleSim 0.1.66 / RoyaleGym 0.1.35 | `agents/royale-lab` | Simulator, installed from PyPI | upstream's |
| ClashRoyaleBuildABot | `agents/royale-lab/vendor/` | Screen perception (detectors) for the live path; not a gameplay policy | MIT (see its `LICENSE.md`) |
| Private Java battle engine | `agents/arena-lab` | Simulator; not distributed (`ARENA_ENGINE_INSTALL`, `ARENA_TABLES`) | team-internal |
| PyTorch, NumPy, OpenCV, Streamlit, scrcpy, adb | all | Libraries and tools | their own |

No pre-trained gameplay or policy weights are used by any agent. Every policy is trained from random initialisation in this project.
