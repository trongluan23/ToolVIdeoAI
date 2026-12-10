import json
import time

from utils.common import StudioError


def validate_response(text, batch, *, include_metadata=False):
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
        translations = {}
        for item in data["segments"]:
            if (not isinstance(item, dict) or set(item) not in ({"id", "translated_text"}, {"id", "translated_text", "approximate"})
                    or not isinstance(item["id"], str) or item["id"] in translations
                    or not isinstance(item["translated_text"], str) or not item["translated_text"].strip()
                    or "approximate" in item and type(item["approximate"]) is not bool):
                raise ValueError()
            value = {"translated_text": item["translated_text"].strip(), "approximate": item.get("approximate",False)}
            translations[item["id"]] = value if include_metadata else value["translated_text"]
        if set(translations) != {s["id"] for s in batch}:
            raise ValueError()
        return translations
    except (ValueError, TypeError, KeyError):
        raise StudioError("invalid_translation", "Provider trả JSON sai hoặc thiếu/trùng ID. Không chấp nhận bản dịch này.") from None


def backoff(token, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        token.check()
        time.sleep(min(0.1, max(0, end - time.monotonic())))


def translate_segments(rows, translator, config, workspace, token, on_progress=lambda e: None):
    from core.incremental_translation import translate_incrementally
    return translate_incrementally(rows, translator, config, workspace, token, on_progress)
