"""The strategy library: pro-level Hog 2.6 plays the policy can choose as one action.

Each strategy is a short, fixed sequence of plays (a macro action). The model does not get rules for
WHEN to use one: it gets one extra action per strategy and learns, by RL in engine, which strategy
pays off in which state. The triggers below are only hints. They are shown on the dashboard, and
the executor can refuse a strategy whose trigger is clearly absent, but the choice is learned.

Coordinates are tiles in the seat's own frame (engine v4): tx 0..17 left to right, ty 0..31 from
our king tower up to the enemy's. Rough landmarks on that grid (verify on the engine's arena):
  our princess towers ~ (3, 6) and (14, 6); our king ~ (8.5, 2.5); river ~ ty 15..16;
  bridges ~ tx 3 and tx 14; enemy princess towers ~ (3, 25) and (14, 25).

EDIT ME: the team's best Clash Royale player should correct these and add up to 20-30.
"""

from __future__ import annotations

from dataclasses import dataclass, field

DECK = ("Cannon", "Fireball", "HogRider", "IceGolemite", "IceSpirits", "Musketeer", "Skeletons", "Log")


@dataclass(frozen=True)
class Step:
    """One play of a strategy.

    card:   engine row name; must be in DECK.
    anchor: "threat" places relative to the triggering enemy unit's tile; "lane" relative to the
            lane the threat is in (left = tx 3, right = tx 14); "fixed" uses (dx, dy) as a tile.
    dx, dy: tile offset from the anchor (or the tile itself when anchor is "fixed"). In "lane",
            dx is applied toward the centre.
    delay:  seconds after the previous step (or after the strategy starts).
    """

    card: str
    anchor: str
    dx: float
    dy: float
    delay: float = 0.0


@dataclass(frozen=True)
class Strategy:
    id: str
    name: str
    trigger: str  # human-readable hint, shown on the dashboard
    trigger_cards: tuple[str, ...]  # enemy cards that suggest it ("" = no enemy card needed)
    steps: tuple[Step, ...]
    elixir: int = field(default=0)  # total cost, for the dashboard


LIBRARY: tuple[Strategy, ...] = (
    Strategy(
        "S1", "Hog + Ice Spirit bridge push",
        "enemy low on elixir or just spent 4+", (),
        (Step("HogRider", "lane", 0, 15.5), Step("IceSpirits", "lane", 0, 15.5, 0.3)), 6,
    ),
    Strategy(
        "S2", "Cannon pull vs Hog/Giant/Ram",
        "enemy building-targeter crossing the bridge", ("HogRider", "Giant", "RamRider", "Balloon",
                                                       "RoyalGiant", "GoblinGiant", "Golem"),
        (Step("Cannon", "fixed", 8.5, 9.0),), 3,
    ),
    Strategy(
        "S3", "Ice Golem kite",
        "enemy melee push (Mini P.E.K.K.A, Prince, Valkyrie) on one lane", ("MiniPekka", "Prince",
                                                                           "Valkyrie", "Knight"),
        (Step("IceGolemite", "threat", 2.0, -2.0),), 2,
    ),
    Strategy(
        "S4", "Log the swarm",
        "Goblin Gang, Skeleton Army, Barbarians, Princess near our side", ("GoblinGang",
                                                                           "SkeletonArmy", "Barbarians",
                                                                           "Princess", "Goblins"),
        (Step("Log", "threat", 0, -1.5),), 2,
    ),
    Strategy(
        "S5", "Skeletons distract",
        "single heavy melee (Mini P.E.K.K.A, P.E.K.K.A, Prince) at our tower", ("MiniPekka", "Pekka",
                                                                               "Prince", "DarkPrince"),
        (Step("Skeletons", "threat", 0, -1.0),), 1,
    ),
    Strategy(
        "S6", "Fireball the support",
        "Musketeer, Wizard, Witch, Executioner or a clump in reach of a tower", ("Musketeer", "Wizard",
                                                                                 "Witch", "Executioner",
                                                                                 "BabyDragon"),
        (Step("Fireball", "threat", 0, 0),), 4,
    ),
    Strategy(
        "S7", "Musketeer defence behind tower",
        "air or ranged threat on our side (Balloon, Minions, Baby Dragon)", ("Balloon", "Minions",
                                                                            "BabyDragon", "MegaMinion"),
        (Step("Musketeer", "lane", 1.0, 4.0),), 4,
    ),
    Strategy(
        "S8", "Counter-push: Musketeer then Hog",
        "our Musketeer survived a defence", (),
        (Step("HogRider", "lane", 0, 15.5),), 4,
    ),
    Strategy(
        "S9", "Ice Golem + Hog push",
        "elixir lead of 3+", (),
        (Step("IceGolemite", "lane", 0, 15.0), Step("HogRider", "lane", 0, 15.5, 0.6)), 6,
    ),
    Strategy(
        "S10", "Ice Spirit freeze reset",
        "Inferno Dragon/Tower, Sparky charging, or a small swarm", ("InfernoDragon", "InfernoTower",
                                                                    "ZapMachine", "Minions"),
        (Step("IceSpirits", "threat", 0, -1.0),), 1,
    ),
    Strategy(
        "S11", "Fireball + Log spell cycle on tower",
        "enemy tower low (under 25%) and spells in hand", (),
        (Step("Fireball", "fixed", 3.0, 25.0), Step("Log", "fixed", 3.0, 21.0, 0.5)), 6,
    ),
    Strategy(
        "S12", "Opposite-lane Hog",
        "enemy commits a big push (6+ elixir) on one lane", ("Golem", "LavaHound", "Pekka",
                                                             "MegaKnight", "ElectroGiant"),
        (Step("HogRider", "fixed", 14.0, 15.5),), 4,
    ),
)

assert all(s.card in DECK for st in LIBRARY for s in st.steps), "a strategy uses a card not in DECK"
assert len({st.id for st in LIBRARY}) == len(LIBRARY), "duplicate strategy id"
