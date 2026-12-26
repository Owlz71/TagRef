# This file is part of BeeRef.
#
# BeeRef is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# BeeRef is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with BeeRef.  If not, see <https://www.gnu.org/licenses/>.

import logging
import os.path

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from beeref.assets import BeeAssets
from beeref.config import BeeSettings
from beeref.fileio.asset_store import get_board_preview_pixmap
from beeref.main_controls import MainControlsMixin
from beeref.widgets.doc_tag_popover import FlowLayout


logger = logging.getLogger(__name__)


class RecentFilesModel(QtCore.QAbstractListModel):
    """An entry in the 'Recent Files' list (kept for API compatibility)."""

    def __init__(self, files):
        super().__init__()
        self.files = files

    def rowCount(self, parent):
        return len(self.files)

    def data(self, index, role):
        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            return os.path.basename(self.files[index.row()])
        if role == QtCore.Qt.ItemDataRole.FontRole:
            font = QtGui.QFont()
            font.setUnderline(True)
            return font


class RecentFilesView(QtWidgets.QListView):
    """Legacy list view kept for compatibility with existing unit tests."""

    def __init__(self, parent, view, files=None):
        super().__init__(parent)
        self.view = view
        self.files = files or []
        self.clicked.connect(self.on_clicked)
        self.setModel(RecentFilesModel(self.files))
        self.setMouseTracking(True)

    def on_clicked(self, index):
        self.view.open_from_file(self.files[index.row()])

    def update_files(self, files):
        self.files = files
        self.model().files = files
        self.reset()

    def sizeHint(self):
        size = QtCore.QSize()
        height = sum(
            (self.sizeHintForRow(i) + 2) for i in range(len(self.files)))
        width = max(
            (self.sizeHintForColumn(i) for i in range(len(self.files))),
            default=0)
        size.setHeight(height)
        size.setWidth(width + 2)
        return size

    def mouseMoveEvent(self, event):
        index = self.indexAt(
            QtCore.QPoint(int(event.position().x()),
                          int(event.position().y())))
        if index.isValid():
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)


def _rounded_pixmap(pm: QtGui.QPixmap, w: int, h: int, radius: int = 6) -> QtGui.QPixmap:
    """Scale pm to fill (w, h) and clip with smooth rounded corners."""
    out = QtGui.QPixmap(w, h)
    out.fill(Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(out)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, True)

    path = QtGui.QPainterPath()
    path.addRoundedRect(QtCore.QRectF(0, 0, w, h), radius, radius)
    painter.setClipPath(path)

    scaled = pm.scaled(
        w, h,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = (w - scaled.width()) // 2
    y = (h - scaled.height()) // 2
    painter.drawPixmap(x, y, scaled)
    painter.end()
    return out


class RecentFileCard(QtWidgets.QFrame):
    """Photoshop-style recent file card showing a board thumbnail preview and filename."""

    clicked = QtCore.pyqtSignal(str)

    THUMB_W = 136
    THUMB_H = 92

    def __init__(self, filepath: str, parent=None):
        super().__init__(parent)
        self.filepath = filepath
        self.setObjectName('RecentFileCard')
        self.setFixedSize(self.THUMB_W + 16, self.THUMB_H + 44)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(filepath)

        self.setStyleSheet("""
            QFrame#RecentFileCard {
                background-color: #1A1B1E;
                border: 1px solid #303238;
                border-radius: 8px;
            }
            QFrame#RecentFileCard:hover {
                background-color: #222831;
                border: 1px solid #52A8F2;
            }
        """)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 7)
        layout.setSpacing(6)

        thumb_lbl = QtWidgets.QLabel(self)
        thumb_lbl.setFixedSize(self.THUMB_W, self.THUMB_H)
        thumb_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb_lbl.setStyleSheet(
            'background-color: #141416; border: 1px solid #282A30; border-radius: 6px;')

        preview = get_board_preview_pixmap(filepath, width=272, height=184)
        if not preview.isNull():
            thumb_lbl.setPixmap(_rounded_pixmap(preview, self.THUMB_W, self.THUMB_H, radius=5))
        else:
            logo_pm = BeeAssets().logo.pixmap(36, 36)
            thumb_lbl.setPixmap(logo_pm)
        layout.addWidget(thumb_lbl, 0, Qt.AlignmentFlag.AlignHCenter)

        name = os.path.basename(filepath)
        name_lbl = QtWidgets.QLabel(self)
        name_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name_lbl.setStyleSheet(
            'background: transparent; color: #DCDCE0; font-size: 12px;')
        fm = QtGui.QFontMetrics(name_lbl.font())
        elided = fm.elidedText(name, Qt.TextElideMode.ElideMiddle, self.THUMB_W)
        name_lbl.setText(elided)
        layout.addWidget(name_lbl)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.filepath)
            event.accept()
            return
        super().mousePressEvent(event)


class WelcomeOverlay(MainControlsMixin, QtWidgets.QWidget):
    """Centered Photoshop-style home screen displayed when the canvas is empty."""

    txt = """
        <div style="color:#9E9E9E; line-height:1.85; font-size:13px;">
            <p style="margin:0 0 6px 0;">拖入图片 / <span style="color:#52A8F2;">.trf</span> / <span style="color:#52A8F2;">.pur</span> 或粘贴 (<span style="color:#52A8F2;">Ctrl+V</span>) 到此画布</p>
            <p style="margin:0 0 6px 0;">按 <span style="color:#52A8F2;">T</span> 直接输入文字 Tag，图片放近后自动就近关联</p>
            <p style="margin:0 0 6px 0;">按 <span style="color:#52A8F2;">Ctrl+D</span> 切换文档标签模式（右键图片打标写备注）</p>
            <p style="margin:0;">按 <span style="color:#52A8F2;">Space</span> 缩放/恢复视野 · 按 <span style="color:#52A8F2;">Ctrl+F</span> 秒搜 Tag 定位</p>
        </div>
    """

    def __init__(self, parent):
        super().__init__(parent)
        self.control_target = parent
        self.setAutoFillBackground(True)
        self.setStyleSheet('background-color: #161618;')
        self.init_main_controls(main_window=parent.parent)

        # Hidden legacy RecentFilesView kept solely for existing unit test compatibility
        self.files_view = RecentFilesView(self, parent)
        self.files_view.hide()

        # Centered dark PureRef-style home card
        self.center_card = QtWidgets.QFrame(self)
        self.center_card.setObjectName('WelcomeCenterCard')
        self.center_card.setStyleSheet("""
            QFrame#WelcomeCenterCard {
                background-color: #212226;
                border: 1px solid #32343A;
                border-radius: 14px;
            }
        """)
        self.center_card.setMaximumWidth(920)
        self.center_card.setMinimumWidth(420)

        card_layout = QtWidgets.QHBoxLayout(self.center_card)
        card_layout.setContentsMargins(28, 26, 28, 26)
        card_layout.setSpacing(26)

        # Left panel: Recent Files thumbnail grid
        self.files_widget = QtWidgets.QWidget(self.center_card)
        self.files_widget.setStyleSheet('background: transparent;')
        left_layout = QtWidgets.QVBoxLayout(self.files_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(12)

        recent_title = QtWidgets.QLabel('最近文件', self.files_widget)
        recent_title.setStyleSheet(
            'background: transparent; color: #E4E4E8; font-size: 15px; font-weight: 600;')
        left_layout.addWidget(recent_title)

        self.recent_scroll = QtWidgets.QScrollArea(self.files_widget)
        self.recent_scroll.setWidgetResizable(True)
        self.recent_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.recent_scroll.setStyleSheet('background: transparent;')
        self.recent_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.recent_scroll.setMinimumWidth(332)
        self.recent_scroll.setMaximumHeight(320)

        self.recent_grid_host = QtWidgets.QWidget(self.recent_scroll)
        self.recent_grid_host.setStyleSheet('background: transparent;')
        self.recent_flow = FlowLayout(self.recent_grid_host, margin=0, h_spacing=12, v_spacing=12)
        self.recent_scroll.setWidget(self.recent_grid_host)
        left_layout.addWidget(self.recent_scroll, 0)
        left_layout.addStretch(1)

        self.files_widget.hide()
        card_layout.addWidget(self.files_widget, 3)

        # Subtle vertical divider (shown only when recent files exist)
        self.divider = QtWidgets.QFrame(self.center_card)
        self.divider.setFixedWidth(1)
        self.divider.setStyleSheet('background-color: #32343A;')
        self.divider.hide()
        card_layout.addWidget(self.divider)

        # Right panel: TagRef logo + title + quick guide
        self.info_widget = QtWidgets.QWidget(self.center_card)
        self.info_widget.setStyleSheet('background: transparent;')
        right_layout = QtWidgets.QVBoxLayout(self.info_widget)
        right_layout.setContentsMargins(0, 4, 0, 4)
        right_layout.setSpacing(14)
        right_layout.addStretch(1)

        brand_row = QtWidgets.QHBoxLayout()
        brand_row.setSpacing(10)
        brand_row.addStretch(1)
        logo_lbl = QtWidgets.QLabel(self.info_widget)
        logo_lbl.setStyleSheet('background: transparent;')
        logo_lbl.setPixmap(BeeAssets().logo.pixmap(36, 36))
        brand_row.addWidget(logo_lbl)

        title_lbl = QtWidgets.QLabel('TagRef', self.info_widget)
        title_lbl.setStyleSheet(
            'background: transparent; color: #EAEAEF; font-size: 20px; font-weight: 600;')
        brand_row.addWidget(title_lbl)
        brand_row.addStretch(1)
        right_layout.addLayout(brand_row)

        self.label = QtWidgets.QLabel(self.txt, self.info_widget)
        self.label.setStyleSheet('background: transparent;')
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setWordWrap(True)
        right_layout.addWidget(self.label)

        open_btn = QtWidgets.QPushButton('打开文件... (Ctrl+O)', self.info_widget)
        open_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.setStyleSheet("""
            QPushButton {
                background-color: #2A2C32;
                color: #D8DCE4;
                border: 1px solid #3D414B;
                border-radius: 6px;
                padding: 6px 14px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #2B4B6B;
                border-color: #52A8F2;
                color: #FFFFFF;
            }
        """)
        open_btn.clicked.connect(lambda: self.control_target.on_action_open())

        new_win_btn = QtWidgets.QPushButton('新建窗口 (Ctrl+Shift+N)', self.info_widget)
        new_win_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        new_win_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_win_btn.setToolTip('打开一个新的独立 TagRef 窗口')
        new_win_btn.setStyleSheet("""
            QPushButton {
                background-color: #243344;
                color: #DCEBFF;
                border: 1px solid #41688F;
                border-radius: 6px;
                padding: 6px 14px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #2F557A;
                border-color: #52A8F2;
                color: #FFFFFF;
            }
        """)
        new_win_btn.clicked.connect(lambda: self.control_target.on_action_new_window())

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)
        btn_row.addWidget(open_btn)
        btn_row.addWidget(new_win_btn)
        btn_row.addStretch(1)
        right_layout.addLayout(btn_row)

        self.open_btn = open_btn
        self.new_win_btn = new_win_btn
        self.info_widget.setMinimumWidth(330)

        right_layout.addStretch(1)
        card_layout.addWidget(self.info_widget, 2)

        # Center the card horizontally & vertically inside the full overlay
        outer_v = QtWidgets.QVBoxLayout(self)
        outer_v.setContentsMargins(32, 32, 32, 32)
        outer_v.addStretch(1)
        outer_h = QtWidgets.QHBoxLayout()
        outer_h.addStretch(1)
        outer_h.addWidget(self.center_card)
        outer_h.addStretch(1)
        outer_v.addLayout(outer_h)
        outer_v.addStretch(1)

    def _rebuild_recent_cards(self, files):
        self.recent_flow.clear_widgets()
        for fpath in files[:8]:
            card = RecentFileCard(fpath, self.recent_grid_host)
            card.clicked.connect(self.control_target.open_from_file)
            card.ensurePolished()
            card.adjustSize()
            card.show()
            self.recent_flow.addWidget(card)

        if files:
            self.files_widget.show()
            self.divider.show()
            card_w = RecentFileCard.THUMB_W + 16
            card_h = RecentFileCard.THUMB_H + 44
            cols = min(3, max(2, len(files)))
            # Extra 16px prevents accidental wrap from scrollbar/subpixel rounding
            grid_w = cols * card_w + (cols - 1) * 12 + 16
            scroll_w = min(508, max(340, grid_w))
            self.recent_scroll.setFixedWidth(scroll_w)
            rows = (min(len(files), 8) + cols - 1) // cols
            content_h = self.recent_flow.heightForWidth(scroll_w - 8)
            est_h = rows * card_h + max(0, rows - 1) * 12 + 8
            final_h = max(est_h, content_h + 4)
            self.recent_grid_host.setMinimumHeight(final_h)
            self.recent_scroll.setFixedHeight(min(340, max(146, final_h)))
            self.center_card.setFixedWidth(min(960, scroll_w + 430))
            self.recent_flow.invalidate()
            self.recent_flow.activate()
            self.recent_grid_host.updateGeometry()
            # Force immediate FlowLayout placement even when host size didn't change
            host_w = max(scroll_w - 2, self.recent_scroll.viewport().width())
            self.recent_flow.setGeometry(QtCore.QRect(0, 0, host_w, final_h))
        else:
            self.files_widget.hide()
            self.divider.hide()
            self.center_card.setFixedWidth(480)

    def show(self):
        files = BeeSettings().get_recent_files(existing_only=True)
        self.files_view.update_files(files)
        self._rebuild_recent_cards(files)
        super().show()
        if files:
            self.recent_flow.invalidate()
            self.recent_flow.activate()
            vp = self.recent_scroll.viewport()
            w = max(vp.width(), self.recent_scroll.width() - 2)
            h = max(self.recent_grid_host.height(), self.recent_flow.heightForWidth(w))
            self.recent_flow.setGeometry(QtCore.QRect(0, 0, w, h))
        if (hasattr(self.control_target, 'doc_tag_mode_badge')
                and self.control_target.doc_tag_mode_badge.isVisible()):
            self.control_target.doc_tag_mode_badge.raise_()

    def disable_mouse_events(self):
        self.files_view.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.center_card.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def enable_mouse_events(self):
        self.files_view.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            on=False)
        self.center_card.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            on=False)
        self.label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            on=False)

    def mousePressEvent(self, event):
        if self.mousePressEventMainControls(event):
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.mouseMoveEventMainControls(event):
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.mouseReleaseEventMainControls(event):
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self.keyPressEventMainControls(event):
            return
        if (event.modifiers() == Qt.KeyboardModifier.NoModifier
                and event.key() == Qt.Key.Key_T):
            self.control_target.on_action_insert_text()
            event.accept()
            return
        super().keyPressEvent(event)
