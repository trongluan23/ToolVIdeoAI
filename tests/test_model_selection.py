import json
from types import SimpleNamespace as NS

import pytest
from utils.common import StudioError


def test_change_model_keeps_transcript_and_does_not_run_job(job_factory, tmp_path):
    repo, workspaces, job = job_factory(tmp_path / "source.mp4", mode="translate", cloud_consent=True,
                                        translation={"provider": "gemini", "model": "gemini-2.5-flash"})
    repo.update(job, "running")
    repo.update(job, "failed")
    for name in ("transcript", "translation", "tts", "subtitles", "render"):
        repo.save_artifact(job, name, "path", "input", "config", "content")
    repo.change_translation_model(job, "gemini", "gemini-3.5-flash-lite")
    changed = repo.get(job)
    assert changed["status"] == "failed"
    assert json.loads(changed["config_json"])["translation"]["model"] == "gemini-3.5-flash-lite"
    assert repo.artifact(job, "transcript")
    assert all(repo.artifact(job, stage) is None for stage in ("translation", "tts", "subtitles", "render"))
    with pytest.raises(StudioError) as error:
        repo.change_translation_model(job, "openai", "another-model")
    assert error.value.code == "provider_mismatch"
    repo.update(job, "running")
    with pytest.raises(StudioError) as error:
        repo.change_translation_model(job, "gemini", "another-model")
    assert error.value.code == "model_change_state"


def test_model_catalog_uses_no_generation(tmp_path, monkeypatch):
    from scripts import check_provider
    from google import genai
    calls = []
    class Client:
        def __init__(self, **kwargs):
            self.models = NS(list=self.list_models)
        def list_models(self):
            calls.append("list")
            return iter([NS(name="models/gemini-3.5-flash-lite", supported_actions=["generateContent"]),
                         NS(name="models/embedding", supported_actions=["embedContent"])])
        def close(self):
            calls.append("close")
    monkeypatch.setattr(genai, "Client", Client)
    monkeypatch.setattr(check_provider, "get_key", lambda provider: "fake-for-test")
    report = tmp_path / "catalog.json"
    monkeypatch.setattr(check_provider.sys, "argv", ["check", "--provider", "gemini", "--list-models", "--report", str(report)])
    assert check_provider.main() == 0
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["available_models"] == ["gemini-3.5-flash-lite"]
    assert data["generation_called"] is False and calls == ["list", "close"]
    assert "fake-for-test" not in report.read_text(encoding="utf-8")


def test_update_limits_keeps_semantic_configuration(job_factory, tmp_path):
    from core.incremental_translation import translation_signature
    repo, workspaces, job = job_factory(tmp_path / "sample.mp4", mode="translate", translation={"provider": "gemini", "model": "model", "target": "vi"})
    repo.update(job, "running")
    repo.update(job, "failed")
    original = json.loads(repo.get(job)["config_json"])["translation"]
    repo.change_translation_limits(job, {"batch_size": 2, "max_words": 100, "max_chars": 1000, "max_output_tokens": 2048})
    changed = json.loads(repo.get(job)["config_json"])["translation"]
    assert translation_signature(original) == translation_signature(changed)
    assert changed["_legacy_configs"][0] == original
