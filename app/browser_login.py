"""In-app QtWebEngine login window to capture Douyin / Bilibili / YouTube session cookies."""
import re
from PySide6.QtCore import QTimer, Qt, QUrl
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout

from storage.download_settings import (
    clear_app_cookies, is_allowed_cookie_domain, save_app_cookies, summarize_cookie_records,
)

PLATFORMS = (
    ("Douyin", "https://www.douyin.com/"),
    ("Bilibili", "https://www.bilibili.com/"),
    ("YouTube", "https://www.youtube.com/"),
)


def format_session_status(summary):
    parts = []
    if summary.get("douyin"):
        parts.append(f"Douyin: {summary['douyin']} cookie" + (" (sẵn sàng)" if summary.get("douyin_ready") else ""))
    if summary.get("bilibili"):
        parts.append(f"Bilibili: {summary['bilibili']} cookie" + (" (đã đăng nhập)" if summary.get("bilibili_login") else ""))
    if summary.get("youtube"):
        parts.append(f"YouTube: {summary['youtube']} cookie")
    return " · ".join(parts) if parts else "Chưa có cookie Douyin / Bilibili / YouTube."


def _cookie_tuple(cookie):
    domain = cookie.domain()
    path = cookie.path() or "/"
    expires = 0 if cookie.isSessionCookie() else max(0, int(cookie.expirationDate().toSecsSinceEpoch()))
    name = bytes(cookie.name()).decode("utf-8", errors="ignore")
    value = bytes(cookie.value()).decode("utf-8", errors="ignore")
    return (domain, path, cookie.isSecure(), expires, name, value)


def _desktop_user_agent(raw_ua):
    cleaned = re.sub(r"\s*QtWebEngine/\S+", "", raw_ua or "").strip()
    return cleaned or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


class BrowserLoginDialog(QDialog):
    """Persistent in-app Chromium browser for user sign-in on Douyin/Bilibili/YouTube."""

    def __init__(self, workspace, initial_url="https://www.douyin.com/", parent=None):
        super().__init__(parent)
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
        from PySide6.QtWebEngineWidgets import QWebEngineView

        self.workspace = workspace
        self.saved = False
        self.saved_summary = None
        self._cookies = {}
        self.setWindowTitle("Đăng nhập Douyin / Bilibili · AI Video Studio")
        self.resize(1100, 740)
        self.setMinimumSize(780, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Top navigation bar
        nav = QHBoxLayout()
        nav.setSpacing(6)
        for title, url in PLATFORMS:
            btn = QPushButton(title)
            btn.setObjectName("compactButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, target=url: self.view.setUrl(QUrl(target)))
            nav.addWidget(btn)
        self.back_btn = QPushButton("Quay lại")
        self.back_btn.setObjectName("compactButton")
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reload_btn = QPushButton("Tải lại")
        self.reload_btn.setObjectName("compactButton")
        self.reload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.url_box = QLineEdit()
        self.url_box.setReadOnly(True)
        nav.addWidget(self.back_btn)
        nav.addWidget(self.reload_btn)
        nav.addWidget(self.url_box, 1)
        layout.addLayout(nav)

        guide = QLabel("Mở trang Douyin hoặc Bilibili, đăng nhập (hoặc hoàn tất xác minh nếu trang yêu cầu), rồi bấm “Lưu phiên & dùng để tải”. Chỉ cookie của các nền tảng này được lưu cục bộ trong workspace.")
        guide.setObjectName("muted")
        guide.setWordWrap(True)
        layout.addWidget(guide)

        # Persistent isolated WebEngine profile inside workspace
        profile_root = workspace.root / "browser-profile"
        storage_dir = profile_root / "storage"
        cache_dir = profile_root / "cache"
        storage_dir.mkdir(parents=True, exist_ok=True)
        cache_dir.mkdir(parents=True, exist_ok=True)

        self.profile = QWebEngineProfile("studio-login", self)
        self.profile.setPersistentStoragePath(str(storage_dir))
        self.profile.setCachePath(str(cache_dir))
        self.profile.setHttpCacheMaximumSize(80 * 1024 * 1024)
        self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
        self.profile.setHttpUserAgent(_desktop_user_agent(self.profile.httpUserAgent()))

        self.page = QWebEnginePage(self.profile, self)
        self.view = QWebEngineView(self)
        self.view.setPage(self.page)
        self.back_btn.clicked.connect(self.view.back)
        self.reload_btn.clicked.connect(self.view.reload)
        self.view.urlChanged.connect(lambda qurl: self.url_box.setText(qurl.toString()))
        layout.addWidget(self.view, 1)

        # Cookie store listener (throttled UI refresh)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(150)
        self._refresh_timer.timeout.connect(self._update_status)

        self.store = self.profile.cookieStore()
        self.store.cookieAdded.connect(self._on_cookie_added)
        self.store.cookieRemoved.connect(self._on_cookie_removed)
        self.store.loadAllCookies()

        # Footer controls
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.status_label = QLabel("Đang tải trang…")
        self.status_label.setObjectName("muted")
        self.status_label.setWordWrap(True)
        footer.addWidget(self.status_label, 1)

        clear_btn = QPushButton("Xóa phiên")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._clear_session)
        close_btn = QPushButton("Đóng")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        self.save_btn = QPushButton("Lưu phiên & dùng để tải")
        self.save_btn.setObjectName("primary")
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self._save_and_accept)
        for btn in (clear_btn, close_btn, self.save_btn):
            footer.addWidget(btn)
        layout.addLayout(footer)

        self.view.setUrl(QUrl(initial_url))

    def _on_cookie_added(self, cookie):
        rec = _cookie_tuple(cookie)
        if is_allowed_cookie_domain(rec[0]) and rec[4]:
            self._cookies[(rec[0].lower(), rec[1], rec[4])] = rec
            self._refresh_timer.start()

    def _on_cookie_removed(self, cookie):
        rec = _cookie_tuple(cookie)
        if self._cookies.pop((rec[0].lower(), rec[1], rec[4]), None) is not None:
            self._refresh_timer.start()

    def _update_status(self):
        summary = summarize_cookie_records(self._cookies.values())
        self.status_label.setText(format_session_status(summary))

    def _clear_session(self):
        reply = QMessageBox.question(
            self, "Xóa phiên đăng nhập",
            "Xóa toàn bộ cookie đã lưu trong trình duyệt của ứng dụng?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.store.deleteAllCookies()
        self._cookies.clear()
        clear_app_cookies(self.workspace)
        self._update_status()

    def _save_and_accept(self):
        try:
            _, summary = save_app_cookies(self.workspace, list(self._cookies.values()))
        except Exception as exc:
            QMessageBox.warning(self, "AI Video Studio", str(exc))
            return
        self.saved = True
        self.saved_summary = summary
        self.accept()

    def _teardown(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        self._refresh_timer.stop()
        if getattr(self, "store", None) is not None:
            try:
                self.store.cookieAdded.disconnect(self._on_cookie_added)
                self.store.cookieRemoved.disconnect(self._on_cookie_removed)
            except (TypeError, RuntimeError):
                pass
            self.store = None
        if getattr(self, "view", None) is not None:
            self.view.setPage(None)
            self.view.deleteLater()
            self.view = None
        if getattr(self, "page", None) is not None:
            self.page.deleteLater()
            self.page = None
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if getattr(self, "profile", None) is not None:
            self.profile.deleteLater()
            self.profile = None
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def done(self, result):
        self._teardown()
        super().done(result)
