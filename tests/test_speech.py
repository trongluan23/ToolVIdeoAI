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


def test_stt_auto_fixes_low_confidence_segments_in_memory(tmp_path, monkeypatch):
    import wave
    import faster_whisper

    wav = tmp_path / "audio.wav"
    with wave.open(str(wav), "wb") as stream:
        stream.setnchannels(1); stream.setsampwidth(2); stream.setframerate(16000)
        stream.writeframes(b"\0\0" * (16000 * 5))
    inits, decode_kwargs = [], []

    class Model:
        def __init__(self, *args, **kwargs):
            inits.append(1)
        def transcribe(self, samples, **kwargs):
            decode_kwargs.append(kwargs)
            if kwargs.get("condition_on_previous_text", True):
                return iter([
                    NS(words=[NS(start=0.2, end=0.8, word="大家好", probability=0.95)], avg_logprob=-0.2, compression_ratio=1.1),
                    NS(words=[NS(start=2.0, end=2.8, word="青马关等", probability=0.35)], avg_logprob=-1.5, compression_ratio=2.8),
                ]), NS(language="zh")
            # Repair clip starts at max(0, 2000 - 1500) = 500ms, so 1.5s..2.3s aligns to 2000..2800ms.
            return iter([
                NS(words=[NS(start=1.5, end=2.3, word="请马上关灯", probability=0.96)], avg_logprob=-0.1, compression_ratio=1.0),
            ]), NS(language="zh")

    monkeypatch.setattr(faster_whisper, "WhisperModel", Model)
    res = transcribe({"audio": str(wav), "workspace": str(tmp_path), "stt": {"model": "fixture", "device": "cpu"}})
    assert len(inits) == 1
    assert len(decode_kwargs) == 2
    assert decode_kwargs[1]["condition_on_previous_text"] is False
    assert decode_kwargs[1]["temperature"] == (0.0, 0.2, 0.4)
    assert res["segments"][0]["source_text"] == "大家好"
    assert res["segments"][1]["source_text"] == "请马上关灯"
    assert res["segments"][1]["warnings"] == []
    assert res["stt_auto_fixed"] == {"attempted": 1, "fixed": 1, "ids": ["s000002"]}


def test_stt_auto_fix_keeps_original_if_redecode_not_better(tmp_path, monkeypatch):
    import wave
    import faster_whisper

    wav = tmp_path / "audio.wav"
    with wave.open(str(wav), "wb") as stream:
        stream.setnchannels(1); stream.setsampwidth(2); stream.setframerate(16000)
        stream.writeframes(b"\0\0" * (16000 * 3))

    class Model:
        def __init__(self, *args, **kwargs): pass
        def transcribe(self, samples, **kwargs):
            return iter([
                NS(words=[NS(start=0.5, end=1.2, word="模糊词", probability=0.3)], avg_logprob=-1.6, compression_ratio=1.2),
            ]), NS(language="zh")

    monkeypatch.setattr(faster_whisper, "WhisperModel", Model)
    res = transcribe({"audio": str(wav), "workspace": str(tmp_path), "stt": {"model": "fixture", "device": "cpu"}})
    assert res["segments"][0]["source_text"] == "模糊词"
    assert res["segments"][0]["warnings"]
    assert res["stt_auto_fixed"] == {"attempted": 1, "fixed": 0, "ids": []}


def test_manual_translate_pipeline_auto_repairs_uncertain_segments(media, job_factory, monkeypatch):
    from core import speech_pipeline
    from core.segments import Segment

    calls = []
    monkeypatch.setattr("core.ocr_subtitles.available", lambda: False)
    def worker(config, *args):
        calls.append((config["action"], bool(config.get("is_repair_clip"))))
        if config["action"] == "stt" and config.get("is_repair_clip"):
            return {"language": "zh", "segments": [asdict(Segment("c1", 0, 500, "请马上关灯"))]}
        if config["action"] == "stt":
            return {"language": "zh", "segments": [
                asdict(Segment("s1", 0, 300, "大家好")),
                asdict(Segment("s2", 300, 600, "青马关等")),
            ]}
        if config["action"] == "translate":
            return {"segments": [
                asdict(Segment("s1", 0, 300, "大家好", "Chào mọi người")),
                asdict(Segment("s2", 300, 600, "青马关等", "[không rõ lời gốc]")),
            ]}
        if config["action"] == "repair_translate":
            target = next(r for r in config["segments"] if r["id"] == "s2")
            assert target["source_text"] == "请马上关灯"
            return {"segments": [{**target, "translated_text": "Hãy tắt đèn ngay", "warnings": []}]}
        raise AssertionError(config["action"])

    monkeypatch.setattr(speech_pipeline, "speech_worker", worker)
    repo, workspaces, job = job_factory(media, mode="translate", cloud_consent=True,
                                        stt={"model": "local", "device": "cpu"},
                                        translation={"provider": "gemini", "model": "gemini-3.5-flash-lite"})
    output = run_job(repo, workspaces, job, CancellationToken())
    assert calls == [("stt", False), ("translate", False), ("stt", True), ("repair_translate", False)]
    exported = json.loads(output.read_text(encoding="utf-8"))["segments"]
    assert exported[1]["source_text"] == "请马上关灯"
    assert exported[1]["translated_text"] == "Hãy tắt đèn ngay"
    # Artifact input_hash stays synchronized with the repaired transcript.json so resuming won't re-translate.
    stt_art = repo.artifact(job, "transcript")
    tr_art = repo.artifact(job, "translation")
    assert tr_art["input_hash"] == stt_art["content_hash"]
