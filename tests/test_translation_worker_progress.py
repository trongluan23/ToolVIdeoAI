import json
import sys
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from core.segments import Segment
from utils.common import CancellationToken, StudioError, atomic_json


@pytest.mark.parametrize("stall", [False, True])
@pytest.mark.parametrize("action", ["translate", "stt"])
def test_translation_timeout_tracks_inactivity_not_whole_runtime(tmp_path, monkeypatch, stall, action):
    from core import speech_pipeline
    from workers.process import run_process
    result = tmp_path / "result.json"
    if stall:
        code = "import time,json; print(json.dumps({'stage':'translate'}),flush=True); time.sleep(2)"
    else:
        code = "import time,json; from pathlib import Path; " + \
               "[(print(json.dumps({'stage':'translate'}),flush=True),time.sleep(.12)) for _ in range(6)]; " + \
               "Path(" + repr(str(result)) + ").write_text('{}')"
    def execute(args, token, **kwargs):
        return run_process([sys.executable, "-c", code], token, **kwargs)
    monkeypatch.setattr(speech_pipeline, "run_process", execute)
    args = ({"action": action, "stt": {"ocr": True}, "result": str(result)}, tmp_path, CancellationToken(), SimpleNamespace(timeout=.3), lambda e: None)
    if stall:
        with pytest.raises(StudioError) as error:
            speech_pipeline.speech_worker(*args)
        assert error.value.code == "timeout"
    else:
        assert speech_pipeline.speech_worker(*args) == {}


def test_worker_exports_partial_before_failure_and_resumes(tmp_path, monkeypatch):
    from workers import speech
    import providers.translation
    transcript = [asdict(Segment(f"s{i}", i * 1000, i * 1000 + 900, "你好")) for i in range(3)]
    request = tmp_path / "translate-request.json"
    output = tmp_path / "export.partial.json"
    final = tmp_path / "translation.json"
    atomic_json(request, {"action": "translate", "workspace": str(tmp_path), "result": str(final), "partial_export": str(output),
                          "segments": transcript, "translation": {"provider": "test", "model": "test", "batch_size": 1}})
    monkeypatch.setattr(speech.sys, "argv", ["worker", str(request)])
    class Translator:
        def __init__(self, fail):
            self.fail, self.calls = fail, []
        def translate(self, batch, *args):
            self.calls.append(batch[0]["id"])
            if self.fail and len(self.calls) == 2:
                class Denied(Exception):
                    status_code = 403
                raise Denied()
            return json.dumps({"segments": [{"id": s["id"], "translated_text": "Xin chào"} for s in batch]})
        def close(self):
            pass
    first = Translator(True)
    monkeypatch.setattr(providers.translation, "make_translator", lambda *args: first)
    assert speech.main() == 1
    assert json.loads(output.read_text(encoding="utf-8"))["completed_segments"] == 1
    assert not final.exists()
    second = Translator(False)
    monkeypatch.setattr(providers.translation, "make_translator", lambda *args: second)
    assert speech.main() == 0
    assert second.calls == ["s1", "s2"]
    assert len(json.loads(final.read_text(encoding="utf-8"))["segments"]) == 3
