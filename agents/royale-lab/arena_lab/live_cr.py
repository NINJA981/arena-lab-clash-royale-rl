"""Live loop on BuildABot perception (see crbab.py). The phone runs at 720x1280.

Reading the screen, recognising cards/units/towers/elixir: Pbatch/ClashRoyaleBuildABot's
trained detectors. Choosing every card and tile: our own PPO network, trained from random
weights in RoyaleSim. Taps go where the network decided, at BuildABot's measured tile grid.
Menus between Training Camp matches are driven from BuildABot's screen classifier, and the
lobby's Battle button is never tapped.
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time

import cv2
import numpy as np
import torch

from . import crbab
from .environment import PROFILES
from .live import (ROOT, MatchRecorder, Phone, PhoneGone, SessionLog, StateBuilder, _label, decode_action, troops as motion_troops)
from .policy import ArenaPolicy

from clashroyalebuildabot.constants import device_screen as ds  # noqa: E402
from clashroyalebuildabot.constants import screenshot as ss  # noqa: E402
from clashroyalebuildabot.game.screens import ScreenName  # noqa: E402

W, H = ds.DISPLAY_WIDTH, ds.DISPLAY_HEIGHT
SX, SY = W / ss.SCREENSHOT_WIDTH, H / ss.SCREENSHOT_HEIGHT
SPELLS = {'Fireball', 'Arrows', 'Zap'}
# Lobby menu -> Training Camp -> "start a training match?" OK, measured at 720x1280.
MENU, CAMP, CAMP_OK = (657, 183), (441, 454), (486, 762)


def tile_px(tx, ty):
    """Own-frame tile (0..17, 0..31 from our side) to display pixels, BuildABot's grid."""
    return (int(ds.TILE_INIT_X + (tx + .5) * ds.TILE_WIDTH),
            int(H - ds.TILE_INIT_Y - (ty + .5) * ds.TILE_HEIGHT))


class CRGeom:
    """BuildABot's 720x1280 tile grid in the interface live.troops() expects."""
    w, h = W, H
    sx = sy = W / 1080

    def arena_box(self):
        return 0, int(H - ds.TILE_INIT_Y - 32 * ds.TILE_HEIGHT), W, int(H - ds.TILE_INIT_Y)

    def tile_to_px(self, tx, ty):
        return tile_px(tx, ty)

    def px_to_tile(self, x, y):
        return (x - ds.TILE_INIT_X) / ds.TILE_WIDTH, (H - ds.TILE_INIT_Y - y) / ds.TILE_HEIGHT


GEOM = CRGeom()

# ---- fast I/O, reused from BuildABot (jpeg_screen.py + its persistent input shell idea)
import shutil
import clashroyalebuildabot.jpeg_screen as _js
_js.ADB_PATH = shutil.which('adb') or 'adb'
_BGR = not hasattr(cv2, 'IMREAD_COLOR_RGB')      # older OpenCV: decode BGR, flip below
if _BGR:
    cv2.IMREAD_COLOR_RGB = cv2.IMREAD_COLOR
import os as _os
# Seconds between decisions. The sim trained at 0.5 s; on the phone 0.5 s roughly doubled
# cards played per match, so this is an A/B setting (ARENA_DECISION_PERIOD), logged per session.
DECISION_PERIOD = float(_os.environ.get('ARENA_DECISION_PERIOD', '1.0'))


class FastScreen:
    """BuildABot's on-device JPEG server: ~30 ms per 368x652 frame instead of ~800 ms
    for a raw adb screencap. Restarted after a disconnect or a display-size change."""

    def __init__(self, serial):
        self.serial, self.js, self.last = serial, None, None

    def grab(self):
        # The server sends "no new image" until the screen changes, and needs ~1-2 s after
        # start for its first frame; wait up to 4 s for one before calling the phone gone.
        try:
            if self.js is None:
                self.js = _js.JpegScreen(self.serial); self.last = None
            deadline = time.time() + 4
            while True:
                f = self.js.frame()
                if f.status == -1:
                    raise PhoneGone('the phone display is off (locked or asleep)')
                if f.image is not None:
                    self.last = f.image[:, :, ::-1].copy() if _BGR else f.image
                if self.last is not None:
                    return self.last
                if time.time() > deadline:
                    raise PhoneGone(f'{self.serial}: no frame from the screen stream yet')
                time.sleep(.05)
        except PhoneGone:
            raise
        except Exception as exc:
            self.close()
            raise PhoneGone(f'{self.serial}: screen stream failed ({exc})')

    def close(self):
        if self.js is not None:
            try:
                self.js.close()
            except Exception:
                pass
        self.js = None


class InputShell:
    """One adb shell kept open; a play (card tap + tile tap) is one line, sent without
    waiting. Starting adb per tap cost 300-500 ms."""

    def __init__(self, serial):
        self.serial, self.proc = serial, None

    def send(self, line):
        for _ in range(2):
            try:
                if self.proc is None or self.proc.poll() is not None:
                    self.proc = subprocess.Popen(['adb', '-s', self.serial, 'shell'], stdin=subprocess.PIPE,
                                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
                self.proc.stdin.write(line + '\n'); self.proc.stdin.flush()
                return
            except (BrokenPipeError, OSError):
                self.close()
        subprocess.run(['adb', '-s', self.serial, 'shell', line], capture_output=True, timeout=10)

    def close(self):
        if self.proc is not None:
            try:
                self.proc.stdin.close(); self.proc.terminate()
            except Exception:
                pass
        self.proc = None
# Spell reach in tiles around a seen enemy: a cast is allowed only there (spell gate).
SPELL_REACH = {'Fireball': 2.5, 'Arrows': 4.0, 'Zap': 2.5}


def spell_gate(mask, hand, troops):
    """Mask Fireball/Arrows/Zap actions on tiles with no detected enemy within reach, so a
    spell is never cast at empty grass. The network still chooses among the allowed tiles."""
    enemies = [(u['tx'], u['ty']) for u in troops if u['team'] == 1]
    ys, xs = np.mgrid[0:32, 0:18]
    for slot, card in enumerate(hand):
        if card not in SPELL_REACH:
            continue
        ok = np.zeros((32, 18), bool)
        for ex, ey in enemies:
            ok |= (xs + .5 - ex) ** 2 + (ys + .5 - ey) ** 2 <= SPELL_REACH[card] ** 2
        seg = mask[1 + 576 * slot:1 + 576 * (slot + 1)]
        seg &= ok.reshape(-1)
    if not mask.any():
        mask[0] = True
    return mask



def result_crowns(img):
    """Crowns each side won, read from the game's final result screen (720x1280 RGB):
    gold crowns above the opponent's banner (top) and ours (bottom). None if unreadable."""
    im = img.astype(int); R, G, B = im[..., 0], im[..., 1], im[..., 2]
    gold = ((R > 200) & (G > 150) & (B < 110) & (R - B > 110)).astype(np.uint8)
    h = im.shape[0]
    out = []
    for y0, y1 in ((int(.44 * h), int(.56 * h)), (int(.17 * h), int(.30 * h))):   # ours, theirs
        _, _, st, _ = cv2.connectedComponentsWithStats(gold[y0:y1])
        out.append(sum(1 for c in st[1:] if 1500 < c[4] < 8000))
    return out if max(out) <= 3 else None

def box_px(box):
    a, b, c, d = box
    return int(a * SX), int(b * SY), int(c * SX), int(d * SY)


def centre(box):
    a, b, c, d = box_px(box)
    return (a + c) // 2, (b + d) // 2


def card_tap(slot):
    return centre(ss.CARD_BOXES[slot + 1])


def _norm(s):
    return re.sub(r'[^a-z0-9]', '', s.lower())


class Translator:
    """BuildABot readings -> the perceived dict StateBuilder turns into a RoyaleSim state."""

    def __init__(self, builder, profile):
        names = list(builder.ids)
        self.by_norm = {}
        for n in names:
            k = _norm(n)
            self.by_norm.setdefault(k, n)
            self.by_norm.setdefault(k.rstrip('s'), n)
        tmax = builder.base.players[0].tower_max_hp
        self.tmax = {0: tmax[0], 1: tmax[1], 2: tmax[2]}
        self.deck = PROFILES[profile]['deck']

    def sim_card(self, name):
        if name is None: return None
        n = _norm(name)
        return self.by_norm.get(n) or self.by_norm.get(n.rstrip('s')) or self.by_norm.get(n + 's')

    def reset_towers(self):
        self.tower_filter = {}
        self.slot_mem, self.next_mem = [None] * 4, None

    def played(self, slot):
        """A card left this slot: the 'next' card takes its place."""
        if hasattr(self, 'slot_mem'):
            self.slot_mem[slot] = self.next_mem

    def towers(self, t):
        # BuildABot's per-frame tower HP is noisy: inf (not read) on many frames, a false 0
        # now and then, and misread digits. Filter it:
        #  - no reading           -> keep the last accepted value
        #  - small drop (<25%)    -> accept at once (towers only lose HP)
        #  - big drop, any rise   -> accept once 2 frames agree within 5%
        #  - destroyed (0)        -> accept after 3 frames in a row; never undone
        if not hasattr(self, 'tower_filter'):
            self.tower_filter = {}

        def frac(key, tower, k):
            f = self.tower_filter.setdefault(key, {'v': 1.0, 'cand': None, 'n': 0})
            hp = tower.hp
            if f['v'] == 0.0 or hp == float('inf'):
                return f['v']
            r = max(0.0, min(1.0, hp / self.tmax[k]))
            if r <= f['v'] and r > 0 and f['v'] - r < .25:
                f['v'], f['cand'], f['n'] = r, None, 0
                return r
            if f['cand'] is not None and abs(f['cand'] - r) <= .05:
                f['n'] += 1
            else:
                f['cand'], f['n'] = r, 1
            if f['n'] >= (3 if r == 0 else 2):
                f['v'], f['cand'], f['n'] = r, None, 0
            return f['v']

        return {'own': {0: frac('ok', t.ally_king, 0), 1: frac('ol', t.left_ally_princess, 1), 2: frac('or', t.right_ally_princess, 2)},
                'enemy': {0: frac('ek', t.enemy_king, 0), 1: frac('el', t.left_enemy_princess, 1), 2: frac('er', t.right_enemy_princess, 2)}}

    def perceive(self, st, img=None, background=None):
        cards = [getattr(c, 'name', None) for c in st.cards]
        hand_raw = cards[1:5] if len(cards) >= 5 else [None] * 4
        hand = [crbab.SIM_NAME.get(c) if c else None for c in hand_raw]
        nxt = crbab.SIM_NAME.get(cards[0]) if cards and cards[0] else None
        # The card reader misses greyed-out cards (not enough elixir). A slot only changes when
        # it is played, so a missed slot keeps the card last read there instead of a guess.
        if not hasattr(self, 'slot_mem'):
            self.slot_mem, self.next_mem = [None] * 4, None
        for i, h in enumerate(hand):
            if h in self.deck:
                self.slot_mem[i] = h
        if nxt in self.deck:
            self.next_mem = nxt
        remembered = [h if h in self.deck else self.slot_mem[i] for i, h in enumerate(hand)]
        blocked = [i for i, h in enumerate(hand) if h not in self.deck or i not in st.ready]
        spare = [c for c in self.deck if c not in remembered]
        shown = [h if h in self.deck else (spare.pop(0) if spare else self.deck[0]) for h in remembered]
        guessed = [i for i, h in enumerate(remembered) if h not in self.deck]
        troops = []
        for team, dets in ((0, st.allies), (1, st.enemies)):
            for d in dets:
                troops.append({'tx': d.position.tile_x + .5, 'ty': d.position.tile_y + .5, 'team': team,
                               'unit': d.unit.name, 'card': self.sim_card(d.unit.name), 'conf': round(float(d.position.conf), 3)})
        source = 'buildabot'
        if not troops and img is not None and background is not None:
            # BuildABot's unit model doesn't fire on Training Camp art; use frame differencing.
            source = 'motion'
            for u in motion_troops(img, background, GEOM):
                troops.append({'tx': u['tx'], 'ty': u['ty'], 'team': u['team'], 'unit': 'troop', 'card': None,
                               'conf': round(min(1.0, u['area'] / 4000), 2)})
        return {'elixir': float(st.elixir), 'hand': shown, 'troop_source': source, 'hand_read': hand_raw, 'blocked_slots': blocked,
                'hand_guessed': guessed,
                'next': nxt if nxt in self.deck else None, 'towers': self.towers(st.towers), 'troops': troops,
                'timer': None if st.timer.time_left == float('inf') else st.timer.time_left,
                'opponent_cards': [getattr(c, 'name', str(c)) for c in st.opponent_cards]}


def annotate_cr(img, p, state, info):
    view = img.copy()
    GREEN, RED, BLUE, YEL, WHITE, PINK = (60, 220, 120), (235, 70, 70), (70, 150, 255), (255, 220, 40), (255, 255, 255), (240, 110, 240)
    if p:
        grid = view.copy()
        for ty in range(33):
            y = int(H - ds.TILE_INIT_Y - ty * ds.TILE_HEIGHT); cv2.line(grid, (int(ds.TILE_INIT_X), y), (int(ds.TILE_INIT_X + 18 * ds.TILE_WIDTH), y), WHITE, 1)
        for tx in range(19):
            x = int(ds.TILE_INIT_X + tx * ds.TILE_WIDTH)
            cv2.line(grid, (x, int(H - ds.TILE_INIT_Y - 32 * ds.TILE_HEIGHT)), (x, int(H - ds.TILE_INIT_Y)), WHITE, 1)
        view = cv2.addWeighted(grid, .2, view, .8, 0)
        heat = (info or {}).get('heat')
        if heat is not None:
            h = heat / max(heat.max(), 1e-9)
            for ty in range(32):
                for tx in range(18):
                    if h[ty, tx] > .05:
                        x, y = tile_px(tx, ty); hw, hh = int(ds.TILE_WIDTH / 2), int(ds.TILE_HEIGHT / 2)
                        ov = view[max(y - hh, 0):y + hh, max(x - hw, 0):x + hw]
                        ov[:] = (ov * (1 - .6 * h[ty, tx]) + np.array([150, 60, 230]) * .6 * h[ty, tx]).astype(np.uint8)
        for u in p['troops']:
            x, y = tile_px(u['tx'] - .5, u['ty'] - .5); col = RED if u['team'] else BLUE
            cv2.circle(view, (x, y), 18, col, 3)
            _label(view, f"{u['unit']} {u['conf']:.2f}", (x - 40, y - 22), col, .45)
        names = {'left_enemy_princess': ('enemy', 1), 'right_enemy_princess': ('enemy', 2), 'left_ally_princess': ('own', 1),
                 'right_ally_princess': ('own', 2)}
        for tname, box in ss.PRINCESS_TOWER_BOXES.items():
            side, k = names[tname]; a, b, c, d = box_px(box); v = p['towers'][side][k]
            cv2.rectangle(view, (a, b), (c, d), BLUE if side == 'own' else RED, 2)
            _label(view, 'DESTROYED' if v == 0 else f'{v*100:.0f}%', (a, d + 16), RED if v == 0 else WHITE, .45)
        for tname, box in ss.KING_TOWER_BOXES.items():
            side = 'own' if 'ally' in tname else 'enemy'; a, b, c, d = box_px(box); v = p['towers'][side][0]
            cv2.rectangle(view, (a, b), (c, d), BLUE if side == 'own' else RED, 2)
            _label(view, f'King {v*100:.0f}%', (a, d + 16), WHITE, .45)
        conf = (state or {}).get('confidence')
        for i in range(5):
            a, b, c, d = box_px(ss.CARD_BOXES[i])
            if i == 0:
                cv2.rectangle(view, (a, b), (c, d), GREEN if p['next'] else RED, 2); continue
            j = i - 1; ok = j not in p['blocked_slots']
            cv2.rectangle(view, (a, b), (c, d), GREEN if ok else RED, 3)
            _label(view, str(p['hand_read'][j] or '?'), (a, b - 4), GREEN if ok else RED, .45)
            if conf: _label(view, f'p={conf[j]*100:.0f}%', (a, d + 16), YEL, .45)
        a, b, c, d = box_px(ss.ELIXIR_BOX); cv2.rectangle(view, (a, b), (c, d), PINK, 2)
        _label(view, f"elixir {p['elixir']:.0f}", (c - 90, b - 4), PINK, .5)
        played = (info or {}).get('played')
        if played:
            x, y = tile_px(*played['tile'])
            cv2.drawMarker(view, (x, y), YEL, cv2.MARKER_CROSS, 50, 5)
            _label(view, f"PLAY {played['card']} ({played['tile'][0]},{played['tile'][1]})", (x - 80, y - 30), YEL, .6)
    if state:
        head = f"{state.get('status', '')} | {state.get('screen', '')} | plays {state.get('plays', 0)} | W{state.get('wins', 0)} L{state.get('losses', 0)}"
        if state.get('inference_ms') is not None:
            head += f" | net {state['inference_ms']:.1f}ms read {state.get('read_ms', 0):.0f}ms"
        _label(view, head, (6, 20), WHITE, .5)
    ok, jpg = cv2.imencode('.jpg', cv2.cvtColor(view, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 82])
    return jpg.tobytes() if ok else None


def _blue(img, xy):
    x, y = xy
    win = img[max(y - 14, 0):y + 14, max(x - 40, 0):x + 40].reshape(-1, 3).astype(int)
    return float(((win[:, 2] > 170) & (win[:, 2] > win[:, 0] + 60)).mean()) > .4


class LiveAgentCR:
    def __init__(self):
        self.lock = threading.Lock(); self.thread = None; self.stop_flag = False
        self.state = {'status': 'idle'}; self.last_png = None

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
        self.state = {'status': 'starting', 'serial': serial, 'checkpoint': checkpoint.name, 'run': checkpoint.parent.name,
                      'dry_run': dry_run, 'auto_camp': auto_camp, 'perception': 'ClashRoyaleBuildABot',
                      'plays': 0, 'decisions': 0, 'matches': 0, 'wins': 0, 'losses': 0, 'draws': 0}
        self.thread = threading.Thread(target=self._run, args=(serial, checkpoint, dry_run, auto_camp, record), daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_flag = True

    def _adb(self, serial, *args):
        return subprocess.run(['adb', '-s', serial, *args], capture_output=True, text=True, timeout=15).stdout

    def _tap(self, serial, xy, session, why):
        self._adb(serial, 'shell', 'input', 'tap', str(xy[0]), str(xy[1]))
        if session: session.event('tap', why=why, px=list(xy))

    def _run(self, serial, checkpoint, dry_run, auto_camp, record):
        session = None
        try:
            def ensure_720(serial):
                # wm size and stay-awake survive a replug but not a reboot; set both again.
                self._adb(serial, 'shell', 'svc', 'power', 'stayon', 'usb')
                if f'{W}x{H}' not in self._adb(serial, 'shell', 'wm', 'size'):
                    self._adb(serial, 'shell', 'wm', 'size', f'{W}x{H}'); time.sleep(6)
            ensure_720(serial)
            stream, taps = FastScreen(serial), InputShell(serial)
            ck = torch.load(checkpoint, map_location='cpu', weights_only=False)
            profile = ck['config'].get('profile', 'classic')
            net = ArenaPolicy(ck['obs_dim']); net.load_state_dict(ck['model']); net.eval()
            phone, reader, builder = Phone(serial), crbab.reader(), StateBuilder(profile)
            tr = Translator(builder, profile)
            session = SessionLog(serial, checkpoint, dry_run, auto_camp) if record else None
            self._set(decision_period=DECISION_PERIOD)
            if session: session.event('settings', decision_period_s=DECISION_PERIOD, perception='buildabot+stream', taps='persistent shell')
            self._set(profile=profile, session=str(session.dir.relative_to(ROOT)) if session else None)
            battle, last_play, rec, towers, last_nav, unknown_since, last_battle_frame, background, last_start, unknown_saved = False, 0.0, None, None, 0.0, time.time(), 0.0, None, 0.0, 0
            last_decide, last_heat, last_frame_t, fps = 0.0, None, time.perf_counter(), 0.0
            while not self.stop_flag:
                t0 = time.perf_counter()
                try:
                    small = stream.grab()
                    img = cv2.resize(small, (W, H), interpolation=cv2.INTER_LINEAR)
                except PhoneGone as exc:
                    # Keep the session and current match; resume as soon as the phone is back.
                    if session and self.state.get('status') != 'phone disconnected':
                        session.event('phone disconnected', error=str(exc))
                    self._set(status='phone disconnected', error=f'{exc}. Waiting for it to come back.')
                    time.sleep(2); continue
                if self.state.get('status') == 'phone disconnected':
                    if session: session.event('phone reconnected')
                    ensure_720(serial); self._set(error=None); continue
                if img.shape[:2] != (H, W):
                    self._set(status=f'screen is {img.shape[1]}x{img.shape[0]}; waiting for {W}x{H}'); time.sleep(1); continue
                cap_ms = (time.perf_counter() - t0) * 1000
                t1 = time.perf_counter(); st = reader.run(small); read_ms = (time.perf_counter() - t1) * 1000
                if st is None:
                    time.sleep(.3); continue
                screen = str(st.screen)
                if battle and st.screen == ScreenName.UNKNOWN and rec is not None and rec.media and unknown_saved < 40:
                    # Debug: keep mid-battle frames the screen check rejected, with what the timer read.
                    try:
                        from clashroyalebuildabot.detectors import screen_detector as _sdm
                        ((tt, tc),) = reader.screen_detector.timer.read_scored([_sdm.crop(small, _sdm.TIMER_BOX)])
                        (en,) = reader.screen_detector.elixir.read([_sdm.crop(small, _sdm.ELIXIR_NUMBER_BOX)])
                        d = rec.dir / 'unknown'; d.mkdir(exist_ok=True)
                        cv2.imwrite(str(d / f'{unknown_saved:03d}_{tt or "none"}_{tc:.2f}_{en}.png'), cv2.cvtColor(small, cv2.COLOR_RGB2BGR))
                        unknown_saved += 1
                    except Exception as exc:
                        if session: session.event('unknown-debug error', error=str(exc))
                if st.screen != ScreenName.UNKNOWN:
                    unknown_since = time.time()
                self._set(screen=screen, capture_ms=cap_ms, read_ms=read_ms)
                if st.screen != ScreenName.IN_GAME:
                    if battle and (st.screen in (ScreenName.END_OF_GAME, ScreenName.BYPASS_END_OF_GAME, ScreenName.LOBBY)
                                   or time.time() - last_battle_frame > 25):
                        battle = False
                        if rec is not None and towers is not None:
                            crowns = None
                            if st.screen in (ScreenName.END_OF_GAME, ScreenName.BYPASS_END_OF_GAME):
                                # Keep the game's own result screen as ground truth for the outcome.
                                cv2.imwrite(str(rec.dir / 'result.jpg'), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
                                crowns = result_crowns(img)
                            out = rec.close(towers)
                            if crowns is not None:
                                out = (crowns[0] > crowns[1]) - (crowns[0] < crowns[1])
                                rec.meta.update(outcome=out, crowns=crowns, outcome_source='gold crowns on the game result screen')
                                (rec.dir / 'match.json').write_text(json.dumps(rec.meta, indent=1, default=str))
                                if session: session.event('match result', match=rec.dir.name, crowns=crowns, outcome=out)
                            key = {1: 'wins', -1: 'losses', 0: 'draws'}[out]
                            self._set(matches=self.state['matches'] + 1, **{key: self.state[key] + 1}, message=f'Match ended: {key}')
                        rec = None
                    if auto_camp and not dry_run and time.time() - last_nav > 4:
                        if st.screen == ScreenName.END_OF_GAME:
                            self._tap(serial, centre(ss.RESULTS_OK_BOX), session, 'results OK'); last_nav = time.time()
                        elif st.screen == ScreenName.BYPASS_END_OF_GAME:
                            self._tap(serial, centre(ss.RESULTS_CENTRE_OK_BOX), session, 'results OK'); last_nav = time.time()
                        elif st.screen == ScreenName.LOBBY or (st.screen == ScreenName.UNKNOWN and not battle and time.time() - unknown_since > 6
                                                               and time.time() - last_start > 20):
                            # BuildABot's lobby check misses our adb frames; after 6 s of 'unknown'
                            # try the menu path. Only the verified blue OK starts a match.
                            self._tap(serial, MENU, session, 'menu'); time.sleep(2)
                            self._tap(serial, CAMP, session, 'Training Camp'); time.sleep(2.5)
                            if _blue(cv2.resize(stream.grab(), (W, H)), CAMP_OK):
                                self._tap(serial, CAMP_OK, session, 'start training match'); last_start = time.time()
                            last_nav = time.time()
                        elif _blue(img, CAMP_OK):
                            self._tap(serial, CAMP_OK, session, 'start training match'); last_nav = time.time()
                    self._set(status='between matches')
                    self.last_png = annotate_cr(img, None, self.snapshot(), None)
                    time.sleep(.4); continue
                last_battle_frame = time.time()
                if not battle:
                    battle = True; builder.reset(); tr.reset_towers(); background = img.copy()
                    rec = MatchRecorder(session, checkpoint) if session else None
                p = tr.perceive(st, img, background); towers = p['towers']
                # Slowly absorb whatever stays put (rubble, decals, tower damage) into the
                # reference frame: ~1 minute to fade, so a troop hitting a tower stays visible.
                now = time.perf_counter(); dt = min(1.0, now - last_frame_t); last_frame_t = now
                alpha = min(.5, .04 * dt / .75)            # same fade per second as the old ~0.75 s loop
                background = (background.astype(np.float32) * (1 - alpha) + img.astype(np.float32) * alpha).astype(np.uint8)
                fps = .8 * fps + .2 / max(dt, 1e-3) if fps else 1 / max(dt, 1e-3)
                if now - last_decide < DECISION_PERIOD:
                    # Between decisions: keep reading and drawing every frame for the live view.
                    self.last_png = annotate_cr(img, p, self.snapshot(), {'heat': last_heat, 'played': None})
                    self._set(perceived=p, capture_ms=cap_ms, read_ms=read_ms, fps=fps, status='dry run (no taps)' if dry_run else 'playing')
                    continue
                last_decide = now
                action, conf, heat, lat, probs, value, sampled, logp = 0, None, None, None, None, None, 0, 0.0
                known = len(p['blocked_slots']) < 4
                if known:
                    x, mask = builder.build(p)
                    for i in p['blocked_slots']:
                        mask[1 + 576 * i:1 + 576 * (i + 1)] = False
                    mask = spell_gate(mask, p['hand'], p['troops'])
                    t2 = time.perf_counter()
                    with torch.no_grad():
                        dist, value = net(torch.from_numpy(x[None]), torch.from_numpy(mask[None]))
                        sampled = action = int(dist.sample()[0])
                        if action and time.time() - last_play <= 1.0 and mask[0]:
                            action = 0
                        logp = float(dist.log_prob(torch.tensor([action]))[0])
                    lat = (time.perf_counter() - t2) * 1000
                    probs = dist.probs[0].numpy(); slots = probs[1:].reshape(4, 32, 18)
                    conf = [*slots.sum((1, 2)).round(4).tolist(), float(probs[0])]
                    heat = slots[(sampled - 1) // 576 if sampled else int(slots.sum((1, 2)).argmax())]
                    last_heat = heat
                    if rec is not None:
                        rec.add(x, mask, action, logp, float(value[0]), towers)
                played, react_ms = None, None
                if action:
                    d = decode_action(action); played = {'card': p['hand'][d['slot']], 'slot': d['slot'], 'tile': d['tile']}
                    if not dry_run:
                        a, b = card_tap(d['slot']), tile_px(*d['tile'])
                        taps.send(f'input tap {a[0]} {a[1]} && input tap {b[0]} {b[1]}')
                        tr.played(d['slot'])
                        react_ms = (time.perf_counter() - t0) * 1000
                    last_play = time.time(); self._set(plays=self.state['plays'] + 1)
                self._set(status='dry run (no taps)' if dry_run else 'playing', perceived=p, confidence=conf,
                          last_action=played or self.state.get('last_action'), inference_ms=lat,
                          decisions=self.state['decisions'] + 1, loop_ms=(time.perf_counter() - t0) * 1000,
                          reaction_ms=react_ms if react_ms is not None else self.state.get('reaction_ms'),
                          think_ms=(time.perf_counter() - t0) * 1000 if react_ms is None else react_ms)
                self.last_png = annotate_cr(img, p, self.snapshot(), {'heat': heat, 'played': played})
                if rec is not None:
                    top = []
                    if probs is not None:
                        for a_ in np.argsort(probs)[::-1][:5]:
                            dd = decode_action(int(a_)); dd['p'] = round(float(probs[a_]), 4)
                            if dd['kind'] == 'play': dd['card'] = p['hand'][dd['slot']]
                            top.append(dd)
                    rec.frame(img, self.last_png, {
                        'screen': [W, H], 'perception': 'ClashRoyaleBuildABot', 'perceived': p,
                        'troops_px': [list(tile_px(u['tx'] - .5, u['ty'] - .5)) for u in p['troops']],
                        'network': None if conf is None else {'card_probs': dict(zip([*p['hand'], 'wait'], conf)),
                                                             'value': float(value[0]), 'top5': top, 'sampled': decode_action(sampled)},
                        'decision': played and {**played, 'tap_card_px': list(card_tap(played['slot'])),
                                                'tap_tile_px': list(tile_px(*played['tile'])), 'sent': not dry_run},
                        'cooldown_blocked': bool(sampled and not action),
                        'timing_ms': {'capture': cap_ms, 'read': read_ms, 'network': lat, 'reaction': react_ms,
                                      'loop': (time.perf_counter() - t0) * 1000}})

            if rec is not None and towers is not None:
                rec.close(towers)
            if session: session.event('session stop')
            self._set(status='stopped')
        except Exception as exc:
            import traceback
            self._set(status='error', error=str(exc), trace=traceback.format_exc()[-1500:])
            if session: session.event('error', error=str(exc), trace=traceback.format_exc()[-3000:])
        finally:
            for io in ('stream', 'taps'):
                try:
                    locals()[io].close()
                except Exception:
                    pass
            # Give the owner's phone its own resolution back whenever the AI stops or fails.
            try:
                self._adb(serial, 'shell', 'wm', 'size', 'reset')
            except Exception:
                pass

