"""Desktop app: pick your USB input, hit Record, play, hit Stop, get tab."""
import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import numpy as np

from . import audio
from .pipeline import process
from .tab import TUNINGS

DEFAULT_OUT = Path.home() / "Documents" / "FretScribe"


def find_musescore():
    """Path to a MuseScore executable, or None."""
    for name in ("MuseScore4", "mscore4portable", "musescore4", "MuseScore3", "mscore", "musescore"):
        if shutil.which(name):
            return shutil.which(name)
    for root in filter(None, (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"))):
        for ver in ("4", "3"):
            exe = Path(root) / f"MuseScore {ver}" / "bin" / f"MuseScore{ver}.exe"
            if exe.is_file():
                return str(exe)
    return None


def open_path(path):
    """Open a file or folder with the system's default app."""
    if hasattr(os, "startfile"):
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


class App:
    def __init__(self, root):
        self.root = root
        root.title("FretScribe")
        root.geometry("980x640")
        root.minsize(760, 480)
        try:
            self._icon = tk.PhotoImage(file=Path(__file__).parent / "assets" / "icon.png")
            root.iconphoto(True, self._icon)
        except tk.TclError:
            pass  # cosmetic; old Tk builds without PNG support
        self.recorder = None
        self.level = 0.0
        self.pitch = None
        self.out_dir = DEFAULT_OUT
        self.last_take = None  # (signal, samplerate, out_base, beat_one) for Re-transcribe
        self.last_xml = None
        self._results = queue.Queue()  # worker thread -> UI thread (Tk isn't thread-safe)

        top = ttk.Frame(root, padding=8)
        top.pack(fill="x")

        ttk.Label(top, text="Input").grid(row=0, column=0, sticky="w")
        self.device_var = tk.StringVar()
        self.device_box = ttk.Combobox(top, textvariable=self.device_var, state="readonly", width=46)
        self.device_box.grid(row=0, column=1, columnspan=3, sticky="we", padx=4)
        ttk.Button(top, text="↻", width=3, command=self.refresh_devices).grid(row=0, column=4)

        ttk.Label(top, text="Channel").grid(row=0, column=5, padx=(12, 0))
        self.channel_var = tk.IntVar(value=1)
        ttk.Spinbox(top, from_=1, to=32, width=4, textvariable=self.channel_var).grid(row=0, column=6)

        ttk.Label(top, text="Tuning").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.tuning_var = tk.StringVar(value="standard")
        ttk.Combobox(top, textvariable=self.tuning_var, values=list(TUNINGS), state="readonly", width=14).grid(row=1, column=1, sticky="w", padx=4, pady=(6, 0))

        ttk.Label(top, text="Mode").grid(row=1, column=2, sticky="e", pady=(6, 0))
        self.mode_var = tk.StringVar(value="poly")
        ttk.Combobox(top, textvariable=self.mode_var, values=["poly", "mono"], state="readonly", width=6).grid(row=1, column=3, sticky="w", padx=4, pady=(6, 0))

        ttk.Label(top, text="BPM (blank = auto)").grid(row=1, column=5, padx=(12, 0), pady=(6, 0))
        self.bpm_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.bpm_var, width=6).grid(row=1, column=6, pady=(6, 0))

        ttk.Label(top, text="Sensitivity").grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.sens_var = tk.DoubleVar(value=0.5)
        ttk.Scale(top, from_=0, to=1, variable=self.sens_var).grid(row=2, column=1, sticky="we", padx=4, pady=(6, 0))
        self.click_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Metronome", variable=self.click_var).grid(row=2, column=2, columnspan=2, sticky="w", padx=4, pady=(6, 0))
        self.countin_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="1-bar count-in", variable=self.countin_var).grid(row=2, column=5, columnspan=2, sticky="w", padx=(12, 0), pady=(6, 0))
        top.columnconfigure(1, weight=1)

        bar = ttk.Frame(root, padding=(8, 0))
        bar.pack(fill="x")
        self.rec_btn = ttk.Button(bar, text="● Record", command=self.toggle_record)
        self.rec_btn.pack(side="left")
        ttk.Button(bar, text="Open audio file…", command=self.open_file).pack(side="left", padx=6)
        ttk.Button(bar, text="Output folder…", command=self.pick_out).pack(side="left")
        ttk.Button(bar, text="Show files", command=self.show_files).pack(side="left", padx=6)

        self.note_lbl = ttk.Label(bar, text="—", font=("Segoe UI", 20, "bold"), width=10, anchor="center")
        self.note_lbl.pack(side="right")
        self.meter = ttk.Progressbar(bar, length=160, maximum=1.0)
        self.meter.pack(side="right", padx=8)

        tools = ttk.Frame(root, padding=(8, 6, 8, 0))
        tools.pack(fill="x")
        self.retx_btn = ttk.Button(tools, text="⟳ Re-transcribe", command=self.retranscribe, state="disabled")
        self.retx_btn.pack(side="left")
        ttk.Label(tools, text="Change BPM, tuning, mode or sensitivity, then redo the last take", foreground="gray").pack(side="left", padx=8)
        self.clear_btn = ttk.Button(tools, text="Clear", command=self.clear, state="disabled")
        self.clear_btn.pack(side="right")
        self.muse_btn = ttk.Button(tools, text="Open in MuseScore", command=self.open_musescore, state="disabled")
        self.muse_btn.pack(side="right", padx=6)
        self.copy_btn = ttk.Button(tools, text="Copy tab", command=self.copy_tab, state="disabled")
        self.copy_btn.pack(side="right")

        self.text = tk.Text(root, font=("Consolas", 11), wrap="none", height=20)
        self.text.pack(fill="both", expand=True, padx=8, pady=8)
        self.status = ttk.Label(root, text=f"Output: {self.out_dir}", padding=(8, 0, 8, 6))
        self.status.pack(fill="x")

        self.refresh_devices()
        self._tick()

    # ---- devices / settings
    def refresh_devices(self):
        try:
            self.devices = audio.list_input_devices()
        except OSError as e:
            self.devices = []
            self.set_status(f"Audio unavailable: {e}")
        labels = [f"[{i}] {name}  ({ch} in, {api})" for i, name, ch, api in self.devices]
        self.device_box["values"] = labels
        # USB interfaces usually beat the built-in mic; preselect one if found
        pick = next((k for k, d in enumerate(self.devices) if any(w in d[1].lower() for w in ("usb", "guitar", "focusrite", "scarlett", "line 6", "irig", "audio interface"))), 0)
        if labels:
            self.device_box.current(pick)

    def _device_index(self):
        if not self.devices:
            raise ValueError("No input devices found. Plug in your guitar interface and press ↻.")
        return self.devices[self.device_box.current()][0]

    def _opts(self):
        bpm_txt = self.bpm_var.get().strip()
        bpm = None
        if bpm_txt:
            try:
                bpm = float(bpm_txt)
            except ValueError:
                raise ValueError("BPM must be a number")
            if not 20 <= bpm <= 400:
                raise ValueError("BPM must be between 20 and 400")
        if self.click_var.get() and bpm is None:
            raise ValueError("Type a BPM to use the metronome.")
        return dict(mode=self.mode_var.get(), bpm=bpm, tuning=self.tuning_var.get(),
                    sensitivity=float(self.sens_var.get()))

    def pick_out(self):
        d = filedialog.askdirectory(initialdir=self.out_dir)
        if d:
            self.out_dir = Path(d)
            self.set_status(f"Output: {self.out_dir}")

    def show_files(self):
        self.out_dir.mkdir(parents=True, exist_ok=True)
        open_path(self.out_dir)

    # ---- recording
    def toggle_record(self):
        try:
            if self.recorder is None:
                opts = self._opts()
                met = None
                if self.click_var.get():
                    met = audio.Metronome(opts["bpm"], 4, count_in=self.countin_var.get())
                self.recorder = audio.Recorder(self._device_index(), int(self.channel_var.get()),
                                               on_block=self._on_block, metronome=met)
                self.recorder.start()
                self.rec_btn.config(text="■ Stop")
                self.set_status("Count-in… start on beat 1 of the next bar." if met and met.count_in_beats else "Recording… play now.")
            else:
                rec, self.recorder = self.recorder, None
                signal = rec.stop()
                self.rec_btn.config(text="● Record")
                self.level, self.pitch = 0.0, None
                if signal.size < rec.samplerate // 2:
                    self.set_status("Take too short, nothing saved.")
                    return
                base = self.out_dir / datetime.now().strftime("take_%Y%m%d_%H%M%S")
                base.parent.mkdir(parents=True, exist_ok=True)
                audio.save_wav(base.with_suffix(".wav"), signal, rec.samplerate)
                self._transcribe_async(signal, rec.samplerate, base, rec.beat_one)
        except (ValueError, OSError) as e:
            self.recorder = None
            self.rec_btn.config(text="● Record")
            messagebox.showerror("FretScribe", str(e))

    def _on_block(self, block):  # audio thread
        self.level = float(min(1.0, np.abs(block).max()))
        self.pitch = audio.live_pitch(block, self.recorder.samplerate if self.recorder else audio.SAMPLE_RATE)

    def _tick(self):
        self.meter["value"] = self.level
        p = self.pitch
        self.note_lbl.config(text=f"{p[0]} {p[1]:+d}¢" if p else "—")
        while not self._results.empty():
            self._show(*self._results.get())
        self.root.after(80, self._tick)

    # ---- transcription
    def open_file(self):
        path = filedialog.askopenfilename(filetypes=[("Audio", "*.wav *.flac *.ogg *.aiff"), ("All files", "*.*")])
        if not path:
            return
        try:
            signal, sr = audio.load_audio(path)
        except Exception as e:  # soundfile raises its own error types for unreadable files
            messagebox.showerror("FretScribe", f"Couldn't read that file: {e}")
            return
        self._transcribe_async(signal, sr, self.out_dir / Path(path).stem)

    def retranscribe(self):
        if self.last_take:
            self._transcribe_async(*self.last_take)

    def _transcribe_async(self, signal, sr, base, beat_one=None):
        try:
            opts = self._opts()
        except ValueError as e:
            messagebox.showerror("FretScribe", str(e))
            return
        self.last_take = (signal, sr, base, beat_one)
        self.set_status("Transcribing…")
        for b in (self.rec_btn, self.retx_btn):
            b.state(["disabled"])

        def work():
            try:
                written, tab, bpm, n = process(signal, sr, base, beat_one=beat_one, **opts)
                msg = f"{n} notes at {bpm:.0f} BPM → " + ", ".join(p.name for p in written)
                xml = next((p for p in written if p.suffix == ".musicxml"), None)
                self._results.put((tab, msg, xml))
            except Exception as e:  # surface anything to the user instead of a silent dead thread
                self._results.put(("", f"Transcription failed: {e}", None))

        threading.Thread(target=work, daemon=True).start()

    def _show(self, tab, msg, xml):
        for b in (self.rec_btn, self.retx_btn):
            b.state(["!disabled"])
        if tab:
            self.text.delete("1.0", "end")
            self.text.insert("1.0", tab)
            self.last_xml = xml
            for b in (self.copy_btn, self.clear_btn):
                b.state(["!disabled"])
            self.muse_btn.state(["!disabled"] if xml else ["disabled"])
        self.set_status(msg)

    # ---- output tools
    def copy_tab(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.text.get("1.0", "end-1c"))
        self.set_status("Tab copied to clipboard.")

    def open_musescore(self):
        if not (self.last_xml and self.last_xml.is_file()):
            messagebox.showerror("FretScribe", "No MusicXML file for this take.")
            return
        exe = find_musescore()
        try:
            if exe:
                subprocess.Popen([exe, str(self.last_xml)])
            else:  # whatever is set to open .musicxml files
                open_path(self.last_xml)
        except OSError:
            messagebox.showerror("FretScribe", "Couldn't find MuseScore. Get it free at musescore.org, "
                                 f"then open:\n{self.last_xml}")

    def clear(self):
        """Clears the view only; your saved files and Re-transcribe are kept."""
        self.text.delete("1.0", "end")
        self.last_xml = None
        for b in (self.copy_btn, self.clear_btn, self.muse_btn):
            b.state(["disabled"])
        self.set_status(f"Output: {self.out_dir}")

    def set_status(self, msg):
        self.status.config(text=msg)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()
