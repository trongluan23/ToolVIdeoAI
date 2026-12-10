import json
import math
import shutil
import struct
import subprocess
import wave
from dataclasses import asdict

import pytest

from core.narration import prepare_narration, recover_remote_id, active_speech_text
from core.pipeline import run_job
from core.segments import Segment
from core.speech_pipeline import save_review
from core.timeline_narration import timeline_plan, MAX_TEMPO
from utils.common import atomic_json, sha256, CancellationToken, Cancelled, StudioError

SETTINGS = {"provider": "ai33", "voice_id": "vbee:fixture", "speed": 1.0}


def tone(path, duration):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(i * 2 * math.pi * 440 / 8000))) for i in range(round(duration * 8000))))


class Speech:
    def __init__(self, paths):
        self.paths = paths
        self.calls = []
        self.cancel_second = False

    def submit(self, text, settings):
        self.calls.append(text)
        return text

    def poll(self, remote):
        if self.cancel_second and remote == "two":
            self.cancel_second = False
            raise Cancelled()
        return {"status": "done", "metadata": {"audio_url": "https://cdn.example/" + remote}}

    def download(self, url, destination, *args):
        shutil.copyfile(self.paths[url.rsplit("/", 1)[1]], destination)


@pytest.fixture
def timeline(media, job_factory, tmp_path, monkeypatch):
    repo, workspace, job = job_factory(media, mode="translate", cloud_consent=True, translation={"provider": "gemini", "model": "fixture"})
    folder = workspace.owned(job)
    source = folder / "source.mp4"
    shutil.copyfile(media, source)
    repo.save_artifact(job, "source", source, "input", "config", sha256(source))
    rows = [asdict(Segment("s1", 100, 400, "一", "one")), asdict(Segment("s2", 650, 950, "二", "two"))]
    path = folder / "translation.json"
    atomic_json(path, {"segments": rows})
    repo.save_artifact(job, "translation", path, "input", "config", sha256(path))
    repo.update(job, "running")
    repo.update(job, "completed")
    first, second = tmp_path / "one.wav", tmp_path / "two.wav"
    tone(first, 0.2)
    tone(second, 0.36)
    shorter = tmp_path / "shorter.wav"
    tone(shorter, 0.2)
    speech = Speech({"one": first, "two": second, "shorter": shorter})
    monkeypatch.setattr("core.timeline_narration.LazyAI33", lambda: speech)
    yield repo, workspace, job, speech, rows


def video_packets(path):
    raw = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_packets", "-show_data_hash", "sha256",
                                   "-show_entries", "packet=data_hash", "-of", "json", str(path)])
    return [p["data_hash"] for p in json.loads(raw)["packets"]]


def test_timeline_samples_silence_speed_and_video_copy(timeline):
    repo, workspace, job, speech, rows = timeline
    prepare_narration(repo, workspace, job, SETTINGS, input_format="segments")
    preview = run_job(repo, workspace, job, CancellationToken())
    assert speech.calls == ["one", "two"]
    assert [r["id"] for r in repo.list()] == [job]
    assert preview.suffix == ".mkv"
    report = json.loads((workspace.owned(job) / "narration-timeline.json").read_text(encoding="utf-8"))
    assert report["synchronized_to_video"] and not report["warnings"]
    assert report["segments"][0]["start_sample"] == 4800
    assert 1 < report["segments"][1]["tempo"] <= MAX_TEMPO
    assert all(r["actual_end_ms"] <= r["end_ms"] for r in report["segments"])
    wav = repo.artifact(job, "tts")["path"]
    with wave.open(wav, "rb") as stream:
        data = stream.readframes(stream.getnframes())
        assert stream.getnframes() == report["duration_samples"]
    samples = struct.unpack("<" + "h" * (len(data) // 2), data)
    assert not any(samples[:4800])
    assert any(samples[4800:6000])
    first_end = report["segments"][0]["start_sample"] + report["segments"][0]["frames"]
    assert not any(samples[first_end:650 * 48])
    assert max(abs(n) for n in samples) < 32767
    assert video_packets(workspace.owned(job) / "source.mp4") == video_packets(preview)
    decoded = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(preview), "-map", "0:a:0", "-f", "s16le", "-c:a", "pcm_s16le", "pipe:1"])
    with wave.open(repo.artifact(job, "dubbed_audio")["path"], "rb") as stream:
        assert stream.getnchannels() == 2
        assert decoded == stream.readframes(stream.getnframes())
    assert not any(decoded[:4800 * 4])
    assert any(decoded[4800 * 4:6000 * 4])
    assert report["audio_qa"]["clipped_samples"] == 0
    assert report["audio_qa"]["true_peak_dbtp"] <= -1.0
    assert repo.artifact(job, "preview")["input_hash"] == repo.artifact(job, "translation")["content_hash"]


def test_timeline_resume_does_not_regenerate_segments(timeline):
    repo, workspace, job, speech, _ = timeline
    speech.cancel_second = True
    prepare_narration(repo, workspace, job, SETTINGS, input_format="segments")
    with pytest.raises(Cancelled):
        run_job(repo, workspace, job, CancellationToken())
    assert speech.calls == ["one", "two"]
    assert active_speech_text(repo, workspace, job) == "two"
    recover_remote_id(repo, workspace, job, "two")
    run_job(repo, workspace, job, CancellationToken())
    assert speech.calls == ["one", "two"]
    assert repo.get(job)["status"] == "completed"


def test_overflow_never_clips_or_publishes_preview_and_edit_can_resume(timeline):
    repo, workspace, job, speech, rows = timeline
    tone(speech.paths["one"], 1.0)
    prepare_narration(repo, workspace, job, SETTINGS, input_format="segments")
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken())
    assert error.value.code == "timeline_overflow"
    assert repo.artifact(job, "preview") is None
    report = json.loads((workspace.owned(job) / "narration-timeline.json").read_text(encoding="utf-8"))
    assert report["warnings"][0]["id"] == "s1"
    rows[0]["translated_text"] = "shorter"
    save_review(repo, workspace, job, rows)
    assert repo.get(job)["status"] == "awaiting_review"
    prepare_narration(repo, workspace, job, SETTINGS, input_format="segments")
    run_job(repo, workspace, job, CancellationToken())
    assert speech.calls == ["one", "shorter", "two"]


def test_duplicate_starts_rejected_before_generation(timeline):
    repo, workspace, job, speech, rows = timeline
    rows[1]["start_ms"] = rows[0]["start_ms"]
    path = workspace.owned(job) / "translation.json"
    atomic_json(path, {"segments": rows})
    repo.save_artifact(job, "translation", path, "input", "config", sha256(path))
    prepare_narration(repo, workspace, job, SETTINGS, input_format="segments")
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken())
    assert error.value.code == "timeline_conflict"
    assert speech.calls == []


def test_edit_reuses_unchanged_segment_and_revokes_old_preview(timeline):
    repo, workspace, job, speech, rows = timeline
    prepare_narration(repo, workspace, job, SETTINGS, input_format="segments")
    run_job(repo, workspace, job, CancellationToken())
    rows[0]["translated_text"] = "shorter"
    save_review(repo, workspace, job, rows)
    assert repo.artifact(job, "preview") is None
    assert repo.artifact(job, "tts") is None
    prepare_narration(repo, workspace, job, SETTINGS, input_format="segments")
    run_job(repo, workspace, job, CancellationToken())
    assert speech.calls == ["one", "two", "shorter"]


def test_approve_without_text_changes_keeps_revised_preview(timeline):
    repo, workspace, job, speech, rows = timeline
    prepare_narration(repo, workspace, job, SETTINGS, input_format="segments")
    run_job(repo, workspace, job, CancellationToken())
    previous = repo.artifact(job, "preview")["content_hash"]
    save_review(repo, workspace, job, rows, approve=True)
    assert repo.artifact(job, "preview")["content_hash"] == previous
    assert repo.artifact(job, "preview")["input_hash"] == repo.artifact(job, "translation")["content_hash"]
    assert speech.calls == ["one", "two"]


def test_change_music_gain_reuses_voice_cache(timeline):
    from core.background import MODEL_CONFIG
    from core.pipeline import config_hash
    repo, workspace, job, speech, rows = timeline
    background = workspace.owned(job) / "no_vocals.wav"
    tone(background, 1.0)
    source = workspace.owned(job) / "source.mp4"
    repo.save_artifact(job, "background", background, sha256(source), config_hash(MODEL_CONFIG), sha256(background))
    mix = {"enabled": True, "gain": 0.1, "ducking": True}
    prepare_narration(repo, workspace, job, SETTINGS, input_format="segments", mix=mix)
    run_job(repo, workspace, job, CancellationToken())
    assert speech.calls == ["one", "two"]
    mix["gain"] = 0.3
    prepare_narration(repo, workspace, job, SETTINGS, input_format="segments", mix=mix)
    run_job(repo, workspace, job, CancellationToken())
    assert speech.calls == ["one", "two"]
    report = json.loads((workspace.owned(job) / "narration-timeline.json").read_text(encoding="utf-8"))
    assert report["audio_qa"]["background_mixed"]
    assert report["audio_qa"]["background_gain"] == 0.3
    assert report["warnings"]


def test_background_preflight_stops_before_paid_voice_request(timeline, monkeypatch):
    repo, workspace, job, speech, _ = timeline
    prepare_narration(repo, workspace, job, SETTINGS, input_format="segments", mix={"enabled": True})
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken())
    assert error.value.code == "background_consent"
    assert speech.calls == []
    import core.background as background
    monkeypatch.setattr(background.importlib.util, "find_spec", lambda name: None)
    prepare_narration(repo, workspace, job, SETTINGS, input_format="segments", mix={"enabled": True, "allow_model_download": True})
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken())
    assert error.value.code == "missing_demucs"
    assert speech.calls == []
