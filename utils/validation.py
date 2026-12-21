import ipaddress
import re
import socket
from urllib.parse import parse_qs, urlsplit

from utils.common import StudioError

SOURCE_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be",
    "bilibili.com", "www.bilibili.com", "m.bilibili.com", "t.bilibili.com",
    "b23.tv", "bili2233.cn", "bili22.cn", "bili23.cn", "bili33.cn",
    "douyin.com", "www.douyin.com", "m.douyin.com", "v.douyin.com",
    "iesdouyin.com", "www.iesdouyin.com",
}
SHORT_URL_HOSTS = {"v.douyin.com", "b23.tv", "bili2233.cn", "bili22.cn", "bili23.cn", "bili33.cn"}
_HTTPS_RE = re.compile(r"https://[^\s<>\"'\]）]+")
_DOUYIN_ID_RE = re.compile(r"/(?:share/video|video|note)/(\d+)")
_BILI_VIDEO_RE = re.compile(r"^/video/([aAbB][vV][0-9A-Za-z]+)")


def extract_url(text):
    """Extract an HTTPS URL from direct input or Douyin/Bilibili share text."""
    raw = (text or "").strip()
    if not raw:
        return None
    if raw.startswith("https://"):
        return raw
    match = _HTTPS_RE.search(raw)
    return match.group(0).rstrip(".,;!?，。！？") if match else None


def normalize_source_url(url):
    """Normalize Douyin/Bilibili mobile, modal, and share URLs to canonical yt-dlp forms."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host in ("douyin.com", "www.douyin.com", "m.douyin.com", "iesdouyin.com", "www.iesdouyin.com"):
        modal = parse_qs(parts.query).get("modal_id", [""])[0]
        if modal.isdigit():
            return f"https://www.douyin.com/video/{modal}"
        if (m := _DOUYIN_ID_RE.search(parts.path)):
            return f"https://www.douyin.com/video/{m.group(1)}"
    if host == "m.bilibili.com":
        if (m := _BILI_VIDEO_RE.match(parts.path)):
            p = parse_qs(parts.query).get("p", [""])[0]
            suffix = f"?p={p}" if p.isdigit() else ""
            return f"https://www.bilibili.com/video/{m.group(1)}{suffix}"
    return url


# Proxy apps in "fake-ip" mode (ClashX, Surge, Shadowrocket..., common on macOS) answer DNS with addresses from the
# RFC 2544 benchmark range and route the real connection themselves. It is never a LAN, so a resolved name may use it.
PROXY_FAKE_IP = ipaddress.ip_network("198.18.0.0/15")


def resolved_address_allowed(address):
    ip = ipaddress.ip_address(address)
    return ip.is_global or ip in PROXY_FAKE_IP


def validate_url(url, *, source=True, resolve=True):
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if (parts.scheme != "https" or not host or parts.username or parts.password
                or parts.port not in (None, 443) or any(ord(c) < 33 for c in url)
                or "\\" in url):
            raise ValueError()
        if source and host.lower() not in SOURCE_HOSTS:
            raise ValueError()
    except ValueError:
        raise StudioError("invalid_url", "Cần URL HTTPS từ YouTube, Bilibili hoặc Douyin; không dùng thông tin đăng nhập/port riêng.") from None
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal and not literal.is_global:
        raise StudioError("unsafe_address", "Từ chối địa chỉ mạng local/private.")
    if resolve:
        try:
            addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError:
            raise StudioError("dns_failed", "Không phân giải được tên miền; kiểm tra kết nối Internet.") from None
        if not addresses or any(not resolved_address_allowed(a[4][0]) for a in addresses):
            raise StudioError("unsafe_address", "Tên miền trỏ tới địa chỉ local/private.")
    return url
