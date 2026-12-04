"""Live bridge: phone screen -> perceived battle state -> trained policy -> taps.

The policy is the from-scratch PPO network; this module never chooses a card or a
tile itself. It only (1) reads the screen into the simulator's BattleState schema,
(2) asks the network for an action, and (3) turns that action into two taps.

Perception is hand-written OpenCV (no pretrained detector):
  * elixir     - fill fraction of the pink elixir bar
  * hand       - template matching against labelled card crops in cards/templates/
  * towers     - fill fraction of each tower's health bar
  * troops     - difference against the empty-arena background captured at battle
                 start, team from the badge/health-bar colour, unknown card type
Anything it cannot read is reported, and an unrecognised hand means the bot waits.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import msgspec
import numpy as np
import torch

from .environment import DECK, PROFILES, Arena, features
from .policy import ArenaPolicy

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'cards' / 'templates'
CAPTURES = ROOT / 'cards' / 'unlabelled'
SPRITES = ROOT / 'cards' / 'troops'
REAL_RUNS = ROOT / 'runs' / 'real'
TILES_X, TILES_Y, SUBTILE = 18, 32, 18000
PROXY_CARD = 'Knight'
CARD_PROXY = {'MiniPekka': 'Knight'}
# Crown tower footprints in Blue's frame (x0, x1, y0, y1), tiles; Red's are rotated.
TOWER_TILES = [(2, 5, 5, 8), (13, 16, 5, 8), (7, 11, 1, 5)]           # stand-in identity for a troop whose card is unknown


# ----------------------------------------------------------------- geometry
# Vertical tile scale on a 1080x2340 screen, from ground-level landmarks: river centre
# (row 16) at y=1020, bottom fence (row 0) at 1697, top fence (row 32) at 250. The far
# half is drawn a little taller than the near half, so the mapping is piecewise.
RIVER_Y, NEAR_PX, FAR_PX = 1020, 42.3, 48.1


def _tile_y(t):
    return RIVER_Y + (16 - t) * NEAR_PX if t <= 16 else RIVER_Y - (t - 16) * FAR_PX


def _y_tile(y):
    return 16 + (RIVER_Y - y) / (NEAR_PX if y >= RIVER_Y else FAR_PX)


# Per-resolution offsets measured from a real battle screenshot (see overlay_check).
CALIBRATION = {(1080, 2340): {'ady': 0, 'udy': 0}}


@dataclass
class Geometry:
    """Measured on a 1080x2340 Samsung battle screen; scales with width/height."""
    w: int
    h: int

    @property
    def sx(self):
        return self.w / 1080

    @property
    def sy(self):
        return self.w / 1080            # uniform scale; taller screens add offsets instead

    # Extra height (in 1080-wide reference pixels) relative to the 1080x2340 reference.
    # The game keeps the top bar pinned, centres the arena and pins the card tray to the
    # bottom, so arena rows move by ady and the tray by udy. Measured values override.
    @property
    def extra(self):
        return self.h / self.sx - 2340

    @property
    def ady(self):
        return CALIBRATION.get((self.w, self.h), {}).get('ady', self.extra / 2)

    @property
    def udy(self):
        return CALIBRATION.get((self.w, self.h), {}).get('udy', self.extra)

    def tile_to_px(self, tx: float, ty: float):
        """Own-frame tile centre (tx 0..17 left->right, ty 0..31 own king->enemy) to pixels."""
        return (int((tx + 0.5) * 60 * self.sx), int((_tile_y(ty + 0.5) + self.ady) * self.sy))

    def px_to_tile(self, x: float, y: float):
        return x / (60 * self.sx), _y_tile(y / self.sy - self.ady)

    def card_slot(self, i: int):
        return int((340 + 199 * i) * self.sx), int((2120 + self.udy) * self.sy)

    def card_box(self, i: int):
        cx, cy = self.card_slot(i)
        hw, hh = int(78 * self.sx), int(105 * self.sy)
        return cx - hw, cy - hh, cx + hw, cy + hh

    def next_box(self):
        return int(60 * self.sx), int((2215 + self.udy) * self.sy), int(140 * self.sx), int((2315 + self.udy) * self.sy)

    def elixir_row(self):
        return int((2290 + self.udy) * self.sy), int(340 * self.sx), int(1045 * self.sx)

    def arena_box(self):
        top = int((_tile_y(32) + self.ady) * self.sy)
        return 0, max(top, 0), self.w, int((_tile_y(0) + self.ady) * self.sy)

    # Tower health bars (x0, x1, y) in pixels for slots (king, left, right) per side.
    def tower_bars(self, side: str):
        if side == 'enemy':
            rows = {1: (180, 305, 393), 2: (815, 940, 393), 0: (470, 610, 225)}
        else:
            rows = {1: (180, 305, 1437), 2: (815, 940, 1437), 0: (470, 610, 1680)}
        return {k: (int(a * self.sx), int(b * self.sx), int((y + self.ady) * self.sy)) for k, (a, b, y) in rows.items()}

    def ref(self, x, y, anchor='arena'):
        """Reference-screen point (1080x2340) to device pixels; anchor arena/ui/top."""
        dy = {'arena': self.ady, 'ui': self.udy, 'top': 0}[anchor]
        return int(x * self.sx), int((y + dy) * self.sy)


# ------------------------------------------------------------------ capture
class PhoneGone(RuntimeError):
    pass


class Phone:
    def __init__(self, serial: str):
        self.serial = serial

    def capture(self) -> np.ndarray:
        try:
            raw = subprocess.run(['adb', '-s', self.serial, 'exec-out', 'screencap'],
                                 capture_output=True, timeout=10).stdout
        except subprocess.TimeoutExpired:
            raw = b''
        if len(raw) < 16:
            raise PhoneGone(f'{self.serial} is not answering over ADB (unplugged or USB debugging off)')
        w, h = np.frombuffer(raw[:8], dtype='<u4')
        off = len(raw) - int(w) * int(h) * 4        # header is 12 or 16 bytes by Android version
        return np.frombuffer(raw[off:], np.uint8).reshape(int(h), int(w), 4)[:, :, :3].copy()

    def play(self, card_xy, tile_xy):
        cmd = f'input tap {card_xy[0]} {card_xy[1]}; input tap {tile_xy[0]} {tile_xy[1]}'
        subprocess.run(['adb', '-s', self.serial, 'shell', cmd], capture_output=True, timeout=10)


# --------------------------------------------------------------- perception
def elixir(img, g: Geometry):
    y, x0, x1 = g.elixir_row()
    row = img[y - 3:y + 4, x0:x1].astype(int).mean(0)
    pink = (row[:, 0] > 140) & (row[:, 2] > 140) & (row[:, 1] < 200)
    return round(10 * pink.mean(), 1), bool(pink.any() or (row[:, 2] > 60).mean() > .5)


def in_battle(img, g: Geometry):
    """Elixir bar present: a row of pink and/or dark-blue cells under the hand."""
    y, x0, x1 = g.elixir_row()
    row = img[y - 3:y + 4, x0:x1].astype(int).mean(0)
    pink = (row[:, 0] > 140) & (row[:, 2] > 140)
    empty = (row[:, 2] > 50) & (row[:, 0] < 60) & (row[:, 1] < 80)
    return (pink | empty).mean() > .85


def bar_fill(img, x0, x1, y, side):
    strip = img[y - 4:y + 5, x0:x1].astype(int).mean(0)
    r, gch, b = strip[:, 0], strip[:, 1], strip[:, 2]
    colored = (r > 170) & (gch < 120) & (b < 170) if side == 'enemy' else (b > 170) & (r < 140)
    return float(colored.mean())


class CardReader:
    """Template matcher over labelled card art crops (cards/templates/<CardName>_*.png)."""

    def __init__(self):
        self.templates = []
        for p in sorted(TEMPLATES.glob('*.png')):
            t = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
            if t is not None:
                self.templates.append((p.stem.split('_')[0], cv2.resize(t, (64, 80))))

    def read(self, crop):
        if not self.templates:
            return None, 0.0
        g = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY), (64, 80))
        best = max(((name, float(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED)[0, 0]))
                    for name, t in self.templates), key=lambda x: x[1])
        return best if best[1] > .6 else (None, best[1])


def save_unlabelled(img, g: Geometry):
    CAPTURES.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%H%M%S')
    paths = []
    for i in range(4):
        x0, y0, x1, y1 = g.card_box(i)
        p = CAPTURES / f'slot{i}_{stamp}.png'
        cv2.imwrite(str(p), cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_RGB2BGR)); paths.append(p.name)
    x0, y0, x1, y1 = g.next_box()
    p = CAPTURES / f'next_{stamp}.png'
    cv2.imwrite(str(p), cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_RGB2BGR)); paths.append(p.name)
    return paths


# Own-frame tile zones that hold a tower's sprite and health bar (below our towers, above the
# enemy's). Motion there is the tower's own animation or its bar draining, never a troop:
# 36% of our "troops" in recorded matches were these.
TOWER_ZONES = ((6.5, 11.5, 0.0, 5.5), (1.5, 5.5, 3.5, 8.2), (12.5, 16.5, 3.5, 8.2),
               (6.5, 11.5, 26.5, 32.0), (1.5, 5.5, 23.8, 28.5), (12.5, 16.5, 23.8, 28.5))


def in_tower_zone(tx, ty):
    return any(a <= tx <= b and c <= ty <= d for a, b, c, d in TOWER_ZONES)


def troops(img, background, g: Geometry):
    """Moving blobs inside the arena versus the start-of-battle background."""
    if background is None:
        return []
    x0, y0, x1, y1 = g.arena_box()
    diff = cv2.absdiff(img[y0:y1], background[y0:y1]).max(2)
    mask = (diff > 45).astype(np.uint8)
    mask[:max(int(200 * g.sy) - y0, 0), int(880 * g.sx):] = 0     # match timer
    mask[:max(int(200 * g.sy) - y0, 0), :int(520 * g.sx)] = 0      # opponent name banner
    for tx0, tx1, ty0, ty1 in TOWER_TILES:            # tower idle animations are not troops
        for a, b in ((ty0, ty1), (32 - ty1, 32 - ty0)):
            xa, ya = g.tile_to_px(tx0 - .5, b - .5); xb, yb = g.tile_to_px(tx1 - .5, a - .5)
            mask[max(ya - int(170 * g.sy) - y0, 0):max(yb - y0, 0), max(xa, 0):xb] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    mask = cv2.dilate(mask, np.ones((9, 9), np.uint8))
    n, _, stats, cent = cv2.connectedComponentsWithStats(mask)
    found = []
    for i in range(1, n):
        area = stats[i, cv2.CC_STAT_AREA]
        if area < 900 * g.sx * g.sy or area > 60000 * g.sx * g.sy:
            continue
        cx, cy = cent[i][0], cent[i][1] + y0
        ground = stats[i, cv2.CC_STAT_TOP] + stats[i, cv2.CC_STAT_HEIGHT] + y0 - 15 * g.sy
        tx, ty = g.px_to_tile(cx, ground)
        if not (0 <= tx < 18 and 0 <= ty < 32) or in_tower_zone(tx, ty):
            continue
        # Team from badge / hp-bar colour just above the blob; fall back to field side.
        top = max(int(stats[i, cv2.CC_STAT_TOP] + y0 - 30 * g.sy), 0)
        win = img[top:int(cy), int(stats[i, cv2.CC_STAT_LEFT]):int(stats[i, cv2.CC_STAT_LEFT] + stats[i, cv2.CC_STAT_WIDTH])].astype(int)
        red = ((win[..., 0] > 190) & (win[..., 1] < 90) & (win[..., 2] < 110)).sum() if win.size else 0
        blue = ((win[..., 2] > 190) & (win[..., 0] < 110) & (win[..., 1] > 90)).sum() if win.size else 0
        team = 1 if red > blue * 1.3 else 0 if blue > red * 1.3 else (0 if ty < 16 else 1)
        found.append({'tx': float(tx), 'ty': float(ty), 'team': int(team), 'area': int(area)})
    return found


# ------------------------------------------------------------- state builder
class StateBuilder:
    """Turns perception into a BattleState so RoyaleGym's own observation builder runs on it."""

    def __init__(self, profile='classic'):
        self.arena = Arena(0, profile=profile)
        self.env = self.arena.env
        self.ids = {c.name: c.card_id for c in self.env.engine.cards()}
        self.base = self.env.battle_state
        self.uid = 1000

    def reset(self):
        self.env.obs_builder.reset(self.base)
        self.started = time.time()

    def build(self, p):
        b = self.base
        # Past the simulator's 4.5 s opening deploy lockout: the real game allows plays at once.
        tick = 100 + int((time.time() - self.started) * 20)
        players = []
        for team, side in ((0, 'own'), (1, 'enemy')):
            pl = b.players[team]
            # Perceived keys are screen sides (1 = left, 2 = right as we see it). The engine
            # numbers each player's towers from that player's own view, so the enemy's slot 1
            # is on OUR right: map enemy slot 1 <- screen right, slot 2 <- screen left.
            order = (0, 1, 2) if team == 0 else (0, 2, 1)
            hp = [int(m * p['towers'][side].get(order[k], 1.0)) for k, m in enumerate(pl.tower_max_hp)]
            kw = dict(tower_hp=hp, crowns=sum(h == 0 for h in p['towers']['enemy' if team == 0 else 'own'].values()))
            if team == 0:
                kw.update(elixir_milli=int(p['elixir'] * 1000), hand=[self.ids[c] for c in p['hand']],
                          next_card=self.ids.get(p['next'], pl.next_card))
            players.append(msgspec.structs.replace(pl, **kw))
        ents = [msgspec.structs.replace(e, hp=players[e.team].tower_hp[e.tower_slot])
                for e in b.entities if e.tower_slot >= 0 and players[e.team].tower_hp[e.tower_slot] > 0]
        proto = next(e for e in b.entities if e.tower_slot == 1)
        for t in p['troops']:
            self.uid += 1
            x, y = t['tx'] * SUBTILE, t['ty'] * SUBTILE
            if t['team'] == 1:                 # perception is in Blue's own frame == engine frame
                pass
            ents.append(msgspec.structs.replace(
                proto, uid=self.uid, team=t['team'], kind=0, card_id=self.ids[t.get('card') or PROXY_CARD], tower_slot=-1,
                x=int(x), y=int(y), hp=1000, max_hp=1000, radius=9000, footprint=None, level=11))
        state = msgspec.structs.replace(b, tick=tick, players=players, entities=ents,
                                        elixir_rate=2 if tick >= 2400 else 1)
        mask = self.env.action_parser.action_mask(state, 0).astype(bool)
        obs = self.env.obs_builder.build(state, 0, mask)
        return features(obs), mask


# ---------------------------------------------------------------- live loop
class TowerTracker:
    """Tower health from bar fills. Bars only shrink, so each bar's largest fill this battle
    is its full length. A princess bar that vanishes for 3 frames is a destroyed tower; the
    King's bar is hidden until it is first hit, so a missing King bar means full health."""

    def __init__(self):
        self.full, self.gone, self.dead = {}, {}, set()

    def update(self, fills):
        out = {}
        for side, bars in fills.items():
            out[side] = {}
            for k, f in bars.items():
                key = (side, k)
                if key in self.dead:
                    out[side][k] = 0.0; continue
                if f > .02:
                    self.full[key] = max(self.full.get(key, 0), f); self.gone[key] = 0
                    out[side][k] = min(1.0, f / max(self.full[key], .5))
                elif k != 0 and self.full.get(key, 0) > .1:
                    self.gone[key] = self.gone.get(key, 0) + 1
                    if self.gone[key] >= 3:
                        self.dead.add(key)
                    out[side][k] = 0.0 if key in self.dead else 1.0
                else:
                    out[side][k] = 1.0
        return out


def tray_blue(img, g, x, y, anchor):
    """True when the reference point sits on a blue button (OK buttons), never gold Battle."""
    px, py = g.ref(x, y, anchor)
    win = img[max(py - 20, 0):py + 20, max(px - 60, 0):px + 60].reshape(-1, 3).astype(int)
    r, gg, b = win[:, 0], win[:, 1], win[:, 2]
    return float(((b > 170) & (b > r + 60) & (b > gg + 10)).mean()) > .4


class Navigator:
    """Menu taps between Training Camp matches. Never touches Battle: each tap happens only
    after the screen shows the expected blue OK button at that exact place."""
    RESULT_OK = (538, 1990, 'arena')       # results screen OK
    MENU = (984, 281, 'top')                # main-screen menu button
    CAMP = (645, 702, 'top')                # Training Camp entry in that menu
    CAMP_OK = (735, 1360, 'arena')          # "start a training match?" OK

    def __init__(self, phone):
        self.phone = phone
        self.taps = []

    def tap(self, g, pt):
        x, y = g.ref(*pt)
        self.taps.append({'t': time.time(), 'ref': list(pt), 'px': [x, y]})
        subprocess.run(['adb', '-s', self.phone.serial, 'shell', 'input', 'tap', str(x), str(y)],
                       capture_output=True, timeout=10)

    def next_match(self, stop, from_results=True):
        self.taps = []
        for _ in range(20 if from_results else 0):                                  # results screen, up to ~20 s
            if stop(): return 'stopped'
            img = self.phone.capture(); g = Geometry(img.shape[1], img.shape[0])
            if in_battle(img, g): return 'in battle'
            if tray_blue(img, g, *self.RESULT_OK):
                self.tap(g, self.RESULT_OK); time.sleep(5); break
            time.sleep(1)
        for _ in range(3):
            if stop(): return 'stopped'
            img = self.phone.capture(); g = Geometry(img.shape[1], img.shape[0])
            if tray_blue(img, g, *self.CAMP_OK):
                self.tap(g, self.CAMP_OK); return 'camp started'
            self.tap(g, self.MENU); time.sleep(2)
            self.tap(g, self.CAMP); time.sleep(2.5)
            img = self.phone.capture()
            if tray_blue(img, g, *self.CAMP_OK):
                self.tap(g, self.CAMP_OK); return 'camp started'
            time.sleep(2)   # no Back key: on the main screen it opens 'Exit Clash Royale?'
        return 'could not reach Training Camp'


class SpriteBank:
    """Troop pictures learned from our own plays: when the network deploys card C at a tile,
    the new blob that appears there is C. Enemy blobs are then matched against these."""

    def __init__(self, deck):
        self.deck = deck
        self.items = []
        for p in sorted(SPRITES.glob('*.png')):
            t = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
            if t is not None and p.stem.split('_')[0] in deck:
                self.items.append((p.stem.split('_')[0], cv2.resize(t, (40, 48))))

    @staticmethod
    def crop(img, u, g):
        x, y = g.tile_to_px(u['tx'] - .5, u['ty'] - .5)
        r = int(75 * g.sx)
        c = img[max(y - 2 * r, 0):y + int(r * .4), max(x - r, 0):x + r]
        return c if c.size else None

    def save(self, img, u, card, g):
        c = self.crop(img, u, g)
        if c is None: return
        SPRITES.mkdir(parents=True, exist_ok=True)
        if len(list(SPRITES.glob(f'{card}_*.png'))) >= 40: return
        p = SPRITES / f'{card}_{int(time.time()*1000)}.png'
        cv2.imwrite(str(p), cv2.cvtColor(c, cv2.COLOR_RGB2BGR))
        self.items.append((card, cv2.resize(cv2.cvtColor(c, cv2.COLOR_RGB2GRAY), (40, 48))))

    def classify(self, img, u, g):
        if len(self.items) < 3: return None
        c = self.crop(img, u, g)
        if c is None: return None
        q = cv2.resize(cv2.cvtColor(c, cv2.COLOR_RGB2GRAY), (40, 48))
        name, score = max(((n, float(cv2.matchTemplate(q, t, cv2.TM_CCOEFF_NORMED)[0, 0])) for n, t in self.items),
                          key=lambda x: x[1])
        return name if score > .55 else None


class SessionLog:
    """One agent run on one phone: runs/real/<serial>/<session>/session.jsonl lists every
    event (start, menu taps, match start/end, errors); each match gets its own folder."""

    def __init__(self, serial, checkpoint, dry_run, auto_camp):
        self.dir = REAL_RUNS / serial / time.strftime('session-%Y%m%d-%H%M%S')
        self.dir.mkdir(parents=True, exist_ok=True)
        self.matches = 0
        self.event('session start', serial=serial, checkpoint=str(checkpoint.relative_to(ROOT)),
                   dry_run=dry_run, auto_camp=auto_camp)

    def event(self, kind, **kw):
        with open(self.dir / 'session.jsonl', 'a') as f:
            f.write(json.dumps({'t': time.time(), 'time': time.strftime('%H:%M:%S'), 'event': kind, **kw}, default=_jsonable) + '\n')


def _jsonable(o):
    if isinstance(o, (np.integer,)): return int(o)
    if isinstance(o, (np.floating,)): return float(o)
    if isinstance(o, np.ndarray): return o.tolist()
    return str(o)


def decode_action(a):
    if a == 0:
        return {'action': 0, 'kind': 'wait'}
    slot, tile = (a - 1) // 576, (a - 1) % 576
    return {'action': int(a), 'kind': 'play', 'slot': int(slot), 'tile': [int(tile % 18), int(tile // 18)]}


class MatchRecorder:
    """Everything the network saw and did in one real match: raw and annotated frames,
    decisions.jsonl (perception, top actions, chosen action, tap pixels), a video, contact
    sheets for quick review, and steps.npz with the tensors for fine-tuning."""

    def __init__(self, session, checkpoint):
        session.matches += 1
        self.session = session
        self.dir = session.dir / f'match_{session.matches:03d}'
        # Frames, video and sheets are off by default (enough footage recorded); set
        # ARENA_RECORD_MEDIA=1 to record them again. decisions.jsonl, steps.npz, match.json
        # and the result screen are always kept.
        self.media = os.environ.get('ARENA_RECORD_MEDIA', '0') == '1'
        self.dir.mkdir(parents=True, exist_ok=True)
        if self.media:
            (self.dir / 'raw').mkdir(exist_ok=True); (self.dir / 'annotated').mkdir(exist_ok=True)
        self.meta = {'checkpoint': str(checkpoint.relative_to(ROOT)), 'started': time.time()}
        self.x, self.mask, self.action, self.logp, self.value, self.t, self.towers = [], [], [], [], [], [], []
        self.frames = 0
        self.log = open(self.dir / 'decisions.jsonl', 'a')
        session.event('match start', match=session.matches, folder=self.dir.name)

    def add(self, x, mask, action, logp, value, towers):
        self.x.append(x.astype(np.float16)); self.mask.append(np.packbits(mask)); self.action.append(action)
        self.logp.append(logp); self.value.append(value); self.t.append(time.time()); self.towers.append(towers)

    def frame(self, raw, annotated_jpg, record):
        n = self.frames; self.frames += 1
        if self.media:
            cv2.imwrite(str(self.dir / 'raw' / f'{n:05d}.jpg'), cv2.cvtColor(raw, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 75])
        if self.media and annotated_jpg:
            (self.dir / 'annotated' / f'{n:05d}.jpg').write_bytes(annotated_jpg)
        self.log.write(json.dumps({'frame': n, 't': time.time(), 'match_s': round(time.time() - self.meta['started'], 2),
                                   **record}, default=_jsonable) + '\n')
        self.log.flush()

    def _media(self):
        if not self.media: return
        files = sorted((self.dir / 'annotated').glob('*.jpg'))
        if not files: return
        first = cv2.imread(str(files[0])); h, w = first.shape[:2]
        vw = cv2.VideoWriter(str(self.dir / 'match.mp4'), cv2.VideoWriter_fourcc(*'mp4v'), 2, (w, h))
        for f in files:
            im = cv2.imread(str(f))
            if im is not None and im.shape[:2] == (h, w): vw.write(im)
        vw.release()
        make_sheets(files, self.dir)

    def close(self, towers):
        own_crowns = sum(v == 0 for v in towers['enemy'].values())
        enemy_crowns = sum(v == 0 for v in towers['own'].values())
        hp = sum(towers['own'].values()) - sum(towers['enemy'].values())
        outcome = 1 if own_crowns > enemy_crowns else -1 if enemy_crowns > own_crowns else (0 if abs(hp) < .05 else int(np.sign(hp)))
        self.meta.update(ended=time.time(), decisions=len(self.action), frames=self.frames,
                         crowns=[own_crowns, enemy_crowns], outcome=outcome,
                         outcome_source='perceived tower state at the end of the match', final_towers=towers)
        if self.action:
            np.savez_compressed(self.dir / 'steps.npz', x=np.stack(self.x), mask=np.stack(self.mask),
                                action=np.array(self.action), logp=np.array(self.logp, np.float32),
                                value=np.array(self.value, np.float32), t=np.array(self.t))
        self.log.close()
        (self.dir / 'match.json').write_text(json.dumps(self.meta, indent=1, default=_jsonable))
        try:
            self._media()
        except Exception as exc:
            self.session.event('media error', error=str(exc))
        self.session.event('match end', match=self.dir.name, outcome=outcome, crowns=[own_crowns, enemy_crowns],
                           decisions=len(self.action), frames=self.frames)
        return outcome


def make_sheets(files, out_dir, per=12, cols=4, width=270):
    """Contact sheets: 12 annotated frames per image with frame numbers, for fast review."""
    files = list(files)
    for s in range(0, len(files), per):
        tiles = []
        for f in files[s:s + per]:
            im = cv2.imread(str(f))
            if im is None: continue
            im = cv2.resize(im, (width, int(width * im.shape[0] / im.shape[1])))
            cv2.rectangle(im, (0, 0), (90, 26), (0, 0, 0), -1)
            cv2.putText(im, f.stem, (4, 19), cv2.FONT_HERSHEY_SIMPLEX, .6, (255, 255, 255), 1, cv2.LINE_AA)
            tiles.append(im)
        if not tiles: continue
        h = max(t.shape[0] for t in tiles)
        tiles = [cv2.copyMakeBorder(t, 0, h - t.shape[0], 0, 0, cv2.BORDER_CONSTANT) for t in tiles]
        while len(tiles) % cols: tiles.append(np.zeros_like(tiles[0]))
        rows = [np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
        cv2.imwrite(str(Path(out_dir) / f'sheet_{s // per + 1:02d}.jpg'), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 80])


class LiveAgent:
    def __init__(self):
        self.lock = threading.Lock()
        self.thread = None
        self.stop_flag = False
        self.state = {'status': 'idle'}
        self.last_png = None

    def snapshot(self):
        with self.lock:
            return dict(self.state)

    def _set(self, **kw):
        with self.lock:
            self.state.update(kw)

    def start(self, serial, checkpoint, dry_run=False, auto_camp=True, record=True):
        if self.thread and self.thread.is_alive():
            raise ValueError('The live agent is already running on this phone.')
        self.stop_flag = False
        self.state = {'status': 'starting', 'serial': serial, 'checkpoint': checkpoint.name,
                      'run': checkpoint.parent.name, 'dry_run': dry_run, 'auto_camp': auto_camp,
                      'plays': 0, 'decisions': 0, 'matches': 0, 'wins': 0, 'losses': 0, 'draws': 0}
        self.thread = threading.Thread(target=self._run, args=(serial, checkpoint, dry_run, auto_camp, record), daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_flag = True

    def _run(self, serial, checkpoint, dry_run, auto_camp, record):
        try:
            ck = torch.load(checkpoint, map_location='cpu', weights_only=False)
            profile = ck['config'].get('profile', 'classic')
            deck = PROFILES[profile]['deck']
            proxy = CARD_PROXY if profile == 'classic' else {}
            net = ArenaPolicy(ck['obs_dim']); net.load_state_dict(ck['model']); net.eval()
            phone, reader, builder = Phone(serial), CardReader(), StateBuilder(profile)
            sprites, nav = SpriteBank(deck), Navigator(phone)
            self._set(profile=profile, deck=deck)
            session = SessionLog(serial, checkpoint, dry_run, auto_camp) if record else None
            self._set(session=str(session.dir.relative_to(ROOT)) if session else None)
            background, battle, last_play, tracker, rec, pending = None, False, 0.0, None, None, []
            towers = None
            first = phone.capture(); fg = Geometry(first.shape[1], first.shape[0])
            if auto_camp and not dry_run and not in_battle(first, fg):
                self._set(status='opening Training Camp')
                msg = nav.next_match(lambda: self.stop_flag, from_results=tray_blue(first, fg, *Navigator.RESULT_OK))
                self._set(message=msg)
                if session: session.event('navigate', result=msg, taps=nav.taps)
            while not self.stop_flag:
                t0 = time.perf_counter()
                img = phone.capture(); g = Geometry(img.shape[1], img.shape[0])
                cap_ms = (time.perf_counter() - t0) * 1000
                if not in_battle(img, g):
                    if battle:
                        battle = False
                        if rec is not None and towers is not None:
                            out = rec.close(towers)
                            key = {1: 'wins', -1: 'losses', 0: 'draws'}[out]
                            self._set(matches=self.state['matches'] + 1, **{key: self.state[key] + 1},
                                      message=f'Match ended ({key[:-1] if key != "losses" else "loss"}); saved for training.')
                        rec = None
                        if auto_camp and not dry_run:
                            self._set(status='starting next Training Camp')
                            msg = nav.next_match(lambda: self.stop_flag)
                            self._set(message=msg)
                            if session: session.event('navigate', result=msg, taps=nav.taps)
                            continue
                    background, tracker = None, None
                    self._set(status='waiting for battle', capture_ms=cap_ms)
                    self._publish(img, g, None); time.sleep(.5); continue
                if not battle:
                    battle, background, tracker, pending = True, img.copy(), TowerTracker(), []
                    builder.reset()
                    rec = MatchRecorder(session, checkpoint) if session else None
                el, _ = elixir(img, g)
                hand, scores = [], []
                for i in range(4):
                    x0, y0, x1, y1 = g.card_box(i)
                    name, sc = reader.read(img[y0:y1, x0:x1]); hand.append(name); scores.append(round(sc, 2))
                x0, y0, x1, y1 = g.next_box(); nxt, _ = reader.read(img[y0:y1, x0:x1])
                nxt = proxy.get(nxt, nxt); nxt = nxt if nxt in deck else None
                fills = {side: {k: bar_fill(img, a, b, y, side) for k, (a, b, y) in g.tower_bars(side).items()}
                         for side in ('own', 'enemy')}
                towers = tracker.update(fills)
                units = troops(img, background, g)
                # Our own deploys teach troop pictures: 1.5-3 s after a play, the own blob
                # nearest the target tile is that card.
                now = time.time()
                for pnd in list(pending):
                    if now - pnd['t'] > 1.5:
                        mine = [u for u in units if u['team'] == 0]
                        near = min(mine, key=lambda u: (u['tx'] - pnd['tx']) ** 2 + (u['ty'] - pnd['ty']) ** 2, default=None)
                        if near and (near['tx'] - pnd['tx']) ** 2 + (near['ty'] - pnd['ty']) ** 2 < 6:
                            sprites.save(img, near, pnd['card'], g)
                        pending.remove(pnd)
                for u in units:
                    u['card'] = sprites.classify(img, u, g)
                # Cards outside the trained deck are shown as the closest trained card
                # (classic profile only); unknown slots are masked so they're never sent.
                hand = [proxy.get(h, h) if proxy.get(h) not in hand else h for h in hand]
                blocked = [i for i, h in enumerate(hand) if h not in deck]
                spare = [c for c in deck if c not in hand]
                for i in blocked:
                    hand[i] = spare.pop(0) if spare else deck[0]
                known = len(blocked) < 4
                perceived = {'elixir': el, 'hand': hand, 'blocked_slots': blocked, 'hand_scores': scores, 'next': nxt,
                             'towers': towers, 'troops': units}
                action, conf, heat, lat, sampled, probs, value = 0, None, None, None, 0, None, None
                if known:
                    x, mask = builder.build(perceived)
                    for i in blocked:
                        mask[1 + 576 * i:1 + 576 * (i + 1)] = False
                    if not mask.any():
                        mask[0] = True
                    t1 = time.perf_counter()
                    with torch.no_grad():
                        dist, value = net(torch.from_numpy(x[None]), torch.from_numpy(mask[None]))
                        action = int(dist.sample()[0])
                        sampled = action
                        logp = float(dist.log_prob(torch.tensor([action]))[0])
                    lat = (time.perf_counter() - t1) * 1000
                    probs = dist.probs[0].numpy()
                    slots = probs[1:].reshape(4, 32, 18)
                    conf = [*slots.sum((1, 2)).round(4).tolist(), float(probs[0])]
                    pick = (action - 1) // 576 if action else int(slots.sum((1, 2)).argmax())
                    heat = slots[pick]
                    if action and time.time() - last_play <= 1.0:
                        action = 0                       # tap cooldown: record what was really done
                        logp = float(dist.log_prob(torch.tensor([0]))[0]) if mask[0] else logp
                    if rec is not None:
                        rec.add(x, mask, action, logp, float(value[0]), towers)
                played = None
                if action:
                    slot, tile = (action - 1) // 576, (action - 1) % 576
                    tx, ty = tile % 18, tile // 18
                    played = {'card': hand[slot], 'slot': slot, 'tile': [tx, ty]}
                    if not dry_run:
                        phone.play(g.card_slot(slot), g.tile_to_px(tx, ty))
                        if hand[slot] not in ('Fireball', 'Arrows', 'Zap'):
                            pending.append({'card': hand[slot], 'tx': tx + .5, 'ty': ty + .5, 't': time.time()})
                    last_play = time.time()
                    self._set(plays=self.state['plays'] + 1)
                self._set(status='dry run (no taps)' if dry_run else 'playing', perceived=perceived,
                          confidence=conf, last_action=played or self.state.get('last_action'),
                          inference_ms=lat, capture_ms=cap_ms, decisions=self.state['decisions'] + 1,
                          hand_known=known, loop_ms=(time.perf_counter() - t0) * 1000,
                          sprites=len(sprites.items))
                self._publish(img, g, {'heat': heat, 'units': units, 'played': played})
                if rec is not None:
                    top = []
                    if conf is not None:
                        for a_ in np.argsort(probs)[::-1][:5]:
                            d = decode_action(int(a_)); d['p'] = round(float(probs[a_]), 4)
                            if d['kind'] == 'play': d['card'] = hand[d['slot']]
                            top.append(d)
                    for u in units:
                        u['px'] = list(g.tile_to_px(u['tx'] - .5, u['ty'] - .5))
                    rec.frame(img, self.last_png, {
                        'screen': [g.w, g.h], 'perceived': perceived, 'tower_fills': fills,
                        'network': None if conf is None else {'card_probs': dict(zip([*hand, 'wait'], conf)),
                                                             'value': float(value[0]), 'top5': top,
                                                             'sampled': decode_action(sampled)},
                        'decision': played and {**played, 'tap_card_px': list(g.card_slot(played['slot'])),
                                                'tap_tile_px': list(g.tile_to_px(*played['tile'])), 'sent': not dry_run},
                        'cooldown_blocked': bool(conf is not None and sampled and not action),
                        'timing_ms': {'capture': cap_ms, 'network': lat, 'loop': (time.perf_counter() - t0) * 1000}})
            if rec is not None and towers is not None:
                rec.close(towers)
            if session: session.event('session stop')
            self._set(status='stopped')
        except Exception as exc:
            import traceback
            self._set(status='error', error=f'{exc}', trace=traceback.format_exc()[-1500:])
            try:
                session.event('error', error=str(exc), trace=traceback.format_exc()[-3000:])
            except Exception:
                pass

    def _publish(self, img, g, info):
        self.last_png = annotate(img, g, self.snapshot(), info)


def _label(view, text, org, color, scale=1.0, bg=(20, 24, 30)):
    font = cv2.FONT_HERSHEY_SIMPLEX
    (w, h), base = cv2.getTextSize(text, font, scale, 2)
    x, y = int(org[0]), int(org[1])
    x = min(max(x, 0), view.shape[1] - w - 6)
    cv2.rectangle(view, (x - 3, y - h - 6), (x + w + 3, y + base), bg, -1)
    cv2.putText(view, text, (x, y - 2), font, scale, color, 2, cv2.LINE_AA)


def annotate(img, g, state, info):
    """Everything the bridge perceived and decided, drawn over the phone frame."""
    view = img.copy()
    p = (state or {}).get('perceived') or {}
    GREEN, RED, BLUE, YEL, WHITE, PINK = (60, 220, 120), (235, 70, 70), (70, 150, 255), (255, 220, 40), (255, 255, 255), (240, 110, 240)
    if not p:
        if state:
            _label(view, state.get('status', ''), (12, int(60 * g.sy)), WHITE, .9)
        ok, jpg = cv2.imencode('.jpg', cv2.cvtColor(cv2.resize(view, (720, int(720 * view.shape[0] / view.shape[1]))),
                                                    cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 82])
        return jpg.tobytes() if ok else None
    # arena grid
    x0, y0, x1, y1 = g.arena_box()
    grid = view.copy()
    for ty in range(33):
        y = int((_tile_y(ty) + g.ady) * g.sy); cv2.line(grid, (0, y), (view.shape[1], y), WHITE, 1)
    for tx in range(19):
        x = int(tx * 60 * g.sx); cv2.line(grid, (x, y0), (x, y1), WHITE, 1)
    view = cv2.addWeighted(grid, .18, view, .82, 0)
    if info and info.get('heat') is not None:
        h = info['heat'] / max(info['heat'].max(), 1e-9)
        for ty in range(32):
            for tx in range(18):
                if h[ty, tx] > .05:
                    x, y = g.tile_to_px(tx, ty)
                    ov = view[max(y - 23, 0):y + 23, max(x - 30, 0):x + 30]
                    ov[:] = (ov * (1 - .6 * h[ty, tx]) + np.array([150, 60, 230]) * .6 * h[ty, tx]).astype(np.uint8)
    # towers
    for side in ('own', 'enemy'):
        for k, (a, b, y) in g.tower_bars(side).items():
            v = (p.get('towers') or {}).get(side, {}).get(k, (p.get('towers') or {}).get(side, {}).get(str(k)))
            col = BLUE if side == 'own' else RED
            cv2.line(view, (a, y), (b, y), col, 5)
            if v is not None:
                name = {0: 'King', 1: 'Left', 2: 'Right'}[k]
                _label(view, f'{name} {"DESTROYED" if v == 0 else f"{v*100:.0f}%"}', (a, y + (40 if side == 'enemy' else -14)),
                       RED if v == 0 else col, .8)
    # troops
    for u in (info or {}).get('units') or p.get('troops') or []:
        x, y = g.tile_to_px(u['tx'] - .5, u['ty'] - .5)
        col = RED if u['team'] else BLUE
        cv2.circle(view, (x, y), 32, col, 4)
        _label(view, f"{'enemy' if u['team'] else 'ours'} {u.get('card') or '?'} ({u['tx']:.0f},{u['ty']:.0f})", (x - 60, y - 40), col, .7)
    # chosen action
    played = (info or {}).get('played')
    if played:
        x, y = g.tile_to_px(*played['tile'])
        cv2.drawMarker(view, (x, y), YEL, cv2.MARKER_CROSS, 80, 8)
        _label(view, f"PLAY {played['card']} at ({played['tile'][0]},{played['tile'][1]})", (x - 120, y - 50), YEL, 1.0)
    # hand
    hand, scores, blocked = p.get('hand') or [], p.get('hand_scores') or [], p.get('blocked_slots') or []
    conf = state.get('confidence') if state else None
    for i in range(4):
        a, b, c, d = g.card_box(i)
        ok = i < len(hand) and i not in blocked
        cv2.rectangle(view, (a, b), (c, d), GREEN if ok else RED, 4)
        if i < len(hand):
            txt = f"{hand[i] if ok else 'unknown'} {scores[i] if i < len(scores) else ''}"
            _label(view, txt, (a, b - 8), GREEN if ok else RED, .7)
            if conf:
                _label(view, f"p={conf[i]*100:.0f}%", (a, d + 30), YEL, .7)
    a, b, c, d = g.next_box(); cv2.rectangle(view, (a, b), (c, d), GREEN if p.get('next') else RED, 3)
    if p:
        _label(view, f"next {p.get('next') or '?'}", (a, b - 8), WHITE, .6)
    y, a, b = g.elixir_row(); cv2.line(view, (a, y), (b, y), PINK, 5)
    if p:
        _label(view, f"Elixir {p.get('elixir', 0):.1f}", (b - 200, y - 14), PINK, .9)
    # header
    if state:
        head = f"{state.get('status', '')}  |  plays {state.get('plays', 0)}  |  W{state.get('wins', 0)} L{state.get('losses', 0)}"
        if state.get('inference_ms') is not None:
            head += f"  |  net {state['inference_ms']:.1f} ms, loop {state.get('loop_ms', 0):.0f} ms"
        if conf:
            head += f"  |  wait p={conf[4]*100:.0f}%"
        _label(view, head, (12, int(60 * g.sy)), WHITE, .9)
    ok, jpg = cv2.imencode('.jpg', cv2.cvtColor(cv2.resize(view, (720, int(720 * view.shape[0] / view.shape[1]))),
                                                cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 82])
    return jpg.tobytes() if ok else None


def peek(serial):
    """One perception pass without the policy, for a phone that has no agent running."""
    phone = Phone(serial); img = phone.capture(); g = Geometry(img.shape[1], img.shape[0])
    st = {'status': 'not running'}
    if in_battle(img, g):
        reader = CardReader(); hand, scores = [], []
        for i in range(4):
            a, b, c, d = g.card_box(i); n, sc = reader.read(img[b:d, a:c]); hand.append(n); scores.append(round(sc, 2))
        fills = {s: {k: bar_fill(img, a, b, y, s) for k, (a, b, y) in g.tower_bars(s).items()} for s in ('own', 'enemy')}
        st['perceived'] = {'elixir': elixir(img, g)[0], 'hand': [h or '?' for h in hand], 'hand_scores': scores,
                           'blocked_slots': [i for i, h in enumerate(hand) if h is None],
                           'towers': TowerTracker().update(fills), 'troops': []}
        st['status'] = 'in battle (AI not running)'
    else:
        st['status'] = 'not in a battle'
    return annotate(img, g, st, None)


def overlay_check(path, out):
    """Draw the calibrated grid, card boxes, elixir row and tower bars on a screenshot."""
    img = cv2.imread(str(path)); g = Geometry(img.shape[1], img.shape[0])
    for ty in range(33):
        y = int((_tile_y(ty) + g.ady) * g.sy); cv2.line(img, (0, y), (img.shape[1], y), (255, 255, 255), 1)
    for tx in range(19):
        x = int(tx * 60 * g.sx); cv2.line(img, (x, int((_tile_y(32) + g.ady) * g.sy)), (x, int((_tile_y(0) + g.ady) * g.sy)), (255, 255, 255), 1)
    for i in range(4):
        x0, y0, x1, y1 = g.card_box(i); cv2.rectangle(img, (x0, y0), (x1, y1), (0, 255, 0), 4)
    x0, y0, x1, y1 = g.next_box(); cv2.rectangle(img, (x0, y0), (x1, y1), (0, 255, 0), 4)
    y, a, b = g.elixir_row(); cv2.line(img, (a, y), (b, y), (0, 255, 255), 4)
    for side in ('own', 'enemy'):
        for a, b, y in g.tower_bars(side).values():
            cv2.line(img, (a, y), (b, y), (0, 0, 255), 6)
    cv2.imwrite(str(out), cv2.resize(img, (540, int(540 * img.shape[0] / img.shape[1]))))
    rgb = cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)
    return {'elixir': elixir(rgb, g), 'in_battle': in_battle(rgb, g),
            'towers': {s: {k: round(bar_fill(rgb, a, b, y, s), 2) for k, (a, b, y) in g.tower_bars(s).items()}
                       for s in ('own', 'enemy')}}
