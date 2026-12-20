# FretScribe

Plug your guitar in over USB, play, and FretScribe writes down what you played:

- **Guitar tab** (`.txt`), readable anywhere
- **MusicXML** (`.musicxml`) with a real TAB staff. Opens in MuseScore, Guitar Pro, TuxGuitar, Sibelius and Finale
- **MIDI** (`.mid`), unquantized, so it keeps your timing, for your DAW

It handles single-note lines **and chords**, picks sensible strings and frets for the whole passage
(it keeps your hand in one position instead of jumping around), and supports alternate tunings.

## Setup (Windows)

1. Install Python 3.10+ from [python.org](https://www.python.org/downloads/). Keep the default "tcl/tk" option ticked.
2. Double-click **`install.bat`**. It makes a local `.venv` and installs everything.
3. Double-click **`FretScribe.bat`**.

## Using it

1. **Input**: pick your USB interface (FretScribe preselects anything that looks like one). Press ↻ if you plugged it in after opening.
2. **Channel**: the input your guitar cable is in (Input 1 / Input 2 on the interface).
3. Hit **● Record** and play. The big label is a live tuner, so tune up first. The bar is your input level. Keep peaks below the end.
4. Hit **■ Stop**. The take is saved as WAV and transcribed, and the tab appears in the window.
5. **Show files** opens the output folder (default `Documents\FretScribe`).

You can also **Open audio file…** to transcribe something you recorded before.

| Setting | What it does |
|---|---|
| Mode | `poly` (default): chords and notes, using Spotify's Basic Pitch model. `mono`: single-note lead lines only, lighter and faster. |
| BPM | Sets where barlines go. Leave it blank to auto-detect. Typing your real tempo gives much cleaner tab. |
| Tuning | standard, drop-d, half-step-down, d-standard, open-g, dadgad |
| Sensitivity | Higher catches quieter notes, lower ignores ghost notes and fret noise |

**Tips for clean results:** use a clean or lightly driven tone (heavy distortion adds false notes), turn the input gain up
without clipping, and start playing on the downbeat, because the first note you play becomes beat 1.

## Command line

```bat
.venv\Scripts\activate
python -m fretscribe devices                      :: find your interface's index
python -m fretscribe record -d 12 -c 1 --bpm 90   :: press Enter to stop
python -m fretscribe transcribe take.wav --mode mono --tuning drop-d
```

## Development

```bat
pip install -r requirements-dev.txt
python -m pytest tests
```

The tests synthesize plucked-string audio and use a fake audio device, so they run without a guitar.

```
fretscribe/
  audio.py       device listing, recording, live tuner
  transcribe.py  audio -> notes (Basic Pitch / pYIN)
  tab.py         quantize to 16ths, choose string + fret (Viterbi over hand position)
  export.py      ASCII tab, MusicXML, MIDI
  pipeline.py    one call from audio to files
  cli.py, gui.py
```

## Limits

- Barlines assume one steady tempo. Rubato or tempo changes will drift.
- Shortest note value is a 16th. Triplets and tuplets get rounded to the grid.
- Bends, slides, hammer-ons and vibrato aren't notated yet. They come out as plain notes.
