import json
import math
import shutil
import struct
import wave
from dataclasses import asdict
from pathlib import Path

import pytest

from core.narration import prepare_narration, cache_paths, translation_input, recover_remote_id
from core.pipeline import run_job
from core.segments import Segment
from providers.ai33 import AI33, audio_url
from storage.repository import Repository
from storage.workspace import Workspace
from utils.common import CancellationToken, Cancelled, StudioError, atomic_json, sha256
from utils.config import Limits

SETTINGS = {"provider": "ai33", "voice_id": "vbee:fixture-voice", "speed": 1.0}


@pytest.fixture
def narration_job(tmp_path):
    workspace = Workspace(tmp_path / "studio")
    repo = Repository(workspace.root / "studio.db")
    job, folder = workspace.create()
    config = {"mode": "translate", "translation": {"provider": "gemini", "model": "fixture"},
              "limits": asdict(Limits(min_free_bytes=1)), "output_dir": str(tmp_path / "thuyết minh 中文"), "cloud_consent": True}
    repo.create(job, None, "not-required.mp4", config, folder)
    repo.update(job, "running")
    repo.update(job, "completed")
    path = folder / "translation.json"
    atomic_json(path, {"segments": [asdict(Segment("s1", 0, 1200, "你好", "Xin chào"))]})
    repo.save_artifact(job, "translation", path, "input", "config", sha256(path))
    audio = tmp_path / "fixture.wav"
    with wave.open(str(audio), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i * 2 * math.pi * 440 / 8000))) for i in range(8000)))
    yield repo, workspace, job, audio
    repo.close()


class FakeAI33:
    def __init__(self, audio):
        self.audio, self.submissions, self.polls, self.downloads = audio, 0, 0, 0
        self.cancel_once = False

    def submit(self, text, settings):
        self.submissions += 1
        assert text == "Xin chào"
        assert settings == SETTINGS
        return "remote-fixture-id"

    def poll(self, remote):
        self.polls += 1
        assert remote == "remote-fixture-id"
        if self.cancel_once:
            self.cancel_once = False
            raise Cancelled()
        return {"status": "completed", "metadata": {"audio_url": "https://cdn.example/audio"}}

    def download(self, url, destination, token, limits):
        self.downloads += 1
        shutil.copyfile(self.audio, destination)


def install_fake(monkeypatch, audio):
    fake = FakeAI33(audio)
    monkeypatch.setattr("core.narration.AI33", lambda key: fake)
    monkeypatch.setattr("storage.credentials.get_key", lambda provider: "fixture-key")
    return fake


def test_ai33_public_request_contract_and_no_key_on_download_host(monkeypatch):
    client = AI33("secret-never-serialize")
    calls = []
    monkeypatch.setattr(client, "request_json", lambda *args: calls.append(args) or {"task_id": "task-123"})
    assert client.submit("Xin chào", SETTINGS) == "task-123"
    assert calls == [("POST", "/v3/text-to-speech", {"text": "Xin chào", "voice_id": SETTINGS["voice_id"], "speed": 1.0})]
    sent = []
    class Connection:
        def __init__(self, *a, **kw): pass
        def request(self, *args): sent.append(args)
        def getresponse(self): return object()
        def close(self): pass
    monkeypatch.setattr("providers.ai33.PublicHTTPS", Connection)
    client._request("GET", "https://cdn.example/audio?signature=fixture")
    assert "xi-api-key" not in sent[-1][3]
    with pytest.raises(StudioError):
        client._request("GET", "https://cdn.example/audio", authenticated=True)
    with pytest.raises(StudioError):
        client._request("GET", "http://127.0.0.1/audio")


def test_unknown_response_does_not_claim_success():
    assert audio_url({"status": "processing"}) is None
    with pytest.raises(StudioError, match="audio_url"):
        audio_url({"status": "completed"})
    with pytest.raises(StudioError):
        audio_url({"status": "failed", "error": "potential sensitive response"})


def test_ai33_live_done_shape_and_intermediate_labels(monkeypatch):
    # Sanitized shape observed by GET on an accepted AI33 task; no user text or URL token.
    done = {"id": "605c3358-f440-4c87-9813-90c40c86c8b8", "status": "done", "progress": 100,
            "metadata": {"v3": {"provider": "vbee", "raw_voice_id": "fixture"}, "audio_url": "https://cdn.ai33.pro/fixture.wav"}}
    assert audio_url(done) == "https://cdn.ai33.pro/fixture.wav"
    for status in ("doing", "created", "in-progress", "new_intermediate_label"):
        assert audio_url({"id": done["id"], "status": status, "progress": 12}) is None
    client = AI33("fixture-key")
    monkeypatch.setattr(client, "request_json", lambda *a: {"data": done})
    assert client.poll(done["id"]) == done
    with pytest.raises(StudioError, match="mã xử lý khác"):
        client.poll("another-task")


def test_status_checkpoint_never_contains_text_or_signed_url():
    from providers.ai33 import status_summary
    value = {"status": "doing", "progress": 12, "text": "private narration", "metadata": {"audio_url": "https://cdn.ai33.pro/file?token=SECRET"}}
    assert status_summary(value) == {"status": "doing", "progress": 12}


def _speech(workspace, job, token=None):
    from core.narration import speech_audio
    return speech_audio(workspace.owned(job), "Xin chào", SETTINGS, token or CancellationToken(), Limits(min_free_bytes=1), lambda e: None, poll_interval=0)


def test_cancel_resume_reuses_remote_id_and_cached_wav(narration_job, monkeypatch):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg required")
    repo, workspace, job, audio = narration_job
    fake = install_fake(monkeypatch, audio)
    fake.cancel_once = True
    with pytest.raises(Cancelled):
        _speech(workspace, job)
    wav, checkpoint = _speech(workspace, job)
    assert fake.submissions == 1 and fake.downloads == 1
    with wave.open(str(wav), "rb") as stream:
        assert stream.getframerate() == 48000 and stream.getnchannels() == 1
        samples = struct.unpack("<" + "h" * stream.getnframes(), stream.readframes(stream.getnframes()))
        assert max(abs(n) for n in samples) < 32767
    assert not (wav.parent / "audio.bin").exists()
    monkeypatch.setattr("storage.credentials.get_key", lambda *a: pytest.fail("valid WAV cache must not need API key"))
    monkeypatch.setattr("core.narration.AI33", lambda key: pytest.fail("valid WAV cache must not create a client"))
    assert _speech(workspace, job)[1]["wav_hash"] == checkpoint["wav_hash"]
    assert fake.submissions == 1 and fake.downloads == 1


def test_uncertain_submit_blocks_duplicate_charge_and_can_recover(narration_job, monkeypatch):
    repo, workspace, job, audio = narration_job
    fake = install_fake(monkeypatch, audio)
    calls = []
    def submit(*args):
        calls.append(1)
        raise StudioError("ai33_network", "connection lost")
    fake.submit = submit
    with pytest.raises(StudioError) as error:
        _speech(workspace, job)
    assert error.value.code == "ai33_network"
    with pytest.raises(StudioError) as error:
        _speech(workspace, job)
    assert error.value.code == "tts_submission_unknown"
    assert len(calls) == 1
    prepare_narration(repo, workspace, job, SETTINGS)
    repo.update(job, "cancelled")
    recover_remote_id(repo, workspace, job, "remote-fixture-id")
    from core.narration import active_speech_text
    _, checkpoint = cache_paths(workspace.owned(job), active_speech_text(repo, workspace, job), SETTINGS, input_format="srt")
    assert json.loads(checkpoint.read_text())["task_id"] == "remote-fixture-id"


def test_definitive_auth_rejection_can_retry_after_key_fix(narration_job, monkeypatch):
    repo, workspace, job, audio = narration_job
    fake = install_fake(monkeypatch, audio)
    calls = []
    def rejected(*args):
        calls.append(1)
        raise StudioError("ai33_auth", "Invalid key")
    fake.submit = rejected
    for _ in range(2):
        with pytest.raises(StudioError) as error:
            _speech(workspace, job)
        assert error.value.code == "ai33_auth"
    assert len(calls) == 2


def test_changed_or_incomplete_translation_never_submits(narration_job, monkeypatch):
    repo, workspace, job, audio = narration_job
    fake = install_fake(monkeypatch, audio)
    prepare_narration(repo, workspace, job, SETTINGS)
    path = workspace.owned(job) / "translation.json"
    path.write_text("{}")
    with pytest.raises(StudioError):
        run_job(repo, workspace, job, CancellationToken())
    assert fake.submissions == 0
