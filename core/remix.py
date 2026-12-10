"""Local remix of an existing verified voice timeline. Never calls TTS."""
import json
from pathlib import Path

from core.narration import translation_input
from core.timeline_narration import source_video, frame_count, finish_timeline
from core.background import ensure_background
from core.media import probe
from storage.narration_settings import validate_mix, validate_settings
from storage.repository import now
from utils.common import StudioError, sha256


def prepare_remix(repo, workspace, job_id, mix):
    job = repo.get(job_id)
    if job["status"] in ("queued", "running"):
        raise StudioError("job_busy", "Dừng công việc trước khi trộn lại âm thanh.")
    config = json.loads(job["config_json"])
    if config.get("external_narration_active"):
        from core.import_narration import prepare_import
        voice=repo.artifact(job_id,"external_voice")
        if not voice or not Path(voice["path"]).is_file() or sha256(voice["path"])!=voice["content_hash"]:
            raise StudioError("remix_voice","File thuyết minh đã đổi hoặc bị thiếu; hãy chọn lại file.")
        prepare_import(repo,workspace,job_id,voice["path"],mix)
        return
    path, _ = translation_input(repo, workspace, job_id)
    voice = repo.artifact(job_id, "tts")
    if not voice or voice["input_hash"] != sha256(path) or not Path(voice["path"]).is_file():
        raise StudioError("remix_voice", "Chưa có giọng theo timeline hợp lệ cho bản dịch này.")
    config = json.loads(job["config_json"])
    if config.get("tts_mode") not in ("srt", "timeline"):
        raise StudioError("remix_voice", "Giọng cũ chưa được căn timeline; cần tạo giọng từ SRT trước.")
    config.update(next_action="tts", tts_remix_only=True, tts_mix=validate_mix(mix), narration_translation_hash=sha256(path))
    with repo.db:
        repo.db.execute("UPDATE jobs SET config_json=?,status='queued',stage='mixing',progress=NULL,error_code=NULL,error_message=NULL,updated_at=? WHERE id=?",
                        (json.dumps(config), now(), job_id))


def run_remix(repo, workspace, job_id, config, token, limits, progress):
    path, _ = translation_input(repo, workspace, job_id)
    digest = sha256(path, token)
    voice = repo.artifact(job_id, "tts")
    if not voice or voice["input_hash"] != digest or digest != config["narration_translation_hash"]:
        raise StudioError("remix_voice", "Bản dịch đã đổi; không trộn giọng cũ.")
    aligned = Path(voice["path"]).resolve()
    if not aligned.is_relative_to(workspace.owned(job_id)) or sha256(aligned, token) != voice["content_hash"]:
        raise StudioError("remix_voice", "File giọng đã thay đổi hoặc không thuộc task.")
    source = source_video(repo, workspace, job_id, token)
    report_path = workspace.owned(job_id) / "narration-timeline.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if not report.get("synchronized_to_video") or report["source_hash"] != sha256(source, token):
        raise StudioError("remix_voice", "Video nguồn không khớp giọng đã căn thời gian.")
    if abs(frame_count(aligned) / 48000 - float(probe(source, token)["format"]["duration"])) > 0.1:
        raise StudioError("remix_voice", "Giọng và video không khớp thời lượng.")
    rows = json.loads(path.read_text(encoding="utf-8"))["segments"]
    if [r["id"] for r in rows] != [s["id"] for s in report["segments"]]:
        raise StudioError("remix_voice", "Danh sách đoạn không khớp giọng cũ.")
    mix = validate_mix(config["tts_mix"])
    background, warnings = ensure_background(repo, workspace, job_id, source, mix, token, limits, progress)
    report.update(input_hash=digest, warnings=warnings, local_remix=True)
    result = finish_timeline(repo, workspace, job_id, config, token, limits, progress, rows, source, validate_settings(config["tts"]), mix, report, aligned, report["segments"], background)
    caption_plan = config.get("region_subtitles", {})
    if caption_plan.get("enabled"):
        # Remix changes only audio: retain the user's chosen blur/caption region.
        from core.region_subtitles import prepare_region_subtitles, run_region_subtitles
        from utils.common import atomic_json
        prepare_region_subtitles(repo, workspace, job_id, caption_plan["region"], font_size=caption_plan["font_size"], blur=caption_plan["blur"],
            mask_mode=caption_plan.get("mask_mode","blur"),crop_top=caption_plan.get("crop_top",0),crop_bottom=caption_plan.get("crop_bottom",0),
            band_top=caption_plan.get("band_top",6),band_bottom=caption_plan.get("band_bottom",10))
        current = json.loads(repo.get(job_id)["config_json"])
        repo.update(job_id, "running", stage="region_subtitles", progress=None)
        result = run_region_subtitles(repo, workspace, job_id, current, token, limits, progress)
        report["preview_path"] = str(result)
        atomic_json(report_path, report)
        from storage.output_paths import output_directory
        atomic_json(output_directory(config,"audio")/f"{job_id}.timeline.json", report)
    return result
