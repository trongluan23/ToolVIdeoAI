"""Targeted local re-recognition (OCR + padded STT) and re-translation for uncertain segments."""
import json, uuid
from pathlib import Path

from core.narration import uncertain_translation_rows, untranslated_translation_rows
from core.segments import validate_segments
from providers.translation import APPROXIMATION_WARNING
from storage.output_paths import output_directory
from storage.repository import now
from utils.common import StudioError, atomic_json, sha256
from utils.config import Limits
from workers.process import run_process

MAX_AUTO_REPAIR_SEGMENTS = 50
PAD_MS = 1500


def _extract_clip_wav(audio_src, out_wav, start_ms, end_ms, token):
    clip_start = max(0, int(start_ms) - PAD_MS)
    dur_sec = max(0.5, (int(end_ms) + PAD_MS - clip_start) / 1000.0)
    run_process([
        "ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file,pipe",
        "-ss", f"{clip_start / 1000.0:.3f}", "-i", str(audio_src), "-t", f"{dur_sec:.3f}",
        "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out_wav),
    ], token, timeout=60)
    return clip_start


def _pick_overlap_text(clip_rows, clip_start_ms, target_start_ms, target_end_ms):
    picked = []
    for r in clip_rows or []:
        s, e = clip_start_ms + int(r.get("start_ms", 0)), clip_start_ms + int(r.get("end_ms", 0))
        mid = (s + e) / 2
        if target_start_ms - 300 <= mid <= target_end_ms + 300 or (min(e, target_end_ms) - max(s, target_start_ms)) > 150:
            if (txt := str(r.get("source_text") or "").strip()):
                picked.append(txt)
    if picked:
        return "".join(picked) if any("\u4e00" <= ch <= "\u9fff" for ch in "".join(picked)) else " ".join(picked)
    all_txt = [str(r.get("source_text") or "").strip() for r in (clip_rows or []) if str(r.get("source_text") or "").strip()]
    return "".join(all_txt) if all_txt else ""


def repair_uncertain_segments(repo, workspace, job_id, token, progress=lambda e: None):
    """Automatically re-recognize (OCR + padded STT) and re-translate ONLY uncertain segments."""
    from core.ocr_subtitles import available as ocr_available, refine as ocr_refine
    from core.speech_pipeline import speech_worker
    from storage.translation_settings import initialize_service

    directory = workspace.owned(job_id)
    tr_path = directory / "translation.json"
    if not tr_path.is_file():
        return {"attempted": False, "resolved": 0, "remaining": 0}
    tr_data = json.loads(tr_path.read_text(encoding="utf-8"))
    rows = validate_segments(tr_data["segments"])
    job = repo.get(job_id)
    config = json.loads(job["config_json"])
    tr_settings = config.get("translation") or {}
    target_lang = tr_data.get("target_language") or tr_settings.get("target", "vi")
    glossary = tr_settings.get("glossary")
    uncertain = uncertain_translation_rows(rows)
    untranslated = untranslated_translation_rows(rows, target_lang, glossary)
    indices = sorted(set(uncertain) | set(untranslated))
    if not indices or (len(indices) > MAX_AUTO_REPAIR_SEGMENTS and len(indices) > len(rows) * 0.5):
        return {"attempted": False, "resolved": 0, "remaining": len(indices)}
    if len(indices) > MAX_AUTO_REPAIR_SEGMENTS:
        indices = sorted((untranslated + [i for i in uncertain if i not in untranslated])[:MAX_AUTO_REPAIR_SEGMENTS])
    stt_targets = [i for i in indices if i in set(uncertain)]

    if not tr_settings.get("provider") or not tr_settings.get("model"):
        service = initialize_service(workspace, repo, config.get("translation"))
        config = repo.use_translation_service(job_id, service)
    limits = Limits(**(config.get("limits") or {}))

    progress({"stage": "automatic", "phase": "speech",
              "message": f"Tự động nhận diện và dịch lại {len(indices)} đoạn chưa rõ/chưa dịch…"})

    repair_dir = directory / "auto-repair"
    repair_dir.mkdir(exist_ok=True)
    updated = [dict(r) for r in rows]
    source_art = repo.artifact(job_id, "source")
    source_video = Path(source_art["path"]) if source_art and Path(source_art["path"]).is_file() else None
    ocr_changed = set()

    # 1. Targeted local OCR on ONLY the uncertain rows (untranslated rows already have clean source_text)
    if stt_targets and source_video and ocr_available():
        try:
            subset = [dict(updated[i]) for i in stt_targets]
            refined, _ = ocr_refine(source_video, subset, directory, token, progress)
            by_id = {r["id"]: r["source_text"] for r in refined}
            for i in stt_targets:
                new_src = (by_id.get(updated[i]["id"]) or "").strip()
                if new_src and new_src != updated[i]["source_text"]:
                    updated[i]["source_text"] = new_src
                    ocr_changed.add(i)
        except Exception:
            pass

    # 2. Targeted padded-clip STT for uncertain segments not already improved by OCR
    audio_src = next((p for p in (directory / "audio.wav", directory / "original_audio.wav", source_video) if p and p.is_file()), None)
    stt_opts = dict(config.get("stt") or {})
    stt_opts["ocr"] = False
    if stt_targets and audio_src:
        for i in stt_targets:
            if i in ocr_changed:
                continue
            token.check()
            row = updated[i]
            clip_dir = repair_dir / f"stt-{row['id']}"
            clip_dir.mkdir(exist_ok=True)
            clip_wav = clip_dir / "clip.wav"
            try:
                clip_start = _extract_clip_wav(audio_src, clip_wav, row["start_ms"], row["end_ms"], token)
                res = speech_worker({
                    "action": "stt", "audio": str(clip_wav), "video": "", "stt": stt_opts,
                    "is_repair_clip": True,
                    "workspace": str(clip_dir), "result": str(clip_dir / "stt-result.json"),
                    "recognition_generation": uuid.uuid4().hex,
                }, clip_dir, token, limits, progress)
                new_src = _pick_overlap_text(res.get("segments") or [], clip_start, row["start_ms"], row["end_ms"]).strip()
                if new_src:
                    updated[i]["source_text"] = new_src
            except StudioError:
                pass
            finally:
                clip_wav.unlink(missing_ok=True)

    # 3. Targeted expanded-context re-translation of ONLY the uncertain IDs (1 small AI call)
    target_ids = [updated[i]["id"] for i in indices]
    tr_cfg = {**(config.get("translation") or {}), "uncertainty_mode": "approximate", "request_generation": uuid.uuid4().hex}
    res = speech_worker({
        "action": "repair_translate",
        "segments": updated,
        "target_ids": target_ids,
        "translation": tr_cfg,
        "workspace": str(repair_dir),
        "result": str(repair_dir / "repair-translate-result.json"),
    }, repair_dir, token, limits, progress)

    repaired_map = {r["id"]: r for r in (res.get("segments") or [])}
    changes = []
    for i in indices:
        sid = updated[i]["id"]
        if sid not in repaired_map:
            continue
        new_row = repaired_map[sid]
        new_tr = str(new_row.get("translated_text") or "").strip()
        if not new_tr:
            continue
        old_tr = updated[i]["translated_text"]
        updated[i]["translated_text"] = new_tr
        updated[i]["audio_path"] = None
        new_warns = [w for w in updated[i].get("warnings", []) if w != APPROXIMATION_WARNING]
        if APPROXIMATION_WARNING in (new_row.get("warnings") or []):
            new_warns.append(APPROXIMATION_WARNING)
        updated[i]["warnings"] = new_warns
        changes.append({"id": sid, "old_source": rows[i]["source_text"], "new_source": updated[i]["source_text"], "old_translation": old_tr, "new_translation": new_tr})

    updated = validate_segments(updated)
    remaining = sorted(set(uncertain_translation_rows(updated)) | set(untranslated_translation_rows(updated, target_lang, glossary)))
    tr_data["segments"] = updated
    atomic_json(tr_path, tr_data)
    atomic_json(output_directory(config, "transcripts") / f"{job_id}.translation.json", tr_data)
    new_tr_hash = sha256(tr_path)

    # Keep transcript.json source_text in sync if present
    stt_path = directory / "transcript.json"
    new_stt_hash = None
    if stt_path.is_file():
        stt_data = json.loads(stt_path.read_text(encoding="utf-8"))
        if len(stt_data.get("segments") or []) == len(updated):
            for stt_r, upd_r in zip(stt_data["segments"], updated):
                if stt_r["id"] == upd_r["id"]:
                    stt_r["source_text"] = upd_r["source_text"]
            atomic_json(stt_path, stt_data)
            atomic_json(output_directory(config, "transcripts") / f"{job_id}.transcript.json", stt_data)
            new_stt_hash = sha256(stt_path)

    config = json.loads(repo.get(job_id)["config_json"])
    config["repaired_translation_hash"] = new_tr_hash
    if "automatic" in config:
        config["automatic"]["repaired_translation_hash"] = new_tr_hash
        if not config.get("narration_translation_hash"):
            config["automatic"]["approved_translation_hash"] = new_tr_hash
    tr_art = repo.artifact(job_id, "translation")
    stt_art = repo.artifact(job_id, "transcript")
    with repo.db:
        if tr_art:
            repo.db.execute("INSERT OR REPLACE INTO artifacts VALUES (?,?,?,?,?,?)",
                            (job_id, "translation", str(tr_path), new_stt_hash or tr_art["input_hash"], tr_art["config_hash"], new_tr_hash))
        if stt_art and new_stt_hash:
            repo.db.execute("INSERT OR REPLACE INTO artifacts VALUES (?,?,?,?,?,?)",
                            (job_id, "transcript", str(stt_path), stt_art["input_hash"], stt_art["config_hash"], new_stt_hash))
        repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage IN ('tts','dubbed_audio','preview','render','narration_srt')", (job_id,))
        repo.db.execute("UPDATE jobs SET config_json=?,updated_at=? WHERE id=?", (json.dumps(config), now(), job_id))

    report = {"attempted": True, "initial_uncertain": len(indices), "resolved": len(indices) - len(remaining),
              "remaining": len(remaining), "changes": changes}
    atomic_json(directory / "auto-repair-report.json", report)
    return report
