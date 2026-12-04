"""Read the phone's real finger touches over adb (getevent), as normalised taps.

Only touches made on the phone itself show up here: input injected by scrcpy or
`adb input` bypasses the touchscreen driver. So demos are played on the phone.
"""
from __future__ import annotations

import re
import subprocess
import threading
import time
from dataclasses import dataclass
from queue import Queue

from .device import ADB

TOUCH_DEV = "/dev/input/event4"
MAX_X, MAX_Y = 10799, 24119  # from `getevent -lp` on the CPH2613

_LINE = re.compile(r"(EV_\w+)\s+(\w+)\s+([0-9a-f]+)")


@dataclass
class Touch:
    t: float        # PC clock (time.time()) when the event arrived
    kind: str       # "down" | "move" | "up"
    x: float        # normalised 0..1
    y: float


class TouchReader:
    def __init__(self, serial: str = "bcf75895", device: str = TOUCH_DEV):
        self.events: Queue[Touch] = Queue()
        self._proc = subprocess.Popen(
            [ADB, "-s", serial, "shell", "getevent", "-l", device],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1,
        )
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        x = y = None
        down = False
        pending: str | None = None
        for line in self._proc.stdout:
            m = _LINE.search(line)
            if not m:
                continue
            etype, code, val = m.groups()
            if code == "ABS_MT_TRACKING_ID":
                pending = "up" if val == "ffffffff" else "down"
            elif code == "ABS_MT_POSITION_X":
                x = int(val, 16) / MAX_X
            elif code == "ABS_MT_POSITION_Y":
                y = int(val, 16) / MAX_Y
            elif code == "SYN_REPORT" and x is not None and y is not None:
                kind = pending or ("move" if down else None)
                if kind:
                    self.events.put(Touch(time.time(), kind, x, y))
                    down = kind != "up"
                pending = None

    def close(self) -> None:
        self._proc.terminate()
