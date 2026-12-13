# This file is part of PureTagRef (based on BeeRef).
# Licensed under GPLv3.

"""PureRef-style floating toolbar anchored directly above the selected text item."""

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt


FONT_SIZES = [10, 12, 14, 16, 18, 20, 24, 28, 36, 48, 64, 72]
FONT_FAMILIES = [
    'Microsoft YaHei UI',
    'Segoe UI',
    'SimSun',
    'SimHei',
    'KaiTi',
    'Consolas',
    'Arial',
]


class TextFormatBar(QtWidgets.QFrame):
    """Compact PureRef-style capsule floating right above the selected text item."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._items = []

        self.setObjectName('TextFormatBar')
        self.setStyleSheet("""
            QFrame#TextFormatBar {
                background-color: #232325;
                border: 1px solid #3C3C40;
                border-radius: 7px;
            }
            QToolButton {
                background-color: transparent;
                color: #E2E2E2;
                border: 1px solid transparent;
                border-radius: 4px;
                padding: 3px 6px;
                min-width: 24px;
                min-height: 22px;
                font-size: 13px;
            }
            QToolButton:hover {
                background-color: #343438;
            }
            QToolButton:checked {
                background-color: #2E5D8B;
                border: 1px solid #52A8F2;
                color: #FFFFFF;
            }
            QComboBox {
                background-color: #1A1A1C;
                color: #E2E2E2;
                border: 1px solid #38383C;
                border-radius: 4px;
                padding: 2px 6px;
                min-height: 20px;
                font-size: 12px;
            }
            QComboBox:hover {
                border-color: #52A8F2;
            }
            QComboBox::drop-down {
                border: none;
                width: 16px;
            }
        """)

        shadow = QtWidgets.QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(16)
        shadow.setOffset(0, 4)
        shadow.setColor(QtGui.QColor(0, 0, 0, 150))
        self.setGraphicsEffect(shadow)

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(7, 4, 7, 4)
        layout.setSpacing(3)

        # Tag mode toggle (enabled by default)
        self.btn_tag = self._make_toggle(
            '# Tag',
            '作为空间 Tag（选中后在文字上：Alt+滚轮=缩放字体 · Ctrl+滚轮=缩放半径）')
        self.btn_tag.clicked.connect(self._on_toggle_tag)
        layout.addWidget(self.btn_tag)

        layout.addWidget(self._make_sep())

        # Text color (A with underline indicator)
        self.btn_color = QtWidgets.QToolButton(self)
        self.btn_color.setText('A')
        self.btn_color.setToolTip('文字颜色')
        self.btn_color.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_color.clicked.connect(self._pick_text_color)
        layout.addWidget(self.btn_color)

        # Background fill color
        self.btn_bg = QtWidgets.QToolButton(self)
        self.btn_bg.setText('底')
        self.btn_bg.setToolTip('文本框背景颜色（默认不透明实色）')
        self.btn_bg.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_bg.clicked.connect(self._pick_bg_color)
        layout.addWidget(self.btn_bg)

        # Border toggle
        self.btn_border = self._make_toggle('□', '给文字添加 / 取消边框')
        self.btn_border.clicked.connect(lambda c: self._apply_flag('has_border', c))
        layout.addWidget(self.btn_border)

        layout.addWidget(self._make_sep())

        # B / I / U / S
        self.btn_bold = self._make_toggle('B', '加粗 (Ctrl+B)', bold=True)
        self.btn_bold.clicked.connect(lambda c: self._apply_flag('bold', c))
        layout.addWidget(self.btn_bold)

        self.btn_italic = self._make_toggle('I', '斜体 (Ctrl+I)', italic=True)
        self.btn_italic.clicked.connect(lambda c: self._apply_flag('italic', c))
        layout.addWidget(self.btn_italic)

        self.btn_underline = self._make_toggle('U', '下划线 (Ctrl+U)', underline=True)
        self.btn_underline.clicked.connect(lambda c: self._apply_flag('underline', c))
        layout.addWidget(self.btn_underline)

        self.btn_strike = self._make_toggle('S', '删除线', strikeout=True)
        self.btn_strike.clicked.connect(lambda c: self._apply_flag('strikeout', c))
        layout.addWidget(self.btn_strike)

        layout.addWidget(self._make_sep())

        # Font size dropdown
        self.size_combo = QtWidgets.QComboBox(self)
        self.size_combo.setFixedWidth(54)
        self.size_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for sz in FONT_SIZES:
            self.size_combo.addItem(str(sz), sz)
        self.size_combo.currentIndexChanged.connect(self._on_size_changed)
        layout.addWidget(self.size_combo)

        # Font family dropdown
        self.font_combo = QtWidgets.QComboBox(self)
        self.font_combo.setFixedWidth(122)
        self.font_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for fam in FONT_FAMILIES:
            self.font_combo.addItem(fam, fam)
        self.font_combo.currentIndexChanged.connect(self._on_family_changed)
        layout.addWidget(self.font_combo)

        self.hide()

    def _make_toggle(self, text, tooltip, bold=False, italic=False,
                     underline=False, strikeout=False):
        btn = QtWidgets.QToolButton(self)
        btn.setText(text)
        btn.setToolTip(tooltip)
        btn.setCheckable(True)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        f = btn.font()
        f.setBold(bold)
        f.setItalic(italic)
        f.setUnderline(underline)
        f.setStrikeOut(strikeout)
        btn.setFont(f)
        return btn

    def _make_sep(self):
        sep = QtWidgets.QFrame(self)
        sep.setFrameShape(QtWidgets.QFrame.Shape.VLine)
        sep.setFixedHeight(16)
        sep.setStyleSheet('color: #3E3E44;')
        return sep

    def sync_to_selection(self):
        """Show toolbar above selected/edited text item(s), else hide."""
        items = []
        if self.view.scene.edit_item is not None:
            items = [self.view.scene.edit_item]
        else:
            sel = self.view.scene.selectedItems(user_only=True)
            if sel and all(getattr(i, 'TYPE', None) == 'text' for i in sel):
                items = list(sel)

        self._items = items
        if not items or self.view.tag_search_overlay.isVisible():
            self.hide()
            return

        first = items[0]
        self.btn_tag.setChecked(bool(getattr(first, 'is_tag', True)))
        self.btn_bold.setChecked(bool(getattr(first, 'bold', False)))
        self.btn_italic.setChecked(bool(getattr(first, 'italic', False)))
        self.btn_underline.setChecked(bool(getattr(first, 'underline', False)))
        self.btn_strike.setChecked(bool(getattr(first, 'strikeout', False)))
        self.btn_border.setChecked(bool(getattr(first, 'has_border', False)))
        self._update_text_color_chip(getattr(first, 'text_color', '#EBEBEB'))
        self._update_bg_color_chip(getattr(first, 'bg_color', '#ff2a2a2a'))

        cur_size = int(getattr(first, 'font_size', 16))
        self.size_combo.blockSignals(True)
        idx = self.size_combo.findData(cur_size)
        if idx >= 0:
            self.size_combo.setCurrentIndex(idx)
        self.size_combo.blockSignals(False)

        cur_fam = getattr(first, 'font_family', 'Microsoft YaHei UI')
        self.font_combo.blockSignals(True)
        fidx = self.font_combo.findData(cur_fam)
        if fidx >= 0:
            self.font_combo.setCurrentIndex(fidx)
        self.font_combo.blockSignals(False)

        self.reposition()
        self.show()
        self.raise_()

    def _update_text_color_chip(self, hex_color):
        self.btn_color.setStyleSheet(f"""
            QToolButton {{
                background-color: transparent;
                color: #F0F0F0;
                border: none;
                border-bottom: 3px solid {hex_color};
                border-radius: 3px;
                padding: 2px 6px;
                font-weight: 700;
            }}
            QToolButton:hover {{
                background-color: #343438;
            }}
        """)

    def _update_bg_color_chip(self, hex_color):
        c = QtGui.QColor(hex_color or '#ff2a2a2a')
        css_rgba = f'rgba({c.red()}, {c.green()}, {c.blue()}, {c.alpha()})'
        self.btn_bg.setStyleSheet(f"""
            QToolButton {{
                background-color: {css_rgba};
                color: #E2E2E2;
                border: 1px solid #5A5A60;
                border-radius: 4px;
                padding: 2px 6px;
                font-size: 12px;
            }}
            QToolButton:hover {{
                border-color: #52A8F2;
            }}
        """)

    def reposition(self):
        """Anchor toolbar directly above the selected text box (PureRef-style)."""
        if not self._items:
            return
        self.adjustSize()
        bw, bh = self.width(), self.height()
        vw, vh = self.view.width(), self.view.height()

        # Compute union scene bounding rect of selected text item(s)
        rect = QtCore.QRectF()
        for item in self._items:
            if item.scene() is self.view.scene:
                rect = rect.united(item.sceneBoundingRect())

        if rect.isNull() or rect.isEmpty():
            x = max(10, (vw - bw) // 2)
            y = 14
            self.move(x, y)
            return

        top_center_vp = self.view.mapFromScene(QtCore.QPointF(rect.center().x(), rect.top()))
        bottom_vp = self.view.mapFromScene(QtCore.QPointF(rect.center().x(), rect.bottom()))

        x = int(top_center_vp.x() - bw / 2)
        y = int(top_center_vp.y() - bh - 12)

        # If clipped off the top edge, flip nicely below the text box
        if y < 8:
            y = int(bottom_vp.y() + 12)

        # Clamp within viewport bounds
        x = max(8, min(vw - bw - 8, x))
        y = max(8, min(vh - bh - 8, y))
        self.move(x, y)

    def _on_toggle_tag(self, checked):
        for item in self._items:
            item.is_tag = bool(checked)
            item.update()
        self.view.scene._refresh_foreground()

    def _apply_flag(self, attr, value):
        for item in self._items:
            setattr(item, attr, bool(value))
            item.apply_text_style()
        self.reposition()
        self.view.scene.update()

    def _on_size_changed(self, index):
        sz = self.size_combo.itemData(index)
        if not sz:
            return
        for item in self._items:
            item.font_size = int(sz)
            item.apply_text_style()
        self.reposition()
        self.view.scene.update()

    def _on_family_changed(self, index):
        fam = self.font_combo.itemData(index)
        if not fam:
            return
        for item in self._items:
            item.font_family = fam
            item.apply_text_style()
        self.reposition()
        self.view.scene.update()

    def _pick_text_color(self):
        if not self._items:
            return
        cur = QtGui.QColor(getattr(self._items[0], 'text_color', '#EBEBEB'))
        color = QtWidgets.QColorDialog.getColor(cur, self.view, '选择文字颜色')
        if color.isValid():
            hex_c = color.name()
            for item in self._items:
                item.text_color = hex_c
                item.apply_text_style()
            self._update_text_color_chip(hex_c)
            self.view.scene.update()

    def _pick_bg_color(self):
        if not self._items:
            return
        cur = QtGui.QColor(getattr(self._items[0], 'bg_color', '#ff2a2a2a'))
        color = QtWidgets.QColorDialog.getColor(
            cur,
            self.view,
            '选择文本框背景色（支持透明通道 Alpha）',
            options=QtWidgets.QColorDialog.ColorDialogOption.ShowAlphaChannel,
        )
        if color.isValid():
            hex_argb = color.name(QtGui.QColor.NameFormat.HexArgb)
            for item in self._items:
                item.bg_color = hex_argb
                item.apply_text_style()
            self._update_bg_color_chip(hex_argb)
            self.view.scene.update()
