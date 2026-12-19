"""Persistent per-workspace YouTube SEO channel defaults."""
import json
from utils.common import StudioError, atomic_json

CATEGORIES = (
    ("animation", "Hoạt hình / Tu tiên / Truyện"),
    ("review", "Review phim / Tóm tắt"),
    ("knowledge", "Kiến thức / Giải thích / Học tập"),
    ("entertainment", "Giải trí / Hài hước / Đời sống"),
    ("general", "Tổng hợp"),
)
CATEGORY_KEYS = {k for k, _ in CATEGORIES}
VIDEO_FORMATS = (("auto", "Tự động theo video"), ("long", "Video dài (16:9)"), ("shorts", "YouTube Shorts (dọc / ngắn)"))
FORMAT_KEYS = {k for k, _ in VIDEO_FORMATS}
DEFAULT_SEO_SETTINGS = {
    "category": "animation", "video_format": "auto", "channel_name": "",
    "tone": "tự nhiên, cuốn hút, sát nội dung, không giật tít sai sự thật", "channel_footer": "",
}


def validate_seo_settings(raw):
    d = raw if isinstance(raw, dict) else {}
    cat = str(d.get("category") or DEFAULT_SEO_SETTINGS["category"]).strip()
    fmt = str(d.get("video_format") or "auto").strip()
    if cat not in CATEGORY_KEYS:
        raise StudioError("invalid_seo_settings", "Thể loại kênh YouTube không hợp lệ.")
    if fmt not in FORMAT_KEYS:
        raise StudioError("invalid_seo_settings", "Định dạng video YouTube không hợp lệ.")
    return {
        "category": cat, "video_format": fmt,
        "channel_name": str(d.get("channel_name") or "").strip()[:100],
        "tone": str(d.get("tone") or DEFAULT_SEO_SETTINGS["tone"]).strip()[:200] or DEFAULT_SEO_SETTINGS["tone"],
        "channel_footer": str(d.get("channel_footer") or "").strip()[:1500],
    }


def load_seo_settings(workspace):
    p = workspace.root / "seo-settings.json"
    try:
        return validate_seo_settings(json.loads(p.read_text(encoding="utf-8"))) if p.is_file() else dict(DEFAULT_SEO_SETTINGS)
    except (ValueError, OSError, StudioError):
        return dict(DEFAULT_SEO_SETTINGS)


def save_seo_settings(workspace, raw):
    s = validate_seo_settings(raw)
    atomic_json(workspace.root / "seo-settings.json", s)
    return s
