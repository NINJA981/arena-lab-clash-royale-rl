"""Device-free parts of the live loop: what the agent draws, the placement map and the dashboard hand-off."""

from __future__ import annotations

import json

import numpy as np
import pytest

from live import play
from live.calibrate import Calibration
from live.obs_builder import CARD_IDS

CAL = Calibration(
    {
        "arena_corners": [[40, 200], [1040, 200], [1040, 1800], [40, 1800]],
        "hand_slots": [[300, 2050], [500, 2050], [700, 2050], [900, 2050]],
        "elixir_bar": [[260, 2250], [1000, 2250]],
        "image_size": [1080, 2400],
        "device_size": [1080, 2400],
    }
)


def blank() -> np.ndarray:
    return np.zeros((2400, 1080, 3), np.uint8)


def test_draw_intent_marks_card_and_tile_for_a_play():
    probs = np.array([0.1, 0.9, 0.0, 0.0, 0.0])
    action = 1 + 0 * play.TILES + 20 * play.COLS + 4  # slot 0, column 4, row 20
    out = play.draw_intent(blank(), CAL, action, probs, "knight", 0.6, 12.0, dry=True)
    tx, ty = map(int, CAL.tile_center_px(4, 20))
    assert out[ty - 30 : ty + 30, tx - 30 : tx + 30].any()  # tile outline / arrow drawn near the target
    top = int(2050 - CAL.card_h / 2)
    assert out[top - 5 : top + 5, 300 - 10 : 300 + 10].any()  # outline of card slot 0, where the arrow starts


def test_draw_intent_for_wait_only_writes_the_status_line():
    out = play.draw_intent(blank(), CAL, 0, np.array([1.0, 0, 0, 0, 0]), None, 0.0, 9.0, dry=False)
    assert out[-60:].any() and not out[:-60].any()


def test_render_map_dimensions_and_highlight():
    probs = np.zeros(play.TILES)
    probs[20 * play.COLS + 4] = 1.0
    img = play.render_map(probs, chosen=(4, 20), enemies=[(9.0, 10.0)], cell=10)
    assert img.shape == (play.ROWS * 10, play.COLS * 10, 3)
    empty = play.render_map(None, cell=10)
    assert not np.array_equal(img, empty)  # the probability, chosen tile and enemy dot are drawn


def test_publish_writes_frame_and_state_atomically(tmp_path, monkeypatch):
    monkeypatch.setattr(play, "LIVE_FRAME", tmp_path / "live_frame.jpg")
    monkeypatch.setattr(play, "LIVE_STATE", tmp_path / "live_state.json")
    play.publish(np.zeros((1800, 900, 3), np.uint8), {"ts": 1.0, "action": 0})
    assert (tmp_path / "live_frame.jpg").stat().st_size > 0
    assert json.loads((tmp_path / "live_state.json").read_text()) == {"ts": 1.0, "action": 0}
    assert not list(tmp_path.glob("*.tmp.*"))  # temporary files were renamed into place


@pytest.mark.parametrize(("phone_card", "trained_card"), sorted(play.HAND_ALIAS.items()))
def test_hand_aliases_map_to_cards_the_policy_knows(phone_card, trained_card):
    assert trained_card in CARD_IDS
    assert trained_card in play.DEFAULT_DECK.split(",")
