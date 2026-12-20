import argparse
import sys
from datetime import datetime
from pathlib import Path

from .pipeline import FORMATS, process
from .tab import TUNINGS


def _add_transcribe_opts(p):
    p.add_argument("--mode", choices=["poly", "mono"], default="poly",
                   help="poly = chords + notes (default), mono = single-note lines, lighter")
    p.add_argument("--bpm", type=float, help="tempo for barlines; estimated if omitted")
    p.add_argument("--tuning", choices=list(TUNINGS), default="standard")
    p.add_argument("--sensitivity", type=float, default=0.5, help="0-1, higher catches quieter notes")
    p.add_argument("--beats", type=int, default=4, help="beats per measure (default 4)")
    p.add_argument("--formats", default=",".join(FORMATS), help=f"comma list from {','.join(FORMATS)}")
    p.add_argument("-o", "--out", help="output path without extension")


def _run(signal, sr, args, default_base, beat_one=None):
    written, ascii_tab, bpm, count = process(
        signal, sr, args.out or default_base, mode=args.mode, bpm=args.bpm, tuning=args.tuning,
        sensitivity=args.sensitivity, beats_per_measure=args.beats,
        formats=[f.strip() for f in args.formats.split(",") if f.strip()], beat_one=beat_one,
    )
    print(ascii_tab)
    print(f"{count} notes at {bpm:.0f} BPM")
    for p in written:
        print(f"  wrote {p}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fretscribe", description="Write down what you play on guitar.")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("devices", help="list audio inputs (find your USB guitar interface here)")

    rec = sub.add_parser("record", help="record from your guitar, then transcribe")
    rec.add_argument("-d", "--device", type=int, help="input device index from `fretscribe devices`")
    rec.add_argument("-c", "--channel", type=int, default=1, help="input channel the guitar is on (1-based)")
    rec.add_argument("--no-transcribe", action="store_true", help="only save the WAV")
    rec.add_argument("--click", action="store_true", help="metronome at --bpm with a 1-bar count-in")
    rec.add_argument("--no-count-in", action="store_true", help="with --click: start clicking without a count-in bar")
    _add_transcribe_opts(rec)

    tr = sub.add_parser("transcribe", help="transcribe an existing recording")
    tr.add_argument("audio", help="WAV/FLAC/OGG file")
    _add_transcribe_opts(tr)

    sub.add_parser("gui", help="open the desktop app (default)")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "devices":
            from .audio import list_input_devices
            for i, name, ch, api in list_input_devices():
                print(f"[{i:>3}] {name}  ({ch} in, {api})")
        elif args.cmd == "record":
            from .audio import Metronome, Recorder, save_wav
            met = None
            if args.click:
                if not args.bpm:
                    raise ValueError("--click needs --bpm")
                met = Metronome(args.bpm, args.beats, count_in=not args.no_count_in)
            r = Recorder(args.device, args.channel, metronome=met)
            r.start()
            input("Recording... press Enter to stop.")
            sig = r.stop()
            base = Path(args.out) if args.out else Path("takes") / datetime.now().strftime("take_%Y%m%d_%H%M%S")
            base.parent.mkdir(parents=True, exist_ok=True)
            save_wav(base.with_suffix(".wav"), sig, r.samplerate)
            print(f"  wrote {base.with_suffix('.wav')}  ({len(sig) / r.samplerate:.1f}s)")
            if not args.no_transcribe:
                args.out = str(base)
                _run(sig, r.samplerate, args, base, r.beat_one)
        elif args.cmd == "transcribe":
            from .audio import load_audio
            src = Path(args.audio)
            if not src.is_file():
                raise ValueError(f"File not found: {src}")
            sig, sr = load_audio(src)
            _run(sig, sr, args, src.with_suffix(""))
        else:
            from .gui import main as gui_main
            gui_main()
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0
