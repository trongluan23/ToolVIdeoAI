import json
import math
import shutil
import struct
import sys
import wave
from dataclasses import asdict
from pathlib import Path

import pytest

from core.narration import prepare_narration, recover_remote_id
from core.pipeline import run_job
from core.segments import Segment
from core.speech_pipeline import save_review
from storage.narration_settings import validate_settings, save_settings, load_settings
from utils.common import atomic_json, sha256, CancellationToken, StudioError

VIENEU = {"provider": "vieneu", "voice_id": "Mai Anh", "device": "cpu"}
FAKE_PACKAGE = '''
import os
import numpy as np


class Vieneu:
    sample_rate = 48000

    def __init__(self, backend="auto", device="auto", **kwargs):
        if os.environ.get("HF_HUB_OFFLINE") == "1" and os.environ.get("FAKE_VIENEU_MISSING") == "1":
            raise OSError("We have no connection or you passed local_files_only")
        self.backend = backend

    def list_preset_voices(self):
        return [("Hải Đăng (Bắc)", "Hải Đăng"), ("Mai Anh", "Mai Anh")]

    def infer(self, text, voice=None, **kwargs):
        seconds = 0.05 * len(text)
        t = np.arange(round(seconds * 48000)) / 48000
        return (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
'''


def tone(path, seconds):
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        output.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i * 2 * math.pi * 330 / 48000)))
                                    for i in range(round(seconds * 48000))))


class FakeSynth:
    """Stands in for the VieNeu subprocess: clip length comes from the `durations` map by text."""
    def __init__(self, durations):
        self.durations, self.calls = durations, []

    def __call__(self, items, settings, workspace, folder, token, limits, progress, *, allow_download):
        self.calls.append(([item["text"] for item in items], settings["voice_id"], allow_download))
        for item in items:
            tone(item["path"], self.durations.get(item["text"], 0.2))
        return []


@pytest.fixture
def vieneu_job(media, job_factory, monkeypatch):
    repo, workspace, job = job_factory(media, mode="translate", cloud_consent=True, translation={"provider": "gemini", "model": "fixture"})
    directory = workspace.owned(job)
    source = directory / "source.mp4"
    shutil.copyfile(media, source)
    repo.save_artifact(job, "source", source, "input", "config", sha256(source))
    rows = [asdict(Segment("s1", 100, 400, "一", "Một")), asdict(Segment("s2", 650, 950, "二", "Hai"))]
    path = directory / "translation.json"
    atomic_json(path, {"segments": rows})
    repo.save_artifact(job, "translation", path, "input", "config", sha256(path))
    repo.update(job, "running")
    repo.update(job, "completed")
    synth = FakeSynth({})
    monkeypatch.setattr("core.vieneu_narration.synthesize", synth)
    return repo, workspace, job, rows, synth


def frames(path):
    with wave.open(str(path), "rb") as stream:
        return stream.readframes(stream.getnframes())


def test_settings_keep_ai33_default_and_validate_vieneu(tmp_path):
    assert validate_settings({"voice_id": "vbee:x", "speed": 1.0})["provider"] == "ai33"
    assert validate_settings({"provider": "vieneu"}) == {"provider": "vieneu", "voice_id": "Hải Đăng", "speed": 1.0, "device": "auto"}
    assert validate_settings({"provider": "vieneu", "voice_id": "  Mai   Anh ", "device": "auto"})["voice_id"] == "Mai Anh"
    for bad in ({"provider": "edge"}, {"provider": "vieneu", "device": "tpu"}, {"provider": "vieneu", "voice_id": "a\nb"}):
        with pytest.raises(StudioError):
            validate_settings(bad)

    class Root:
        root = tmp_path
    save_settings(Root, {**VIENEU, "mix": {}})
    assert load_settings(Root) == {**VIENEU, "speed": 1.0}


def test_vieneu_places_each_sentence_at_its_timestamp(vieneu_job):
    repo, workspace, job, rows, synth = vieneu_job
    prepare_narration(repo, workspace, job, VIENEU)
    config = json.loads(repo.get(job)["config_json"])
    assert config["tts_mode"] == "timeline" and config["tts_allow_model_download"] is False
    run_job(repo, workspace, job, CancellationToken())
    assert repo.get(job)["status"] == "completed"
    assert synth.calls == [(["Một", "Hai"], "Mai Anh", False)]
    data = frames(repo.artifact(job, "tts")["path"])
    assert len(data) == 48000 * 2
    assert not any(data[:4800 * 2])                    # silence before 100 ms
    assert any(data[4800 * 2:5000 * 2])                # first sentence starts at 100 ms
    assert not any(data[(4800 + 9600) * 2:31200 * 2])  # 200 ms clip ends, gap until 650 ms
    assert any(data[31200 * 2:31400 * 2])              # second sentence starts at 650 ms
    report = json.loads((workspace.owned(job) / "narration-timeline.json").read_text(encoding="utf-8"))
    assert report["synchronized_to_video"] and report["timing_source"] == "local_segment"
    assert [s["start_ms"] for s in report["segments"]] == [100, 650]
    assert repo.artifact(job, "preview") and repo.artifact(job, "dubbed_audio")


def test_vieneu_reuses_unchanged_sentences_after_edit(vieneu_job):
    repo, workspace, job, rows, synth = vieneu_job
    prepare_narration(repo, workspace, job, VIENEU)
    run_job(repo, workspace, job, CancellationToken())
    prepare_narration(repo, workspace, job, VIENEU)
    run_job(repo, workspace, job, CancellationToken())
    assert synth.calls[1][0] == []
    edited = [dict(rows[0]), {**rows[1], "translated_text": "Hai mươi"}]
    save_review(repo, workspace, job, edited)
    assert not repo.artifact(job, "tts")
    prepare_narration(repo, workspace, job, VIENEU)
    run_job(repo, workspace, job, CancellationToken())
    assert synth.calls[2][0] == ["Hai mươi"]
    prepare_narration(repo, workspace, job, {**VIENEU, "voice_id": "Hải Đăng"}, allow_model_download=True)
    run_job(repo, workspace, job, CancellationToken())
    assert synth.calls[3] == (["Một", "Hai mươi"], "Hải Đăng", True)


def test_long_sentence_is_sped_up_delays_next_then_flagged_never_cut(vieneu_job):
    repo, workspace, job, rows, synth = vieneu_job
    rows = [asdict(Segment("s1", 100, 200, "一", "Một")), asdict(Segment("s2", 250, 350, "二", "Hai")),
            asdict(Segment("s3", 900, 950, "三", "Ba"))]
    path = workspace.owned(job) / "translation.json"
    atomic_json(path, {"segments": rows})
    repo.save_artifact(job, "translation", path, "input", "config", sha256(path))
    synth.durations.update({"Một": 0.84, "Hai": 0.1, "Ba": 0.05})
    prepare_narration(repo, workspace, job, VIENEU)
    run_job(repo, workspace, job, CancellationToken())
    report = json.loads((workspace.owned(job) / "narration-timeline.json").read_text(encoding="utf-8"))
    first, second, third = report["segments"]
    assert first["tempo"] == 1.4 and 130 < first["overflow_ms"] < 170       # ends ~700 ms; s2 may wait until 550 ms
    assert second["actual_start_ms"] == 550 and second["delay_ms"] == 300
    assert third["actual_start_ms"] == 900 and third["delay_ms"] == 0 and third["tempo"] is None
    output = Path(json.loads(repo.get(job)["config_json"])["output_dir"])
    dubbed = json.loads((output / "transcripts" / f"{job}.dubbed_segments.json").read_text(encoding="utf-8"))["segments"]
    assert any("lấn sang câu sau" in w for w in dubbed[0]["warnings"])
    assert not any("lấn sang câu sau" in w for w in dubbed[1]["warnings"])
    assert any("lấn sang câu sau" in w for w in report["warnings"])


def test_model_silence_around_a_sentence_is_trimmed(tmp_path):
    from core.vieneu_narration import trim_clip, EDGE_PAD
    clip = tmp_path / "c.wav"
    with wave.open(str(clip), "wb") as output:
        output.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        output.writeframes(b"\0\0" * 9600 + b"".join(struct.pack("<h", int(8000 * math.sin(i * 2 * math.pi * 330 / 48000)))
                           for i in range(24000)) + b"\0\0" * 14400)
    with wave.open(str(trim_clip(clip, tmp_path)), "rb") as stream:
        assert abs(stream.getnframes() - (24000 + 2 * EDGE_PAD)) < 600


def test_speech_past_the_end_of_video_stops_the_job(vieneu_job):
    repo, workspace, job, rows, synth = vieneu_job
    synth.durations["Hai"] = 0.6   # 650 ms + 0.6 s / 1.3 runs past the 1 s video
    prepare_narration(repo, workspace, job, VIENEU)
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken())
    assert error.value.code == "vieneu_overflow"
    assert not repo.artifact(job, "tts") and not repo.artifact(job, "preview")


def test_vieneu_task_has_no_ai33_task_to_recover(vieneu_job):
    repo, workspace, job, rows, synth = vieneu_job
    prepare_narration(repo, workspace, job, VIENEU)
    repo.update(job, "running"); repo.update(job, "cancelled")
    with pytest.raises(StudioError) as error:
        recover_remote_id(repo, workspace, job, "task-1")
    assert error.value.code == "tts_provider"


def test_overlapping_clips_are_summed_not_truncated(tmp_path):
    from core.vieneu_narration import build_timeline
    from utils.config import Limits
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    tone(a, 0.2); tone(b, 0.2)
    out = tmp_path / "t.wav"
    build_timeline([(0, a), (4800, b)], 48000, out, CancellationToken(), Limits(min_free_bytes=1))
    data = frames(out)
    assert len(data) == 96000
    samples = struct.unpack(f"<{len(data) // 2}h", data)
    assert any(samples[4800:9600]) and any(samples[9600:14400]) and not any(samples[14400:])


@pytest.fixture
def fake_vieneu(tmp_path, monkeypatch):
    package = tmp_path / "fakepkgs" / "vieneu"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(FAKE_PACKAGE, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(package.parent))
    return package


def run_worker(workspace_root, tmp_path, items, *, voice="Mai Anh", allow=False):
    from core.vieneu_narration import synthesize
    from utils.config import Limits

    class Root:
        root = workspace_root
    events = []
    warnings = synthesize(items, {"voice_id": voice, "device": "cpu"}, Root, tmp_path, CancellationToken(),
                          Limits(min_free_bytes=1), events.append, allow_download=allow)
    return events, warnings


def test_worker_subprocess_writes_48k_clips(tmp_path, fake_vieneu):
    items = [{"id": "s1", "text": "Xin chào", "path": str(tmp_path / "a.wav")},
             {"id": "s2", "text": "Tạm biệt các bạn", "path": str(tmp_path / "b.wav")}]
    events, warnings = run_worker(tmp_path / "ws", tmp_path, items)
    assert warnings == []
    for item in items:
        with wave.open(item["path"], "rb") as stream:
            assert (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) == (48000, 1, 2)
            assert stream.getnframes() == round(0.05 * len(item["text"]) * 48000)
    assert [e["completed_segments"] for e in events if "completed_segments" in e] == [1, 2]
    assert not (tmp_path / "request.json").exists()


def test_worker_reports_missing_model_and_unknown_voice(tmp_path, fake_vieneu, monkeypatch):
    items = [{"id": "s1", "text": "Xin chào", "path": str(tmp_path / "a.wav")}]
    with pytest.raises(StudioError) as error:
        run_worker(tmp_path / "ws", tmp_path, items, voice="Không có")
    assert error.value.code == "tts_voice"
    monkeypatch.setenv("FAKE_VIENEU_MISSING", "1")
    with pytest.raises(StudioError) as error:
        run_worker(tmp_path / "ws", tmp_path, items)
    assert error.value.code == "vieneu_model_missing"
    run_worker(tmp_path / "ws", tmp_path, items, allow=True)   # download allowed → online → loads
    assert Path(items[0]["path"]).is_file()


def test_worker_without_package_explains_install(tmp_path, monkeypatch):
    if "vieneu" in sys.modules or __import__("importlib").util.find_spec("vieneu"):
        pytest.skip("vieneu is installed")
    with pytest.raises(StudioError) as error:
        run_worker(tmp_path / "ws", tmp_path, [{"id": "s1", "text": "a", "path": str(tmp_path / "a.wav")}])
    assert error.value.code == "missing_vieneu"


def test_last_sentence_waits_only_while_it_still_fits(vieneu_job):
    repo, workspace, job, rows, synth = vieneu_job
    synth.durations.update({"Một": 0.7, "Hai": 0.33})   # s1 ends ~700 ms; s2 (650 ms) fits only if it starts by ~765 ms
    prepare_narration(repo, workspace, job, VIENEU)
    run_job(repo, workspace, job, CancellationToken())
    report = json.loads((workspace.owned(job) / "narration-timeline.json").read_text(encoding="utf-8"))
    second = report["segments"][1]
    assert 0 < second["delay_ms"] < 300 and second["actual_start_ms"] * 48 + second["voice_frames"] <= 48000
