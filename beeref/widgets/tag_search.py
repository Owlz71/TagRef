# This file is part of PureTagRef (based on BeeRef).
# Licensed under GPLv3.

"""PureRef-style Ctrl+F floating Tag search & canvas focus overlay.

Supports both:
- Spatial Tag Mode (default): proximity radius tags on the canvas.
- Document Tag Mode: per-image manual tags (with FlowLayout quick filter pills)
  and freeform notes/descriptions.
"""

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from beeref.tags import (
    DocImageMatch,
    DocTagGroupMatch,
    get_scene_doc_tag_counts,
    search_doc_tags,
    search_tags,
)
from beeref.widgets.doc_tag_popover import FlowLayout


class ThumbnailButton(QtWidgets.QPushButton):
    """Clickable mini thumbnail preview inside a Tag search result row."""

    def __init__(self, image_item, parent=None):
        super().__init__(parent)
        self.image_item = image_item
        self.setFixedSize(46, 46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        tip = getattr(image_item, 'filename', None) or '点击定位此图片'
        note = str(getattr(image_item, 'doc_note', '') or '').strip()
        if note:
            tip = f'{tip}\n备注：{note[:120]}'
        self.setToolTip(tip)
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
    image_clicked = QtCore.pyqtSignal(object, object)  # (tag_or_none, image_item)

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

        label_text = (
            match.tag_name if isinstance(match, DocTagGroupMatch) else match.text
        )
        focus_tag = None if isinstance(match, DocTagGroupMatch) else match.tag

        title = QtWidgets.QLabel(f'# {label_text}', self)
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
            max_thumbs = 8
            for img in match.images[:max_thumbs]:
                btn = ThumbnailButton(img, self)
                btn.clicked.connect(
                    lambda checked=False, t=focus_tag, im=img: self.image_clicked.emit(t, im))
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


class DocImageResultCard(QtWidgets.QFrame):
    """Result card for an image matched by its note/description or multi-tag query."""

    clicked = QtCore.pyqtSignal(object)

    def __init__(self, match: DocImageMatch, selected=False, parent=None):
        super().__init__(parent)
        self.match = match
        self._selected = selected
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName('DocImageResultCard')

        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(10)

        thumb = ThumbnailButton(match.image, self)
        thumb.clicked.connect(lambda checked=False: self.clicked.emit(self.match))
        row.addWidget(thumb, 0, Qt.AlignmentFlag.AlignTop)

        info = QtWidgets.QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(4)

        if match.tags:
            tags_str = '  '.join(f'#{t}' for t in match.tags[:6])
            if len(match.tags) > 6:
                tags_str += f'  +{len(match.tags) - 6}'
            tags_lbl = QtWidgets.QLabel(tags_str, self)
            tags_lbl.setStyleSheet(
                'background: transparent; color: #7FC4FA; font-size: 12px; font-weight: 600;')
            tags_lbl.setWordWrap(True)
            info.addWidget(tags_lbl)

        if match.note:
            snippet = match.note.replace('\n', ' ')
            if len(snippet) > 90:
                snippet = snippet[:90] + '…'
            note_lbl = QtWidgets.QLabel(f'备注：{snippet}', self)
            note_lbl.setStyleSheet(
                'background: transparent; color: #D4D4D8; font-size: 12px;')
            note_lbl.setWordWrap(True)
            info.addWidget(note_lbl)

        row.addLayout(info, 1)
        self._apply_style()

    def set_selected(self, selected: bool):
        if self._selected != selected:
            self._selected = selected
            self._apply_style()

    def _apply_style(self):
        if self._selected:
            self.setStyleSheet("""
                QFrame#DocImageResultCard {
                    background-color: #2A3F55;
                    border: 1px solid #52A8F2;
                    border-radius: 6px;
                }
            """)
        else:
            self.setStyleSheet("""
                QFrame#DocImageResultCard {
                    background-color: #252527;
                    border: 1px solid #353538;
                    border-radius: 6px;
                }
                QFrame#DocImageResultCard:hover {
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

        # Quick-filter tag pills bar (Document Tag Mode only)
        self.doc_pills_container = QtWidgets.QWidget(self)
        self.doc_pills_container.setStyleSheet('background: transparent;')
        self.doc_pills_flow = FlowLayout(self.doc_pills_container, margin=0, h_spacing=6, v_spacing=5)
        self.doc_pills_container.hide()
        main_layout.addWidget(self.doc_pills_container)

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

        # Footer controls: default/unified radius & show all links toggle (spatial mode only)
        footer = QtWidgets.QHBoxLayout()
        footer.setSpacing(6)

        self.dist_lbl = QtWidgets.QLabel('半径:', self)
        self.dist_lbl.setStyleSheet('background: transparent; color: #9E9E9E; font-size: 12px;')
        footer.addWidget(self.dist_lbl)

        self.dist_spin = QtWidgets.QSpinBox(self)
        self.dist_spin.setRange(120, 50000)
        self.dist_spin.setSingleStep(300)
        self.dist_spin.setToolTip('设置默认 Tag 吸附半径（点击右侧按钮可一键应用到当前所有 Tag）')
        self.dist_spin.setFixedWidth(84)
        self.dist_spin.valueChanged.connect(self._on_distance_changed)
        footer.addWidget(self.dist_spin)

        self.apply_all_btn = QtWidgets.QPushButton('应用到全部Tag', self)
        self.apply_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_all_btn.setToolTip('将画布上所有已有 Tag 的半径统一设为左侧数值，并作为新建文字的默认半径')
        self.apply_all_btn.setStyleSheet("""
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
        self.apply_all_btn.clicked.connect(self._on_apply_all_radius)
        footer.addWidget(self.apply_all_btn)

        self.show_links_cb = QtWidgets.QCheckBox('全部连线', self)
        self.show_links_cb.setStyleSheet('background: transparent; color: #BDBDBD; font-size: 12px;')
        self.show_links_cb.toggled.connect(self._on_toggle_all_links)
        footer.addWidget(self.show_links_cb)

        self.doc_mode_hint_lbl = QtWidgets.QLabel('通用搜索（含图片标签、备注与画布文字 Tag）', self)
        self.doc_mode_hint_lbl.setStyleSheet(
            'background: transparent; color: #7BB8EC; font-size: 11px;')
        self.doc_mode_hint_lbl.hide()
        footer.addWidget(self.doc_mode_hint_lbl)

        footer.addStretch(1)

        self.status_lbl = QtWidgets.QLabel('', self)
        self.status_lbl.setStyleSheet('background: transparent; color: #8A8A8A; font-size: 11px;')
        footer.addWidget(self.status_lbl)

        main_layout.addLayout(footer)
        self.hide()

    def _is_doc_mode(self) -> bool:
        return bool(getattr(self.view.scene, 'doc_tag_mode', False))

    def _sync_mode_ui(self):
        doc_mode = self._is_doc_mode()
        for w in (self.dist_lbl, self.dist_spin, self.apply_all_btn, self.show_links_cb):
            w.setVisible(not doc_mode)
        self.doc_mode_hint_lbl.setVisible(doc_mode)

        self.search_input.setPlaceholderText(
            '搜索全部 Tag / 备注描述...  (↑↓ 切换 · Enter 定位 · Shift+Enter 选中整组 · Esc 关闭)')

    def open_overlay(self, preserve_selection: bool = False):
        self._sync_mode_ui()
        if not self._is_doc_mode():
            dist = int(self.view.settings.valueOrDefault('Tags/default_radius'))
            self.dist_spin.blockSignals(True)
            self.dist_spin.setValue(dist)
            self.dist_spin.blockSignals(False)

            self.show_links_cb.blockSignals(True)
            self.show_links_cb.setChecked(bool(self.view.scene.show_all_tag_links))
            self.show_links_cb.blockSignals(False)

        prev_idx = self.current_index if preserve_selection else -1
        self.reposition()
        self.show()
        self.raise_()
        self.search_input.setFocus()
        if not preserve_selection:
            self.search_input.selectAll()
        self.refresh_results()
        if preserve_selection and 0 <= prev_idx < len(self.cards):
            self._set_selected_index(prev_idx)

    def close_overlay(self):
        self.hide()
        self.view.setFocus()

    def reposition(self):
        parent_w = self.view.width()
        w = min(560, max(320, parent_w - 40))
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

    def _on_doc_pill_clicked(self, tag_name: str):
        cur = self.search_input.text().strip()
        if cur.lower() == tag_name.lower():
            self.search_input.clear()
        else:
            self.search_input.setText(tag_name)
        self.search_input.setFocus()

    def _rebuild_doc_pills(self, query: str):
        self.doc_pills_flow.clear_widgets()
        tag_counts = get_scene_doc_tag_counts(self.view.scene)
        if not tag_counts:
            self.doc_pills_container.hide()
            return

        q_lower = (query or '').strip().lower()
        for tag_name, count in tag_counts[:24]:
            is_cur = (q_lower == tag_name.lower())
            btn = QtWidgets.QPushButton(f'# {tag_name} ({count})', self.doc_pills_container)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if is_cur:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #2B5B8A;
                        color: #FFFFFF;
                        border: 1px solid #52A8F2;
                        border-radius: 10px;
                        padding: 2px 9px;
                        font-size: 11px;
                        min-height: 18px;
                    }
                """)
            else:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #23252A;
                        color: #C8CDD6;
                        border: 1px solid #3A3D46;
                        border-radius: 10px;
                        padding: 2px 9px;
                        font-size: 11px;
                        min-height: 18px;
                    }
                    QPushButton:hover {
                        background-color: #2E3B4B;
                        border-color: #52A8F2;
                        color: #FFFFFF;
                    }
                """)
            btn.clicked.connect(lambda checked=False, t=tag_name: self._on_doc_pill_clicked(t))
            btn.ensurePolished()
            btn.adjustSize()
            btn.show()
            self.doc_pills_flow.addWidget(btn)

        self.doc_pills_container.show()
        pills_w = max(280, self.width() - 24)
        ph = self.doc_pills_flow.heightForWidth(pills_w)
        self.doc_pills_container.setFixedHeight(max(24, ph))
        self.doc_pills_container.updateGeometry()

    def _clear_cards(self):
        while self.results_layout.count():
            item = self.results_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.cards = []

    def _add_section_header(self, text: str):
        sep_lbl = QtWidgets.QLabel(text, self.results_container)
        sep_lbl.setStyleSheet(
            'background: transparent; color: #8E949F; font-size: 11px; padding: 4px 2px 0px 2px;')
        self.results_layout.addWidget(sep_lbl)

    def refresh_results(self):
        self._sync_mode_ui()
        self._clear_cards()
        query = self.search_input.text()
        self._refresh_unified_results(query)

    def _refresh_unified_results(self, query: str):
        """Universal search across BOTH spatial canvas Tags and Document Tags/Notes."""
        doc_mode = self._is_doc_mode()
        self._rebuild_doc_pills(query)

        spatial_matches = search_tags(self.view.scene, query)
        doc_tag_groups, doc_image_matches = search_doc_tags(self.view.scene, query)

        # Build ordered sections (current mode's primary tag type first)
        if doc_mode:
            sections = [
                ('doc_tags', '图片文档标签', doc_tag_groups),
                ('doc_notes', '备注 / 描述匹配的图片', doc_image_matches),
                ('spatial', '画布文字 Tag', spatial_matches),
            ]
        else:
            sections = [
                ('spatial', '画布文字 Tag', spatial_matches),
                ('doc_tags', '图片文档标签', doc_tag_groups),
                ('doc_notes', '备注 / 描述匹配的图片', doc_image_matches),
            ]

        non_empty_sections = [(k, title, items) for k, title, items in sections if items]
        self.matches = []
        for _, _, items in non_empty_sections:
            self.matches.extend(items)

        if not self.matches:
            empty = QtWidgets.QLabel(
                '未找到匹配的 Tag 或备注（按 T 添加画布 Tag，或在文档模式下右键图片打标）', self)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(
                'background: transparent; color: #888888; padding: 18px 8px; font-size: 12px;')
            self.results_layout.addWidget(empty)
            self.results_layout.addStretch(1)
            self.current_index = -1
            self.status_lbl.setText('0 条匹配')
            self.scroll_area.setFixedHeight(64)
            self.adjustSize()
            return

        show_headers = len(non_empty_sections) > 1
        self.current_index = 0
        idx = 0
        for sec_key, sec_title, items in non_empty_sections:
            if show_headers:
                self._add_section_header(sec_title)
            for match in items:
                if sec_key == 'doc_notes':
                    card = DocImageResultCard(
                        match, selected=(idx == 0), parent=self.results_container)
                    card.clicked.connect(lambda m=match: self._focus_match(m, select_group=False))
                else:
                    card = TagResultCard(
                        match, selected=(idx == 0), parent=self.results_container)
                    card.clicked.connect(lambda m=match: self._focus_match(m, select_group=False))
                    card.image_clicked.connect(self._focus_single_image)
                self.results_layout.addWidget(card)
                self.cards.append(card)
                idx += 1

        self.results_layout.addStretch(1)

        total_tags = len(spatial_matches) + len(doc_tag_groups)
        unique_imgs = set()
        for m in spatial_matches:
            unique_imgs.update(m.images)
        for g in doc_tag_groups:
            unique_imgs.update(g.images)
        for im in doc_image_matches:
            unique_imgs.add(im.image)
        self.status_lbl.setText(f'{total_tags} 个 Tag · {len(unique_imgs)} 张匹配图')

        est_height = 0
        for sec_key, _, items in non_empty_sections:
            if show_headers:
                est_height += 24
            for m in items[:3]:
                if sec_key == 'doc_notes':
                    est_height += 72
                else:
                    est_height += 100 if m.images else 46
        est_height += 16
        self.scroll_area.setFixedHeight(min(340, max(76, est_height)))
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
        if isinstance(match, DocImageMatch):
            if select_group:
                self.view.scene.deselect_all_items()
                match.image.setSelected(True)
            self.view.smooth_focus_rect(
                match.image.sceneBoundingRect(),
                focus_tag=None,
                highlight_items=[match.image],
            )
            self.close_overlay()
            return

        if isinstance(match, DocTagGroupMatch):
            if select_group:
                self.view.scene.deselect_all_items()
                for im in match.images:
                    im.setSelected(True)
            self.view.smooth_focus_rect(
                match.group_rect,
                focus_tag=None,
                highlight_items=match.images,
            )
            self.close_overlay()
            return

        # Spatial TagSearchMatch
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

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.view.scene.clear_focus_highlight()
            self.close_overlay()
            event.accept()
            return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        self.view.scene.clear_focus_highlight()
        self.close_overlay()
        event.accept()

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
