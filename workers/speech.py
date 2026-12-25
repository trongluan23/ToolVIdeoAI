"""Heavy STT and cloud calls live in a cancellable subprocess, never Qt threads."""
import json
import sys
import wave
from pathlib import Path

from core.segments import Segment, validate_segments
from dataclasses import asdict
from difflib import SequenceMatcher
from types import SimpleNamespace


def canonical_words(segment):
    """Keep the decoder's Unicode text; word-alignment tokens may split CJK bytes."""
    words = segment.words
    text = getattr(segment,"text",None)
    combined = "".join(w.word for w in words)
    if text is None or text == combined or not combined:
        return words
    owners = [i for i,w in enumerate(words) for _ in w.word]
    repaired = ["" for _ in words]
    for tag,a0,a1,b0,b1 in SequenceMatcher(None,combined,text,autojunk=False).get_opcodes():
        if tag == "delete":
            continue
        for offset,ch in enumerate(text[b0:b1]):
            at = a0+min(max(0,a1-a0-1), offset if tag == "equal" else offset*max(1,a1-a0)//max(1,b1-b0))
            repaired[owners[min(at,len(owners)-1)]] += ch
    return [SimpleNamespace(start=w.start,end=w.end,word=spelling,probability=getattr(w,"probability",1)) for w,spelling in zip(words,repaired) if spelling]
from utils.common import CancellationToken, StudioError, atomic_json


def windows(duration_ms, chunk_ms=300000, overlap_ms=2000):
    if not 0 <= overlap_ms < chunk_ms or chunk_ms <= 0:
        raise ValueError("Invalid chunk overlap")
    start = 0
    while start < duration_ms:
        end = min(start + chunk_ms, duration_ms)
        yield start, end
        if end == duration_ms:
            break
        start = end - overlap_ms


def select_words(segments, offset, left, right, duration):
    rows = []
    def emit(segment, words=None):
        if words:
            start = offset + round(words[0].start*1000)
            end = offset + round(words[-1].end*1000)
            text = "".join(w.word for w in words).strip()
        else:
            start, end = offset+round(segment.start*1000), offset+round(segment.end*1000)
            text = segment.text.strip()
        start, end = max(0,start), min(duration,end)
        if not text or end <= start:
            return
        warnings = []
        if "\ufffd" in text:
            warnings.append("Lời gốc có ký tự lỗi; cần nghe lại và sửa trước khi dịch.")
        probabilities = [getattr(w,"probability",1) for w in (words or [])]
        if (getattr(segment,"avg_logprob",0) < -1 or getattr(segment,"compression_ratio",0) > 2.4
                or probabilities and sum(probabilities)/len(probabilities) < .55):
            warnings.append("STT chưa chắc: nghe lại và sửa lời gốc trước khi dịch.")
        rows.append({"start_ms":start,"end_ms":end,"source_text":text,**({"warnings":warnings} if warnings else {})})
    for segment in segments:
        if segment.words:
            words = [w for w in canonical_words(segment) if left <= offset+(w.start+w.end)*500 < right]
            group = []
            length = 0
            for word in words:
                if group and (word.end-group[0].start > 6 or length+len(word.word) > 60 or word.start-group[-1].end > .6):
                    emit(segment,group)
                    group, length = [], 0
                group.append(word)
                length += len(word.word)
                if word.word.rstrip().endswith((".","!","?","。","！","？")):
                    emit(segment,group)
                    group, length = [], 0
            if group:
                emit(segment,group)
        elif left <= offset+(segment.start+segment.end)*500 < right:
            emit(segment)
    return rows


def merge_short_cues(rows):
    """Alignment occasionally leaves a syllable in a sub-200 ms cue."""
    result = []
    for source in rows:
        row = dict(source)
        if result and result[-1]["end_ms"]-result[-1]["start_ms"] < 200 and row["start_ms"]-result[-1]["end_ms"] <= 200:
            previous = result.pop()
            row["start_ms"] = previous["start_ms"]
            row["source_text"] = previous["source_text"]+row["source_text"]
            row["warnings"] = list(dict.fromkeys(previous.get("warnings",[])+row.get("warnings",[])))
        result.append(row)
    if len(result)>1 and result[-1]["end_ms"]-result[-1]["start_ms"] < 200 and result[-1]["start_ms"]-result[-2]["end_ms"] <= 200:
        tail=result.pop()
        result[-1]["end_ms"]=tail["end_ms"]
        result[-1]["source_text"]+=tail["source_text"]
        result[-1]["warnings"]=list(dict.fromkeys(result[-1].get("warnings",[])+tail.get("warnings",[])))
    return result


STT_AUTO_FIX_WARNINGS = (
    "STT chưa chắc: nghe lại và sửa lời gốc trước khi dịch.",
    "Lời gốc có ký tự lỗi; cần nghe lại và sửa trước khi dịch.",
)
MAX_STT_AUTO_FIX = 60
STT_FIX_PAD_MS = 1500


def _join_texts(texts):
    joined = "".join(texts)
    return joined if any("\u4e00" <= ch <= "\u9fff" for ch in joined) else " ".join(texts)


def _auto_fix_stt_segments(model, audio, cleaned, duration, language, on_progress=lambda e: None):
    """Re-decode flagged low-confidence/corrupted cues in-memory using padded clean clips."""
    import numpy as np
    flagged = [i for i, r in enumerate(cleaned) if any(w in STT_AUTO_FIX_WARNINGS for w in r.get("warnings", []))]
    if not flagged:
        return None
    if len(flagged) > MAX_STT_AUTO_FIX:
        flagged.sort(key=lambda i: ("\ufffd" not in cleaned[i]["source_text"], -sum(1 for w in cleaned[i].get("warnings", []) if w in STT_AUTO_FIX_WARNINGS), i))
        flagged = sorted(flagged[:MAX_STT_AUTO_FIX])
    on_progress({"stage": "stt", "message": f"Tự động nhận diện lại {len(flagged)} đoạn STT chưa chắc…"})
    fixed_ids = []
    with wave.open(str(audio), "rb") as stream:
        for idx in flagged:
            row = cleaned[idx]
            clip_start = max(0, row["start_ms"] - STT_FIX_PAD_MS)
            clip_end = min(duration, row["end_ms"] + STT_FIX_PAD_MS)
            if clip_end <= clip_start:
                continue
            stream.setpos(clip_start * 16)
            samples = np.frombuffer(stream.readframes((clip_end - clip_start) * 16), dtype=np.int16).astype(np.float32) / 32768.0
            try:
                segs, _ = model.transcribe(
                    samples, language=language, task="transcribe", word_timestamps=True,
                    condition_on_previous_text=False, beam_size=5, vad_filter=False,
                    temperature=(0.0, 0.2, 0.4), initial_prompt=None,
                )
                segs = list(segs)
            except Exception:
                continue
            cand_rows = select_words(segs, clip_start, max(clip_start, row["start_ms"] - 300),
                                     min(clip_end, row["end_ms"] + 300) + 1, duration)
            cand_texts = [c["source_text"].strip() for c in cand_rows if c.get("source_text", "").strip()]
            if not cand_texts:
                continue
            cand_text = _join_texts(cand_texts)
            if "\ufffd" in cand_text:
                continue
            cand_bad = sum(1 for c in cand_rows for w in c.get("warnings", []) if w in STT_AUTO_FIX_WARNINGS)
            orig_bad = sum(1 for w in row.get("warnings", []) if w in STT_AUTO_FIX_WARNINGS)
            if cand_bad < orig_bad:
                row["source_text"] = cand_text
                row["warnings"] = [w for w in row.get("warnings", []) if w not in STT_AUTO_FIX_WARNINGS]
                fixed_ids.append(row["id"])
    return {"attempted": len(flagged), "fixed": len(fixed_ids), "ids": fixed_ids}


def transcribe(config):
    import numpy as np
    from faster_whisper import WhisperModel
    from core.pipeline import config_hash
    from utils.common import sha256
    audio = Path(config["audio"])
    options = config["stt"]
    if options.get("ocr"):
        from core.ocr_subtitles import model_paths
        model_paths()  # Fail before STT if the explicitly requested local OCR is missing.
    requested_device = options.get("device", "cpu")
    if requested_device not in ("cpu", "cuda", "auto"):
        raise StudioError("invalid_device", "Device STT không hợp lệ.")
    kwargs = {"local_files_only": not options.get("allow_model_download", False)}
    warnings = []
    model_name = options.get("model", "small")
    def load_cpu():
        from utils.dependencies import cpu_threads
        # On Apple Silicon use the performance cores (CTranslate2's default of 4 threads leaves most of an M-chip idle).
        return WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=cpu_threads(), **kwargs)
    def has_cuda():
        try:
            import ctranslate2
            return ctranslate2.get_cuda_device_count() > 0
        except Exception:
            return False
    def load_model():
        if requested_device == "cpu" or (requested_device == "auto" and not has_cuda()):
            try:
                return load_cpu()
            except Exception:
                raise StudioError("stt_model", "Không nạp được model STT. Chọn model local hợp lệ hoặc cho phép tải model.") from None
        for ct in ("float16", "int8_float16"):
            try:
                return WhisperModel(model_name, device="cuda", compute_type=ct, **kwargs)
            except Exception:
                continue
        try:
            loaded = load_cpu()
            warnings.append("CUDA không khả dụng; đã chuyển sang CPU int8.")
            return loaded
        except Exception:
            raise StudioError("stt_model", "Không nạp được model STT. Chọn model local hợp lệ hoặc cho phép tải model; kiểm tra dependency.") from None

    class LazyModel:
        """Load Whisper only on the first cache miss, so fully cached resumes skip GBs of RAM/VRAM."""
        loaded = None
        def transcribe(self, *args, **kw):
            if self.loaded is None:
                self.loaded = load_model()
            return self.loaded.transcribe(*args, **kw)
    model = LazyModel()
    cache_dir = Path(config["workspace"]) / "stt-chunks"
    cache_dir.mkdir(exist_ok=True)
    cache_settings = {"audio": sha256(audio), "options": options, "decoder_policy": "context-v6"}
    if config.get("recognition_generation"):
        cache_settings["request_generation"] = config["recognition_generation"]
    digest = config_hash(cache_settings)
    all_rows = []
    language = options.get("language") or None
    with wave.open(str(audio), "rb") as stream:
        if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) != (1, 2, 16000):
            raise StudioError("stt_audio", "STT yêu cầu WAV mono PCM16 16000Hz.")
        duration = round(stream.getnframes() * 1000 / 16000)
        chunks = list(windows(duration, options.get("chunk_ms", 300000), options.get("overlap_ms", 2000)))
        for i, (start, end) in enumerate(chunks):
            cache = cache_dir / f"{digest}-{i:05d}.json"
            saved = None
            if cache.exists():
                try:
                    candidate = json.loads(cache.read_text(encoding="utf-8"))
                    validate_segments(candidate["segments"])
                    saved = candidate
                except (ValueError, KeyError, StudioError):
                    pass
            if saved is None:
                stream.setpos(start * 16)
                samples = np.frombuffer(stream.readframes((end - start) * 16), dtype=np.int16).astype(np.float32) / 32768.0
                def infer():
                    is_repair = bool(config.get("is_repair_clip"))
                    segments, info = model.transcribe(
                        samples, language=language, task="transcribe", word_timestamps=True,
                        condition_on_previous_text=not is_repair, beam_size=5,
                        vad_filter=False if is_repair else options.get("vad_filter", False),
                        vad_parameters={"min_silence_duration_ms":500,"threshold":.3,"speech_pad_ms":400},
                        temperature=(0.0, 0.2, 0.4) if is_repair else 0,
                        initial_prompt=None if is_repair else (" ".join(row["source_text"] for row in all_rows[-4:])[-500:] or None),
                    )
                    return list(segments), info
                try:
                    segments, info = infer()
                except StudioError:
                    raise
                except Exception:
                    if options.get("device") not in ("cuda", "auto") or warnings:
                        raise StudioError("stt_failed", "STT thất bại; kiểm tra model, audio và bộ nhớ.") from None
                    model = load_cpu()
                    warnings.append("CUDA suy luận lỗi; đã chuyển sang CPU int8.")
                    segments, info = infer()
                overlap = options.get("overlap_ms", 2000)
                raw = select_words(segments, start, start + (overlap / 2 if i else 0),
                                   end - (overlap / 2 if i < len(chunks) - 1 else 0) + (1 if i == len(chunks) - 1 else 0), duration)
                saved = {"language": info.language, "segments": [asdict(Segment(f"chunk-{j}", **r)) for j, r in enumerate(raw)]}
                atomic_json(cache, saved)
            language = language or saved["language"]
            all_rows.extend(saved["segments"])
            print(json.dumps({"stage": "stt", "completed_chunks": i + 1, "total_chunks": len(chunks)}), flush=True)
    all_rows.sort(key=lambda s: (s["start_ms"], s["end_ms"]))
    cleaned = []
    for row in all_rows:
        if cleaned and row["source_text"].strip() == cleaned[-1]["source_text"].strip() and row["start_ms"] < cleaned[-1]["end_ms"]:
            continue
        if cleaned and row["start_ms"] < cleaned[-1]["end_ms"]:
            if row["end_ms"] <= cleaned[-1]["end_ms"]:
                cleaned[-1]["source_text"] += row["source_text"]
                cleaned[-1]["warnings"] = list(dict.fromkeys(cleaned[-1].get("warnings",[])+row.get("warnings",[])))
                continue
            row["start_ms"] = cleaned[-1]["end_ms"]
        row["id"] = f"s{len(cleaned) + 1:06d}"
        cleaned.append(row)
    cleaned = merge_short_cues(cleaned)
    for i, row in enumerate(cleaned):
        row["id"] = f"s{i+1:06d}"
    stt_auto_fixed = None
    if options.get("auto_fix", True) and not config.get("is_repair_clip"):
        stt_auto_fixed = _auto_fix_stt_segments(model, audio, cleaned, duration, language,
                                                lambda event: print(json.dumps(event), flush=True))
    if "tiny" in str(options.get("model", "")).lower():
        warnings.append("Model tiny phù hợp chạy thử; cần duyệt lời gốc kỹ hoặc nhận diện lại bằng model mạnh hơn trước khi dịch.")
    result = {"schema_version": 1, "language": language, "model":options.get("model"), "decoder_policy":"context-v6",
              "warnings": warnings, "segments": validate_segments(cleaned)}
    if stt_auto_fixed:
        result["stt_auto_fixed"] = stt_auto_fixed
    if options.get("ocr") and language in ("zh", "yue"):
        from core.ocr_subtitles import refine
        del model
        result["segments"], result["ocr"] = refine(config.get("video", ""), result["segments"],
            Path(config["workspace"]), CancellationToken(), lambda event: print(json.dumps(event), flush=True))
        if not result["ocr"]["matched_rows"]:
            result["warnings"].append("Không tìm được phụ đề Trung ổn định ở dải dưới; đang giữ kết quả STT, cần nghe kiểm tra.")
    return result


def repair_translate(config, translator=None, on_progress=lambda e: None):
    from core.translation import backoff, validate_response
    from providers.errors import provider_error
    from providers.translation import APPROXIMATION_WARNING, make_translator
    from providers.translation_retry import retry_delay

    tr = config["translation"]
    owned = translator is None
    if owned:
        translator = make_translator(tr["provider"], tr["model"], tr.get("max_output_tokens", 4096), tr.get("uncertainty_mode", "approximate"))
    token = CancellationToken()
    try:
        rows = config["segments"]
        target_set = set(config["target_ids"])
        idx_list = [i for i, r in enumerate(rows) if r["id"] in target_set]
        out_segments = []
        target_lang = tr.get("target", "vi")
        glossary = tr.get("glossary", {})
        for pos in range(0, len(idx_list), 5):
            chunk_idxs = idx_list[pos:pos + 5]
            batch = [rows[i] for i in chunk_idxs]
            batch_ids = {b["id"] for b in batch}
            lo, hi = max(0, chunk_idxs[0] - 6), min(len(rows), chunk_idxs[-1] + 7)
            ctx = [{**rows[j], "context_side": "before" if j < chunk_idxs[0] else "after"}
                   for j in range(lo, hi) if rows[j]["id"] not in batch_ids]
            attempt, rate_attempt, waited = 0, 0, 0
            while True:
                try:
                    parsed = validate_response(translator.translate(batch, ctx, target_lang, glossary), batch, include_metadata=True, target=target_lang, glossary=glossary)
                    break
                except Exception as exc:
                    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
                    if status in (400, 401, 402, 403, 404):
                        raise provider_error(exc) from None
                    if status == 429:
                        delay = retry_delay(exc, rate_attempt)
                        if delay is None:
                            raise provider_error(exc) from None
                        if rate_attempt >= 8 or waited + delay > 1800:
                            raise StudioError("provider_rate_limit", "Provider vẫn giới hạn tần suất khi tự động sửa đoạn chưa rõ.") from None
                        remaining = delay
                        while remaining > 0:
                            on_progress({"stage": "translate", "retry_after_seconds": remaining,
                                         "message": f"Provider giới hạn tần suất; tự tiếp tục sửa lời sau {remaining} giây."})
                            step = min(5, remaining)
                            backoff(token, step)
                            remaining -= step
                        waited += delay
                        rate_attempt += 1
                        continue
                    if attempt >= 2:
                        if isinstance(exc, StudioError):
                            raise
                        raise provider_error(exc) from None
                    backoff(token, 2 ** attempt)
                    attempt += 1
            for b in batch:
                item = parsed[b["id"]]
                warns = [APPROXIMATION_WARNING] if item["approximate"] else []
                out_segments.append({**b, "translated_text": item["translated_text"], "warnings": warns})
            on_progress({"stage": "translate", "completed_segments": len(out_segments), "total_segments": len(idx_list)})
        return {"schema_version": 1, "segments": out_segments}
    finally:
        if owned:
            translator.close()


def main():
    request = Path(sys.argv[1])
    config = json.loads(request.read_text(encoding="utf-8"))
    try:
        if config["action"] == "stt":
            result = transcribe(config)
        elif config["action"] == "repair_translate":
            result = repair_translate(config, on_progress=lambda event: print(json.dumps(event), flush=True))
        else:
            from providers.translation import make_translator
            from core.translation import translate_segments
            class LazyTranslator:
                client = None
                def translate(self, *args):
                    if self.client is None:
                        self.client = make_translator(config["translation"]["provider"], config["translation"]["model"], config["translation"].get("max_output_tokens", 4096), config["translation"].get("uncertainty_mode","strict"))
                    return self.client.translate(*args)
                def close(self):
                    if self.client is not None:
                        self.client.close()
            translator = LazyTranslator()
            def publish_translation(event):
                partial = request.parent / "translation.partial.json"
                if config.get("partial_export") and event.get("partial_written", True) and partial.is_file():
                    atomic_json(config["partial_export"], json.loads(partial.read_text(encoding="utf-8")))
                print(json.dumps(event), flush=True)
            try:
                result = {"schema_version": 1, "segments": translate_segments(
                    config["segments"], translator, config["translation"], Path(config["workspace"]),
                    CancellationToken(), publish_translation)}
            finally:
                translator.close()
        atomic_json(Path(config["result"]), result)
        return 0
    except Exception as exc:
        atomic_json(request.with_suffix(".error.json"), {"code": exc.code if isinstance(exc, StudioError) else "speech_failed",
                    "message": str(exc) if isinstance(exc, StudioError) else "Xử lý lời thoại thất bại; kiểm tra dependency/model/provider. Chi tiết nhạy cảm đã được ẩn."})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
