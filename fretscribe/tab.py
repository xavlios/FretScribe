"""Turn notes into guitar tab: quantize to a 16th-note grid, then pick string/fret for each note
with a Viterbi search that keeps the fretting hand where a player would keep it."""
from dataclasses import dataclass, field
from itertools import product

TUNINGS = {  # low string first, as MIDI numbers
    "standard": [40, 45, 50, 55, 59, 64],
    "drop-d": [38, 45, 50, 55, 59, 64],
    "half-step-down": [39, 44, 49, 54, 58, 63],
    "d-standard": [38, 43, 48, 53, 57, 62],
    "open-g": [38, 43, 50, 55, 59, 62],
    "dadgad": [38, 45, 50, 55, 57, 62],
}
SLOTS_PER_BEAT = 4  # 16th notes
MAX_SPAN = 4        # frets one hand can cover


@dataclass
class TabNote:
    string: int   # 0 = lowest string
    fret: int
    midi: int
    velocity: int


@dataclass
class Event:
    """Everything struck on the same 16th slot."""
    slot: int
    length: int                      # in 16ths, until the next event or the notes stop
    notes: list = field(default_factory=list)  # TabNote


def quantize(notes, bpm, chord_window=0.05, beat_one=None):
    """Group notes into events on a 16th grid.
    beat_one: time (s) of the first downbeat, known when a metronome was used; otherwise the first note."""
    if not 20 <= bpm <= 400:
        raise ValueError("bpm must be between 20 and 400")
    slot_s = 60.0 / bpm / SLOTS_PER_BEAT
    if beat_one is not None:  # drop anything played during the count-in
        notes = [n for n in notes if n.start >= beat_one - slot_s / 2]
    if not notes:
        return []
    t0 = notes[0].start if beat_one is None else beat_one
    groups = []
    for n in notes:  # notes are sorted by start
        if groups and n.start - groups[-1][0].start <= chord_window:
            groups[-1].append(n)
        else:
            groups.append([n])

    events, last_slot = [], -1
    for g in groups:
        slot = max(round((g[0].start - t0) / slot_s), last_slot + 1, 0)  # never stack two events on one slot
        end = max(n.end for n in g)
        length = max(1, round((end - g[0].start) / slot_s))
        events.append((slot, length, g))
        last_slot = slot
    out = []
    for i, (slot, length, g) in enumerate(events):
        if i + 1 < len(events):
            length = min(length, events[i + 1][0] - slot)
        out.append(Event(slot, length, g))
    return out


def _positions(midi, tuning, max_fret):
    return [(s, midi - o) for s, o in enumerate(tuning) if 0 <= midi - o <= max_fret]


def _center(combo):
    fretted = [f for _, f in combo if f > 0]
    return sum(fretted) / len(fretted) if fretted else None


def _local_cost(combo):
    fretted = [f for _, f in combo if f > 0]
    span = max(fretted) - min(fretted) if fretted else 0
    return span * 0.5 + (sum(fretted) / len(fretted)) * 0.08 if fretted else 0.0


def _candidates(raw_notes, tuning, max_fret, keep=60):
    # drop notes the guitar can't play, and anything past six strings (keep loudest)
    playable = [n for n in raw_notes if _positions(n.midi, tuning, max_fret)]
    playable = sorted(playable, key=lambda n: -n.velocity)[: len(tuning)]
    # duplicate pitches can't sit on one string anyway
    seen, uniq = set(), []
    for n in playable:
        if n.midi not in seen:
            seen.add(n.midi)
            uniq.append(n)
    playable = sorted(uniq, key=lambda n: n.midi)
    if not playable:
        return [], []
    combos = []
    for combo in product(*[_positions(n.midi, tuning, max_fret) for n in playable]):
        strings = [s for s, _ in combo]
        if len(set(strings)) != len(strings):
            continue
        fretted = [f for _, f in combo if f > 0]
        if fretted and max(fretted) - min(fretted) > MAX_SPAN:
            continue
        combos.append(combo)
    if not combos:  # e.g. a wide-voiced chord; drop the top note and retry
        return _candidates(playable[:-1], tuning, max_fret, keep)
    combos.sort(key=_local_cost)
    return playable, combos[:keep]


def assign_frets(events, tuning="standard", max_fret=22):
    """Fill each event's .notes with TabNotes. Events with nothing playable are dropped."""
    tun = TUNINGS[tuning] if isinstance(tuning, str) else list(tuning)
    prepared = []
    for ev in events:
        playable, combos = _candidates(ev.notes, tun, max_fret)
        if combos:
            prepared.append((ev, playable, combos))
    if not prepared:
        return []

    # Viterbi: cost[i][k] = best total cost ending with combo k at event i
    prev_cost = [_local_cost(c) for c in prepared[0][2]]
    prev_pos = [_center(c) for c in prepared[0][2]]
    back = []
    for _, _, combos in prepared[1:]:
        cost, pos, ptr = [], [], []
        for c in combos:
            ctr = _center(c)
            best, arg = None, 0
            for j, pc in enumerate(prev_cost):
                move = abs(ctr - prev_pos[j]) if ctr is not None and prev_pos[j] is not None else 0
                total = pc + move
                if best is None or total < best:
                    best, arg = total, j
            cost.append(best + _local_cost(c))
            pos.append(ctr if ctr is not None else prev_pos[arg])  # open strings don't move the hand
            ptr.append(arg)
        back.append(ptr)
        prev_cost, prev_pos = cost, pos

    k = min(range(len(prev_cost)), key=prev_cost.__getitem__)
    choice = [k]
    for ptr in reversed(back):
        k = ptr[k]
        choice.append(k)
    choice.reverse()

    out = []
    for (ev, playable, combos), k in zip(prepared, choice):
        ev.notes = [TabNote(s, f, n.midi, n.velocity) for n, (s, f) in zip(playable, combos[k])]
        out.append(ev)
    return out


def build_tab(notes, bpm, tuning="standard", max_fret=22, beat_one=None):
    return assign_frets(quantize(notes, bpm, beat_one=beat_one), tuning, max_fret)
