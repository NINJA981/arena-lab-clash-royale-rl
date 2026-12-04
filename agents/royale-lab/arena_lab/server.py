"""Local FastAPI control plane. Run: python -m arena_lab.server"""
import importlib.metadata
import shutil
import subprocess
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import os

from .evaluation import Evaluator

# 8765 runs training; a second process (ARENA_PORT=8766) runs the phones so it can be
# restarted without interrupting a training run.
PORT = int(os.environ.get('ARENA_PORT', '8765'))
from .live import CAPTURES, DECK, TEMPLATES, Geometry, LiveAgent, Phone, peek, save_unlabelled
from .storage import list_runs, resolve_run
from .trainer import Trainer

app = FastAPI(title='Arena Lab')
trainer, evaluator = Trainer(), Evaluator()
agents: dict[str, LiveAgent] = {}
STATIC = Path(__file__).parent / 'static'


@app.middleware('http')
async def local_mutations(request: Request, call_next):
    if request.method == 'POST':
        origin = request.headers.get('origin')
        if origin and origin not in tuple(f'http://{h}:{PORT}' for h in ('127.0.0.1', 'localhost')):
            return Response('Local requests only', status_code=403)
    return await call_next(request)


class Start(BaseModel):
    name: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,80}$')
    total: int = Field(default=200, ge=1, le=100000)
    envs: int = Field(default=8, ge=1, le=32)
    rollout: int = Field(default=128, ge=8, le=256)
    seed: int = Field(default=42, ge=0, le=2**31-1)
    save_every: int = Field(default=5, ge=1, le=1000)
    pace: float = Field(default=0, ge=0, le=1000)
    reward: Literal['shaped', 'terminal'] = 'shaped'
    opponent: Literal['scripted', 'random', 'mixed'] = 'scripted'
    profile: Literal['classic', 'arena1'] = 'classic'
    resume_run: str | None = None
    resume_generation: int | None = Field(default=None, ge=0)


def checkpoint(run, generation):
    p = resolve_run(run) / f'generation_{generation:06d}.pt'
    if not p.is_file():
        raise ValueError('Saved generation not found.')
    return p


@app.get('/api/status')
def status():
    return trainer.snapshot()


@app.get('/api/engine')
def engine():
    try:
        import royalesim
        return {'available': True, 'version': importlib.metadata.version('royalesim')}
    except ImportError:
        return {'available': False, 'error': 'Install royalesim into the project environment.'}


@app.post('/api/start')
def start(cfg: Start):
    try:
        if evaluator.thread and evaluator.thread.is_alive():
            raise ValueError('Wait for evaluation to finish before starting training.')
        if not engine()['available']:
            raise ValueError('RoyaleSim is not installed; no fallback simulator will be used.')
        resume = None
        data = cfg.model_dump(exclude={'resume_run', 'resume_generation'})
        if cfg.resume_run is not None:
            import torch
            resume = checkpoint(cfg.resume_run, cfg.resume_generation or 0)
            ck = torch.load(resume, map_location='cpu', weights_only=False)
            if cfg.total <= ck['generation']:
                raise ValueError('Total generations must be greater than the saved generation.')
            for key in ('envs', 'rollout', 'seed', 'reward', 'opponent', 'profile'):
                data[key] = ck['config'].get(key, 'classic')
            data['parent'] = {'run': cfg.resume_run, 'generation': ck['generation']}
        trainer.start(data, resume)
        return {'ok': True}
    except (ValueError, FileExistsError) as e:
        raise HTTPException(409, str(e))


class Control(BaseModel):
    action: Literal['pause', 'save', 'stop', 'pace']
    value: float = Field(default=0, ge=0, le=1000)


@app.post('/api/control')
def control(body: Control):
    try:
        trainer.control(body.action, body.value)
        return {'ok': True}
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.get('/api/runs')
def runs():
    return list_runs()


@app.get('/api/checkpoint/{run}/{generation}')
def download(run: str, generation: int):
    try:
        p = checkpoint(run, generation)
        return FileResponse(p, filename=f'{run}_{p.name}')
    except ValueError as e:
        raise HTTPException(404, str(e))


class EvalRequest(BaseModel):
    run: str
    generation: int = Field(ge=0)
    games: int = Field(default=20, ge=2, le=500)
    seed: int = Field(default=1000000, ge=0, le=2**31-1)


@app.post('/api/evaluate')
def evaluate(body: EvalRequest):
    try:
        if trainer.thread and trainer.thread.is_alive():
            raise ValueError('Save and stop training before evaluation to isolate latency and random state.')
        evaluator.start(checkpoint(body.run, body.generation), body.games, body.seed)
        return {'ok': True}
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.get('/api/evaluation')
def evaluation():
    return evaluator.state


def adb(args, binary=False):
    exe = shutil.which('adb')
    if not exe:
        raise HTTPException(503, 'ADB is not installed.')
    try:
        result = subprocess.run([exe, *args], capture_output=True, timeout=12)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, 'ADB timed out; check the emulator connection.')
    if result.returncode:
        raise HTTPException(503, result.stderr.decode(errors='replace')[:600])
    return result.stdout if binary else result.stdout.decode(errors='replace')


@app.get('/api/android/devices')
def devices():
    lines = adb(['devices', '-l']).splitlines()[1:]
    return [{'serial': parts[0], 'status': parts[1], 'details': ' '.join(parts[2:])}
            for line in lines if len(parts := line.split()) >= 2 and not line.startswith('*')]


@app.get('/api/android/screenshot')
def screenshot(serial: str):
    if serial not in [d['serial'] for d in devices() if d['status'] == 'device']:
        raise HTTPException(409, 'Choose an online ADB device.')
    png = adb(['-s', serial, 'exec-out', 'screencap', '-p'], binary=True)
    if not png.startswith(b'\x89PNG'):
        raise HTTPException(502, 'Device did not return a PNG screenshot.')
    return Response(png, media_type='image/png')



class LiveStart(BaseModel):
    serial: str
    run: str
    generation: int = Field(ge=0)
    dry_run: bool = False
    auto_camp: bool = True
    perception: Literal['buildabot', 'opencv'] = 'buildabot'


def online(serial):
    if serial not in [d['serial'] for d in devices() if d['status'] == 'device']:
        raise HTTPException(409, 'Choose an online ADB device.')


@app.post('/api/live/start')
def live_start(body: LiveStart):
    online(body.serial)
    try:
        old = agents.get(body.serial)
        if old and old.thread and old.thread.is_alive():
            raise ValueError('The AI is already running on this phone.')
        if body.perception == 'buildabot':
            from .live_cr import LiveAgentCR
            agents[body.serial] = LiveAgentCR()
        else:
            agents[body.serial] = LiveAgent()
        agents[body.serial].start(
            body.serial, checkpoint(body.run, body.generation), body.dry_run, body.auto_camp)
        return {'ok': True}
    except ValueError as e:
        raise HTTPException(409, str(e))


class LiveStop(BaseModel):
    serial: str | None = None


@app.post('/api/live/stop')
def live_stop(body: LiveStop):
    for serial, agent in agents.items():
        if body.serial in (None, serial):
            agent.stop()
    return {'ok': True}


def _clean(s):
    if s.get('status') != 'error':
        s.pop('trace', None)
    return s


@app.get('/api/live/status')
def live_status(serial: str | None = None):
    base = {'templates': sorted({p.stem.split('_')[0] for p in TEMPLATES.glob('*.png')}), 'deck': DECK}
    if serial is not None:
        a = agents.get(serial)
        return {**base, **(_clean(a.snapshot()) if a else {'status': 'idle'})}
    return {**base, 'agents': {k: _clean(a.snapshot()) for k, a in agents.items()}}


@app.get('/api/live/frame')
def live_frame(serial: str | None = None):
    a = agents.get(serial) if serial else next(iter(agents.values()), None)
    if a and a.last_png and a.thread and a.thread.is_alive():
        return Response(a.last_png, media_type='image/jpeg', headers={'Cache-Control': 'no-store'})
    if not serial:
        raise HTTPException(404, 'No live frame yet.')
    online(serial)
    return Response(peek(serial), media_type='image/jpeg', headers={'Cache-Control': 'no-store'})


@app.get('/api/live/stream')
def live_stream(serial: str):
    """MJPEG: every annotated frame is pushed as soon as the agent draws it (~10 fps)."""
    import time as _t
    from fastapi.responses import StreamingResponse

    def gen():
        last = None
        while True:
            a = agents.get(serial)
            frame = a.last_png if a else None
            if frame is not None and frame is not last:
                last = frame
                yield b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ' + str(len(frame)).encode() + b'\r\n\r\n' + frame + b'\r\n'
            _t.sleep(.02)
    return StreamingResponse(gen(), media_type='multipart/x-mixed-replace; boundary=frame',
                             headers={'Cache-Control': 'no-store'})


class Serial(BaseModel):
    serial: str


@app.post('/api/live/capture-hand')
def capture_hand(body: Serial):
    online(body.serial)
    img = Phone(body.serial).capture()
    return {'files': save_unlabelled(img, Geometry(img.shape[1], img.shape[0]))}


@app.get('/api/live/unlabelled/{name}')
def unlabelled(name: str):
    p = CAPTURES / name
    if '/' in name or not p.is_file():
        raise HTTPException(404, 'Not found.')
    return FileResponse(p)


class Label(BaseModel):
    file: str = Field(pattern=r'^[a-z0-9_]+\.png$')
    card: str


@app.post('/api/live/label')
def label(body: Label):
    if body.card not in (*DECK, 'MiniPekka'):
        raise HTTPException(422, 'Card must be one of the trained deck.')
    src = CAPTURES / body.file
    if not src.is_file():
        raise HTTPException(404, 'Capture not found.')
    TEMPLATES.mkdir(parents=True, exist_ok=True)
    src.rename(TEMPLATES / f'{body.card}_{body.file}')
    return {'ok': True}


app.mount('/', StaticFiles(directory=STATIC, html=True), name='static')

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=PORT)
