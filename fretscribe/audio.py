"""Audio input: list USB/interface devices, record a take, and a light live pitch read for the tuner."""
import queue
import threading

import numpy as np
import soundfile as sf

SAMPLE_RATE = 44100


def _sd():
    # Imported lazily so transcription/export work on machines without PortAudio.
    import sounddevice
    return sounddevice


class _AudioErrors:
    """Re-raise PortAudio errors as OSError, so callers can show them instead of crashing."""

    def __enter__(self):
        return self

    def __exit__(self, typ, exc, tb):
        if typ is not None and typ.__name__ == "PortAudioError":
            raise OSError(f"Audio device error: {exc}") from exc


def list_input_devices():
    """[(index, name, max_input_channels, hostapi_name)] for every device that can record."""
    sd = _sd()
    apis = sd.query_hostapis()
    return [
        (i, d["name"], d["max_input_channels"], apis[d["hostapi"]]["name"])
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0
    ]


class Metronome:
    """Click track: an optional count-in bar, then (optionally) a click on every beat."""

    def __init__(self, bpm, beats_per_measure=4, count_in=True, keep_clicking=True):
        if not 20 <= bpm <= 400:
            raise ValueError("BPM must be between 20 and 400")
        self.bpm, self.beats = float(bpm), int(beats_per_measure)
        self.count_in_beats = self.beats if count_in else 0
        self.keep_clicking = keep_clicking
        self.samplerate = None

    @property
    def count_in_seconds(self):
        return self.count_in_beats * 60.0 / self.bpm

    def prepare(self, samplerate):
        self.samplerate = samplerate
        self.spb = samplerate * 60.0 / self.bpm
        t = np.arange(int(0.03 * samplerate)) / samplerate
        env = np.exp(-t * 120)
        self._accent = (0.8 * np.sin(2 * np.pi * 1500 * t) * env).astype(np.float32)
        self._beat = (0.5 * np.sin(2 * np.pi * 1000 * t) * env).astype(np.float32)

    def render(self, pos, frames):
        """Click samples for output frames [pos, pos + frames)."""
        out = np.zeros(frames, np.float32)
        clip = len(self._beat)
        last = self.count_in_beats - 1 if not self.keep_clicking else None
        k = max(0, int((pos - clip) // self.spb))
        while True:
            start = int(round(k * self.spb))
            if start >= pos + frames or (last is not None and k > last):
                break
            snd = self._accent if k % self.beats == 0 else self._beat
            a, b = max(start, pos), min(start + clip, pos + frames)
            if a < b:
                out[a - pos:b - pos] += snd[a - start:b - start]
            k += 1
        return out


class Recorder:
    """Records one channel of an input device into memory, optionally with a metronome.

    channel is 1-based, matching how interfaces label inputs (Input 1 / Input 2).
    on_block(mono_block) is called from the audio thread for live displays; keep it quick.
    The click plays on the system default output (your interface's headphones if that's the default).
    After stop(), beat_one is where beat 1 falls in the recording, in seconds (None without a metronome).
    """

    def __init__(self, device=None, channel=1, samplerate=None, on_block=None, metronome=None):
        with _AudioErrors():
            self._open(device, channel, samplerate, on_block, metronome)

    def _open(self, device, channel, samplerate, on_block, metronome):
        sd = _sd()
        info = sd.query_devices(device, "input")
        # Use the interface's own rate: many USB interfaces run at 48 kHz and reject anything else.
        samplerate = int(samplerate or info["default_samplerate"])
        if not 1 <= channel <= info["max_input_channels"]:
            raise ValueError(f"Channel {channel} not available; device has {info['max_input_channels']} input(s).")
        self.device, self.channel, self.samplerate = device, channel, samplerate
        self.on_block = on_block
        self.metronome = metronome
        self.beat_one = None
        self._q = queue.Queue()
        self._chunks = []
        self._adc0 = self._dac0 = None
        self._stream = sd.InputStream(
            device=device, channels=channel, samplerate=samplerate,
            dtype="float32", blocksize=2048, callback=self._callback,
        )
        self._out = None
        if metronome:
            # Separate stream at the output's own rate; the two are lined up afterwards by timestamps.
            out_info = sd.query_devices(None, "output")
            metronome.prepare(int(out_info["default_samplerate"]))
            self._out_pos = 0
            self._out = sd.OutputStream(
                samplerate=metronome.samplerate, channels=min(2, out_info["max_output_channels"]),
                dtype="float32", callback=self._out_callback,
            )
        self._drain = None
        self.running = False

    def _callback(self, indata, frames, time, status):
        if self._adc0 is None:
            self._adc0 = time.inputBufferAdcTime
        self._q.put(indata[:, self.channel - 1].copy())

    def _out_callback(self, outdata, frames, time, status):
        if self._dac0 is None:
            self._dac0 = time.outputBufferDacTime
        outdata[:] = self.metronome.render(self._out_pos, frames)[:, None]
        self._out_pos += frames

    def _drain_loop(self):
        while self.running or not self._q.empty():
            try:
                block = self._q.get(timeout=0.1)
            except queue.Empty:
                continue
            self._chunks.append(block)
            if self.on_block:
                self.on_block(block)

    def start(self):
        self._chunks.clear()
        self.running = True
        self._drain = threading.Thread(target=self._drain_loop, daemon=True)
        self._drain.start()
        with _AudioErrors():
            try:
                self._stream.start()
                if self._out:
                    self._out.start()
            except Exception:
                self.stop()  # don't leave the input running if the click output failed
                raise

    def stop(self):
        """Stop and return the recorded mono float32 signal."""
        for s in (self._stream, self._out):
            if s:
                try:
                    s.stop()
                    s.close()
                except Exception:
                    pass  # already stopped/closed by a failed start
        self.running = False
        self._drain.join()
        if self.metronome:
            if self._adc0 and self._dac0:  # both host timestamps known: exact alignment
                offset = self._dac0 - self._adc0
            else:  # some drivers report 0; the click reaches your ears one output latency after start
                offset = self._out.latency
            self.beat_one = max(0.0, offset + self.metronome.count_in_seconds)
        return np.concatenate(self._chunks) if self._chunks else np.zeros(0, np.float32)


def save_wav(path, signal, samplerate=SAMPLE_RATE):
    sf.write(path, signal, samplerate, subtype="PCM_24")


def load_audio(path):
    """Load any soundfile-readable file as mono float32."""
    y, sr = sf.read(path, dtype="float32", always_2d=True)
    return y.mean(axis=1), sr


NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def midi_name(m):
    return f"{NOTE_NAMES[m % 12]}{m // 12 - 1}"


def live_pitch(block, samplerate=SAMPLE_RATE, gate=0.01):
    """samplerate must match the stream's rate."""
    # (note_name, cents_off, hz) for a short block, or None if too quiet / unpitched.
    if len(block) < 2048 or np.sqrt(np.mean(block ** 2)) < gate:
        return None
    import librosa
    f0 = np.median(librosa.yin(block[-2048:], fmin=70, fmax=1400, sr=samplerate, frame_length=2048))
    if not np.isfinite(f0) or f0 <= 0:
        return None
    midi_f = 69 + 12 * np.log2(f0 / 440.0)
    m = int(round(midi_f))
    return midi_name(m), round((midi_f - m) * 100), float(f0)
