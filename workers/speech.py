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
    if options.get("device", "cpu") not in ("cpu", "cuda", "auto"):
        raise StudioError("invalid_device", "Device STT không hợp lệ.")
    kwargs = {"local_files_only": not options.get("allow_model_download", False)}
    warnings = []
    def load_cpu():
        return WhisperModel(options.get("model", "small"), device="cpu", compute_type="int8", **kwargs)
    try:
        model = WhisperModel(options.get("model", "small"), device=options.get("device", "cpu"),
                             compute_type="int8" if options.get("device", "cpu") == "cpu" else "float16", **kwargs)
    except Exception:
        if options.get("device") in ("cuda", "auto"):
            try:
                model = load_cpu()
                warnings.append("CUDA không khả dụng; đã chuyển sang CPU int8.")
            except Exception:
                raise StudioError("stt_model", "Không nạp được model STT. Chọn model local hợp lệ hoặc cho phép tải model; kiểm tra dependency.") from None
        else:
            raise StudioError("stt_model", "Không nạp được model STT. Chọn model local hợp lệ hoặc cho phép tải model.") from None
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
                    segments, info = model.transcribe(samples, language=language, task="transcribe", word_timestamps=True,
                        condition_on_previous_text=True, beam_size=5, vad_filter=options.get("vad_filter",False),
                        vad_parameters={"min_silence_duration_ms":500,"threshold":.3,"speech_pad_ms":400}, temperature=0,
                        initial_prompt=" ".join(row["source_text"] for row in all_rows[-4:])[-500:] or None)
                    return list(segments), info
                try:
                    segments, info = infer()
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
    if "tiny" in str(options.get("model", "")).lower():
        warnings.append("Model tiny phù hợp chạy thử; cần duyệt lời gốc kỹ hoặc nhận diện lại bằng model mạnh hơn trước khi dịch.")
    result = {"schema_version": 1, "language": language, "model":options.get("model"), "decoder_policy":"context-v6",
              "warnings": warnings, "segments": validate_segments(cleaned)}
    if options.get("ocr") and language in ("zh", "yue"):
        from core.ocr_subtitles import refine
        del model
        result["segments"], result["ocr"] = refine(config.get("video", ""), result["segments"],
            Path(config["workspace"]), CancellationToken(), lambda event: print(json.dumps(event), flush=True))
        if not result["ocr"]["matched_rows"]:
            result["warnings"].append("Không tìm được phụ đề Trung ổn định ở dải dưới; đang giữ kết quả STT, cần nghe kiểm tra.")
    return result


def main():
    request = Path(sys.argv[1])
    config = json.loads(request.read_text(encoding="utf-8"))
    try:
        if config["action"] == "stt":
            result = transcribe(config)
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
                if config.get("partial_export") and partial.is_file():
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
