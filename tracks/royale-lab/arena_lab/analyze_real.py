"""Frame-by-frame analysis of every recorded real-phone match.

Reads runs/real/**/decisions.jsonl (one line per frame: perception, network output, decision,
timings) and match.json, and writes runs/real/analysis.xlsx:
  * Frames   - one row per frame with every field and the problem flags below
  * Matches  - one row per match: result, plays, elixir use, flags
  * Cards    - per card: plays, mean elixir at play, where it was placed, flags
  * Problems - count of each flag across all frames, with example frames

Run: .venv/bin/python -m arena_lab.analyze_real
"""
from __future__ import annotations

import collections
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

ROOT = Path(__file__).resolve().parents[1]
REAL = ROOT / 'runs' / 'real'
COST = {'Giant': 5, 'Knight': 3, 'Archer': 3, 'Archers': 3, 'Musketeer': 4, 'Fireball': 4,
        'Arrows': 3, 'Minions': 3, 'MiniPekka': 4, 'Zap': 2}
SPELLS = {'Fireball': 2.5, 'Arrows': 4.0, 'Zap': 2.5}
OWN_HALF = 15            # own-frame tiles y 0..14 are our side; troops can't be placed past the bridge

FLAGS = {
    'spell_no_enemy': 'Spell cast with no detected enemy within its radius (wasted spell)',
    'spell_no_troops_seen': 'Spell cast while no troops at all were detected',
    'troop_enemy_side': 'Troop card aimed at the enemy half (the game rejects or snaps it)',
    'not_enough_elixir': 'Card tapped with less elixir than it costs (tap does nothing)',
    'unread_card_played': 'Played a slot whose card was not recognised',
    'tower_hp_rise': 'Tower health went up between frames (misread)',
    'tower_revived': 'Tower read as alive after being read destroyed',
    'elixir_missing': 'Elixir not read in a battle frame',
    'hand_unread': 'One or more hand slots not recognised',
    'no_troops_long': 'No troops detected for 20+ s of battle',
    'slow_reaction': 'Frame to tap over 200 ms',
    'elixir_full_waiting': 'Sat at 10 elixir without playing (leaking elixir)',
    'repeat_same_tile': 'Same card on the same tile as the previous play within 3 s',
}


def dist(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5


def analyze():
    frames, matches = [], []
    for log in sorted(REAL.glob('*/session-*/match_*/decisions.jsonl')):
        mdir = log.parent
        meta = json.loads((mdir / 'match.json').read_text()) if (mdir / 'match.json').exists() else {}
        rows = []
        for line in log.read_text().splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        last_tower, dead, last_troop_t, last_play, full_since = {}, set(), None, None, None
        mflags = collections.Counter(); plays = 0; spent = 0
        for r in rows:
            p = r.get('perceived') or {}
            net = r.get('network') or {}
            dec = r.get('decision') or {}
            t = r.get('match_s', 0.0)
            troops = p.get('troops') or []
            enemies = [(u['tx'], u['ty']) for u in troops if u.get('team') == 1]
            el = p.get('elixir')
            flags = []
            card = dec.get('card') if dec.get('sent') else None
            tile = dec.get('tile')
            hand = p.get('hand') or []
            read = p.get('hand_read') or hand
            if el is None:
                flags.append('elixir_missing')
            if any(not h for h in read):
                flags.append('hand_unread')
            if card:
                plays += 1; spent += COST.get(card, 0)
                if card in SPELLS:
                    if not troops:
                        flags.append('spell_no_troops_seen')
                    if not any(dist((tile[0] + .5, tile[1] + .5), e) <= SPELLS[card] for e in enemies):
                        flags.append('spell_no_enemy')
                elif tile and tile[1] >= OWN_HALF:
                    flags.append('troop_enemy_side')
                if el is not None and el + .5 < COST.get(card, 0):
                    flags.append('not_enough_elixir')
                slot = dec.get('slot')
                if slot is not None and slot < len(read) and not read[slot]:
                    flags.append('unread_card_played')
                if last_play and last_play[0] == card and last_play[1] == tile and t - last_play[2] < 3:
                    flags.append('repeat_same_tile')
                last_play = (card, tile, t)
                rt = (r.get('timing_ms') or {}).get('reaction')
                if rt and rt > 200:
                    flags.append('slow_reaction')
            for side, tw in (p.get('towers') or {}).items():
                for k, v in (tw or {}).items():
                    key = (side, k)
                    if v is None:
                        continue
                    if key in dead and v > 0:
                        flags.append('tower_revived')
                    elif key in last_tower and v > last_tower[key] + .03:
                        flags.append('tower_hp_rise')
                    if v == 0:
                        dead.add(key)
                    last_tower[key] = v
            if troops:
                last_troop_t = t
            elif last_troop_t is None:
                last_troop_t = t
            elif t - last_troop_t > 20:
                flags.append('no_troops_long')
            if el is not None and el >= 9.9 and not card:
                full_since = full_since if full_since is not None else t
                if t - full_since > 3:
                    flags.append('elixir_full_waiting')
            else:
                full_since = None
            flags = sorted(set(flags))
            mflags.update(flags)
            probs = net.get('card_probs') or {}
            chosen_p = None
            if card and dec.get('slot') is not None:
                s = (net.get('sampled') or {})
                chosen_p = next((x['p'] for x in net.get('top5') or [] if x.get('action') == s.get('action')), None)
            frames.append({
                'session': mdir.parent.name, 'match': mdir.name, 'frame': r.get('frame'), 'match_s': t,
                'timer': p.get('timer'), 'elixir': el, 'hand': ', '.join(h or '?' for h in hand), 'next': p.get('next'),
                'own_towers': ' '.join(f"{k}:{v:.2f}" for k, v in sorted(((p.get('towers') or {}).get('own') or {}).items()) if v is not None),
                'enemy_towers': ' '.join(f"{k}:{v:.2f}" for k, v in sorted(((p.get('towers') or {}).get('enemy') or {}).items()) if v is not None),
                'own_troops': sum(1 for u in troops if u.get('team') == 0), 'enemy_troops': len(enemies),
                'enemy_tiles': ' '.join(f"({x:.0f},{y:.0f})" for x, y in enemies[:6]),
                'top_card': max(probs, key=probs.get) if probs else None,
                'top_card_p': round(max(probs.values()), 3) if probs else None,
                'value': round(net['value'], 3) if net.get('value') is not None else None,
                'played': card, 'tile': f"({tile[0]},{tile[1]})" if card and tile else None,
                'tile_p': chosen_p, 'reaction_ms': round((r.get('timing_ms') or {}).get('reaction') or 0) or None,
                'loop_ms': round((r.get('timing_ms') or {}).get('loop') or 0) or None,
                'flags': ', '.join(flags),
            })
        dur = rows[-1].get('match_s', 0) if rows else 0
        matches.append({'session': mdir.parent.name, 'match': mdir.name, 'outcome': meta.get('outcome'),
                        'crowns': str(meta.get('crowns')), 'result_from': meta.get('outcome_source'),
                        'frames': len(rows), 'plays': plays, 'elixir_spent': spent, 'seconds': round(dur),
                        'elixir_per_min': round(spent / dur * 60, 1) if dur else None, **{k: mflags[k] for k in FLAGS}})
    return frames, matches


def write(frames, matches, out):
    wb = Workbook(); bold = Font(bold=True); red = PatternFill('solid', fgColor='FFE4E1')

    def sheet(ws, rows):
        if not rows:
            return
        cols = list(rows[0])
        ws.append(cols)
        for c in ws[1]:
            c.font = bold
        for r in rows:
            ws.append([r[c] for c in cols])
            if r.get('flags'):
                for c in ws[ws.max_row]:
                    c.fill = red
        ws.freeze_panes = 'A2'; ws.auto_filter.ref = ws.dimensions
        for i, c in enumerate(cols, 1):
            ws.column_dimensions[ws.cell(1, i).column_letter].width = min(40, max(9, len(c) + 2))

    ws = wb.active; ws.title = 'Problems'
    total = collections.Counter(f for r in frames for f in r['flags'].split(', ') if f)
    plays = sum(1 for r in frames if r['played'])
    ws.append(['flag', 'meaning', 'frames', 'share of plays or frames', 'example (match, frame)'])
    for c in ws[1]:
        c.font = bold
    for f, desc in sorted(FLAGS.items(), key=lambda kv: -total[kv[0]]):
        ex = next((f"{r['session']}/{r['match']} #{r['frame']}" for r in frames if f in r['flags']), '')
        per_play = f in ('spell_no_enemy', 'spell_no_troops_seen', 'troop_enemy_side', 'not_enough_elixir',
                         'unread_card_played', 'slow_reaction', 'repeat_same_tile')
        denom = plays if per_play else len(frames)
        ws.append([f, desc, total[f], f"{total[f] / denom:.0%} of {'plays' if per_play else 'frames'}" if denom else '', ex])
    ws.column_dimensions['B'].width = 70; ws.column_dimensions['A'].width = 22; ws.column_dimensions['E'].width = 50
    sheet(wb.create_sheet('Matches'), matches)
    cards = collections.defaultdict(lambda: collections.Counter())
    for r in frames:
        if r['played']:
            c = cards[r['played']]; c['plays'] += 1; c['elixir_sum'] += r['elixir'] or 0
            c['own_half'] += int(r['tile'] and int(r['tile'].strip('()').split(',')[1]) < OWN_HALF)
            for f in (r['flags'] or '').split(', '):
                if f:
                    c[f] += 1
    rows = [{'card': k, 'plays': v['plays'], 'mean_elixir_at_play': round(v['elixir_sum'] / v['plays'], 1),
             'placed_own_half': v['own_half'], **{f: v[f] for f in FLAGS}} for k, v in sorted(cards.items(), key=lambda kv: -kv[1]['plays'])]
    sheet(wb.create_sheet('Cards'), rows)
    sheet(wb.create_sheet('Frames'), frames)
    wb.save(out)
    return total, plays


if __name__ == '__main__':
    frames, matches = analyze()
    out = REAL / 'analysis.xlsx'
    total, plays = write(frames, matches, out)
    print(f'{len(frames)} frames, {len(matches)} matches, {plays} plays -> {out.relative_to(ROOT)}')
    for f, n in total.most_common():
        print(f'  {f:22s} {n}')
