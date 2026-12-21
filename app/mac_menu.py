"""Native macOS menu bar so the standard Cmd shortcuts (copy, paste, undo, select all, close, quit...) work.

A Qt app with no menu bar gets no Edit menu on macOS, and users rely on it for Cmd+C / Cmd+V / Cmd+A.
Actions act on whichever widget has keyboard focus (URL box, API key box, translation table editor...).
"""
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QApplication, QMenuBar

EDIT_ACTIONS = (("Hoàn tác", QKeySequence.StandardKey.Undo, "undo"), ("Làm lại", QKeySequence.StandardKey.Redo, "redo"), None,
                ("Cắt", QKeySequence.StandardKey.Cut, "cut"), ("Sao chép", QKeySequence.StandardKey.Copy, "copy"),
                ("Dán", QKeySequence.StandardKey.Paste, "paste"), ("Xóa", QKeySequence.StandardKey.Delete, "del_"), None,
                ("Chọn tất cả", QKeySequence.StandardKey.SelectAll, "selectAll"))


def focused_call(method):
    target = getattr(QApplication.focusWidget(), method, None)
    if callable(target):
        target()
        return True
    return False


def install_mac_menu(window):
    bar = QMenuBar()  # parentless: becomes the global macOS menu bar
    edit = bar.addMenu("Sửa")
    for item in EDIT_ACTIONS:
        if item is None:
            edit.addSeparator(); continue
        text, key, method = item
        action = QAction(text, edit); action.setShortcut(QKeySequence(key))
        action.triggered.connect(lambda _=False, m=method: focused_call(m))
        edit.addAction(action)
    win = bar.addMenu("Cửa sổ")
    minimize = QAction("Thu nhỏ", win); minimize.setShortcut(QKeySequence("Ctrl+M")); minimize.triggered.connect(window.showMinimized)
    close = QAction("Đóng cửa sổ", win); close.setShortcut(QKeySequence(QKeySequence.StandardKey.Close)); close.triggered.connect(window.close)
    quit_action = QAction("Thoát AI Video Studio", win); quit_action.setMenuRole(QAction.MenuRole.QuitRole)
    quit_action.setShortcut(QKeySequence(QKeySequence.StandardKey.Quit)); quit_action.triggered.connect(window.close)
    win.addActions([minimize, close, quit_action])
    window._mac_menu_bar = bar  # keep a reference for the window's lifetime
    return bar
