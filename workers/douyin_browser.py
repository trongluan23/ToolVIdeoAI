"""Extract and download accessible Douyin video streams via the in-app QtWebEngine profile.

Runs only inside the isolated download worker subprocess so core/ stays Qt-free.
Never bypasses DRM or CAPTCHAs: if Douyin presents a verification challenge, reports
an actionable error asking the user to complete verification in the login window.
"""
import json
import os
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from core.media import check_space
from core.network import install_network_guard
from utils.common import StudioError
from utils.validation import validate_url

DOUYIN_HOSTS = {"douyin.com", "www.douyin.com", "m.douyin.com", "v.douyin.com", "iesdouyin.com", "www.iesdouyin.com"}
VIDEO_HOST_SUFFIXES = (
    "douyinvod.com", "zjcdn.com", "bytevcloudcdn.com", "toutiaovod.com",
    "snssdk.com", "amemv.com", "ixigua.com", "bytecdn.cn", "douyin.com",
)
IMAGE_OR_ASSET_RE = re.compile(r"\.(?:jpg|jpeg|png|webp|gif|heic|svg|ico|css|js|woff2?|ttf|json|vtt|srt)(?:[?#]|$)", re.I)
VIDEO_ID_RE = re.compile(r"/video/(\d+)")

_AWEME_HOOK_JS = r"""
(() => {
    if (window.__studioAwemeHooked) return;
    window.__studioAwemeHooked = true;
    window.__studioAwemeData = null;
    function inspect(url, text) {
        if (!url || !text || !url.includes('/aweme/v1/web/aweme/detail')) return;
        try {
            const parsed = JSON.parse(text);
            if (parsed && parsed.aweme_detail) window.__studioAwemeData = parsed.aweme_detail;
        } catch (_) {}
    }
    const origOpen = XMLHttpRequest.prototype.open;
    const origSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function(method, url) {
        this.__studioUrl = String(url || '');
        return origOpen.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function() {
        this.addEventListener('load', function() {
            try { inspect(this.__studioUrl || this.responseURL, this.responseText); } catch (_) {}
        });
        return origSend.apply(this, arguments);
    };
    const origFetch = window.fetch;
    if (origFetch) {
        window.fetch = function(input, init) {
            const u = typeof input === 'string' ? input : (input && input.url) || '';
            return origFetch.apply(this, arguments).then(resp => {
                if (u.includes('/aweme/v1/web/aweme/detail')) {
                    resp.clone().text().then(t => inspect(u, t)).catch(() => {});
                }
                return resp;
            });
        };
    }
})();
"""

_DOM_PROBE_JS = r"""
(() => {
    const out = {
        href: location.href || '',
        title: (document.title || '').trim(),
        video_srcs: [],
        source_srcs: [],
        resource_urls: [],
        width: 0,
        height: 0,
        duration: 0,
        captcha: false,
        aweme: null
    };
    const bodyText = (document.body && document.body.innerText) ? document.body.innerText : '';
    if (document.querySelector('#captcha_container, .captcha_verify_container, .secsdk-captcha-drag-wrapper')
        || /请完成下列验证|拖动滑块|安全验证/.test(bodyText)) {
        out.captcha = true;
    }
    for (const v of document.querySelectorAll('video')) {
        if (v.currentSrc) out.video_srcs.push(v.currentSrc);
        if (v.src) out.video_srcs.push(v.src);
        if (v.videoWidth > out.width) out.width = v.videoWidth;
        if (v.videoHeight > out.height) out.height = v.videoHeight;
        if (Number.isFinite(v.duration) && v.duration > out.duration) out.duration = v.duration;
        for (const s of v.querySelectorAll('source')) {
            if (s.src) out.source_srcs.push(s.src);
        }
    }
    try {
        for (const e of performance.getEntriesByType('resource')) {
            if (e && e.name) out.resource_urls.push(e.name);
        }
    } catch (_) {}
    const ad = window.__studioAwemeData;
    if (ad && ad.video) {
        out.aweme = {
            aweme_id: ad.aweme_id || '',
            desc: ad.desc || '',
            duration_ms: ad.video.duration || 0,
            width: ad.video.width || 0,
            height: ad.video.height || 0,
            play_addr: ad.video.play_addr || null,
            bit_rate: Array.isArray(ad.video.bit_rate) ? ad.video.bit_rate : []
        };
    }
    return JSON.stringify(out);
})()
"""


def is_douyin_url(url):
    return (urlsplit(url).hostname or "").lower() in DOUYIN_HOSTS


def _normalize_media_url(raw):
    text = (raw or "").strip()
    if text.startswith("//"):
        text = "https:" + text
    elif text.startswith("http://"):
        host = (urlsplit(text).hostname or "").lower()
        if any(host == s or host.endswith("." + s) for s in VIDEO_HOST_SUFFIXES):
            text = "https://" + text[7:]
    return text


def is_video_stream_url(url):
    cleaned = _normalize_media_url(url)
    if not cleaned.startswith("https://"):
        return False
    parts = urlsplit(cleaned)
    host = (parts.hostname or "").lower()
    if not host or IMAGE_OR_ASSET_RE.search(parts.path):
        return False
    if "douyinpic.com" in host or "byteimg.com" in host:
        return False
    if not any(host == s or host.endswith("." + s) for s in VIDEO_HOST_SUFFIXES):
        return False
    path_q = (parts.path + "?" + parts.query).lower()
    if any(k in path_q for k in ("mime_type=audio", "audio_only", ".m4a", ".mp3")):
        return False
    return any(k in path_q for k in ("/video/tos/", "mime_type=video", "/aweme/v1/play", ".mp4", "douyinvod.com", "video_id="))


def _url_priority(url):
    q = parse_qs(urlsplit(url).query)
    br = 0
    for key in ("br", "bt"):
        try:
            br = max(br, int(q.get(key, [0])[0]))
        except (TypeError, ValueError):
            pass
    score = 0
    low = url.lower()
    if "douyinvod.com" in low:
        score += 30
    if "mime_type=video_mp4" in low or "/video/tos/" in low:
        score += 20
    if "watermark=0" in low or "playwm" not in low:
        score += 10
    return (score, br)


def pick_best_video_urls(raw_urls):
    seen, valid = set(), []
    for raw in raw_urls:
        u = _normalize_media_url(raw)
        if u and u not in seen and is_video_stream_url(u):
            seen.add(u)
            valid.append(u)
    valid.sort(key=_url_priority, reverse=True)
    return valid


def _is_hevc_entry(item):
    gear = str(item.get("gear_name") or "").lower()
    return bool(item.get("is_h265")) or bool(item.get("is_bytevc1")) or "bvc" in gear or "h265" in gear or "hevc" in gear


def extract_aweme_candidates(aweme):
    """Extract sorted stream candidates from Douyin's aweme_detail.video payload.

    Prioritizes highest resolution first, then H.264 compatibility over HEVC/ByteVC1
    at the same resolution (for smooth native Windows playback & stream-copy), then bitrate.
    """
    if not isinstance(aweme, dict):
        return []
    entries = []
    for idx, item in enumerate(aweme.get("bit_rate") or []):
        if not isinstance(item, dict):
            continue
        pa = item.get("play_addr") or {}
        urls = pick_best_video_urls(pa.get("url_list") or [])
        if not urls:
            continue
        w = int(pa.get("width") or aweme.get("width") or 0) or None
        h = int(pa.get("height") or aweme.get("height") or 0) or None
        br = int(item.get("bit_rate") or 0)
        fps = item.get("FPS") or item.get("fps")
        hevc = _is_hevc_entry(item)
        gear = str(item.get("gear_name") or f"stream-{idx + 1}")
        size = int(pa.get("data_size") or 0) or None
        entries.append({
            "urls": urls, "width": w, "height": h, "fps": float(fps) if fps else None,
            "bit_rate": br, "gear_name": gear, "is_hevc": hevc, "data_size": size,
            "vcodec": "hevc" if hevc else "h264",
        })
    entries.sort(key=lambda e: ((e["width"] or 0) * (e["height"] or 0), 0 if e["is_hevc"] else 1, e["bit_rate"]), reverse=True)
    # Fallback to top-level play_addr if bit_rate list was empty or had no valid URLs.
    pa = aweme.get("play_addr") or {}
    fallback_urls = pick_best_video_urls(pa.get("url_list") or [])
    if fallback_urls:
        entries.append({
            "urls": fallback_urls,
            "width": int(pa.get("width") or aweme.get("width") or 0) or None,
            "height": int(pa.get("height") or aweme.get("height") or 0) or None,
            "fps": None, "bit_rate": 0, "gear_name": "play_addr", "is_hevc": False,
            "data_size": int(pa.get("data_size") or 0) or None, "vcodec": None,
        })
    return entries


def extract_urls_from_dom_payload(payload, intercepted=()):
    data = payload or {}
    aweme_urls = [u for entry in extract_aweme_candidates(data.get("aweme")) for u in entry["urls"]]
    fallback_raw = list(data.get("source_srcs") or []) + list(data.get("video_srcs") or []) + list(intercepted) + list(data.get("resource_urls") or [])
    fallback_urls = pick_best_video_urls(fallback_raw)
    seen, out = set(), []
    for u in aweme_urls + fallback_urls:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _desktop_ua(raw_ua):
    cleaned = re.sub(r"\s*QtWebEngine/\S+", "", raw_ua or "").strip()
    return cleaned or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def _copy_profile_storage(profile_root, temp_root):
    src_storage = Path(profile_root) / "storage"
    src_cache = Path(profile_root) / "cache"
    dst_storage = temp_root / "storage"
    dst_cache = temp_root / "cache"
    copied = False
    if src_storage.is_dir():
        try:
            shutil.copytree(src_storage, dst_storage, ignore=shutil.ignore_patterns("LOCK", "*.lock"))
            copied = True
        except OSError:
            dst_storage.mkdir(parents=True, exist_ok=True)
    else:
        dst_storage.mkdir(parents=True, exist_ok=True)
    if src_cache.is_dir():
        try:
            shutil.copytree(src_cache, dst_cache, ignore=shutil.ignore_patterns("LOCK", "*.lock"))
        except OSError:
            dst_cache.mkdir(parents=True, exist_ok=True)
    else:
        dst_cache.mkdir(parents=True, exist_ok=True)
    return dst_storage, dst_cache, copied


def capture_douyin_media(url, profile_root, *, cookie_file=None, timeout_sec=30):
    from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer, QUrl, Qt
    from PySide6.QtNetwork import QNetworkCookie
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineUrlRequestInterceptor
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(["douyin-worker"])
    temp_profile = Path(tempfile.mkdtemp(prefix="studio_douyin_prof_"))
    storage_dir, cache_dir, has_profile = _copy_profile_storage(profile_root, temp_profile)

    intercepted = []
    cookies_by_key = {}
    probe_state = {"payload": {}, "done": False, "candidates": [], "streams": []}

    class MediaInterceptor(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            req_url = info.requestUrl().toString()
            if is_video_stream_url(req_url):
                intercepted.append(req_url)

    profile = QWebEngineProfile("studio-login")
    profile.setPersistentStoragePath(str(storage_dir))
    profile.setCachePath(str(cache_dir))
    profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
    ua = _desktop_ua(profile.httpUserAgent())
    profile.setHttpUserAgent(ua)
    interceptor = MediaInterceptor(profile)
    profile.setUrlRequestInterceptor(interceptor)

    script = QWebEngineScript()
    script.setName("studio-aweme-hook")
    script.setSourceCode(_AWEME_HOOK_JS)
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    script.setRunsOnSubFrames(False)
    profile.scripts().insert(script)

    store = profile.cookieStore()
    def on_cookie(c):
        dom = c.domain()
        nm = bytes(c.name()).decode("utf-8", errors="ignore")
        val = bytes(c.value()).decode("utf-8", errors="ignore")
        if dom and nm:
            cookies_by_key[(dom.lower(), nm)] = val
    store.cookieAdded.connect(on_cookie)
    store.loadAllCookies()

    # Only seed cookies from an external cookies.txt when no in-app Chromium profile exists;
    # overwriting an existing Chromium profile's cookies strips HttpOnly/SameSite metadata.
    if not has_profile and cookie_file and Path(cookie_file).is_file():
        for line in Path(cookie_file).read_text(encoding="utf-8", errors="ignore").splitlines():
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) >= 7:
                nc = QNetworkCookie(parts[5].encode("utf-8"), parts[6].encode("utf-8"))
                nc.setDomain(parts[0])
                nc.setPath(parts[2] or "/")
                nc.setSecure(parts[3].upper() == "TRUE")
                store.setCookie(nc, QUrl("https://www.douyin.com/"))

    page = QWebEnginePage(profile)
    page.setAudioMuted(True)
    view = QWebEngineView()
    view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    view.resize(1280, 720)
    view.setPage(page)
    view.show()
    loop = QEventLoop()

    def finish():
        if not probe_state["done"]:
            probe_state["done"] = True
            loop.quit()

    def on_js_result(raw):
        if not raw or probe_state["done"]:
            return
        try:
            result = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            return
        if not isinstance(result, dict):
            return
        probe_state["payload"] = result
        streams = extract_aweme_candidates(result.get("aweme"))
        if streams:
            probe_state["streams"] = streams
            probe_state["candidates"] = extract_urls_from_dom_payload(result, intercepted)
            finish()
            return
        cands = extract_urls_from_dom_payload(result, intercepted)
        if cands:
            probe_state["candidates"] = cands
            if result.get("duration") or result.get("width") or len(cands) >= 2:
                finish()

    poll_timer = QTimer()
    poll_timer.setInterval(800)
    poll_timer.timeout.connect(lambda: page.runJavaScript(_DOM_PROBE_JS, on_js_result) if not probe_state["done"] else None)

    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.setInterval(int(timeout_sec * 1000))
    deadline.timeout.connect(finish)

    page.loadFinished.connect(lambda _ok: page.runJavaScript(_DOM_PROBE_JS, on_js_result) if not probe_state["done"] else None)
    poll_timer.start()
    deadline.start()
    page.setUrl(QUrl(url))
    loop.exec()

    poll_timer.stop()
    deadline.stop()
    try:
        store.cookieAdded.disconnect(on_cookie)
    except (TypeError, RuntimeError):
        pass
    profile.setUrlRequestInterceptor(None)
    view.close()
    view.deleteLater()
    page.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    profile.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    shutil.rmtree(temp_profile, ignore_errors=True)

    payload = probe_state["payload"] or {}
    aweme = payload.get("aweme") or {}
    streams = probe_state["streams"] or extract_aweme_candidates(aweme)
    candidates = probe_state["candidates"] or extract_urls_from_dom_payload(payload, intercepted)
    cookie_pairs = [f"{nm}={val}" for (dom, nm), val in cookies_by_key.items() if "douyin.com" in dom or "iesdouyin.com" in dom]
    final_href = payload.get("href") or url
    vid_match = VIDEO_ID_RE.search(final_href) or VIDEO_ID_RE.search(url)
    vid_id = str(aweme.get("aweme_id") or (vid_match.group(1) if vid_match else "douyin"))
    raw_title = str(aweme.get("desc") or "").strip() or re.sub(r"\s*-\s*抖音\s*$", "", str(payload.get("title") or "")).strip()
    duration = (float(aweme["duration_ms"]) / 1000.0) if aweme.get("duration_ms") else (float(payload.get("duration") or 0) or None)
    best = streams[0] if streams else {}
    return {
        "id": vid_id,
        "title": raw_title or vid_id,
        "duration": duration,
        "width": best.get("width") or (int(payload.get("width") or 0) or None),
        "height": best.get("height") or (int(payload.get("height") or 0) or None),
        "fps": best.get("fps"),
        "streams": streams,
        "candidates": candidates,
        "captcha": bool(payload.get("captcha")),
        "cookie_header": "; ".join(cookie_pairs),
        "user_agent": ua,
    }


class _GuardedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl, source=False, resolve=True)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_stream_guarded(stream_url, destination, headers, limits):
    install_network_guard()
    safe_url = validate_url(stream_url, source=False, resolve=True)
    req = urllib.request.Request(safe_url, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _GuardedRedirectHandler())
    tmp = destination / "source.mp4.part"
    target = destination / "source.mp4"
    tmp.unlink(missing_ok=True)
    last_event = 0.0
    done = 0
    try:
        with opener.open(req, timeout=25) as resp:
            final_url = getattr(resp, "url", safe_url) or safe_url
            validate_url(final_url, source=False, resolve=True)
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype or "application/json" in ctype:
                raise StudioError("download_failed", "Liên kết trả về trang HTML thay vì video.")
            total = None
            if (cl := resp.headers.get("Content-Length")) and cl.isdigit():
                total = int(cl)
                if total > limits.max_bytes:
                    raise StudioError("size_limit", "Luồng tải vượt giới hạn kích thước.")
            check_space(destination, limits, total or 0)
            with tmp.open("wb") as out:
                while chunk := resp.read(256 * 1024):
                    done += len(chunk)
                    if done > limits.max_bytes:
                        raise StudioError("size_limit", "Luồng tải vượt giới hạn kích thước.")
                    check_space(destination, limits)
                    out.write(chunk)
                    now = time.monotonic()
                    if now - last_event >= 0.2:
                        print(json.dumps({"stage": "download", "downloaded_bytes": done, "total_bytes": total, "stream": "douyin-web"}), flush=True)
                        last_event = now
                out.flush()
                os.fsync(out.fileno())
        if done < 4096:
            raise StudioError("download_incomplete", "Dữ liệu video Douyin quá nhỏ hoặc bị từ chối.")
        print(json.dumps({"stage": "download", "downloaded_bytes": done, "total_bytes": total or done, "stream": "douyin-web"}), flush=True)
        os.replace(tmp, target)
        return target, done
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _stream_metadata(stream, idx):
    return {
        "format_id": stream.get("gear_name") or f"web-{idx + 1}",
        "ext": "mp4",
        "width": stream.get("width"),
        "height": stream.get("height"),
        "fps": stream.get("fps"),
        "vcodec": stream.get("vcodec"),
        "acodec": "aac",
        "tbr": round(stream["bit_rate"] / 1000.0, 1) if stream.get("bit_rate") else None,
        "filesize": stream.get("data_size"),
        "protocol": "https",
    }


def execute_douyin(url, destination, limits, action, profile_root, cookie_file=None):
    captured = capture_douyin_media(url, profile_root, cookie_file=cookie_file, timeout_sec=min(60, max(25, limits.timeout)))
    streams = captured.get("streams") or []
    candidates = captured["candidates"]
    if not candidates:
        if captured["captcha"]:
            raise StudioError("douyin_captcha", "Douyin yêu cầu xác minh (captcha). Hãy bấm “Đăng nhập…”, mở 1 video Douyin và hoàn tất xác minh rồi bấm “Lưu phiên & dùng để tải”.")
        raise StudioError("cookies_required", "Không bắt được luồng video từ trang Douyin. Hãy bấm “Đăng nhập…” để mở lại Douyin, đăng nhập/xác minh rồi lưu phiên mới.")
    if captured["duration"] and captured["duration"] > limits.max_duration:
        raise StudioError("media_rejected", "Video vượt giới hạn thời lượng.")
    formats = [_stream_metadata(s, i) for i, s in enumerate(streams)] or [
        {"format_id": f"web-{i + 1}", "ext": "mp4", "width": captured["width"], "height": captured["height"], "protocol": "https"}
        for i in range(len(candidates))
    ]
    selected = formats[0]
    result = {
        "id": captured["id"],
        "title": captured["title"],
        "duration": captured["duration"],
        "extractor": "DouyinWeb",
        "width": selected.get("width"),
        "height": selected.get("height"),
        "fps": selected.get("fps"),
        "format_id": selected.get("format_id", "douyin-web"),
        "vcodec": selected.get("vcodec"),
        "acodec": selected.get("acodec"),
        "ext": "mp4",
        "filesize": selected.get("filesize"),
        "filesize_approx": None,
        "tbr": selected.get("tbr"),
        "protocol": "https",
        "formats": formats,
        "selected_formats": [selected],
    }
    if action == "download":
        headers = {"User-Agent": captured["user_agent"], "Referer": "https://www.douyin.com/"}
        if captured["cookie_header"]:
            headers["Cookie"] = captured["cookie_header"]
        # Pair each candidate URL with its stream metadata so selected_formats stays accurate.
        attempt_pairs = []
        seen_urls = set()
        for idx, st in enumerate(streams):
            meta = _stream_metadata(st, idx)
            for u in st["urls"]:
                if u not in seen_urls:
                    seen_urls.add(u)
                    attempt_pairs.append((u, meta))
        for u in candidates:
            if u not in seen_urls:
                seen_urls.add(u)
                attempt_pairs.append((u, {"format_id": "douyin-web", "ext": "mp4", "protocol": "https"}))
        last_err = None
        for stream_url, meta in attempt_pairs[:8]:
            try:
                media_path, size = download_stream_guarded(stream_url, destination, headers, limits)
                # Omit integer-rounded FPS from selected_formats so VFR smartphone videos
                # don't trip verify_quality; ffprobe still records exact avg_frame_rate.
                selected_meta = dict(meta, fps=None)
                result.update({
                    "format_id": meta.get("format_id", "douyin-web"),
                    "width": meta.get("width"),
                    "height": meta.get("height"),
                    "fps": meta.get("fps"),
                    "vcodec": meta.get("vcodec"),
                    "tbr": meta.get("tbr"),
                    "filesize": size,
                    "selected_formats": [selected_meta],
                    "media_path": str(media_path.resolve()),
                })
                return result
            except StudioError as exc:
                if exc.code in ("size_limit", "disk_full", "unsafe_address", "unsafe_protocol"):
                    raise
                last_err = exc
            except (urllib.error.URLError, OSError) as exc:
                last_err = exc
        if isinstance(last_err, StudioError):
            raise last_err
        raise StudioError("download_failed", "Không tải được luồng video Douyin. Hãy mở “Đăng nhập…” để làm mới phiên Douyin rồi thử lại.")
    return result
