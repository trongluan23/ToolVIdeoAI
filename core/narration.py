"""AI33 speech cache plus legacy continuous narration and timeline dispatch."""
import json
import math
import os
import time
from pathlib import Path

from core.pipeline import config_hash, copy_atomic
from core.segments import validate_segments
from core.media import check_space
from providers.ai33 import AI33, audio_url, task_id, status_summary
from storage.narration_settings import validate_settings
from storage.repository import now
from utils.common import StudioError, atomic_json, sha256
from workers.process import run_process
from storage.output_paths import output_directory


def uncertain_translation_rows(rows):
    return [i for i,row in enumerate(rows) if any(marker in row["translated_text"].casefold()
            for marker in ("[không rõ lời gốc]","[unclear source]"))]


def translation_input(repo, workspace, job_id):
    path = workspace.owned(job_id) / "translation.json"
    artifact = repo.artifact(job_id, "translation")
    if not artifact or not path.is_file() or Path(artifact["path"]).resolve() != path.resolve() or sha256(path) != artifact["content_hash"]:
        raise StudioError("tts_translation", "Cần bản dịch hoàn chỉnh đã lưu và còn hợp lệ trước khi tạo giọng.")
    rows = validate_segments(json.loads(path.read_text(encoding="utf-8"))["segments"])
    if not rows or any(not row["translated_text"].strip() for row in rows):
        raise StudioError("tts_translation", "Cần điền đủ bản dịch trước khi tạo giọng; không đọc phần dịch thiếu.")
    text = "\n\n".join(row["translated_text"].strip() for row in rows)
    uncertain = uncertain_translation_rows(rows)
    if uncertain:
        row = rows[uncertain[0]]
        minutes, rest = divmod(row["start_ms"],60000)
        seconds, millis = divmod(rest,1000)
        error = StudioError("translation_uncertain",
            f"Còn {len(uncertain)} đoạn bản dịch cần đối chiếu lời gốc. Đoạn đầu: {row['id']} · {minutes:02}:{seconds:02}.{millis:03}.\n"
            "Dấu [không rõ lời gốc] do bước dịch tạo ra khi chưa xác định được nghĩa từ lời nhận diện. Chạy lại cùng model có thể vẫn nghe sai.\n"
            "Đối chiếu video và sửa ô Bản dịch rồi lưu. Hoặc mở Thao tác khác → Nhận diện lại lời gốc, sau đó dịch; nếu lời gốc đã đúng, chọn Dịch lại toàn bộ lời thoại.")
        error.job_id = job_id
        raise error
    if len(text) > 1_000_000:
        raise StudioError("tts_length", "Kịch bản vượt giới hạn 1.000.000 ký tự của AI33.")
    return path, text


def prepare_narration(repo, workspace, job_id, settings, *, timeline=True, mix=None, input_format="srt"):
    settings = validate_settings(settings)
    from storage.narration_settings import validate_mix
    mix = validate_mix(mix or {})
    job = repo.get(job_id)
    if job["mode"] != "translate" or job["status"] not in ("completed", "awaiting_review", "failed", "cancelled", "interrupted"):
        raise StudioError("tts_state", "Dừng task và lưu bản dịch hoàn chỉnh trước khi tạo giọng.")
    path, _ = translation_input(repo, workspace, job_id)
    if timeline and input_format == "srt":
        from core.srt import build_srt
        build_srt(json.loads(path.read_text(encoding="utf-8"))["segments"])
        settings["speed"] = 1.0
    with repo.db:
        config = json.loads(job["config_json"])
        config["external_narration_active"] = False
        config.update(next_action="tts", tts_remix_only=False, tts=settings, tts_mix=mix, tts_consent=True, narration_translation_hash=sha256(path), tts_mode=("srt" if input_format == "srt" else "timeline") if timeline else "continuous")
        repo.db.execute("UPDATE jobs SET config_json=?, status='queued', stage='tts', progress=NULL, error_code=NULL, error_message=NULL, updated_at=? WHERE id=?",
                        (json.dumps(config), now(), job_id))
        repo.db.execute("DELETE FROM archived_jobs WHERE job_id=?", (job_id,))
        repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage IN ('tts','preview','dubbed_audio','narration_srt','render')", (job_id,))


def cache_paths(directory, text, settings, *, input_format="text"):
    folder = directory / "narration-cache" / config_hash({"api": "ai33-srt-v1" if input_format == "srt" else "ai33-v3", "text": text, "settings": settings})
    folder.mkdir(parents=True, exist_ok=True)
    return folder, folder / "checkpoint.json"


def recover_remote_id(repo, workspace, job_id, remote_id):
    job = repo.get(job_id)
    if job["status"] in ("running", "queued"):
        raise StudioError("job_busy", "Tạm dừng trước khi khôi phục mã xử lý AI33.")
    config = json.loads(job["config_json"])
    if config.get("next_action") != "tts":
        raise StudioError("tts_state", "Task này chưa được yêu cầu tạo giọng.")
    text = active_speech_text(repo, workspace, job_id)
    _, checkpoint = cache_paths(workspace.owned(job_id), text, validate_settings(config["tts"]), input_format="srt" if config.get("tts_mode") == "srt" else "text")
    atomic_json(checkpoint, {"state": "accepted", "task_id": task_id(remote_id.strip())})


def active_speech_text(repo, workspace, job_id):
    config = json.loads(repo.get(job_id)["config_json"])
    path, text = translation_input(repo, workspace, job_id)
    if config.get("tts_mode") == "srt":
        if sha256(path) != config.get("narration_translation_hash"):
            raise StudioError("tts_translation", "Bản dịch đã đổi; không khôi phục mã AI33 của SRT cũ.")
        from core.srt import build_srt
        return build_srt(json.loads(path.read_text(encoding="utf-8"))["segments"])
    if config.get("tts_mode") == "timeline":
        report = json.loads((workspace.owned(job_id) / "narration-timeline.json").read_text(encoding="utf-8"))
        if report.get("input_hash") != sha256(path):
            raise StudioError("tts_translation", "Timeline đã đổi; không gắn mã AI33 vào đoạn khác.")
        rows = json.loads(path.read_text(encoding="utf-8"))["segments"]
        row = next((r for r in rows if r["id"] == report.get("current_segment")), None)
        if not row:
            raise StudioError("tts_state", "Chưa có đoạn đang chờ AI33 để khôi phục.")
        text = row["translated_text"].strip()
    return text


def run_narration(repo, workspace, job_id, config, token, limits, progress, *, client=None, poll_interval=3):
    if config.get("tts_remix_only"):
        from core.remix import run_remix
        return run_remix(repo, workspace, job_id, config, token, limits, progress)
    if config.get("tts_mode") == "srt":
        from core.srt_narration import run_srt
        return run_srt(repo, workspace, job_id, config, token, limits, progress, client=client, poll_interval=poll_interval)
    if config.get("tts_mode") == "timeline":
        from core.timeline_narration import run_timeline
        return run_timeline(repo, workspace, job_id, config, token, limits, progress, client=client, poll_interval=poll_interval)
    if not config.get("tts_consent"):
        raise StudioError("tts_consent", "Cần xác nhận gửi bản dịch tới AI33 và chi phí trước khi tạo giọng.")
    from utils.dependencies import require_media_tools
    require_media_tools()  # Check local tools before any paid submission.
    settings = validate_settings(config["tts"])
    path, text = translation_input(repo, workspace, job_id)
    input_hash = sha256(path, token)
    if input_hash != config.get("narration_translation_hash"):
        raise StudioError("tts_translation", "Bản dịch đã thay đổi sau khi yêu cầu tạo giọng; cần xác nhận lại.")
    repo.update(job_id, stage="tts", progress=None)
    wav, checkpoint = speech_audio(workspace.owned(job_id), text, settings, token, limits, progress, client=client, poll_interval=poll_interval)
    output = output_directory(config,"audio")
    destination = output / f"{job_id}.narration.wav"
    copy_atomic(wav, destination, token, limits, progress)
    if sha256(destination, token) != checkpoint["wav_hash"]:
        raise StudioError("integrity_failed", "Hash file thuyết minh xuất không khớp.")
    duration = audio_duration(destination, token, limits)
    report = {"provider": "ai33", "voice_id": settings["voice_id"], "speed": settings["speed"], "duration": duration,
              "synchronized_to_video": False, "warnings": ["Giọng đọc liên tục theo kịch bản; chưa đồng bộ timestamp hoặc ghép vào video."]}
    atomic_json(output / f"{job_id}.narration.json", report)
    repo.save_artifact(job_id, "tts", wav, input_hash, config_hash(settings), checkpoint["wav_hash"])
    repo.update(job_id, "completed", stage="completed", progress=1.0, output_path=str(destination))
    progress({"stage": "completed", "message": "Đã xuất WAV thuyết minh AI33."})
    return destination


def speech_audio(directory, text, settings, token, limits, progress, *, client=None, poll_interval=3, input_format="text"):
    folder, checkpoint_path = cache_paths(directory, text, settings, input_format=input_format)
    raw, wav = folder / "audio.bin", folder / "narration.wav"
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_path.exists() else {}
    # Cache requires verified content, not just a filename from a partial write.
    valid_wav = wav.is_file() and checkpoint.get("wav_hash") == sha256(wav, token)
    if not valid_wav:
        if client is None:
            from storage.credentials import get_key
            key = get_key("ai33")
            if not key:
                raise StudioError("missing_api_key", "Chưa lưu API key AI33 trong Cài đặt → Giọng đọc.")
            client = AI33(key)
        if not checkpoint.get("task_id"):
            if checkpoint.get("state") == "submitting":
                raise StudioError("tts_submission_unknown", "Chưa biết AI33 đã nhận yêu cầu trước hay chưa. Mở lịch sử AI33 và khôi phục mã xử lý; không tự gửi lại để tránh trừ credits hai lần.")
            if not getattr(client, "allow_submit", True):
                raise StudioError("ai33_existing_only", "Công cụ chỉ đọc mã AI33 đã có; đoạn tiếp theo chưa được tạo. Không gửi yêu cầu hoặc ghi trạng thái đang gửi.")
            token.check()
            check_space(folder, limits)
            checkpoint = {"state": "submitting"}
            atomic_json(checkpoint_path, checkpoint)
            try:
                remote = client.submit(text, settings)
            except StudioError as exc:
                if exc.code in ("ai33_auth", "ai33_access", "ai33_quota", "ai33_request", "ai33_endpoint"):
                    atomic_json(checkpoint_path, {"state": "rejected"})
                raise
            checkpoint = {"state": "accepted", "task_id": task_id(remote)}
            atomic_json(checkpoint_path, checkpoint)
        deadline = time.monotonic() + limits.timeout
        if not raw.is_file() or checkpoint.get("audio_hash") != sha256(raw, token):
            while True:
                token.check()
                if time.monotonic() >= deadline:
                    raise StudioError("tts_timeout", "AI33 chưa xử lý xong trong thời gian chờ. Tiếp tục sẽ dùng lại mã xử lý đã lưu.")
                result = client.poll(checkpoint["task_id"])
                checkpoint["last_status"] = status_summary(result)
                atomic_json(checkpoint_path, checkpoint)
                url = audio_url(result)
                progress({"stage": "tts", "message": "Đang chờ AI33; có thể dừng và tiếp tục bằng mã đã lưu."})
                if url:
                    temporary = folder / "download.part"
                    try:
                        client.download(url, temporary, token, limits)
                        token.check()
                        os.replace(temporary, raw)
                    finally:
                        temporary.unlink(missing_ok=True)
                    checkpoint["audio_hash"] = sha256(raw, token)
                    atomic_json(checkpoint_path, checkpoint)
                    break
                until = min(deadline, time.monotonic() + poll_interval)
                while time.monotonic() < until:
                    token.check()
                    time.sleep(min(0.1, max(0, until - time.monotonic())))
        duration = audio_duration(raw, token, limits)
        needed = int(duration * 48000 * 2) + 65536
        if needed > limits.max_bytes:
            raise StudioError("size_limit", "Audio WAV dự kiến vượt giới hạn dung lượng.")
        check_space(folder, limits, needed)
        temporary = folder / "narration.part.wav"
        try:
            run_process(["ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file,pipe", "-i", str(raw),
                         "-vn", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", "-fs", str(limits.max_bytes + 1), str(temporary)], token, timeout=limits.timeout)
            converted_duration = audio_duration(temporary, token, limits)
            if temporary.stat().st_size > limits.max_bytes:
                raise StudioError("size_limit", "WAV thuyết minh vượt giới hạn dung lượng.")
            if abs(converted_duration - duration) > max(0.25, duration * 0.01):
                raise StudioError("tts_audio", "WAV sau chuyển đổi khác thời lượng audio AI33; không xuất file bị cắt.")
            token.check()
            os.replace(temporary, wav)
        finally:
            temporary.unlink(missing_ok=True)
        checkpoint.update(state="complete", wav_hash=sha256(wav, token))
        atomic_json(checkpoint_path, checkpoint)
    return wav, checkpoint


def audio_duration(path, token, limits):
    raw, _ = run_process(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-show_streams", "-show_format", "-of", "json", str(path)], token, timeout=60)
    try:
        data = json.loads(raw)
        duration = float(data["format"]["duration"])
        if not any(s.get("codec_type") == "audio" for s in data["streams"]) or not math.isfinite(duration) or duration <= 0 or duration > limits.max_duration:
            raise ValueError()
    except (KeyError, ValueError, TypeError):
        raise StudioError("tts_audio", "Audio AI33 thiếu track/thời lượng hợp lệ hoặc vượt giới hạn.") from None
    return duration
