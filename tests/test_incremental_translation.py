import json
from dataclasses import asdict

import pytest

from core.incremental_translation import split_text, word_count
from core.pipeline import config_hash
from core.segments import Segment
from core.translation import translate_segments
from providers.translation import SYSTEM, payload
from utils.common import CancellationToken, Cancelled, StudioError, atomic_json


def rows(count=6):
    return [asdict(Segment(f"s{i}", i * 1000, i * 1000 + 900, f"你好{i}")) for i in range(count)]


class RecordingTranslator:
    def __init__(self, fail_after=None):
        self.calls = []
        self.fail_after = fail_after

    def translate(self, batch, context, target, glossary):
        self.calls.append([s["id"] for s in batch])
        if self.fail_after is not None and len(self.calls) > self.fail_after:
            class Denied(Exception):
                status_code = 403
            raise Denied("SECRET")
        return json.dumps({"segments": [{"id": r["id"], "translated_text": "Bản dịch " + r["source_text"]} for r in batch]})


def test_failure_retains_visible_results_and_resume_only_missing(tmp_path):
    first = RecordingTranslator(fail_after=2)
    config = {"provider": "test", "model": "test", "target": "vi", "batch_size": 1}
    events = []
    with pytest.raises(StudioError):
        translate_segments(rows(), first, config, tmp_path, CancellationToken(), events.append)
    partial = json.loads((tmp_path / "translation.partial.json").read_text(encoding="utf-8"))
    assert partial["completed_segments"] == 2 and partial["partial"]
    assert [bool(r["translated_text"]) for r in partial["segments"]] == [True, True, False, False, False, False]
    assert any(e["completed_segments"] == 1 for e in events)
    second = RecordingTranslator()
    result = translate_segments(rows(), second, {**config, "batch_size": 2, "max_words": 40}, tmp_path, CancellationToken())
    assert {sid for call in second.calls for sid in call} == {"s2", "s3", "s4", "s5"}
    assert all(r["translated_text"] for r in result)


def test_cancel_and_resume_skips_completed(tmp_path):
    token = CancellationToken()
    def cancel(event):
        if event["completed_segments"] == 2:
            token.cancel()
    with pytest.raises(Cancelled):
        translate_segments(rows(), RecordingTranslator(), {"batch_size": 1}, tmp_path, token, cancel)
    second = RecordingTranslator()
    translate_segments(rows(), second, {"batch_size": 1}, tmp_path, CancellationToken())
    assert second.calls == [["s2"], ["s3"], ["s4"], ["s5"]]


def test_partial_provider_response_does_not_repeat_returned_ids(tmp_path):
    class Partial(RecordingTranslator):
        def translate(self, batch, *args):
            self.calls.append([r["id"] for r in batch])
            return json.dumps({"segments": [{"id": batch[0]["id"], "translated_text": "Xin chào"}]})
    translator = Partial()
    result = translate_segments(rows(3), translator, {"batch_size": 3}, tmp_path, CancellationToken())
    assert translator.calls == [["s0", "s1", "s2"], ["s1", "s2"], ["s2"]]
    assert all(r["translated_text"] for r in result)


def test_long_chinese_segment_is_split_without_lost_text(tmp_path):
    source = "你好世界。" * 100
    captured = []
    class Limited(RecordingTranslator):
        def translate(self, batch, context, target, glossary):
            assert sum(word_count(r["source_text"]) for r in batch + context) <= 40
            assert len(SYSTEM) + len(payload(batch, context, target, glossary)) <= 2048
            assert all(len(r["source_text"]) <= 100 for r in batch)
            captured.extend(r["source_text"] for r in batch)
            return super().translate(batch, context, target, glossary)
    result = translate_segments([asdict(Segment("original-id", 100, 2000, source))], Limited(),
        {"max_words": 40, "max_chars": 100, "max_request_chars": 2048}, tmp_path, CancellationToken())
    assert "".join(captured) == source
    assert result[0]["id"] == "original-id" and result[0]["end_ms"] == 2000
    assert result[0]["translated_text"]


def test_split_on_bad_large_response(tmp_path):
    class LargeFailure(RecordingTranslator):
        def translate(self, batch, *args):
            if len(batch) > 1:
                self.calls.append([r["id"] for r in batch])
                return "truncated JSON"
            return super().translate(batch, *args)
    translator = LargeFailure()
    output = translate_segments(rows(3), translator, {}, tmp_path, CancellationToken())
    assert len(output) == 3
    assert [call[0] for call in translator.calls if len(call) == 1] == ["s0", "s1", "s2"]


def test_old_batch_checkpoint_imported_without_request(tmp_path):
    source = rows(2)
    config = {"provider": "test", "model": "test"}
    digest = config_hash({"batch": source, "context": [], "config": config})
    atomic_json(tmp_path / "translation-batches" / (digest + ".json"),
                {"segments": [{"id": row["id"], "translated_text": "Đã dịch"} for row in source]})
    translator = RecordingTranslator()
    result = translate_segments(source, translator, config, tmp_path, CancellationToken())
    assert not translator.calls and all(r["translated_text"] == "Đã dịch" for r in result)


def test_changed_text_only_retranslates_changed_segment(tmp_path):
    config = {"provider": "test", "model": "test"}
    source = rows(3)
    translate_segments(source, RecordingTranslator(), config, tmp_path, CancellationToken())
    source[1]["source_text"] = "改变了"
    translator = RecordingTranslator()
    translate_segments(source, translator, config, tmp_path, CancellationToken())
    assert translator.calls == [["s1"]]


def test_glossary_request_budget_is_enforced_before_network(tmp_path):
    translator = RecordingTranslator()
    with pytest.raises(StudioError) as error:
        translate_segments(rows(), translator, {"glossary": {"a": "b" * 40000}}, tmp_path, CancellationToken())
    assert error.value.code == "glossary_too_large" and not translator.calls


def test_word_and_character_limits_preserve_spacing():
    text = "hello   world. 你好世界！End "
    pieces = split_text(text, 3, 16)
    assert "".join(pieces) == text
    assert all(len(p) <= 16 and word_count(p) <= 3 for p in pieces)


def test_changed_limit_preserves_completed_fragments(tmp_path):
    source = "一二三四五六七八九十" * 10
    data = [asdict(Segment("long", 0, 10000, source))]
    first = RecordingTranslator(fail_after=1)
    with pytest.raises(StudioError):
        translate_segments(data, first, {"batch_size": 1, "max_words": 40}, tmp_path, CancellationToken())
    second = RecordingTranslator()
    translate_segments(data, second, {"batch_size": 1, "max_words": 10}, tmp_path, CancellationToken())
    assert len(second.calls) == 6  # The first 40 characters were already translated.


def test_old_batches_survive_changed_request_limits(tmp_path):
    old_config = {"provider": "test", "model": "test", "batch_size": 2}
    source = rows(3)
    digest = config_hash({"batch": source[:2], "context": [], "config": old_config})
    atomic_json(tmp_path / "translation-batches" / (digest + ".json"),
                {"segments": [{"id": r["id"], "translated_text": "Đã dịch"} for r in source[:2]]})
    translator = RecordingTranslator()
    config = {**old_config, "batch_size": 1, "max_words": 10, "_legacy_configs": [old_config]}
    translate_segments(source, translator, config, tmp_path, CancellationToken())
    assert translator.calls == [["s2"]]


def test_quota_stops_without_immediate_repeated_calls(tmp_path):
    class Quota(RecordingTranslator):
        def translate(self, batch, *args):
            self.calls.append([r["id"] for r in batch])
            class Exhausted(Exception):
                status_code = 429
            raise Exhausted('insufficient_quota')
    translator = Quota()
    with pytest.raises(StudioError) as error:
        translate_segments(rows(), translator, {}, tmp_path, CancellationToken())
    assert error.value.code == "provider_quota" and len(translator.calls) == 1
    assert (tmp_path / "translation.partial.json").is_file()


def test_one_click_continues_through_throttle_without_retranslating_done(tmp_path,monkeypatch):
    waits=[];events=[]
    monkeypatch.setattr('core.translation.backoff',lambda token,seconds:waits.append(seconds))
    class Limited(RecordingTranslator):
        throttled=False
        def translate(self,batch,*args):
            if batch[0]['id']=='s2' and not self.throttled:
                self.throttled=True
                class Slow(Exception):status_code=429
                raise Slow('Too many requests')
            return super().translate(batch,*args)
    translator=Limited()
    result=translate_segments(rows(40),translator,{'batch_size':1,'max_words':10},tmp_path,CancellationToken(),events.append)
    assert len(result)==40 and all(r['translated_text'] for r in result)
    assert len(translator.calls)==40 and sum(waits)==30
    assert any(e.get('retry_after_seconds')==30 and e['completed_segments']==2 for e in events)


def test_cancel_during_rate_wait_preserves_checkpoint(tmp_path,monkeypatch):
    token=CancellationToken()
    monkeypatch.setattr('core.translation.backoff',lambda token,seconds:token.cancel())
    class Limited(RecordingTranslator):
        def translate(self,batch,*args):
            if len(self.calls)==1:
                class Slow(Exception):status_code=429
                raise Slow()
            return super().translate(batch,*args)
    with pytest.raises(Cancelled):translate_segments(rows(4),Limited(),{'batch_size':1},tmp_path,token)
    second=RecordingTranslator()
    translate_segments(rows(4),second,{'batch_size':1},tmp_path,CancellationToken())
    assert second.calls==[['s1'],['s2'],['s3']]


def test_single_long_cue_output_limit_splits_and_resumes_parts(tmp_path,monkeypatch):
    monkeypatch.setattr('core.translation.backoff',lambda token,delay:token.check())
    source=[asdict(Segment('original',0,900,'一二三四五六七八'))]
    class Truncated(RecordingTranslator):
        def translate(self,batch,*args):
            if len(batch[0]['source_text'])>2:raise StudioError('translation_truncated','fixture')
            return super().translate(batch,*args)
    translator=Truncated()
    output=translate_segments(source,translator,{},tmp_path,CancellationToken())
    assert output[0]['id']=='original' and len(translator.calls)==4
    assert len(output[0]['translated_text'])>0
    second=RecordingTranslator()
    assert translate_segments(source,second,{},tmp_path,CancellationToken())==output
    assert not second.calls


def test_persistent_unknown_throttle_eventually_stops_safely(tmp_path,monkeypatch):
    monkeypatch.setattr('core.translation.backoff',lambda token,seconds:token.check())
    class Always(RecordingTranslator):
        def translate(self,batch,*args):
            self.calls.append([r['id'] for r in batch])
            class Slow(Exception):status_code=429
            raise Slow()
    client=Always()
    with pytest.raises(StudioError) as exc:translate_segments(rows(2),client,{},tmp_path,CancellationToken())
    assert exc.value.code=='provider_rate_limit' and len(client.calls)<=9


def test_adaptive_split_checkpoint_survives_interruption(tmp_path):
    source=[asdict(Segment('original',100,900,'一二三四五六七八'))]
    class Interrupted(RecordingTranslator):
        def translate(self,batch,*args):
            if len(batch[0]['source_text'])>2:raise StudioError('translation_truncated','fixture')
            if self.calls:
                class Denied(Exception):status_code=403
                raise Denied()
            return super().translate(batch,*args)
    first=Interrupted()
    with pytest.raises(StudioError):translate_segments(source,first,{},tmp_path,CancellationToken())
    completed=first.calls[0][0]
    second=RecordingTranslator()
    result=translate_segments(source,second,{},tmp_path,CancellationToken())
    assert all(completed not in call for call in second.calls)
    assert result[0]['id']=='original' and result[0]['start_ms']==100 and result[0]['end_ms']==900
