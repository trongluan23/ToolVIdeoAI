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
    "category": "animation",
    "video_format": "auto",
    "channel_name": "",
    "tone": "tự nhiên, cuốn hút, sát nội dung, không giật tít sai sự thật",
    "channel_footer": "",
}


def validate_seo_settings(raw):
    data = raw if isinstance(raw, dict) else {}
    category = str(data.get("category") or DEFAULT_SEO_SETTINGS["category"]).strip()
    if category not in CATEGORY_KEYS:
        raise StudioError("invalid_seo_settings", "Thể loại kênh YouTube không hợp lệ.")
    video_format = str(data.get("video_format") or "auto").strip()
    if video_format not in FORMAT_KEYS:
        raise StudioError("invalid_seo_settings", "Định dạng video YouTube không hợp lệ.")
    channel_name = str(data.get("channel_name") or "").strip()[:100]
    tone = str(data.get("tone") or DEFAULT_SEO_SETTINGS["tone"]).strip()[:200]
    channel_footer = str(data.get("channel_footer") or "").strip()[:1500]
    return {
        "category": category,
        "video_format": video_format,
        "channel_name": channel_name,
        "tone": tone or DEFAULT_SEO_SETTINGS["tone"],
        "channel_footer": channel_footer,
    }


def load_seo_settings(workspace):
    path = workspace.root / "seo-settings.json"
    if not path.is_file():
        return dict(DEFAULT_SEO_SETTINGS)
    try:
        return validate_seo_settings(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, OSError, StudioError):
        return dict(DEFAULT_SEO_SETTINGS)


def save_seo_settings(workspace, raw):
    settings = validate_seo_settings(raw)
    atomic_json(workspace.root / "seo-settings.json", settings)
    return settings
