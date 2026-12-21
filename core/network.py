"""Install only inside isolated downloader process (pinned yt-dlp API).

Force urllib, validate each request and redirect, and filter DNS at connection
time too. No proxy, remote JS component, or external network downloader.
"""
import ipaddress
import socket

from utils.common import StudioError
from utils.validation import resolved_address_allowed, validate_url


def public_addresses(addresses):
    if not addresses or any(not resolved_address_allowed(a[4][0]) for a in addresses):
        raise StudioError("unsafe_address", "Kết nối tới địa chỉ local/private bị từ chối.")
    return addresses


def install_network_guard():
    from yt_dlp.networking import _urllib
    from yt_dlp.networking.common import RequestDirector
    import yt_dlp.downloader
    import importlib
    youtube_module = importlib.import_module("yt_dlp.YoutubeDL")
    from yt_dlp.downloader.external import ExternalFD

    original_dns = socket.getaddrinfo
    original_send = RequestDirector.send
    original_redirect = _urllib.RedirectHandler.redirect_request
    original_downloader = yt_dlp.downloader.get_suitable_downloader

    def reject_external_network(self, *args, **kwargs):
        raise StudioError("unsafe_protocol", "Bộ tải mạng bên ngoài bị vô hiệu hóa; hãy dùng file local cho định dạng này.")

    def guarded_dns(*args, **kwargs):
        return public_addresses(original_dns(*args, **kwargs))

    def guarded_send(self, request):
        validate_url(request.url, source=False)
        return original_send(self, request)

    def guarded_redirect(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl, source=False)
        return original_redirect(self, req, fp, code, msg, headers, newurl)

    def guarded_downloader(*args, **kwargs):
        from yt_dlp.utils import determine_protocol
        protocol = kwargs.get("protocol") or determine_protocol(args[0])
        allowed = {"https", "http_dash_segments", "m3u8_native", "m3u8", "dash_frag_urls", "m3u8_frag_urls"}
        if not set(protocol.split("+")) <= allowed:
            raise StudioError("unsafe_protocol", "Giao thức tải không được hỗ trợ an toàn; hãy nhập file local.")
        cls = original_downloader(*args, **kwargs)
        if cls and cls.__module__.endswith(".external"):
            raise StudioError("unsafe_protocol", "Định dạng cần bộ tải mạng bên ngoài không được hỗ trợ trong Sprint 1.")
        return cls

    socket.getaddrinfo = guarded_dns
    RequestDirector.send = guarded_send
    _urllib.RedirectHandler.redirect_request = guarded_redirect
    yt_dlp.downloader.get_suitable_downloader = guarded_downloader
    youtube_module.get_suitable_downloader = guarded_downloader
    # HLS may delegate directly to FFmpeg for an unsupported manifest.
    ExternalFD.real_download = reject_external_network


def restrict_handlers(ydl):
    # Other optional handlers may have their own redirect stacks. Fail closed.
    director = ydl._request_director
    for key in list(director.handlers):
        if key != "Urllib":
            director.handlers.pop(key).close()
    if "Urllib" not in director.handlers:
        raise StudioError("network_backend", "Phiên bản yt-dlp không hỗ trợ bộ mạng an toàn đã kiểm thử.")
