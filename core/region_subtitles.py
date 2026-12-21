"""User-selected blur and Vietnamese captions. No network or Qt dependency."""
import json
import math
import os
import uuid
from pathlib import Path
from fractions import Fraction

from core.media import probe, check_space
from core.narration import translation_input
from core.segments import validate_segments
from core.timeline_narration import source_video, make_preview
from utils.subtitle_style import DEFAULT_FONT
from core.pipeline import config_hash, copy_atomic
from storage.repository import now
from utils.common import StudioError, sha256, atomic_json


def validate_region(value):
    try:
        r = {key: float(value[key]) for key in ("x", "y", "w", "h")}
    except (TypeError, ValueError, KeyError):
        raise StudioError("subtitle_region", "Kéo chọn một vùng trên hình video trước.") from None
    if (not all(math.isfinite(v) for v in r.values()) or r["x"] < 0 or r["y"] < 0 or r["w"] < .05 or r["h"] < .04
            or r["x"]+r["w"] > 1.000001 or r["y"]+r["h"] > 1.000001):
        raise StudioError("subtitle_region", "Vùng phải nằm trong hình, rộng ít nhất 5% và cao ít nhất 4%.")
    return r


def prepare_region_subtitles(repo, workspace, job_id, region=None, *, enabled=True, font_size=44, blur=18,
                             mask_mode="blur", crop_top=0, crop_bottom=0, band_top=6, band_bottom=10,
                             font_name=DEFAULT_FONT, font_color="#FFFFFF"):
    from utils.subtitle_style import validate_style
    style=validate_style({'font_size':font_size,'font_name':font_name,'font_color':font_color})
    if type(enabled) is not bool or type(font_size) is not int or not 24 <= font_size <= 96 or type(blur) is not int or not 2 <= blur <= 40:
        raise StudioError("subtitle_settings", "Cỡ chữ cần 24–96; mức mờ cần 2–40.")
    if mask_mode not in ("blur","black","bands") or any(type(v) is not int or not 0<=v<=40 for v in (crop_top,crop_bottom)):
        raise StudioError("subtitle_settings", "Chọn kiểu che chữ hợp lệ; cắt hình trên và dưới cần từ 0–40%.")
    band_region(band_top,band_bottom)
    job = repo.get(job_id)
    if job["status"] in ("queued", "running"):
        raise StudioError("job_busy", "Chờ hoặc dừng công việc đang chạy trước khi chèn phụ đề.")
    path, _ = translation_input(repo, workspace, job_id)
    region = (band_region(band_top,band_bottom) if mask_mode=="bands" else validate_region(region)) if enabled else None
    config = json.loads(job["config_json"])
    config.update(next_action="region_subtitles", region_subtitles={"enabled": enabled, "region": region,
                  **style, "blur": blur, "mask_mode":mask_mode,
                  "crop_top":crop_top if enabled and mask_mode!="bands" else 0,
                  "crop_bottom":crop_bottom if enabled and mask_mode!="bands" else 0,
                  "band_top":band_top,"band_bottom":band_bottom,
                  "translation_hash": sha256(path)})
    with repo.db:
        repo.db.execute("UPDATE jobs SET config_json=?,status='queued',stage='region_subtitles',progress=NULL,error_code=NULL,error_message=NULL,updated_at=? WHERE id=?", (json.dumps(config), now(), job_id))


def pixel_region(region, width, height):
    r = validate_region(region)
    x, y = math.floor(r["x"]*width), math.floor(r["y"]*height)
    # Chroma-aligned crop preserves the selected position on YUV420 frames.
    x, y = x//2*2, y//2*2
    right = min(width, math.ceil((r["x"]+r["w"])*width/2)*2)
    bottom = min(height, math.ceil((r["y"]+r["h"])*height/2)*2)
    return x, y, right-x, bottom-y


def band_region(top, bottom):
    if type(top) is not int or not 0<=top<=40 or type(bottom) is not int or not 8<=bottom<=40:
        raise StudioError("subtitle_bands","Dải đen trên cần 0–40%, dải dưới 8–40% để có chỗ đặt phụ đề.")
    return {"x":.02,"y":1-bottom/100,"w":.96,"h":bottom/100}


def caption_geometry(plan, width, height):
    if plan.get("mask_mode")=="bands":
        region=band_region(plan.get("band_top",6),plan.get("band_bottom",10))
        return 0,height,region
    top,bottom=plan.get("crop_top",0),plan.get("crop_bottom",0)
    if any(type(v) is not int or not 0<=v<=40 for v in (top,bottom)) or plan.get("mask_mode","blur") not in ("blur","black"):
        raise StudioError("subtitle_settings","Cấu hình che chữ/crop không hợp lệ; chọn lại tùy chọn.")
    top=math.floor(height*top/100/2)*2
    bottom=math.floor(height*bottom/100/2)*2
    kept=height-top-bottom
    if kept<16:
        raise StudioError("subtitle_crop","Phần hình còn lại quá thấp; giảm crop trên/dưới.")
    x,y,w,h=pixel_region(plan["region"],width,height)
    low,high=max(y,top),min(y+h,top+kept)
    if high-low<max(4,kept*.04):
        raise StudioError("subtitle_crop","Crop đã cắt mất vùng phụ đề. Kéo chọn lại vùng trong phần hình còn lại.")
    return top,kept,{"x":x/width,"y":(low-top)/kept,"w":w/width,"h":(high-low)/kept}


def _blur_filter(w, h, sigma):
    """Pyramidal downscale+boxblur for large regions (much faster on 1080p/4K), safe fallback for tiny regions."""
    if w >= 64 and h >= 32 and sigma >= 6:
        sw = max(8, (w // 4) // 2 * 2)
        sh = max(8, (h // 4) // 2 * 2)
        lr = max(1, min(max(1, round(sigma / 4)), sw // 2 - 1, sh // 2 - 1))
        cr = max(1, min(max(1, lr // 2), sw // 4 - 1, sh // 4 - 1))
        return f"scale={sw}:{sh}:flags=fast_bilinear,boxblur=luma_radius={lr}:luma_power=2:chroma_radius={cr}:chroma_power=2,scale={w}:{h}:flags=fast_bilinear"
    if w >= 8 and h >= 8:
        lr = max(1, min(int(sigma), w // 2 - 1, h // 2 - 1))
        cr = max(1, min(max(1, int(sigma) // 2), w // 4 - 1, h // 4 - 1))
        return f"boxblur=luma_radius={lr}:luma_power=2:chroma_radius={cr}:chroma_power=2"
    return f"gblur=sigma={sigma}"


_MIN_SPLIT_PART_MS = 750


def _ass_font_size(font):
    """libass treats \\fs as the full line height (ascent + descent). Emitting that height makes the
    glyphs exactly as large as a normal `size` px font (EM square), matching Word/CapCut/Premiere."""
    ascent, descent = font.getmetrics()
    return ascent + descent


def _wrap_lines(font, words, available_w, max_lines=3, *, balance=False):
    if max_lines < 1 or not words:
        return None
    space_w = font.getlength(" ")
    widths = [font.getlength(word) for word in words]
    lines, cur_words, cur_w = [], [], 0.0
    for word, ww in zip(words, widths):
        if ww > available_w:
            return None
        proposed_w = cur_w + space_w + ww if cur_words else ww
        if proposed_w > available_w:
            lines.append(" ".join(cur_words))
            cur_words, cur_w = [word], ww
            if len(lines) >= max_lines:
                return None
        else:
            cur_words.append(word)
            cur_w = proposed_w
    lines.append(" ".join(cur_words))
    if balance and len(lines) == 2 and len(words) >= 4:
        # Prefix widths let us pick the most balanced 2-line split in O(W).
        prefix = [0.0]
        for ww in widths:
            prefix.append(prefix[-1] + ww)
        total_w = prefix[-1]
        best_split, best_diff = None, float("inf")
        n = len(words)
        for split_at in range(1, n):
            lw = prefix[split_at] + space_w * (split_at - 1)
            rw = (total_w - prefix[split_at]) + space_w * (n - split_at - 1)
            if lw <= available_w and rw <= available_w and abs(lw - rw) < best_diff:
                best_split, best_diff = split_at, abs(lw - rw)
        if best_split is not None:
            lines = [" ".join(words[:best_split]), " ".join(words[best_split:])]
    return lines


def _split_words_balanced(words, parts):
    if parts <= 1 or len(words) < parts:
        return [words]
    total = sum(len(w) + 1 for w in words)
    chunks, start = [], 0
    for part in range(1, parts):
        target = total * part / parts
        best_idx, best_score, acc = start + 1, float("inf"), 0
        for idx in range(start + 1, len(words) - (parts - part) + 1):
            acc += len(words[idx - 1]) + 1
            prev = words[idx - 1]
            punct_bonus = (-total * 0.12 if prev[-1] in ".!?。！？"
                           else -total * 0.08 if prev[-1] in ",;:，；：—–" else 0.0)
            score = abs(acc - target) + punct_bonus
            if score < best_score:
                best_score, best_idx = score, idx
        chunks.append(words[start:best_idx])
        start = best_idx
    chunks.append(words[start:])
    return chunks


def _split_timings(start_ms, end_ms, chunks):
    if len(chunks) <= 1:
        return [(start_ms, end_ms)]
    weights = [max(1, sum(len(w) + 1 for w in chunk)) for chunk in chunks]
    total = sum(weights)
    dur = end_ms - start_ms
    n = len(chunks)
    bounds = [start_ms]
    acc = 0
    for i, weight in enumerate(weights[:-1], 1):
        acc += weight
        raw = start_ms + round(dur * acc / total)
        bounds.append(max(bounds[-1] + 1, min(end_ms - (n - i), raw)))
    bounds.append(end_ms)
    return list(zip(bounds[:-1], bounds[1:]))


def _layout_cue(font, words, aw_scaled, max_lines, dur_ms, *, balance=False):
    if max_lines < 1:
        return None
    direct = _wrap_lines(font, words, aw_scaled, max_lines=max_lines, balance=balance)
    if direct is not None:
        return [(words, direct)]
    max_parts = min(4, dur_ms // _MIN_SPLIT_PART_MS)
    for parts in range(2, max_parts + 1):
        chunks = _split_words_balanced(words, parts)
        wrapped = [_wrap_lines(font, chunk, aw_scaled, max_lines=max_lines, balance=balance) for chunk in chunks]
        if all(lines is not None for lines in wrapped):
            return list(zip(chunks, wrapped))
    return None


def _is_extreme_outlier(total_rows, text_len, dur_ms):
    # Physically unreadable (>60 chars/s, >60 chars) glitches in long videos must not shrink all other cues.
    return total_rows > 10 and text_len > max(60, dur_ms * 0.06)


def build_ass(rows, region, width, height, font_size, font_name=DEFAULT_FONT, font_color="#FFFFFF"):
    try:
        import pysubs2
        from PIL import ImageFont
    except ImportError:
        raise StudioError("subtitle_dependency", "Chèn phụ đề cần pysubs2 và Pillow. Cài extra desktop/render.") from None
    rows = validate_segments(rows)
    from utils.subtitle_style import validate_style,resolve_font
    style=validate_style({'font_size':font_size,'font_name':font_name,'font_color':font_color})
    font_path,bold=resolve_font(style['font_name'])
    color=style['font_color']
    x, y, w, h = pixel_region(region, width, height)
    # ASS uses a stable 1080 reference height, including portrait media.
    scale = 1080/height
    canvas = round(width*scale)
    available_w, available_h = max(1.0, w*scale-16), max(1.0, h*scale-8)
    prepared = []
    for row in rows:
        text = " ".join(row["translated_text"].split())
        if not text:
            raise StudioError("subtitle_translation", f"Đoạn {row['id']} chưa có bản dịch.")
        # Treat transcript as text, never execute ASS commands supplied by it.
        text = text.replace("\\", "＼").replace("{", "｛").replace("}", "｝")
        prepared.append((row, text.split(), len(text), row["end_ms"] - row["start_ms"]))

    font_metrics = {}
    def get_metrics(sz):
        entry = font_metrics.get(sz)
        if entry is None:
            f = ImageFont.truetype(str(font_path), sz)
            line = _ass_font_size(f)
            # +3% width guards outline/kerning differences between Pillow and libass.
            entry = font_metrics[sz] = (f, available_w / 1.03, min(3, int(available_h // line)), line)
        return entry

    total_rows = len(prepared)
    normal_rows = [item for item in prepared if not _is_extreme_outlier(total_rows, item[2], item[3])]
    sizing_rows = normal_rows or prepared

    # Pass 1: find ONE uniform font size across normal cues (splitting long sentences across time instead of shrinking the whole video).
    uniform_size = font_size
    for row, words, _, dur_ms in sizing_rows:
        while uniform_size >= 24:
            font, aw_scaled, max_lines, _ = get_metrics(uniform_size)
            if _layout_cue(font, words, aw_scaled, max_lines, dur_ms) is not None:
                break
            uniform_size -= 1
        else:
            raise StudioError("subtitle_fit", f"Đoạn {row['id']} không vừa vùng đã chọn. Tăng vùng, giảm cỡ chữ hoặc rút gọn bản dịch.")

    # Pass 2: render every cue with uniform_size (and balanced 2-line wraps / clean timed splits when needed).
    result = pysubs2.SSAFile()
    result.info.update(PlayResX=str(canvas), PlayResY="1080", WrapStyle="2")
    result.styles["Default"] = pysubs2.SSAStyle(fontname=style['font_name'], bold=bold, fontsize=get_metrics(uniform_size)[3],
        primarycolor=pysubs2.Color(int(color[1:3],16),int(color[3:5],16),int(color[5:7],16)), outlinecolor=pysubs2.Color(0, 0, 0), outline=2, shadow=0,
        alignment=pysubs2.Alignment.MIDDLE_CENTER, marginl=0, marginr=0, marginv=0)
    cx, cy = round((x+w/2)*scale), round((y+h/2)*scale)
    clip = f"{round(x*scale)},{round(y*scale)},{round((x+w)*scale)},{round((y+h)*scale)}"
    for row, words, _, dur_ms in prepared:
        cue_size = uniform_size
        layout = None
        while cue_size >= 24:
            font, aw_scaled, max_lines, line = get_metrics(cue_size)
            layout = _layout_cue(font, words, aw_scaled, max_lines, dur_ms, balance=True)
            if layout is not None:
                break
            cue_size -= 1
        if layout is None:
            raise StudioError("subtitle_fit", f"Đoạn {row['id']} không vừa vùng đã chọn. Tăng vùng, giảm cỡ chữ hoặc rút gọn bản dịch.")
        prefix = rf"{{\an5\pos({cx},{cy})\fs{line}\q2\clip({clip})}}"
        chunks = [chunk for chunk, _ in layout]
        for (seg_start, seg_end), (_, lines) in zip(_split_timings(row["start_ms"], row["end_ms"], chunks), layout):
            result.append(pysubs2.SSAEvent(start=seg_start, end=seg_end, text=prefix+r"\N".join(lines)))
    return result.to_string("ass")


_VISUAL_KEYS = (
    "enabled", "region", "font_size", "font_name", "font_color",
    "blur", "mask_mode", "crop_top", "crop_bottom", "band_top", "band_bottom",
)


def has_active_visuals(repo, job_id, config):
    cap = config.get("region_subtitles") or {}
    has_sub = bool(cap.get("enabled") and repo.artifact(job_id, "translation"))
    has_tag = bool((config.get("channel_tag") or {}).get("enabled"))
    return has_sub or has_tag


def _reusable_captioned_video(folder, source_hash, text_hash, plan, tag_plan, token):
    """If an existing captioned preview already has the exact same burned visuals, reuse its video stream via -c:v copy."""
    report_path = folder / "report.json"
    if not report_path.is_file():
        return None
    try:
        old = json.loads(report_path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    if old.get("source_hash") != source_hash:
        return None
    if bool(old.get("enabled")) != bool(plan.get("enabled")):
        return None
    if plan.get("enabled"):
        if old.get("translation_hash") != text_hash:
            return None
        if any(old.get(k) != plan.get(k) for k in _VISUAL_KEYS):
            return None
    if (old.get("channel_tag") or {"enabled": False}) != tag_plan:
        return None
    old_preview = Path(old.get("preview", ""))
    if not old_preview.is_file() or not old.get("preview_hash"):
        return None
    if sha256(old_preview, token) != old["preview_hash"]:
        return None
    return old_preview


def run_region_subtitles(repo, workspace, job_id, config, token, limits, progress):
    from core.channel_tag import render_tag_png, tag_pixel_geometry, validate_channel_tag
    from utils.dependencies import require_media_tools
    require_media_tools()
    plan = config.get("region_subtitles") or {"enabled": False}
    raw_tag = config.get("channel_tag") or {"enabled": False}
    tag_plan = validate_channel_tag(raw_tag, require_complete=True) if raw_tag.get("enabled") else {"enabled": False}
    sub_enabled = bool(plan.get("enabled"))
    tag_enabled = bool(tag_plan.get("enabled"))

    source = source_video(repo, workspace, job_id, token)
    source_hash = sha256(source, token)
    text_path, text_hash = None, None
    if sub_enabled:
        text_path, _ = translation_input(repo, workspace, job_id)
        text_hash = sha256(text_path, token)
        if text_hash != plan["translation_hash"]:
            raise StudioError("subtitle_changed", "Bản dịch đã thay đổi; lưu và áp dụng lại.")
    else:
        tr_art = repo.artifact(job_id, "translation")
        if tr_art and Path(tr_art["path"]).is_file():
            text_path = Path(tr_art["path"])
            text_hash = sha256(text_path, token)
    ref_hash = text_hash or source_hash

    audio = source
    mixed = repo.artifact(job_id, "dubbed_audio")
    if mixed:
        audio = Path(mixed["path"])
        if mixed["input_hash"] != ref_hash or not audio.is_file() or sha256(audio, token) != mixed["content_hash"]:
            raise StudioError("subtitle_audio", "Âm thuyết minh không khớp bản dịch; trộn lại trước khi áp dụng.")
    audio_hash = sha256(audio, token)
    info = probe(source, token)
    video = next(s for s in info["streams"] if s.get("codec_type") == "video")
    duration = float(info["format"]["duration"])
    if duration > limits.max_duration:
        raise StudioError("duration_limit", "Video vượt giới hạn thời lượng.")
    folder = workspace.owned(job_id)/"region-subtitles"
    folder.mkdir(exist_ok=True)
    check_space(folder, limits, min(limits.max_bytes, source.stat().st_size*3))
    temporary = folder/(uuid.uuid4().hex+".mkv")
    progress_path = folder/"progress.txt"
    progress_path.unlink(missing_ok=True)
    tag_png = folder/"channel_tag.png"
    tag_png.unlink(missing_ok=True)
    from storage.output_paths import output_directory
    output = output_directory(config,"previews")
    destination = output/(job_id+".captions-"+uuid.uuid4().hex[:8]+".preview.mkv")
    msg = ("Đang chèn phụ đề và tagname kênh trên máy; không gọi AI." if sub_enabled and tag_enabled
           else "Đang chèn tagname kênh trên máy; không gọi AI." if tag_enabled
           else "Đang xử lý vùng phụ đề trên máy; không gọi AI.")
    progress({"stage": "region_subtitles", "message": msg})
    try:
        crop_y, expected_height = 0, video["height"]
        if sub_enabled or tag_enabled:
            reusable = _reusable_captioned_video(folder, source_hash, text_hash, plan, tag_plan, token)
            if reusable is not None:
                if sub_enabled:
                    crop_y, expected_height, _ = caption_geometry(plan, video["width"], video["height"])
                progress({"stage": "region_subtitles", "message": "Giữ nguyên hình phụ đề đã dựng, ghép nhanh âm thanh mới (không mã hóa lại)."})
                used_encoder = "copy"
                make_preview(reusable, audio, temporary, token, limits)
            else:
                if sub_enabled:
                    rows = validate_segments(json.loads(text_path.read_text(encoding="utf-8"))["segments"])
                    if max(row["end_ms"] for row in rows) > duration*1000+100:
                        raise StudioError("subtitle_duration", "Phụ đề vượt cuối video; cần kiểm tra timestamp.")
                    crop_y,expected_height,region=caption_geometry(plan,video["width"],video["height"])
                    ass = build_ass(rows, region, video["width"], expected_height, plan["font_size"],plan.get('font_name',DEFAULT_FONT),plan.get('font_color','#FFFFFF'))
                    from core.srt import write_srt
                    write_srt(folder/"captions.ass", ass)
                    x, y, w, h = pixel_region(region, video["width"], expected_height)
                    sigma = plan["blur"]
                    out_sub = "[v_sub]" if tag_enabled else "[v]"
                    need_crop = crop_y != 0 or expected_height != video["height"]
                    filters = f"[0:v]crop=iw:{expected_height}:0:{crop_y}[cropped];" if need_crop else ""
                    base_pad = "[cropped]" if need_crop else "[0:v]"
                    if plan.get("mask_mode")=="bands":
                        top=math.floor(video["height"]*plan.get("band_top",6)/100/2)*2
                        bottom=video["height"]-y
                        filters += base_pad
                        if top:
                            filters += f"drawbox=x=0:y=0:w=iw:h={top}:color=black:t=fill,"
                        filters += f"drawbox=x=0:y={y}:w=iw:h={bottom}:color=black:t=fill,ass=filename=captions.ass{out_sub}"
                    elif plan.get("mask_mode","blur")=="black":
                        filters += f"{base_pad}drawbox=x={x}:y={y}:w={w}:h={h}:color=black:t=fill,ass=filename=captions.ass{out_sub}"
                    else:
                        filters += f"{base_pad}split[base][area];[area]crop={w}:{h}:{x}:{y},{_blur_filter(w, h, sigma)}[blur];[base][blur]overlay={x}:{y}:format=auto,ass=filename=captions.ass{out_sub}"
                    src_tag_pad = "[v_sub]"
                else:
                    filters = ""
                    src_tag_pad = "[0:v]"

                extra_inputs = []
                if tag_enabled:
                    tx, ty, tw, th = tag_pixel_geometry(tag_plan, video["width"], video["height"], crop_top_px=crop_y, kept_height=expected_height)
                    render_tag_png(tag_plan, tag_png, tw, th, expected_height)
                    extra_inputs = ["-protocol_whitelist", "file,pipe", "-i", str(tag_png)]
                    sep = ";" if filters else ""
                    if tag_plan["bg_mode"] == "blur":
                        filters += f"{sep}{src_tag_pad}split[tbase][tarea];[tarea]crop={tw}:{th}:{tx}:{ty},{_blur_filter(tw, th, 14)}[tblur];[tbase][tblur]overlay={tx}:{ty}:format=auto[v_tbg];[v_tbg][2:v]overlay={tx}:{ty}:format=auto[v]"
                    elif tag_plan["bg_mode"] == "black":
                        filters += f"{sep}{src_tag_pad}drawbox=x={tx}:y={ty}:w={tw}:h={th}:color=black:t=fill[v_tbg];[v_tbg][2:v]overlay={tx}:{ty}:format=auto[v]"
                    else:
                        filters += f"{sep}{src_tag_pad}[2:v]overlay={tx}:{ty}:format=auto[v]"

                import time
                from core.video_encoder import run_with_encoder_fallback
                last_act = {"at": time.monotonic(), "us": -1}
                def activity():
                    try:
                        with progress_path.open("rb") as f:
                            f.seek(0, os.SEEK_END)
                            f.seek(max(0, f.tell() - 2048))
                            tail = f.read().decode("ascii", errors="ignore")
                        values = [line.split("=",1)[1] for line in tail.splitlines() if line.startswith("out_time_us=")]
                        if values and values[-1].lstrip("-").isdigit():
                            us = int(values[-1])
                            if us > last_act["us"]:
                                last_act["us"] = us
                                last_act["at"] = time.monotonic()
                            progress({"stage": "region_subtitles", "processed_ms": min(round(duration*1000), us//1000), "duration_ms": round(duration*1000)})
                    except OSError:
                        pass
                    return last_act["at"]
                def build_cmd(encoder_args):
                    return [
                        "ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file,pipe", "-i", str(source),
                        "-protocol_whitelist", "file,pipe", "-i", str(audio), *extra_inputs,
                        "-filter_complex", filters, "-map", "[v]", "-map", "1:a:0?",
                        *encoder_args, "-fps_mode", "passthrough",
                        "-c:a", "flac", "-sample_fmt", "s16", "-compression_level", "1", "-t", str(duration), "-progress", str(progress_path), "-fs", str(limits.max_bytes+1), str(temporary),
                    ]
                used_encoder, _ = run_with_encoder_fallback(build_cmd, token, timeout=limits.timeout, cwd=folder, activity=activity)
        else:
            used_encoder = "copy"
            make_preview(source, audio, temporary, token, limits)
        result = probe(temporary, token)
        v = next(s for s in result["streams"] if s.get("codec_type") == "video")
        if (v["width"] != video["width"] or v["height"] != expected_height or abs(float(result["format"]["duration"])-duration) > .25
                or abs(float(Fraction(v["avg_frame_rate"]))-float(Fraction(video["avg_frame_rate"]))) > .05 or temporary.stat().st_size > limits.max_bytes):
            raise StudioError("subtitle_quality", "Bản sửa chưa giữ đúng thông số video; không công bố kết quả.")
        if sha256(source, token) != source_hash or (text_path is not None and sha256(text_path, token) != text_hash) or sha256(audio, token) != audio_hash:
            raise StudioError("subtitle_changed", "Đầu vào thay đổi khi xử lý; áp dụng lại sau khi lưu.")
        digest = sha256(temporary, token)
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(temporary, destination)
        except OSError:
            copy_atomic(temporary, destination, token, limits, progress)
        report = {"source_hash": source_hash, "audio_hash": audio_hash, "preview": str(destination), "preview_hash": digest,
                  "output_width":v["width"],"output_height":v["height"],"video_encoder":used_encoder,
                  "channel_tag":tag_plan,**plan}
        atomic_json(folder/"report.json", report)
        with repo.db:
            repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage='render'", (job_id,))
            repo.db.execute("INSERT OR REPLACE INTO artifacts VALUES (?,?,?,?,?,?)", (job_id,"preview",str(destination),ref_hash,config_hash(report),digest))
            repo.db.execute("UPDATE jobs SET status='completed',stage='completed',progress=1,output_path=?,updated_at=? WHERE id=?", (str(destination),now(),job_id))
        from storage.cleanup import prune_job_previews
        prune_job_previews(repo, workspace, job_id, keep=destination)
        progress({"stage": "completed", "message": "Đã cập nhật Bản sửa. Xem kiểm tra rồi bấm Xuất video."})
        return destination
    finally:
        temporary.unlink(missing_ok=True)
        temporary.with_suffix(".part.mkv").unlink(missing_ok=True)
        progress_path.unlink(missing_ok=True)
        tag_png.unlink(missing_ok=True)


def reapply_visuals(repo, workspace, job_id, config, token, limits, progress):
    """Re-apply active region subtitles and/or channel tagname after an audio change."""
    cap = config.get("region_subtitles", {})
    has_sub = bool(cap.get("enabled") and repo.artifact(job_id, "translation"))
    has_tag = bool(config.get("channel_tag", {}).get("enabled"))
    if not (has_sub or has_tag):
        return None
    if has_sub:
        prepare_region_subtitles(
            repo, workspace, job_id, cap["region"], font_size=cap["font_size"], blur=cap["blur"],
            mask_mode=cap.get("mask_mode", "blur"), crop_top=cap.get("crop_top", 0), crop_bottom=cap.get("crop_bottom", 0),
            band_top=cap.get("band_top", 6), band_bottom=cap.get("band_bottom", 10),
            font_name=cap.get("font_name", DEFAULT_FONT), font_color=cap.get("font_color", "#FFFFFF"),
        )
    current = json.loads(repo.get(job_id)["config_json"])
    repo.update(job_id, "running", stage="region_subtitles", progress=None)
    return run_region_subtitles(repo, workspace, job_id, current, token, limits, progress)
