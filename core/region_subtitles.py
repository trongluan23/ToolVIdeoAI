"""User-selected blur and Vietnamese captions. No network or Qt dependency."""
import json
import math
import uuid
from pathlib import Path
from fractions import Fraction

from core.media import probe, check_space
from core.narration import translation_input
from core.segments import validate_segments
from core.timeline_narration import source_video, make_preview
from core.pipeline import config_hash, copy_atomic
from storage.repository import now
from utils.common import StudioError, sha256, atomic_json
from workers.process import run_process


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
                             font_name="Segoe UI", font_color="#FFFFFF"):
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


def build_ass(rows, region, width, height, font_size, font_name="Segoe UI", font_color="#FFFFFF"):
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
    available_w, available_h = w*scale-24, h*scale-16
    result = pysubs2.SSAFile()
    result.info.update(PlayResX=str(canvas), PlayResY="1080", WrapStyle="2")
    result.styles["Default"] = pysubs2.SSAStyle(fontname=style['font_name'], bold=bold, fontsize=font_size,
        primarycolor=pysubs2.Color(int(color[1:3],16),int(color[3:5],16),int(color[5:7],16)), outlinecolor=pysubs2.Color(0, 0, 0), outline=2, shadow=0,
        alignment=pysubs2.Alignment.MIDDLE_CENTER, marginl=0, marginr=0, marginv=0)
    for row in rows:
        text = " ".join(row["translated_text"].split())
        if not text:
            raise StudioError("subtitle_translation", f"Đoạn {row['id']} chưa có bản dịch.")
        # Treat transcript as text, never execute ASS commands supplied by it.
        text = text.replace("\\", "＼").replace("{", "｛").replace("}", "｝")
        fitted = None
        for size in range(font_size, 23, -1):
            font = ImageFont.truetype(str(font_path), size)
            lines, current = [], ""
            for word in text.split():
                if font.getlength(word) > available_w:
                    break
                proposed = (current+" "+word).strip()
                if font.getlength(proposed) > available_w:
                    lines.append(current)
                    current = word
                else:
                    current = proposed
            else:
                lines.append(current)
                ascent, descent = font.getmetrics()
                if len(lines) <= 3 and len(lines)*(ascent+descent+4) <= available_h:
                    fitted = (size, lines)
                    break
        if fitted is None:
            raise StudioError("subtitle_fit", f"Đoạn {row['id']} không vừa vùng đã chọn. Tăng vùng, giảm cỡ chữ hoặc rút gọn bản dịch.")
        size, lines = fitted
        cx, cy = round((x+w/2)*scale), round((y+h/2)*scale)
        clip = f"{round(x*scale)},{round(y*scale)},{round((x+w)*scale)},{round((y+h)*scale)}"
        prefix = rf"{{\an5\pos({cx},{cy})\fs{size}\q2\clip({clip})}}"
        result.append(pysubs2.SSAEvent(start=row["start_ms"], end=row["end_ms"], text=prefix+r"\N".join(lines)))
    return result.to_string("ass")


def run_region_subtitles(repo, workspace, job_id, config, token, limits, progress):
    from utils.dependencies import require_media_tools
    require_media_tools()
    plan = config["region_subtitles"]
    text_path, _ = translation_input(repo, workspace, job_id)
    text_hash = sha256(text_path, token)
    if text_hash != plan["translation_hash"]:
        raise StudioError("subtitle_changed", "Bản dịch đã thay đổi; lưu và áp dụng lại.")
    source = source_video(repo, workspace, job_id, token)
    source_hash = sha256(source, token)
    audio = source
    mixed = repo.artifact(job_id, "dubbed_audio")
    if mixed:
        audio = Path(mixed["path"])
        if mixed["input_hash"] != text_hash or not audio.is_file() or sha256(audio, token) != mixed["content_hash"]:
            raise StudioError("subtitle_audio", "Âm thuyết minh không khớp bản dịch; trộn lại trước khi chèn phụ đề.")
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
    from storage.output_paths import output_directory
    output = output_directory(config,"previews")
    destination = output/(job_id+".captions-"+uuid.uuid4().hex[:8]+".preview.mkv")
    progress({"stage": "region_subtitles", "message": "Đang xử lý vùng phụ đề trên máy; không gọi AI."})
    try:
        expected_height=video["height"]
        if plan["enabled"]:
            rows = validate_segments(json.loads(text_path.read_text(encoding="utf-8"))["segments"])
            if max(row["end_ms"] for row in rows) > duration*1000+100:
                raise StudioError("subtitle_duration", "Phụ đề vượt cuối video; cần kiểm tra timestamp.")
            crop_y,expected_height,region=caption_geometry(plan,video["width"],video["height"])
            ass = build_ass(rows, region, video["width"], expected_height, plan["font_size"],plan.get('font_name','Segoe UI'),plan.get('font_color','#FFFFFF'))
            from core.srt import write_srt
            write_srt(folder/"captions.ass", ass)
            x, y, w, h = pixel_region(region, video["width"], expected_height)
            sigma = plan["blur"]
            filters = f"[0:v]crop=iw:{expected_height}:0:{crop_y}[cropped];"
            if plan.get("mask_mode")=="bands":
                top=math.floor(video["height"]*plan.get("band_top",6)/100/2)*2
                bottom=video["height"]-y
                filters += "[cropped]"
                if top:
                    filters += f"drawbox=x=0:y=0:w=iw:h={top}:color=black:t=fill,"
                filters += f"drawbox=x=0:y={y}:w=iw:h={bottom}:color=black:t=fill,ass=filename=captions.ass[v]"
            elif plan.get("mask_mode","blur")=="black":
                filters += f"[cropped]drawbox=x={x}:y={y}:w={w}:h={h}:color=black:t=fill,ass=filename=captions.ass[v]"
            else:
                filters += f"[cropped]split[base][area];[area]crop={w}:{h}:{x}:{y},gblur=sigma={sigma}[blur];[base][blur]overlay={x}:{y}:format=auto,ass=filename=captions.ass[v]"
            def activity():
                try:
                    values = [line.split("=",1)[1] for line in progress_path.read_text(encoding="ascii").splitlines() if line.startswith("out_time_us=")]
                    if values and values[-1].lstrip("-").isdigit():
                        progress({"stage": "region_subtitles", "processed_ms": min(round(duration*1000), int(values[-1])//1000), "duration_ms": round(duration*1000)})
                except OSError:
                    pass
                return started
            import time
            started = time.monotonic()
            run_process(["ffmpeg", "-v", "error", "-nostdin", "-y", "-protocol_whitelist", "file,pipe", "-i", str(source),
                "-protocol_whitelist", "file,pipe", "-i", str(audio), "-filter_complex", filters, "-map", "[v]", "-map", "1:a:0?",
                "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-fps_mode", "passthrough",
                "-c:a", "pcm_s16le", "-t", str(duration), "-progress", str(progress_path), "-fs", str(limits.max_bytes+1), str(temporary)],
                token, timeout=limits.timeout, cwd=folder, activity=activity)
        else:
            make_preview(source, audio, temporary, token, limits)
        result = probe(temporary, token)
        v = next(s for s in result["streams"] if s.get("codec_type") == "video")
        if (v["width"] != video["width"] or v["height"] != expected_height or abs(float(result["format"]["duration"])-duration) > .25
                or abs(float(Fraction(v["avg_frame_rate"]))-float(Fraction(video["avg_frame_rate"]))) > .05 or temporary.stat().st_size > limits.max_bytes):
            raise StudioError("subtitle_quality", "Bản sửa chưa giữ đúng thông số video; không công bố kết quả.")
        if sha256(source, token) != source_hash or sha256(text_path, token) != text_hash or sha256(audio, token) != audio_hash:
            raise StudioError("subtitle_changed", "Đầu vào thay đổi khi xử lý; áp dụng lại sau khi lưu.")
        digest = sha256(temporary, token)
        copy_atomic(temporary, destination, token, limits, progress)
        report = {"source_hash": source_hash, "audio_hash": audio_hash, "preview": str(destination), "preview_hash": digest,
                  "output_width":v["width"],"output_height":v["height"],**plan}
        atomic_json(folder/"report.json", report)
        with repo.db:
            repo.db.execute("DELETE FROM artifacts WHERE job_id=? AND stage='render'", (job_id,))
            repo.db.execute("INSERT OR REPLACE INTO artifacts VALUES (?,?,?,?,?,?)", (job_id,"preview",str(destination),text_hash,config_hash(report),digest))
            repo.db.execute("UPDATE jobs SET status='completed',stage='completed',progress=1,output_path=?,updated_at=? WHERE id=?", (str(destination),now(),job_id))
        progress({"stage": "completed", "message": "Đã cập nhật Bản sửa. Xem kiểm tra rồi bấm Xuất video."})
        return destination
    finally:
        temporary.unlink(missing_ok=True)
        temporary.with_suffix(".part.mkv").unlink(missing_ok=True)
        progress_path.unlink(missing_ok=True)
