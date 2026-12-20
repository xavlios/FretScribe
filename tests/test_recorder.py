"""Recorder + CLI against a fake sounddevice (no hardware or PortAudio needed)."""
import sys
import types

import numpy as np

from tests.test_pipeline import MELODY, song


def install_fake_sd(monkeypatch, signal, channels=2, rate=48000, adc0=10.0, dac0=10.05, out_rate=44100):
    """adc0/dac0: host timestamps of the first input sample / first click sample (0 = driver doesn't report)."""
    sd = types.ModuleType("sounddevice")
    dev = {"name": "USB Guitar Interface", "max_input_channels": channels, "hostapi": 0, "default_samplerate": rate}
    out = {"name": "Speakers", "max_output_channels": 2, "default_samplerate": out_rate}
    sd.query_devices = lambda device=None, kind=None: (out if kind == "output" else dev) if kind else [dev]
    sd.played = []
    sd.query_hostapis = lambda: [{"name": "WASAPI"}]

    class InputStream:
        def __init__(self, channels, samplerate, callback, **kw):
            assert samplerate == rate
            self.channels, self.cb = channels, callback

        def start(self):  # deliver the whole take, guitar on the last channel, noise elsewhere
            for i in range(0, len(signal), 2048):
                blk = np.zeros((len(signal[i:i + 2048]), self.channels), np.float32)
                blk[:, -1] = signal[i:i + 2048]
                blk[:, :-1] = 0.3
                self.cb(blk, len(blk), types.SimpleNamespace(inputBufferAdcTime=adc0 + i / rate), None)

        latency = 0.01
        def stop(self): pass
        def close(self): pass

    class OutputStream:
        latency = 0.03

        def __init__(self, samplerate, channels, callback, **kw):
            self.rate, self.channels, self.cb = samplerate, channels, callback

        def start(self):  # 4 seconds of click
            for i in range(0, 4 * self.rate, 1024):
                buf = np.zeros((1024, self.channels), np.float32)
                self.cb(buf, 1024, types.SimpleNamespace(outputBufferDacTime=dac0 + i / self.rate), None)
                sd.played.append(buf[:, 0].copy())

        def stop(self): pass
        def close(self): pass

    sd.InputStream, sd.OutputStream = InputStream, OutputStream
    monkeypatch.setitem(sys.modules, "sounddevice", sd)


def test_recorder_picks_channel_and_rate(monkeypatch):
    sig = song(MELODY)
    install_fake_sd(monkeypatch, sig)
    from fretscribe.audio import Recorder
    r = Recorder(0, channel=2)
    r.start()
    out = r.stop()
    assert r.samplerate == 48000
    assert np.allclose(out, sig)


def test_bad_channel_rejected(monkeypatch):
    install_fake_sd(monkeypatch, np.zeros(10, np.float32))
    from fretscribe.audio import Recorder
    import pytest
    with pytest.raises(ValueError):
        Recorder(0, channel=3)


def test_cli_record_end_to_end(monkeypatch, tmp_path, capsys):
    install_fake_sd(monkeypatch, song(MELODY), rate=44100)
    monkeypatch.setattr("builtins.input", lambda *_: "")
    from fretscribe.cli import main
    assert main(["record", "-d", "0", "-c", "2", "--bpm", "100", "-o", str(tmp_path / "take")]) == 0
    for ext in (".wav", ".txt", ".musicxml", ".mid"):
        assert (tmp_path / f"take{ext}").exists(), ext
    assert main(["transcribe", str(tmp_path / "take.wav"), "--mode", "mono", "--tuning", "drop-d"]) == 0
    assert main(["transcribe", str(tmp_path / "missing.wav")]) == 1
    assert main(["record", "-c", "9"]) == 1


def test_metronome_clicks_on_beats():
    from fretscribe.audio import Metronome
    sr, spb = 8000, 4000  # 120 BPM

    def hits(m):
        out = np.concatenate([m.render(p, 256) for p in range(0, 8 * spb, 256)])
        return out, sorted({round(i / spb) * spb for i in np.flatnonzero(np.abs(out) > 0.05)})

    m = Metronome(120, 4, count_in=True, keep_clicking=False)
    m.prepare(sr)
    out, h = hits(m)
    assert h == [0, spb, 2 * spb, 3 * spb], h  # count-in bar only
    assert np.abs(out[:200]).max() > np.abs(out[spb:spb + 200]).max()  # beat 1 accented
    m.keep_clicking = True
    assert hits(m)[1] == list(range(0, 8 * spb, spb))


def test_recorder_beat_one_from_timestamps(monkeypatch):
    install_fake_sd(monkeypatch, song(MELODY), adc0=10.0, dac0=10.05)
    from fretscribe.audio import Metronome, Recorder
    r = Recorder(0, 2, metronome=Metronome(100, 4))
    r.start()
    r.stop()
    assert abs(r.beat_one - (0.05 + 4 * 0.6)) < 1e-9
    assert any(abs(b).max() > 0.1 for b in __import__("sys").modules["sounddevice"].played)


def test_recorder_beat_one_fallback_latency(monkeypatch):
    install_fake_sd(monkeypatch, song(MELODY), adc0=0, dac0=0)
    from fretscribe.audio import Metronome, Recorder
    r = Recorder(0, 2, metronome=Metronome(100, 4, count_in=False))
    r.start()
    r.stop()
    assert abs(r.beat_one - 0.03) < 1e-9  # output latency only


def test_cli_click_requires_bpm(monkeypatch):
    install_fake_sd(monkeypatch, song(MELODY))
    from fretscribe.cli import main
    assert main(["record", "--click"]) == 1


def test_portaudio_error_becomes_oserror(monkeypatch):
    install_fake_sd(monkeypatch, song(MELODY))
    sd = sys.modules["sounddevice"]

    class PortAudioError(Exception):
        pass

    def boom(**kw):
        raise PortAudioError("Invalid sample rate")
    sd.OutputStream = boom
    from fretscribe.audio import Metronome, Recorder
    import pytest
    with pytest.raises(OSError, match="Invalid sample rate"):
        Recorder(0, 2, metronome=Metronome(100))
