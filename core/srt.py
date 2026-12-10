"""Strict SRT serialization for the AI33 timed-speech parser."""
import os
import tempfile
from pathlib import Path

from core.segments import validate_segments
from utils.common import StudioError


def timestamp(ms):
    hours, rest = divmod(ms, 3600000)
    minutes, rest = divmod(rest, 60000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def build_srt(rows):
    rows = validate_segments(rows)
    blocks = []
    previous_end = 0
    for number, row in enumerate(rows, 1):
        text = " ".join(row["translated_text"].split())
        if not text:
            raise StudioError("srt_empty", f"Đoạn {row['id']} chưa có bản dịch.")
        if row["start_ms"] < previous_end:
            raise StudioError("srt_overlap", f"Đoạn {row['id']} chồng thời gian với đoạn trước. Sửa timestamp trước khi gửi SRT; AI33 sẽ trộn chồng nếu giữ nguyên.")
        if row["end_ms"] > 18000000:
            raise StudioError("srt_length", "SRT vượt giới hạn timeline 5 giờ của AI33.")
        blocks.append(f"{number}\n{timestamp(row['start_ms'])} --> {timestamp(row['end_ms'])}\n{text}\n")
        previous_end = row["end_ms"]
    text = "\n".join(blocks)
    if not blocks or len(text.encode("utf-16-le")) // 2 > 1_000_000:
        raise StudioError("srt_length", "SRT rỗng hoặc vượt 1.000.000 ký tự, tính cả số thứ tự và timestamp.")
    return text


def write_srt(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
