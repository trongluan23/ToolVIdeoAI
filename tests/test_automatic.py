import json
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path
import pytest

from core.automatic import automatic_settings,prepare_existing
from core.pipeline import run_job
from core.segments import Segment
from core.speech_pipeline import save_review
from utils.common import CancellationToken,Cancelled,sha256,StudioError
from core.media import probe


@pytest.fixture
def automatic_job(media,job_factory,tmp_path,monkeypatch):
    auto=automatic_settings({'voice_id':'fixture-voice','speed':1.0},
                            {'enabled':True,'source':'original','gain':1.0},'bands')
    auto['consent']=True
    repo,w,j=job_factory(media,mode='download',cloud_consent=True,stt={'model':'fixture'},
                        translation={'provider':'gemini','model':'fixture'})
    run_job(repo,w,j,CancellationToken())
    prepare_existing(repo,w,j,auto,{'provider':'gemini','model':'fixture'})
    calls=[]
    monkeypatch.setattr('core.ocr_subtitles.available',lambda:False)
    def speech(config,*args):
        calls.append(config['action'])
        row=asdict(Segment('s1',100,900,'你好','Xin chào' if config['action']=='translate' else ''))
        return {'language':'zh','segments':[row]}
    monkeypatch.setattr('core.speech_pipeline.speech_worker',speech)
    wav=tmp_path/'provider.wav'
    subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=880:sample_rate=48000:duration=0.9',str(wav)],check=True)
    class Client:
        def __init__(self):self.submits=0;self.cancel=False
        def submit(self,*args):self.submits+=1;return 'remote-fixture'
        def poll(self,remote):
            if self.cancel:self.cancel=False;raise Cancelled()
            return {'status':'done','metadata':{'audio_url':'https://cdn.example/audio.wav'}}
        def download(self,url,path,*args):shutil.copyfile(wav,path)
    client=Client();monkeypatch.setattr('core.srt_narration.LazyAI33',lambda:client)
    return repo,w,j,calls,client,media


def test_automatic_real_media_pipeline_one_job_no_overwrite_and_crash_resume(automatic_job):
    repo,w,j,calls,client,media=automatic_job
    original=sha256(media)
    before=set(Path(json.loads(repo.get(j)['config_json'])['output_dir']).rglob('*.mp4'))
    output=run_job(repo,w,j,CancellationToken())
    assert output.is_file() and repo.artifact(j,'render') is None
    assert set(Path(json.loads(repo.get(j)['config_json'])['output_dir']).rglob('*.mp4'))==before
    assert calls==['stt','translate'] and client.submits==1 and len(repo.list())==1
    assert sha256(media)==original
    info=probe(output,CancellationToken())
    assert {s['codec_type']:s['codec_name'] for s in info['streams']}=={'video':'h264','audio':'pcm_s16le'}
    assert repo.get(j)['status']=='completed'
    cfg=json.loads(repo.get(j)['config_json']);assert cfg['automatic']['phase']=='done'
    assert cfg['region_subtitles']['mask_mode']=='bands'
    # Simulate process exit after MP4 completion but before the phase commit.
    cfg['automatic']['phase']='export';cfg['next_action']='export'
    with repo.db:repo.db.execute('UPDATE jobs SET config_json=? WHERE id=?',(json.dumps(cfg),j))
    assert run_job(repo,w,j,CancellationToken())==output and client.submits==1

    from core.video_export import prepare_export
    destination=media.parent/'manual-export.mp4'
    prepare_export(repo,w,j,destination)
    assert run_job(repo,w,j,CancellationToken())==destination
    assert repo.artifact(j,'render') and client.submits==1
    info=probe(destination,CancellationToken())
    assert {s['codec_type']:s['codec_name'] for s in info['streams']}=={'video':'h264','audio':'aac'}


def test_cancel_ai33_and_resume_reuses_remote_request(automatic_job):
    repo,w,j,calls,client,_=automatic_job
    client.cancel=True
    with pytest.raises(Cancelled):run_job(repo,w,j,CancellationToken())
    assert repo.get(j)['status']=='cancelled' and client.submits==1
    cfg=json.loads(repo.get(j)['config_json'])
    assert cfg['automatic']['phase']=='narration' and cfg['next_action']=='tts'
    result=run_job(repo,w,j,CancellationToken())
    assert result.is_file() and client.submits==1 and calls==['stt','translate']


def test_unknown_remote_submission_is_not_sent_again_by_automatic_resume(automatic_job,monkeypatch):
    repo,w,j,calls,client,_=automatic_job
    def unknown(*args):
        client.submits+=1
        raise StudioError('ai33_network','Uncertain fixture submission')
    monkeypatch.setattr(client,'submit',unknown)
    with pytest.raises(StudioError):run_job(repo,w,j,CancellationToken())
    with pytest.raises(StudioError) as exc:run_job(repo,w,j,CancellationToken())
    assert exc.value.code=='tts_submission_unknown' and client.submits==1


def test_automatic_preview_without_subtitles(automatic_job,monkeypatch):
    repo,w,j,calls,client,_=automatic_job
    cfg=json.loads(repo.get(j)['config_json']);cfg['automatic']['subtitles']='off'
    with repo.db:repo.db.execute('UPDATE jobs SET config_json=? WHERE id=?',(json.dumps(cfg),j))
    monkeypatch.setattr('core.region_subtitles.run_region_subtitles',lambda *a:pytest.fail('Subtitles are disabled'))
    assert run_job(repo,w,j,CancellationToken()).is_file()
    assert 'region_subtitles' not in json.loads(repo.get(j)['config_json'])


def test_unclear_sentence_pauses_before_tts_and_edit_continues_same_job(automatic_job,monkeypatch):
    repo,w,j,calls,client,_=automatic_job
    def speech(config,*args):
        calls.append(config['action'])
        return {'segments':[asdict(Segment('s1',100,900,'你好','[không rõ lời gốc]' if config['action']=='translate' else ''))]}
    monkeypatch.setattr('core.speech_pipeline.speech_worker',speech)
    assert run_job(repo,w,j,CancellationToken()) is None
    assert repo.get(j)['status']=='awaiting_review' and client.submits==0
    path=w.owned(j)/'translation.json';rows=json.loads(path.read_text(encoding='utf-8'))['segments']
    rows[0]['translated_text']='Xin chào';save_review(repo,w,j,rows)
    assert run_job(repo,w,j,CancellationToken()).is_file()
    assert calls==['stt','translate'] and client.submits==1 and len(repo.list())==1


def test_changed_srt_requires_new_approval_before_another_ai33_call(automatic_job):
    repo,w,j,calls,client,_=automatic_job
    run_job(repo,w,j,CancellationToken())
    path=w.owned(j)/'translation.json';rows=json.loads(path.read_text(encoding='utf-8'))['segments']
    rows[0]['translated_text']='Chào bạn';save_review(repo,w,j,rows)
    cfg=json.loads(repo.get(j)['config_json']);cfg['automatic']['phase']='narration'
    with repo.db:repo.db.execute('UPDATE jobs SET config_json=? WHERE id=?',(json.dumps(cfg),j))
    assert run_job(repo,w,j,CancellationToken()) is None
    assert repo.get(j)['error_code']=='automatic_translation_changed' and client.submits==1
    cfg=json.loads(repo.get(j)['config_json']);cfg['automatic']['approved_translation_hash']=sha256(path)
    with repo.db:repo.db.execute('UPDATE jobs SET config_json=? WHERE id=?',(json.dumps(cfg),j))
    assert run_job(repo,w,j,CancellationToken()).is_file() and client.submits==2


def test_missing_automatic_consent_never_calls_speech_or_ai33(automatic_job):
    repo,w,j,calls,client,_=automatic_job
    cfg=json.loads(repo.get(j)['config_json']);cfg['automatic']['consent']=False
    with repo.db:repo.db.execute('UPDATE jobs SET config_json=? WHERE id=?',(json.dumps(cfg),j))
    with pytest.raises(StudioError) as error:run_job(repo,w,j,CancellationToken())
    assert error.value.code=='automatic_consent' and not calls and client.submits==0


def test_automatic_region_uses_actual_ocr_evidence(automatic_job,monkeypatch):
    repo,w,j,calls,client,_=automatic_job
    cfg=json.loads(repo.get(j)['config_json']);cfg['automatic']['subtitles']='auto'
    with repo.db:repo.db.execute('UPDATE jobs SET config_json=? WHERE id=?',(json.dumps(cfg),j))
    def speech(config,*args):
        calls.append(config['action'])
        return {'language':'zh','segments':[asdict(Segment('s1',100,900,'你好','Xin chào' if config['action']=='translate' else ''))],
                'ocr':{'recommended_region':{'x':.02,'y':.72,'w':.96,'h':.26}}}
    monkeypatch.setattr('core.speech_pipeline.speech_worker',speech)
    assert run_job(repo,w,j,CancellationToken()).is_file()
    cfg=json.loads(repo.get(j)['config_json'])
    assert cfg['region_subtitles']['mask_mode']=='blur' and cfg['region_subtitles']['region']['y']==.72


def test_automatic_style_reaches_preview_and_never_imports_or_exports(automatic_job,monkeypatch):
    repo,w,j,calls,client,_=automatic_job
    cfg=json.loads(repo.get(j)['config_json'])
    cfg['automatic']['subtitle_style']={'font_name':'Arial','font_size':52,'font_color':'#FFD400'}
    with repo.db:repo.db.execute('UPDATE jobs SET config_json=? WHERE id=?',(json.dumps(cfg),j))
    def forbidden(*a,**k):pytest.fail('Automatic processing must not import or export')
    monkeypatch.setattr('core.pipeline.copy_atomic',forbidden)
    monkeypatch.setattr('core.pipeline.download',forbidden)
    monkeypatch.setattr('core.video_export.run_export',forbidden)
    assert run_job(repo,w,j,CancellationToken()).is_file()
    plan=json.loads(repo.get(j)['config_json'])['region_subtitles']
    assert all(plan[k]==v for k,v in cfg['automatic']['subtitle_style'].items())
    assert repo.artifact(j,'render') is None


def test_missing_import_blocks_automatic_before_cloud(automatic_job):
    repo,w,j,calls,client,_=automatic_job
    with repo.db:repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage='source'",(j,))
    with pytest.raises(StudioError) as error:run_job(repo,w,j,CancellationToken())
    assert error.value.code=='automatic_source' and not calls and client.submits==0


def test_automatic_prefers_estimated_source_font_and_size(automatic_job,monkeypatch):
    repo,w,j,calls,client,_=automatic_job
    def source_style(video,samples,height,fallback,token):
        return {**fallback,'font_name':'Times New Roman','font_size':60},{'exact_font':False,'reason':'Fixture measured source style'}
    monkeypatch.setattr('core.source_subtitle_style.estimate',source_style)
    assert run_job(repo,w,j,CancellationToken()).is_file()
    plan=json.loads(repo.get(j)['config_json'])['region_subtitles']
    assert plan['font_name']=='Times New Roman' and plan['font_size']==60
    report=json.loads((w.owned(j)/'automatic-subtitles.json').read_text(encoding='utf-8'))
    assert report['source_style']['exact_font'] is False


def test_old_transcript_without_region_is_scanned_locally_before_mask_selection(automatic_job,monkeypatch):
    repo,w,j,calls,client,_=automatic_job
    cfg=json.loads(repo.get(j)['config_json']);cfg['automatic']['subtitles']='auto'
    with repo.db:repo.db.execute('UPDATE jobs SET config_json=? WHERE id=?',(json.dumps(cfg),j))
    scanned=[]
    monkeypatch.setattr('core.ocr_subtitles.available',lambda:True)
    def scan(source,rows,directory,token,progress):
        scanned.append(source)
        return rows,{'recommended_region':{'x':.02,'y':.7,'w':.96,'h':.28}}
    monkeypatch.setattr('core.ocr_subtitles.refine',scan)
    assert run_job(repo,w,j,CancellationToken()).is_file() and len(scanned)==1
    assert json.loads(repo.get(j)['config_json'])['region_subtitles']['mask_mode']=='blur'


def test_existing_translated_task_finishes_locally_without_new_task_or_voice_call(automatic_job):
    repo,w,j,calls,client,_=automatic_job
    output=run_job(repo,w,j,CancellationToken())
    cfg=json.loads(repo.get(j)['config_json'])
    new=dict(cfg['automatic']);new['phase']='speech'
    prepare_existing(repo,w,j,new,cfg['translation'])
    assert run_job(repo,w,j,CancellationToken()).is_file()
    assert len(repo.list())==1 and calls==['stt','translate'] and client.submits==1 and output.is_file()


def test_existing_download_reuses_source_without_importing_or_creating_job(automatic_job,monkeypatch):
    repo,w,j,calls,client,_=automatic_job
    cfg=json.loads(repo.get(j)['config_json']);auto=cfg.pop('automatic');cfg['mode']='download'
    with repo.db:repo.db.execute("UPDATE jobs SET mode='download',config_json=? WHERE id=?",(json.dumps(cfg),j))
    run_job(repo,w,j,CancellationToken())
    def forbidden(*a,**k):pytest.fail('Source must be reused on the same task')
    monkeypatch.setattr('core.pipeline.copy_atomic',forbidden)
    prepare_existing(repo,w,j,auto,cfg['translation'])
    assert run_job(repo,w,j,CancellationToken()).is_file()
    assert len(repo.list())==1 and calls==['stt','translate'] and client.submits==1
