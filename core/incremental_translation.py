"""Durable per-segment translation; request limits never invalidate completed work."""
import json
import re

from core.pipeline import config_hash
from core.segments import validate_segments
from core.translation import is_untranslated, validate_response
import core.translation as validation
from providers.errors import provider_error
from providers.translation import payload, QUALITY_POLICY, system_instruction, APPROXIMATION_WARNING
from utils.common import StudioError, atomic_json


def translation_signature(config):
    return config_hash({k: v for k, v in config.items()
                        if k not in {"batch_size", "max_words", "max_chars", "max_request_chars", "max_output_tokens", "_legacy_configs"}})


def checkpoint_signature(config, source_signature):
    signature = translation_signature(config)
    if config.get("quality_policy") == QUALITY_POLICY:
        return config_hash({"policy": QUALITY_POLICY, "translation": signature, "story": source_signature})
    return signature


def word_count(text):
    # Han characters count as word units even without whitespace.
    return len(re.findall(r"[\u3400-\u9fff]|[^\W_\u3400-\u9fff]+", text, flags=re.UNICODE))


def split_text(text, max_words, max_chars):
    pieces, start = [], 0
    while start < len(text):
        end = min(len(text), start + max_chars)
        while word_count(text[start:end]) > max_words:
            end -= 1
        if end <= start:
            raise StudioError("translation_limit", "Giới hạn quá nhỏ để dịch lời thoại.")
        if end < len(text):
            boundaries = [m.end() for m in re.finditer(r"[\s。！？.!?]+", text[start:end])]
            if boundaries and boundaries[-1] >= (end - start) // 2:
                end = start + boundaries[-1]
        pieces.append(text[start:end])
        start = end
    return pieces


def parse_partial(text, batch, target=None, glossary=None):
    # Retain valid returned IDs when the provider omits some IDs or leaves
    # individual items untranslated. Duplicates, unknown IDs and malformed
    # objects are still rejected by the strict parser.
    try:
        data = json.loads(text)
        items = data["segments"]
        expected = {s["id"]: s for s in batch}
        subset = [expected[item["id"]] for item in items]
        if not items:
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        raise StudioError("invalid_translation", "Provider chưa trả được các ID dịch hợp lệ.") from None
    parsed = validate_response(text, subset, include_metadata=True)
    if target:
        parsed = {sid: val for sid, val in parsed.items()
                  if not is_untranslated(expected[sid]["source_text"], val["translated_text"], target, glossary)}
        if not parsed:
            raise StudioError("invalid_translation", "Provider trả nguyên văn chưa dịch sang ngôn ngữ đích.")
    return parsed


def restore_cached_translation(rows, config, workspace, token=None):
    from utils.common import CancellationToken
    return translate_incrementally(rows, None, config, workspace, token or CancellationToken(), lambda e: None, cache_only=True)


def translate_incrementally(rows, translator, config, workspace, token, on_progress, *, cache_only=False):
    rows = validate_segments(rows)
    mode = config.get("uncertainty_mode", "strict")
    instruction = system_instruction(mode)
    glossary = config.get("glossary", {})
    if not isinstance(glossary, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in glossary.items()):
        raise StudioError("invalid_glossary", "Glossary cần JSON ánh xạ từ gốc sang bản dịch.")
    values = {}
    for key, (default, low, high) in {"batch_size": (40, 1, 50), "max_words": (3000, 1, 4000),
                                     "max_chars": (8000, 16, 16000), "max_request_chars": (32000, 1024, 64000)}.items():
        value = config.get(key, default)
        if type(value) is not int or not low <= value <= high:
            raise StudioError("invalid_batch", f"Giới hạn {key} phải từ {low} đến {high}.")
        values[key] = value
    source_signature = config_hash([{k: s[k] for k in ("id", "start_ms", "end_ms", "source_text")} for s in rows])
    signature = checkpoint_signature(config, source_signature)
    cache_dir = workspace / "translation-segments"
    cache_dir.mkdir(exist_ok=True)
    target = config.get("target", "vi")
    translated, parts_by_id, units, unit_texts = {}, {}, [], {}
    approximate_ids = set()

    def cache_path(row):
        return cache_dir / (config_hash({"signature": signature, "id": row["id"], "source_text": row["source_text"],
                                       "start_ms": row["start_ms"], "end_ms": row["end_ms"]}) + ".json")

    def cached_text(row):
        path = cache_path(row)
        if path.exists():
            try:
                value = validate_response(path.read_text(encoding="utf-8"), [row], include_metadata=True)[row["id"]]
                if is_untranslated(row["source_text"], value["translated_text"], target, glossary):
                    return None
                if value["approximate"]:
                    if mode == "strict":
                        return None
                    approximate_ids.add(row["id"])
                return value["translated_text"]
            except (StudioError, OSError, UnicodeError):
                pass
        return None

    # Recover old batch checkpoints before changing how requests are grouped.
    old_dir = workspace / "translation-batches"
    current = {k: v for k, v in config.items() if k != "_legacy_configs"}
    for legacy in [current] + config.get("_legacy_configs", []):
        if config.get("quality_policy") == QUALITY_POLICY:
            continue  # Never import translations created without this policy/context.
        if translation_signature(legacy) != signature:
            continue
        old_batches, old_batch, length = [], [], 0
        for row in rows:
            if old_batch and (len(old_batch) >= legacy.get("batch_size", 20) or length + len(row["source_text"]) > 12000):
                old_batches.append(old_batch)
                old_batch, length = [], 0
            old_batch.append(row)
            length += len(row["source_text"])
        if old_batch:
            old_batches.append(old_batch)
        cursor = 0
        for old_batch in old_batches:
            context = rows[max(0, cursor - 2):cursor]
            old_path = old_dir / (config_hash({"batch": old_batch, "context": context, "config": legacy}) + ".json")
            if old_path.is_file():
                try:
                    values_old = validate_response(old_path.read_text(encoding="utf-8"), old_batch, include_metadata=True)
                    for row in old_batch:
                        if cached_text(row) is None:
                            atomic_json(cache_path(row), {"segments": [{"id": row["id"], **values_old[row["id"]]}]})
                except (StudioError, ValueError, OSError):
                    pass
            cursor += len(old_batch)

    empty_size = len(instruction) + len(payload([], [], target, glossary))
    remaining = values["max_request_chars"] - empty_size - 256
    if remaining < 32:
        raise StudioError("glossary_too_large", "Glossary vượt ngân sách yêu cầu; hãy giảm glossary.")
    char_limit = min(values["max_chars"], max(16, remaining // 8))
    for index, row in enumerate(rows):
        token.check()
        saved = cached_text(row)
        if saved is not None:
            translated[row["id"]] = saved
            continue
        plan_path = cache_dir / ("plan-" + cache_path(row).name)
        plan = [{"id": row["id"], "source_text": row["source_text"]}]
        if plan_path.is_file():
            try:
                saved_plan = json.loads(plan_path.read_text(encoding="utf-8"))
                if (not isinstance(saved_plan, list) or not saved_plan or
                        any(not isinstance(p, dict) or set(p) != {"id", "source_text"} or
                            not isinstance(p["id"], str) or not isinstance(p["source_text"], str) for p in saved_plan) or
                        len({p["id"] for p in saved_plan}) != len(saved_plan) or
                        "".join(p["source_text"] for p in saved_plan) != row["source_text"]):
                    raise ValueError()
                plan = saved_plan
            except (OSError, ValueError, KeyError, TypeError):
                pass
        fragments, offset = [], 0
        for fragment in plan:
            previous_unit = {**row, **fragment}
            if cached_text(previous_unit) is not None:
                fragments.append(fragment)
            else:
                pieces = split_text(fragment["source_text"], values["max_words"], char_limit)
                position = offset
                for piece in pieces:
                    uid = fragment["id"] if len(pieces) == 1 else "part-" + config_hash({"id": row["id"], "offset": position, "text": piece})
                    fragments.append({"id": uid, "source_text": piece})
                    position += len(piece)
            offset += len(fragment["source_text"])
        atomic_json(plan_path, fragments)
        children = []
        for fragment in fragments:
            uid = fragment["id"]
            unit = {**row, **fragment, "parent_id": row["id"], "source_index": index}
            children.append(unit)
            units.append(unit)
            saved = cached_text(unit)
            if saved is not None:
                unit_texts[uid] = saved
        parts_by_id[row["id"]] = children

    def result_row(row, text, incomplete=False):
        warnings = [w for w in row["warnings"] if w != APPROXIMATION_WARNING]
        if row["id"] in approximate_ids or any(p["id"] in approximate_ids for p in parts_by_id.get(row["id"], [])):
            warnings.append(APPROXIMATION_WARNING)
        if incomplete:
            warnings.append("Đang dịch tiếp đoạn này")
        return {**row, "translated_text":text, "warnings":warnings}

    last_write = [0.0]

    def publish(force=True):
        import time as _time
        write = force or _time.monotonic() - last_write[0] >= 1.5
        result = []
        for row in rows:
            children = parts_by_id.get(row["id"], [])
            if row["id"] not in translated and children and all(p["id"] in unit_texts for p in children):
                translated[row["id"]] = " ".join(unit_texts[p["id"]] for p in children).strip()
                if any(p["id"] in approximate_ids for p in children):
                    approximate_ids.add(row["id"])
                atomic_json(cache_path(row), {"segments": [{"id": row["id"], "translated_text": translated[row["id"]], "approximate":row["id"] in approximate_ids}]})
            if write:
                partial_text = " ".join(unit_texts[p["id"]] for p in children if p["id"] in unit_texts)
                result.append(result_row(row, translated.get(row["id"], partial_text), bool(partial_text and row["id"] not in translated)))
        path = workspace / "translation.partial.json"
        if write:
            # Per-segment caches are always saved; the full partial file is rewritten at most every 1.5 s.
            last_write[0] = _time.monotonic()
            atomic_json(path, {"schema_version": 1, "partial": len(translated) != len(rows),
                               "translation_config_hash": signature, "source_hash": source_signature,
                               "completed_segments": len(translated), "total_segments": len(rows),
                               "completed_parts": len(unit_texts), "total_parts": len(units), "segments": result})
        on_progress({"stage": "translate", "completed_segments": len(translated), "total_segments": len(rows),
                     "completed_parts": len(unit_texts), "total_parts": len(units), "partial_path": str(path), "partial_written": write})

    publish()
    if cache_only:
        return validate_segments(json.loads((workspace / "translation.partial.json").read_text(encoding="utf-8"))["segments"])
    batches, batch = [], []
    for unit in (u for u in units if u["id"] not in unit_texts):
        candidate = batch + [unit]
        text = " ".join(s["source_text"] for s in candidate)
        size = len(instruction) + len(payload(candidate, [], target, glossary))
        if batch and (len(candidate) > values["batch_size"] or len(text) > char_limit or
                      word_count(text) > values["max_words"] or size > values["max_request_chars"]):
            batches.append(batch)
            batch = []
        batch.append(unit)
    if batch:
        batches.append(batch)

    def process(group):
        from providers.translation_retry import retry_delay
        first, last = min(u["source_index"] for u in group), max(u["source_index"] for u in group)
        nearby = []
        for distance in range(1, 7 if mode == "approximate" else 5):
            for index, side in ((first-distance,"before"), (last+distance,"after")):
                if 0 <= index < len(rows):
                    row = rows[index]
                    nearby.append({**row, "translated_text": translated.get(row["id"], ""), "context_side":side, "source_index":index})
        context = sorted(nearby, key=lambda row: row["source_index"])
        while context and (len(instruction) + len(payload(group, context, target, glossary)) > values["max_request_chars"] or
                           word_count(" ".join(s["source_text"] + " " + s.get("translated_text", "") for s in group + context)) > values["max_words"]):
            nearby.pop()
            context = sorted(nearby, key=lambda row: row["source_index"])
        if len(instruction) + len(payload(group, [], target, glossary)) > values["max_request_chars"]:
            raise StudioError("translation_limit", "Một yêu cầu vượt ngân sách ký tự; không gửi lên provider.")
        attempt,rate_attempt,waited=0,0,0
        while True:
            token.check()
            approximate_violation=False
            try:
                accepted = parse_partial(translator.translate(group, context, target, glossary), group, target, glossary)
                if mode == "strict" and any(value["approximate"] for value in accepted.values()):
                    approximate_violation=True
                    raise StudioError("invalid_translation", "Provider suy luận gần nghĩa trong chế độ dịch nghiêm ngặt.")
                for unit in group:
                    if unit["id"] in accepted:
                        value = accepted[unit["id"]]
                        atomic_json(cache_path(unit), {"segments": [{"id": unit["id"], **value}]})
                        unit_texts[unit["id"]] = value["translated_text"]
                        if value["approximate"]:
                            approximate_ids.add(unit["id"])
                publish(force=False)
                missing = [u for u in group if u["id"] not in accepted]
                if missing:
                    process(missing)
                return
            except Exception as exc:
                token.check()
                if any(u["id"] in unit_texts for u in group):
                    raise
                status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
                if status in (400, 401, 402, 403, 404):
                    raise provider_error(exc) from None
                if status == 429:
                    delay=retry_delay(exc,rate_attempt)
                    if delay is None:
                        raise provider_error(exc) from None
                    if rate_attempt>=8 or waited+delay>1800:
                        raise StudioError('provider_rate_limit', 'Provider vẫn giới hạn tần suất sau nhiều lần chờ. Đã lưu bản dịch; có thể tiếp tục sau, không cần dịch lại phần đã xong.') from None
                    remaining=delay
                    while remaining>0:
                        token.check()
                        on_progress({'stage':'translate','completed_segments':len(translated),'total_segments':len(rows),
                            'retry_after_seconds':remaining,'message':f'Provider giới hạn tần suất; tự tiếp tục sau {remaining} giây. Đã dịch {len(translated)}/{len(rows)} đoạn.'})
                        step=min(5,remaining)
                        validation.backoff(token,step)
                        remaining-=step
                    waited+=delay;rate_attempt+=1
                    continue
                split_error = not approximate_violation and isinstance(exc, StudioError) and exc.code in ("invalid_translation", "translation_truncated")
                if len(group) > 1 and (split_error or "timeout" in type(exc).__name__.lower()):
                    middle = len(group) // 2
                    process(group[:middle])
                    process(group[middle:])
                    return
                if len(group)==1 and split_error and exc.code=='translation_truncated' and len(group[0]['source_text'])>1:
                    unit=group[0];text=unit['source_text'];middle=len(text)//2
                    children=[{**unit,'id':'part-'+config_hash({'parent':unit['id'],'piece':i,'text':piece}),
                               'source_text':piece} for i,piece in enumerate((text[:middle],text[middle:]))]
                    parent=unit['parent_id']
                    index=parts_by_id[parent].index(unit)
                    parts_by_id[parent][index:index+1]=children
                    index=units.index(unit);units[index:index+1]=children
                    row=rows[unit['source_index']]
                    atomic_json(cache_dir/('plan-'+cache_path(row).name),
                        [{'id':p['id'],'source_text':p['source_text']} for p in parts_by_id[parent]])
                    for child in children:process([child])
                    return
                if attempt == 2:
                    if isinstance(exc, StudioError):
                        raise
                    raise provider_error(exc) from None
                validation.backoff(token, 2 ** attempt)
                attempt+=1

    try:
        for batch in batches:
            process(batch)
    finally:
        # Always flush progress on success, cancel or provider error so nothing is lost.
        publish()
    token.check()
    return validate_segments([result_row(row,translated[row["id"]]) for row in rows])
