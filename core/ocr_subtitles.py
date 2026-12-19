"""Conservative, local subtitle evidence for speech recognition. No network calls."""
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
import re

from core.segments import validate_segments
from utils.common import StudioError, atomic_json, sha256
from core.pipeline import config_hash

POLICY = "subtitle-evidence-v6-style"
MODEL_FILES = {"Det": "PP-OCRv6_det_small.onnx", "Rec": "PP-OCRv6_rec_small.onnx",
               "Cls": "ch_ppocr_mobile_v2.0_cls_mobile.onnx"}


def model_paths():
    import importlib.util
    if any(importlib.util.find_spec(name) is None for name in ("onnxruntime", "cv2", "pypinyin")):
        raise StudioError("missing_ocr", "Thiếu thành phần OCR local. Cài đầy đủ tùy chọn ocr trước khi bật đối chiếu phụ đề.")
    spec = importlib.util.find_spec("rapidocr")
    if spec is None:
        raise StudioError("missing_ocr", "Chưa cài OCR local. Cài tùy chọn ocr hoặc tắt Đối chiếu phụ đề gốc.")
    directory = Path(spec.origin).parent / "models"
    paths = {key: directory / name for key, name in MODEL_FILES.items()}
    if not all(p.is_file() for p in paths.values()):
        raise StudioError("ocr_model", "Thiếu model OCR local; cài lại tùy chọn ocr. Không tự tải model khi đang xử lý.")
    return paths


def available():
    try:
        model_paths()
        return True
    except StudioError:
        return False


def normalized(text):
    return "".join(re.findall(r"[\u3400-\u9fffA-Za-z0-9]", text)).lower()


def select_line(result, width, height):
    """Discard vertical watermarks; favor a horizontal line near the bottom."""
    boxes = []
    if result.boxes is None or result.txts is None or result.scores is None:
        return None
    for box, text, score in zip(result.boxes, result.txts, result.scores):
        xs, ys = [float(p[0]) for p in box], [float(p[1]) for p in box]
        bw, bh = max(xs)-min(xs), max(ys)-min(ys)
        if (float(score) < .60 or not re.search(r"[\u3400-\u9fff]", text)
                or bh < 8 or bw < .4*bh
                or not .15*width < (min(xs)+max(xs))/2 < .9*width):
            continue
        boxes.append((min(xs), max(xs), (min(ys)+max(ys))/2, bh, str(text).strip(), float(score)))
    lines = []
    for box in sorted(boxes, key=lambda b:b[2]):
        line = next((line for line in lines if abs(line[0][2]-box[2]) < .5*max(line[0][3],box[3])), None)
        if line is None:
            lines.append([box])
        else:
            line.append(box)
    choices = []
    for line in lines:
        line.sort()
        text = "".join(b[4] for b in line)
        score = sum(len(b[4])*b[5] for b in line)/max(1,len(text))
        if (score >= .90 and len(normalized(text)) >= 2 and line[-1][1]-line[0][0] >= width*.08
                and line[0][0] > 5 and line[-1][1] < width-5):
            choices.append((max(b[2] for b in line), text, score, line[0][0], line[-1][1], max(b[3] for b in line)))
    if not choices:
        return None
    bottom = max(choices)
    _, text, score, left, right, line_height = bottom
    upper = [line for line in choices if height*.25 < line[0] < bottom[0]-.5*line_height
             and bottom[0]-line[0] <= 2.5*max(line_height,line[5])
             and abs((line[3]+line[4])/2-(left+right)/2) <= width*.25]
    if upper:
        line = max(upper)
        score = (score*len(text)+line[2]*len(line[1]))/(len(text)+len(line[1]))
        text = line[1]+text
    top = min(line[0]-line[5]/2 for line in ([bottom,max(upper)] if upper else [bottom]))
    low = bottom[0]+line_height/2
    return {"text": text, "score": score, "region":{"x":.02,"y":top/height,"w":.96,"h":(low-top)/height},
            "style_line":{"text":bottom[1],"x":left/width,"y":(bottom[0]-line_height/2)/height,
                          "w":(right-left)/width,"h":line_height/height}}


def consensus(samples):
    valid = [(ms, item) for ms, item in samples if item and item["score"] >= .90]
    counts = Counter(normalized(item["text"]) for _, item in valid)
    if not counts:
        return None
    key, count = counts.most_common(1)[0]
    agreed = [(ms, item) for ms, item in valid if normalized(item["text"]) == key]
    if count < 2 or max(ms for ms, _ in agreed)-min(ms for ms, _ in agreed) < 80:
        return None
    return max((item for _, item in agreed), key=lambda item: item["score"])


def reconcile(rows, evidence):
    """Join STT fragments of one caption before comparing, keeping the first ID."""
    rows = validate_segments(rows)
    evidence = list(evidence)
    if len(evidence) != len(rows):
        raise StudioError("ocr_alignment", "Số đoạn đối chiếu OCR không khớp lời nhận diện.")
    # A very short vocative may end just before the frame samples of its own
    # STT cue. Attach it to the caption that actually contains it, so adding the
    # full caption does not repeat that spoken word in a neighboring cue.
    for index, item in enumerate(list(evidence)):
        if not item:
            continue
        text = normalized(item["text"])
        for neighbor, edge in ((index-1, "prefix"), (index+1, "suffix")):
            if not 0 <= neighbor < len(rows):
                continue
            short = normalized(rows[neighbor]["source_text"])
            gap = (rows[index]["start_ms"]-rows[neighbor]["end_ms"] if neighbor < index else
                   rows[neighbor]["start_ms"]-rows[index]["end_ms"])
            matches = text.startswith(short) if edge == "prefix" else text.endswith(short)
            current = normalized(rows[index]["source_text"])
            already_included = current.startswith(short) if edge == "prefix" else current.endswith(short)
            if (0 < len(short) <= 3 and len(text) > 2*len(short) and gap <= 350 and matches and not already_included):
                evidence[neighbor] = item
    output, changes, unresolved, regions, styles = [], [], [], [], []
    i = 0
    while i < len(rows):
        item = evidence[i]
        end = i+1
        if item and len(normalized(item["text"])) >= 4:
            while (end < len(rows) and evidence[end]
                   and normalized(evidence[end]["text"]) == normalized(item["text"])
                   and rows[end].get("speaker_id") == rows[i].get("speaker_id")
                   and rows[end]["start_ms"]-rows[end-1]["end_ms"] <= 350):
                end += 1
        group = rows[i:end]
        old = "".join(r["source_text"] for r in group)
        a, b = normalized(old), normalized(item["text"]) if item else ""
        ratio = SequenceMatcher(None, a, b, autojunk=False).ratio() if b else 0
        from pypinyin import lazy_pinyin
        sounds_a = [lazy_pinyin(ch)[0] for ch in a]
        sounds_b = [lazy_pinyin(ch)[0] for ch in b]
        alignment = SequenceMatcher(None, sounds_a, sounds_b, autojunk=False)
        phonetic = alignment.ratio() if b else 0
        # Never replace speech with unrelated screen labels, even at high OCR confidence.
        accepted = bool(b and .60 <= len(b)/max(1,len(a)) <= 1.6 and (ratio >= .45 or phonetic >= .72))
        if accepted:
            # Captions can omit an interjection or wrap a trailing phrase onto
            # another line. OCR must never silently delete that spoken material.
            codes = alignment.get_opcodes()
            symbols = re.findall(r"[\u3400-\u9fffA-Za-z0-9]",old)
            prefix = "".join(symbols[:codes[0][2]]) if codes and codes[0][0] == "delete" else ""
            suffix = "".join(symbols[codes[-1][1]:]) if codes and codes[-1][0] == "delete" else ""
            text = prefix + item["text"] + suffix
            negation_changed = any(a.count(word) != normalized(text).count(word) for word in ("不","没","无","未","别","非"))
            internal_loss = any(tag == "delete" and a0 > 0 and a1 < len(a) and a1-a0 >= 2
                                for tag,a0,a1,_,_ in codes)
            if negation_changed or internal_loss:
                output.extend(group)
                unresolved.append({"ids":[r["id"] for r in group], "stt_text":old,
                                   "ocr_text":item["text"], "reason":"meaning_conflict_or_missing_speech"})
                i = end
                continue
            row = {**group[0], "end_ms": group[-1]["end_ms"], "source_text": text,
                   "warnings": list(dict.fromkeys(w for r in group for w in r.get("warnings", [])))}
            if prefix or suffix:
                row["warnings"].append("OCR chưa bao phủ hết câu; đã giữ phần lời nhận diện ngoài phụ đề, cần đối chiếu.")
            output.append(row)
            if item.get("region"):
                regions.append(item["region"])
            if item.get("style_line") and "sample_ms" in item:
                line=item["style_line"]
                styles.append({"ms":item["sample_ms"],"text":line["text"],
                    "x":.04+line["x"]*.93,"y":.68+line["y"]*.30,
                    "w":line["w"]*.93,"h":line["h"]*.30})
            if a != b or len(group) > 1:
                changes.append({"ids": [r["id"] for r in group], "start_ms": row["start_ms"],
                                "end_ms": row["end_ms"], "stt_text": old, "ocr_text": item["text"],
                                "score": item["score"], "similarity": round(ratio,3), "phonetic_similarity": round(phonetic,3),
                                "result_text": text, "preserved_stt_prefix": prefix, "preserved_stt_suffix": suffix})
        else:
            output.extend(group)
            if item:
                unresolved.append({"ids": [r["id"] for r in group], "stt_text": old,
                                   "ocr_text": item["text"], "reason": "insufficient_alignment"})
        i = end
    report = {"policy": POLICY, "changes": changes, "unresolved": unresolved,
              "matched_rows": sum(bool(e) for e in evidence)}
    report["style_samples"] = list({s["ms"]:s for s in styles}.values())[:12]
    if len(regions) >= 3:
        # OCR coordinates are in the lower source strip; cover every accepted
        # subtitle line and leave enough room for legible Vietnamese wrapping.
        top = max(.50, .68 + min(r["y"] for r in regions)*.30 - .02)
        bottom = min(.98, .68 + max(r["y"]+r["h"] for r in regions)*.30 + .02)
        top = max(.50,min(top,bottom-.18))
        report["recommended_region"] = {"x":.02,"y":top,"w":.96,"h":bottom-top}
    return validate_segments(output), report


def _valid_cached_item(value):
    return value is None or (isinstance(value, dict) and isinstance(value.get("text"), str) and 0 <= value.get("score", -1) <= 1)


def _load_frame_cache(cache_dir):
    import json
    cache = {}
    bundle = cache_dir / "frames-cache.json"
    if bundle.is_file():
        try:
            raw = json.loads(bundle.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if _valid_cached_item(v):
                        cache[str(k)] = v
        except (ValueError, OSError):
            pass
    return cache


def _read_legacy_frame(cache_dir, ms):
    import json
    path = cache_dir / f"{ms}.json"
    if not path.is_file():
        return False, None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if _valid_cached_item(value):
            return True, value
    except (ValueError, TypeError, AttributeError, OSError):
        pass
    return False, None


def refine(video, rows, directory, token, progress=lambda event: None, *, engine=None, cache_dir=None, direct_seek=False):
    import cv2, json, os
    from concurrent.futures import ThreadPoolExecutor
    video, directory = Path(video), Path(directory)
    cache_root = Path(cache_dir) if cache_dir is not None else directory
    if not video.is_file():
        raise StudioError("ocr_source", "Không tìm thấy video nguồn để đối chiếu OCR.")
    rows = validate_segments(rows)
    cv2.setNumThreads(1)
    models = model_paths() if engine is None else {}
    signature = config_hash({"video": sha256(video, token), "policy": POLICY,
                             "models": {key: sha256(p, token) for key, p in models.items()}})
    cache = cache_root / "ocr-frames" / signature
    cache.mkdir(parents=True, exist_ok=True)
    proxy = cache / "subtitle-strip.avi"
    marker = cache / "proxy.json"

    frame_cache = _load_frame_cache(cache)
    dirty_since_flush = 0
    bundle_path = cache / "frames-cache.json"

    def flush_cache():
        nonlocal dirty_since_flush
        if dirty_since_flush:
            atomic_json(bundle_path, frame_cache)
            dirty_since_flush = 0

    def frame_spec(row, fraction):
        requested = row["start_ms"] + fraction * (row["end_ms"] - row["start_ms"])
        frame_index = max(0, round(requested * 6 / 1000))
        return frame_index, round(frame_index * 1000 / 6)

    def _preload_cached(specs):
        nonlocal dirty_since_flush
        missing_any = False
        for _, ms in specs:
            key = str(ms)
            if key in frame_cache:
                continue
            ok_legacy, legacy_val = _read_legacy_frame(cache, ms)
            if ok_legacy:
                frame_cache[key] = legacy_val
                dirty_since_flush += 1
            else:
                missing_any = True
        return not missing_any

    # Check whether every required frame is already cached before spawning FFmpeg or loading RapidOCR.
    all_cached = True
    for r in rows:
        s1, s2 = frame_spec(r, .25), frame_spec(r, .75)
        if not _preload_cached((s1, s2)):
            all_cached = False; break
        if consensus([(s1[1], frame_cache[str(s1[1])]), (s2[1], frame_cache[str(s2[1])])]) is None:
            if not _preload_cached((frame_spec(r, .5),)):
                all_cached = False; break

    capture = None
    direct = False
    engines, workers = [], 1
    completed_cleanly = False
    if not all_cached:
        if engine is None:
            from rapidocr import RapidOCR
            workers = min(3, max(1, (os.cpu_count() or 4) // 4))
            intra = 2 if workers > 1 else min(6, max(2, (os.cpu_count() or 4) // 2))
            engines = [RapidOCR(params={**{f"{key}.model_path": str(path) for key, path in models.items()},
                "Det.limit_type": "max", "Det.limit_side_len": 640, "Global.log_level": "error",
                "EngineConfig.onnxruntime.intra_op_num_threads": intra,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1}) for _ in range(workers)]
        else:
            engines = [engine]
        proxy_valid = False
        if proxy.is_file() and marker.is_file():
            try:
                proxy_valid = json.loads(marker.read_text(encoding="utf-8")).get("sha256") == sha256(proxy, token)
            except (ValueError, OSError):
                pass
        # A handful of sample rows (automatic style/region detection) seek the source directly
        # instead of decoding the whole video into a proxy strip again.
        direct = direct_seek and not proxy_valid and len(rows) <= 30
        if not proxy_valid and not direct:
            from workers.process import run_process
            from core.media import check_space
            from utils.config import Limits
            check_space(cache_root, Limits())
            partial = cache / "subtitle-strip.partial.avi"
            progress({"stage": "ocr", "message": "Chuẩn bị dải phụ đề để đối chiếu"})
            try:
                run_process(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-an", "-vf",
                    "fps=6,crop=iw*0.93:ih*0.30:iw*0.04:ih*0.68,scale=640:-2",
                    "-c:v", "mjpeg", "-q:v", "3", "-threads", "0", str(partial)], token, timeout=1800)
                token.check()
                partial.replace(proxy)
                atomic_json(marker, {"sha256": sha256(proxy, token)})
            finally:
                partial.unlink(missing_ok=True)
        capture = cv2.VideoCapture(str(video if direct else proxy))
        if not capture.isOpened():
            capture.release()
            raise StudioError("ocr_video", "Không mở được video để đọc phụ đề gốc.")

    def read_frame(frame_index, ms):
        if not direct:
            capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
            ok, frame = capture.read()
            return frame if ok else None
        capture.set(cv2.CAP_PROP_POS_MSEC, ms)
        ok, frame = capture.read()
        if not ok:
            return None
        # Same crop/scale as the proxy strip filter.
        h, w = frame.shape[:2]
        x0, y0, cw, ch = int(w * .04), int(h * .68), int(w * .93), int(h * .30)
        strip = frame[y0:y0 + ch, x0:x0 + cw]
        return cv2.resize(strip, (640, max(2, round(640 * strip.shape[0] / max(1, strip.shape[1]) / 2) * 2)), interpolation=cv2.INTER_AREA)

    def resolve_frames(specs, pool):
        nonlocal dirty_since_flush
        missing = {}
        for frame_index, ms in specs:
            key = str(ms)
            if key in frame_cache:
                continue
            ok_legacy, legacy_val = _read_legacy_frame(cache, ms)
            if ok_legacy:
                frame_cache[key] = legacy_val
                dirty_since_flush += 1
                continue
            if key not in missing:
                token.check()
                missing[key] = read_frame(frame_index, ms)
        if not missing:
            return
        items = list(missing.items())
        def infer(idx_item):
            idx, (key, image) = idx_item
            if image is None:
                return key, None
            res = engines[idx % len(engines)](image, use_cls=False)
            return key, select_line(res, image.shape[1], image.shape[0])
        results = list(pool.map(infer, enumerate(items))) if pool is not None and len(items) > 1 else [infer(x) for x in enumerate(items)]
        for key, value in results:
            frame_cache[key] = value
            dirty_since_flush += 1

    evidence = []
    batch_size = 12
    try:
        pool = ThreadPoolExecutor(max_workers=workers) if workers > 1 and not all_cached else None
        try:
            for start in range(0, len(rows), batch_size):
                token.check()
                chunk = rows[start:start + batch_size]
                primary = [(frame_spec(r, .25), frame_spec(r, .75)) for r in chunk]
                resolve_frames([sp for pair in primary for sp in pair], pool)
                tie_specs = []
                row_samples = []
                for r, (s1, s2) in zip(chunk, primary):
                    samples = [(s1[1], frame_cache[str(s1[1])]), (s2[1], frame_cache[str(s2[1])])]
                    if consensus(samples) is None:
                        s_mid = frame_spec(r, .5)
                        tie_specs.append(s_mid)
                        row_samples.append((samples, s_mid))
                    else:
                        row_samples.append((samples, None))
                if tie_specs:
                    resolve_frames(tie_specs, pool)
                for samples, s_mid in row_samples:
                    if s_mid is not None:
                        samples.insert(1, (s_mid[1], frame_cache[str(s_mid[1])]))
                    agreed = consensus(samples)
                    if agreed:
                        agreed = {**agreed, "sample_ms": next(ms for ms, item in samples if item == agreed)}
                    evidence.append(agreed)
                if dirty_since_flush >= 30:
                    flush_cache()
                progress({"stage": "ocr", "completed": min(len(rows), start + len(chunk)), "total": len(rows)})
            completed_cleanly = True
        finally:
            if pool is not None:
                pool.shutdown(wait=True)
    finally:
        flush_cache()
        if capture is not None:
            capture.release()
        # Once all frames are cached in frames-cache.json, remove the 350-400MB proxy AVI to avoid disk bloat.
        if completed_cleanly:
            proxy.unlink(missing_ok=True)
            marker.unlink(missing_ok=True)
    token.check()
    result, report = reconcile(rows, evidence)
    report.update(source_hash=signature, input_rows=len(rows), output_rows=len(result))
    atomic_json(directory / "ocr-report.json", report)
    return result, report
