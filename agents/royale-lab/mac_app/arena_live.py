"""Arena Lab Live: native macOS viewer and controller for the phone AI.

One panel per connected phone: the annotated live video (MJPEG pushed by the phones
server on :8766), what the AI perceives, the network's card probabilities, timings,
and Start / Watch only / Stop / Raw mirror (scrcpy) controls.

Networking is Qt's asynchronous QNetworkAccessManager, so the window never waits on
the server: frames are painted the moment they arrive.

Run:  .venv/bin/python mac_app/arena_live.py      (or open "mac_app/Arena Lab Live.app")
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys

from PySide6.QtCore import QByteArray, QTimer, QUrl, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QMainWindow, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

BASE = 'http://127.0.0.1:8766'
BG, PANEL, LINE, INK, MUTE = '#0f1720', '#17222d', '#263646', '#e8eef4', '#8fa1b3'
BLUE, RED, GREEN, GOLD = '#4f9dff', '#ef5b5b', '#3cdc78', '#ffd23f'
SOI, EOI = b'\xff\xd8', b'\xff\xd9'

STYLE = f"""
QWidget {{ background: {BG}; color: {INK}; font-family: 'Avenir Next', 'Helvetica Neue'; font-size: 14px; }}
QFrame#panel {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 10px; }}
QLabel#title {{ font-size: 18px; font-weight: 600; background: transparent; }}
QLabel#mute {{ color: {MUTE}; background: transparent; }}
QLabel#key {{ color: {MUTE}; background: transparent; }}
QLabel#val {{ background: transparent; }}
QLabel#big {{ font-size: 26px; font-weight: 600; background: transparent; }}
QLabel#status {{ background: #0b1219; border: 1px solid {LINE}; border-radius: 6px; padding: 6px 8px; }}
QPushButton {{ background: #22303d; border: 1px solid {LINE}; border-radius: 6px; padding: 7px 12px; }}
QPushButton:hover {{ border-color: {MUTE}; }}
QPushButton#go {{ background: #1f6b3f; border-color: #2e8f56; }}
QPushButton#halt {{ background: #7a2626; border-color: #a33; }}
QComboBox {{ background: #22303d; border: 1px solid {LINE}; border-radius: 6px; padding: 5px 10px; }}
QProgressBar {{ background: #0b1219; border: none; border-radius: 4px; height: 10px; text-align: right; }}
QProgressBar::chunk {{ background: {GOLD}; border-radius: 4px; }}
"""


def pct(v):
    return '—' if v is None else ('destroyed' if v == 0 else f'{round(v * 100)}%')


def ms(v, digits=0):
    return '—' if v is None else f'{v:.{digits}f} ms'


class Video(QLabel):
    """Paints the latest frame, scaled to fit, keeping the phone's aspect ratio."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(300, 533)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.pix = None
        self.note = 'Waiting for the AI to start on this phone'

    def show_jpeg(self, data: bytes):
        img = QImage.fromData(data, 'JPG')
        if not img.isNull():
            self.pix = QPixmap.fromImage(img); self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.fillRect(self.rect(), QColor('#000'))
        if self.pix:
            s = self.pix.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawPixmap((self.width() - s.width()) // 2, (self.height() - s.height()) // 2, s)
        else:
            p.setPen(QColor(MUTE)); p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self.note)


class PhonePanel(QFrame):
    def __init__(self, app: 'Main', serial: str, model: str):
        super().__init__(); self.setObjectName('panel')
        self.app, self.serial, self.stream, self.buf = app, serial, None, b''
        self.frames, self.fps = 0, 0.0
        root = QGridLayout(self); root.setContentsMargins(14, 14, 14, 14); root.setHorizontalSpacing(16)

        head = QHBoxLayout()
        t = QLabel(f'{model}'); t.setObjectName('title'); head.addWidget(t)
        s = QLabel(serial); s.setObjectName('mute'); head.addWidget(s); head.addStretch(1)
        for text, name, fn in (('Start AI', 'go', lambda: self.app.start(self.serial, False)),
                               ('Watch only', '', lambda: self.app.start(self.serial, True)),
                               ('Stop', 'halt', lambda: self.app.post('live/stop', {'serial': self.serial})),
                               ('Raw mirror', '', self.raw_mirror)):
            b = QPushButton(text); b.setObjectName(name); b.clicked.connect(fn); head.addWidget(b)
        root.addLayout(head, 0, 0, 1, 2)

        self.video = Video(); root.addWidget(self.video, 1, 0)
        side = QVBoxLayout(); side.setSpacing(8)
        self.status = QLabel('Loading…'); self.status.setObjectName('status'); self.status.setWordWrap(True)
        side.addWidget(self.status)

        stats = QGridLayout(); stats.setHorizontalSpacing(18); stats.setVerticalSpacing(2)
        self.big = {}
        for i, key in enumerate(('Matches', 'Elixir', 'Frame to tap', 'Live view')):
            k = QLabel(key); k.setObjectName('key'); v = QLabel('—'); v.setObjectName('big')
            stats.addWidget(k, 0, i); stats.addWidget(v, 1, i); self.big[key] = v
        side.addLayout(stats)

        grid = QGridLayout(); grid.setHorizontalSpacing(12); grid.setVerticalSpacing(6)
        self.rows = {}
        for i, key in enumerate(('Model', 'Screen', 'Our towers', 'Enemy towers', 'Troops seen',
                                 'Last decision', 'Timing', 'Session')):
            k = QLabel(key); k.setObjectName('key'); k.setAlignment(Qt.AlignTop)
            v = QLabel('—'); v.setObjectName('val'); v.setWordWrap(True); v.setTextFormat(Qt.RichText)
            grid.addWidget(k, i, 0); grid.addWidget(v, i, 1); self.rows[key] = v
        grid.setColumnStretch(1, 1); side.addLayout(grid)

        cap = QLabel("Network's choice this decision"); cap.setObjectName('key'); side.addWidget(cap)
        self.bars = []
        for _ in range(5):
            row = QHBoxLayout(); n = QLabel('—'); n.setObjectName('val'); n.setFixedWidth(110)
            bar = QProgressBar(); bar.setRange(0, 1000); bar.setTextVisible(False); bar.setFixedHeight(12)
            v = QLabel(''); v.setObjectName('val'); v.setFixedWidth(46); v.setAlignment(Qt.AlignRight)
            row.addWidget(n); row.addWidget(bar, 1); row.addWidget(v); side.addLayout(row)
            self.bars.append((n, bar, v))
        side.addStretch(1)
        w = QWidget(); w.setLayout(side); w.setMinimumWidth(420)
        root.addWidget(w, 1, 1); root.setColumnStretch(0, 5); root.setColumnStretch(1, 6)

        self.fps_timer = QTimer(self); self.fps_timer.timeout.connect(self._tick_fps); self.fps_timer.start(1000)

    # ---- video: MJPEG over one long-lived request, parsed by JPEG markers
    def open_stream(self):
        if self.stream is not None:
            return
        req = QNetworkRequest(QUrl(f'{BASE}/api/live/stream?serial={self.serial}'))
        self.stream = self.app.net.get(req); self.buf = b''
        self.stream.readyRead.connect(self._read)
        self.stream.finished.connect(self._closed)

    def close_stream(self):
        if self.stream is not None:
            s, self.stream = self.stream, None
            s.abort(); s.deleteLater()

    def _closed(self):
        self.stream = None

    def _read(self):
        if self.stream is None:
            return
        self.buf += bytes(self.stream.readAll())
        last = None
        while True:                                  # keep only the newest complete frame
            a = self.buf.find(SOI)
            b = self.buf.find(EOI, a + 2) if a >= 0 else -1
            if a < 0 or b < 0:
                break
            last = self.buf[a:b + 2]; self.buf = self.buf[b + 2:]
        if len(self.buf) > 4_000_000:
            self.buf = b''
        if last:
            self.video.show_jpeg(last); self.frames += 1

    def _tick_fps(self):
        self.fps, self.frames = float(self.frames), 0
        self.big['Live view'].setText(f'{self.fps:.0f} fps' if self.stream else '—')

    def show_still(self, data: bytes):
        self.video.show_jpeg(data)

    def raw_mirror(self):
        exe = shutil.which('scrcpy')
        if not exe:
            self.status.setText('scrcpy is not installed: brew install scrcpy'); return
        subprocess.Popen([exe, '-s', self.serial, '--no-control', '--max-fps', '60',
                          '--window-title', f'{self.serial} raw 60 fps'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ---- status
    def update_status(self, s: dict):
        running = s.get('status') not in (None, 'idle', 'stopped') and not str(s.get('status', '')).startswith('AI not')
        if running:
            self.open_stream()
        else:
            self.close_stream()
            self.app.get(f'live/frame?serial={self.serial}', self.show_still, raw=True)
        p = s.get('perceived') or {}
        self.status.setText(' · '.join(str(x) for x in (s.get('status'), s.get('message'), s.get('error')) if x))
        self.big['Matches'].setText(f"{s.get('wins', 0) or 0}W {s.get('losses', 0) or 0}L" if s.get('matches') is not None else '—')
        el = p.get('elixir'); self.big['Elixir'].setText('—' if el is None else f'{el:.0f}/10')
        self.big['Frame to tap'].setText(ms(s.get('reaction_ms')))
        t = p.get('towers') or {}
        tw = lambda side: ', '.join(f"{n} {pct((t.get(side) or {}).get(k))}" for k, n in (('1', 'Left'), ('2', 'Right'), ('0', 'King')))
        troops = p.get('troops') or []
        ours, theirs = sum(1 for u in troops if not u.get('team')), sum(1 for u in troops if u.get('team'))
        la = s.get('last_action')
        self.rows['Model'].setText(f"{s.get('run') or '—'}, {s.get('checkpoint') or ''}")
        self.rows['Screen'].setText(str(s.get('screen') or '—'))
        self.rows['Our towers'].setText(f"<span style='color:{BLUE}'>{tw('own') if t else '—'}</span>")
        self.rows['Enemy towers'].setText(f"<span style='color:{RED}'>{tw('enemy') if t else '—'}</span>")
        self.rows['Troops seen'].setText(f"<span style='color:{BLUE}'>{ours} ours</span>, <span style='color:{RED}'>{theirs} enemy</span>"
                                         f" ({p.get('troop_source') or '—'})")
        self.rows['Last decision'].setText(f"<b>{la['card']}</b> at tile ({la['tile'][0]}, {la['tile'][1]})" if la else '—')
        self.rows['Timing'].setText(f"screen {ms(s.get('capture_ms'))}, reading {ms(s.get('read_ms'))}, "
                                    f"network {ms(s.get('inference_ms'), 2)}; AI loop {s.get('fps') or 0:.0f} fps, decides every {s.get('decision_period') or 1:g} s")
        self.rows['Session'].setText(str(s.get('session') or '—'))
        conf = s.get('confidence'); hand = p.get('hand') or []
        if not conf:
            return                                   # keep showing the last decision's probabilities
        names = [*hand, 'Wait']
        for i, (n, bar, v) in enumerate(self.bars):
            if i < len(names) and conf and i < len(conf):
                wait = i < len(hand) and i in (p.get('blocked_slots') or [])
                n.setText(names[i] + (' (no elixir)' if wait else '')); bar.setValue(int(conf[i] * 1000)); v.setText(f'{conf[i] * 100:.0f}%')
            else:
                n.setText('—' if i == 0 else ''); bar.setValue(0); v.setText('')


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Arena Lab Live'); self.resize(1500, 950)
        self.net = QNetworkAccessManager(self)
        self.panels: dict[str, PhonePanel] = {}
        top = QHBoxLayout(); top.setContentsMargins(16, 12, 16, 8)
        t = QLabel('Arena Lab Live'); t.setObjectName('title'); top.addWidget(t); top.addSpacing(16)
        m = QLabel('Model'); m.setObjectName('mute'); top.addWidget(m)
        self.model = QComboBox(); self.model.setMinimumWidth(380); top.addWidget(self.model)
        self.note = QLabel(''); self.note.setObjectName('mute'); top.addWidget(self.note, 1)
        for text, name, fn in (('Start AI on all phones', 'go', lambda: [self.start(s, False) for s in self.panels]),
                               ('Stop all', 'halt', lambda: self.post('live/stop', {}))):
            b = QPushButton(text); b.setObjectName(name); b.clicked.connect(fn); top.addWidget(b)
        self.body = QVBoxLayout(); self.body.setContentsMargins(16, 8, 16, 16); self.body.setSpacing(14)
        self.empty = QLabel('Looking for phones over ADB…'); self.empty.setObjectName('mute'); self.body.addWidget(self.empty)
        self.body.addStretch(1)
        inner = QWidget(); inner.setLayout(self.body)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(inner); scroll.setFrameShape(QFrame.NoFrame)
        root = QWidget(); lay = QVBoxLayout(root); lay.setContentsMargins(0, 0, 0, 0); lay.addLayout(top); lay.addWidget(scroll)
        self.setCentralWidget(root)

        self.get('runs', self._models)
        self._phones(); self._poll()
        t1 = QTimer(self); t1.timeout.connect(self._phones); t1.start(5000)
        t2 = QTimer(self); t2.timeout.connect(self._poll); t2.start(400)

    # ---- tiny async HTTP helpers
    def get(self, path, cb, raw=False):
        r = self.net.get(QNetworkRequest(QUrl(f'{BASE}/api/{path}')))
        r.finished.connect(lambda: self._done(r, cb, raw))

    def post(self, path, body, cb=None):
        req = QNetworkRequest(QUrl(f'{BASE}/api/{path}')); req.setHeader(QNetworkRequest.ContentTypeHeader, 'application/json')
        r = self.net.post(req, QByteArray(json.dumps(body).encode()))
        r.finished.connect(lambda: self._done(r, cb or (lambda d: None), False))

    def _done(self, r: QNetworkReply, cb, raw):
        data = bytes(r.readAll()); ok = r.error() == QNetworkReply.NoError; r.deleteLater()
        if not raw:
            try:
                data = json.loads(data.decode('utf-8', 'replace'), strict=False)
            except Exception:
                data = {'detail': 'The phones server on port 8766 is not answering.'} if not ok else {}
        if not ok and not raw:
            self.note.setText(str((data or {}).get('detail') if isinstance(data, dict) else 'Request failed'))
        elif raw and not ok:
            return
        cb(data)

    def _models(self, runs):
        self.model.clear(); pick = 0
        for r in runs if isinstance(runs, list) else []:
            for g in reversed(r.get('checkpoints') or []):
                label = f"{r['name']}, generation {g['generation']}" + (', real deck' if (r.get('config') or {}).get('profile') == 'arena1' else '')
                self.model.addItem(label, (r['name'], g['generation']))
                if r['name'] == 'arena1-mixed-cont' and g['generation'] == 800:
                    pick = self.model.count() - 1
        self.model.setCurrentIndex(pick)

    def start(self, serial, dry):
        run, gen = self.model.currentData() or ('arena1-mixed-cont', 800)
        self.post('live/start', {'serial': serial, 'run': run, 'generation': gen, 'dry_run': dry,
                                 'auto_camp': True, 'perception': 'buildabot'},
                  lambda d: self.note.setText(d.get('detail', '') if isinstance(d, dict) else ''))

    def _phones(self):
        self.get('android/devices', self._phones_done)

    def _phones_done(self, devs):
        devs = [d for d in devs if isinstance(d, dict) and d.get('status') == 'device' and not d['serial'].startswith('emulator')] \
            if isinstance(devs, list) else []
        for d in devs:
            if d['serial'] not in self.panels:
                model = next((x.split(':', 1)[1] for x in d.get('details', '').split() if x.startswith('model:')), d['serial'])
                panel = PhonePanel(self, d['serial'], model.replace('_', ' '))
                self.body.insertWidget(self.body.count() - 1, panel); self.panels[d['serial']] = panel
        self.empty.setVisible(not self.panels and not devs)
        if not devs and not self.panels:
            self.empty.setText('No phones connected over ADB. Plug one in with USB debugging on.')

    def _poll(self):
        self.get('live/status', self._status)

    def _status(self, d):
        agents = (d or {}).get('agents') or {} if isinstance(d, dict) else {}
        for serial, panel in self.panels.items():
            panel.update_status(agents.get(serial) or {'status': 'AI not running on this phone'})


def main():
    app = QApplication(sys.argv); app.setApplicationName('Arena Lab Live'); app.setStyleSheet(STYLE)
    app.setFont(QFont('Avenir Next', 13))
    w = Main(); w.show()
    import os
    snap = os.environ.get('ARENA_SNAPSHOT')          # self-check: save the window, then keep running
    if snap:
        QTimer.singleShot(8000, lambda: w.grab().save(snap))
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
