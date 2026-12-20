"""Writers: ASCII tab (.txt), MusicXML with a TAB staff (.musicxml, opens in MuseScore / Guitar Pro), MIDI (.mid)."""
from xml.sax.saxutils import escape

from .audio import NOTE_NAMES, midi_name
from .tab import SLOTS_PER_BEAT, TUNINGS

PIECES = [16, 12, 8, 6, 4, 3, 2, 1]  # 16th-note lengths with a single notated value
TYPES = {16: ("whole", 0), 12: ("half", 1), 8: ("half", 0), 6: ("quarter", 1),
         4: ("quarter", 0), 3: ("eighth", 1), 2: ("eighth", 0), 1: ("16th", 0)}


def _tuning(tuning):
    return TUNINGS[tuning] if isinstance(tuning, str) else list(tuning)


def _split(length):
    out = []
    for p in PIECES:
        while length >= p:
            out.append(p)
            length -= p
    return out


def _measures(events, beats_per_measure):
    """Per measure: list of (length, notes_or_None, tie_stop, tie_start). Notes crossing a barline are tied."""
    per = beats_per_measure * SLOTS_PER_BEAT
    total = max(e.slot + e.length for e in events)
    n_measures = -(-total // per)
    timeline = [[] for _ in range(n_measures)]
    cursor = 0
    for ev in events + [None]:
        start = ev.slot if ev else n_measures * per
        spans = [(cursor, start, None)]
        if ev:
            spans.append((ev.slot, ev.slot + ev.length, ev.notes))
            cursor = ev.slot + ev.length
        for a, b, notes in spans:
            pieces = []  # (measure, length)
            while a < b:
                m = a // per
                cut = min(b, (m + 1) * per)
                pieces += [(m, p) for p in _split(cut - a)]
                a = cut
            held = notes is not None
            for i, (m, p) in enumerate(pieces):
                timeline[m].append((p, notes, held and i > 0, held and i < len(pieces) - 1))
    return timeline


def to_ascii(events, tuning="standard", beats_per_measure=4, measures_per_line=4, title="FretScribe"):
    tun = _tuning(tuning)
    names = [NOTE_NAMES[m % 12] for m in tun]
    width = max(len(n) for n in names)
    per = beats_per_measure * SLOTS_PER_BEAT
    if not events:
        return f"{title}\n(no notes detected)\n"
    total = max(e.slot + e.length for e in events)
    n_measures = -(-total // per)
    by_slot = {e.slot: e for e in events}

    def measure_cols(m):
        cols = []
        for slot in range(m * per, (m + 1) * per):
            ev = by_slot.get(slot)
            frets = {n.string: str(n.fret) for n in ev.notes} if ev else {}
            w = max([len(v) for v in frets.values()] + [1]) + 1
            cols.append([frets.get(s, "").ljust(w, "-") for s in range(len(tun))])
        return cols

    lines = [title, f"Tuning: {' '.join(midi_name(m) for m in tun)}", ""]
    for start in range(0, n_measures, measures_per_line):
        rows = ["" for _ in tun]
        for m in range(start, min(start + measures_per_line, n_measures)):
            for col in measure_cols(m):
                for s in range(len(tun)):
                    rows[s] += col[s]
            rows = [r + "|" for r in rows]
        for s in reversed(range(len(tun))):  # high string on top, like every tab
            lines.append(f"{names[s].rjust(width)}|-{rows[s]}")
        lines.append("")
    return "\n".join(lines)


def to_musicxml(events, bpm, tuning="standard", beats_per_measure=4, title="FretScribe"):
    tun = _tuning(tuning)
    S = len(tun)

    def pitch_xml(midi):
        name = NOTE_NAMES[midi % 12]
        alter = "<alter>1</alter>" if "#" in name else ""
        return f"<pitch><step>{name[0]}</step>{alter}<octave>{midi // 12 - 1}</octave></pitch>"

    tuning_xml = "".join(
        f'<staff-tuning line="{i + 1}"><tuning-step>{NOTE_NAMES[m % 12][0]}</tuning-step>'
        + ("<tuning-alter>1</tuning-alter>" if "#" in NOTE_NAMES[m % 12] else "")
        + f"<tuning-octave>{m // 12 - 1}</tuning-octave></staff-tuning>"
        for i, m in enumerate(tun)
    )
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">',
        '<score-partwise version="4.0">',
        f"<work><work-title>{escape(title)}</work-title></work>",
        '<part-list><score-part id="P1"><part-name>Guitar</part-name>'
        '<score-instrument id="P1-I1"><instrument-name>Electric Guitar</instrument-name></score-instrument>'
        '<midi-instrument id="P1-I1"><midi-program>28</midi-program></midi-instrument></score-part></part-list>',
        '<part id="P1">',
    ]
    measures = _measures(events, beats_per_measure) if events else [[(beats_per_measure * 4, None, False, False)]]
    for mi, items in enumerate(measures):
        out.append(f'<measure number="{mi + 1}">')
        if mi == 0:
            out.append(
                f"<attributes><divisions>{SLOTS_PER_BEAT}</divisions><time><beats>{beats_per_measure}</beats>"
                f"<beat-type>4</beat-type></time><clef><sign>TAB</sign><line>5</line></clef>"
                f"<staff-details><staff-lines>{S}</staff-lines>{tuning_xml}</staff-details></attributes>"
                f'<direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit>'
                f'<per-minute>{round(bpm)}</per-minute></metronome></direction-type><sound tempo="{round(bpm)}"/></direction>'
            )
        for length, notes, tie_stop, tie_start in items:
            typ, dots = TYPES[length]
            dot = "<dot/>" * dots
            if notes is None:
                out.append(f"<note><rest/><duration>{length}</duration><type>{typ}</type>{dot}</note>")
                continue
            for i, n in enumerate(sorted(notes, key=lambda n: n.midi)):
                ties = ('<tie type="stop"/>' if tie_stop else "") + ('<tie type="start"/>' if tie_start else "")
                tied = ('<tied type="stop"/>' if tie_stop else "") + ('<tied type="start"/>' if tie_start else "")
                out.append(
                    f"<note>{'<chord/>' if i else ''}{pitch_xml(n.midi)}<duration>{length}</duration>{ties}"
                    f"<type>{typ}</type>{dot}<notations>{tied}<technical><string>{S - n.string}</string>"
                    f"<fret>{n.fret}</fret></technical></notations></note>"
                )
        out.append("</measure>")
    out += ["</part>", "</score-partwise>"]
    return "\n".join(out)


def write_midi(path, notes, bpm, program=27, start=None):
    """Unquantized, so it keeps your actual feel. program 27 = Electric Guitar (clean), 0-based.
    start: time of bar 1 (metronome takes); defaults to the first note."""
    import mido
    ppq = 480
    t0 = start if start is not None else (notes[0].start if notes else 0.0)
    notes = [n for n in notes if n.start >= t0 - 0.05]  # same slack as the tab: a hair early is still on beat
    tick = lambda s: max(0, int(round((s - t0) * bpm / 60.0 * ppq)))
    msgs = []
    for n in notes:
        msgs.append((tick(n.start), 1, mido.Message("note_on", note=n.midi, velocity=n.velocity)))
        msgs.append((tick(n.end), 0, mido.Message("note_off", note=n.midi, velocity=0)))
    msgs.sort(key=lambda x: (x[0], x[1]))  # offs before ons on the same tick
    mid = mido.MidiFile(ticks_per_beat=ppq)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm)))
    tr.append(mido.Message("program_change", program=program))
    last = 0
    for t, _, msg in msgs:
        tr.append(msg.copy(time=t - last))
        last = t
    mid.save(path)
