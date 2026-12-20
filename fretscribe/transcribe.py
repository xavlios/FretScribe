"""Audio -> list of Note. Two engines:

poly: Spotify Basic Pitch (neural net, handles chords). Best default.
mono: librosa pYIN pitch tracking + onsets. Lighter, single notes / lead lines only.
"""
import os
import tempfile
from dataclasses import dataclass

import numpy as np

# Guitar range in standard tuning: low E2 (82 Hz) to fret 24 on high E (E6, 1319 Hz).
GUITAR_FMIN, GUITAR_FMAX = 75.0, 1400.0


@dataclass
class Note:
    start: float   # seconds
    end: float     # seconds
    midi: int
    velocity: int  # 1-127


def transcribe(signal, samplerate, mode="poly", sensitivity=0.5, min_note_ms=60):
    """sensitivity 0..1: higher catches quieter notes but risks ghost notes."""
    if signal.size == 0:
        return []
    if not 0.0 <= sensitivity <= 1.0:
        raise ValueError("sensitivity must be between 0 and 1")
    if mode == "poly":
        notes = _drop_octave_ghosts(_poly(signal, samplerate, sensitivity, min_note_ms))
    else:
        notes = _mono(signal, samplerate, sensitivity, min_note_ms)
    return sorted(notes, key=lambda n: (n.start, n.midi))


def _drop_octave_ghosts(notes, window=0.05, ratio=0.65):
    """A plucked note's overtones often come back as a quiet note an octave (or octave+5th) up,
    either at the attack or re-detected while the note rings. Such a note is dropped only when it
    starts on its own (or with just its root), so real chords, which contain octaves, are left alone."""
    notes = sorted(notes, key=lambda n: n.start)
    keep = []
    for hi in notes:
        group = [n for n in notes if abs(n.start - hi.start) <= window]
        ghost = False
        for lo in notes:
            if (hi.midi - lo.midi in (12, 19, 24) and hi.velocity < ratio * lo.velocity
                    and lo.start - window <= hi.start < lo.end           # lo is sounding
                    and all(n is hi or n is lo for n in group)):          # hi isn't part of a chord attack
                ghost = True
                break
        if not ghost:
            keep.append(hi)
    return keep


def _poly(signal, sr, sensitivity, min_note_ms):
    import logging
    logging.getLogger().setLevel(logging.ERROR)  # Basic Pitch warns about every backend it didn't find
    import soundfile as sf
    from basic_pitch import ICASSP_2022_MODEL_PATH
    from basic_pitch.inference import predict

    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        sf.write(path, signal, sr)
        _, _, events = predict(
            path, ICASSP_2022_MODEL_PATH,
            onset_threshold=0.7 - 0.4 * sensitivity,   # 0.7 (strict) .. 0.3 (loose)
            frame_threshold=0.45 - 0.3 * sensitivity,
            minimum_note_length=min_note_ms,
            minimum_frequency=GUITAR_FMIN, maximum_frequency=GUITAR_FMAX,
        )
    finally:
        os.remove(path)
    return [Note(float(s), float(e), int(p), max(1, min(127, int(a * 127)))) for s, e, p, a, _ in events]


def _mono(signal, sr, sensitivity, min_note_ms):
    import librosa
    hop = 256
    f0, voiced, _ = librosa.pyin(signal, fmin=GUITAR_FMIN, fmax=GUITAR_FMAX, sr=sr,
                                 frame_length=2048, hop_length=hop)
    rms = librosa.feature.rms(y=signal, frame_length=2048, hop_length=hop)[0][: len(f0)]
    gate = rms.max() * (0.12 - 0.1 * sensitivity) if rms.size else 0
    onsets = set(librosa.onset.onset_detect(y=signal, sr=sr, hop_length=hop, backtrack=False))
    t = lambda i: i * hop / sr

    notes, cur, start, peak = [], None, 0, 0.0
    for i in range(len(f0)):
        m = int(round(librosa.hz_to_midi(f0[i]))) if voiced[i] and rms[i] > gate else None
        # re-attack of the same pitch counts as a new note
        if cur is not None and (m != cur or i in onsets):
            notes.append(Note(t(start), t(i), cur, peak))
            cur = None
        if m is not None and cur is None:
            cur, start, peak = m, i, 0.0
        if cur is not None:
            peak = max(peak, rms[i])
    if cur is not None:
        notes.append(Note(t(start), t(len(f0)), cur, peak))

    top = max((n.velocity for n in notes), default=1) or 1
    out = []
    for n in notes:
        if (n.end - n.start) * 1000 >= min_note_ms:
            n.velocity = max(1, min(127, int(40 + 87 * n.velocity / top)))
            out.append(n)
    return out


def estimate_bpm(signal, sr):
    import librosa
    tempo, _ = librosa.beat.beat_track(y=signal, sr=sr)
    bpm = float(np.atleast_1d(tempo)[0])
    return bpm if 40 <= bpm <= 240 else 120.0
