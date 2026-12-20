"""End-to-end check on synthetic plucked-string audio (no hardware needed). Run: python -m pytest tests"""
import xml.etree.ElementTree as ET

import numpy as np

from fretscribe.pipeline import process
from fretscribe.tab import TUNINGS, build_tab
from fretscribe.transcribe import Note

SR = 44100


def pluck(midi, dur, sr=SR, seed=0):
    """Karplus-Strong plucked string: close enough to a real guitar for the model."""
    from scipy.signal import lfilter
    period = sr / (440 * 2 ** ((midi - 69) / 12))
    n = int(period)
    frac = period - n  # fractional delay via 2-tap average weighting keeps tuning accurate
    x = np.zeros(int(dur * sr))
    x[:n] = np.random.default_rng(seed + midi).uniform(-1, 1, n)
    a = np.zeros(n + 2)
    a[0], a[n], a[n + 1] = 1, -0.996 * (1 - frac), -0.996 * frac
    return lfilter([1], a, x).astype(np.float32)


def song(parts, beat=0.6):
    out = []
    for pitches in parts:
        seg = sum(pluck(m, beat) for m in pitches) / len(pitches)
        out.append(seg)
    return np.concatenate(out) * 0.5


MELODY = [[52], [55], [57], [59], [62], [64]]
CHORDS = [[43, 47, 50, 55, 59, 67], [40, 47, 52, 55, 59, 64]]  # G, Em


def test_mono_melody(tmp_path):
    _, tab, _, n = process(song(MELODY), SR, tmp_path / "m", mode="mono", bpm=100)
    assert n == len(MELODY), tab


def test_poly_melody_and_chords(tmp_path):
    written, tab, _, _ = process(song(MELODY + CHORDS), SR, tmp_path / "p", mode="poly", bpm=100)
    assert {p.suffix for p in written} == {".txt", ".musicxml", ".mid"}
    ET.parse(tmp_path / "p.musicxml")  # well-formed
    print(tab)


def test_poly_pitches():
    from fretscribe.transcribe import transcribe
    notes = transcribe(song(MELODY + CHORDS), SR, "poly")
    melody = [n.midi for n in notes if n.start < 3.5]
    assert melody == [m for (m,) in MELODY], melody
    g = {n.midi for n in notes if 3.5 < n.start < 4.1}
    em = {n.midi for n in notes if n.start > 4.1}
    assert len(g & set(CHORDS[0])) >= 4 and g <= set(CHORDS[0]), g
    assert len(em & set(CHORDS[1])) >= 4, em


def test_fret_choice_stays_in_position():
    # A minor pentatonic run
    notes = [Note(i * 0.25, i * 0.25 + 0.2, m, 100) for i, m in enumerate([57, 60, 62, 64, 67, 69, 72])]
    events = build_tab(notes, 120)
    frets = [n.fret for e in events for n in e.notes]
    # a playable line: no big shifts between consecutive notes
    assert all(abs(a - b) <= 5 for a, b in zip(frets, frets[1:]) if a and b), frets


def test_chord_uses_distinct_strings():
    notes = [Note(0, 1, m, 100) for m in [40, 47, 52, 55, 59, 64]]
    (ev,) = build_tab(notes, 120)
    assert sorted(n.string for n in ev.notes) == list(range(6))
    assert all(TUNINGS["standard"][n.string] + n.fret == n.midi for n in ev.notes)
