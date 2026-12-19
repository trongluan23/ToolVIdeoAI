import json
from pathlib import Path

import pytest

from core.downloader import download
from core.network import restrict_handlers
from utils.common import CancellationToken, StudioError
from utils.config import Limits
from workers.download import execute, metadata
from workers.download import safe_error


def test_pinned_network_backend():
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True}) as ydl:
        restrict_handlers(ydl)
        assert list(ydl._request_director.handlers) == ["Urllib"]


def test_metadata_redacts_urls():
    info = {"title": "sample", "url": "https://signed-secret/", "http_headers": {"Cookie": "secret"},
            "formats": [{"format_id": "1", "url": "secret"}]}
    assert "secret" not in json.dumps(metadata(info))


def test_adapter_failure_message(tmp_path, monkeypatch):
    from core import downloader
    def fail(*a, **kw):
        (tmp_path / "download-error.json").write_text(json.dumps({"code": "unavailable_media", "message": "Unavailable"}))
        raise StudioError("process_failed", "failed")
    monkeypatch.setattr(downloader, "run_process", fail)
    with pytest.raises(StudioError) as error:
        download("https://youtu.be/test", tmp_path, Limits(), CancellationToken())
    assert error.value.code == "unavailable_media"


def test_real_ydl_format_selection():
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "format": "bv*+ba/b"}) as ydl:
        result = ydl.process_ie_result({"id": "sample", "title": "Sample", "duration": 1,
            "formats": [
                {"format_id": "low", "url": "https://example.com/low.mp4", "ext": "mp4", "width": 160, "height": 90, "vcodec": "avc1", "acodec": "aac"},
                {"format_id": "high", "url": "https://example.com/high.mp4", "ext": "mp4", "width": 1920, "height": 1080, "vcodec": "avc1", "acodec": "none"},
                {"format_id": "audio", "url": "https://example.com/audio.m4a", "ext": "m4a", "vcodec": "none", "acodec": "aac"},
            ]}, download=False)
    assert {f["format_id"] for f in result["requested_formats"]} == {"high", "audio"}


@pytest.mark.parametrize("message,code", [
    ("ERROR: [Douyin] 7692401737549876530: Fresh cookies (not necessarily logged in) are needed", "cookies_required"),
    ("ERROR: Sign in to confirm you're not a bot", "cookies_required"),
    ("ERROR: Could not copy Chrome cookie database", "cookie_browser_locked"),
    ("HTTP Error 403: Forbidden", "access_denied"),
    ("HTTP Error 412: Precondition Failed", "access_denied"),
    ("HTTP Error 429: Too Many Requests", "rate_limited"),
    ("The read operation timed out", "network_timeout"),
    ("ERROR: Video unavailable", "unavailable_media"),
    ("unknown failure", "download_failed"),
])
def test_safe_error(message, code):
    result = safe_error(Exception(message + " https://signed.example/?token=SECRET Cookie: SECRET"))
    assert result["code"] == code
    assert "SECRET" not in json.dumps(result)
    assert "signed.example" not in json.dumps(result)


def test_worker_serializes_cookie_error(tmp_path, monkeypatch):
    import workers.download as worker
    from yt_dlp.utils import DownloadError
    request = tmp_path / "download-request.json"
    request.write_text("{}")
    monkeypatch.setattr(worker.sys, "argv", ["workers.download", str(request)])
    def fail(config):
        raise DownloadError("Fresh cookies (not necessarily logged in) are needed")
    monkeypatch.setattr(worker, "execute", fail)
    assert worker.main() == 1
    error = json.loads((tmp_path / "download-error.json").read_text(encoding="utf-8"))
    assert error["code"] == "cookies_required"


def test_resolve_short_links_and_block_unapproved_redirect(monkeypatch):
    from workers.download import resolve_target_url
    import socket
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))])

    class FakeResp:
        def __init__(self, final_url):
            self.url = final_url
            self.closed = False
        def close(self):
            self.closed = True

    class FakeYdl:
        def __init__(self, target):
            self.target = target
        def urlopen(self, url):
            return FakeResp(self.target)

    assert resolve_target_url(FakeYdl("https://www.iesdouyin.com/share/video/7692401737549876530/?x=1"), "https://v.douyin.com/abc/") == "https://www.douyin.com/video/7692401737549876530"
    assert resolve_target_url(FakeYdl("https://m.bilibili.com/video/BV1xx411c7mD?p=3"), "https://b23.tv/xyz") == "https://www.bilibili.com/video/BV1xx411c7mD?p=3"
    with pytest.raises(StudioError) as err:
        resolve_target_url(FakeYdl("https://evil.example/video/1"), "https://v.douyin.com/bad/")
    assert err.value.code == "invalid_url"


def test_download_cookie_settings_validation_and_persistence(tmp_path):
    from storage.download_settings import load_download_settings, save_download_settings, validate_download_settings
    from storage.workspace import Workspace
    ws = Workspace(tmp_path / "studio")
    assert load_download_settings(ws) == {"cookie_source": "none", "cookie_file": "", "max_resolution": 1080}
    with pytest.raises(StudioError) as err:
        save_download_settings(ws, {"cookie_source": "file", "cookie_file": str(tmp_path / "missing.txt")})
    assert err.value.code == "cookie_file_missing"
    cookie = tmp_path / "cookies.txt"
    cookie.write_text("# Netscape HTTP Cookie File\n.douyin.com\tTRUE\t/\tTRUE\t0\ts_v_web_id\tSECRET_COOKIE\n", encoding="utf-8")
    saved = save_download_settings(ws, {"cookie_source": "file", "cookie_file": str(cookie)})
    assert saved["cookie_source"] == "file" and Path(saved["cookie_file"]) == cookie.resolve()
    raw = (ws.root / "download-settings.json").read_text(encoding="utf-8")
    assert "SECRET_COOKIE" not in raw
    assert load_download_settings(ws) == saved
    assert validate_download_settings({"cookie_source": "firefox", "cookie_file": ""})["cookie_source"] == "firefox"


def test_app_session_cookies_filter_domains_and_load_in_ytdlp(tmp_path):
    from yt_dlp.cookies import YoutubeDLCookieJar
    from storage.download_settings import (
        app_cookie_summary, clear_app_cookies, resolve_download_settings, save_app_cookies,
    )
    from storage.workspace import Workspace
    ws = Workspace(tmp_path / "studio")
    with pytest.raises(StudioError) as err:
        resolve_download_settings(ws, {"cookie_source": "app"})
    assert err.value.code == "app_cookies_missing"
    records = [
        (".douyin.com", "/", True, 0, "s_v_web_id", "verify_123"),
        (".bilibili.com", "/", True, 1893456000, "SESSDATA", "bili_token\tclean"),
        (".evil.example", "/", True, 1893456000, "stolen", "nope"),
    ]
    path, summary = save_app_cookies(ws, records)
    assert summary["total"] == 2 and summary["douyin"] == 1 and summary["bilibili"] == 1
    assert summary["douyin_ready"] and summary["bilibili_login"]
    text = path.read_text(encoding="utf-8")
    assert "evil.example" not in text
    jar = YoutubeDLCookieJar(str(path))
    jar.load(ignore_discard=True, ignore_expires=True)
    loaded = {(c.domain, c.name) for c in jar}
    assert (".douyin.com", "s_v_web_id") in loaded and (".bilibili.com", "SESSDATA") in loaded
    resolved = resolve_download_settings(ws, {"cookie_source": "app"})
    assert Path(resolved["cookie_file"]) == path.resolve()
    assert app_cookie_summary(ws)["exists"] is True
    clear_app_cookies(ws)
    assert app_cookie_summary(ws)["exists"] is False


def test_douyin_browser_stream_selection_and_redaction(tmp_path, monkeypatch):
    from workers import douyin_browser as db
    assert db.is_douyin_url("https://www.douyin.com/video/123")
    assert db.is_douyin_url("https://v.douyin.com/abc/")
    assert not db.is_douyin_url("https://www.bilibili.com/video/BV1xx411c7mD")

    payload = {
        "title": "Test Clip - 抖音",
        "video_srcs": ["blob:https://www.douyin.com/fake-blob"],
        "source_srcs": [
            "//v26-web.douyinvod.com/video/tos/cn/low/?mime_type=video_mp4&br=500",
            "https://v3-web.douyinvod.com/video/tos/cn/high/?mime_type=video_mp4&br=2500",
        ],
        "resource_urls": [
            "https://p3-pc-sign.douyinpic.com/cover.jpeg",
            "https://v26-web.douyinvod.com/audio/?mime_type=audio_mp4",
        ],
    }
    urls = db.extract_urls_from_dom_payload(payload)
    assert len(urls) == 2
    assert urls[0].startswith("https://v3-web.douyinvod.com/") and "br=2500" in urls[0]
    assert urls[1].startswith("https://v26-web.douyinvod.com/")

    # CAPTCHA page reports explicit douyin_captcha error, never bypasses
    monkeypatch.setattr(db, "capture_douyin_media", lambda *a, **kw: {
        "id": "123", "title": "t", "duration": None, "width": None, "height": None,
        "candidates": [], "captcha": True, "cookie_header": "SECRET", "user_agent": "UA",
    })
    with pytest.raises(StudioError) as err:
        db.execute_douyin("https://www.douyin.com/video/123", tmp_path, Limits(), "download", tmp_path / "prof")
    assert err.value.code == "douyin_captcha"

    # Analyze result never leaks signed CDN URLs or cookies
    monkeypatch.setattr(db, "capture_douyin_media", lambda *a, **kw: {
        "id": "123", "title": "Test", "duration": 12.5, "width": 1080, "height": 1920,
        "candidates": ["https://v3-web.douyinvod.com/video/tos/a/?token=SECRET_TOKEN"],
        "captcha": False, "cookie_header": "sessionid=SECRET_COOKIE", "user_agent": "UA",
    })
    res = db.execute_douyin("https://www.douyin.com/video/123", tmp_path, Limits(), "analyze", tmp_path / "prof")
    dumped = json.dumps(res)
    assert "SECRET_TOKEN" not in dumped and "SECRET_COOKIE" not in dumped
    assert res["width"] == 1080 and res["height"] == 1920 and res["extractor"] == "DouyinWeb"

    # aweme_detail stream ranking: highest resolution first, then H.264 over HEVC at same res, then bitrate
    aweme = {
        "bit_rate": [
            {"gear_name": "comet_bvc1_720", "bit_rate": 600000, "is_h265": 1, "FPS": 30,
             "play_addr": {"width": 1280, "height": 720, "url_list": ["https://v3-web.douyinvod.com/video/tos/hevc720/?mime_type=video_mp4"]}},
            {"gear_name": "normal_720_0", "bit_rate": 580000, "is_h265": 0, "FPS": 30,
             "play_addr": {"width": 1280, "height": 720, "url_list": ["https://v3-web.douyinvod.com/video/tos/h264720/?mime_type=video_mp4"]}},
            {"gear_name": "normal_1080_0", "bit_rate": 1500000, "is_h265": 0, "FPS": 30,
             "play_addr": {"width": 1920, "height": 1080, "url_list": ["https://v3-web.douyinvod.com/video/tos/h2641080/?mime_type=video_mp4"]}},
        ]
    }
    ranked = db.extract_aweme_candidates(aweme)
    assert [r["gear_name"] for r in ranked] == ["normal_1080_0", "normal_720_0", "comet_bvc1_720"]
    assert ranked[0]["vcodec"] == "h264" and ranked[2]["vcodec"] == "hevc"


def test_download_max_resolution_caps_douyin_and_ytdlp_to_1080p():
    from storage.download_settings import validate_download_settings
    from workers import douyin_browser as db
    from workers.download import ytdlp_format_options

    with pytest.raises(StudioError) as err:
        validate_download_settings({"cookie_source": "none", "max_resolution": 999})
    assert err.value.code == "invalid_max_resolution"
    assert validate_download_settings({"cookie_source": "none"})["max_resolution"] == 1080
    assert validate_download_settings({"cookie_source": "none", "max_resolution": 0})["max_resolution"] == 0

    # Landscape 4K + 2K + 1080p + 720p: default 1080p cap picks 1080p H.264 first, skipping 4K/2K.
    aweme_landscape = {
        "bit_rate": [
            {"gear_name": "4k_hevc", "bit_rate": 6000000, "is_h265": 1, "FPS": 30,
             "play_addr": {"width": 3840, "height": 2160, "url_list": ["https://v3-web.douyinvod.com/video/tos/4k/?mime_type=video_mp4"]}},
            {"gear_name": "2k_h264", "bit_rate": 4000000, "is_h265": 0, "FPS": 30,
             "play_addr": {"width": 2560, "height": 1440, "url_list": ["https://v3-web.douyinvod.com/video/tos/2k/?mime_type=video_mp4"]}},
            {"gear_name": "1080_h264", "bit_rate": 1800000, "is_h265": 0, "FPS": 30,
             "play_addr": {"width": 1920, "height": 1080, "url_list": ["https://v3-web.douyinvod.com/video/tos/1080/?mime_type=video_mp4"]}},
            {"gear_name": "720_h264", "bit_rate": 800000, "is_h265": 0, "FPS": 30,
             "play_addr": {"width": 1280, "height": 720, "url_list": ["https://v3-web.douyinvod.com/video/tos/720/?mime_type=video_mp4"]}},
        ]
    }
    assert [r["gear_name"] for r in db.extract_aweme_candidates(aweme_landscape, max_resolution=1080)][:2] == ["1080_h264", "720_h264"]
    assert db.extract_aweme_candidates(aweme_landscape, max_resolution=0)[0]["gear_name"] == "4k_hevc"

    # Portrait 2160x3840 + 1080x1920 + 720x1280: short side <= 1080 keeps 1080x1920, skips 4K portrait!
    aweme_portrait = {
        "bit_rate": [
            {"gear_name": "portrait_4k", "bit_rate": 5000000, "is_h265": 1, "FPS": 30,
             "play_addr": {"width": 2160, "height": 3840, "url_list": ["https://v3-web.douyinvod.com/video/tos/p4k/?mime_type=video_mp4"]}},
            {"gear_name": "portrait_1080", "bit_rate": 1600000, "is_h265": 0, "FPS": 30,
             "play_addr": {"width": 1080, "height": 1920, "url_list": ["https://v3-web.douyinvod.com/video/tos/p1080/?mime_type=video_mp4"]}},
            {"gear_name": "portrait_720", "bit_rate": 700000, "is_h265": 0, "FPS": 30,
             "play_addr": {"width": 720, "height": 1280, "url_list": ["https://v3-web.douyinvod.com/video/tos/p720/?mime_type=video_mp4"]}},
        ]
    }
    assert db.extract_aweme_candidates(aweme_portrait, max_resolution=1080)[0]["gear_name"] == "portrait_1080"

    fmt_1080, sort_1080 = ytdlp_format_options(1080)
    assert "height<=1080" in fmt_1080 and "width<=1080" in fmt_1080 and "res:1080" in sort_1080
    assert ytdlp_format_options(0) == ("bv*+ba/b", ["proto:https"])
