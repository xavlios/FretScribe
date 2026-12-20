<img src="fretscribe/assets/icon.png" width="96" align="right" alt="">

# FretScribe

Plug your guitar in over USB, play, and FretScribe writes down what you played:

- **Guitar tab** (`.txt`), readable anywhere
- **MusicXML** (`.musicxml`) with a real TAB staff. Opens in MuseScore, Guitar Pro, TuxGuitar, Sibelius and Finale
- **MIDI** (`.mid`), unquantized, so it keeps your timing, for your DAW

It handles single-note lines **and chords**, picks sensible strings and frets for the whole passage
(it keeps your hand in one position instead of jumping around), and supports alternate tunings.

## Download

Grab the latest build from [Releases](../../releases). No Python needed.

- **Windows:** `FretScribe-<version>-windows-x64.exe`. The exe isn't code-signed, so SmartScreen may warn you. Click *More info → Run anyway*.
- **Linux:** `FretScribe-<version>-linux-x64.run`. Make it executable, then run it:
  ```sh
  chmod +x FretScribe-*-linux-x64.run && ./FretScribe-*-linux-x64.run
  ```
  With no arguments it opens the GUI. The CLI commands below work too (`./FretScribe-….run devices`).

The first launch takes a few seconds while it unpacks.

## Run from source (Windows)

1. Install Python 3.10+ from [python.org](https://www.python.org/downloads/). Keep the default "tcl/tk" option ticked.
2. Double-click **`install.bat`**. It makes a local `.venv` and installs everything.
3. Double-click **`FretScribe.bat`**.

## Using it

1. **Input**: pick your USB interface (FretScribe preselects anything that looks like one). Press ↻ if you plugged it in after opening.
2. **Channel**: the input your guitar cable is in (Input 1 / Input 2 on the interface).
3. *Optional:* type your BPM and tick **Metronome**. You get a click on every beat, and with **1-bar count-in**
   a bar of clicks before you start. Barlines then line up with the click exactly, even if you start on an off-beat or after a rest.
   The click plays through your default audio output, so set it to your interface's headphones if that's where you listen.
4. Hit **● Record** and play. The big label is a live tuner, so tune up first. The bar is your input level. Keep peaks below the end.
5. Hit **■ Stop**. The take is saved as WAV and transcribed, and the tab appears in the window.
6. **Show files** opens the output folder (default `Documents\FretScribe`).

Under the controls:

- **⟳ Re-transcribe**: wrong BPM, tuning or too many ghost notes? Change the setting and redo the last take without playing it again.
- **Copy tab**: puts the tab on your clipboard, ready to paste into Discord, a forum or a text file.
- **Open in MuseScore**: opens the take's MusicXML in MuseScore 4 or 3 (or whatever app opens `.musicxml` files).
- **Clear**: empties the tab view. Your saved files and Re-transcribe aren't affected.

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
python -m fretscribe record -d 12 --bpm 90 --click :: with metronome + 1-bar count-in
python -m fretscribe transcribe take.wav --mode mono --tuning drop-d
```

## Releasing

Publish a GitHub release and `.github/workflows/release.yml` runs the tests, builds both binaries
with PyInstaller (`fretscribe.spec`) and attaches them to the release. To try a build without
releasing, open **Actions → Build release binaries → Run workflow**. The binaries show up as
workflow artifacts.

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

- Opening an old recording with *Open audio file…* uses the first note as beat 1 (the metronome timing isn't stored in the WAV).
- Barlines assume one steady tempo. Rubato or tempo changes will drift.
- Shortest note value is a 16th. Triplets and tuplets get rounded to the grid.
- Bends, slides, hammer-ons and vibrato aren't notated yet. They come out as plain notes.
