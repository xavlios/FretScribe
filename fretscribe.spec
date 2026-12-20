# PyInstaller build for release binaries:  pyinstaller fretscribe.spec
# PortAudio (sounddevice) is picked up by PyInstaller's own hook: bundled from the wheel on
# Windows, and from the system libportaudio2 on the Linux build machine.
import sys
from PyInstaller.utils.hooks import collect_all

datas, binaries, hidden = [("fretscribe/assets/icon.png", "fretscribe/assets")], [], ["pkg_resources", "sklearn.utils._typedefs"]
for pkg in ("basic_pitch", "onnxruntime", "librosa", "resampy"):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h
# basic_pitch also ships TF/CoreML/TFLite copies of its model; only the ONNX one is used
datas = [x for x in datas if "saved_models" not in x[0] or x[0].endswith(".onnx")]

a = Analysis(
    ["run_fretscribe.py"], datas=datas, binaries=binaries, hiddenimports=hidden,
    excludes=["tensorflow", "coremltools", "tflite_runtime", "matplotlib", "IPython", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, name="FretScribe",
    console=sys.platform != "win32",  # Windows: plain GUI app, no console window
    upx=False,
    icon="fretscribe/assets/icon.ico",  # Windows exe icon (ignored on Linux)
)
