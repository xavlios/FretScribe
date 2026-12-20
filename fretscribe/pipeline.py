"""One call from audio to files, shared by the CLI and the GUI."""
from pathlib import Path

from . import export
from .tab import TUNINGS, build_tab
from .transcribe import estimate_bpm, transcribe

FORMATS = ("txt", "musicxml", "mid")


def process(signal, samplerate, out_base, mode="poly", bpm=None, tuning="standard",
            sensitivity=0.5, beats_per_measure=4, formats=FORMATS, max_fret=22, beat_one=None):
    """beat_one: seconds into the audio where bar 1 starts (from the metronome); None = first note."""
    # Returns (written_paths, ascii_tab, bpm_used, note_count).
    if tuning not in TUNINGS:
        raise ValueError(f"Unknown tuning '{tuning}'. Options: {', '.join(TUNINGS)}")
    if mode not in ("poly", "mono"):
        raise ValueError("mode must be 'poly' or 'mono'")
    if not 1 <= beats_per_measure <= 16:
        raise ValueError("beats per measure must be 1-16")
    bad = set(formats) - set(FORMATS)
    if bad:
        raise ValueError(f"Unknown format(s): {', '.join(sorted(bad))}")
    out_base = Path(out_base)
    out_base.parent.mkdir(parents=True, exist_ok=True)

    notes = transcribe(signal, samplerate, mode=mode, sensitivity=sensitivity)
    bpm = float(bpm) if bpm else estimate_bpm(signal, samplerate)
    events = build_tab(notes, bpm, tuning, max_fret, beat_one)
    title = out_base.stem
    ascii_tab = export.to_ascii(events, tuning, beats_per_measure, title=title)

    written = []
    if "txt" in formats:
        p = out_base.with_suffix(".txt")
        p.write_text(ascii_tab, encoding="utf-8")
        written.append(p)
    if "musicxml" in formats:
        p = out_base.with_suffix(".musicxml")
        p.write_text(export.to_musicxml(events, bpm, tuning, beats_per_measure, title), encoding="utf-8")
        written.append(p)
    if "mid" in formats and notes:
        p = out_base.with_suffix(".mid")
        export.write_midi(p, notes, bpm, start=beat_one)
        written.append(p)
    return written, ascii_tab, bpm, len(notes)
