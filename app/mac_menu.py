"""Native macOS menu bar so the standard Cmd shortcuts work.

A Qt app with no menu bar gets no Edit menu on macOS, and users rely on it for Cmd+C / Cmd+V / Cmd+A.
Edit actions act on whichever widget has keyboard focus (URL box, API key box, translation table editor...).
In Qt shortcut strings "Ctrl" is the Command key on macOS and "Meta" is the Control key.
Qt adds Hide (Cmd+H), Hide Others (Opt+Cmd+H) and Show All to the application menu by itself.
"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QAbstractItemDelegate, QApplication, QMenuBar

EDIT_ACTIONS = (("Hoàn tác", QKeySequence.StandardKey.Undo, "undo"), ("Làm lại", QKeySequence.StandardKey.Redo, "redo"), None,
                ("Cắt", QKeySequence.StandardKey.Cut, "cut"), ("Sao chép", QKeySequence.StandardKey.Copy, "copy"),
                ("Dán", QKeySequence.StandardKey.Paste, "paste"), ("Xóa", QKeySequence.StandardKey.Delete, "del_"), None,
                ("Chọn tất cả", QKeySequence.StandardKey.SelectAll, "selectAll"))
# Workspace panes in the order the window registers them (WorkspaceNavigation indexes).
PANES = (("Tạo dự án", 0), ("Công việc", 1), ("Lời thoại & bản dịch", 2), ("Xem video", 3), ("Cài đặt", 4))


def focused_call(method):
    target = getattr(QApplication.focusWidget(), method, None)
    if callable(target):
        target()
        return True
    return False


def commit_open_cell_editor(table):
    """Cmd+S while typing in a translation cell: keep the text being typed (Qt commits it only when the editor closes)."""
    editor = QApplication.focusWidget()
    if table is not None and editor is not None and editor is not table and table.isAncestorOf(editor):
        table.commitData(editor)
        table.closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint)


def go_to(window, index):
    tabs = getattr(window, "tabs", None)
    if tabs is not None and index < tabs.count():
        tabs.setCurrentIndex(index)


def new_project(window):
    go_to(window, 0)
    source = getattr(window, "source", None)
    if source is not None:
        source.setFocus(); source.selectAll()


def open_video_file(window):
    go_to(window, 0)
    if callable(getattr(window, "choose_source", None)):
        window.choose_source()


def save_translation(window):
    """Same as the Lưu button of the translation editor; does nothing when no translation is open for review."""
    button = getattr(window, "save_review_button", None)
    if button is None or button.isHidden() or not button.isEnabled():
        status = getattr(window, "statusBar", None)
        if callable(status):
            status().showMessage("Chưa mở bản dịch nào để lưu.", 4000)
        return False
    commit_open_cell_editor(getattr(window, "editor", None))
    window.save_translation(False)
    return True


def find_in_transcript(window):
    search = getattr(window, "editor_search", None)
    if search is None:
        return
    go_to(window, 2)
    search.setFocus(); search.selectAll()


def toggle_full_screen(window):
    window.showNormal() if window.isFullScreen() else window.showFullScreen()


def toggle_zoom(window):
    window.showNormal() if window.isMaximized() else window.showMaximized()


def _action(menu, text, shortcut, callback, role=None):
    action = QAction(text, menu)
    if shortcut is not None:
        action.setShortcut(QKeySequence(shortcut))
        action.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
    if role is not None:
        action.setMenuRole(role)
    action.triggered.connect(lambda _=False: callback())
    menu.addAction(action)
    return action


def install_mac_menu(window):
    bar = QMenuBar()  # parentless: becomes the global macOS menu bar
    role = QAction.MenuRole

    file = bar.addMenu("Tệp")
    _action(file, "Dự án mới", QKeySequence.StandardKey.New, lambda: new_project(window))
    _action(file, "Mở file video…", QKeySequence.StandardKey.Open, lambda: open_video_file(window))
    file.addSeparator()
    _action(file, "Lưu bản dịch", QKeySequence.StandardKey.Save, lambda: save_translation(window))
    file.addSeparator()
    _action(file, "Đóng cửa sổ", QKeySequence.StandardKey.Close, window.close)
    # Moved by Qt into the application menu ("AI Video Studio"), where macOS users look for them.
    _action(file, "Cài đặt…", QKeySequence.StandardKey.Preferences, lambda: go_to(window, 4), role.PreferencesRole)
    _action(file, "Thoát AI Video Studio", QKeySequence.StandardKey.Quit, window.close, role.QuitRole)

    edit = bar.addMenu("Sửa")
    for item in EDIT_ACTIONS:
        if item is None:
            edit.addSeparator(); continue
        text, key, method = item
        _action(edit, text, key, lambda m=method: focused_call(m))
    edit.addSeparator()
    _action(edit, "Tìm trong lời thoại", QKeySequence.StandardKey.Find, lambda: find_in_transcript(window))

    view = bar.addMenu("Xem")
    for text, index in PANES:
        _action(view, text, f"Ctrl+{index + 1}", lambda i=index: go_to(window, i))
    view.addSeparator()
    _action(view, "Toàn màn hình", QKeySequence.StandardKey.FullScreen, lambda: toggle_full_screen(window))

    win = bar.addMenu("Cửa sổ")
    _action(win, "Thu nhỏ", "Ctrl+M", window.showMinimized)
    _action(win, "Phóng to", None, lambda: toggle_zoom(window))

    window._mac_menu_bar = bar  # keep a reference for the window's lifetime
    return bar


def shortcut_table(bar):
    """(menu, action, shortcut as macOS shows it) for every action with a shortcut; used by tests and the user guide."""
    rows = []
    for top in bar.actions():
        menu = top.menu()
        for action in (menu.actions() if menu is not None else []):
            if not action.shortcut().isEmpty():
                rows.append((menu.title(), action.text(), action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)))
    return rows
