# Third-party components

| Component | Used by | How | Licence |
|---|---|---|---|
| [Tamoura/clash-royale-clone](https://github.com/Tamoura/clash-royale-clone) (simulator + its built-in scripted bot) | `agents/cr-agent` | Training/eval environment and imitation teacher. Used **unmodified**, not shipped; fetched by `npm run setup:sim -- <url>` (pinned commit `23b483e5`) | none stated upstream |
| Hasty-CR (`tools/league/model.py`) | `agents/cr-agent` | Architecture **ideas** only (token board, card pointer + wait logit, 18×32 tile head). No code or weights | MIT |
| RoyaleSim 0.1.66 / RoyaleGym 0.1.35 | `agents/royale-lab` | Simulator, installed from PyPI | upstream's |
| ClashRoyaleBuildABot | `agents/royale-lab/vendor/` | Screen perception (detectors) for the live path; not a gameplay policy | MIT (see its `LICENSE.md`) |
| [crforge](https://github.com/voonhous/crforge) (Apache-2.0, by voonhous) | `agents/arena-lab` | Java battle simulator, its Python bridge and scripted bot; not shipped here (`ARENA_ENGINE_INSTALL`, `ARENA_TABLES`). Also produced `agents/arena-lab/data/sim_dataset/` | Apache-2.0 |
| PyTorch, NumPy, OpenCV, Streamlit, scrcpy, adb | all | Libraries and tools | their own |

No pre-trained gameplay or policy weights are used by any agent. Every policy is trained from random initialisation in this project.
