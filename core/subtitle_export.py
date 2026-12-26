"""Plain .srt export for players and editors; the AI33 narration script has its own strict rules in core.srt."""
from core.segments import validate_segments
from core.srt import timestamp, write_srt
from utils.common import StudioError

FIELDS = {"translation": "translated_text", "source": "source_text"}


def export_srt(rows, kind, path):
    """Write one subtitle track and return (written, skipped); rows without text are skipped, never invented."""
    field = FIELDS[kind]
    blocks, skipped = [], 0
    for row in validate_segments(rows):
        text = " ".join(row[field].split())  # a blank line inside a cue would end it early
        if not text:
            skipped += 1
            continue
        blocks.append(f"{len(blocks) + 1}\n{timestamp(row['start_ms'])} --> {timestamp(row['end_ms'])}\n{text}\n")
    if not blocks:
        raise StudioError("srt_empty", "Chưa có bản dịch để xuất phụ đề." if kind == "translation" else "Chưa có lời gốc để xuất phụ đề.")
    write_srt(path, "\n".join(blocks))
    return len(blocks), skipped
