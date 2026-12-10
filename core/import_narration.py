"""Attach local narration without transcript, translation or cloud credentials."""
import json
import uuid
from pathlib import Path

from core.pipeline import config_hash, copy_atomic
from core.media import probe, check_space
from core.timeline_narration import source_video, frame_count, make_preview
from core.srt_narration import pad_provider_timeline
from core.audio_mix import mix_audio
from core.background import ensure_background
from storage.narration_settings import validate_mix
from storage.output_paths import output_directory
from storage.repository import now
from utils.common import StudioError, atomic_json, sha256
from workers.process import run_process


def preview_reference(repo, job_id):
    translation = repo.artifact(job_id,"translation")
    config = json.loads(repo.get(job_id)["config_json"])
    return translation or (repo.artifact(job_id,"source") if config.get("external_narration_active") else None)


def stamp(path):
    s=path.stat()
    return [s.st_size,s.st_mtime_ns]


def prepare_import(repo, workspace, job_id, path, mix):
    job=repo.get(job_id)
    if job["status"] in ("running","queued"):
        raise StudioError("job_busy","Chờ hoặc dừng công việc trước khi thêm file thuyết minh.")
    source=repo.artifact(job_id,"source")
    if not source or not Path(source["path"]).is_file():
        raise StudioError("import_voice_source","Cần tải/nhập xong video trước khi thêm thuyết minh.")
    path=Path(path).resolve()
    if not path.is_file():
        raise StudioError("import_voice_file","Không tìm thấy file âm thanh đã chọn.")
    config=json.loads(job["config_json"])
    if path.stat().st_size>config["limits"]["max_bytes"]:
        raise StudioError("size_limit","File thuyết minh vượt giới hạn dung lượng.")
    reference=repo.artifact(job_id,"translation") or source
    config.update(next_action="import_narration", import_narration={"path":str(path),"stamp":stamp(path),
        "source_hash":source["content_hash"],"reference_hash":reference["content_hash"],
        "reference_stage":reference["stage"],"mix":validate_mix(mix)})
    with repo.db:
        repo.db.execute("UPDATE jobs SET config_json=?,status='queued',stage='import_narration',progress=NULL,error_code=NULL,error_message=NULL,updated_at=? WHERE id=?",(json.dumps(config),now(),job_id))


def run_import(repo, workspace, job_id, config, token, limits, progress):
    from utils.dependencies import require_media_tools
    require_media_tools()
    plan=config["import_narration"]
    incoming=Path(plan["path"])
    if not incoming.is_file() or stamp(incoming)!=plan["stamp"]:
        raise StudioError("import_voice_changed","File thuyết minh đã đổi hoặc bị xóa; chọn lại file.")
    source=source_video(repo,workspace,job_id,token)
    def verify():
        reference=repo.artifact(job_id,plan["reference_stage"])
        if (sha256(source,token)!=plan["source_hash"] or not reference or reference["content_hash"]!=plan["reference_hash"]
                or sha256(reference["path"],token)!=plan["reference_hash"]):
            raise StudioError("import_voice_changed","Video/lời thoại đã đổi trong lúc ghép; chọn lại file để tiếp tục.")
    verify()
    folder=workspace.owned(job_id)/"external-narration"/uuid.uuid4().hex
    folder.mkdir(parents=True)
    check_space(folder,limits,incoming.stat().st_size*2)
    original=folder/("input"+incoming.suffix)
    digest=sha256(incoming,token)
    copy_atomic(incoming,original,token,limits,progress)
    if stamp(incoming)!=plan["stamp"] or sha256(original,token)!=digest:
        raise StudioError("import_voice_changed","File thuyết minh thay đổi khi đọc; chọn lại file.")
    from core.narration import audio_duration
    try:
        audio_duration(original,token,limits)
    except StudioError as exc:
        if exc.code in ("tts_audio","process_failed"):
            raise StudioError("import_voice_audio","File thuyết minh không có âm thanh/thời lượng hợp lệ, bị hỏng hoặc vượt giới hạn.") from None
        raise
    duration=float(probe(source,token)["format"]["duration"])
    if not 0<duration<=limits.max_duration:
        raise StudioError("duration_limit","Video vượt giới hạn thời lượng.")
    progress({"stage":"import_narration","message":"Chuẩn bị file thuyết minh trên máy; không gọi AI33."})
    raw=folder/"decoded.wav"
    run_process(["ffmpeg","-v","error","-nostdin","-y","-protocol_whitelist","file,pipe","-i",str(original),
        "-map","0:a:0","-vn","-ar","48000","-ac","1","-c:a","pcm_s16le","-fs",str(limits.max_bytes+1),str(raw)],token,timeout=limits.timeout)
    if raw.stat().st_size>limits.max_bytes:
        raise StudioError("size_limit","Âm thanh giải mã vượt giới hạn dung lượng.")
    frames=frame_count(raw)
    aligned=folder/"timeline.wav"
    try:
        trimmed=pad_provider_timeline(raw,aligned,round(duration*48000),frames/48,token,limits)
    except StudioError as exc:
        if exc.code=="srt_audio_overflow":
            raise StudioError("import_voice_overflow","File thuyết minh dài hơn video và còn tiếng ở phần vượt. Hãy cắt/sửa file trước; ứng dụng chưa cắt mất lời.") from None
        raise
    mix=validate_mix(plan["mix"])
    background,warnings=ensure_background(repo,workspace,job_id,source,mix,token,limits,progress)
    repo.update(job_id,stage="mixing",progress=None)
    progress({"stage":"mixing"})
    mixed,qa=mix_audio(aligned,background,mix,folder,token,limits)
    repo.update(job_id,stage="preview",progress=None)
    progress({"stage":"preview"})
    preview=folder/"preview.mkv"
    make_preview(source,mixed,preview,token,limits)
    verify();token.check()
    tag=folder.name[:8]
    voice_output=output_directory(config,"audio")/f"{job_id}.imported-{tag}.wav"
    mixed_output=output_directory(config,"audio")/f"{job_id}.dubbed-{tag}.wav"
    preview_output=output_directory(config,"previews")/f"{job_id}.imported-{tag}.preview.mkv"
    for a,b in ((aligned,voice_output),(mixed,mixed_output),(preview,preview_output)):
        copy_atomic(a,b,token,limits,progress)
    verify();token.check()
    report={"input_hash":plan["reference_hash"],"source_hash":plan["source_hash"],"input_format":"local_audio",
        "voice_file":incoming.name,"voice_duration_ms":frames/48,"duration_samples":round(duration*48000),
        "synchronized_to_video":True,"timing_source":"local_file_from_zero","segments":[],"audio_qa":qa,
        "trimmed_silent_tail_frames":trimmed,"warnings":warnings+["Giữ nhịp có sẵn trong file, bắt đầu ở 00:00; không tự căn từng câu."],
        "preview_path":str(preview_output),"dubbed_audio_path":str(mixed_output),"current_segment":None}
    atomic_json(folder/"report.json",report)
    config.update(external_narration_active=True,tts_mix=mix)
    with repo.db:
        repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage IN ('tts','render','narration_srt')",(job_id,))
        for stage,p in (("external_voice",aligned),("dubbed_audio",mixed_output),("preview",preview_output)):
            repo.db.execute("INSERT OR REPLACE INTO artifacts VALUES (?,?,?,?,?,?)",(job_id,stage,str(p),plan["reference_hash"],config_hash(plan),sha256(p,token)))
        repo.db.execute("UPDATE jobs SET config_json=?,status='completed',stage='completed',progress=1,output_path=?,updated_at=? WHERE id=?",(json.dumps(config),str(preview_output),now(),job_id))
    atomic_json(workspace.owned(job_id)/"narration-timeline.json",report)
    atomic_json(output_directory(config,"audio")/f"{job_id}.imported-{tag}.json",report)
    caption=config.get("region_subtitles",{})
    if caption.get("enabled") and repo.artifact(job_id,"translation"):
        from core.region_subtitles import prepare_region_subtitles,run_region_subtitles
        prepare_region_subtitles(repo,workspace,job_id,caption["region"],font_size=caption["font_size"],blur=caption["blur"],
            mask_mode=caption.get("mask_mode","blur"),crop_top=caption.get("crop_top",0),crop_bottom=caption.get("crop_bottom",0),
            band_top=caption.get("band_top",6),band_bottom=caption.get("band_bottom",10))
        current=json.loads(repo.get(job_id)["config_json"])
        repo.update(job_id,"running",stage="region_subtitles",progress=None)
        return run_region_subtitles(repo,workspace,job_id,current,token,limits,progress)
    return preview_output
