"""User-selected channel tagname overlay (region validation, Pillow RGBA render, defaults). Qt-free."""
import json, math
from pathlib import Path

from storage.repository import now
from utils.common import StudioError, atomic_json
from utils.subtitle_style import resolve_font, validate_style
from utils.subtitle_style import DEFAULT_FONT

TAG_BG_MODES = (("pill", "Nền tối bo góc"), ("none", "Không nền (chữ viền)"), ("blur", "Làm mờ nền cũ + chữ"), ("black", "Phủ đen + chữ"))
TAG_BG_KEYS = {k for k, _ in TAG_BG_MODES}
DEFAULT_CHANNEL_TAG = {"enabled": False, "text": "", "region": None, "font_name": DEFAULT_FONT, "font_size": 32, "font_color": "#FFFFFF", "opacity": 85, "bg_mode": "pill"}


def validate_tag_region(value):
    try:
        r = {k: float(value[k]) for k in ("x", "y", "w", "h")}
    except (TypeError, ValueError, KeyError):
        raise StudioError("tag_region", "Kéo chọn một vùng trên hình video để đặt tagname kênh.") from None
    if not all(math.isfinite(v) for v in r.values()) or r["x"] < 0 or r["y"] < 0 or r["w"] < 0.04 or r["h"] < 0.03 or r["x"] + r["w"] > 1.000001 or r["y"] + r["h"] > 1.000001:
        raise StudioError("tag_region", "Vùng tagname cần nằm trong hình, rộng ít nhất 4% và cao ít nhất 3%.")
    return r


def validate_channel_tag(raw, *, require_complete=True):
    d = raw if isinstance(raw, dict) else {}
    enabled, text, bg_mode = bool(d.get("enabled", True)), " ".join(str(d.get("text") or "").split())[:60], str(d.get("bg_mode") or "pill").strip()
    if bg_mode not in TAG_BG_KEYS:
        raise StudioError("tag_settings", "Kiểu nền tagname không hợp lệ.")
    try:
        font_size, opacity = int(d.get("font_size", 32)), int(d.get("opacity", 85))
    except (TypeError, ValueError):
        raise StudioError("tag_settings", "Cỡ chữ và độ đậm tagname không hợp lệ.") from None
    if not 16 <= font_size <= 96: raise StudioError("tag_settings", "Cỡ chữ tagname cần từ 16 đến 96.")
    if not 20 <= opacity <= 100: raise StudioError("tag_settings", "Độ đậm tagname cần từ 20% đến 100%.")
    style = validate_style({"font_name": d.get("font_name") or DEFAULT_FONT, "font_size": max(24, min(96, font_size)), "font_color": d.get("font_color") or "#FFFFFF"})
    region = validate_tag_region(d["region"]) if d.get("region") is not None else None
    if enabled and require_complete:
        if not text: raise StudioError("tag_text", "Nhập tagname kênh trước khi áp dụng (ví dụ: @TenKenh).")
        if region is None: raise StudioError("tag_region", "Kéo chọn vùng trên hình video trước khi áp dụng tagname.")
    return {"enabled": enabled, "text": text, "region": region, "font_name": style["font_name"], "font_size": font_size, "font_color": style["font_color"], "opacity": opacity, "bg_mode": bg_mode}


def tag_pixel_geometry(tag, width, height, crop_top_px=0, kept_height=None):
    r, kept = validate_tag_region(tag["region"]), (height if kept_height is None else kept_height)
    x, y = math.floor(r["x"] * width) // 2 * 2, math.floor(r["y"] * height) // 2 * 2
    right, bottom = min(width, math.ceil((r["x"] + r["w"]) * width / 2) * 2), min(height, math.ceil((r["y"] + r["h"]) * height / 2) * 2)
    low, high = max(y, crop_top_px), min(bottom, crop_top_px + kept)
    if high - low < max(8, int(kept * 0.025)) or right - x < 8:
        raise StudioError("tag_crop", "Vùng tagname bị cắt khỏi khung hình sau khi crop. Hãy kéo chọn lại vùng.")
    rel_y = max(0, (low - crop_top_px) // 2 * 2)
    return x, rel_y, max(2, min(width - x, right - x) // 2 * 2), max(2, min(kept - rel_y, high - low) // 2 * 2)


def render_tag_png(tag, out_path, box_w, box_h, frame_height):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        raise StudioError("subtitle_dependency", "Chèn tagname kênh cần thư viện Pillow. Cài extra desktop/render.") from None
    cfg = validate_channel_tag(tag, require_complete=True)
    font_path, _ = resolve_font(cfg["font_name"])
    alpha = max(1, min(255, round(255 * cfg["opacity"] / 100)))
    c = cfg["font_color"]
    rgb = (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16))
    img = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    if cfg["bg_mode"] == "pill":
        draw.rounded_rectangle([0, 0, box_w - 1, box_h - 1], radius=max(4, min(box_h // 3, 18)),
                               fill=(15, 23, 42, max(30, round(185 * cfg["opacity"] / 100))),
                               outline=(255, 255, 255, max(20, round(70 * cfg["opacity"] / 100))), width=1)
    avail_w, avail_h = max(8, box_w - max(6, round(box_w * 0.08)) * 2), max(8, box_h - max(3, round(box_h * 0.12)) * 2)
    stroke_w, text = (2 if cfg["bg_mode"] == "none" else 1), cfg["text"]
    font = None
    for px in range(max(12, round(cfg["font_size"] * frame_height / 1080.0)), 9, -1):
        cand = ImageFont.truetype(str(font_path), px)
        bb = draw.textbbox((0, 0), text, font=cand, stroke_width=2)
        if bb[2] - bb[0] <= avail_w and bb[3] - bb[1] <= avail_h:
            font = cand; break
    font = font or ImageFont.truetype(str(font_path), 10)
    bb = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_w)
    draw.text((round((box_w - (bb[2] - bb[0])) / 2 - bb[0]), round((box_h - (bb[3] - bb[1])) / 2 - bb[1])),
              text, font=font, fill=(*rgb, alpha), stroke_width=stroke_w, stroke_fill=(0, 0, 0, max(25, round(170 * cfg["opacity"] / 100))))
    out = Path(out_path); out.parent.mkdir(parents=True, exist_ok=True); img.save(out, format="PNG")
    return out


def load_channel_tag_defaults(workspace):
    p = workspace.root / "channel-tag.json"
    try:
        return validate_channel_tag({**json.loads(p.read_text(encoding="utf-8")), "enabled": False}, require_complete=False) if p.is_file() else dict(DEFAULT_CHANNEL_TAG)
    except (ValueError, OSError, StudioError):
        return dict(DEFAULT_CHANNEL_TAG)


def save_channel_tag_defaults(workspace, raw):
    data = validate_channel_tag({**(raw or {}), "enabled": False}, require_complete=False)
    atomic_json(workspace.root / "channel-tag.json", data)
    return data


def prepare_channel_tag(repo, workspace, job_id, tag):
    validated = validate_channel_tag(tag, require_complete=bool((tag or {}).get("enabled", True)))
    job = repo.get(job_id)
    if not job: raise StudioError("missing_job", "Không tìm thấy task video đã chọn.")
    if job["status"] in ("queued", "running"): raise StudioError("job_busy", "Chờ hoặc dừng công việc đang chạy trước khi chèn tagname.")
    src = repo.artifact(job_id, "source")
    if (not src or not Path(src["path"]).is_file()) and (not job.get("local_source") or not Path(job["local_source"]).is_file()):
        raise StudioError("tag_source", "Cần tải/nhập xong video nguồn trước khi chèn tagname kênh.")
    config = json.loads(job["config_json"])
    config["channel_tag"] = validated
    config["next_action"] = "region_subtitles"
    config.setdefault("region_subtitles", {"enabled": False})
    if config["region_subtitles"].get("enabled"):
        from core.narration import translation_input
        from utils.common import sha256
        config["region_subtitles"]["translation_hash"] = sha256(translation_input(repo, workspace, job_id)[0])
    with repo.db:
        repo.db.execute("UPDATE jobs SET config_json=?,status='queued',stage='region_subtitles',progress=NULL,error_code=NULL,error_message=NULL,updated_at=? WHERE id=?", (json.dumps(config), now(), job_id))
    return validated
