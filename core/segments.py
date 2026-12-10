from dataclasses import asdict, dataclass, field

from utils.common import StudioError


@dataclass
class Segment:
    id: str
    start_ms: int
    end_ms: int
    source_text: str
    translated_text: str = ""
    speaker_id: str | None = None
    voice_id: str | None = None
    audio_path: str | None = None
    warnings: list[str] = field(default_factory=list)


def validate_segments(rows):
    if not isinstance(rows, list):
        raise StudioError("invalid_segments", "Transcript phải là danh sách các đoạn.")
    result, ids, previous = [], set(), -1
    try:
        for row in rows:
            s = Segment(**row)
            if (not isinstance(s.id, str) or not s.id or s.id in ids
                    or type(s.start_ms) is not int or type(s.end_ms) is not int
                    or s.start_ms < previous or s.start_ms < 0 or s.end_ms <= s.start_ms
                    or not isinstance(s.source_text, str) or not s.source_text.strip()
                    or not isinstance(s.translated_text, str)
                    or not isinstance(s.warnings, list) or any(not isinstance(w, str) for w in s.warnings)
                    or any(v is not None and not isinstance(v, str) for v in (s.speaker_id, s.voice_id, s.audio_path))):
                raise ValueError()
            ids.add(s.id)
            previous = s.start_ms
            result.append(asdict(s))
    except (TypeError, ValueError):
        raise StudioError("invalid_segments", "Đoạn lời thoại có ID/thời gian/nội dung không hợp lệ.") from None
    return result
