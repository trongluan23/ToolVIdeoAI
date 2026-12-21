"""Light editor theme: one stylesheet and palette shared by every window and dialog."""
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor


STYLE = """
QMainWindow, QWidget { background: #f1f5fb; color: #0f172a; font-family: '__UI_FONT__'; font-size: 12px; }
QDialog { background: #f1f5fb; color: #0f172a; }
QFrame#topBar, QFrame#sourceBar { background: #ffffff; border: 1px solid #dce5f2; border-radius: 10px; }
QFrame#topBar QLabel, QFrame#sourceBar QLabel, QWidget#libraryPane QLabel, QWidget#previewPane QLabel, QWidget#toolPane QLabel, QFrame#card QLabel, QFrame#card QCheckBox, QFrame#accentCard QLabel, QFrame#accentCard QCheckBox, QWidget#disclosureBody { background: transparent; }
QFrame#topBar QLabel#brandIcon { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2563eb, stop:1 #06b6d4); color: #ffffff; font-size: 11px; font-weight: 700; border-radius: 7px; }
QLabel#brandTitle { font-size: 14px; font-weight: 700; color: #0f172a; padding: 0 2px; }
QFrame#topBar QLabel#headerPill { background: #f1f5f9; color: #475569; border: 1px solid #cbd5e1; border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 600; }
QFrame#topBar QLabel#headerPill[state="running"] { background: #eff6ff; color: #1d4ed8; border-color: #93c5fd; }
QWidget#libraryPane, QWidget#previewPane, QWidget#toolPane { background: #ffffff; border: 1px solid #dce5f2; border-radius: 10px; }
QLabel#viewerTitle { font-size: 13px; font-weight: 600; color: #0f172a; }
QStackedWidget#videoStage { background: #0f172a; border: 1px solid #cbd5e1; border-radius: 8px; }
QLabel#videoPlaceholder { background: #0f172a; color: #cbd5e1; font-size: 13px; border-radius: 8px; }
QFrame#segmentedBar { background: #e8eef7; border: 1px solid #d5e0ef; border-radius: 8px; }
QPushButton#segmentTab { background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 6px 10px; color: #475569; font-weight: 600; }
QPushButton#segmentTab:hover { color: #0f172a; background: #f4f7fc; }
QPushButton#segmentTab:checked { background: #ffffff; border-color: #93c5fd; color: #1d4ed8; }
QFrame#card { background: #f8fafe; border: 1px solid #e1e9f5; border-radius: 8px; }
QFrame#accentCard { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #eff6ff, stop:1 #ecfeff); border: 1px solid #93c5fd; border-radius: 8px; }
QLabel#title { font-size: 20px; font-weight: 700; color: #0f172a; padding-bottom: 6px; }
QLabel#subtitle { color: #475569; padding-bottom: 10px; }
QLabel#sectionTitle { font-size: 13px; font-weight: 600; color: #0f172a; }
QLabel#muted { color: #64748b; font-size: 11.5px; }
QLabel#compactHint { color: #64748b; font-size: 10.5px; }
QLabel#emptyHint { color: #64748b; font-size: 11.5px; padding: 18px 8px; }
QLabel#eyebrow { color: #64748b; font-size: 10.5px; font-weight: 700; letter-spacing: 0.5px; padding: 2px 0; }
QLabel#eyebrowAccent { color: #0284c7; font-size: 10.5px; font-weight: 700; letter-spacing: 0.6px; }
QLabel#timecode { color: #ea580c; font-family: 'Consolas'; font-size: 12px; font-weight: 700; }
QWidget#libraryPane QLabel#countBadge { background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; border-radius: 9px; padding: 1px 8px; font-size: 11px; font-weight: 700; min-width: 18px; }
QWidget#toolPane QLabel#statusBadge { background: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; border-radius: 6px; padding: 5px 9px; font-weight: 600; }
QWidget#toolPane QLabel#statusBadge[tone="revised"], QWidget#toolPane QLabel#statusBadge[tone="completed"] { background: #ecfdf5; color: #047857; border-color: #6ee7b7; }
QWidget#toolPane QLabel#statusBadge[tone="running"] { background: #eff6ff; color: #1d4ed8; border-color: #93c5fd; }
QWidget#toolPane QLabel#statusBadge[tone="attention"] { background: #fffbeb; color: #b45309; border-color: #fcd34d; }
QWidget#toolPane QLabel#statusBadge[tone="error"] { background: #fef2f2; color: #b91c1c; border-color: #fca5a5; }
QWidget#toolPane QLabel#qaBadge { background: #ecfdf5; color: #047857; border: 1px solid #6ee7b7; border-radius: 6px; padding: 7px 9px; font-size: 11px; font-weight: 500; }
QWidget#toolPane QLabel#warning, QLabel#warning { color: #92400e; background: #fffbeb; border: 1px solid #fcd34d; border-radius: 6px; padding: 8px 10px; }
QTabWidget#editDock::pane, QTabWidget::pane { background: #ffffff; border: 1px solid #dce5f2; border-radius: 8px; top: -1px; }
QTabWidget#settingsSections::pane { border: 0; background: transparent; }
QTabBar::tab { padding: 7px 16px; margin-right: 4px; background: #e8eef7; color: #475569; border: 1px solid transparent; border-top-left-radius: 7px; border-top-right-radius: 7px; border-bottom: 2px solid transparent; font-weight: 600; }
QTabBar::tab:hover { color: #0f172a; background: #f4f7fc; }
QTabBar::tab:selected { color: #1d4ed8; background: #ffffff; border-color: #dce5f2; border-bottom: 2px solid #2563eb; }
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget { background: #ffffff; color: #0f172a; border: 1px solid #cbd5e1; border-radius: 6px; padding: 6px 8px; selection-background-color: #bfdbfe; selection-color: #0f172a; }
QLineEdit:hover, QPlainTextEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QListWidget:hover { border-color: #93c5fd; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QListWidget:focus { border: 1.5px solid #2563eb; }
QListWidget::item { padding: 6px 8px; border-radius: 5px; }
QListWidget::item:hover { background: #f1f5f9; }
QListWidget::item:selected { background: #dbeafe; color: #1e3a8a; }
QComboBox QAbstractItemView { background: #ffffff; color: #0f172a; border: 1px solid #cbd5e1; selection-background-color: #dbeafe; selection-color: #1e3a8a; outline: 0; padding: 4px; }
QPushButton, QToolButton { background: #ffffff; color: #1e293b; border: 1px solid #cbd5e1; border-radius: 7px; padding: 7px 12px; font-weight: 600; }
QPushButton:hover, QToolButton:hover { background: #eff6ff; border-color: #60a5fa; color: #1d4ed8; }
QPushButton:pressed, QToolButton:pressed { background: #dbeafe; }
QPushButton:checked, QToolButton:checked { background: #dbeafe; border-color: #3b82f6; color: #1d4ed8; }
QPushButton:disabled, QToolButton:disabled { background: #f1f5f9; border-color: #e2e8f0; color: #94a3b8; }
QPushButton#compactButton { padding: 5px 10px; }
QPushButton#transportBtn { padding: 4px 9px; font-size: 11px; border-radius: 6px; }
QPushButton#transportPlay { background: #eff6ff; color: #1d4ed8; border: 1px solid #93c5fd; border-radius: 14px; padding: 4px 14px; font-weight: 700; }
QPushButton#transportPlay:hover { background: #dbeafe; border-color: #3b82f6; }
QPushButton#primary { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563eb, stop:1 #0284c7); border: 1px solid #1d4ed8; color: #ffffff; font-weight: 600; padding: 7px 14px; }
QPushButton#primary:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1d4ed8, stop:1 #0369a1); border-color: #1e40af; color: #ffffff; }
QPushButton#primary:pressed { background: #1e40af; color: #ffffff; }
QPushButton#primary:disabled { background: #e2e8f0; border-color: #cbd5e1; color: #64748b; }
QPushButton:focus, QToolButton:focus { border: 1.5px solid #2563eb; }
QToolButton#splitButton { padding: 7px 28px 7px 12px; font-weight: 600; }
QToolButton#splitButton::menu-button { width: 22px; border-left: 1px solid #cbd5e1; border-top-right-radius: 7px; border-bottom-right-radius: 7px; }
QToolButton#splitButton::menu-button:hover { background: #dbeafe; }
QToolButton#menuPill { padding: 7px 22px 7px 12px; }
QToolButton#menuPill::menu-indicator { subcontrol-origin: padding; subcontrol-position: right center; right: 7px; }
QToolButton#disclosure { background: transparent; border: 0; border-radius: 6px; color: #1e293b; font-weight: 600; padding: 6px 4px; text-align: left; }
QToolButton#disclosure:hover { background: #eff6ff; color: #1d4ed8; }
QToolButton#taskMenu { background: transparent; border: 1px solid transparent; border-radius: 5px; color: #64748b; font-size: 14px; font-weight: 700; padding: 0; }
QToolButton#taskMenu:hover { background: #e2e8f0; border-color: #cbd5e1; color: #0f172a; }
QToolButton#taskMenu::menu-indicator { image: none; width: 0; }
QSlider::groove:horizontal, QSlider::add-page:horizontal { height: 6px; background: #dbe4f0; border-radius: 3px; }
QSlider::sub-page:horizontal { background: #2563eb; border-radius: 3px; }
QSlider::handle:horizontal { background: #ffffff; border: 2px solid #2563eb; width: 12px; height: 12px; margin: -5px 0; border-radius: 7px; }
QSlider::handle:horizontal:hover { background: #eff6ff; border-color: #1d4ed8; }
QCheckBox { spacing: 7px; padding: 3px 0; color: #1e293b; }
QTableWidget#libraryTable { background: transparent; border: 0; outline: 0; selection-background-color: transparent; }
QTableWidget#libraryTable::item, QTableWidget#libraryTable::item:selected { background: transparent; border: 0; padding: 0; }
QTableWidget#transcriptTable { background: #ffffff; alternate-background-color: #f8fafc; border: 1px solid #dce5f2; border-radius: 7px; selection-background-color: #dbeafe; selection-color: #0f172a; outline: 0; }
QTableWidget#transcriptTable::item { padding: 5px 8px; border-bottom: 1px solid #e2e8f0; }
QHeaderView::section { background: #f1f5fb; color: #334155; font-weight: 700; padding: 7px 9px; border: 0; border-bottom: 1px solid #cbd5e1; }
QMenu { background-color: #ffffff; color: #0f172a; border: 1px solid #cbd5e1; padding: 4px; }
QMenu::item { background-color: #ffffff; color: #0f172a; padding: 7px 18px; border-radius: 4px; }
QMenu::item:selected { background-color: #dbeafe; color: #1e3a8a; }
QMenu::item:disabled { background-color: #ffffff; color: #94a3b8; }
QMenu::separator { height: 1px; background-color: #e2e8f0; margin: 4px 8px; }
QMessageBox, QInputDialog { background-color: #f1f5fb; color: #0f172a; }
QMessageBox QLabel, QInputDialog QLabel { background: transparent; color: #0f172a; }
QToolTip { background: #0f172a; color: #f8fafc; border: 1px solid #334155; border-radius: 6px; padding: 5px 8px; }
QSplitter::handle { background: transparent; width: 6px; height: 6px; }
QSplitter::handle:hover { background: #93c5fd; border-radius: 3px; }
QScrollArea { border: 0; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px 0; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 0 2px; }
QScrollBar::handle { background: #cbd5e1; min-height: 28px; min-width: 28px; border-radius: 4px; }
QScrollBar::handle:hover { background: #94a3b8; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { width: 0; height: 0; background: none; }
QStatusBar { background: #f1f5fb; color: #475569; font-size: 11px; border-top: 1px solid #dce5f2; }
QProgressBar { background: #e2e8f0; color: #0f172a; border: 1px solid #cbd5e1; border-radius: 6px; text-align: center; font-size: 11px; font-weight: 700; }
QProgressBar::chunk { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2563eb, stop:1 #06b6d4); border-radius: 5px; }
QFrame#stepRail { background: #f8fafe; border: 1px solid #e1e9f5; border-radius: 8px; }
QPushButton#stepButton { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 6px; padding: 3px 1px; color: #334155; font-weight: 700; font-size: 11px; }
QLabel#stepTitle { color: #1e293b; font-weight: 600; padding: 2px 2px 0 2px; }
QPushButton#stepButton[state="done"] { color: #047857; background: #ecfdf5; border-color: #a7f3d0; }
QPushButton#stepButton[state="running"] { color: #1d4ed8; }
QPushButton#stepButton:hover { background: #eff6ff; color: #1d4ed8; }
QPushButton#stepButton:checked { background: #2563eb; border-color: #2563eb; color: #ffffff; }
QStackedWidget#stepPages { background: transparent; }
"""
UI_FONT = "Segoe UI" if os.name == "nt" else "Helvetica Neue" if sys.platform == "darwin" else "DejaVu Sans"
STYLE = STYLE.replace("__UI_FONT__", UI_FONT)


def apply_light_theme(app):
    from PySide6.QtGui import QPalette
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme") and hasattr(Qt, "ColorScheme"):
        hints.setColorScheme(Qt.ColorScheme.Light)
    pal = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, "#f1f5fb"), (QPalette.ColorRole.WindowText, "#0f172a"),
        (QPalette.ColorRole.Base, "#ffffff"), (QPalette.ColorRole.AlternateBase, "#f8fafc"),
        (QPalette.ColorRole.ToolTipBase, "#0f172a"), (QPalette.ColorRole.ToolTipText, "#f8fafc"),
        (QPalette.ColorRole.Text, "#0f172a"), (QPalette.ColorRole.Button, "#ffffff"),
        (QPalette.ColorRole.ButtonText, "#1e293b"), (QPalette.ColorRole.BrightText, "#ffffff"),
        (QPalette.ColorRole.Highlight, "#dbeafe"), (QPalette.ColorRole.HighlightedText, "#1e3a8a"),
    ):
        pal.setColor(role, QColor(color))
    app.setStyle("Fusion")
    app.setPalette(pal)
    app.setStyleSheet(STYLE)
