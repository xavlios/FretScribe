"""Desktop app: pick your USB input, hit Record, play, hit Stop, get tab."""
import os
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
        return dict(mode=self.mode_var.get(), bpm=bpm, tuning=self.tuning_var.get(),
                    sensitivity=float(self.sens_var.get()))

    def pick_out(self):
        d = filedialog.askdirectory(initialdir=self.out_dir)
        if d:
            self.out_dir = Path(d)
            self.set_status(f"Output: {self.out_dir}")

    def show_files(self):
        self.out_dir.mkdir(parents=True, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(self.out_dir)
        else:
            messagebox.showinfo("FretScribe", str(self.out_dir))

    # ---- recording
    def toggle_record(self):
        try:
            if self.recorder is None:
                self.recorder = audio.Recorder(self._device_index(), int(self.channel_var.get()), on_block=self._on_block)
                self.recorder.start()
                self.rec_btn.config(text="■ Stop")
                self.set_status("Recording… play now.")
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
                self._transcribe_async(signal, rec.samplerate, base)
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

    def _transcribe_async(self, signal, sr, base):
        try:
            opts = self._opts()
        except ValueError as e:
            messagebox.showerror("FretScribe", str(e))
            return
        self.set_status("Transcribing…")
        self.rec_btn.state(["disabled"])

        def work():
            try:
                written, tab, bpm, n = process(signal, sr, base, **opts)
                msg = f"{n} notes at {bpm:.0f} BPM → " + ", ".join(p.name for p in written)
                self.root.after(0, self._show, tab, msg)
            except Exception as e:  # surface anything to the user instead of a silent dead thread
                self.root.after(0, self._show, "", f"Transcription failed: {e}")

        threading.Thread(target=work, daemon=True).start()

    def _show(self, tab, msg):
        self.rec_btn.state(["!disabled"])
        if tab:
            self.text.delete("1.0", "end")
            self.text.insert("1.0", tab)
        self.set_status(msg)

    def set_status(self, msg):
        self.status.config(text=msg)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()
