# PyInstaller spec: one shared folder with a windowed app and a console worker.
# Windows: dist/AIVideoStudio/*.exe. macOS: dist/AIVideoStudio.app with both executables in Contents/MacOS.
import importlib.util
import os
import shutil
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))

binaries = []
# macOS: PySide6 ships its own (older) libavcodec etc.; PyInstaller would merge them by name with Homebrew's and break
# ffmpeg, so build_macos.sh copies ffmpeg/ffprobe with a private lib folder after this step.
for tool in (() if sys.platform == "darwin" else ("ffmpeg", "ffprobe")):
    found = shutil.which(tool)
    if not found:
        raise SystemExit(f"{tool} not found in PATH; it must be bundled.")
    binaries.append((os.path.realpath(found), "bin"))

datas = [*collect_data_files("certifi"), *collect_data_files("rapidocr"), *collect_data_files("demucs"), *collect_data_files("pypinyin"),
         *collect_data_files("faster_whisper")]
for name in ("yt-dlp", "PySide6", "faster-whisper", "ctranslate2", "openai", "google-genai", "keyring", "demucs"):
    datas += copy_metadata(name)

own = [m for p in ("app", "core", "providers", "storage", "utils", "workers") for m in collect_submodules(p)]
MACOS = sys.platform == "darwin"
KEYRING_BACKEND = "keyring.backends.Windows" if os.name == "nt" else "keyring.backends.macOS" if MACOS else "keyring.backends.SecretService"
hidden = [*own, "scripts.check_provider", "scripts.recover_translation", KEYRING_BACKEND,
          *collect_submodules("demucs", filter=lambda n: ".grids" not in n),
          *collect_submodules("rapidocr"), "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets"]
excludes = ["pytest", "tkinter", "matplotlib", "IPython", "tensorboard", "PySide6.QtQuick3D", "PySide6.Qt3DCore", "gradio"]
if importlib.util.find_spec("vieneu"):
    # Local VieNeu TTS. Only the v3 Turbo engines are bundled, not vieneu's web demo (gradio) or legacy engines.
    # The ONNX engine runs on the CPU without torch; the PyTorch engine is only for NVIDIA GPUs, so macOS skips it.
    datas += [*collect_data_files("vieneu"), *collect_data_files("sea_g2p"), *copy_metadata("vieneu")]
    hidden += ["vieneu", "vieneu.factory", "vieneu.v3turbo", "vieneu._v3_turbo_engine.onnx_runtime_lite",
               "vieneu._v3_turbo_engine.rep_history", *collect_submodules("vieneu_utils"), "sea_g2p", "tokenizers",
               "onnxruntime", "soundfile", "soxr", *([] if MACOS else ["vieneu._v3_turbo_engine"])]

common = dict(pathex=[str(ROOT)], binaries=binaries, datas=datas, hiddenimports=hidden, excludes=excludes,
              runtime_hooks=[str(ROOT / "packaging" / "rthook_tools.py")], noarchive=False)
gui = Analysis([str(ROOT / "packaging" / "gui_entry.py")], **common)
worker = Analysis([str(ROOT / "packaging" / "worker_entry.py")], **common)

gui_exe = EXE(PYZ(gui.pure), gui.scripts, [], exclude_binaries=True, name="AIVideoStudio", console=False, upx=False)
worker_exe = EXE(PYZ(worker.pure), worker.scripts, [], exclude_binaries=True, name="AIVideoStudioWorker", console=True, upx=False)
coll = COLLECT(gui_exe, worker_exe, gui.binaries, gui.datas, worker.binaries, worker.datas, name="AIVideoStudio", upx=False)

if MACOS:
    import tomllib
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    app = BUNDLE(coll, name="AIVideoStudio.app", bundle_identifier="local.aivideostudio.app", version=version,
                 info_plist={"CFBundleDisplayName": "AI Video Studio", "CFBundleName": "AI Video Studio",
                             "CFBundleShortVersionString": version, "NSHighResolutionCapable": True,
                             "LSMinimumSystemVersion": "12.0", "NSRequiresAquaSystemAppearance": True})
