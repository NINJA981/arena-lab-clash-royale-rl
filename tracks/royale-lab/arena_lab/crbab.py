"""Perception from Pbatch/ClashRoyaleBuildABot (MIT, vendor/ClashRoyaleBuildABot): trained
OpenVINO detectors for units (both teams, per unit type and tile), cards, elixir, tower HP
digits and the timer. They read 368x652 frames from a 720x1280 screen, so phones are set to
720x1280 with `adb shell wm size 720x1280` while the AI runs (undo: `wm size reset`).
Only the gameplay policy is ours and trained from random weights."""
import sys
from pathlib import Path

import cv2
import numpy as np

VENDOR = Path(__file__).resolve().parents[1] / 'vendor' / 'ClashRoyaleBuildABot'
sys.path.insert(0, str(VENDOR))

from clashroyalebuildabot.constants.screenshot import SCREENSHOT_HEIGHT, SCREENSHOT_WIDTH  # noqa: E402
from clashroyalebuildabot.detectors.state_reader import StateReader  # noqa: E402
from clashroyalebuildabot.game.cards import Cards  # noqa: E402
from clashroyalebuildabot.detectors import screen_detector as _sd  # noqa: E402

# Our frames come from adb screencap resized here, not BuildABot's JPEG screen server, and
# the timer model reads them right but less surely (0.75 on a clear '2:42'); 0.95 rejects them.
_sd.BATTLE_TIMER_CONFIDENCE = 0.3

STARTER = [Cards.GIANT, Cards.KNIGHT, Cards.ARCHERS, Cards.MUSKETEER,
           Cards.FIREBALL, Cards.ARROWS, Cards.MINIONS, Cards.MINIPEKKA]
# BuildABot card name -> RoyaleSim card name
SIM_NAME = {'giant': 'Giant', 'knight': 'Knight', 'archers': 'Archer', 'musketeer': 'Musketeer',
            'fireball': 'Fireball', 'arrows': 'Arrows', 'minions': 'Minions', 'minipekka': 'MiniPekka'}


def reader():
    return StateReader(STARTER)


def to_screenshot(img):
    return cv2.resize(img, (SCREENSHOT_WIDTH, SCREENSHOT_HEIGHT), interpolation=cv2.INTER_AREA)


# ---- Battle check that survives compressed stream frames -------------------------------
# On the on-device JPEG stream the timer model often drops the colon or a digit ("238",
# "2:4"), and BuildABot then calls a battle frame "unknown" and skips it (87% of frames in
# one match). Keep BuildABot's check, and also accept a frame whose timer shows digits read
# with some confidence while the elixir bar, which only exists in a battle, is on screen.
import re as _re
from clashroyalebuildabot.detectors import elixir_reader as _er
from clashroyalebuildabot.detectors import timer_reader as _tr

_orig_in_battle = _sd.ScreenDetector.in_battle
_DIGITS = _re.compile(r'\+?[0-9:]{2,5}')


def _in_battle(self, image):
    if _orig_in_battle(self, image):
        return True
    ((text, confidence),) = self.timer.read_scored([_sd.crop(image, _sd.TIMER_BOX)])
    return bool(text) and _DIGITS.fullmatch(text) is not None and confidence >= .5 and _er.bar_shows(image)


_sd.ScreenDetector.in_battle = _in_battle

# A cleaner stream helps the timer too (BuildABot's default is 80).
import clashroyalebuildabot.jpeg_screen as _jsm
_jsm.QUALITY = 92
