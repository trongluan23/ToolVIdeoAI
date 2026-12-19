import json
import subprocess
import wave
from pathlib import Path

import pytest

from core.pipeline import run_job
from core.import_narration import prepare_import, preview_reference
from core.remix import prepare_remix
from core.video_export import prepare_export
from core.media import probe
from utils.common import CancellationToken, StudioError, Cancelled, sha256


MIX={"enabled":True,"source":"original","gain":1,"ducking_strength":"medium"}


def voice_file(path,duration=.6):
    subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",f"sine=frequency=880:duration={duration}",str(path)],check=True)
    return path


@pytest.fixture
def imported_job(media,job_factory,monkeypatch,tmp_path):
    monkeypatch.setattr("providers.translation.make_translator",lambda *a,**k:pytest.fail("Must not translate"))
    monkeypatch.setattr("core.timeline_narration.LazyAI33",lambda *a,**k:pytest.fail("Must not call AI33"))
    repo,ws,jid=job_factory(media,mode="download",cloud_consent=False)
    run_job(repo,ws,jid,CancellationToken())
    return repo,ws,jid,voice_file(tmp_path/"thuyết minh.wav")


@pytest.mark.parametrize("mp3",[False,True])
def test_import_no_transcript_pad_preview_export_remix(imported_job,tmp_path,mp3):
    repo,ws,jid,voice=imported_job
    if mp3:voice=voice_file(tmp_path/"giọng.mp3")
    original=sha256(voice)
    prepare_import(repo,ws,jid,voice,MIX)
    preview=run_job(repo,ws,jid,CancellationToken())
    assert len(repo.list())==1 and not repo.artifact(jid,"translation") and not repo.artifact(jid,"tts")
    assert preview.parent.name=="previews" and preview.is_file()
    aligned=Path(repo.artifact(jid,"external_voice")["path"])
    with wave.open(str(aligned),"rb") as wav:
        assert wav.getnframes()==48000
        wav.setpos(40000);assert not any(wav.readframes(8000))
    assert preview_reference(repo,jid)["stage"]=="source"
    report=json.loads((ws.owned(jid)/"narration-timeline.json").read_text(encoding="utf-8"))
    assert report["audio_qa"]["clipped_samples"]==0 and report["audio_qa"]["background_level_mode"]=="constant"
    assert sha256(voice)==original
    destination=tmp_path/"video xuất"/"video.mp4"
    prepare_export(repo,ws,jid,destination)
    run_job(repo,ws,jid,CancellationToken())
    assert [s['codec_name'] for s in probe(destination,CancellationToken())["streams"]]==["h264","aac"]
    prepare_remix(repo,ws,jid,{**MIX,"ducking_strength":"light"})
    new=run_job(repo,ws,jid,CancellationToken())
    assert new!=preview and new.is_file() and not preview.exists() and len(repo.list())==1


def test_failed_long_voice_changed_file_and_cancel_keep_previous_preview(imported_job,tmp_path):
    repo,ws,jid,voice=imported_job
    prepare_import(repo,ws,jid,voice,MIX);run_job(repo,ws,jid,CancellationToken())
    old=repo.artifact(jid,"preview")
    long=voice_file(tmp_path/"long.wav",1.4)
    prepare_import(repo,ws,jid,long,MIX)
    with pytest.raises(StudioError) as error:run_job(repo,ws,jid,CancellationToken())
    assert error.value.code=="import_voice_overflow" and repo.artifact(jid,"preview")==old
    prepare_import(repo,ws,jid,voice,MIX)
    voice.write_bytes(b"changed")
    with pytest.raises(StudioError) as error:run_job(repo,ws,jid,CancellationToken())
    assert error.value.code=="import_voice_changed" and repo.artifact(jid,"preview")==old
    voice_file(voice)
    prepare_import(repo,ws,jid,voice,MIX)
    token=CancellationToken()
    def cancel(event):
        if event["stage"]=="mixing":token.cancel()
    with pytest.raises(Cancelled):run_job(repo,ws,jid,token,cancel)
    assert repo.artifact(jid,"preview")==old and Path(old['path']).is_file()


def test_local_voice_preserves_applied_captions(imported_job):
    from dataclasses import asdict
    from core.segments import Segment
    from utils.common import atomic_json
    repo,ws,jid,voice=imported_job
    folder=ws.owned(jid);p=folder/'translation.json'
    atomic_json(p,{'segments':[asdict(Segment('s1',0,900,'原文','Xin chào'))]})
    repo.save_artifact(jid,'translation',p,'input','config',sha256(p))
    cfg=json.loads(repo.get(jid)['config_json']);cfg.update(mode='translate',region_subtitles={'enabled':True,'region':{'x':.05,'y':.6,'w':.9,'h':.4},'font_size':44,'blur':18,'mask_mode':'bands','band_top':8,'band_bottom':20})
    with repo.db:repo.db.execute("update jobs set mode='translate',config_json=? where id=?",(json.dumps(cfg),jid))
    prepare_import(repo,ws,jid,voice,MIX)
    preview=run_job(repo,ws,jid,CancellationToken())
    assert 'captions-' in preview.name and preview_reference(repo,jid)['stage']=='translation'
    assert repo.artifact(jid,'dubbed_audio') and not repo.artifact(jid,'tts')
    caption=json.loads(repo.get(jid)['config_json'])['region_subtitles']
    assert caption['mask_mode']=='bands' and caption['band_top']==8 and caption['band_bottom']==20
