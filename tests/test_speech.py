import json
from dataclasses import asdict
from types import SimpleNamespace as NS
from pathlib import Path

import pytest

from core.audio import extract_audio
from core.pipeline import run_job
from core.speech_pipeline import save_review
from utils.common import CancellationToken, StudioError, sha256, atomic_json
from utils.config import Limits
from workers.speech import windows, select_words, transcribe


def test_chunk_overlap():
    assert list(windows(10000, 6000, 2000)) == [(0, 6000), (4000, 10000)]
    assert list(windows(1000, 6000, 2000)) == [(0, 1000)]
    with pytest.raises(ValueError):
        list(windows(10, 2, 2))


def test_word_ownership_overlap():
    segments = [NS(words=[NS(start=4.5, end=4.7, word="你好"), NS(start=5.1, end=5.4, word="再见")])]
    first = select_words(segments, 0, 0, 5000, 10000)
    second = select_words(segments, 0, 5000, 10001, 10000)
    assert first[0]["source_text"] == "你好"
    assert second[0]["source_text"] == "再见"


def test_real_audio_and_mocked_stt_cpu_fallback(media, tmp_path, monkeypatch):
    import wave
    import faster_whisper
    wav = extract_audio(media, tmp_path / "audio.wav", CancellationToken(), Limits(min_free_bytes=1), mono=True)
    with wave.open(str(wav)) as stream:
        assert (stream.getnchannels(), stream.getframerate(), stream.getsampwidth()) == (1, 16000, 2)
    calls = []
    class Model:
        def __init__(self, model, **kwargs):
            calls.append(kwargs)
            if kwargs["device"] == "cuda":
                raise RuntimeError("CUDA missing")
        def transcribe(self, samples, **kwargs):
            return iter([NS(words=[NS(start=0.1, end=0.7, word="你好")])]), NS(language="zh")
    monkeypatch.setattr(faster_whisper, "WhisperModel", Model)
    config = {"audio": str(wav), "workspace": str(tmp_path), "stt": {"model": "small", "device": "cuda"}}
    result = transcribe(config)
    assert result["language"] == "zh" and result["segments"][0]["source_text"] == "你好"
    assert result["segments"][0]["start_ms"] == 100
    assert result["warnings"]
    assert calls[0]["local_files_only"] and calls[-1]["device"] == "cpu"


def test_stt_chunk_cache_new_request_reinfers_but_resume_reuses(tmp_path, monkeypatch):
    import wave
    import faster_whisper
    wav = tmp_path / "audio.wav"
    with wave.open(str(wav), "wb") as stream:
        stream.setnchannels(1); stream.setsampwidth(2); stream.setframerate(16000)
        stream.writeframes(b'\0\0' * 16000)
    calls = []
    class Model:
        def __init__(self, *args, **kwargs): pass
        def transcribe(self, samples, **kwargs):
            calls.append(1)
            return iter([NS(words=[NS(start=.1, end=.7, word="你好")])]), NS(language="zh")
    monkeypatch.setattr(faster_whisper, "WhisperModel", Model)
    cfg = {"audio": str(wav), "workspace": str(tmp_path), "stt": {"model": "fixture", "device": "cpu"}}
    transcribe(cfg)
    transcribe({**cfg, "recognition_generation": "new-request"})
    transcribe({**cfg, "recognition_generation": "new-request"})
    assert len(calls) == 2  # Actual decoder called for a new request, not for resume.


def test_sprint2_pipeline_review_and_invalidation(media, job_factory, monkeypatch):
    from core import speech_pipeline
    from core.segments import Segment
    def worker(config, *args):
        result = {"schema_version": 1, "language": "zh", "segments": [asdict(Segment("s000001", 100, 900, "你好", "Xin chào" if config["action"] == "translate" else ""))]}
        atomic_json(config["result"], result)
        return result
    monkeypatch.setattr(speech_pipeline, "speech_worker", worker)
    repo, workspaces, job = job_factory(media, mode="translate", cloud_consent=True,
                                        stt={"model": "local", "device": "cpu"}, translation={"provider": "openai", "model": "gpt-4.1-mini"})
    output = run_job(repo, workspaces, job, CancellationToken())
    assert repo.get(job)["status"] == "awaiting_review"
    assert output.name.endswith("translation.json")
    assert output.parent.name == "transcripts"
    data = json.loads(output.read_text(encoding="utf-8"))
    for stage in ("tts", "subtitles", "render"):
        repo.save_artifact(job, stage, "old", "old", "old", "old")
    data["segments"][0]["translated_text"] = "Chào bạn"
    data["segments"][0]["audio_path"] = "obsolete.wav"
    saved = save_review(repo, workspaces, job, data["segments"], approve=True)
    assert repo.get(job)["status"] == "completed"
    assert json.loads(saved.read_text(encoding="utf-8"))["segments"][0]["audio_path"] is None
    assert all(repo.artifact(job, s) is None for s in ("tts", "subtitles", "render"))
    assert sha256(workspaces.owned(job) / "translation.json") == repo.artifact(job, "translation")["content_hash"]


def test_cloud_consent_required(media, job_factory):
    repo, workspaces, job = job_factory(media, mode="translate", cloud_consent=False)
    with pytest.raises(StudioError) as error:
        run_job(repo, workspaces, job, CancellationToken())
    assert error.value.code == "cloud_consent"
    assert repo.get(job)["status"] == "failed"


def test_no_model_download_without_consent(media, job_factory):
    repo, workspaces, job = job_factory(media, mode="transcribe", stt={"model": "not-a-model", "device": "cpu", "allow_model_download": False})
    with pytest.raises(StudioError) as error:
        run_job(repo, workspaces, job, CancellationToken())
    assert error.value.code == "stt_model"
    assert repo.artifact(job, "audio")


def test_speech_restart_reuses_audio_checkpoint(media, job_factory, monkeypatch):
    from core import speech_pipeline
    from core.segments import Segment
    repo, workspaces, job = job_factory(media, mode="transcribe", stt={"model": "local", "device": "cpu"})
    def fail(*args):
        raise StudioError("stt_failed", "test failure")
    monkeypatch.setattr(speech_pipeline, "speech_worker", fail)
    with pytest.raises(StudioError):
        run_job(repo, workspaces, job, CancellationToken())
    assert repo.artifact(job, "audio")
    repo.update(job, "running")
    repo.recover()
    assert repo.get(job)["status"] == "interrupted"
    def forbid(*args, **kwargs):
        pytest.fail("valid audio checkpoint must be reused")
    monkeypatch.setattr(speech_pipeline, "extract_audio", forbid)
    def worker(config, *args):
        result = {"language": "zh", "segments": [asdict(Segment("s000001", 100, 900, "你好"))]}
        atomic_json(config["result"], result)
        return result
    monkeypatch.setattr(speech_pipeline, "speech_worker", worker)
    output = run_job(repo, workspaces, job, CancellationToken())
    assert output.exists() and repo.get(job)["status"] == "awaiting_review"


@pytest.mark.parametrize("tamper", [False, True])
def test_translate_existing_never_repeats_stt(media, job_factory, monkeypatch, tamper):
    from core import speech_pipeline, pipeline
    from core.segments import Segment
    calls = []
    def worker(config, *args):
        calls.append(config["action"])
        result = {"language": "zh", "segments": [asdict(Segment("s000001", 100, 900, "你好", "Xin chào" if config["action"] == "translate" else ""))]}
        atomic_json(config["result"], result)
        return result
    monkeypatch.setattr(speech_pipeline, "speech_worker", worker)
    repo, workspaces, parent = job_factory(media, mode="transcribe", stt={"model": "test"})
    run_job(repo, workspaces, parent, CancellationToken())
    parent_hash = repo.artifact(parent, "transcript")["content_hash"]
    child, directory = workspaces.create()
    config = json.loads(repo.get(parent)["config_json"])
    config.update(mode="translate", cloud_consent=True, transcript_parent_job=parent, parent_transcript_hash=parent_hash,
                  translation={"provider": "openai", "model": "gpt-4.1-mini"})
    repo.create(child, None, str(media), config, directory)
    def forbid(*a, **kw):
        pytest.fail("existing transcript must skip source/audio/STT")
    monkeypatch.setattr(speech_pipeline, "extract_audio", forbid)
    monkeypatch.setattr(pipeline, "probe", forbid)
    if tamper:
        (workspaces.owned(parent) / "transcript.json").write_text("{}")
        with pytest.raises(StudioError) as error:
            run_job(repo, workspaces, child, CancellationToken())
        assert error.value.code == "transcript_changed"
        assert calls == ["stt"]
    else:
        output = run_job(repo, workspaces, child, CancellationToken())
        assert json.loads(output.read_text(encoding="utf-8"))["segments"][0]["translated_text"] == "Xin chào"
        assert calls == ["stt", "translate"]
        assert repo.get(child)["status"] == "awaiting_review"


@pytest.mark.parametrize("approved", [False, True])
def test_translate_on_same_task_keeps_id_and_skips_stt(media, job_factory, monkeypatch, approved):
    from core import speech_pipeline, pipeline
    from core.segments import Segment
    calls = []
    def worker(config, *args):
        calls.append(config["action"])
        return {"language": "zh", "segments": [asdict(Segment("s1", 100, 900, "你好", "Xin chào" if config["action"] == "translate" else ""))]}
    monkeypatch.setattr(speech_pipeline, "speech_worker", worker)
    repo, workspace, job = job_factory(media, mode="transcribe", stt={"model": "fixture"})
    run_job(repo, workspace, job, CancellationToken())
    transcript = workspace.owned(job) / "transcript.json"
    if approved:
        speech_pipeline.save_review(repo, workspace, job, json.loads(transcript.read_text(encoding="utf-8"))["segments"], approve=True)
    original = transcript.read_bytes()
    original_output = json.loads(repo.get(job)["config_json"])["output_dir"]
    speech_pipeline.prepare_translation(repo, workspace, job, {"provider": "gemini", "model": "gemini-3.5-flash-lite"})
    assert len(repo.list()) == 1
    assert repo.get(job)["mode"] == "translate"
    def forbid(*args, **kwargs):
        pytest.fail("must not download/probe/extract audio on same-task translation")
    monkeypatch.setattr(pipeline, "probe", forbid)
    monkeypatch.setattr(speech_pipeline, "extract_audio", forbid)
    output = run_job(repo, workspace, job, CancellationToken())
    assert calls == ["stt", "translate"]
    assert transcript.read_bytes() == original
    assert output.parent == Path(original_output) / "transcripts"
    assert json.loads(output.read_text(encoding="utf-8"))["segments"][0]["translated_text"] == "Xin chào"
    assert [j["id"] for j in repo.list()] == [job]
    assert repo.get(job)["status"] == "awaiting_review"


def test_download_to_recognition_keeps_source_and_task(media, job_factory, monkeypatch):
    from core import pipeline, speech_pipeline
    from core.segments import Segment
    repo, workspace, job = job_factory(media, mode="download")
    run_job(repo, workspace, job, CancellationToken())
    source = repo.artifact(job, "source")
    repo.prepare_recognition(job, {"model": "fixture", "device": "cpu"})
    def forbid(*a, **kw):
        pytest.fail("must reuse imported source without copying/downloading again")
    monkeypatch.setattr(pipeline, "copy_atomic", forbid)
    monkeypatch.setattr(pipeline, "download", forbid)
    monkeypatch.setattr(speech_pipeline, "speech_worker", lambda *a: {"segments": [asdict(Segment("s1", 100, 900, "你好"))]})
    run_job(repo, workspace, job, CancellationToken())
    assert [r["id"] for r in repo.list()] == [job]
    assert repo.artifact(job, "source")["content_hash"] == source["content_hash"]
    assert repo.get(job)["status"] == "awaiting_review"
