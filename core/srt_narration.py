"""One SRT request to AI33; retain its absolute timeline and durable task ID."""
import json
import os
import wave

from core.narration import translation_input, speech_audio
from core.srt import build_srt, write_srt
from core.timeline_narration import source_video, timeline_plan, frame_count, finish_timeline, LazyAI33
from core.media import probe, check_space
from core.pipeline import config_hash
from storage.narration_settings import validate_settings, validate_mix
from utils.common import StudioError, atomic_json, sha256


def pad_provider_timeline(source, destination, total_frames, last_end_ms, token, limits):
    """Pad video tail; only discard a verified near-silent codec tail, never speech."""
    frames = frame_count(source)
    if frames / 48 < last_end_ms - 250 or frames / 48 > last_end_ms + 1000:
        raise StudioError("srt_audio_duration", "Audio AI33 khác thời lượng SRT dự kiến. Giữ cache/mã xử lý, chưa gắn vào Bản sửa.")
    if total_frames * 2 + 65536 > limits.max_bytes:
        raise StudioError("size_limit", "Audio timeline vượt giới hạn dung lượng.")
    check_space(destination.parent, limits, total_frames * 2 + 65536)
    if frames > total_frames:
        import array
        import sys
        with wave.open(str(source), "rb") as audio:
            audio.setpos(total_frames)
            while data := audio.readframes(48000):
                token.check()
                samples = array.array("h", data)
                if sys.byteorder != "little":
                    samples.byteswap()
                if any(abs(n) > 32 for n in samples):
                    raise StudioError("srt_audio_overflow", "Giọng AI33 vượt cuối video và còn âm thanh. Không cắt lời; giữ cache để kiểm tra SRT.")
    temporary = destination.with_suffix(".part.wav")
    try:
        with wave.open(str(source), "rb") as audio, wave.open(str(temporary), "wb") as output:
            output.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            remaining = min(frames, total_frames)
            while remaining:
                token.check()
                data = audio.readframes(min(48000, remaining))
                if not data:
                    raise StudioError("srt_audio", "Audio AI33 thiếu dữ liệu sample.")
                output.writeframesraw(data)
                remaining -= len(data) // 2
            remaining = max(0, total_frames - frames)
            while remaining:
                token.check()
                chunk = min(48000, remaining)
                output.writeframesraw(b"\0\0" * chunk)
                remaining -= chunk
        token.check()
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return max(0, frames - total_frames)


def run_srt(repo, workspace, job_id, config, token, limits, progress, *, client=None, poll_interval=3):
    from utils.dependencies import require_media_tools
    from core.background import ensure_background
    require_media_tools()
    if not config.get("tts_consent"):
        raise StudioError("tts_consent", "Cần xác nhận gửi SRT và chi phí AI33 trước khi chạy.")
    path, _ = translation_input(repo, workspace, job_id)
    digest = sha256(path, token)
    if digest != config.get("narration_translation_hash"):
        raise StudioError("tts_translation", "Bản dịch đã thay đổi; cần xác nhận SRT mới.")
    rows = json.loads(path.read_text(encoding="utf-8"))["segments"]
    text = build_srt(rows)
    settings = validate_settings(config["tts"])
    if settings["speed"] != 1:
        raise StudioError("srt_speed", "SRT dùng tốc độ 1.0; AI33 tự khớp từng khoảng thời gian.")
    source = source_video(repo, workspace, job_id, token)
    duration = float(probe(source, token)["format"]["duration"])
    if not 0 < duration <= limits.max_duration:
        raise StudioError("duration_limit", "Thời lượng video không hợp lệ hoặc vượt giới hạn.")
    if rows[-1]["end_ms"] > round(duration * 1000):
        raise StudioError("srt_video_duration", "SRT vượt cuối video; sửa timestamp trước khi gửi AI33.")
    plan, total_frames = timeline_plan(rows, duration)
    directory = workspace.owned(job_id)
    folder = directory / "srt-narration"
    folder.mkdir(parents=True, exist_ok=True)
    from storage.output_paths import output_directory
    output = output_directory(config,"transcripts")
    srt_path = output / f"{job_id}.narration.srt"
    write_srt(folder / "input.srt", text)
    write_srt(srt_path, text)
    repo.save_artifact(job_id, "narration_srt", srt_path, digest, config_hash({"format": "srt-v1"}), sha256(srt_path))
    mix = validate_mix(config.get("tts_mix", {}))
    background, warnings = ensure_background(repo, workspace, job_id, source, mix, token, limits, progress)
    report = {"input_hash": digest, "source_hash": sha256(source, token), "settings": settings, "segments": [],
              "input_format": "srt", "srt_path": str(srt_path), "srt_hash": sha256(srt_path),
              "timing_source": "provider_srt", "timing_verification": "AI33 places cues; individual acoustic onsets not independently measured",
              "synchronized_to_video": False, "current_segment": None, "warnings": warnings}
    atomic_json(directory / "narration-timeline.json", report)
    repo.update(job_id, stage="tts", progress=None)
    progress({"stage": "tts", "message": f"Gửi một SRT gồm {len(rows)} đoạn; chờ AI33 tạo audio theo timestamp."})
    raw, _ = speech_audio(directory, text, settings, token, limits, progress, client=client or LazyAI33(),
                          poll_interval=poll_interval, input_format="srt")
    aligned = folder / "timeline.wav"
    report["trimmed_silent_tail_frames"] = pad_provider_timeline(raw, aligned, total_frames, rows[-1]["end_ms"], token, limits)
    clips = [{**slot, "audio_path": str(raw), "audio_scope": "whole_srt", "tempo": None, "timing_source": "provider_srt",
              "requested_end_ms": row["end_ms"]} for row, slot in zip(rows, plan)]
    report["segments"] = clips
    report["warnings"].append("Mốc từng câu do chế độ SRT của AI33 căn; ứng dụng kiểm tra thời lượng toàn file, chưa đo onset âm tiết từng câu. Câu dày có thể bị đọc nhanh.")
    return finish_timeline(repo, workspace, job_id, config, token, limits, progress, rows, source, settings, mix, report, aligned, clips, background)
