import sys
from pathlib import Path

import pytest

from utils import runtime


def test_source_mode_runs_modules_with_current_python():
    assert runtime.module_command("workers.speech", Path("a b.json")) == [sys.executable, "-m", "workers.speech", "a b.json"]
    assert runtime.default_workspace() == Path(".studio")


def test_packaged_mode_uses_worker_and_user_folders(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime, "FROZEN", True)
    monkeypatch.setattr(runtime, "WINDOWS", True)
    monkeypatch.setattr(runtime, "MACOS", False)
    monkeypatch.setattr(runtime, "ROOT", tmp_path / "Ứng dụng")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    command = runtime.module_command("app.cli", "doctor")
    assert command == [str(tmp_path / "Ứng dụng" / runtime.WORKER_EXE), "-m", "app.cli", "doctor"]
    assert runtime.default_workspace().is_relative_to(tmp_path / "local")
    assert not runtime.default_output().is_relative_to(runtime.ROOT)


def test_unknown_module_is_rejected():
    with pytest.raises(ValueError):
        runtime.module_command("os")


def test_packaged_macos_uses_library_and_movies(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime, "FROZEN", True)
    monkeypatch.setattr(runtime, "WINDOWS", False)
    monkeypatch.setattr(runtime, "MACOS", True)
    monkeypatch.setattr(runtime.Path, "home", classmethod(lambda cls: tmp_path))
    assert runtime.default_workspace() == tmp_path / "Library" / "Application Support" / "AI Video Studio" / "data"
    assert runtime.default_output() == tmp_path / "Movies" / "AI Video Studio"
    assert runtime.venv_python() == ".venv/bin/python"


def test_worker_name_matches_platform():
    assert runtime.WORKER_EXE.endswith(".exe") == (sys.platform == "win32")
