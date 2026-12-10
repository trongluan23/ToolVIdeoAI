"""Explicitly approved live translation of isolated STT candidates, no TTS."""
import argparse
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from storage.repository import Repository
from core.translation import translate_segments
from providers.translation import make_translator, QUALITY_POLICY
from providers.errors import provider_error
from utils.common import CancellationToken,atomic_json,sha256,StudioError


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("job")
    parser.add_argument("--translate-approved",action="store_true")
    args=parser.parse_args()
    if not args.translate_approved:
        raise StudioError("cloud_consent","Cần chấp thuận API/quota trước khi dịch lại.")
    repo=Repository(ROOT/'.studio/studio.db')
    cfg=json.loads(repo.get(args.job)['config_json'])['translation']
    repo.close()
    service=json.loads((ROOT/'.studio/translation-provider.json').read_text(encoding='utf-8'))
    cfg.update(service)
    if cfg['provider']!='gemini':
        raise StudioError("provider_changed","Provider đã đổi, cần xác nhận lại trước khi gọi API.")
    folder=ROOT/'.studio/translation-repair'/args.job
    source=folder/'transcript.reviewed.json'
    if not source.exists():source=folder/'transcript.candidate.json'
    data=json.loads(source.read_text(encoding='utf-8'))
    if data.get('decoder_policy') not in ('context-v4','context-v5'):
        raise StudioError("transcript_not_ready","Chưa xong bản nhận diện mới.")
    cfg.update(quality_policy=QUALITY_POLICY,target='vi')
    token=CancellationToken()
    cache=folder/'faithful-cache'
    cache.mkdir(parents=True,exist_ok=True)
    client=make_translator(cfg['provider'],cfg['model'],cfg.get('max_output_tokens',4096))
    try:
        rows=translate_segments(data['segments'],client,cfg,cache,token,
            lambda e:print(json.dumps({'completed':e.get('completed_segments'),'total':e.get('total_segments')}) ,flush=True))
    finally:
        client.close()
    output={'schema_version':1,'source_language':'zh','target_language':'vi','segments':rows,
            'quality_policy':QUALITY_POLICY,'source_hash':sha256(source),'source_path':str(source),
            'provider':cfg['provider'],'model':cfg['model'],'reviewed':False,'tts_called':False}
    atomic_json(folder/'translation.candidate.json',output)
    print('TRANSLATION_READY',folder/'translation.candidate.json')


if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    try:main()
    except Exception as exc:
        e=exc if isinstance(exc,StudioError) else provider_error(exc)
        print(json.dumps({'error_code':e.code,'message':str(e)},ensure_ascii=False))
        raise SystemExit(1)
