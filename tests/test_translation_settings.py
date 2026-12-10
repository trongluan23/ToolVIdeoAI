import json

import pytest

from core.pipeline import config_hash, run_job
from storage.repository import Repository
from storage.workspace import Workspace
from storage.translation_settings import initialize_service, read_service, save_service, synchronize_jobs
from utils.common import StudioError, atomic_json
from utils.config import Limits
from dataclasses import asdict


GEMINI = {"provider": "gemini", "model": "gemini-3.5-flash-lite"}
OPENAI = {"provider": "openai", "model": "gpt-4.1-mini"}


def make_job(repo, workspace, service, status="failed"):
    job, directory = workspace.create()
    config = {"mode": "translate", "translation": {**service, "target": "vi"}, "limits": asdict(Limits()), "cloud_consent": True}
    repo.create(job, None, "source.mp4", config, directory)
    repo.update(job, "running")
    repo.update(job, status)
    return job, directory, config


def test_migration_syncs_old_jobs_and_preserves_files_and_source(tmp_path):
    workspace = Workspace(tmp_path)
    repo = Repository(tmp_path / "studio.db")
    try:
        working, _, _ = make_job(repo, workspace, GEMINI, "completed")
        failed, directory, config = make_job(repo, workspace, OPENAI)
        atomic_json(tmp_path / "settings.json", {"stt": {"model": "tiny"}})
        source = directory / "source.mp4"
        source.write_bytes(b"source fixture")
        partial = directory / "translation.partial.json"
        partial.write_text("previous result", encoding="utf-8")
        repo.save_artifact(failed, "source", source, "input", config_hash(config), "content")
        repo.save_artifact(failed, "translation", partial, "input", "old", "content")
        service = initialize_service(workspace, repo)
        assert service == GEMINI
        synchronize_jobs(repo, service)
        updated = json.loads(repo.get(failed)["config_json"])
        assert updated["translation"]["provider"] == "gemini"
        assert repo.get(failed)["status"] == "failed"
        assert repo.artifact(failed, "source")["config_hash"] == config_hash(updated)
        assert repo.artifact(failed, "translation") is None
        assert partial.read_text(encoding="utf-8") == "previous result"
        assert repo.get(working)["status"] == "completed"
        assert read_service(workspace) == GEMINI
    finally:
        repo.close()


def test_runtime_uses_shared_service_for_old_snapshot(tmp_path, monkeypatch):
    workspace = Workspace(tmp_path)
    repo = Repository(tmp_path / "studio.db")
    try:
        job, _, config = make_job(repo, workspace, OPENAI)
        config["transcript_parent_job"] = "fixture"
        with repo.db:
            repo.db.execute("update jobs set config_json=? where id=?", (json.dumps(config), job))
        save_service(workspace, GEMINI)
        received = []
        def translate(repo, workspaces, job_id, settings, *args):
            received.append(settings["translation"])
            return "fixture result"
        monkeypatch.setattr("core.speech_pipeline.translate_existing", translate)
        assert run_job(repo, workspace, job, None) == "fixture result"
        assert received[0]["provider"] == "gemini"
        assert received[0]["model"] == GEMINI["model"]
    finally:
        repo.close()


def test_invalid_shared_service_does_not_overwrite_existing(tmp_path):
    workspace = Workspace(tmp_path)
    save_service(workspace, GEMINI)
    with pytest.raises(StudioError):
        save_service(workspace, {"provider": "unknown", "model": "invalid"})
    assert read_service(workspace) == GEMINI
