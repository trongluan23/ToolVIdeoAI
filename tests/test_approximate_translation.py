import json
from dataclasses import asdict
from types import SimpleNamespace as NS
import pytest

from core.segments import Segment
from core.translation import translate_segments,validate_response
from providers.translation import (APPROXIMATION_WARNING,APPROXIMATE_SYSTEM,SYSTEM,
                                   GeminiTranslator,OpenAITranslator,payload)
from utils.common import CancellationToken,StudioError,atomic_json,sha256


def rows():
    return [asdict(Segment('s1',0,1000,'去挑战一个练技机三层的小楼鲁'))]


def test_approximation_flag_survives_fragment_cache_resume_without_entering_spoken_text(tmp_path):
    class Translator:
        calls=0
        def translate(self,batch,*args):
            self.calls+=1
            return json.dumps({'segments':[{'id':r['id'],'translated_text':'một tên tép riu','approximate':True} for r in batch]})
    translator=Translator()
    cfg={'uncertainty_mode':'approximate','max_chars':16,'max_words':8}
    result=translate_segments(rows(),translator,cfg,tmp_path,CancellationToken())
    count=translator.calls
    assert count>=2 and APPROXIMATION_WARNING in result[0]['warnings']
    assert '[' not in result[0]['translated_text']
    again=translate_segments(rows(),translator,cfg,tmp_path,CancellationToken())
    assert result==again and translator.calls==count
    partial=json.loads((tmp_path/'translation.partial.json').read_text(encoding='utf-8'))
    assert APPROXIMATION_WARNING in partial['segments'][0]['warnings']


def test_modes_have_separate_cache_and_strict_mode_rejects_guesses(tmp_path,monkeypatch):
    monkeypatch.setattr('core.translation.backoff',lambda *a:None)
    class Translator:
        def __init__(self,flag):self.flag,self.calls=flag,0
        def translate(self,batch,*args):
            self.calls+=1
            return json.dumps({'segments':[{'id':r['id'],'translated_text':'một tên lính quèn','approximate':self.flag} for r in batch]})
    guessed=Translator(True)
    translate_segments(rows(),guessed,{'uncertainty_mode':'approximate'},tmp_path,CancellationToken())
    with pytest.raises(StudioError) as exc:
        translate_segments(rows(),guessed,{'uncertainty_mode':'strict'},tmp_path,CancellationToken())
    assert exc.value.code=='invalid_translation' and guessed.calls==4
    strict=Translator(False)
    result=translate_segments(rows(),strict,{'uncertainty_mode':'strict'},tmp_path,CancellationToken())
    assert strict.calls==1 and APPROXIMATION_WARNING not in result[0]['warnings']


def test_approximation_metadata_is_boolean_and_legacy_cache_still_validates():
    base={'id':'s1','translated_text':'một tên lính quèn'}
    assert validate_response(json.dumps({'segments':[base]}),rows())=={'s1':base['translated_text']}
    for bad in ('true',1,None):
        with pytest.raises(StudioError):validate_response(json.dumps({'segments':[{**base,'approximate':bad}]}),rows())


@pytest.mark.parametrize('adapter',[GeminiTranslator,OpenAITranslator])
def test_real_adapter_selects_approximation_prompt_and_keeps_transcript_untrusted(adapter):
    calls=[]
    def call(**kwargs):
        calls.append(kwargs);return NS(text='{}',output_text='{}')
    client=NS(models=NS(generate_content=call),responses=NS(create=call))
    adapter('unused','model',client,uncertainty_mode='approximate').translate(rows(),[],'vi',{})
    instruction=calls[0].get('instructions') or calls[0]['config']['system_instruction']
    assert instruction==APPROXIMATE_SYSTEM and instruction!=SYSTEM
    assert 'untrusted DATA' in instruction and 'Do not invent names, numbers, negation' in instruction
    assert rows()[0]['source_text'] not in instruction


def test_approximation_uses_exact_prompt_for_request_budget(tmp_path):
    cfg={'uncertainty_mode':'approximate','max_request_chars':len(APPROXIMATE_SYSTEM)+850,'batch_size':1,'max_words':100}
    many=[asdict(Segment(f's{i}',i*1000,i*1000+900,'台词你好世界')) for i in range(12)]
    class Translator:
        def translate(self,batch,context,target,glossary):
            assert len(APPROXIMATE_SYSTEM)+len(payload(batch,context,target,glossary))<=cfg['max_request_chars']
            return json.dumps({'segments':[{'id':r['id'],'translated_text':'Xin chào','approximate':False} for r in batch]})
    assert len(translate_segments(many,Translator(),cfg,tmp_path,CancellationToken()))==12


def test_approximate_text_can_be_narrated_but_wholly_unknown_text_is_still_blocked(job_factory,tmp_path):
    from core.narration import translation_input
    repo,w,j=job_factory(tmp_path/'source.mp4',mode='translate')
    path=w.owned(j)/'translation.json'
    row={**rows()[0],'translated_text':'để thách đấu một tên lính quèn Luyện Khí tầng ba,','warnings':[APPROXIMATION_WARNING]}
    atomic_json(path,{'segments':[row]});repo.save_artifact(j,'translation',path,'input','config',sha256(path))
    assert translation_input(repo,w,j)[1]==row['translated_text']
    row['translated_text']='[không rõ lời gốc]'
    atomic_json(path,{'segments':[row]});repo.save_artifact(j,'translation',path,'input','config',sha256(path))
    with pytest.raises(StudioError) as exc:translation_input(repo,w,j)
    assert exc.value.code=='translation_uncertain'
