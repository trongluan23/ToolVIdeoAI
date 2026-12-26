"""Locate code, bundled tools and user data both from source and from the packaged app, on Windows, macOS and Linux."""
import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
WINDOWS = os.name == "nt"
MACOS = sys.platform == "darwin"
# In a macOS .app both executables sit side by side in Contents/MacOS, so the worker is found next to the GUI.
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[1]
WORKER_EXE = "AIVideoStudioWorker.exe" if WINDOWS else "AIVideoStudioWorker"
APP_NAME = "AI Video Studio"
WORKER_MODULES = ("app.cli", "workers.download", "workers.speech", "workers.seo", "workers.model_download", "workers.vieneu_tts", "demucs.separate",
                  "scripts.check_provider", "scripts.recover_translation")


def module_command(module, *args):
    """Argument list running a Python module in a subprocess; the packaged app has no python executable."""
    if module not in WORKER_MODULES:
        raise ValueError(f"Unknown worker module: {module}")
    program = str(ROOT / WORKER_EXE) if FROZEN else sys.executable
    return [program, "-m", module, *map(str, args)]


def user_data_root():
    """Per-user, writable data folder that survives upgrades of the installed app."""
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP_NAME
    if MACOS:
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_NAME


def default_workspace():
    # Program files (or a signed .app bundle) may be read-only and are replaced on upgrade, so user data lives elsewhere.
    return user_data_root() / "data" if FROZEN else Path(".studio")


def default_output():
    if not FROZEN:
        return ROOT / "output"
    return Path.home() / ("Movies" if MACOS else "Videos") / APP_NAME


def venv_python():
    """Path of the project virtualenv interpreter, for setup hints shown to the user."""
    return r".venv\Scripts\python.exe" if WINDOWS else ".venv/bin/python"
