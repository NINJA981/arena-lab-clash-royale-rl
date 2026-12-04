# crforge setup notes (vendor/crforge)

Status (2026-12-04): **cloned, NOT built, NOT smoke-tested.** Blocked by a full disk.

## Blocker: disk full

- `df -h /System/Volumes/Data`: 228 GiB, **192 MiB free (100 %)**.
- `brew install --cask temurin@21` failed: "Free up space on the filesystems containing
  /opt/homebrew/var/homebrew/tmp/.caskroom/... and /private/tmp".
- The build also needs Gradle 9.9.3 (wrapper, not in ~/.gradle/wrapper/dists; only 8.9, 8.14 and 9.6.1 are there),
  its dependencies, and the game tables. That is several hundred MB in all. At 192 MiB free, continuing could
  also make the running training servers (ports 8765/8766) fail on writes, so I stopped. Nothing was deleted.
- Big candidates to free space (user's call, not touched): ~/.gradle/caches 4.8G, ~/Library/Caches 5.9G,
  ~/.cache 2.5G (hyperframes 1.0G, uv 534M, huggingface 468M, firebase 408M), ~/Downloads 4.6G.
  `brew cleanup` would free about 240M of Homebrew cache. Aim for at least 3 GB free.

## Java

**Java 21 is already installed** by Minecraft, a full JDK with javac:
`~/Library/Application Support/minecraft/runtime/java-runtime-delta/osx-arm64/java-runtime-delta/jre.bundle/Contents/Home` (21.0.7).
Build with it (no install needed):

```bash
J="$HOME/Library/Application Support/minecraft/runtime/java-runtime-delta/osx-arm64/java-runtime-delta/jre.bundle/Contents/Home"
JAVA_HOME="$J" ./gradlew --no-daemon :env:installDist :tables:dataVersionTables -Pcrforge.assetSource=cdn \
  "-Porg.gradle.java.installations.paths=$J" -Porg.gradle.java.installations.auto-download=false
```

First attempt (2026-12-04): Gradle 9.9.3 downloaded, then a dependency download died when the Mac lost internet. Re-run the command above.

Older note (wrong: only the standard Java folders were checked):

- Installed: Temurin 8 (x86_64, the only one `java_home -V` lists), Homebrew openjdk 17 (on PATH), openjdk@25, openjdk@26.
- The build pins a **Java 21 toolchain** (`build.gradle.kts`: `JavaLanguageVersion.of(21)`). 17/25/26 won't satisfy it.
  Once there is space: `brew install --cask temurin@21` (or `brew install openjdk@21`).

## Build (once there is space)

```bash
cd /Users/skgokulbarath/Documents/vit_hack/vendor/crforge
export JAVA_HOME=$(/usr/libexec/java_home -v 21)
# the env jars + the game tables of the locked data version (17.456.261209), fetched from the game's CDN
./gradlew :env:installDist :tables:dataVersionTables -Pcrforge.assetSource=cdn
#   -> jars:   env/build/install/env
#   -> tables: ~/.crforge/tables/17.456.261209   (cache: ~/.crforge, or -Pcrforge.cache=<dir>)
# full build (also builds the desktop visualizer, more deps):  ./gradlew build -x test -Pcrforge.assetSource=cdn
```

`crforge.assetSource` has no default. Pass `cdn` on the command line, or put `crforge.assetSource=cdn` in
~/.gradle/gradle.properties. Supported data versions: 17.456.261206 and 17.456.261209 (`crforge-data.lock`).

## Python

`python/pyproject.toml`: `requires-python >=3.10`. Deps: jpype1 >=1.5,<2, numpy, gymnasium 1.x, pettingzoo 1.x.
Python 3.13 should be fine, but this is **untested** because jpype1 needs a 3.13 wheel.
Planned install: `/Users/skgokulbarath/Documents/vit_hack/.venv/bin/pip install -e vendor/crforge/python`
(or `cd python && uv sync --extra dev`, which makes its own python/.venv).
The JVM starts inside the Python process through JPype. Every entry point takes `install=` (env/build/install/env)
and `tables=` (the tables folder). It reads no environment variables and has no defaults.

```python
from crforge_env import VectorBattle, ClashGymEnv, ClashParallelEnv, ScriptedBot, SideSetup, evaluate
from crforge_env.vector import LadderConfig
install = "/Users/skgokulbarath/Documents/vit_hack/vendor/crforge/env/build/install/env"
tables  = "/Users/skgokulbarath/.crforge/tables/17.456.261209"
deck = ["Giant", "Knight", "Archer", "Musketeer", "Fireball", "Arrows", "Minions", "MiniPekka"]  # card row names
# Arena-1-ish setup: lowest levels. Levels are counted from 1 across all rarities.
# common min 1, rare min 3 (Giant, Musketeer, Fireball, MiniPekka are rare). Checked against the tables at reset.
low = SideSetup(towers="King_PrincessTowers", king_level=1, tower_level=1,
                card_levels=[3, 1, 1, 3, 3, 1, 1, 3])
with VectorBattle(64, 4, install=install, tables=tables, config=LadderConfig(decision_ticks=5)) as v:
    v.reset(list(range(64)), deck, deck, setup0=low, setup1=low)
    for _ in range(1000):
        # sample a random open action per seat from v.masks (uint8, (64,2,2307))
        ...
        v.step()   # v.observations (64,2,7024) int32, v.rewards (64,2) f32, v.dones (64,), v.infos (64,12)
env = ClashGymEnv(deck, deck, install=install, tables=tables, opponent=ScriptedBot(),
                  setup=low, opponent_setup=low)   # gymnasium; env.action_masks()
```

UNVERIFIED: whether king_level=1 / tower_level=1 give 2400 / 1400 HP. Read it off the header's `towers` fields
(hp, max) after reset. `EnvConfig.level`/`tower_level` are not checked; `SideSetup` levels are.

## Obs / action spec (schema v4, from docs/environment.md)

- Observation per seat: **7024 int32** = 224 header ints + 200 entity rows x 34. Raw integers, not normalized:
  vocabulary ids, codes, game units (1000 per tile, arena 18000 x 32000), ms, elixir in 1/10000.
  It is in the seat's own frame (own king at the bottom) and shows only what the player sees (enemy hand/elixir hidden;
  enemy elixir is a count from visible plays).
- Action: **Discrete(2307)**. 0 = wait; `1 + slot*576 + row*18 + col` = play hand slot 0-3 at tile (col 0-17, row 0-31),
  row 0 = own back line; 2305/2306 = champion ability slots. So it is 4 slots x 18x32 tiles + wait + 2.
- Mask: 2307 uint8. The default rule 2 opens only the tiles where the card lands unmoved. A masked action counts as an illegal wait.
- Decision = 5 ticks (250 ms of game time) by default. A play runs 20 ticks after it is given. Reward is +1/-1/0 at the end only.
  Faults end the episode as truncated with no reward.
- Opponents: `random_opponent`, `wait_opponent`, `ScriptedBot()`, any `f(obs, mask, rng)->action`, or self-play via
  `ClashParallelEnv` or the raw vector (write both seats' actions). `examples/ppo.py` runs a CleanRL-style masked PPO:
  `--opponent random|scripted|wait|self --deck ...`.

## Throughput

**Not measured here** (no build). From the upstream docs, on an M4 Pro: about 17-24k decisions/s on one thread and
about 60-67k on 4 threads (64-256 battles), and the PPO example made about 2.6k learner decisions/s including updates.
Benchmark once built: `uv run crforge-env-bench --install ../env/build/install/env --tables ~/.crforge/tables/17.456.261209`.

## Replay labelling (imitation data)

`crforge_env.label_replays(paths, install, tables, decision_ticks=5, threads=4, out_dir=...)` gives, per replay,
observations (rows, 7024), masks (rows, 2307), actions (the label), ticks, seats and flags, two rows per decision.
Input requirements:
- A **game-server replay document** (`.json`: `{"battle":{...},"cmd":[...],...}`, the format of
  examples/17.456.261209/battles/*/scenario.json), or a **crawl JSON Lines file** (`.jsonl`, `.jsonl.zst`, `.jsonl.gz`)
  of format-1 records `{"format":1,"session":{client_version,content_sha,...},"battle":{content_version,content_sha,source:"tv_entry"},"replay":"<replay json string>"}`.
- The replays come from the game's servers (TV Royale / replay fetches) via a crawler that is **not in this repo**.
  The recorded battles of the private data repo aren't public either. The only public replay is `examples/.../real_ladder`.
  **Screen recordings or video are NOT accepted.** You need the game's own replay data (seed, decks, levels, every command with its tick).
- The replay must be recorded on a data version crforge plays (17.456.261206 / 17.456.261209), labelled on that
  version's tables. A replay whose capture block names another content sha is refused.
