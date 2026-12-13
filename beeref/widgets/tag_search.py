# This file is part of PureTagRef (based on BeeRef).
# Licensed under GPLv3.

"""PureRef-style Ctrl+F floating Tag search & canvas focus overlay."""

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from beeref.tags import search_tags


class ThumbnailButton(QtWidgets.QPushButton):
    """Clickable mini thumbnail preview inside a Tag search result row."""

    def __init__(self, image_item, parent=None):
        super().__init__(parent)
        self.image_item = image_item
        self.setFixedSize(46, 46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(getattr(image_item, 'filename', None) or '点击定位此图片')
        self.setStyleSheet("""
            QPushButton {
                background-color: #1A1A1A;
                border: 1px solid #3C3C3C;
                border-radius: 4px;
                padding: 1px;
            }
            QPushButton:hover {
                border: 1.5px solid #52A8F2;
                background-color: #2A3A4A;
            }
        """)
        pm = image_item.pixmap()
        if not pm.isNull():
            scaled = pm.scaled(
                42, 42,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.setIcon(QtGui.QIcon(scaled))
            self.setIconSize(QtCore.QSize(42, 42))


class TagResultCard(QtWidgets.QFrame):
    """A single matched Tag entry showing title, count badge, and thumbnails."""

    clicked = QtCore.pyqtSignal(object)
    image_clicked = QtCore.pyqtSignal(object, object)  # (tag, image_item)

    def __init__(self, match, selected=False, parent=None):
        super().__init__(parent)
        self.match = match
        self._selected = selected
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName('TagResultCard')

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        header = QtWidgets.QHBoxLayout()
        header.setSpacing(8)

        title = QtWidgets.QLabel(f'# {match.text}', self)
        title.setStyleSheet(
            'background: transparent; color: #EFEFEF; font-weight: 600; font-size: 13px;')
        title.setWordWrap(False)
        header.addWidget(title, 1)

        count_label = QtWidgets.QLabel(f'{len(match.images)} 张图', self)
        count_label.setStyleSheet("""
            background-color: #2B5B8A;
            color: #FFFFFF;
            border-radius: 9px;
            padding: 1px 8px;
            font-size: 11px;
            font-weight: 600;
        """)
        header.addWidget(count_label, 0)
        layout.addLayout(header)

        if match.images:
            thumbs_row = QtWidgets.QHBoxLayout()
            thumbs_row.setSpacing(5)
            max_thumbs = 7
            for img in match.images[:max_thumbs]:
                btn = ThumbnailButton(img, self)
                btn.clicked.connect(
                    lambda checked=False, t=match.tag, im=img: self.image_clicked.emit(t, im))
                thumbs_row.addWidget(btn)
            if len(match.images) > max_thumbs:
                more = QtWidgets.QLabel(f'+{len(match.images) - max_thumbs}', self)
                more.setStyleSheet(
                    'background: transparent; color: #9A9A9A; font-size: 11px; padding-left: 2px;')
                thumbs_row.addWidget(more)
            thumbs_row.addStretch(1)
            layout.addLayout(thumbs_row)

        self._apply_style()

    def set_selected(self, selected: bool):
        if self._selected != selected:
            self._selected = selected
            self._apply_style()

    def _apply_style(self):
        if self._selected:
            self.setStyleSheet("""
                QFrame#TagResultCard {
                    background-color: #2A3F55;
                    border: 1px solid #52A8F2;
                    border-radius: 6px;
                }
            """)
        else:
            self.setStyleSheet("""
                QFrame#TagResultCard {
                    background-color: #252527;
                    border: 1px solid #353538;
                    border-radius: 6px;
                }
                QFrame#TagResultCard:hover {
                    background-color: #2C2E33;
                    border: 1px solid #4C6B8A;
                }
            """)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.match)
            event.accept()
            return
        super().mousePressEvent(event)


class TagSearchOverlay(QtWidgets.QFrame):
    """Floating Ctrl+F overlay anchored at top-center of BeeGraphicsView."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.matches = []
        self.cards = []
        self.current_index = -1

        self.setObjectName('TagSearchOverlay')
        self.setStyleSheet("""
            QFrame#TagSearchOverlay {
                background-color: rgba(26, 26, 28, 244);
                border: 1px solid #444448;
                border-radius: 10px;
            }
        """)

        shadow = QtWidgets.QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 6)
        shadow.setColor(QtGui.QColor(0, 0, 0, 165))
        self.setGraphicsEffect(shadow)

        main_layout = QtWidgets.QVBoxLayout(self)
        main_layout.setContentsMargins(12, 10, 12, 10)
        main_layout.setSpacing(8)

        # Search bar row
        top_row = QtWidgets.QHBoxLayout()
        top_row.setSpacing(6)

        self.search_input = QtWidgets.QLineEdit(self)
        self.search_input.setPlaceholderText('搜索文字 Tag...  (↑↓ 切换 · Enter 定位 · Shift+Enter 选中整组 · Esc 关闭)')
        self.search_input.setStyleSheet("""
            QLineEdit {
                background-color: #1E1E20;
                color: #F0F0F0;
                border: 1px solid #4A4A50;
                border-radius: 6px;
                padding: 7px 10px;
                font-size: 13px;
            }
            QLineEdit:focus {
                border-color: #52A8F2;
            }
        """)
        self.search_input.textChanged.connect(self.refresh_results)
        self.search_input.installEventFilter(self)
        top_row.addWidget(self.search_input, 1)

        close_btn = QtWidgets.QPushButton('✕', self)
        close_btn.setFixedSize(30, 30)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: none;
                color: #9E9E9E;
                font-size: 14px;
                border-radius: 5px;
            }
            QPushButton:hover {
                background-color: #363638;
                color: #FFFFFF;
            }
        """)
        close_btn.clicked.connect(self.close_overlay)
        top_row.addWidget(close_btn)
        main_layout.addLayout(top_row)

        # Scrollable list of matched Tag cards
        self.scroll_area = QtWidgets.QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.scroll_area.setStyleSheet('background: transparent;')
        self.scroll_area.setMaximumHeight(340)

        self.results_container = QtWidgets.QWidget(self.scroll_area)
        self.results_container.setStyleSheet('background: transparent;')
        self.results_layout = QtWidgets.QVBoxLayout(self.results_container)
        self.results_layout.setContentsMargins(0, 0, 2, 0)
        self.results_layout.setSpacing(6)
        self.results_layout.addStretch(1)
        self.scroll_area.setWidget(self.results_container)
        main_layout.addWidget(self.scroll_area)

        # Footer controls: default/unified radius & show all links toggle
        footer = QtWidgets.QHBoxLayout()
        footer.setSpacing(6)

        dist_lbl = QtWidgets.QLabel('半径:', self)
        dist_lbl.setStyleSheet('background: transparent; color: #9E9E9E; font-size: 12px;')
        footer.addWidget(dist_lbl)

        self.dist_spin = QtWidgets.QSpinBox(self)
        self.dist_spin.setRange(120, 50000)
        self.dist_spin.setSingleStep(300)
        self.dist_spin.setToolTip('设置默认 Tag 吸附半径（点击右侧按钮可一键应用到当前所有 Tag）')
        self.dist_spin.setFixedWidth(84)
        self.dist_spin.valueChanged.connect(self._on_distance_changed)
        footer.addWidget(self.dist_spin)

        apply_all_btn = QtWidgets.QPushButton('应用到全部Tag', self)
        apply_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_all_btn.setToolTip('将画布上所有已有 Tag 的半径统一设为左侧数值，并作为新建文字的默认半径')
        apply_all_btn.setStyleSheet("""
            QPushButton {
                background-color: #2B4B6B;
                color: #EAEAEA;
                border: 1px solid #3D6B99;
                border-radius: 4px;
                padding: 3px 8px;
                font-size: 11px;
                min-height: 16px;
            }
            QPushButton:hover {
                background-color: #366594;
                border-color: #52A8F2;
            }
        """)
        apply_all_btn.clicked.connect(self._on_apply_all_radius)
        footer.addWidget(apply_all_btn)

        self.show_links_cb = QtWidgets.QCheckBox('全部连线', self)
        self.show_links_cb.setStyleSheet('background: transparent; color: #BDBDBD; font-size: 12px;')
        self.show_links_cb.toggled.connect(self._on_toggle_all_links)
        footer.addWidget(self.show_links_cb)

        footer.addStretch(1)

        self.status_lbl = QtWidgets.QLabel('', self)
        self.status_lbl.setStyleSheet('background: transparent; color: #8A8A8A; font-size: 11px;')
        footer.addWidget(self.status_lbl)

        main_layout.addLayout(footer)
        self.hide()

    def open_overlay(self):
        # Sync controls with current settings
        dist = int(self.view.settings.valueOrDefault('Tags/default_radius'))
        self.dist_spin.blockSignals(True)
        self.dist_spin.setValue(dist)
        self.dist_spin.blockSignals(False)

        self.show_links_cb.blockSignals(True)
        self.show_links_cb.setChecked(bool(self.view.scene.show_all_tag_links))
        self.show_links_cb.blockSignals(False)

        self.reposition()
        self.show()
        self.raise_()
        self.search_input.setFocus()
        self.search_input.selectAll()
        self.refresh_results()

    def close_overlay(self):
        self.hide()
        self.view.setFocus()

    def reposition(self):
        parent_w = self.view.width()
        w = min(540, max(320, parent_w - 40))
        self.setFixedWidth(w)
        self.adjustSize()
        x = max(10, (parent_w - w) // 2)
        self.move(x, 14)

    def _on_distance_changed(self, value):
        self.view.settings.setValue('Tags/default_radius', int(value))

    def _on_apply_all_radius(self):
        self.view.apply_radius_to_all_tags(self.dist_spin.value())
        self.refresh_results()

    def _on_toggle_all_links(self, checked):
        self.view.scene.show_all_tag_links = bool(checked)
        self.view.settings.setValue('Tags/show_all_links', bool(checked))
        self.view.scene.update()

    def _clear_cards(self):
        while self.results_layout.count():
            item = self.results_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.cards = []

    def refresh_results(self):
        self._clear_cards()
        query = self.search_input.text()
        self.matches = search_tags(self.view.scene, query)

        if not self.matches:
            empty = QtWidgets.QLabel(
                '未找到匹配的文字 Tag（按 Ctrl+T 在画布上添加 Tag）', self)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(
                'background: transparent; color: #888888; padding: 18px 8px; font-size: 12px;')
            self.results_layout.addWidget(empty)
            self.results_layout.addStretch(1)
            self.current_index = -1
            self.status_lbl.setText('0 个 Tag')
            self.scroll_area.setFixedHeight(64)
            self.adjustSize()
            return

        self.current_index = 0
        for idx, match in enumerate(self.matches):
            card = TagResultCard(match, selected=(idx == 0), parent=self.results_container)
            card.clicked.connect(lambda m=match: self._focus_match(m, select_group=False))
            card.image_clicked.connect(self._focus_single_image)
            self.results_layout.addWidget(card)
            self.cards.append(card)
        self.results_layout.addStretch(1)

        total_imgs = sum(len(m.images) for m in self.matches)
        self.status_lbl.setText(f'{len(self.matches)} 个 Tag · {total_imgs} 张关联图')

        # Dynamic height so short result lists stay compact
        est_height = sum(100 if m.images else 46 for m in self.matches[:4]) + 14
        self.scroll_area.setFixedHeight(min(340, max(72, est_height)))
        self.adjustSize()

    def _set_selected_index(self, new_index: int):
        if not self.cards:
            return
        new_index = max(0, min(len(self.cards) - 1, new_index))
        if 0 <= self.current_index < len(self.cards):
            self.cards[self.current_index].set_selected(False)
        self.current_index = new_index
        self.cards[self.current_index].set_selected(True)
        self.scroll_area.ensureWidgetVisible(self.cards[self.current_index])

    def _focus_match(self, match, select_group=False):
        if select_group:
            self.view.scene.select_tag_group(match.tag)
        self.view.smooth_focus_rect(
            match.group_rect,
            focus_tag=match.tag,
            highlight_items=match.images,
        )
        self.close_overlay()

    def _focus_single_image(self, tag, image_item):
        self.view.smooth_focus_rect(
            image_item.sceneBoundingRect(),
            focus_tag=tag,
            highlight_items=[image_item],
        )
        self.close_overlay()

    def eventFilter(self, obj, event):
        if obj is self.search_input and event.type() == QtCore.QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.close_overlay()
                return True
            if key == Qt.Key.Key_Down:
                self._set_selected_index(self.current_index + 1)
                return True
            if key == Qt.Key.Key_Up:
                self._set_selected_index(self.current_index - 1)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if 0 <= self.current_index < len(self.matches):
                    select_grp = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                    self._focus_match(self.matches[self.current_index], select_group=select_grp)
                return True
        return super().eventFilter(obj, event)
