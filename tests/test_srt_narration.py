import json
import math
import shutil
import struct
import wave
from dataclasses import asdict

import pytest

from core.narration import prepare_narration, active_speech_text, recover_remote_id
from core.pipeline import run_job
from core.segments import Segment
from core.srt import build_srt, write_srt
from core.speech_pipeline import save_review
from utils.common import atomic_json, sha256, CancellationToken, Cancelled, StudioError

SETTINGS = {"voice_id": "vbee:fixture", "speed": 1.3}


def audio(path, duration=0.95, silent_tail=False):
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        output.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(i * 2 * math.pi * 440 / 48000)))
                                    if (0.1 <= i / 48000 < 0.35 or 0.65 <= i / 48000 < (0.9 if silent_tail else duration)) else b"\0\0"
                                    for i in range(round(duration * 48000))))


class Speech:
    def __init__(self, path):
        self.path, self.calls = path, []
        self.cancel = self.unknown = False
        self.downloads = 0

    def submit(self, text, settings):
        self.calls.append((text, settings.copy()))
        if self.unknown:
            raise StudioError("ai33_network", "unknown fixture submission")
        return "srt-task"

    def poll(self, remote):
        assert remote == "srt-task"
        if self.cancel:
            self.cancel = False
            raise Cancelled()
        return {"status": "done", "metadata": {"audio_url": "https://cdn.example/srt.wav"}}

    def download(self, url, path, *args):
        self.downloads += 1
        shutil.copyfile(self.path, path)


@pytest.fixture
def srt_job(media, job_factory, tmp_path, monkeypatch):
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
    wav = tmp_path / "provider.wav"
    audio(wav)
    client = Speech(wav)
    monkeypatch.setattr("core.srt_narration.LazyAI33", lambda: client)
    return repo, workspace, job, rows, client


def test_srt_serialization_strict_parser_and_limits(tmp_path):
    rows = [asdict(Segment("stable-id", 3600123, 3601456, "source", "Xin\n\nchào"))]
    text = build_srt(rows)
    assert text == "1\n01:00:00,123 --> 01:00:01,456\nXin chào\n"
    path = tmp_path / "dịch 中文.srt"
    write_srt(path, text)
    assert path.read_bytes() == text.encode("utf-8")
    with pytest.raises(StudioError, match="5 giờ"):
        build_srt([asdict(Segment("s", 0, 18000001, "source", "x"))])
    with pytest.raises(StudioError):
        build_srt([asdict(Segment("s", 0, 1000, "source", "x" * 999990))])
    with pytest.raises(StudioError) as error:
        build_srt([asdict(Segment("s1", 0, 1000, "source", "x")), asdict(Segment("s2", 900, 2000, "source", "y"))])
    assert error.value.code == "srt_overlap"


def test_srt_is_sent_intact_in_official_text_field(monkeypatch):
    from providers.ai33 import AI33
    client = AI33("test-key")
    calls = []
    monkeypatch.setattr(client, "request_json", lambda *args: calls.append(args) or {"task_id": "srt-task"})
    text = build_srt([asdict(Segment("s", 500, 1500, "source", "Xin chào"))])
    assert client.submit(text, {"voice_id": "vbee:fixture", "speed": 1.0}) == "srt-task"
    assert calls == [("POST", "/v3/text-to-speech", {"text": text, "voice_id": "vbee:fixture", "speed": 1.0})]


def test_one_srt_request_export_preview_and_whole_file_cache(srt_job):
    repo, workspace, job, rows, client = srt_job
    prepare_narration(repo, workspace, job, SETTINGS)
    config = json.loads(repo.get(job)["config_json"])
    assert config["tts_mode"] == "srt" and config["tts"]["speed"] == 1
    run_job(repo, workspace, job, CancellationToken())
    assert len(client.calls) == 1
    assert client.calls[0][0] == build_srt(rows)
    exported = repo.artifact(job, "narration_srt")
    from pathlib import Path
    output_root = Path(config["output_dir"])
    assert Path(exported["path"]).parent == output_root / "transcripts"
    assert Path(repo.artifact(job,"dubbed_audio")["path"]).parent == output_root / "audio"
    assert Path(repo.artifact(job,"preview")["path"]).parent == output_root / "previews"
    assert not (output_root / "audio" / f"{job}.timeline.wav").exists()  # No duplicate of the tts artifact.
    assert not list(workspace.owned(job).glob("narration-cache/*/audio.bin"))  # Raw download dropped after decode.
    assert exported["input_hash"] == repo.artifact(job, "translation")["content_hash"]
    assert open(exported["path"], encoding="utf-8").read() == client.calls[0][0]
    with wave.open(repo.artifact(job, "tts")["path"], "rb") as wav:
        assert wav.getnframes() == 48000
        assert not any(wav.readframes(4000))  # Provider leading silence survives.
    report = json.loads((workspace.owned(job) / "narration-timeline.json").read_text(encoding="utf-8"))
    assert report["synchronized_to_video"] and report["timing_source"] == "provider_srt"
    assert report["audio_qa"]["clipped_samples"] == 0
    assert "actual_end_ms" not in report["segments"][0]
    assert repo.artifact(job, "preview")
    prepare_narration(repo, workspace, job, SETTINGS)
    run_job(repo, workspace, job, CancellationToken())
    assert len(client.calls) == client.downloads == 1


def test_srt_cancel_and_uncertain_submit_never_resubmit(srt_job):
    repo, workspace, job, rows, client = srt_job
    client.unknown = True
    prepare_narration(repo, workspace, job, SETTINGS)
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken())
    assert error.value.code == "ai33_network"
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken())
    assert error.value.code == "tts_submission_unknown"
    assert len(client.calls) == 1
    assert active_speech_text(repo, workspace, job) == build_srt(rows)
    recover_remote_id(repo, workspace, job, "srt-task")
    client.cancel = True
    with pytest.raises(Cancelled):
        run_job(repo, workspace, job, CancellationToken())
    run_job(repo, workspace, job, CancellationToken())
    assert len(client.calls) == 1


def test_edit_srt_invalidates_output_and_regenerates_whole_file(srt_job):
    repo, workspace, job, rows, client = srt_job
    prepare_narration(repo, workspace, job, SETTINGS)
    run_job(repo, workspace, job, CancellationToken())
    rows[0]["translated_text"] = "Một lần nữa"
    save_review(repo, workspace, job, rows)
    assert repo.artifact(job, "preview") is None
    assert repo.artifact(job, "narration_srt") is None
    prepare_narration(repo, workspace, job, SETTINGS)
    run_job(repo, workspace, job, CancellationToken())
    assert len(client.calls) == 2
    assert "Một lần nữa" in client.calls[1][0] and "Hai" in client.calls[1][0]


@pytest.mark.parametrize("duration,code", [(0.2, "srt_audio_duration"), (1.1, "srt_audio_overflow")])
def test_wrong_srt_output_never_publishes_or_cuts_speech(srt_job, duration, code):
    repo, workspace, job, rows, client = srt_job
    audio(client.path, duration)
    prepare_narration(repo, workspace, job, SETTINGS)
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken())
    assert error.value.code == code
    assert repo.artifact(job, "preview") is None
    assert len(client.calls) == 1


def test_srt_only_silent_codec_tail_can_be_removed(srt_job):
    repo, workspace, job, rows, client = srt_job
    audio(client.path, 1.1, silent_tail=True)
    prepare_narration(repo, workspace, job, SETTINGS)
    run_job(repo, workspace, job, CancellationToken())
    report = json.loads((workspace.owned(job) / "narration-timeline.json").read_text(encoding="utf-8"))
    assert report["trimmed_silent_tail_frames"] > 0


def test_remix_original_uses_existing_voice_without_ai33(srt_job):
    from core.remix import prepare_remix
    repo, workspace, job, rows, client = srt_job
    prepare_narration(repo, workspace, job, SETTINGS)
    run_job(repo, workspace, job, CancellationToken())
    assert len(client.calls) == 1
    voice_hash = repo.artifact(job, "tts")["content_hash"]
    prepare_remix(repo, workspace, job, {"enabled": True, "source": "original", "gain": 1})
    run_job(repo, workspace, job, CancellationToken())
    assert len(client.calls) == 1
    assert repo.artifact(job, "tts")["content_hash"] == voice_hash
    report = json.loads((workspace.owned(job) / "narration-timeline.json").read_text(encoding="utf-8"))
    assert report["original_audio_in_preview"] and report["local_remix"]
    assert report["audio_qa"]["background_source"] == "original"
    prepare_remix(repo, workspace, job, {"enabled": True, "source": "original", "gain": 0.7})
    run_job(repo, workspace, job, CancellationToken())
    assert len(client.calls) == 1


def test_remix_keeps_selected_subtitle_region_without_generating_voice(srt_job):
    from core.remix import prepare_remix
    from core.region_subtitles import prepare_region_subtitles
    repo, workspace, job, rows, client = srt_job
    prepare_narration(repo,workspace,job,SETTINGS)
    run_job(repo,workspace,job,CancellationToken())
    voice_hash = repo.artifact(job,"tts")["content_hash"]
    region = {"x":.1,"y":.65,"w":.8,"h":.35}
    prepare_region_subtitles(repo,workspace,job,region,mask_mode="black",crop_top=10,crop_bottom=10)
    run_job(repo,workspace,job,CancellationToken())
    prepare_remix(repo,workspace,job,{"enabled":True,"source":"original","gain":1})
    result = run_job(repo,workspace,job,CancellationToken())
    assert len(client.calls) == 1 and repo.artifact(job,"tts")["content_hash"] == voice_hash
    plan = json.loads(repo.get(job)["config_json"])["region_subtitles"]
    assert plan["enabled"] and plan["region"] == region
    assert plan['mask_mode']=='black' and plan['crop_top']==10 and plan['crop_bottom']==10
    report = json.loads((workspace.owned(job)/"region-subtitles/report.json").read_text(encoding="utf-8"))
    assert report["preview"] == str(result)
    assert report["audio_hash"] == repo.artifact(job,"dubbed_audio")["content_hash"]


def test_approve_without_text_changes_keeps_revised_preview(srt_job):
    repo, workspace, job, rows, client = srt_job
    prepare_narration(repo, workspace, job, SETTINGS)
    run_job(repo, workspace, job, CancellationToken())
    previous = repo.artifact(job, "preview")["content_hash"]
    save_review(repo, workspace, job, rows, approve=True)
    assert repo.artifact(job, "preview")["content_hash"] == previous
    assert repo.artifact(job, "preview")["input_hash"] == repo.artifact(job, "translation")["content_hash"]
    assert len(client.calls) == 1


def test_duplicate_starts_rejected_before_generation(srt_job):
    repo, workspace, job, rows, client = srt_job
    rows[1]["start_ms"] = rows[0]["start_ms"]
    path = workspace.owned(job) / "translation.json"
    atomic_json(path, {"segments": rows})
    repo.save_artifact(job, "translation", path, "input", "config", sha256(path))
    with pytest.raises(StudioError):
        prepare_narration(repo, workspace, job, SETTINGS)
        run_job(repo, workspace, job, CancellationToken())
    assert client.calls == []


def test_change_music_gain_reuses_voice_cache(srt_job):
    from core.background import MODEL_CONFIG
    from core.pipeline import config_hash
    repo, workspace, job, rows, client = srt_job
    background = workspace.owned(job) / "no_vocals.wav"
    audio(background, 1.0)
    source = workspace.owned(job) / "source.mp4"
    repo.save_artifact(job, "background", background, sha256(source), config_hash(MODEL_CONFIG), sha256(background))
    mix = {"enabled": True, "gain": 0.1, "ducking": True}
    prepare_narration(repo, workspace, job, SETTINGS, mix=mix)
    run_job(repo, workspace, job, CancellationToken())
    mix["gain"] = 0.3
    prepare_narration(repo, workspace, job, SETTINGS, mix=mix)
    run_job(repo, workspace, job, CancellationToken())
    assert len(client.calls) == 1
    report = json.loads((workspace.owned(job) / "narration-timeline.json").read_text(encoding="utf-8"))
    assert report["audio_qa"]["background_mixed"] and report["audio_qa"]["background_gain"] == 0.3
    assert not list((workspace.owned(job) / "mix").glob("*/*.wav")) if (workspace.owned(job) / "mix").exists() else True


def test_background_preflight_stops_before_paid_voice_request(srt_job, monkeypatch):
    repo, workspace, job, rows, client = srt_job
    prepare_narration(repo, workspace, job, SETTINGS, mix={"enabled": True})
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken())
    assert error.value.code == "background_consent"
    import core.background as background
    monkeypatch.setattr(background.importlib.util, "find_spec", lambda name: None)
    prepare_narration(repo, workspace, job, SETTINGS, mix={"enabled": True, "allow_model_download": True})
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken())
    assert error.value.code == "missing_demucs"
    assert client.calls == []


def test_legacy_tts_mode_asks_to_regenerate(srt_job):
    repo, workspace, job, rows, client = srt_job
    prepare_narration(repo, workspace, job, SETTINGS)
    config = json.loads(repo.get(job)["config_json"])
    config["tts_mode"] = "continuous"
    with repo.db:
        repo.db.execute("UPDATE jobs SET config_json=? WHERE id=?", (json.dumps(config), job))
    with pytest.raises(StudioError) as error:
        run_job(repo, workspace, job, CancellationToken())
    assert error.value.code == "tts_mode_legacy" and client.calls == []


def test_adding_narration_preserves_existing_subtitles_via_fast_video_copy(srt_job):
    from core.region_subtitles import prepare_region_subtitles
    repo, workspace, job, rows, client = srt_job
    region = {"x": .1, "y": .65, "w": .8, "h": .35}
    prepare_region_subtitles(repo, workspace, job, region, mask_mode="black")
    captioned = run_job(repo, workspace, job, CancellationToken())
    assert captioned.is_file()
    prepare_narration(repo, workspace, job, SETTINGS)
    narrated = run_job(repo, workspace, job, CancellationToken())
    assert narrated.is_file() and ".captions-" in narrated.name
    report = json.loads((workspace.owned(job) / "region-subtitles/report.json").read_text(encoding="utf-8"))
    assert report["preview"] == str(narrated)
    assert report["video_encoder"] == "copy"
    assert report["audio_hash"] == repo.artifact(job, "dubbed_audio")["content_hash"]
