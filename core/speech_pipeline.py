import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from core.audio import extract_audio
from core.pipeline import config_hash
from core.segments import validate_segments
from utils.common import StudioError, atomic_json, sha256
from workers.process import run_process
from storage.repository import now
from storage.output_paths import output_directory


def speech_worker(config, directory, token, limits, progress):
    request = directory / f"{config['action']}-request.json"
    error = request.with_suffix(".error.json")
    error.unlink(missing_ok=True)
    atomic_json(request, config)
    read_fd, write_fd = os.pipe()
    reader, writer = os.fdopen(read_fd, "rb"), os.fdopen(write_fd, "wb", buffering=0)
    last_activity = {"at": time.monotonic()}
    def consume():
        with reader:
            for line in reader:
                try:
                    value = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                last_activity["at"] = time.monotonic()
                progress(value)
    thread = threading.Thread(target=consume, daemon=True)
    thread.start()
    try:
        try:
            run_process([sys.executable, "-m", "workers.speech", str(request)], token,
                        timeout=limits.timeout, stdout=writer, stderr=subprocess.DEVNULL,
                        activity=(lambda: last_activity["at"]) if (config["action"] in ("translate", "repair_translate") or config.get("stt",{}).get("ocr")) else None)
        except StudioError as exc:
            if exc.code == "process_failed" and error.exists():
                details = json.loads(error.read_text(encoding="utf-8"))
                raise StudioError(details["code"], details["message"]) from None
            raise
    finally:
        writer.close()
        thread.join(timeout=5)
    return json.loads(Path(config["result"]).read_text(encoding="utf-8"))


def run_speech(repo, workspaces, job_id, source, config, token, limits, progress):
    directory = workspaces.owned(job_id)
    mode = config["mode"]
    stt = config.get("stt", {})
    translation = config.get("translation", {})
    if mode == "translate" and not config.get("cloud_consent"):
        raise StudioError("cloud_consent", "Cần đồng ý gửi transcript lên cloud và chi phí trước khi dịch.")
    def stage(name, input_digest, settings, produce):
        token.check()
        repo.update(job_id, stage=name, progress=None)
        progress({"stage": name})
        path = directory / (name + (".wav" if name in ("audio", "original_audio") else ".json"))
        digest = config_hash(settings)
        artifact = repo.artifact(job_id, name)
        if artifact and artifact["input_hash"] == input_digest and artifact["config_hash"] == digest and path.exists():
            if sha256(path, token) == artifact["content_hash"]:
                return path
        # Remove DB validity before producing a replacement so cancelled writes
        # cannot preserve an obsolete checkpoint.
        with repo.db:
            repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage=?", (job_id, name))
        produce(path)
        token.check()
        repo.save_artifact(job_id, name, path, input_digest, digest, sha256(path, token))
        return path
    source_digest = sha256(source, token)
    previous = repo.artifact(job_id, "original_audio")
    # The 48 kHz stereo WAV (~600 MB/h) is only needed as Demucs input. Without separation,
    # STT reads the source directly. Older jobs keep their original path so caches stay valid.
    legacy = bool(previous and previous["input_hash"] == source_digest and (directory / "original_audio.wav").is_file())
    stt_source = source
    if config.get("separate_vocals") or legacy:
        original = stage("original_audio", source_digest, {"pcm": "s16le"},
                         lambda path: extract_audio(source, path, token, limits))
        stt_source = original
    separation_warnings = []
    if config.get("separate_vocals"):
        if not stt.get("allow_model_download"):
            raise StudioError("model_consent", "Tách giọng Demucs cần cho phép tải model riêng.")
        if importlib.util.find_spec("demucs") is None:
            raise StudioError("missing_demucs", "Chưa cài Demucs tùy chọn. Bỏ chọn tách giọng hoặc cài extra separation.")
        repo.update(job_id, stage="separation", progress=None)
        separated = directory / "separated"
        run_process([sys.executable, "-m", "demucs.separate", "--two-stems", "vocals", "-n", "htdemucs",
                     "-d", "cpu" if stt.get("device", "cpu") != "cuda" else "cuda", "-o", str(separated), str(original)],
                    token, timeout=limits.timeout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        stt_source = separated / "htdemucs" / original.stem / "vocals.wav"
        if not stt_source.exists():
            raise StudioError("separation_failed", "Demucs không tạo được track giọng.")
        background = stt_source.parent / "no_vocals.wav"
        if background.is_file():
            from core.background import MODEL_CONFIG
            repo.save_artifact(job_id, "background", background, sha256(source, token), config_hash(MODEL_CONFIG), sha256(background, token))
        separation_warnings.append("Tách giọng có thể còn sót lời thoại/nhạc; cần nghe kiểm tra thủ công.")
    audio = stage("audio", sha256(stt_source, token), {"sample_rate": 16000, "channels": 1},
                  lambda path: extract_audio(stt_source, path, token, limits, mono=True))
    def transcribe(path):
        data = speech_worker({"action": "stt", "audio": str(audio), "stt": stt,
                              "video": str(source),
                              "recognition_generation": config.get("recognition_generation"),
                              "workspace": str(directory), "result": str(path)}, directory, token, limits, progress)
        data["segments"] = validate_segments(data["segments"])
        data["warnings"] = data.get("warnings", []) + separation_warnings
        atomic_json(path, data)
    transcript_settings = {**stt, "decoder_policy": "context-v6"}
    if stt.get("ocr"):
        from core.ocr_subtitles import POLICY
        transcript_settings.update(ocr_policy=POLICY, video_hash=sha256(source, token))
    if config.get("recognition_generation"):
        transcript_settings["request_generation"] = config["recognition_generation"]
    transcript = stage("transcript", sha256(audio, token), transcript_settings, transcribe)
    if config.get("rerecognize"):
        with repo.db:
            repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage IN ('translation','tts','subtitles','render','preview','dubbed_audio','narration_srt')",(job_id,))
    return finish_transcript(repo, workspaces, job_id, transcript, config, token, limits, progress)


def finish_transcript(repo, workspaces, job_id, transcript, config, token, limits, progress):
    directory = workspaces.owned(job_id)
    mode = config["mode"]
    translation = config.get("translation", {})
    data = json.loads(transcript.read_text(encoding="utf-8"))
    validate_segments(data["segments"])
    final = transcript
    if mode == "translate":
        def translate(path):
            output_dir = output_directory(config,"transcripts")
            partial_export = output_dir / f"{job_id}.translation.partial.json"
            try:
                result = speech_worker({"action": "translate", "segments": data["segments"], "translation": translation,
                                        "workspace": str(directory), "result": str(path), "partial_export": str(partial_export)}, directory, token, limits, progress)
            finally:
                partial = directory / "translation.partial.json"
                if partial.is_file():
                    atomic_json(partial_export, json.loads(partial.read_text(encoding="utf-8")))
                    repo.update(job_id, output_path=str(partial_export))
            result["segments"] = validate_segments(result["segments"])
            result["source_language"] = data.get("language")
            if data.get("ocr"):
                result["ocr"] = data["ocr"]
            result["target_language"] = translation.get("target", "vi")
            atomic_json(path, result)
        final = directory / "translation.json"
        digest = config_hash(translation)
        input_digest = sha256(transcript, token)
        cached = repo.artifact(job_id, "translation")
        if not (cached and cached["input_hash"] == input_digest and cached["config_hash"] == digest
                and final.is_file() and sha256(final, token) == cached["content_hash"]):
            token.check()
            repo.update(job_id, stage="translation", progress=None)
            progress({"stage": "translation"})
            translate(final)
            token.check()
            repo.save_artifact(job_id, "translation", final, input_digest, digest, sha256(final, token))
            from core.narration import uncertain_translation_rows, untranslated_translation_rows
            tr_saved = json.loads(final.read_text(encoding="utf-8"))
            tr_segs = tr_saved.get("segments", [])
            tr_target = tr_saved.get("target_language") or translation.get("target", "vi")
            if uncertain_translation_rows(tr_segs) or untranslated_translation_rows(tr_segs, tr_target, translation.get("glossary")):
                from core.auto_repair import repair_uncertain_segments
                repair_uncertain_segments(repo, workspaces, job_id, token, progress)
    output_dir = output_directory(config,"transcripts")
    for file in (transcript, final):
        atomic_json(output_dir / f"{job_id}.{file.name}", json.loads(file.read_text(encoding="utf-8")))
    destination = output_dir / f"{job_id}.{final.name}"
    repo.update(job_id, "awaiting_review", stage="review", progress=None, output_path=str(destination))
    progress({"stage": "review", "message": "Đã tạo lời thoại. Hãy mở trình sửa để duyệt."})
    return destination


def prepare_translation(repo, workspaces, job_id, translation, *, restart=False):
    directory = workspaces.owned(job_id)
    path = directory / "transcript.json"
    artifact = repo.artifact(job_id, "transcript")
    if not artifact or not path.is_file() or Path(artifact["path"]).resolve() != path.resolve():
        raise StudioError("transcript_changed", "Chưa có lời thoại hợp lệ để dịch trên task này.")
    digest = sha256(path)
    if artifact["content_hash"] != digest:
        raise StudioError("transcript_changed", "Lời thoại đã thay đổi; mở lại task trước khi dịch.")
    validate_segments(json.loads(path.read_text(encoding="utf-8"))["segments"])
    repo.prepare_translation(job_id, translation, digest, restart=restart)


def translate_current(repo, workspaces, job_id, config, token, limits, progress):
    directory = workspaces.owned(job_id)
    transcript = directory / "transcript.json"
    artifact = repo.artifact(job_id, "transcript")
    if not config.get("cloud_consent"):
        raise StudioError("cloud_consent", "Cần đồng ý gửi cloud và chi phí trước khi dịch.")
    if (not artifact or not transcript.is_file() or Path(artifact["path"]).resolve() != transcript.resolve()
            or sha256(transcript, token) != config.get("transcript_hash") or artifact["content_hash"] != config.get("transcript_hash")):
        raise StudioError("transcript_changed", "Lời thoại đã thay đổi; không tự chạy nhận diện lại.")
    return finish_transcript(repo, workspaces, job_id, transcript, config, token, limits, progress)


def translate_existing(repo, workspaces, job_id, config, token, limits, progress):
    if config.get("mode") != "translate" or not config.get("cloud_consent"):
        raise StudioError("cloud_consent", "Cần đồng ý gửi transcript lên cloud và chi phí trước khi dịch.")
    parent_id = config["transcript_parent_job"]
    parent_dir = workspaces.owned(parent_id)
    artifact = repo.artifact(parent_id, "transcript")
    parent_file = parent_dir / "transcript.json"
    expected = config.get("parent_transcript_hash")
    if (not artifact or not parent_file.is_file() or parent_file.resolve() != Path(artifact["path"]).resolve()
            or not parent_file.resolve().is_relative_to(parent_dir)
            or sha256(parent_file, token) != expected or artifact["content_hash"] != expected):
        raise StudioError("transcript_changed", "Transcript gốc bị thiếu hoặc đã thay đổi. Hãy mở lại và tạo yêu cầu dịch mới.")
    data = json.loads(parent_file.read_text(encoding="utf-8"))
    validate_segments(data["segments"])
    directory = workspaces.owned(job_id)
    transcript = directory / "transcript.json"
    atomic_json(transcript, data)
    repo.save_artifact(job_id, "transcript", transcript, expected, config_hash({"parent": parent_id}), sha256(transcript, token))
    return finish_transcript(repo, workspaces, job_id, transcript, config, token, limits, progress)


def save_review(repo, workspaces, job_id, rows, *, approve=False):
    job = repo.get(job_id)
    stopped_tts = json.loads(job["config_json"]).get("next_action") in ("tts", "region_subtitles") and job["status"] in ("failed", "cancelled", "interrupted")
    completed_translation = job["status"] == "completed" and job["mode"] in ("translate","transcribe")
    if job["status"] != "awaiting_review" and not stopped_tts and not completed_translation:
        raise StudioError("review_state", "Chỉ sửa được công việc đang chờ duyệt.")
    directory = workspaces.owned(job_id)
    config = json.loads(job["config_json"])
    name = "translation" if config["mode"] == "translate" else "transcript"
    path = directory / (name + ".json")
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = validate_segments(rows)
    original = data["segments"]
    if len(rows) != len(original) or any((s["id"], s["start_ms"], s["end_ms"]) !=
                                        (r["id"], r["start_ms"], r["end_ms"]) or
                                        job["mode"] == "translate" and s["source_text"] != r["source_text"] for s, r in zip(rows, original)):
        raise StudioError("review_ids", "Không thay đổi ID/timestamp/lời gốc trong trình sửa bản dịch.")
    if approve and config["mode"] == "translate" and any(not s["translated_text"].strip() for s in rows):
        raise StudioError("empty_translation", "Cần điền đủ bản dịch trước khi duyệt.")
    changed = any((s["source_text"],s["translated_text"]) != (r["source_text"],r["translated_text"]) for s,r in zip(rows,original))
    if changed:
        for row in rows:
            row["audio_path"] = None
    data["segments"], data["reviewed"] = rows, approve
    atomic_json(path, data)
    output = output_directory(config,"transcripts") / f"{job_id}.{name}.json"
    atomic_json(output, data)
    artifact = repo.artifact(job_id, name)
    updated_hash = sha256(path)
    # File replacement precedes DB commit; a crash makes the old hash invalid,
    # forcing checkpoint validation rather than using stale downstream artifacts.
    with repo.db:
        if changed:
            repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage IN ('tts','subtitles','render','preview','dubbed_audio','narration_srt')", (job_id,))
            if name == "transcript":
                repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage='translation'",(job_id,))
        if artifact:
            repo.db.execute("UPDATE artifacts SET content_hash=? WHERE job_id=? AND stage=?", (updated_hash, job_id, name))
            if not changed and name == "translation":
                repo.db.execute("UPDATE artifacts SET input_hash=? WHERE job_id=? AND stage IN ('tts','preview','dubbed_audio','narration_srt','render') AND input_hash=?", (updated_hash, job_id, artifact["content_hash"]))
                if config.get("narration_translation_hash") == artifact["content_hash"]:
                    config["narration_translation_hash"] = updated_hash
                    repo.db.execute("UPDATE jobs SET config_json=? WHERE id=?", (json.dumps(config), job_id))
        repo.db.execute("UPDATE jobs SET status=?, stage=?, output_path=?, updated_at=?, progress=? WHERE id=?",
                        ("completed" if approve else "awaiting_review", "completed" if approve else "review", str(output),
                         now(), 1.0 if approve else None, job_id))
    return output
