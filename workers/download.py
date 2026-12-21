"""Private subprocess entry point; communicates via atomic JSON + event lines."""
import json
import shutil
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from core.media import check_space
from core.network import install_network_guard, restrict_handlers
from storage.download_settings import validate_download_settings
from utils.common import StudioError, atomic_json
from utils.config import Limits
from utils.validation import SHORT_URL_HOSTS, normalize_source_url, validate_url


class QuietLogger:
    def debug(self, message): pass
    def info(self, message): pass
    def warning(self, message): pass
    def error(self, message): pass


def safe_error(exc):
    if isinstance(exc, StudioError):
        return {"code": exc.code, "message": str(exc)}
    # Inspect in memory only. Never persist the original exception: it may contain
    # signed URLs, cookie values or headers. Prefer the actionable final error.
    text = str(exc).lower()
    if any(k in text for k in ("could not copy", "failed to decrypt", "dpapi", "cookie database", "could not find", "permission denied")) and "cookie" in text:
        return {"code": "cookie_browser_locked", "message": "Không đọc được cookie trực tiếp từ trình duyệt (Chrome/Edge đang mở, hoặc cookie được hệ điều hành mã hóa). Hãy chọn Firefox hoặc xuất file cookies.txt (Netscape) trong Cài đặt → Nâng cao."}
    if "certificate_verify_failed" in text or "certificate verify failed" in text:
        return {"code": "tls_certificate", "message": "Không xác minh được chứng chỉ HTTPS. Nếu đang dùng VPN/proxy chặn HTTPS, hãy tắt chế độ đó; nếu không, cài lại bản mới nhất của ứng dụng."}
    if any(k in text for k in ("fresh cookies", "cookies are needed", "cookies required", "sign in to confirm", "login required", "s_v_web_id", "need login")):
        return {"code": "cookies_required", "message": "Nền tảng yêu cầu cookie phiên mới (Douyin/Bilibili/YouTube). Hãy bấm “Đăng nhập…” ở thanh URL hoặc Cài đặt → Nâng cao → Đăng nhập Douyin / Bilibili."}
    if any(k in text for k in ("http error 403", "403 forbidden", "http error 412", "precondition failed")):
        return {"code": "access_denied", "message": "Nền tảng từ chối truy cập (HTTP 403/412). Với Bilibili/Douyin, hãy bấm “Đăng nhập…” trong app hoặc dùng file cookies.txt trong Cài đặt → Nâng cao."}
    if "http error 429" in text:
        return {"code": "rate_limited", "message": "Nền tảng giới hạn số yêu cầu (HTTP 429). Hãy thử lại sau."}
    if "timed out" in text or "timeout" in text:
        return {"code": "network_timeout", "message": "Kết nối nền tảng hết thời gian chờ. Kiểm tra mạng và thử lại."}
    if any(k in text for k in ("video unavailable", "private video", "this video is not available", "unsupported url", "does not exist")):
        return {"code": "unavailable_media", "message": "Video không tồn tại, đã bị ẩn/riêng tư hoặc dạng liên kết chưa được hỗ trợ."}
    return {"code": "download_failed", "message": "Không truy cập/tải được video. Kiểm tra quyền truy cập, URL, mạng hoặc cấu hình cookie trong Cài đặt → Nâng cao."}


def metadata(info):
    # Deliberately exclude signed CDN URLs, cookies, headers and arbitrary title paths.
    keys = ("id", "title", "duration", "extractor", "width", "height", "fps", "format_id",
            "vcodec", "acodec", "ext", "filesize", "filesize_approx", "tbr", "protocol")
    result = {k: info.get(k) for k in keys}
    result["formats"] = [{k: f.get(k) for k in keys if k not in ("title", "extractor")}
                         for f in info.get("formats", []) if not f.get("has_drm")]
    result["selected_formats"] = [{k: f.get(k) for k in keys}
                                  for f in info.get("requested_formats", [info])]
    return result


def detect_js_runtimes():
    for name in ("node", "deno"):
        if (binary := shutil.which(name)):
            return {name: {"path": binary}}
    return {}


def resolve_target_url(ydl, url):
    host = (urlsplit(url).hostname or "").lower()
    target = url
    if host in SHORT_URL_HOSTS:
        response = ydl.urlopen(url)
        try:
            final_url = getattr(response, "url", None) or url
        finally:
            response.close()
        target = final_url
    normalized = normalize_source_url(target)
    return validate_url(normalized, source=True)


def ytdlp_format_options(max_resolution=1080):
    if max_resolution and max_resolution > 0:
        return (
            f"bv*[height<={max_resolution}]+ba/bv*[width<={max_resolution}]+ba/"
            f"b[height<={max_resolution}]/b[width<={max_resolution}]/bv*+ba/b",
            ["proto:https", f"res:{max_resolution}"],
        )
    return "bv*+ba/b", ["proto:https"]


def execute(config):
    import yt_dlp
    install_network_guard()
    url = validate_url(normalize_source_url(config["url"]))
    limits = Limits(**config["limits"])
    destination = Path(config["workspace"])
    dl_cfg = validate_download_settings(config.get("download"), require_existing_file=True)
    last_event = 0

    def hook(event):
        nonlocal last_event
        size = event.get("downloaded_bytes", 0)
        if size > limits.max_bytes:
            raise StudioError("size_limit", "Luồng tải vượt giới hạn kích thước.")
        total_size = sum(p.stat().st_size for p in destination.glob("source.*") if p.is_file())
        if total_size > limits.max_bytes:
            raise StudioError("size_limit", "Tổng dữ liệu tải vượt giới hạn kích thước.")
        check_space(destination, limits)
        if time.monotonic() - last_event >= 0.2 or event.get("status") == "finished":
            total = event.get("total_bytes") or event.get("total_bytes_estimate")
            print(json.dumps({"stage": "download", "downloaded_bytes": size,
                              "total_bytes": total, "stream": event.get("info_dict", {}).get("format_id")}), flush=True)
            last_event = time.monotonic()

    def filter_media(info, *, incomplete=False):
        if info.get("is_live") or info.get("live_status") == "is_live":
            return "Livestream chưa được hỗ trợ."
        if info.get("has_drm"):
            return "Không xử lý DRM."
        if info.get("duration") and info["duration"] > limits.max_duration:
            return "Video vượt giới hạn thời lượng."
        return None

    fmt, fmt_sort = ytdlp_format_options(dl_cfg["max_resolution"])
    options = {
        "format": fmt, "format_sort": fmt_sort, "merge_output_format": "mkv", "noplaylist": True,
        "outtmpl": str(destination / "source.%(ext)s"),
        "quiet": True, "no_warnings": True, "logger": QuietLogger(),
        "progress_hooks": [hook], "match_filter": filter_media,
        "socket_timeout": 20, "retries": 2, "fragment_retries": 2,
        "extractor_retries": 2, "file_access_retries": 2,
        "retry_sleep_functions": {name: (lambda attempt: min(2 ** attempt, 8))
                                  for name in ("http", "fragment", "extractor")},
        "max_filesize": limits.max_bytes, "proxy": "", "cachedir": False,
        "hls_prefer_native": True, "external_downloader": {"default": "native"},
        "enable_file_urls": False, "remote_components": set(), "js_runtimes": detect_js_runtimes(),
        "postprocessor_args": {"Merger+ffmpeg_i": ["-protocol_whitelist", "file,pipe"]},
    }
    temp_cookie = None
    if dl_cfg["cookie_source"] in ("file", "app"):
        # Copy to a private temp file so yt-dlp's save_cookies() never overwrites the user's file.
        temp_cookie = destination / ".cookies.tmp"
        shutil.copyfile(dl_cfg["cookie_file"], temp_cookie)
        options["cookiefile"] = str(temp_cookie)
    elif dl_cfg["cookie_source"] != "none":
        options["cookiesfrombrowser"] = (dl_cfg["cookie_source"],)

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            restrict_handlers(ydl)
            target_url = resolve_target_url(ydl, url)
        from workers.douyin_browser import execute_douyin, is_douyin_url
        if is_douyin_url(target_url):
            try:
                import PySide6.QtWebEngineCore  # noqa: F401
            except ImportError:
                pass
            else:
                ws_root = Path(config["workspace_root"]) if config.get("workspace_root") else destination.parent.parent
                result = execute_douyin(target_url, destination, limits, config["action"], ws_root / "browser-profile", cookie_file=temp_cookie, max_resolution=dl_cfg["max_resolution"])
                atomic_json(destination / "download-result.json", result)
                return
        with yt_dlp.YoutubeDL(options) as ydl:
            restrict_handlers(ydl)
            info = ydl.extract_info(target_url, download=config["action"] == "download")
            if not info or info.get("_type") in ("playlist", "multi_video") or info.get("entries") is not None:
                raise StudioError("unavailable_media", "Video không khả dụng hoặc là playlist không được hỗ trợ.")
            reason = filter_media(info)
            if reason:
                raise StudioError("media_rejected", reason)
            result = metadata(info)
            if config["action"] == "download":
                candidates = [p for p in destination.glob("source.*")
                              if p.suffix not in (".part", ".ytdl", ".json", ".temp")
                              and ".f" not in p.name and p.is_file()]
                if len(candidates) != 1:
                    raise StudioError("download_incomplete", "Không tìm thấy file tải hoàn chỉnh duy nhất.")
                result["media_path"] = str(candidates[0].resolve())
            atomic_json(destination / "download-result.json", result)
    finally:
        if temp_cookie is not None:
            temp_cookie.unlink(missing_ok=True)


def main():
    config_path = Path(sys.argv[1])
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        execute(config)
        return 0
    except Exception as exc:
        atomic_json(config_path.parent / "download-error.json", safe_error(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
