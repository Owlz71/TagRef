# This file is part of PureTagRef (based on BeeRef).
# Licensed under GPLv3.

"""PureRef-inspired dark minimalist QSS theme and Windows dark titlebar."""

import ctypes
import sys


PUREREF_QSS = """
QWidget {
    background-color: #1C1C1C;
    color: #DCDCDC;
    font-family: "Segoe UI", "Microsoft YaHei UI", sans-serif;
    font-size: 13px;
}

QMainWindow, QGraphicsView {
    background-color: #121212;
    border: none;
}

QMenu {
    background-color: #222222;
    color: #E2E2E2;
    border: 1px solid #3A3A3A;
    border-radius: 6px;
    padding: 5px 4px;
}

QMenu::item {
    padding: 6px 26px 6px 24px;
    border-radius: 4px;
    margin: 1px 2px;
}

QMenu::item:selected {
    background-color: #366594;
    color: #FFFFFF;
}

QMenu::item:disabled {
    color: #6B6B6B;
}

QMenu::separator {
    height: 1px;
    background: #353535;
    margin: 4px 8px;
}

QMenu::indicator {
    width: 14px;
    height: 14px;
    margin-left: 4px;
}

QMenuBar {
    background-color: #1E1E1E;
    color: #D6D6D6;
    border-bottom: 1px solid #303030;
    padding: 2px;
}

QMenuBar::item {
    background: transparent;
    padding: 4px 10px;
    border-radius: 4px;
}

QMenuBar::item:selected {
    background-color: #323232;
}

QDialog, QMessageBox {
    background-color: #1F1F1F;
    color: #E0E0E0;
}

QPushButton {
    background-color: #2D2D2D;
    color: #E2E2E2;
    border: 1px solid #404040;
    border-radius: 5px;
    padding: 6px 14px;
    min-height: 20px;
}

QPushButton:hover {
    background-color: #383838;
    border-color: #52A8F2;
}

QPushButton:pressed {
    background-color: #264F78;
}

QPushButton:disabled {
    background-color: #232323;
    color: #686868;
    border-color: #2E2E2E;
}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit, QPlainTextEdit {
    background-color: #262626;
    color: #EAEAEA;
    border: 1px solid #3D3D3D;
    border-radius: 5px;
    padding: 5px 8px;
    selection-background-color: #3B73AD;
}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #52A8F2;
}

QListView, QTreeView, QTableView {
    background-color: #222222;
    color: #E2E2E2;
    border: 1px solid #363636;
    border-radius: 5px;
    outline: none;
}

QListView::item:selected, QTreeView::item:selected {
    background-color: #2D5A88;
    color: #FFFFFF;
}

QListView::item:hover, QTreeView::item:hover {
    background-color: #2E2E2E;
}

QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}

QScrollBar::handle:vertical {
    background: #4A4A4A;
    min-height: 24px;
    border-radius: 4px;
}

QScrollBar::handle:vertical:hover {
    background: #666666;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
    height: 0px;
}

QScrollBar:horizontal {
    background: transparent;
    height: 8px;
    margin: 2px;
}

QScrollBar::handle:horizontal {
    background: #4A4A4A;
    min-width: 24px;
    border-radius: 4px;
}

QScrollBar::handle:horizontal:hover {
    background: #666666;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
    width: 0px;
}

QSlider::groove:horizontal {
    height: 4px;
    background: #3A3A3A;
    border-radius: 2px;
}

QSlider::handle:horizontal {
    background: #52A8F2;
    width: 12px;
    height: 12px;
    margin: -4px 0;
    border-radius: 6px;
}

QToolTip {
    background-color: #202020;
    color: #EAEAEA;
    border: 1px solid #444444;
    border-radius: 4px;
    padding: 4px 8px;
}

QGroupBox {
    border: 1px solid #353535;
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 10px;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    color: #B0B0B0;
}

QTabWidget::pane {
    border: 1px solid #353535;
    border-radius: 5px;
    background-color: #1F1F1F;
}

QTabBar::tab {
    background-color: #252525;
    color: #B5B5B5;
    padding: 6px 14px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    margin-right: 2px;
}

QTabBar::tab:selected {
    background-color: #323232;
    color: #FFFFFF;
    border-bottom: 2px solid #52A8F2;
}
"""


def apply_pureref_theme(app):
    """Apply PureRef-inspired dark stylesheet to the QApplication."""
    app.setStyleSheet(PUREREF_QSS)


def apply_windows_dark_titlebar(window):
    """Enable native dark title bar on Windows 10/11 when titlebar is shown."""
    if sys.platform != 'win32':
        return
    try:
        hwnd = int(window.winId())
        dwmapi = ctypes.windll.dwmapi
        value = ctypes.c_int(1)
        # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE (Win10 2004+ / Win11)
        # 19 = fallback for older Win10 builds
        for attr in (20, 19):
            res = dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
            if res == 0:
                break
    except Exception:
        pass
