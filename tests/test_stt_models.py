import http.server
import json
import os
import subprocess
import sys
import threading

import pytest

from core import stt_models


def make_model(path):
    path.mkdir(parents=True)
    for name in ("model.bin", "config.json", "tokenizer.json"):
        (path / name).write_bytes(b"{}")
    return path


def test_find_local_cached_and_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    assert stt_models.find("small", tmp_path) is None
    assert stt_models.find(str(tmp_path / "gone"), tmp_path) is None
    cached = make_model(tmp_path / "hub" / "models--Systran--faster-whisper-small" / "snapshots" / "abc")
    assert stt_models.find("small", tmp_path) == str(cached)
    local = make_model(stt_models.model_directory(tmp_path, "small"))
    assert stt_models.find("small", tmp_path) == str(local)
    assert stt_models.find(str(local), tmp_path) == str(local)


def test_remembered_model_must_still_exist(tmp_path):
    assert stt_models.remembered(tmp_path) is None
    model = make_model(tmp_path / "có sẵn")
    stt_models.remember(tmp_path, model)
    assert stt_models.remembered(tmp_path) == str(model)
    (model / "model.bin").unlink()
    assert stt_models.remembered(tmp_path) is None


@pytest.fixture
def studio(tmp_path, monkeypatch, qt_app):
    from app.desktop import StudioWindow
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    window = StudioWindow(tmp_path / "studio")
    monkeypatch.setattr(window, "error", lambda exc: pytest.fail(str(exc)))
    started = []
    monkeypatch.setattr(window.queue, "enqueue", started.append)
    yield window, started
    window.close()


def failed_job(window, media):
    job, folder = window.workspace.create()
    config = window.build_config(); config["mode"] = "transcribe"
    window.repo.create(job, None, str(media), config, folder)
    window.repo.update(job, "running"); window.repo.update(job, "failed", error_code="stt_model")
    window.refresh_jobs(); window.jobs.setCurrentCell(0, 1)
    return job


def test_retry_asks_for_model_then_updates_the_failed_task(studio, media, tmp_path, monkeypatch):
    window, started = studio
    job = failed_job(window, media)
    monkeypatch.setattr("app.stt_model_dialog.choose_model", lambda parent: None)
    window.retry_selected()
    assert started == []
    model = make_model(tmp_path / "model")
    monkeypatch.setattr("app.stt_model_dialog.choose_model", lambda parent: ("folder", str(model)))
    window.retry_selected()
    assert started == [job]
    assert json.loads(window.repo.get(job)["config_json"])["stt"]["model"] == str(model)
    assert window.stt_model.text() == str(model) and window.device.currentText() == "auto"


def test_declining_creates_no_task(studio, media, monkeypatch):
    window, started = studio
    monkeypatch.setattr("app.stt_model_dialog.choose_model", lambda parent: None)
    window.rights.setChecked(True); window.source.setText(str(media))
    window.mode.setCurrentIndex(window.mode.findData("transcribe"))
    window.enqueue()
    assert started == [] and window.repo.list() == []


def test_download_failure_is_reported(studio, monkeypatch, tmp_path):
    from app.stt_model_dialog import ModelDownload
    from utils.common import StudioError
    monkeypatch.setenv("HF_ENDPOINT", "http://127.0.0.1:9")
    with pytest.raises(StudioError, match="Internet"):
        ModelDownload("small", tmp_path / "w").run()


class Hub(http.server.BaseHTTPRequestHandler):
    """Minimal Hugging Face Hub: model metadata plus file downloads."""
    FILES = {"config.json": b"{}", "tokenizer.json": b"{}", "vocabulary.txt": b"a", "model.bin": b"x" * 300_000, "README.md": b"no"}

    def reply(self, body):
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Repo-Commit", "a" * 40); self.send_header("ETag", f'"{len(body)}"')
        self.end_headers()
        if self.command == "GET": self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/api/"):
            entries = [{"rfilename": n, "size": len(b)} for n, b in self.FILES.items()]
            if "/tree/" in path:
                body = [{"type": "file", "path": e["rfilename"], "size": e["size"], "oid": "0"} for e in entries]
            else:
                body = {"id": "Systran/faster-whisper-small", "sha": "a" * 40, "siblings": entries}
            return self.reply(json.dumps(body).encode())
        self.reply(self.FILES[path.rsplit("/", 1)[1]])
    do_HEAD = do_GET
    def log_message(self, *args): pass


def test_download_worker_publishes_complete_model(tmp_path):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    worker = os.environ.get("STUDIO_WORKER")  # set to the packaged worker to test the build
    command = [worker] if worker else [sys.executable]
    try:
        done = subprocess.run([*command, "-m", "workers.model_download", "small", "--workspace", str(tmp_path)], capture_output=True,
                              text=True, encoding="utf-8", timeout=120, env={**os.environ, "HF_ENDPOINT": f"http://127.0.0.1:{server.server_port}", "HF_HOME": str(tmp_path / "hf")})
    finally:
        server.shutdown()
    assert done.returncode == 0, done.stdout + done.stderr
    assert stt_models.find("small", tmp_path) == str(stt_models.model_directory(tmp_path, "small"))
    assert not (stt_models.model_directory(tmp_path, "small") / "README.md").exists()
