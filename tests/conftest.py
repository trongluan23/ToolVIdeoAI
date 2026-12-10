import shutil
import subprocess

import pytest


@pytest.fixture(scope="session")
def qt_app():
    # One QApplication owns every native widget/media object until suite teardown.
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app
    app.processEvents()

from storage.repository import Repository
from storage.workspace import Workspace
from utils.config import Limits
from dataclasses import asdict


@pytest.fixture
def media(tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg/FFprobe not installed")
    path = tmp_path / "video tự tạo 中文.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=24",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100", "-t", "1",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True, timeout=30)
    return path


@pytest.fixture
def job_factory(tmp_path):
    workspaces = Workspace(tmp_path / "dữ liệu")
    repo = Repository(workspaces.root / "studio.db")
    def create(media, **overrides):
        job_id, directory = workspaces.create()
        config = {"limits": asdict(Limits(min_free_bytes=1)), "output_dir": str(tmp_path / "xuất 中文"),
                  "rights_confirmed": True}
        config.update(overrides)
        repo.create(job_id, None, str(media), config, directory)
        return repo, workspaces, job_id
    yield create
    repo.close()
