import json
import re
import time

from utils.common import StudioError

HAN_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
LATIN_RE = re.compile(r"[A-Za-z\u00c0-\u024f\u1e00-\u1eff]")


def is_untranslated(source_text, translated_text, target="vi", glossary=None):
    """Detect untranslated CJK source echoes when translating to a non-CJK target."""
    if not target or str(target).lower().startswith(("zh", "yue")):
        return False
    tr = str(translated_text or "").strip()
    src = str(source_text or "").strip()
    if not tr:
        return True
    cleaned = tr
    for val in (glossary or {}).values():
        if val and HAN_RE.search(str(val)):
            cleaned = cleaned.replace(str(val), "")
    han = len(HAN_RE.findall(cleaned))
    if han == 0:
        return False
    latin = len(LATIN_RE.findall(cleaned))
    if latin == 0 or han >= 3 or han / (han + latin) >= 0.35:
        return True
    if HAN_RE.search(src) and re.sub(r"\W+", "", cleaned) == re.sub(r"\W+", "", src):
        return True
    return False


def validate_response(text, batch, *, include_metadata=False, target=None, glossary=None):
    try:
        def unique_pairs(pairs):
            result = {}
            for k, v in pairs:
                if k in result:
                    raise ValueError()
                result[k] = v
            return result
        data = json.loads(text, object_pairs_hook=unique_pairs)
        if not isinstance(data, dict) or set(data) != {"segments"} or not isinstance(data["segments"], list):
            raise ValueError()
        by_id = {s["id"]: s for s in batch}
        translations = {}
        for item in data["segments"]:
            if (not isinstance(item, dict) or set(item) not in ({"id", "translated_text"}, {"id", "translated_text", "approximate"})
                    or not isinstance(item["id"], str) or item["id"] in translations or item["id"] not in by_id
                    or not isinstance(item["translated_text"], str) or not item["translated_text"].strip()
                    or "approximate" in item and type(item["approximate"]) is not bool):
                raise ValueError()
            tr_text = item["translated_text"].strip()
            if target and is_untranslated(by_id[item["id"]].get("source_text", ""), tr_text, target, glossary):
                raise ValueError()
            value = {"translated_text": tr_text, "approximate": item.get("approximate", False)}
            translations[item["id"]] = value if include_metadata else value["translated_text"]
        if set(translations) != set(by_id):
            raise ValueError()
        return translations
    except (ValueError, TypeError, KeyError):
        raise StudioError("invalid_translation", "Provider trả JSON sai, thiếu/trùng ID hoặc còn chữ gốc chưa dịch. Đang thử dịch lại.") from None


def backoff(token, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        token.check()
        time.sleep(min(0.1, max(0, end - time.monotonic())))


def translate_segments(rows, translator, config, workspace, token, on_progress=lambda e: None):
    from core.incremental_translation import translate_incrementally
    return translate_incrementally(rows, translator, config, workspace, token, on_progress)
