import subprocess
import sys


def test_guard_requests_redirects_connections_and_external_downloaders():
    script = '''
import socket
import urllib.request
from core.network import install_network_guard
from utils.common import StudioError
from yt_dlp.networking.common import RequestDirector, Request
from yt_dlp.networking._urllib import RedirectHandler
import importlib
socket.getaddrinfo = lambda *a, **k: [(2, 1, 6, '', ('127.0.0.1', 443))]
install_network_guard()
checks = [
    lambda: socket.getaddrinfo('rebind.test', 443),
    lambda: RequestDirector(None).send(Request('http://example.com/a')),
    lambda: RedirectHandler().redirect_request(urllib.request.Request('https://example.com'), None, 302, '', {}, 'https://127.0.0.1/a'),
    lambda: RedirectHandler().redirect_request(urllib.request.Request('https://example.com'), None, 302, '', {}, 'http://example.com/a'),
    lambda: importlib.import_module('yt_dlp.YoutubeDL').get_suitable_downloader({'protocol': 'rtsp', 'url': 'rtsp://example.com'}),
]
for check in checks:
    try:
        check()
    except StudioError:
        pass
    else:
        raise AssertionError('Unsafe operation was accepted')
print('guard passed')
'''
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert b"guard passed" in result.stdout
