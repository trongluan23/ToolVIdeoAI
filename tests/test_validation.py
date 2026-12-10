import socket
import pytest

from utils.common import StudioError
from utils.validation import extract_url, normalize_source_url, validate_url
from core.network import public_addresses


@pytest.mark.parametrize("url", ["https://youtube.com/watch?v=a", "https://youtu.be/abc", "https://b23.tv/a", "https://www.bilibili.com/video/BV1", "https://v.douyin.com/a"])
def test_source_allowlist(url):
    assert validate_url(url, resolve=False) == url


@pytest.mark.parametrize("url", ["http://youtube.com/a", "file:///a", "https://youtube.com.evil.test/a", "https://evil.test", "https://user:pass@youtube.com/", "https://youtube.com:80/a", "https://youtube.com\\@evil.test/a", "https://youtube.com/a\n", "https://[::1]/", "https://127.0.0.1/a"])
def test_reject_invalid(url):
    with pytest.raises(StudioError):
        validate_url(url, resolve=False)


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "192.168.1.1", "169.254.169.254", "::1", "fc00::1", "::ffff:127.0.0.1", "0.0.0.0"])
def test_reject_private_dns(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", (address, 443))])
    with pytest.raises(StudioError, match="local/private"):
        validate_url("https://youtube.com/a")
    with pytest.raises(StudioError):
        public_addresses(socket.getaddrinfo("x", 443))


def test_dns_error(monkeypatch):
    def fail(*a, **k):
        raise socket.gaierror()
    monkeypatch.setattr(socket, "getaddrinfo", fail)
    with pytest.raises(StudioError) as error:
        validate_url("https://youtu.be/a")
    assert error.value.code == "dns_failed"


def test_extract_and_normalize_douyin_and_bilibili_urls():
    share = "4.89 复制打开抖音，看看【测试视频】 https://v.douyin.com/iRNBho6u/ 03/24"
    assert extract_url(share) == "https://v.douyin.com/iRNBho6u/"
    assert extract_url("【标题】https://b23.tv/abc1234。") == "https://b23.tv/abc1234"
    assert extract_url(r"C:\Users\demo\video.mp4") is None
    assert normalize_source_url("https://www.douyin.com/?modal_id=7692401737549876530") == "https://www.douyin.com/video/7692401737549876530"
    assert normalize_source_url("https://www.douyin.com/user/MS4wLjAB?modal_id=7692401737549876530") == "https://www.douyin.com/video/7692401737549876530"
    assert normalize_source_url("https://www.iesdouyin.com/share/video/7692401737549876530/?region=CN") == "https://www.douyin.com/video/7692401737549876530"
    assert normalize_source_url("https://m.douyin.com/share/video/7692401737549876530/") == "https://www.douyin.com/video/7692401737549876530"
    assert normalize_source_url("https://www.douyin.com/note/7692401737549876530") == "https://www.douyin.com/video/7692401737549876530"
    assert normalize_source_url("https://m.bilibili.com/video/BV1xx411c7mD?p=2&share_source=copy_web") == "https://www.bilibili.com/video/BV1xx411c7mD?p=2"
