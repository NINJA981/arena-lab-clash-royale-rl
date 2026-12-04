"""Phone I/O for the Clash Royale agent: fast frames from a scrcpy window, taps over adb.

Coordinates everywhere are normalised (0..1 of the phone screen), so nothing
depends on the phone's resolution or on how big the scrcpy window is.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

import mss
import numpy as np

ADB = os.environ.get("CRBOT_ADB", r"X:\DevCache\android-sdk\platform-tools\adb.exe")
SCRCPY = os.environ.get(
    "CRBOT_SCRCPY",
    str(Path(os.environ.get("LOCALAPPDATA", r"C:\Users\saich\AppData\Local"))
        / r"Microsoft\WinGet\Packages\Genymobile.scrcpy_Microsoft.Winget.Source_8wekyb3d8bbwe"
        / r"scrcpy-win64-v4.1\scrcpy.exe"),
)
WINDOW_TITLE = "crbot-phone"

_user32 = ctypes.windll.user32
try:  # physical pixels, so window rects match what mss grabs
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    _user32.SetProcessDPIAware()


def _client_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    _user32.GetClientRect(hwnd, ctypes.byref(rect))
    origin = wintypes.POINT(0, 0)
    _user32.ClientToScreen(hwnd, ctypes.byref(origin))
    return origin.x, origin.y, rect.right, rect.bottom


class Phone:
    def __init__(self, serial: str = "bcf75895", window_height: int = 960, max_fps: int = 30):
        self.serial = serial
        self.window_height = window_height
        self.max_fps = max_fps
        self.width, self.height = self._screen_size()
        self._shell: subprocess.Popen | None = None
        self._scrcpy: subprocess.Popen | None = None
        self._grab = mss.mss()

    # ---------- adb ----------
    def adb(self, *args: str, timeout: float = 10) -> str:
        out = subprocess.run([ADB, "-s", self.serial, *args], capture_output=True, timeout=timeout)
        if out.returncode != 0:
            raise RuntimeError(f"adb {' '.join(args)} failed: {out.stderr.decode(errors='replace').strip()}")
        return out.stdout.decode(errors="replace")

    def _screen_size(self) -> tuple[int, int]:
        text = self.adb("shell", "wm", "size")
        line = [l for l in text.splitlines() if "size" in l][-1]  # "Override size" wins if present
        w, h = line.split(":")[1].strip().split("x")
        return int(w), int(h)

    def _shell_proc(self) -> subprocess.Popen:
        if self._shell is None or self._shell.poll() is not None:
            self._shell = subprocess.Popen(
                [ADB, "-s", self.serial, "shell"], stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True, bufsize=1,
            )
        return self._shell

    def _send(self, cmd: str) -> None:
        proc = self._shell_proc()
        proc.stdin.write(cmd + "\n")
        proc.stdin.flush()

    def _px(self, nx: float, ny: float) -> tuple[int, int]:
        return round(min(max(nx, 0.0), 1.0) * (self.width - 1)), round(min(max(ny, 0.0), 1.0) * (self.height - 1))

    def tap(self, nx: float, ny: float) -> None:
        x, y = self._px(nx, ny)
        self._send(f"input tap {x} {y}")

    def drag(self, nx0: float, ny0: float, nx1: float, ny1: float, ms: int = 120) -> None:
        x0, y0 = self._px(nx0, ny0)
        x1, y1 = self._px(nx1, ny1)
        self._send(f"input swipe {x0} {y0} {x1} {y1} {ms}")

    def deploy(self, card_xy: tuple[float, float], target_xy: tuple[float, float]) -> None:
        """Select a card, then place it: two taps sent back to back in one shell line."""
        cx, cy = self._px(*card_xy)
        tx, ty = self._px(*target_xy)
        self._send(f"input tap {cx} {cy}; input tap {tx} {ty}")

    def screencap(self) -> np.ndarray:
        """Slow (~1 s) but exact full-resolution frame, for calibration only."""
        import cv2
        raw = subprocess.run([ADB, "-s", self.serial, "exec-out", "screencap", "-p"], capture_output=True, timeout=15).stdout
        return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)

    # ---------- scrcpy window capture ----------
    def start_mirror(self, wait: float = 15.0) -> None:
        if self._find_window():
            return
        env = dict(os.environ, ADB=ADB)
        self._scrcpy = subprocess.Popen(
            [SCRCPY, f"--serial={self.serial}", "--no-audio", "--stay-awake", "--always-on-top",
             f"--max-fps={self.max_fps}", "--video-bit-rate=8M", f"--window-title={WINDOW_TITLE}",
             f"--window-height={self.window_height}", "--window-x=0", "--window-y=40"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + wait
        while time.time() < deadline:
            if self._find_window():
                time.sleep(1.0)  # let the first frames arrive
                return
            time.sleep(0.2)
        raise RuntimeError("scrcpy window did not appear")

    def _find_window(self) -> int:
        return _user32.FindWindowW(None, WINDOW_TITLE) or 0

    def frame(self) -> np.ndarray:
        """Current screen as a BGR array, from the scrcpy window (keep it visible, not minimised)."""
        hwnd = self._find_window()
        if not hwnd:
            raise RuntimeError("scrcpy window not found; call start_mirror()")
        x, y, w, h = _client_rect(hwnd)
        img = np.asarray(self._grab.grab({"left": x, "top": y, "width": w, "height": h}))
        return img[:, :, :3]

    def close(self) -> None:
        if self._shell and self._shell.poll() is None:
            self._shell.stdin.close()
            self._shell.terminate()
        if self._scrcpy and self._scrcpy.poll() is None:
            self._scrcpy.terminate()
