"""Extract and download accessible Douyin video streams via the in-app QtWebEngine profile.

Runs only inside the isolated download worker subprocess so core/ stays Qt-free.
Never bypasses DRM or CAPTCHAs.
"""
import json, os, re, shutil, tempfile, time, urllib.error, urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from core.media import check_space
from core.network import install_network_guard
from utils.common import StudioError
from utils.validation import validate_url

DOUYIN_HOSTS = {"douyin.com", "www.douyin.com", "m.douyin.com", "v.douyin.com", "iesdouyin.com", "www.iesdouyin.com"}
VIDEO_HOST_SUFFIXES = ("douyinvod.com", "zjcdn.com", "bytevcloudcdn.com", "toutiaovod.com", "snssdk.com", "amemv.com", "ixigua.com", "bytecdn.cn", "douyin.com")
IMAGE_OR_ASSET_RE = re.compile(r"\.(?:jpg|jpeg|png|webp|gif|heic|svg|ico|css|js|woff2?|ttf|json|vtt|srt)(?:[?#]|$)", re.I)
VIDEO_ID_RE = re.compile(r"/video/(\d+)")

_AWEME_HOOK_JS = r"""(() => {
  if (window.__studioAwemeHooked) return; window.__studioAwemeHooked = true; window.__studioAwemeData = null;
  const inspect = (u, t) => { if (!u || !t || !u.includes('/aweme/v1/web/aweme/detail')) return; try { const j = JSON.parse(t); if (j && j.aweme_detail) window.__studioAwemeData = j.aweme_detail; } catch (_) {} };
  const oOpen = XMLHttpRequest.prototype.open, oSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function(m, u) { this.__su = String(u || ''); return oOpen.apply(this, arguments); };
  XMLHttpRequest.prototype.send = function() { this.addEventListener('load', function() { try { inspect(this.__su || this.responseURL, this.responseText); } catch (_) {} }); return oSend.apply(this, arguments); };
  const oFetch = window.fetch;
  if (oFetch) window.fetch = function(inp) { const u = typeof inp === 'string' ? inp : (inp && inp.url) || ''; return oFetch.apply(this, arguments).then(r => { if (u.includes('/aweme/v1/web/aweme/detail')) r.clone().text().then(t => inspect(u, t)).catch(() => {}); return r; }); };
})();"""

_DOM_PROBE_JS = r"""(() => {
  const out = {href: location.href || '', title: (document.title || '').trim(), video_srcs: [], source_srcs: [], resource_urls: [], width: 0, height: 0, duration: 0, captcha: false, aweme: null};
  const body = (document.body && document.body.innerText) || '';
  if (document.querySelector('#captcha_container, .captcha_verify_container, .secsdk-captcha-drag-wrapper') || /请完成下列验证|拖动滑块|安全验证/.test(body)) out.captcha = true;
  for (const v of document.querySelectorAll('video')) {
    if (v.currentSrc) out.video_srcs.push(v.currentSrc); if (v.src) out.video_srcs.push(v.src);
    out.width = Math.max(out.width, v.videoWidth || 0); out.height = Math.max(out.height, v.videoHeight || 0);
    if (Number.isFinite(v.duration)) out.duration = Math.max(out.duration, v.duration);
    for (const s of v.querySelectorAll('source')) if (s.src) out.source_srcs.push(s.src);
  }
  try { for (const e of performance.getEntriesByType('resource')) if (e && e.name) out.resource_urls.push(e.name); } catch (_) {}
  const ad = window.__studioAwemeData;
  if (ad && ad.video) out.aweme = {aweme_id: ad.aweme_id || '', desc: ad.desc || '', duration_ms: ad.video.duration || 0, width: ad.video.width || 0, height: ad.video.height || 0, play_addr: ad.video.play_addr || null, bit_rate: Array.isArray(ad.video.bit_rate) ? ad.video.bit_rate : []};
  return JSON.stringify(out);
})()"""


def is_douyin_url(url): return (urlsplit(url).hostname or "").lower() in DOUYIN_HOSTS


def _normalize_media_url(raw):
    t = (raw or "").strip()
    if t.startswith("//"): return "https:" + t
    if t.startswith("http://") and any((h := (urlsplit(t).hostname or "").lower()) == s or h.endswith("." + s) for s in VIDEO_HOST_SUFFIXES):
        return "https://" + t[7:]
    return t


def is_video_stream_url(url):
    u = _normalize_media_url(url)
    if not u.startswith("https://"): return False
    p = urlsplit(u); host = (p.hostname or "").lower()
    if not host or IMAGE_OR_ASSET_RE.search(p.path) or "douyinpic.com" in host or "byteimg.com" in host: return False
    if not any(host == s or host.endswith("." + s) for s in VIDEO_HOST_SUFFIXES): return False
    pq = (p.path + "?" + p.query).lower()
    if any(k in pq for k in ("mime_type=audio", "audio_only", ".m4a", ".mp3")): return False
    return any(k in pq for k in ("/video/tos/", "mime_type=video", "/aweme/v1/play", ".mp4", "douyinvod.com", "video_id="))


def _url_priority(url):
    q, br = parse_qs(urlsplit(url).query), 0
    for k in ("br", "bt"):
        try: br = max(br, int(q.get(k, [0])[0]))
        except (TypeError, ValueError): pass
    low = url.lower()
    score = (30 if "douyinvod.com" in low else 0) + (20 if ("mime_type=video_mp4" in low or "/video/tos/" in low) else 0) + (10 if ("watermark=0" in low or "playwm" not in low) else 0)
    return (score, br)


def pick_best_video_urls(raw_urls):
    valid = list(dict.fromkeys(u for raw in raw_urls if (u := _normalize_media_url(raw)) and is_video_stream_url(u)))
    return sorted(valid, key=_url_priority, reverse=True)


def _is_hevc_entry(item):
    gear = str(item.get("gear_name") or "").lower()
    return bool(item.get("is_h265") or item.get("is_bytevc1") or any(k in gear for k in ("bvc", "h265", "hevc")))


def _short_side(entry):
    w, h = entry.get("width") or 0, entry.get("height") or 0
    return min(w, h) if (w and h) else (w or h or 0)


def extract_aweme_candidates(aweme, max_resolution=1080):
    if not isinstance(aweme, dict): return []
    entries = []
    for idx, item in enumerate(aweme.get("bit_rate") or []):
        if not isinstance(item, dict): continue
        pa = item.get("play_addr") or {}
        if not (urls := pick_best_video_urls(pa.get("url_list") or [])): continue
        hevc, fps = _is_hevc_entry(item), item.get("FPS") or item.get("fps")
        entries.append({
            "urls": urls, "width": int(pa.get("width") or aweme.get("width") or 0) or None,
            "height": int(pa.get("height") or aweme.get("height") or 0) or None,
            "fps": float(fps) if fps else None, "bit_rate": int(item.get("bit_rate") or 0),
            "gear_name": str(item.get("gear_name") or f"stream-{idx + 1}"), "is_hevc": hevc,
            "data_size": int(pa.get("data_size") or 0) or None, "vcodec": "hevc" if hevc else "h264",
        })
    rank_desc = lambda e: ((e["width"] or 0) * (e["height"] or 0), 0 if e["is_hevc"] else 1, e["bit_rate"])
    if max_resolution and max_resolution > 0:
        within = [e for e in entries if 0 < _short_side(e) <= max_resolution]
        above = [e for e in entries if _short_side(e) > max_resolution]
        unknown = [e for e in entries if _short_side(e) == 0]
        within.sort(key=rank_desc, reverse=True)
        above.sort(key=lambda e: ((e["width"] or 0) * (e["height"] or 0), 1 if e["is_hevc"] else 0, -e["bit_rate"]))
        unknown.sort(key=rank_desc, reverse=True)
        entries = within + unknown + above
    else:
        entries.sort(key=rank_desc, reverse=True)
    pa = aweme.get("play_addr") or {}
    if (fb := pick_best_video_urls(pa.get("url_list") or [])):
        entries.append({"urls": fb, "width": int(pa.get("width") or aweme.get("width") or 0) or None,
                        "height": int(pa.get("height") or aweme.get("height") or 0) or None, "fps": None,
                        "bit_rate": 0, "gear_name": "play_addr", "is_hevc": False, "data_size": int(pa.get("data_size") or 0) or None, "vcodec": None})
    return entries


def extract_urls_from_dom_payload(payload, intercepted=(), max_resolution=1080):
    d = payload or {}
    aweme_urls = [u for e in extract_aweme_candidates(d.get("aweme"), max_resolution=max_resolution) for u in e["urls"]]
    fb = pick_best_video_urls(list(d.get("source_srcs") or []) + list(d.get("video_srcs") or []) + list(intercepted) + list(d.get("resource_urls") or []))
    return list(dict.fromkeys(aweme_urls + fb))


def _desktop_ua(raw_ua):
    return re.sub(r"\s*QtWebEngine/\S+", "", raw_ua or "").strip() or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def _copy_profile_storage(profile_root, temp_root):
    copied = False
    for sub in ("storage", "cache"):
        src, dst = Path(profile_root) / sub, temp_root / sub
        if src.is_dir():
            try:
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns("LOCK", "*.lock"))
                if sub == "storage": copied = True
                continue
            except OSError: pass
        dst.mkdir(parents=True, exist_ok=True)
    return temp_root / "storage", temp_root / "cache", copied


def capture_douyin_media(url, profile_root, *, cookie_file=None, timeout_sec=30, max_resolution=1080):
    from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer, QUrl, Qt
    from PySide6.QtNetwork import QNetworkCookie
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineUrlRequestInterceptor
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(["douyin-worker"])
    temp_profile = Path(tempfile.mkdtemp(prefix="studio_douyin_prof_"))
    storage_dir, cache_dir, has_profile = _copy_profile_storage(profile_root, temp_profile)
    intercepted, cookies_by_key, state = [], {}, {"payload": {}, "done": False, "candidates": [], "streams": []}

    class MediaInterceptor(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            if is_video_stream_url(u := info.requestUrl().toString()): intercepted.append(u)

    profile = QWebEngineProfile("studio-login")
    profile.setPersistentStoragePath(str(storage_dir)); profile.setCachePath(str(cache_dir))
    profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
    ua = _desktop_ua(profile.httpUserAgent()); profile.setHttpUserAgent(ua)
    interceptor = MediaInterceptor(profile); profile.setUrlRequestInterceptor(interceptor)

    script = QWebEngineScript()
    script.setName("studio-aweme-hook"); script.setSourceCode(_AWEME_HOOK_JS)
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld); script.setRunsOnSubFrames(False)
    profile.scripts().insert(script)

    store = profile.cookieStore()
    def on_cookie(c):
        if (dom := c.domain()) and (nm := bytes(c.name()).decode("utf-8", errors="ignore")):
            cookies_by_key[(dom.lower(), nm)] = bytes(c.value()).decode("utf-8", errors="ignore")
    store.cookieAdded.connect(on_cookie); store.loadAllCookies()

    if not has_profile and cookie_file and Path(cookie_file).is_file():
        for line in Path(cookie_file).read_text(encoding="utf-8", errors="ignore").splitlines():
            if line and not line.startswith("#") and len(p := line.split("\t")) >= 7:
                nc = QNetworkCookie(p[5].encode("utf-8"), p[6].encode("utf-8"))
                nc.setDomain(p[0]); nc.setPath(p[2] or "/"); nc.setSecure(p[3].upper() == "TRUE")
                store.setCookie(nc, QUrl("https://www.douyin.com/"))

    page = QWebEnginePage(profile); page.setAudioMuted(True)
    view = QWebEngineView(); view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    view.resize(1280, 720); view.setPage(page); view.show()
    loop = QEventLoop()

    def finish():
        if not state["done"]: state["done"] = True; loop.quit()

    def on_js(raw):
        if not raw or state["done"]: return
        try: res = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError: return
        if not isinstance(res, dict): return
        state["payload"] = res
        if (streams := extract_aweme_candidates(res.get("aweme"), max_resolution=max_resolution)):
            state["streams"], state["candidates"] = streams, extract_urls_from_dom_payload(res, intercepted, max_resolution=max_resolution); return finish()
        if (cands := extract_urls_from_dom_payload(res, intercepted, max_resolution=max_resolution)):
            state["candidates"] = cands
            if res.get("duration") or res.get("width") or len(cands) >= 2: finish()

    poll, deadline = QTimer(), QTimer()
    poll.setInterval(800); poll.timeout.connect(lambda: page.runJavaScript(_DOM_PROBE_JS, on_js) if not state["done"] else None)
    deadline.setSingleShot(True); deadline.setInterval(int(timeout_sec * 1000)); deadline.timeout.connect(finish)
    page.loadFinished.connect(lambda _: page.runJavaScript(_DOM_PROBE_JS, on_js) if not state["done"] else None)
    poll.start(); deadline.start(); page.setUrl(QUrl(url)); loop.exec()

    poll.stop(); deadline.stop()
    try: store.cookieAdded.disconnect(on_cookie)
    except (TypeError, RuntimeError): pass
    profile.setUrlRequestInterceptor(None); view.close(); view.deleteLater(); page.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    profile.deleteLater(); QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete); app.processEvents()
    shutil.rmtree(temp_profile, ignore_errors=True)

    payload = state["payload"] or {}; aweme = payload.get("aweme") or {}
    streams = state["streams"] or extract_aweme_candidates(aweme, max_resolution=max_resolution)
    candidates = state["candidates"] or extract_urls_from_dom_payload(payload, intercepted, max_resolution=max_resolution)
    vid_m = VIDEO_ID_RE.search(payload.get("href") or url) or VIDEO_ID_RE.search(url)
    vid_id = str(aweme.get("aweme_id") or (vid_m.group(1) if vid_m else "douyin"))
    title = str(aweme.get("desc") or "").strip() or re.sub(r"\s*-\s*抖音\s*$", "", str(payload.get("title") or "")).strip() or vid_id
    best = streams[0] if streams else {}
    return {
        "id": vid_id, "title": title, "duration": (float(aweme["duration_ms"]) / 1000.0) if aweme.get("duration_ms") else (float(payload.get("duration") or 0) or None),
        "width": best.get("width") or (int(payload.get("width") or 0) or None), "height": best.get("height") or (int(payload.get("height") or 0) or None),
        "fps": best.get("fps"), "streams": streams, "candidates": candidates, "captcha": bool(payload.get("captcha")),
        "cookie_header": "; ".join(f"{nm}={val}" for (dom, nm), val in cookies_by_key.items() if "douyin.com" in dom or "iesdouyin.com" in dom), "user_agent": ua,
    }


class _GuardedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl, source=False, resolve=True)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_stream_guarded(stream_url, destination, headers, limits):
    install_network_guard()
    safe_url = validate_url(stream_url, source=False, resolve=True)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _GuardedRedirectHandler())
    tmp, target = destination / "source.mp4.part", destination / "source.mp4"
    tmp.unlink(missing_ok=True); last_event = done = 0
    try:
        with opener.open(urllib.request.Request(safe_url, headers=headers), timeout=25) as resp:
            validate_url(getattr(resp, "url", safe_url) or safe_url, source=False, resolve=True)
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype or "application/json" in ctype:
                raise StudioError("download_failed", "Liên kết trả về trang HTML thay vì video.")
            total = int(cl) if (cl := resp.headers.get("Content-Length")) and cl.isdigit() else None
            if total and total > limits.max_bytes: raise StudioError("size_limit", "Luồng tải vượt giới hạn kích thước.")
            check_space(destination, limits, total or 0)
            with tmp.open("wb") as out:
                while chunk := resp.read(256 * 1024):
                    done += len(chunk)
                    if done > limits.max_bytes: raise StudioError("size_limit", "Luồng tải vượt giới hạn kích thước.")
                    check_space(destination, limits); out.write(chunk)
                    if (now_t := time.monotonic()) - last_event >= 0.2:
                        print(json.dumps({"stage": "download", "downloaded_bytes": done, "total_bytes": total, "stream": "douyin-web"}), flush=True)
                        last_event = now_t
                out.flush(); os.fsync(out.fileno())
        if done < 4096: raise StudioError("download_incomplete", "Dữ liệu video Douyin quá nhỏ hoặc bị từ chối.")
        print(json.dumps({"stage": "download", "downloaded_bytes": done, "total_bytes": total or done, "stream": "douyin-web"}), flush=True)
        os.replace(tmp, target)
        return target, done
    except Exception:
        tmp.unlink(missing_ok=True); raise


def _stream_metadata(st, idx):
    return {"format_id": st.get("gear_name") or f"web-{idx + 1}", "ext": "mp4", "width": st.get("width"), "height": st.get("height"),
            "fps": st.get("fps"), "vcodec": st.get("vcodec"), "acodec": "aac", "tbr": round(st["bit_rate"] / 1000.0, 1) if st.get("bit_rate") else None,
            "filesize": st.get("data_size"), "protocol": "https"}


def execute_douyin(url, destination, limits, action, profile_root, cookie_file=None, max_resolution=1080):
    cap = capture_douyin_media(url, profile_root, cookie_file=cookie_file, timeout_sec=min(60, max(25, limits.timeout)), max_resolution=max_resolution)
    streams, candidates = cap.get("streams") or [], cap["candidates"]
    if not candidates:
        if cap["captcha"]:
            raise StudioError("douyin_captcha", "Douyin yêu cầu xác minh (captcha). Hãy bấm “Đăng nhập…”, mở 1 video Douyin và hoàn tất xác minh rồi bấm “Lưu phiên & dùng để tải”.")
        raise StudioError("cookies_required", "Không bắt được luồng video từ trang Douyin. Hãy bấm “Đăng nhập…” để mở lại Douyin, đăng nhập/xác minh rồi lưu phiên mới.")
    if cap["duration"] and cap["duration"] > limits.max_duration:
        raise StudioError("media_rejected", "Video vượt giới hạn thời lượng.")
    formats = [_stream_metadata(s, i) for i, s in enumerate(streams)] or [
        {"format_id": f"web-{i + 1}", "ext": "mp4", "width": cap["width"], "height": cap["height"], "protocol": "https"} for i in range(len(candidates))
    ]
    sel = formats[0]
    result = {
        "id": cap["id"], "title": cap["title"], "duration": cap["duration"], "extractor": "DouyinWeb",
        "width": sel.get("width"), "height": sel.get("height"), "fps": sel.get("fps"),
        "format_id": sel.get("format_id", "douyin-web"), "vcodec": sel.get("vcodec"), "acodec": sel.get("acodec"),
        "ext": "mp4", "filesize": sel.get("filesize"), "filesize_approx": None, "tbr": sel.get("tbr"),
        "protocol": "https", "formats": formats, "selected_formats": [sel],
    }
    if action != "download": return result
    headers = {"User-Agent": cap["user_agent"], "Referer": "https://www.douyin.com/", **({"Cookie": cap["cookie_header"]} if cap["cookie_header"] else {})}
    pairs, seen = [], set()
    for i, st in enumerate(streams):
        meta = _stream_metadata(st, i)
        for u in st["urls"]:
            if u not in seen: seen.add(u); pairs.append((u, meta))
    for u in candidates:
        if u not in seen: seen.add(u); pairs.append((u, {"format_id": "douyin-web", "ext": "mp4", "protocol": "https"}))
    last_err = None
    for stream_url, meta in pairs[:8]:
        try:
            media_path, size = download_stream_guarded(stream_url, destination, headers, limits)
            result.update({"format_id": meta.get("format_id", "douyin-web"), "width": meta.get("width"), "height": meta.get("height"),
                           "fps": meta.get("fps"), "vcodec": meta.get("vcodec"), "tbr": meta.get("tbr"), "filesize": size,
                           "selected_formats": [dict(meta, fps=None)], "media_path": str(media_path.resolve())})
            return result
        except StudioError as exc:
            if exc.code in ("size_limit", "disk_full", "unsafe_address", "unsafe_protocol"): raise
            last_err = exc
        except (urllib.error.URLError, OSError) as exc:
            last_err = exc
    if isinstance(last_err, StudioError): raise last_err
    raise StudioError("download_failed", "Không tải được luồng video Douyin. Hãy mở “Đăng nhập…” để làm mới phiên Douyin rồi thử lại.")
