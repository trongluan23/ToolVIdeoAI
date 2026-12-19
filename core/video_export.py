"""Export a verified revised preview as an atomic H.264/AAC MP4, locally."""
import json
import os
import tempfile
import time
from fractions import Fraction
from pathlib import Path

from core.media import probe, check_space
from core.pipeline import config_hash
from storage.repository import now
from utils.common import StudioError, sha256, atomic_json
from workers.process import run_process


def file_stamp(path):
    return [path.stat().st_size, path.stat().st_mtime_ns] if path.exists() else None


def prepare_export(repo, workspace, job_id, destination, *, overwrite=False, cleanup_preview=False):
    job = repo.get(job_id)
    if job["status"] in ("running", "queued"):
        raise StudioError("job_busy", "Chờ hoặc dừng công việc hiện tại trước khi xuất video.")
    from core.import_narration import preview_reference
    preview, translation = repo.artifact(job_id, "preview"), preview_reference(repo, job_id)
    if not preview or not translation or preview["input_hash"] != translation["content_hash"] or not Path(preview["path"]).is_file():
        raise StudioError("export_preview", "Cần Bản sửa hợp lệ trước khi xuất video.")
    destination = Path(destination).resolve()
    if destination.suffix.lower() != ".mp4" or destination.is_relative_to(workspace.root):
        raise StudioError("export_path", "Chọn file .mp4 bên ngoài thư mục dữ liệu .studio.")
    protected = [Path(r[0]).resolve() for r in repo.db.execute("SELECT path FROM artifacts WHERE job_id=?", (job_id,))]
    if job["local_source"]:
        protected.append(Path(job["local_source"]).resolve())
    if any(destination == p or destination.exists() and p.exists() and os.path.samefile(destination, p) for p in protected):
        raise StudioError("export_path", "Không ghi đè video nguồn hoặc kết quả trung gian.")
    if destination.exists() and not overwrite:
        raise StudioError("export_exists", "File đã tồn tại; cần xác nhận ghi đè trước khi xuất.")
    config = json.loads(job["config_json"])
    config.update(next_action="export", video_export={"destination": str(destination), "existing": file_stamp(destination),
                  "preview_path": preview["path"], "preview_hash": preview["content_hash"], "translation_hash": translation["content_hash"],
                  "cleanup_preview": bool(cleanup_preview)})
    with repo.db:
        repo.db.execute("UPDATE jobs SET config_json=?,status='queued',stage='render',progress=NULL,error_code=NULL,error_message=NULL,updated_at=? WHERE id=?",
                        (json.dumps(config), now(), job_id))


def verify_input(repo, job_id, plan, token):
    from core.import_narration import preview_reference
    preview, translation = repo.artifact(job_id, "preview"), preview_reference(repo, job_id)
    if (not preview or not translation or translation["content_hash"] != plan["translation_hash"]
            or preview["input_hash"] != plan["translation_hash"] or preview["content_hash"] != plan["preview_hash"]
            or Path(preview["path"]).resolve() != Path(plan["preview_path"]).resolve()
            or sha256(preview["path"], token) != plan["preview_hash"] or sha256(translation["path"], token) != plan["translation_hash"]):
        raise StudioError("export_changed", "Bản sửa/bản dịch đã thay đổi; chọn xuất lại để dùng kết quả mới.")


def run_export(repo, workspace, job_id, config, token, limits, progress):
    from utils.dependencies import require_media_tools
    require_media_tools()
    plan = config["video_export"]
    verify_input(repo, job_id, plan, token)
    source, destination = Path(plan["preview_path"]), Path(plan["destination"])
    info = probe(source, token)
    video = next(s for s in info["streams"] if s.get("codec_type") == "video")
    if not any(s.get("codec_type") == "audio" for s in info["streams"]):
        raise StudioError("export_audio", "Bản sửa chưa có track âm thanh để xuất.")
    duration = float(info["format"]["duration"])
    if duration > limits.max_duration:
        raise StudioError("duration_limit", "Video vượt giới hạn thời lượng xuất.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    check_space(destination.parent, limits, min(limits.max_bytes, source.stat().st_size * 2))
    descriptor, name = tempfile.mkstemp(prefix="studio-export-", suffix=".part.mp4", dir=destination.parent)
    os.close(descriptor)
    temporary = Path(name)
    progress_path = workspace.owned(job_id) / "export-progress.txt"
    progress_path.unlink(missing_ok=True)
    started, last_ms = time.monotonic(), -1
    def activity():
        nonlocal last_ms
        try:
            values = [line.split("=", 1)[1] for line in progress_path.read_text(encoding="ascii").splitlines() if line.startswith("out_time_us=")]
            current = int(values[-1]) // 1000 if values and values[-1].lstrip("-").isdigit() else 0
            if current > last_ms:
                last_ms = current
                progress({"stage": "render", "processed_ms": min(current, round(duration * 1000)), "duration_ms": round(duration * 1000)})
        except OSError:
            pass
        return started
    copied = video["codec_name"] == "h264"
    def build_export_args(encoder_args):
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file,pipe", "-i", str(source),
               "-map", "0:v:0", "-map", "0:a:0", "-map_metadata", "0"]
        cmd += ["-c:v", "copy"] if copied else [*encoder_args, "-fps_mode", "passthrough"]
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", "-progress", str(progress_path),
                "-fs", str(limits.max_bytes + 1), str(temporary)]
        return cmd
    repo.update(job_id, stage="render", progress=None)
    progress({"stage": "render", "message": "Đang xuất MP4 H.264/AAC từ Bản sửa; không gọi AI."})
    try:
        if copied:
            run_process(build_export_args([]), token, timeout=limits.timeout, activity=activity)
            used_encoder = "copy"
        else:
            from core.video_encoder import run_with_encoder_fallback
            used_encoder, _ = run_with_encoder_fallback(build_export_args, token, timeout=limits.timeout, activity=activity)
        activity()
        repo.update(job_id, stage="verify", progress=None)
        progress({"stage": "verify"})
        result = probe(temporary, token)
        output_video = next(s for s in result["streams"] if s.get("codec_type") == "video")
        output_audio = next((s for s in result["streams"] if s.get("codec_type") == "audio"), {})
        if (output_video["codec_name"] != "h264" or output_audio.get("codec_name") != "aac"
                or any(output_video[k] != video[k] for k in ("width", "height"))
                or abs(float(Fraction(output_video["avg_frame_rate"])) - float(Fraction(video["avg_frame_rate"]))) > max(0.05, float(Fraction(video["avg_frame_rate"])) * 0.001)
                or abs(float(result["format"]["duration"]) - duration) > 0.25):
            raise StudioError("export_quality", "MP4 không giữ đúng hình/âm thanh hoặc thời lượng; chưa xuất file lỗi.")
        if temporary.stat().st_size > limits.max_bytes:
            raise StudioError("size_limit", "Video xuất vượt giới hạn dung lượng.")
        verify_input(repo, job_id, plan, token)
        if file_stamp(destination) != plan["existing"]:
            raise StudioError("export_destination_changed", "File đích đã thay đổi trong lúc xuất; chọn lại để xác nhận ghi đè.")
        token.check()
        content_hash = sha256(temporary, token)
        os.replace(temporary, destination)
        repo.save_artifact(job_id, "render", destination, plan["translation_hash"], config_hash(plan), content_hash)
        atomic_json(workspace.owned(job_id) / "export-report.json", {"path": str(destination), "video_copied": copied,
                    "video_encoder": used_encoder, "codec": "h264", "audio_codec": "aac", "preview_hash": plan["preview_hash"], "sha256": content_hash})
        repo.update(job_id, "completed", stage="completed", progress=1.0, output_path=str(destination))
        if plan.get("cleanup_preview"):
            from storage.cleanup import delete_job_previews
            try:
                delete_job_previews(repo, workspace, job_id)
            except StudioError:
                pass
        progress({"stage": "completed", "message": "Đã xuất video: " + str(destination)})
        return destination
    finally:
        temporary.unlink(missing_ok=True)
        progress_path.unlink(missing_ok=True)
