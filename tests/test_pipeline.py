import json
from dataclasses import asdict
from pathlib import Path

import pytest

from core.pipeline import run_job
from core.media import probe
from utils.common import CancellationToken, StudioError, sha256
from utils.config import Limits


def test_real_local_import(media, job_factory):
    repo, workspaces, job = job_factory(media)
    events = []
    output = run_job(repo, workspaces, job, CancellationToken(), events.append)
    assert sha256(output) == sha256(media)
    report = json.loads(output.with_suffix(".metadata.json").read_text(encoding="utf-8"))
    video = next(s for s in report["ffprobe"]["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"], video["r_frame_rate"], video["codec_name"]) == (160, 90, "24/1", "h264")
    assert report["video_reencoded"] is False
    assert repo.get(job)["status"] == "completed"
    assert repo.artifact(job, "source")["content_hash"] == sha256(media)
    assert events and events[-1]["downloaded_bytes"] == media.stat().st_size


def test_cancel_during_copy(media, job_factory):
    repo, workspaces, job = job_factory(media)
    token = CancellationToken()
    with pytest.raises(StudioError) as error:
        run_job(repo, workspaces, job, token, lambda _: token.cancel())
    assert error.value.code == "cancelled"
    assert repo.get(job)["status"] == "cancelled"
    assert not list(workspaces.owned(job).glob("*.part"))
    output = run_job(repo, workspaces, job, CancellationToken())
    assert output.is_file()


def test_checkpoint_resume_after_export_failure(media, job_factory, monkeypatch):
    repo, workspaces, job = job_factory(media)
    from core import pipeline
    original_copy = pipeline.copy_atomic
    def failing_copy(source, destination, *a):
        if destination.parent.name == "xuất 中文":
            raise OSError("disk failure")
        return original_copy(source, destination, *a)
    monkeypatch.setattr(pipeline, "copy_atomic", failing_copy)
    with pytest.raises(StudioError):
        run_job(repo, workspaces, job, CancellationToken())
    assert repo.get(job)["status"] == "failed"
    assert repo.artifact(job, "source")
    monkeypatch.setattr(pipeline, "copy_atomic", original_copy)
    def forbid_download(*a, **k):
        pytest.fail("checkpoint must avoid download")
    monkeypatch.setattr(pipeline, "download", forbid_download)
    output = run_job(repo, workspaces, job, CancellationToken())
    assert sha256(output) == sha256(media)


def test_invalid_checkpoint_reimported(media, job_factory, monkeypatch):
    repo, workspaces, job = job_factory(media)
    from core import pipeline
    original = pipeline.copy_atomic
    def fail_export(source, destination, *a):
        if destination.parent.name == "xuất 中文":
            raise OSError()
        return original(source, destination, *a)
    monkeypatch.setattr(pipeline, "copy_atomic", fail_export)
    with pytest.raises(StudioError):
        run_job(repo, workspaces, job, CancellationToken())
    cached = Path(repo.artifact(job, "source")["path"])
    cached.write_bytes(b"corrupt")
    monkeypatch.setattr(pipeline, "copy_atomic", original)
    output = run_job(repo, workspaces, job, CancellationToken())
    assert sha256(output) == sha256(media)


@pytest.mark.parametrize("limits,code", [(Limits(max_bytes=1, min_free_bytes=1), "size_limit"),
                                          (Limits(min_free_bytes=10**20), "disk_full")])
def test_limits(media, job_factory, limits, code):
    repo, workspaces, job = job_factory(media, limits=asdict(limits))
    with pytest.raises(StudioError) as error:
        run_job(repo, workspaces, job, CancellationToken())
    assert error.value.code == code
    assert repo.get(job)["status"] == "failed"


def test_missing_dependency(media, job_factory, monkeypatch):
    import utils.dependencies
    monkeypatch.setattr(utils.dependencies.shutil, "which", lambda _: None)
    repo, workspaces, job = job_factory(media)
    with pytest.raises(StudioError) as error:
        run_job(repo, workspaces, job, CancellationToken())
    assert error.value.code == "missing_dependency"


def test_invalid_media(tmp_path, job_factory):
    file = tmp_path / "bad.mp4"
    file.write_bytes(b"not media")
    repo, workspaces, job = job_factory(file)
    with pytest.raises(StudioError):
        run_job(repo, workspaces, job, CancellationToken())
    assert repo.get(job)["status"] == "failed"
    assert repo.get(job)["output_path"] is None


def test_duration_limit(media, job_factory, monkeypatch):
    from core import pipeline
    original_probe = pipeline.probe
    def long_media(*a):
        data = original_probe(*a)
        data["format"]["duration"] = "20000"
        return data
    monkeypatch.setattr(pipeline, "probe", long_media)
    repo, workspaces, job = job_factory(media)
    with pytest.raises(StudioError) as error:
        run_job(repo, workspaces, job, CancellationToken())
    assert error.value.code == "duration_limit"


def test_changed_config_invalidates_checkpoint(media, job_factory, monkeypatch):
    from core import pipeline
    repo, workspaces, job = job_factory(media)
    original_copy = pipeline.copy_atomic
    calls = []
    def fail_export(source, destination, *a):
        if destination.parent.name == "xuất 中文":
            raise OSError()
        return original_copy(source, destination, *a)
    monkeypatch.setattr(pipeline, "copy_atomic", fail_export)
    with pytest.raises(StudioError):
        run_job(repo, workspaces, job, CancellationToken())
    config = json.loads(repo.get(job)["config_json"])
    config["limits"]["max_duration"] = 200
    with repo.db:
        repo.db.execute("UPDATE jobs SET config_json=? WHERE id=?", (json.dumps(config), job))
    def track_copy(source, destination, *a):
        calls.append(source)
        return original_copy(source, destination, *a)
    monkeypatch.setattr(pipeline, "copy_atomic", track_copy)
    run_job(repo, workspaces, job, CancellationToken())
    assert media in calls
