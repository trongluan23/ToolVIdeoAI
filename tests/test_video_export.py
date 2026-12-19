import json
import subprocess
from dataclasses import asdict

import pytest

from core.pipeline import run_job
from core.segments import Segment
from core.video_export import prepare_export
from core.media import probe
from utils.common import atomic_json, sha256, StudioError, CancellationToken, Cancelled


@pytest.fixture
def export_job(media, job_factory):
    repo, workspace, job = job_factory(media, mode="translate", cloud_consent=False)
    directory = workspace.owned(job)
    preview = directory / "preview.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(media), "-c:v", "copy", "-c:a", "pcm_s16le", str(preview)], check=True)
    translation = directory / "translation.json"
    atomic_json(translation, {"segments": [asdict(Segment("s1", 0, 900, "source", "translated"))]})
    digest = sha256(translation)
    repo.save_artifact(job, "translation", translation, "input", "config", digest)
    repo.save_artifact(job, "preview", preview, digest, "config", sha256(preview))
    repo.update(job, "running")
    repo.update(job, "completed")
    return repo, workspace, job, preview


def packets(path):
    data = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_packets", "-show_data_hash", "sha256",
                                    "-show_entries", "packet=data_hash", "-of", "json", str(path)])
    return [r["data_hash"] for r in json.loads(data)["packets"]]


@pytest.mark.parametrize("encode", [False, True])
def test_export_real_mp4_preserves_shape_audio_and_same_task(export_job, tmp_path, encode, monkeypatch):
    repo, workspace, job, preview = export_job
    if encode:
        other = preview.with_name("mpeg4.mkv")
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(preview), "-c:v", "mpeg4", "-c:a", "copy", str(other)], check=True)
        artifact = repo.artifact(job, "preview")
        repo.save_artifact(job, "preview", other, artifact["input_hash"], "mpeg4", sha256(other))
        preview = other
    monkeypatch.setattr("core.narration.run_narration", lambda *a, **k: pytest.fail("Export must not generate speech"))
    destination = tmp_path / "xuất 中文" / "video.mp4"
    prepare_export(repo, workspace, job, destination)
    events = []
    assert run_job(repo, workspace, job, CancellationToken(), events.append) == destination
    result = probe(destination, CancellationToken())
    assert [s["codec_name"] for s in result["streams"]] == ["h264", "aac"]
    assert result["streams"][0]["width"] == 160 and result["streams"][0]["height"] == 90
    assert float(result["format"]["duration"]) == pytest.approx(1, abs=0.1)
    assert repo.get(job)["status"] == "completed" and len(repo.list()) == 1
    assert repo.artifact(job, "render")["content_hash"] == sha256(destination)
    assert any(e.get("duration_ms", 0) > 0 for e in events)
    assert preview.is_file()
    if not encode:
        assert packets(preview) == packets(destination)


def test_export_cancel_preserves_existing_destination(export_job, tmp_path):
    repo, workspace, job, preview = export_job
    destination = tmp_path / "existing.mp4"
    destination.write_bytes(b"existing result")
    prepare_export(repo, workspace, job, destination, overwrite=True)
    token = CancellationToken()
    def progress(event):
        if event["stage"] == "render":
            token.cancel()
    with pytest.raises(Cancelled):
        run_job(repo, workspace, job, token, progress)
    assert destination.read_bytes() == b"existing result"
    assert not list(tmp_path.glob("studio-export-*.part.mp4"))
    assert repo.get(job)["status"] == "cancelled"
    assert repo.artifact(job, "preview")


def test_export_refuses_changed_preview_and_protects_sources(export_job, tmp_path, media):
    repo, workspace, job, preview = export_job
    for destination in (media, workspace.owned(job) / "bad.mp4"):
        with pytest.raises(StudioError) as error:
            prepare_export(repo, workspace, job, destination)
        assert error.value.code == "export_path"
    destination = tmp_path / "safe.mp4"
    prepare_export(repo, workspace, job, destination)
    preview.write_bytes(b"tampered")
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken())
    assert error.value.code == "export_changed"
    assert not destination.exists()


def test_export_destination_changed_does_not_overwrite(export_job, tmp_path):
    repo, workspace, job, _ = export_job
    destination = tmp_path / "safe.mp4"
    prepare_export(repo, workspace, job, destination)
    def progress(event):
        if event["stage"] == "render":
            destination.write_bytes(b"written by another process")
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken(), progress)
    assert error.value.code == "export_destination_changed"
    assert destination.read_bytes() == b"written by another process"
    assert not list(tmp_path.glob("studio-export-*.part.mp4"))


def test_export_with_cleanup_preview_deletes_preview_only_after_verified_mp4(export_job, tmp_path):
    repo, workspace, job, preview = export_job
    out_dir = tmp_path / "output"
    pdir = out_dir / "previews"
    pdir.mkdir(parents=True, exist_ok=True)
    cfg = json.loads(repo.get(job)["config_json"])
    cfg["output_dir"] = str(out_dir)
    with repo.db:
        repo.db.execute("UPDATE jobs SET config_json=? WHERE id=?", (json.dumps(cfg), job))
    prev_out = pdir / f"{job}.captions-12345678.preview.mkv"
    prev_out.write_bytes(preview.read_bytes())
    art = repo.artifact(job, "preview")
    repo.save_artifact(job, "preview", prev_out, art["input_hash"], art["config_hash"], sha256(prev_out))

    destination = tmp_path / "cleaned_export.mp4"
    prepare_export(repo, workspace, job, destination, cleanup_preview=True)
    assert run_job(repo, workspace, job, CancellationToken()) == destination
    assert destination.is_file()
    assert repo.artifact(job, "render")["path"] == str(destination)
    assert not prev_out.exists()
    assert repo.artifact(job, "preview") is None
