"""In-app QtWebEngine login window to capture Douyin / Bilibili / YouTube session cookies."""
import re
from PySide6.QtCore import QCoreApplication, QEvent, QTimer, QUrl
from PySide6.QtWidgets import QDialog, QLineEdit, QMessageBox, QVBoxLayout

from app.views import button, hbox, label
from storage.download_settings import clear_app_cookies, is_allowed_cookie_domain, save_app_cookies, summarize_cookie_records

PLATFORMS = (("Douyin", "https://www.douyin.com/"), ("Bilibili", "https://www.bilibili.com/"), ("YouTube", "https://www.youtube.com/"))


def format_session_status(summary):
    parts = [
        *([f"Douyin: {summary['douyin']} cookie" + (" (sẵn sàng)" if summary.get("douyin_ready") else "")] if summary.get("douyin") else []),
        *([f"Bilibili: {summary['bilibili']} cookie" + (" (đã đăng nhập)" if summary.get("bilibili_login") else "")] if summary.get("bilibili") else []),
        *([f"YouTube: {summary['youtube']} cookie"] if summary.get("youtube") else []),
    ]
    return " · ".join(parts) if parts else "Chưa có cookie Douyin / Bilibili / YouTube."


def _cookie_tuple(c):
    exp = 0 if c.isSessionCookie() else max(0, int(c.expirationDate().toSecsSinceEpoch()))
    return (c.domain(), c.path() or "/", c.isSecure(), exp, bytes(c.name()).decode("utf-8", errors="ignore"), bytes(c.value()).decode("utf-8", errors="ignore"))


def _desktop_user_agent(raw_ua):
    return re.sub(r"\s*QtWebEngine/\S+", "", raw_ua or "").strip() or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


class BrowserLoginDialog(QDialog):
    """Persistent in-app Chromium browser for user sign-in on Douyin/Bilibili/YouTube."""

    def __init__(self, workspace, initial_url="https://www.douyin.com/", parent=None):
        super().__init__(parent)
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
        from PySide6.QtWebEngineWidgets import QWebEngineView

        self.workspace, self.saved, self.saved_summary, self._cookies = workspace, False, None, {}
        self.setWindowTitle("Đăng nhập Douyin / Bilibili · AI Video Studio")
        self.resize(1100, 740); self.setMinimumSize(780, 560)
        layout = QVBoxLayout(self); layout.setContentsMargins(10, 10, 10, 10); layout.setSpacing(8)

        self.back_btn = button("Quay lại", lambda: self.view.back(), compact=True)
        self.reload_btn = button("Tải lại", lambda: self.view.reload(), compact=True)
        self.url_box = QLineEdit(); self.url_box.setReadOnly(True)
        nav_btns = [button(t, lambda _=False, u=url: self.view.setUrl(QUrl(u)), compact=True) for t, url in PLATFORMS]
        layout.addLayout(hbox(*nav_btns, self.back_btn, self.reload_btn, (self.url_box, 1), spacing=6))
        layout.addWidget(label("Mở trang Douyin hoặc Bilibili, đăng nhập (hoặc hoàn tất xác minh nếu trang yêu cầu), rồi bấm “Lưu phiên & dùng để tải”. Chỉ cookie của các nền tảng này được lưu cục bộ trong workspace."))

        profile_root = workspace.root / "browser-profile"
        storage_dir, cache_dir = profile_root / "storage", profile_root / "cache"
        storage_dir.mkdir(parents=True, exist_ok=True); cache_dir.mkdir(parents=True, exist_ok=True)
        self.profile = QWebEngineProfile("studio-login", self)
        self.profile.setPersistentStoragePath(str(storage_dir)); self.profile.setCachePath(str(cache_dir))
        self.profile.setHttpCacheMaximumSize(80 * 1024 * 1024)
        self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
        self.profile.setHttpUserAgent(_desktop_user_agent(self.profile.httpUserAgent()))

        self.page, self.view = QWebEnginePage(self.profile, self), QWebEngineView(self)
        self.view.setPage(self.page)
        self.view.urlChanged.connect(lambda qurl: self.url_box.setText(qurl.toString()))
        layout.addWidget(self.view, 1)

        self._refresh_timer = QTimer(self); self._refresh_timer.setSingleShot(True); self._refresh_timer.setInterval(150)
        self._refresh_timer.timeout.connect(self._update_status)
        self.store = self.profile.cookieStore()
        self.store.cookieAdded.connect(self._on_cookie_added); self.store.cookieRemoved.connect(self._on_cookie_removed)
        self.store.loadAllCookies()

        self.status_label = label("Đang tải trang…")
        self.save_btn = button("Lưu phiên && dùng để tải", self._save_and_accept, primary=True)
        layout.addLayout(hbox((self.status_label, 1), button("Xóa phiên", self._clear_session), button("Đóng", self.reject), self.save_btn, spacing=8))
        self.view.setUrl(QUrl(initial_url))

    def _on_cookie_added(self, cookie):
        rec = _cookie_tuple(cookie)
        if is_allowed_cookie_domain(rec[0]) and rec[4]:
            self._cookies[(rec[0].lower(), rec[1], rec[4])] = rec; self._refresh_timer.start()

    def _on_cookie_removed(self, cookie):
        rec = _cookie_tuple(cookie)
        if self._cookies.pop((rec[0].lower(), rec[1], rec[4]), None) is not None: self._refresh_timer.start()

    def _update_status(self): self.status_label.setText(format_session_status(summarize_cookie_records(self._cookies.values())))

    def _clear_session(self):
        if QMessageBox.question(self, "Xóa phiên đăng nhập", "Xóa toàn bộ cookie đã lưu trong trình duyệt của ứng dụng?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.store.deleteAllCookies(); self._cookies.clear(); clear_app_cookies(self.workspace); self._update_status()

    def _save_and_accept(self):
        try: _, self.saved_summary = save_app_cookies(self.workspace, list(self._cookies.values()))
        except Exception as exc: return QMessageBox.warning(self, "AI Video Studio", str(exc))
        self.saved = True; self.accept()

    def _teardown(self):
        self._refresh_timer.stop()
        if getattr(self, "store", None) is not None:
            try:
                self.store.cookieAdded.disconnect(self._on_cookie_added)
                self.store.cookieRemoved.disconnect(self._on_cookie_removed)
            except (TypeError, RuntimeError): pass
            self.store = None
        if getattr(self, "view", None) is not None:
            self.view.setPage(None); self.view.deleteLater(); self.view = None
        if getattr(self, "page", None) is not None:
            self.page.deleteLater(); self.page = None
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if getattr(self, "profile", None) is not None:
            self.profile.deleteLater(); self.profile = None
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def done(self, result):
        self._teardown(); super().done(result)
