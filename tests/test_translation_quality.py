import json
from pathlib import Path
from dataclasses import asdict
from types import SimpleNamespace as NS

import pytest

from core.segments import Segment
from core.translation import translate_segments
from core.speech_pipeline import save_review
from core.narration import translation_input
from core.pipeline import run_job
from providers.translation import QUALITY_POLICY
from utils.common import atomic_json, sha256, CancellationToken, StudioError
from workers.speech import select_words


def test_decoder_corruption_is_flagged_and_micro_cues_keep_all_content():
    from workers.speech import merge_short_cues
    raw=select_words([NS(words=[],text="茅\ufffd",start=0,end=1)],0,0,2000,2000)
    assert raw[0]["warnings"]
    rows=[{"start_ms":0,"end_ms":100,"source_text":"他","warnings":["review"]},
          {"start_ms":100,"end_ms":1000,"source_text":"趴在地上"}]
    merged=merge_short_cues(rows)
    assert len(merged)==1 and merged[0]["source_text"]=="他趴在地上"
    assert merged[0]["start_ms"]==0 and merged[0]["end_ms"]==1000 and merged[0]["warnings"]==["review"]


def test_atomic_json_retries_transient_windows_file_lock(tmp_path,monkeypatch):
    import utils.common as common
    if common.os.name!="nt":pytest.skip("Windows file locking")
    original=common.os.replace
    attempts=[]
    def replace(src,dst):
        attempts.append(1)
        if len(attempts)<3:
            error=PermissionError("temporarily locked");error.winerror=5
            raise error
        original(src,dst)
    monkeypatch.setattr(common.os,"replace",replace)
    monkeypatch.setattr(common.time,"sleep",lambda seconds:None)
    atomic_json(tmp_path/"checkpoint.json",{"saved":True})
    assert len(attempts)==3 and json.loads((tmp_path/"checkpoint.json").read_text())["saved"]


def test_word_alignment_preserves_canonical_cjk_instead_of_replacement_characters():
    words=[NS(start=i*.2,end=(i+1)*.2,word=w,probability=.9) for i,w in enumerate(["茅","�","�","屋"])]
    rows=select_words([NS(words=words,text="茅草屋")],0,0,1000,1000)
    assert "".join(r["source_text"] for r in rows)=="茅草屋"


def test_context_includes_future_and_completed_translation(tmp_path):
    rows=[asdict(Segment(f"s{i}",i*1000,i*1000+900,f"台词{i}")) for i in range(4)]
    class Translator:
        def __init__(self):self.calls=[]
        def translate(self,batch,context,target,glossary):
            self.calls.append((batch,context))
            return json.dumps({"segments":[{"id":r["id"],"translated_text":"Lời "+r["id"]} for r in batch]})
    first=Translator()
    result=translate_segments(rows,first,{"batch_size":1,"quality_policy":QUALITY_POLICY},tmp_path,CancellationToken())
    assert any(r["id"]=="s1" and r["context_side"]=="after" for r in first.calls[0][1])
    assert any(r["id"]=="s0" and r["translated_text"]==result[0]["translated_text"] for r in first.calls[1][1])
    changed=[dict(r) for r in rows];changed[0]["source_text"]="新的上下文"
    second=Translator()
    translate_segments(changed,second,{"batch_size":1,"quality_policy":QUALITY_POLICY},tmp_path,CancellationToken())
    assert len(second.calls)==4


def test_long_recognition_is_split_without_losing_words_and_flags_uncertainty():
    words=[NS(start=i*.5,end=(i+1)*.5,word="字",probability=.4) for i in range(40)]
    rows=select_words([NS(words=words,avg_logprob=-.2,compression_ratio=1)],0,0,21000,21000)
    assert len(rows)>1 and "".join(r["source_text"] for r in rows)=="字"*40
    assert all(r["end_ms"]-r["start_ms"] <= 6000 for r in rows)
    assert all(r["warnings"] for r in rows)


def test_edit_original_and_retranscribe_backup_preserves_same_job(media,job_factory,monkeypatch):
    repo,w,j=job_factory(media,mode="translate",cloud_consent=False,stt={"model":"old"})
    folder=w.owned(j)
    source=folder/"source.mp4";source.write_bytes(media.read_bytes())
    repo.save_artifact(j,"source",source,"input","config",sha256(source))
    transcript=folder/"transcript.json"
    atomic_json(transcript,{"segments":[asdict(Segment("s1",100,900,"狗的事叫"))]})
    translated=folder/"translation.json"
    atomic_json(translated,{"segments":[asdict(Segment("s1",100,900,"狗的事叫","Tiếng kêu"))]})
    for stage,path in (("transcript",transcript),("translation",translated)):
        repo.save_artifact(j,stage,path,"input","config",sha256(path))
    repo.update(j,"running");repo.update(j,"completed")
    repo.prepare_recognition(j,{"model":"quality","language":"zh","device":"cpu","allow_model_download":False})
    cfg=json.loads(repo.get(j)["config_json"])
    assert (Path(cfg["recognition_backup"])/"translation.json").exists()
    assert repo.artifact(j,"translation")  # Until recognition succeeds, old results stay available.
    def worker(config,*args):
        result={"language":"zh","segments":[asdict(Segment("s1",100,900,"狗的视角"))]}
        atomic_json(config["result"],result)
        return result
    monkeypatch.setattr("core.speech_pipeline.speech_worker",worker)
    run_job(repo,w,j,CancellationToken())
    assert len(repo.list())==1 and not repo.artifact(j,"translation")
    rows=json.loads(transcript.read_text(encoding="utf-8"))["segments"]
    rows[0]["source_text"]="小狗的视角"
    save_review(repo,w,j,rows,approve=True)
    assert json.loads(transcript.read_text(encoding="utf-8"))["segments"][0]["source_text"]=="小狗的视角"


def test_recognize_again_same_model_runs_stt_and_uses_new_translation_generation(media, job_factory, monkeypatch):
    from core import speech_pipeline
    calls = []
    def worker(config, *args):
        calls.append(config["action"])
        if len(calls) == 2:
            assert config["recognition_generation"]
        return {"language": "zh", "segments": [asdict(Segment("s1", 100, 900, "你好"))]}
    monkeypatch.setattr(speech_pipeline, "speech_worker", worker)
    stt = {"model": "fixture", "device": "cpu"}
    repo, workspace, job = job_factory(media, mode="transcribe", stt=stt)
    run_job(repo, workspace, job, CancellationToken())
    previous = repo.artifact(job, "transcript")
    repo.prepare_recognition(job, stt)
    run_job(repo, workspace, job, CancellationToken())
    assert calls == ["stt", "stt"]
    assert repo.artifact(job, "transcript")["config_hash"] != previous["config_hash"]
    cfg = json.loads(repo.get(job)["config_json"])
    speech_pipeline.prepare_translation(repo, workspace, job, {"provider": "gemini", "model": "fixture"})
    assert json.loads(repo.get(job)["config_json"])["translation"]["request_generation"] == cfg["recognition_generation"]
    assert len(repo.list()) == 1


def test_retranslation_backs_up_old_text_bypasses_cache_and_resumes(media, job_factory, monkeypatch):
    from core import speech_pipeline
    repo, workspace, job = job_factory(media, mode="translate", cloud_consent=True,
        next_action="export", translation={"provider": "gemini", "model": "fixture", "quality_policy": QUALITY_POLICY})
    directory = workspace.owned(job)
    rows = [asdict(Segment("s1", 100, 900, "你好"))]
    class Translator:
        def __init__(self, text): self.text, self.calls = text, 0
        def translate(self, batch, *args):
            self.calls += 1
            return json.dumps({"segments": [{"id": r["id"], "translated_text": self.text} for r in batch]})
    original = json.loads(repo.get(job)["config_json"])["translation"]
    first = Translator("[không rõ lời gốc]")
    old = translate_segments(rows, first, original, directory, CancellationToken())
    for stage, data in (("transcript", rows), ("translation", old)):
        path = directory / (stage + ".json")
        atomic_json(path, {"segments": data})
        repo.save_artifact(job, stage, path, "input", "config", sha256(path))
    repo.update(job, "running"); repo.update(job, "completed")
    speech_pipeline.prepare_translation(repo, workspace, job, original, restart=True)
    cfg = json.loads(repo.get(job)["config_json"])
    assert "next_action" not in cfg and cfg["translation_only"]
    assert json.loads((Path(cfg["translation_backup"]) / "translation.json").read_text(encoding="utf-8"))["segments"] == old
    assert not repo.artifact(job, "translation")
    second = Translator("Xin chào")
    def worker(config, *args):
        assert config["action"] == "translate"
        return {"segments": translate_segments(config["segments"], second, config["translation"], directory, CancellationToken())}
    monkeypatch.setattr(speech_pipeline, "speech_worker", worker)
    output = run_job(repo, workspace, job, CancellationToken())
    assert second.calls == 1
    assert json.loads(output.read_text(encoding="utf-8"))["segments"][0]["translated_text"] == "Xin chào"
    translate_segments(rows, second, cfg["translation"], directory, CancellationToken())
    assert second.calls == 1  # Resume the new request; do not spend again.
    assert len(repo.list()) == 1 and repo.get(job)["status"] == "awaiting_review"


def test_unclear_translation_is_not_sent_to_tts(job_factory,tmp_path):
    repo,w,j=job_factory(tmp_path/"source.mp4",mode="translate")
    path=w.owned(j)/"translation.json"
    atomic_json(path,{"segments":[asdict(Segment("s1",0,900,"原文","[không rõ lời gốc]"))]})
    repo.save_artifact(j,"translation",path,"input","config",sha256(path))
    with pytest.raises(StudioError) as error:translation_input(repo,w,j)
    assert error.value.code=="translation_uncertain"
    assert "s1" in str(error.value) and "00:00.000" in str(error.value)


def test_untranslated_chinese_echo_is_rejected_retried_and_poisoned_cache_ignored(tmp_path, monkeypatch):
    monkeypatch.setattr("core.translation.backoff", lambda *a: None)
    rows = [
        asdict(Segment("s1", 0, 1000, "郑秋也在这时说道")),
        asdict(Segment("s2", 1000, 2000, "真的只是恶作剧")),
    ]
    calls = []

    class FlakyTranslator:
        def translate(self, batch, context, target, glossary):
            ids = [r["id"] for r in batch]
            calls.append(ids)
            if len(calls) == 1:
                # Provider lazily echoes Chinese source_text for the entire batch
                return json.dumps({"segments": [{"id": r["id"], "translated_text": r["source_text"]} for r in batch]})
            if ids == ["s1"]:
                return json.dumps({"segments": [{"id": "s1", "translated_text": "Trịnh Thu lúc này cũng lên tiếng"}]})
            if ids == ["s2"] and calls.count(["s2"]) == 1:
                # Still echoes Chinese once more
                return json.dumps({"segments": [{"id": "s2", "translated_text": "真的只是恶作剧"}]})
            return json.dumps({"segments": [{"id": r["id"], "translated_text": "Thật sự chỉ là trò đùa thôi" if r["id"] == "s2" else "Trịnh Thu lúc này cũng lên tiếng"} for r in batch]})

    cfg = {"provider": "gemini", "model": "fixture", "target": "vi", "batch_size": 2}
    result = translate_segments(rows, FlakyTranslator(), cfg, tmp_path, CancellationToken())
    assert result[0]["translated_text"] == "Trịnh Thu lúc này cũng lên tiếng"
    assert result[1]["translated_text"] == "Thật sự chỉ là trò đùa thôi"
    assert len(calls) >= 3

    # Poison one cached file on disk with untranslated Chinese and verify resume discards it
    cache_files = sorted(p for p in (tmp_path / "translation-segments").glob("*.json") if not p.name.startswith("plan-"))
    assert len(cache_files) == 2
    poisoned_data = json.loads(cache_files[0].read_text(encoding="utf-8"))
    poisoned_id = poisoned_data["segments"][0]["id"]
    poisoned_data["segments"][0]["translated_text"] = "郑秋也在这时说道"
    atomic_json(cache_files[0], poisoned_data)

    retranslated = []
    class CleanTranslator:
        def translate(self, batch, context, target, glossary):
            retranslated.extend(r["id"] for r in batch)
            return json.dumps({"segments": [{"id": r["id"], "translated_text": "Bản dịch sạch tiếng Việt"} for r in batch]})

    res2 = translate_segments(rows, CleanTranslator(), cfg, tmp_path, CancellationToken())
    assert retranslated == [poisoned_id]
    assert all("郑" not in r["translated_text"] and "真" not in r["translated_text"] for r in res2)


def test_narration_blocks_untranslated_chinese_rows(job_factory, tmp_path):
    repo, w, j = job_factory(tmp_path / "source.mp4", mode="translate")
    path = w.owned(j) / "translation.json"
    atomic_json(path, {"target_language": "vi", "segments": [asdict(Segment("s1", 0, 900, "真的只是恶作剧", "真的只是恶作剧"))]})
    repo.save_artifact(j, "translation", path, "input", "config", sha256(path))
    with pytest.raises(StudioError) as error:
        translation_input(repo, w, j)
    assert error.value.code == "translation_uncertain"
    assert "chưa được dịch" in str(error.value)
