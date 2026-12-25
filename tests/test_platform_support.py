import os
import sys

import pytest

from utils import tls


def test_ca_bundle_is_set_only_when_no_system_file(monkeypatch, tmp_path):
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    monkeypatch.setattr(tls, "WINDOWS", False)
    missing = type("Paths", (), {"cafile": str(tmp_path / "missing.pem"), "capath": str(tmp_path / "none")})()
    monkeypatch.setattr(tls.ssl, "get_default_verify_paths", lambda: missing)
    import certifi
    assert tls.ensure_ca_bundle() == certifi.where() and os.environ["SSL_CERT_FILE"] == certifi.where()
    present = tmp_path / "cert.pem"; present.write_text("x")
    monkeypatch.delenv("SSL_CERT_FILE")
    monkeypatch.setattr(tls.ssl, "get_default_verify_paths", lambda: type("P", (), {"cafile": str(present), "capath": None})())
    assert tls.ensure_ca_bundle() is None and "SSL_CERT_FILE" not in os.environ


def test_mac_edit_menu_drives_the_focused_field(qt_app):
    from PySide6.QtWidgets import QLineEdit
    from app.mac_menu import focused_call, install_mac_menu
    from PySide6.QtWidgets import QMainWindow
    window = QMainWindow(); field = QLineEdit("https://www.douyin.com/video/1"); window.setCentralWidget(field)
    bar = install_mac_menu(window)
    window.show(); field.setFocus(); qt_app.processEvents()
    titles = [a.text() for m in bar.findChildren(type(bar.addMenu("x"))) for a in m.actions()]
    assert {"Sao chép", "Dán", "Chọn tất cả", "Hoàn tác"} <= set(titles)
    if qt_app.focusWidget() is not field:
        pytest.skip("Offscreen platform gives no keyboard focus")
    assert focused_call("selectAll") and field.selectedText() == field.text()
    assert focused_call("cut") and field.text() == ""
    assert focused_call("paste") and field.text() == "https://www.douyin.com/video/1"
    window.close()


def test_proxy_fake_ip_names_are_allowed_but_lan_is_not(monkeypatch):
    from utils import validation
    from utils.common import StudioError
    answer = lambda ip: (lambda *a, **k: [(2, 1, 6, "", (ip, 443))])
    monkeypatch.setattr(validation.socket, "getaddrinfo", answer("198.18.0.42"))
    assert validation.validate_url("https://www.douyin.com/video/1")
    for ip in ("192.168.1.5", "127.0.0.1", "10.0.0.2"):
        monkeypatch.setattr(validation.socket, "getaddrinfo", answer(ip))
        with pytest.raises(StudioError):
            validation.validate_url("https://www.douyin.com/video/1")
    with pytest.raises(StudioError):
        validation.validate_url("https://198.18.0.42/x", source=False)


def test_cpu_threads_uses_apple_performance_cores(monkeypatch):
    from utils import dependencies as deps
    from types import SimpleNamespace
    deps.cpu_threads.cache_clear()
    monkeypatch.setattr(deps.sys, "platform", "darwin")
    monkeypatch.setattr(deps.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="8\n"))
    assert deps.cpu_threads() == 8
    deps.cpu_threads.cache_clear()
    monkeypatch.setattr(deps.sys, "platform", "win32")
    assert deps.cpu_threads() == 0 and deps.mps_available() is False
    deps.cpu_threads.cache_clear()
