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


def list_input_devices():
    """[(index, name, max_input_channels, hostapi_name)] for every device that can record."""
    sd = _sd()
    apis = sd.query_hostapis()
    return [
        (i, d["name"], d["max_input_channels"], apis[d["hostapi"]]["name"])
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0
    ]


class Recorder:
    """Records one channel of an input device into memory.

    channel is 1-based, matching how interfaces label inputs (Input 1 / Input 2).
    on_block(mono_block) is called from the audio thread for live displays; keep it quick.
    """

    def __init__(self, device=None, channel=1, samplerate=None, on_block=None):
        sd = _sd()
        info = sd.query_devices(device, "input")
        # Use the interface's own rate: many USB interfaces run at 48 kHz and reject anything else.
        samplerate = int(samplerate or info["default_samplerate"])
        if not 1 <= channel <= info["max_input_channels"]:
            raise ValueError(f"Channel {channel} not available; device has {info['max_input_channels']} input(s).")
        self.device, self.channel, self.samplerate = device, channel, samplerate
        self.on_block = on_block
        self._q = queue.Queue()
        self._chunks = []
        self._stream = sd.InputStream(
            device=device, channels=channel, samplerate=samplerate,
            dtype="float32", blocksize=2048, callback=self._callback,
        )
        self._drain = None
        self.running = False

    def _callback(self, indata, frames, time, status):
        self._q.put(indata[:, self.channel - 1].copy())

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
        self._stream.start()

    def stop(self):
        """Stop and return the recorded mono float32 signal."""
        self._stream.stop()
        self._stream.close()
        self.running = False
        self._drain.join()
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
