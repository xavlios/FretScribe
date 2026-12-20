"""Recorder + CLI against a fake sounddevice (no hardware or PortAudio needed)."""
import sys
import types

import numpy as np

from tests.test_pipeline import MELODY, song


def install_fake_sd(monkeypatch, signal, channels=2, rate=48000):
    sd = types.ModuleType("sounddevice")
    dev = {"name": "USB Guitar Interface", "max_input_channels": channels, "hostapi": 0, "default_samplerate": rate}
    sd.query_devices = lambda device=None, kind=None: dev if kind else [dev]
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
                self.cb(blk, len(blk), None, None)

        def stop(self): pass
        def close(self): pass

    sd.InputStream = InputStream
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
