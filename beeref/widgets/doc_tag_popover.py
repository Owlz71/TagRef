# This file is part of TagRef (based on BeeRef).
# Licensed under GPLv3.

"""Floating per-image Document Tag & Note popover and FlowLayout for Document Tag Mode."""

import re

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from beeref import commands
from beeref.tags import (
    DEFAULT_CATEGORY,
    add_doc_tag_category,
    delete_doc_tag_category,
    get_all_doc_tags,
    get_doc_tag_categories,
    get_doc_tag_category_rules,
    get_grouped_doc_tags,
    get_image_items,
    get_pinned_doc_tag_category,
    get_recent_doc_tags,
    record_recent_doc_tags,
    remove_recent_doc_tag,
    rename_doc_tag_category,
    rename_recent_doc_tag,
    set_doc_tag_category,
    set_doc_tag_category_suffixes,
    set_pinned_doc_tag_category,
    set_recent_doc_tags,
)


class FlowLayout(QtWidgets.QLayout):
    """Standard horizontal wrapping flow layout for Tag pill chips."""

    def __init__(self, parent=None, margin=0, h_spacing=6, v_spacing=6):
        super().__init__(parent)
        self._items = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def horizontalSpacing(self):
        return self._h_space

    def verticalSpacing(self):
        return self._v_space

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def clear_widgets(self):
        while self._items:
            item = self._items.pop()
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QtCore.QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QtCore.QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QtCore.QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect, test_only=False):
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_height = 0

        for item in self._items:
            w = item.widget()
            hint = w.sizeHint() if w is not None else item.sizeHint()
            next_x = x + hint.width() + self._h_space
            if next_x - self._h_space > eff.right() and line_height > 0:
                x = eff.x()
                y = y + line_height + self._v_space
                next_x = x + hint.width() + self._h_space
                line_height = 0

            if not test_only:
                item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), hint))

            x = next_x
            line_height = max(line_height, hint.height())

        return y + line_height - rect.y() + m.bottom()


class TagChipWidget(QtWidgets.QFrame):
    """Unified tag pill for both Active Tags and Recent Tags.

    - Left-click: primary action (remove from photo if active chip; toggle if recent chip).
    - Right-click: reveals inline action icons [ ✎ Rename | 🗑 Delete ] on the pill.
      Right-click again cancels back to normal.
    """

    primary_clicked = QtCore.pyqtSignal(str)
    actions_armed = QtCore.pyqtSignal(object)     # emits self
    rename_requested = QtCore.pyqtSignal(str)
    delete_requested = QtCore.pyqtSignal(str)

    def __init__(self, tag: str, mode: str = 'recent', active: bool = False, parent=None):
        super().__init__(parent)
        self.tag = tag
        self.mode = mode  # 'active' or 'recent'
        self._active = active
        self._armed = False
        self.setObjectName('TagChipWidget')
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)

        self._lay = QtWidgets.QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(3)

        self.main_btn = QtWidgets.QPushButton(self)
        self.main_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self.main_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.main_btn.installEventFilter(self)
        self.main_btn.clicked.connect(self._on_main_clicked)
        self._lay.addWidget(self.main_btn)

        self.edit_btn = QtWidgets.QPushButton('✎', self)
        self.edit_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self.edit_btn.setFixedSize(22, 22)
        self.edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_btn.setToolTip('编辑/重命名此标签（同步更新全部图片与最近使用）')
        self.edit_btn.setStyleSheet("""
            QPushButton {
                background-color: #2B4B6B;
                color: #E6F4FF;
                border: 1px solid #52A8F2;
                border-radius: 10px;
                font-size: 12px;
                padding: 0px;
            }
            QPushButton:hover {
                background-color: #3E78B5;
                color: #FFFFFF;
            }
        """)
        self.edit_btn.clicked.connect(lambda: self.rename_requested.emit(self.tag))
        self.edit_btn.hide()
        self._lay.addWidget(self.edit_btn)

        self.del_btn = QtWidgets.QPushButton('🗑', self)
        self.del_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self.del_btn.setFixedSize(22, 22)
        self.del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_btn.setToolTip('彻底删除此标签（同步从正在使用、最近使用及全部图片中删除）')
        self.del_btn.setStyleSheet("""
            QPushButton {
                background-color: #6B232B;
                color: #FFD6D9;
                border: 1px solid #E85D68;
                border-radius: 10px;
                font-size: 11px;
                padding: 0px;
            }
            QPushButton:hover {
                background-color: #8F2B36;
                color: #FFFFFF;
                border-color: #FF7882;
            }
        """)
        self.del_btn.clicked.connect(lambda: self.delete_requested.emit(self.tag))
        self.del_btn.hide()
        self._lay.addWidget(self.del_btn)

        self._apply_state()

    def set_armed(self, armed: bool):
        if self._armed != armed:
            self._armed = armed
            self._apply_state()

    def _on_main_clicked(self):
        if self._armed:
            self.set_armed(False)
            self.actions_armed.emit(None)
        else:
            self.primary_clicked.emit(self.tag)

    def _apply_state(self):
        if self._armed:
            self._lay.setContentsMargins(4, 1, 3, 1)
            self.setStyleSheet("""
                QFrame#TagChipWidget {
                    background-color: #2A2E38;
                    border: 1px solid #52A8F2;
                    border-radius: 12px;
                }
            """)
            self.main_btn.setText(self.tag)
            self.main_btn.setToolTip('点击取消操作（右键也可取消）')
            self.main_btn.setStyleSheet("""
                QPushButton {
                    background: transparent;
                    color: #FFFFFF;
                    border: none;
                    padding: 1px 4px;
                    font-size: 11px;
                    font-weight: 600;
                    min-height: 20px;
                }
            """)
            self.edit_btn.show()
            self.del_btn.show()
        else:
            self._lay.setContentsMargins(0, 0, 0, 0)
            self.setStyleSheet('QFrame#TagChipWidget { background: transparent; border: none; }')
            self.edit_btn.hide()
            self.del_btn.hide()
            if self.mode == 'active':
                self.main_btn.setText(f'# {self.tag}  ×')
                self.main_btn.setToolTip('左键移除此标签 · 右键可重命名(✎)或彻底删除(🗑)')
                self.main_btn.setStyleSheet("""
                    QPushButton {
                        background-color: #244B73;
                        color: #ECF6FF;
                        border: 1px solid #4E96DB;
                        border-radius: 11px;
                        padding: 2px 10px;
                        font-size: 12px;
                        min-height: 20px;
                    }
                    QPushButton:hover {
                        background-color: #6B2A32;
                        border-color: #E06C75;
                        color: #FFFFFF;
                    }
                """)
            elif self._active:
                self.main_btn.setText(f'✓ {self.tag}')
                self.main_btn.setToolTip('左键取消此标签 · 右键可重命名(✎)或彻底删除(🗑)')
                self.main_btn.setStyleSheet("""
                    QPushButton {
                        background-color: rgba(82, 168, 242, 55);
                        color: #8FD0FF;
                        border: 1px solid #52A8F2;
                        border-radius: 11px;
                        padding: 2px 9px;
                        font-size: 11px;
                        min-height: 19px;
                    }
                    QPushButton:hover {
                        background-color: rgba(82, 168, 242, 85);
                    }
                """)
            else:
                self.main_btn.setText(f'+ {self.tag}')
                self.main_btn.setToolTip('左键添加到当前图片 · 右键可重命名(✎)或彻底删除(🗑)')
                self.main_btn.setStyleSheet("""
                    QPushButton {
                        background-color: #25272C;
                        color: #C8CDD6;
                        border: 1px solid #3C404A;
                        border-radius: 11px;
                        padding: 2px 9px;
                        font-size: 11px;
                        min-height: 19px;
                    }
                    QPushButton:hover {
                        background-color: #2F3845;
                        border-color: #52A8F2;
                        color: #FFFFFF;
                    }
                """)
        self.main_btn.ensurePolished()
        self.main_btn.adjustSize()
        self.adjustSize()

    def eventFilter(self, obj, event):
        if obj is self.main_btn and event.type() == QtCore.QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.RightButton:
                if self._armed:
                    self.set_armed(False)
                    self.actions_armed.emit(None)
                else:
                    self.set_armed(True)
                    self.actions_armed.emit(self)
                return True
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            if self._armed:
                self.set_armed(False)
                self.actions_armed.emit(None)
            else:
                self.set_armed(True)
                self.actions_armed.emit(self)
            event.accept()
            return
        super().mousePressEvent(event)


class DocTagModeBadge(QtWidgets.QFrame):
    """Unobtrusive top-right mode pill shown only while Document Tag Mode is active."""

    exit_clicked = QtCore.pyqtSignal()

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setObjectName('DocTagModeBadge')
        self.setStyleSheet("""
            QFrame#DocTagModeBadge {
                background-color: rgba(28, 38, 52, 232);
                border: 1px solid #3D73A8;
                border-radius: 14px;
            }
        """)

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 6, 4)
        layout.setSpacing(8)

        lbl = QtWidgets.QLabel('文档标签模式 · 右键图片编辑标签/备注', self)
        lbl.setStyleSheet(
            'background: transparent; color: #D8ECFF; font-size: 11px; font-weight: 600;')
        layout.addWidget(lbl)

        exit_btn = QtWidgets.QPushButton('退出', self)
        exit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        exit_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(82, 168, 242, 48);
                color: #EAF5FF;
                border: 1px solid rgba(82, 168, 242, 120);
                border-radius: 9px;
                padding: 1px 8px;
                font-size: 11px;
                min-height: 16px;
            }
            QPushButton:hover {
                background-color: #52A8F2;
                color: #101820;
            }
        """)
        exit_btn.clicked.connect(self.exit_clicked.emit)
        layout.addWidget(exit_btn)

        self.adjustSize()
        self.hide()

    def reposition(self):
        self.adjustSize()
        x = max(12, self.view.width() - self.width() - 14)
        self.move(x, 12)


class DocNoteOverlay(QtWidgets.QFrame):
    """Floating note caption displayed centered above an image in Document Tag Mode.

    - Hidden unless the image has a non-empty `doc_note` AND is selected or hovered.
    - Semi-transparent by default; turns 100% opaque when the image is selected
      and the mouse hovers over the note text itself.
    """

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._hovered_image = None
        self._target_item = None
        self._is_selected_target = False
        self._hovered_self = False

        self.setObjectName('DocNoteOverlay')
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)

        self._opacity_fx = QtWidgets.QGraphicsOpacityEffect(self)
        idle_pct = int(view.settings.valueOrDefault('Tags/doc_note_opacity'))
        self._idle_opacity = max(0.0, min(1.0, idle_pct / 100.0))
        self._note_position = str(view.settings.valueOrDefault('Tags/doc_note_position'))
        self._opacity_fx.setOpacity(self._idle_opacity)
        self.setGraphicsEffect(self._opacity_fx)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 7)
        layout.setSpacing(0)

        self.text_lbl = QtWidgets.QLabel('', self)
        self.text_lbl.setWordWrap(False)
        self.text_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text_lbl.setStyleSheet(
            'background: transparent; color: #EAECEF; font-size: 13px; font-weight: 500;')
        layout.addWidget(self.text_lbl)

        self._apply_visual_state()
        self.hide()

    def set_hovered_image(self, item):
        if self._hovered_image is not item:
            self._hovered_image = item
            self.sync()

    def sync(self):
        """Re-evaluate which image (if any) should display its floating note caption."""
        if (not getattr(self.view.scene, 'doc_tag_mode', False)
                or self.view.active_mode is not None
                or (hasattr(self.view, 'doc_tag_popover') and self.view.doc_tag_popover.isVisible())
                or (hasattr(self.view, 'tag_search_overlay') and self.view.tag_search_overlay.isVisible())):
            self._target_item = None
            self._is_selected_target = False
            self._hovered_self = False
            self.hide()
            return

        selected_imgs = [
            it for it in self.view.scene.selectedItems(user_only=True)
            if getattr(it, 'TYPE', None) == 'pixmap'
        ]
        sel_img = selected_imgs[0] if len(selected_imgs) == 1 else None
        hov_img = self._hovered_image
        if hov_img is not None and hov_img.scene() is not self.view.scene:
            hov_img = None
            self._hovered_image = None

        # Priority: hovered image if it has a note (unless mouse is currently on our own pill
        # for the selected image), else single selected image if it has a note.
        target = None
        if self._hovered_self and sel_img is not None and str(getattr(sel_img, 'doc_note', '') or '').strip():
            target = sel_img
        elif hov_img is not None and str(getattr(hov_img, 'doc_note', '') or '').strip():
            target = hov_img
        elif sel_img is not None and str(getattr(sel_img, 'doc_note', '') or '').strip():
            target = sel_img

        if target is None:
            self._target_item = None
            self._is_selected_target = False
            self._hovered_self = False
            self.hide()
            return

        note_text = str(getattr(target, 'doc_note', '') or '').strip()
        self._target_item = target
        self._is_selected_target = bool(target.isSelected())
        if not self._is_selected_target:
            self._hovered_self = False

        # Only accept mouse hover when the image is selected (so unselected hover never blocks clicks)
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            not self._is_selected_target,
        )
        self.setToolTip('双击编辑备注' if self._is_selected_target else '')
        self.setCursor(
            Qt.CursorShape.IBeamCursor if self._is_selected_target else Qt.CursorShape.ArrowCursor
        )

        if self.text_lbl.text() != note_text:
            self.text_lbl.setText(note_text)

        self._apply_visual_state()
        self.reposition()
        if not self.isVisible():
            self.show()
            self.raise_()

    def reposition(self):
        if self._target_item is None or self._target_item.scene() is not self.view.scene:
            return
        self.text_lbl.ensurePolished()
        txt = self.text_lbl.text() or ''
        lines = txt.splitlines() or ['']
        fm = QtGui.QFontMetrics(self.text_lbl.font())
        natural_w = max((fm.horizontalAdvance(ln) for ln in lines), default=0) + 12
        vw = max(200, self.view.width())
        max_lbl_w = max(320, min(int(vw * 0.72), vw - 48))

        if natural_w <= max_lbl_w:
            self.text_lbl.setWordWrap(False)
            lbl_w = max(40, natural_w)
            self.text_lbl.setFixedWidth(lbl_w)
            lbl_h = self.text_lbl.sizeHint().height()
        else:
            self.text_lbl.setWordWrap(True)
            lbl_w = max_lbl_w
            self.text_lbl.setFixedWidth(lbl_w)
            lbl_h = max(self.text_lbl.sizeHint().height(), self.text_lbl.heightForWidth(lbl_w))

        self.text_lbl.setFixedHeight(lbl_h)
        w = lbl_w + 24
        h = lbl_h + 14
        self.resize(w, h)

        rect = self._target_item.sceneBoundingRect()
        top_vp = self.view.mapFromScene(QtCore.QPointF(rect.center().x(), rect.top()))
        bot_vp = self.view.mapFromScene(QtCore.QPointF(rect.center().x(), rect.bottom()))

        x = int(top_vp.x() - w / 2)
        pos_mode = self._note_position
        if pos_mode == 'bottom_out':
            y = int(bot_vp.y() + 10)
        elif pos_mode == 'top_in':
            y = int(top_vp.y() + 10)
        elif pos_mode == 'bottom_in':
            y = int(bot_vp.y() - h - 10)
        else:  # 'top_out'
            y = int(top_vp.y() - h - 10)

        vh = self.view.height()
        x = max(10, min(x, max(10, vw - w - 10)))
        if y < 10:
            y = 10
        elif y + h > vh - 10:
            y = max(10, vh - h - 10)
        self.move(x, y)

    def set_idle_opacity(self, pct: int):
        self._idle_opacity = max(0.0, min(1.0, int(pct) / 100.0))
        self._apply_visual_state()

    def set_note_position(self, pos_mode: str):
        if pos_mode in ('top_out', 'bottom_out', 'top_in', 'bottom_in'):
            self._note_position = pos_mode
            self.reposition()

    def _apply_visual_state(self):
        opaque = bool(self._is_selected_target and self._hovered_self)
        if opaque:
            self._opacity_fx.setOpacity(1.0)
            self.setStyleSheet("""
                QFrame#DocNoteOverlay {
                    background-color: #1D1F25;
                    border: 1px solid #52A8F2;
                    border-radius: 8px;
                }
            """)
            self.text_lbl.setStyleSheet(
                'background: transparent; color: #FFFFFF; font-size: 13px; font-weight: 500;')
        else:
            self._opacity_fx.setOpacity(self._idle_opacity)
            self.setStyleSheet("""
                QFrame#DocNoteOverlay {
                    background-color: rgba(24, 25, 29, 235);
                    border: 1px solid rgba(90, 96, 112, 135);
                    border-radius: 8px;
                }
            """)
            self.text_lbl.setStyleSheet(
                'background: transparent; color: #E2E4EB; font-size: 13px; font-weight: 500;')

    def enterEvent(self, event):
        if self._is_selected_target:
            self._hovered_self = True
            self._apply_visual_state()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self._hovered_self:
            self._hovered_self = False
            self._apply_visual_state()
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and self._is_selected_target
                and self._target_item is not None
                and self._target_item.scene() is self.view.scene
                and hasattr(self.view, 'doc_tag_popover')):
            target = self._target_item
            anchor = self.geometry().center()
            self._hovered_self = False
            self.hide()
            popover = self.view.doc_tag_popover
            popover.open_for_items([target], anchor)
            if hasattr(popover, 'note_edit') and popover.note_edit is not None:
                popover.note_edit.setFocus()
                cursor = popover.note_edit.textCursor()
                cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
                popover.note_edit.setTextCursor(cursor)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class UndoToast(QtWidgets.QFrame):
    """Clickable bottom-center floating toast shown after deleting a Tag."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._remaining_ms = 0
        self.setObjectName('TagUndoToast')
        self.setStyleSheet("""
            QFrame#TagUndoToast {
                background-color: rgba(30, 32, 38, 245);
                border: 1px solid #52A8F2;
                border-radius: 10px;
            }
        """)

        shadow = QtWidgets.QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, 4)
        shadow.setColor(QtGui.QColor(0, 0, 0, 175))
        self.setGraphicsEffect(shadow)

        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(14, 7, 10, 7)
        row.setSpacing(10)

        self.msg_lbl = QtWidgets.QLabel('', self)
        self.msg_lbl.setStyleSheet(
            'background: transparent; color: #F0F2F5; font-size: 12px;')
        row.addWidget(self.msg_lbl)

        self.undo_btn = QtWidgets.QPushButton('撤销 (Ctrl+Z)', self)
        self.undo_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self.undo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.undo_btn.setStyleSheet("""
            QPushButton {
                background-color: #2B5B8A;
                color: #FFFFFF;
                border: 1px solid #52A8F2;
                border-radius: 6px;
                padding: 3px 11px;
                font-size: 12px;
                font-weight: 600;
                min-height: 20px;
            }
            QPushButton:hover {
                background-color: #3D7FC2;
            }
        """)
        self.undo_btn.clicked.connect(self._on_undo_clicked)
        row.addWidget(self.undo_btn)

        self.close_btn = QtWidgets.QPushButton('✕', self)
        self.close_btn.setFixedSize(22, 22)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: none;
                color: #9A9EA8;
                font-size: 12px;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #3A3D46;
                color: #FFFFFF;
            }
        """)
        self.close_btn.clicked.connect(self.hide)
        row.addWidget(self.close_btn)

        self._hide_timer = QtCore.QTimer(self)
        self._hide_timer.setInterval(200)
        self._hide_timer.timeout.connect(self._on_tick)
        self.hide()

    def show_message(self, message: str, seconds: int = None):
        if seconds is None:
            try:
                seconds = int(self.view.settings.valueOrDefault('Tags/undo_toast_seconds'))
            except Exception:
                seconds = 3
        seconds = max(1, seconds)
        self._remaining_ms = seconds * 1000
        self.msg_lbl.setText(message)
        self._update_btn_text()
        self.reposition()
        self.show()
        self.raise_()
        self._hide_timer.start()

    def _update_btn_text(self):
        secs_left = max(1, (self._remaining_ms + 999) // 1000)
        self.undo_btn.setText(f'撤销 ({secs_left}s)')
        self.undo_btn.ensurePolished()
        self.undo_btn.adjustSize()

    def _on_tick(self):
        if self.underMouse():
            # Pause countdown while user hovers over the toast
            return
        self._remaining_ms -= self._hide_timer.interval()
        if self._remaining_ms <= 0:
            self._hide_timer.stop()
            self.hide()
            return
        self._update_btn_text()
        self.reposition()

    def _on_undo_clicked(self):
        self._hide_timer.stop()
        self.hide()
        self.view.on_action_undo()

    def hideEvent(self, event):
        if hasattr(self, '_hide_timer'):
            self._hide_timer.stop()
        super().hideEvent(event)

    def reposition(self):
        self.adjustSize()
        x = max(12, (self.view.width() - self.width()) // 2)
        y = max(12, self.view.height() - self.height() - 26)
        self.move(x, y)


_SPLIT_TAGS_RE = re.compile(r'[,，;；\n]+')


_TAG_DRAG_MIME = 'application/x-tagref-doc-tag'


class _HoverButton(QtWidgets.QPushButton):
    """QPushButton that emits a signal when hovered (used for cascade menu items)."""

    hovered = QtCore.pyqtSignal()

    def enterEvent(self, event):
        self.hovered.emit()
        super().enterEvent(event)


class _CategoryDropButton(_HoverButton):
    """Level-1 category button that accepts dragged Level-2 tag pills."""

    tag_dropped = QtCore.pyqtSignal(str, str)  # (tag_name, target_category)

    def __init__(self, cat_name: str, text: str, parent=None):
        super().__init__(text, parent)
        self.cat_name = cat_name
        self._drag_hover = False
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(_TAG_DRAG_MIME):
            self._drag_hover = True
            self.setProperty('dragHover', True)
            self.style().unpolish(self)
            self.style().polish(self)
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragLeaveEvent(self, event):
        if self._drag_hover:
            self._drag_hover = False
            self.setProperty('dragHover', False)
            self.style().unpolish(self)
            self.style().polish(self)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._drag_hover = False
        self.setProperty('dragHover', False)
        self.style().unpolish(self)
        self.style().polish(self)
        if event.mimeData().hasFormat(_TAG_DRAG_MIME):
            tag = bytes(event.mimeData().data(_TAG_DRAG_MIME)).decode('utf-8', errors='ignore').strip()
            if tag:
                self.tag_dropped.emit(tag, self.cat_name)
                event.acceptProposedAction()
                return
        super().dropEvent(event)


class _DraggableTagPill(QtWidgets.QPushButton):
    """Compact FlowLayout tag pill supporting both left-click toggle and drag-to-category."""

    def __init__(self, tag: str, text: str, panel, parent=None):
        super().__init__(text, parent)
        self.tag = tag
        self._panel = panel
        self._press_pos = None
        self._dragged = False

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self._dragged = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (self._press_pos is not None
                and (event.buttons() & Qt.MouseButton.LeftButton)
                and not self._dragged):
            dist = (event.position().toPoint() - self._press_pos).manhattanLength()
            if dist >= QtWidgets.QApplication.startDragDistance():
                self._dragged = True
                self.setDown(False)
                self._panel._dragging = True
                self._panel._hide_timer.stop()
                drag = QtGui.QDrag(self)
                mime = QtCore.QMimeData()
                mime.setData(_TAG_DRAG_MIME, self.tag.encode('utf-8'))
                drag.setMimeData(mime)
                pm = self.grab()
                drag.setPixmap(pm)
                drag.setHotSpot(QtCore.QPoint(pm.width() // 2, pm.height() // 2))
                try:
                    drag.exec(Qt.DropAction.MoveAction)
                finally:
                    self._panel._dragging = False
                    self._press_pos = None
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._dragged:
            self._dragged = False
            self._press_pos = None
            event.accept()
            return
        self._press_pos = None
        super().mouseReleaseEvent(event)


class AllTagsCascadePanel(QtWidgets.QFrame):
    """Two-column hover cascade panel showing Level-1 categories (left) and all child tags (right)."""

    tag_toggled = QtCore.pyqtSignal(str)
    tag_rename_requested = QtCore.pyqtSignal(str)
    tag_delete_requested = QtCore.pyqtSignal(str)
    tag_category_changed = QtCore.pyqtSignal(str, str)
    categories_changed = QtCore.pyqtSignal()

    def __init__(self, view, popover):
        super().__init__(view)
        self.view = view
        self.popover = popover
        self._grouped = []        # [(cat_name, [tags...]), ...]
        self._active_cat = None   # currently hovered/selected Level-1 category name
        self._context_menu_open = False
        self._dragging = False
        self._cat_buttons = {}

        self.setObjectName('AllTagsCascadePanel')
        self.setFixedWidth(420)
        self.setStyleSheet("""
            QFrame#AllTagsCascadePanel {
                background-color: rgba(24, 25, 29, 250);
                border: 1px solid #4A505E;
                border-radius: 10px;
            }
        """)

        shadow = QtWidgets.QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(22)
        shadow.setOffset(0, 6)
        shadow.setColor(QtGui.QColor(0, 0, 0, 180))
        self.setGraphicsEffect(shadow)

        root = QtWidgets.QHBoxLayout(self)
        root.setContentsMargins(6, 8, 6, 8)
        root.setSpacing(6)

        # Left column: Level-1 categories
        left_col = QtWidgets.QFrame(self)
        left_col.setFixedWidth(136)
        left_col.setStyleSheet("""
            QFrame {
                background-color: rgba(31, 33, 39, 200);
                border: 1px solid #343844;
                border-radius: 7px;
            }
        """)
        left_v = QtWidgets.QVBoxLayout(left_col)
        left_v.setContentsMargins(5, 6, 5, 6)
        left_v.setSpacing(4)

        left_title = QtWidgets.QLabel('一级分类', left_col)
        left_title.setStyleSheet(
            'background: transparent; border: none; color: #8B919E; '
            'font-size: 11px; font-weight: 600; padding: 0 4px 2px 4px;')
        left_v.addWidget(left_title)

        self.cat_list_widget = QtWidgets.QWidget(left_col)
        self.cat_list_widget.setStyleSheet('background: transparent; border: none;')
        self.cat_list_layout = QtWidgets.QVBoxLayout(self.cat_list_widget)
        self.cat_list_layout.setContentsMargins(0, 0, 0, 0)
        self.cat_list_layout.setSpacing(3)
        left_v.addWidget(self.cat_list_widget)
        left_v.addStretch(1)
        left_col.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        left_col.customContextMenuRequested.connect(
            lambda pos: self._show_blank_context_menu(left_col, pos))
        root.addWidget(left_col)

        # Right column: Level-2 child tags under the hovered Level-1 category
        right_col = QtWidgets.QFrame(self)
        right_col.setStyleSheet("""
            QFrame {
                background-color: rgba(28, 30, 35, 190);
                border: 1px solid #343844;
                border-radius: 7px;
            }
        """)
        right_col.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        right_col.customContextMenuRequested.connect(
            lambda pos: self._show_blank_context_menu(right_col, pos))
        right_v = QtWidgets.QVBoxLayout(right_col)
        right_v.setContentsMargins(6, 6, 4, 6)
        right_v.setSpacing(5)

        self.right_title = QtWidgets.QLabel('子标签', right_col)
        self.right_title.setStyleSheet(
            'background: transparent; border: none; color: #9CC8F5; '
            'font-size: 11px; font-weight: 600; padding: 0 4px 2px 4px;')
        right_v.addWidget(self.right_title)

        self.child_scroll = QtWidgets.QScrollArea(right_col)
        self.child_scroll.setWidgetResizable(True)
        self.child_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.child_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.child_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.child_scroll.setStyleSheet("""
            QScrollArea {
                background: transparent;
                border: none;
            }
            QScrollBar:vertical {
                background: transparent;
                width: 6px;
                margin: 0px;
            }
            QScrollBar::handle:vertical {
                background: #464A56;
                border-radius: 3px;
                min-height: 20px;
            }
            QScrollBar::handle:vertical:hover {
                background: #52A8F2;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

        self.child_container = QtWidgets.QWidget(self.child_scroll)
        self.child_container.setStyleSheet('background: transparent; border: none;')
        self.child_container.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.child_container.customContextMenuRequested.connect(
            lambda pos: self._show_blank_context_menu(self.child_container, pos))
        self.child_flow = FlowLayout(self.child_container, margin=0, h_spacing=5, v_spacing=5)
        self.child_scroll.setWidget(self.child_container)
        self.child_scroll.viewport().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.child_scroll.viewport().customContextMenuRequested.connect(
            lambda pos: self._show_blank_context_menu(self.child_scroll.viewport(), pos))
        right_v.addWidget(self.child_scroll, 1)

        root.addWidget(right_col, 1)

        self._hide_timer = QtCore.QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(260)
        self._hide_timer.timeout.connect(self._maybe_hide)

        self.setFixedHeight(260)
        self.hide()

    def _clear_layout(self, lay):
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def refresh_data(self):
        """Reload grouped Level-1 categories and rebuild left + right lists."""
        self._grouped = get_grouped_doc_tags(
            scene=self.view.scene, settings=self.view.settings)
        cat_names = [c for c, _ in self._grouped]
        if self._active_cat not in cat_names:
            # Prefer first category that has tags, else first category ('感觉')
            self._active_cat = next(
                (c for c, ts in self._grouped if ts),
                cat_names[0] if cat_names else None,
            )

        self._clear_layout(self.cat_list_layout)
        self._cat_buttons.clear()
        pinned_cat = get_pinned_doc_tag_category(
            settings=self.view.settings, filepath=self.view.filename)
        for cat_name, child_tags in self._grouped:
            star = '★ ' if cat_name == pinned_cat else ''
            btn = _CategoryDropButton(
                cat_name, f'{star}{cat_name} ({len(child_tags)}) ▸', self.cat_list_widget)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Expanding,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            btn.setToolTip('悬浮查看子标签 · 拖入标签可归入此分类 · 右键可设为默认快捷分类或管理')
            btn.hovered.connect(lambda c=cat_name: self.select_category(c))
            btn.clicked.connect(lambda checked=False, c=cat_name: self.select_category(c))
            btn.tag_dropped.connect(self._on_tag_dropped_to_category)
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, b=btn, c=cat_name: self._show_category_context_menu(b, pos, c))
            self._cat_buttons[cat_name] = btn
            self.cat_list_layout.addWidget(btn)

        self._apply_category_styles()
        self._rebuild_child_list()

    def select_category(self, cat_name: str):
        if self._active_cat != cat_name:
            self._active_cat = cat_name
            self._apply_category_styles()
            self._rebuild_child_list()

    def _apply_category_styles(self):
        for cat_name, btn in self._cat_buttons.items():
            if cat_name == self._active_cat:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #2B5B8A;
                        color: #FFFFFF;
                        border: 1px solid #52A8F2;
                        border-radius: 6px;
                        padding: 5px 8px;
                        text-align: left;
                        font-size: 12px;
                        font-weight: 600;
                        min-height: 22px;
                    }
                    QPushButton[dragHover="true"] {
                        background-color: #2B6B4F;
                        border: 1.5px dashed #5CE0A0;
                        color: #FFFFFF;
                    }
                """)
            else:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: transparent;
                        color: #CBD0DA;
                        border: 1px solid transparent;
                        border-radius: 6px;
                        padding: 5px 8px;
                        text-align: left;
                        font-size: 12px;
                        min-height: 22px;
                    }
                    QPushButton:hover {
                        background-color: #2E3440;
                        color: #FFFFFF;
                    }
                    QPushButton[dragHover="true"] {
                        background-color: #2B6B4F;
                        border: 1.5px dashed #5CE0A0;
                        color: #FFFFFF;
                    }
                """)

    def _rebuild_child_list(self):
        self.child_flow.clear_widgets()
        tags = []
        for c, ts in self._grouped:
            if c == self._active_cat:
                tags = ts
                break

        cat_label = self._active_cat or ''
        rules = get_doc_tag_category_rules(settings=self.view.settings)
        sufs = rules.get(cat_label, [])
        if sufs:
            suf_txt = '、'.join(sufs)
            self.right_title.setText(f'{cat_label} · {len(tags)} 个  [结尾: {suf_txt}]')
        else:
            self.right_title.setText(f'{cat_label} · {len(tags)} 个')

        # Compute exact inner width of the right FlowLayout container
        # Panel(404) - root margins(12) - root spacing(6) - left_col(120) - right_col margins(10) - border(2) = ~254
        avail_w = max(160, self.child_scroll.viewport().width() - 2)
        if avail_w < 180:
            avail_w = 248

        if not tags:
            if sufs:
                hint = f'暂无以「{"/".join(sufs)}」结尾的标签（也可拖入标签）'
            else:
                hint = '暂无标签（可拖动标签到左侧分类，或右键分类设置结尾规则）'
            empty_lbl = QtWidgets.QLabel(hint, self.child_container)
            empty_lbl.setWordWrap(True)
            empty_lbl.setFixedWidth(avail_w)
            empty_lbl.setStyleSheet(
                'background: transparent; border: none; color: #7C818D; '
                'font-size: 11px; padding: 8px 4px;')
            empty_lbl.show()
            self.child_flow.addWidget(empty_lbl)
            self.child_container.setFixedHeight(36)
            return

        for tag in tags:
            is_active = self.popover._has_active_tag(tag)
            prefix = '✓ ' if is_active else '+ '
            btn = _DraggableTagPill(tag, f'{prefix}{tag}', self, self.child_container)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Fixed,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            btn.setToolTip('左键添加/取消 · 拖动到左侧可更换分类 · 右键可重命名/删除/移动')
            if is_active:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: rgba(82, 168, 242, 60);
                        color: #EAF6FF;
                        border: 1px solid #52A8F2;
                        border-radius: 11px;
                        padding: 2px 9px;
                        font-size: 11px;
                        font-weight: 600;
                        min-height: 19px;
                    }
                    QPushButton:hover {
                        background-color: rgba(82, 168, 242, 95);
                    }
                """)
            else:
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #25272C;
                        color: #C8CDD6;
                        border: 1px solid #3C404A;
                        border-radius: 11px;
                        padding: 2px 9px;
                        font-size: 11px;
                        min-height: 19px;
                    }
                    QPushButton:hover {
                        background-color: #2F3845;
                        border-color: #52A8F2;
                        color: #FFFFFF;
                    }
                """)
            btn.clicked.connect(lambda checked=False, t=tag: self.tag_toggled.emit(t))
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, b=btn, t=tag: self._show_child_context_menu(b, pos, t))
            btn.ensurePolished()
            btn.adjustSize()
            btn.show()
            self.child_flow.addWidget(btn)

        # Calculate exact FlowLayout height (reserve 8px if vertical scrollbar will appear)
        content_h = self.child_flow.heightForWidth(avail_w)
        scroll_h = max(140, self.child_scroll.viewport().height())
        if content_h > scroll_h:
            content_h = self.child_flow.heightForWidth(max(140, avail_w - 8))
        self.child_container.setFixedHeight(max(28, content_h + 4))
        self.child_container.updateGeometry()

    def _on_tag_dropped_to_category(self, tag: str, target_category: str):
        self.tag_category_changed.emit(tag, target_category)

    def _prompt_new_category(self, name: str = None):
        self._context_menu_open = True
        self._hide_timer.stop()
        try:
            if name is None:
                val, ok = QtWidgets.QInputDialog.getText(
                    self,
                    '新建一级分类',
                    '请输入新的一级分类名称（如：画风、玩法、情绪）：',
                )
                if not ok:
                    return
                name = val
            clean = str(name or '').strip()
            if clean:
                add_doc_tag_category(clean, settings=self.view.settings)
                self._active_cat = clean
                self.refresh_data()
        finally:
            self._context_menu_open = False

    def _prompt_rename_category(self, old_cat: str, new_name: str = None):
        if old_cat == DEFAULT_CATEGORY:
            return
        self._context_menu_open = True
        self._hide_timer.stop()
        try:
            if new_name is None:
                val, ok = QtWidgets.QInputDialog.getText(
                    self,
                    '重命名一级分类',
                    f'将一级分类「{old_cat}」重命名为：',
                    text=old_cat,
                )
                if not ok:
                    return
                new_name = val
            clean = str(new_name or '').strip()
            if clean and clean != old_cat:
                rename_doc_tag_category(old_cat, clean, settings=self.view.settings)
                if self._active_cat == old_cat:
                    self._active_cat = clean
                self.refresh_data()
                self.categories_changed.emit()
        finally:
            self._context_menu_open = False

    def _prompt_edit_category_rules(self, cat_name: str, raw_text: str = None):
        if cat_name == DEFAULT_CATEGORY:
            return
        self._context_menu_open = True
        self._hide_timer.stop()
        try:
            current = get_doc_tag_category_rules(settings=self.view.settings).get(cat_name, [])
            if raw_text is None:
                val, ok = QtWidgets.QInputDialog.getText(
                    self,
                    f'编辑「{cat_name}」自动匹配规则',
                    '匹配结尾字/词（多个用空格或逗号隔开，如：感 欲；留空则仅手动拖入）：',
                    text=' '.join(current),
                )
                if not ok:
                    return
                raw_text = val
            parts = [
                p.strip()
                for p in re.split(r'[\s,，;；、/]+', str(raw_text or '').strip())
                if p.strip()
            ]
            set_doc_tag_category_suffixes(cat_name, parts, settings=self.view.settings)
            self.refresh_data()
            self.categories_changed.emit()
        finally:
            self._context_menu_open = False

    def _delete_category(self, cat_name: str):
        if cat_name == DEFAULT_CATEGORY:
            return
        delete_doc_tag_category(cat_name, settings=self.view.settings)
        if self._active_cat == cat_name:
            self._active_cat = DEFAULT_CATEGORY
        self.refresh_data()
        self.categories_changed.emit()

    def _set_pinned_category(self, cat_name: str):
        set_pinned_doc_tag_category(
            cat_name, settings=self.view.settings, filepath=self.view.filename)
        self.refresh_data()
        self.categories_changed.emit()

    def _show_blank_context_menu(self, widget, pos):
        # Ignore if right-click landed on a child pill or category button
        child = widget.childAt(pos)
        if isinstance(child, (QtWidgets.QPushButton,)):
            return
        self._context_menu_open = True
        self._hide_timer.stop()
        menu = QtWidgets.QMenu(self)
        act_new = menu.addAction('+ 新建一级分类...')
        act_new.triggered.connect(lambda checked=False: self._prompt_new_category())
        menu.exec(widget.mapToGlobal(pos))
        self._context_menu_open = False

    def _show_category_context_menu(self, btn, pos, cat_name: str):
        self._context_menu_open = True
        self._hide_timer.stop()
        menu = QtWidgets.QMenu(self)
        is_default = (cat_name == DEFAULT_CATEGORY)
        is_pinned = (
            get_pinned_doc_tag_category(
                settings=self.view.settings, filepath=self.view.filename) == cat_name
        )

        if is_pinned:
            act_pin = menu.addAction('取消收藏为本文件快捷分类 (★)')
            act_pin.triggered.connect(lambda checked=False: self._set_pinned_category(''))
        else:
            act_pin = menu.addAction('收藏为本文件快捷分类 (★)')
            act_pin.triggered.connect(
                lambda checked=False, c=cat_name: self._set_pinned_category(c))

        menu.addSeparator()

        act_ren = menu.addAction('改名字 (✎)...')
        act_ren.setEnabled(not is_default)
        act_ren.triggered.connect(
            lambda checked=False, c=cat_name: self._prompt_rename_category(c))

        rules = get_doc_tag_category_rules(settings=self.view.settings).get(cat_name, [])
        rule_hint = f'（当前：{"、".join(rules)}）' if rules else ''
        act_rule = menu.addAction(f'改匹配规则 (⚙){rule_hint}...')
        act_rule.setEnabled(not is_default)
        act_rule.triggered.connect(
            lambda checked=False, c=cat_name: self._prompt_edit_category_rules(c))

        act_del = menu.addAction('删除分类 (🗑)（标签移回默认）')
        act_del.setEnabled(not is_default)
        act_del.triggered.connect(
            lambda checked=False, c=cat_name: self._delete_category(c))

        menu.addSeparator()
        act_new = menu.addAction('+ 新建一级分类...')
        act_new.triggered.connect(lambda checked=False: self._prompt_new_category())
        menu.exec(btn.mapToGlobal(pos))
        self._context_menu_open = False

    def _show_child_context_menu(self, btn, pos, tag: str):
        self._context_menu_open = True
        self._hide_timer.stop()
        menu = QtWidgets.QMenu(self)
        cats = get_doc_tag_categories(settings=self.view.settings)
        move_menu = menu.addMenu('移动到一级分类')
        for cat in cats:
            act = move_menu.addAction(cat)
            if cat == self._active_cat:
                act.setEnabled(False)
            act.triggered.connect(
                lambda checked=False, t=tag, c=cat: self.tag_category_changed.emit(t, c))
        move_menu.addSeparator()
        act_new_in_move = move_menu.addAction('+ 新建一级分类...')
        act_new_in_move.triggered.connect(lambda checked=False: self._prompt_new_category())
        menu.addSeparator()
        act_rename = menu.addAction('编辑/重命名标签 (✎)')
        act_rename.triggered.connect(lambda checked=False, t=tag: self.tag_rename_requested.emit(t))
        act_del = menu.addAction('彻底删除标签 (🗑)')
        act_del.triggered.connect(lambda checked=False, t=tag: self.tag_delete_requested.emit(t))
        menu.exec(btn.mapToGlobal(pos))
        self._context_menu_open = False

    def show_beside_popover(self):
        self._hide_timer.stop()
        self.refresh_data()
        pop_geo = self.popover.geometry()
        panel_h = max(210, min(320, pop_geo.height()))
        self.setFixedHeight(panel_h)

        vw = self.view.width()
        vh = self.view.height()
        pw = self.width()

        # Prefer right side of DocTagPopover; flip to left if insufficient space
        x = pop_geo.right() + 6
        if x + pw > vw - 10:
            x = pop_geo.left() - pw - 6
        x = max(8, min(x, max(8, vw - pw - 8)))

        # Align near the "最近使用 / 所有 Tag" row if possible
        y = pop_geo.top() + 56
        if y + panel_h > vh - 10:
            y = vh - panel_h - 10
        y = max(10, y)

        self.move(x, y)
        self.show()
        self.raise_()

    def schedule_hide(self):
        if not self._context_menu_open and not self._dragging:
            self._hide_timer.start()

    def cancel_hide(self):
        self._hide_timer.stop()

    def _maybe_hide(self):
        if self._context_menu_open or self._dragging:
            return
        if self.underMouse() or self.popover.all_tags_btn.underMouse():
            return
        self.hide()

    def enterEvent(self, event):
        self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.schedule_hide()
        super().leaveEvent(event)


class DocTagPopover(QtWidgets.QFrame):
    """Floating right-click popover for per-image tags (FlowLayout chips) and notes."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._items = []
        self._initial_states = []  # [(item, orig_tags, orig_note)]
        self._active_tags = []     # working tag list (for single item or common/added batch)
        self._removed_batch_tags = set()
        self._added_batch_tags = []
        self._anchor_point = QtCore.QPoint(40, 40)

        self.setObjectName('DocTagPopover')
        self.setFixedWidth(416)
        self.setStyleSheet("""
            QFrame#DocTagPopover {
                background-color: rgba(26, 27, 30, 248);
                border: 1px solid #484C54;
                border-radius: 10px;
            }
        """)

        shadow = QtWidgets.QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 6)
        shadow.setColor(QtGui.QColor(0, 0, 0, 175))
        self.setGraphicsEffect(shadow)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # 1. Header: mini thumbnail + title + close
        header = QtWidgets.QHBoxLayout()
        header.setSpacing(8)

        self.thumb_lbl = QtWidgets.QLabel(self)
        self.thumb_lbl.setFixedSize(28, 28)
        self.thumb_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_lbl.setStyleSheet(
            'background-color: #161618; border: 1px solid #38383E; border-radius: 4px;')
        header.addWidget(self.thumb_lbl)

        self.title_lbl = QtWidgets.QLabel('选项', self)
        self.title_lbl.setStyleSheet(
            'background: transparent; color: #F0F0F0; font-size: 13px; font-weight: 600;')
        header.addWidget(self.title_lbl, 1)

        close_btn = QtWidgets.QPushButton('✕', self)
        close_btn.setFixedSize(24, 24)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: none;
                color: #9E9E9E;
                font-size: 13px;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #36363B;
                color: #FFFFFF;
            }
        """)
        close_btn.clicked.connect(self.commit_and_close)
        header.addWidget(close_btn)
        root.addLayout(header)

        # 2. Active tags chip flow container
        self.active_section = QtWidgets.QWidget(self)
        self.active_section.setStyleSheet('background: transparent;')
        self.active_flow = FlowLayout(self.active_section, margin=0, h_spacing=6, v_spacing=6)
        root.addWidget(self.active_section)

        self.empty_tags_lbl = QtWidgets.QLabel('暂无标签 — 直接在下方输入并按 Enter 添加', self)
        self.empty_tags_lbl.setStyleSheet(
            'background: transparent; color: #7E828A; font-size: 11px; padding: 2px 0;')
        root.addWidget(self.empty_tags_lbl)

        # 3. Tag input row
        input_row = QtWidgets.QHBoxLayout()
        input_row.setSpacing(6)

        self.tag_input = QtWidgets.QLineEdit(self)
        self.tag_input.setPlaceholderText('输入新标签，回车添加（逗号可隔开多个）...')
        self.tag_input.setStyleSheet("""
            QLineEdit {
                background-color: #1A1B1E;
                color: #F0F0F0;
                border: 1px solid #444750;
                border-radius: 6px;
                padding: 5px 9px;
                font-size: 12px;
            }
            QLineEdit:focus {
                border-color: #52A8F2;
            }
        """)
        self.tag_input.returnPressed.connect(self._on_input_return)
        self.tag_input.installEventFilter(self)
        input_row.addWidget(self.tag_input, 1)

        add_btn = QtWidgets.QPushButton('添加', self)
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.setStyleSheet("""
            QPushButton {
                background-color: #2B5B8A;
                color: #FFFFFF;
                border: 1px solid #3F7BB5;
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 12px;
                min-height: 18px;
            }
            QPushButton:hover {
                background-color: #3B78B5;
                border-color: #52A8F2;
            }
        """)
        add_btn.clicked.connect(self._on_add_button)
        input_row.addWidget(add_btn)
        root.addLayout(input_row)

        # 3.5 Pinned default Level-1 category quick-pick section (configurable via All Tags right-click)
        self.pinned_section = QtWidgets.QFrame(self)
        self.pinned_section.setObjectName('PinnedCatSection')
        self.pinned_section.setStyleSheet("""
            QFrame#PinnedCatSection {
                background-color: rgba(34, 41, 52, 135);
                border: 1px solid rgba(74, 118, 168, 95);
                border-radius: 7px;
            }
        """)
        pinned_lay = QtWidgets.QVBoxLayout(self.pinned_section)
        pinned_lay.setContentsMargins(8, 6, 8, 6)
        pinned_lay.setSpacing(5)

        self.pinned_header = QtWidgets.QLabel('★ 感觉', self.pinned_section)
        self.pinned_header.setStyleSheet(
            'background: transparent; border: none; color: #9CC8F5; '
            'font-size: 11px; font-weight: 600;')
        pinned_lay.addWidget(self.pinned_header)

        self.pinned_scroll = QtWidgets.QScrollArea(self.pinned_section)
        self.pinned_scroll.setWidgetResizable(True)
        self.pinned_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.pinned_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.pinned_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.pinned_scroll.setStyleSheet("""
            QScrollArea {
                background: transparent;
                border: none;
            }
            QScrollBar:vertical {
                background: transparent;
                width: 6px;
                margin: 0px;
            }
            QScrollBar::handle:vertical {
                background: #464A56;
                border-radius: 3px;
                min-height: 18px;
            }
            QScrollBar::handle:vertical:hover {
                background: #52A8F2;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

        self.pinned_container = QtWidgets.QWidget(self.pinned_scroll)
        self.pinned_container.setStyleSheet('background: transparent; border: none;')
        self.pinned_flow = FlowLayout(self.pinned_container, margin=0, h_spacing=5, v_spacing=5)
        self.pinned_scroll.setWidget(self.pinned_container)
        pinned_lay.addWidget(self.pinned_scroll)
        root.addWidget(self.pinned_section)

        # 4. Recent tags header + "所有 Tag ▸" hover trigger on the right
        self.recent_header_row = QtWidgets.QWidget(self)
        self.recent_header_row.setStyleSheet('background: transparent;')
        rh_lay = QtWidgets.QHBoxLayout(self.recent_header_row)
        rh_lay.setContentsMargins(0, 2, 0, 0)
        rh_lay.setSpacing(6)

        self.recent_header = QtWidgets.QLabel('最近使用（左键选 · 右键改/删）：', self.recent_header_row)
        self.recent_header.setStyleSheet(
            'background: transparent; color: #9A9EA8; font-size: 11px;')
        rh_lay.addWidget(self.recent_header, 1)

        self.all_tags_btn = _HoverButton('所有 Tag ▸', self.recent_header_row)
        self.all_tags_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self.all_tags_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.all_tags_btn.setToolTip('悬浮展开所有一级分类（感觉 / 默认）及其全部子标签')
        self.all_tags_btn.setStyleSheet("""
            QPushButton {
                background-color: #242934;
                color: #8FD0FF;
                border: 1px solid #3D5B7A;
                border-radius: 5px;
                padding: 2px 8px;
                font-size: 11px;
                font-weight: 600;
                min-height: 18px;
            }
            QPushButton:hover {
                background-color: #2B5B8A;
                border-color: #52A8F2;
                color: #FFFFFF;
            }
        """)
        self.all_tags_btn.installEventFilter(self)
        self.all_tags_btn.hovered.connect(self._on_all_tags_hovered)
        self.all_tags_btn.clicked.connect(self._on_all_tags_clicked)
        rh_lay.addWidget(self.all_tags_btn, 0)
        root.addWidget(self.recent_header_row)

        self.recent_scroll = QtWidgets.QScrollArea(self)
        self.recent_scroll.setWidgetResizable(True)
        self.recent_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.recent_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.recent_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.recent_scroll.setStyleSheet("""
            QScrollArea {
                background: transparent;
                border: none;
            }
            QScrollBar:vertical {
                background: transparent;
                width: 6px;
                margin: 0px;
            }
            QScrollBar::handle:vertical {
                background: #464A56;
                border-radius: 3px;
                min-height: 20px;
            }
            QScrollBar::handle:vertical:hover {
                background: #52A8F2;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

        self.recent_container = QtWidgets.QWidget(self.recent_scroll)
        self.recent_container.setStyleSheet('background: transparent;')
        self.recent_flow = FlowLayout(self.recent_container, margin=0, h_spacing=6, v_spacing=6)
        self.recent_scroll.setWidget(self.recent_container)
        root.addWidget(self.recent_scroll)

        # 5. Note / description / thoughts header + collapsible display settings toggle
        self.note_header_row = QtWidgets.QWidget(self)
        self.note_header_row.setStyleSheet('background: transparent;')
        nh_lay = QtWidgets.QHBoxLayout(self.note_header_row)
        nh_lay.setContentsMargins(0, 2, 0, 0)
        nh_lay.setSpacing(6)

        self.note_header = QtWidgets.QLabel('备注 / 描述 / 感想（Ctrl+F 可搜索）：', self.note_header_row)
        self.note_header.setStyleSheet(
            'background: transparent; color: #9A9EA8; font-size: 11px;')
        nh_lay.addWidget(self.note_header, 1)

        self.note_display_toggle_btn = QtWidgets.QPushButton('显示设置 ▸', self.note_header_row)
        self.note_display_toggle_btn.setCheckable(True)
        self.note_display_toggle_btn.setChecked(False)
        self.note_display_toggle_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self.note_display_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.note_display_toggle_btn.setToolTip('点击展开/折叠备注悬浮透明度与显示位置设置')
        self.note_display_toggle_btn.setStyleSheet("""
            QPushButton {
                background-color: #23252B;
                color: #9DA3B0;
                border: 1px solid #383C46;
                border-radius: 5px;
                padding: 1px 8px;
                font-size: 11px;
                min-height: 17px;
            }
            QPushButton:hover {
                border-color: #52A8F2;
                color: #FFFFFF;
            }
            QPushButton:checked {
                background-color: #263B52;
                border-color: #52A8F2;
                color: #CBE7FF;
            }
        """)
        self.note_display_toggle_btn.toggled.connect(self._on_note_display_toggled)
        nh_lay.addWidget(self.note_display_toggle_btn, 0)
        root.addWidget(self.note_header_row)

        # Collapsible floating note display controls (hidden by default on every open)
        self.note_opacity_widget = QtWidgets.QWidget(self)
        self.note_opacity_widget.setStyleSheet('background: transparent;')
        note_ctrl_col = QtWidgets.QVBoxLayout(self.note_opacity_widget)
        note_ctrl_col.setContentsMargins(0, 2, 0, 2)
        note_ctrl_col.setSpacing(6)

        op_row = QtWidgets.QHBoxLayout()
        op_row.setContentsMargins(0, 0, 0, 0)
        op_row.setSpacing(8)

        op_lbl = QtWidgets.QLabel('备注悬浮透明度：', self.note_opacity_widget)
        op_lbl.setStyleSheet(
            'background: transparent; color: #9A9EA8; font-size: 11px;')
        op_row.addWidget(op_lbl)

        self.note_opacity_slider = QtWidgets.QSlider(
            Qt.Orientation.Horizontal, self.note_opacity_widget)
        self.note_opacity_slider.setRange(0, 100)
        cur_op = int(self.view.settings.valueOrDefault('Tags/doc_note_opacity'))
        self.note_opacity_slider.setValue(cur_op)
        self.note_opacity_slider.setToolTip('调整图片悬浮备注条的平时透明度（选中后鼠标移到备注上自动变 100% 不透明）')
        self.note_opacity_slider.valueChanged.connect(self._on_note_opacity_changed)
        op_row.addWidget(self.note_opacity_slider, 1)

        self.note_opacity_val = QtWidgets.QLabel(f'{cur_op}%', self.note_opacity_widget)
        self.note_opacity_val.setFixedWidth(34)
        self.note_opacity_val.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.note_opacity_val.setStyleSheet(
            'background: transparent; color: #7FC4FA; font-size: 11px; font-weight: 600;')
        op_row.addWidget(self.note_opacity_val)
        note_ctrl_col.addLayout(op_row)

        pos_row = QtWidgets.QHBoxLayout()
        pos_row.setContentsMargins(0, 0, 0, 0)
        pos_row.setSpacing(5)

        pos_lbl = QtWidgets.QLabel('显示位置：', self.note_opacity_widget)
        pos_lbl.setStyleSheet(
            'background: transparent; color: #9A9EA8; font-size: 11px;')
        pos_row.addWidget(pos_lbl)

        self._pos_group = QtWidgets.QButtonGroup(self.note_opacity_widget)
        self._pos_group.setExclusive(True)
        self._pos_buttons = {}
        cur_pos = str(self.view.settings.valueOrDefault('Tags/doc_note_position'))
        for pid, plabel in [
            ('top_out', '外上方'),
            ('bottom_out', '外下方'),
            ('top_in', '内上方'),
            ('bottom_in', '内下方'),
        ]:
            pbtn = QtWidgets.QPushButton(plabel, self.note_opacity_widget)
            pbtn.setCheckable(True)
            pbtn.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
            pbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            pbtn.setStyleSheet("""
                QPushButton {
                    background-color: #23252A;
                    color: #B8BDC8;
                    border: 1px solid #3A3D46;
                    border-radius: 5px;
                    padding: 2px 8px;
                    font-size: 11px;
                    min-height: 18px;
                }
                QPushButton:hover {
                    border-color: #52A8F2;
                    color: #FFFFFF;
                }
                QPushButton:checked {
                    background-color: #2B5B8A;
                    border-color: #52A8F2;
                    color: #FFFFFF;
                    font-weight: 600;
                }
            """)
            pbtn.clicked.connect(lambda checked=False, m=pid: self._on_note_position_changed(m))
            self._pos_group.addButton(pbtn)
            self._pos_buttons[pid] = pbtn
            if pid == cur_pos:
                pbtn.setChecked(True)
            pos_row.addWidget(pbtn)
        pos_row.addStretch(1)
        note_ctrl_col.addLayout(pos_row)

        self.note_opacity_widget.hide()
        root.addWidget(self.note_opacity_widget)

        self.note_edit = QtWidgets.QPlainTextEdit(self)
        self.note_edit.setPlaceholderText('记录这张图的描述、感想、关卡/剧情要点（Enter 换行 · Ctrl+Enter 完成）...')
        self.note_edit.setFixedHeight(78)
        self.note_edit.setStyleSheet("""
            QPlainTextEdit {
                background-color: #17181B;
                color: #ECECEC;
                border: 1px solid #3C3F47;
                border-radius: 6px;
                padding: 6px 8px;
                font-size: 12px;
            }
            QPlainTextEdit:focus {
                border-color: #52A8F2;
            }
        """)
        self.note_edit.installEventFilter(self)
        root.addWidget(self.note_edit)

        # 6. Footer row
        self.footer_widget = QtWidgets.QWidget(self)
        self.footer_widget.setStyleSheet('background: transparent;')
        footer = QtWidgets.QHBoxLayout(self.footer_widget)
        footer.setContentsMargins(0, 2, 0, 0)
        footer.setSpacing(6)

        menu_btn = QtWidgets.QPushButton('原右键菜单', self)
        menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        menu_btn.setToolTip('打开常规右键菜单（裁剪、复制、删除、排版等；也可按住 Shift+右键 直接打开）')
        menu_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                color: #8F95A0;
                border: 1px solid #3A3D44;
                border-radius: 5px;
                padding: 3px 9px;
                font-size: 11px;
                min-height: 18px;
            }
            QPushButton:hover {
                background-color: #2E3138;
                color: #EAEAEA;
            }
        """)
        menu_btn.clicked.connect(self._open_standard_menu)
        footer.addWidget(menu_btn)

        footer.addStretch(1)

        done_btn = QtWidgets.QPushButton('完成 (Ctrl+Enter)', self)
        done_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        done_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        done_btn.setStyleSheet("""
            QPushButton {
                background-color: #2E3A48;
                color: #E6F2FF;
                border: 1px solid #4A7AA8;
                border-radius: 5px;
                padding: 3px 12px;
                font-size: 11px;
                font-weight: 600;
                min-height: 18px;
            }
            QPushButton:hover {
                background-color: #3D5A78;
                border-color: #52A8F2;
            }
        """)
        done_btn.clicked.connect(self.commit_and_close)
        footer.addWidget(done_btn)
        root.addWidget(self.footer_widget)

        # Hover-triggered right-side two-column cascade panel for all Level-1 -> Level-2 tags
        self.all_tags_panel = AllTagsCascadePanel(view, self)
        self.all_tags_panel.tag_toggled.connect(self._toggle_recent_tag)
        self.all_tags_panel.tag_rename_requested.connect(self._rename_tag_globally)
        self.all_tags_panel.tag_delete_requested.connect(self._delete_tag_globally)
        self.all_tags_panel.tag_category_changed.connect(self._on_tag_category_changed)
        self.all_tags_panel.categories_changed.connect(self._on_categories_changed)

        self.hide()

    def open_for_items(self, items, anchor_point: QtCore.QPoint):
        """Open popover for one or more BeePixmapItems near anchor_point (view coords)."""
        if self.isVisible():
            self.commit_changes()

        self._items = [it for it in items if getattr(it, 'TYPE', None) == 'pixmap']
        if not self._items:
            return
        self._anchor_point = QtCore.QPoint(anchor_point)
        self._initial_states = [
            (it, list(getattr(it, 'doc_tags', [])), str(getattr(it, 'doc_note', '') or ''))
            for it in self._items
        ]
        self._removed_batch_tags = set()
        self._added_batch_tags = []

        # Thumbnail & title
        first = self._items[0]
        pm = first.pixmap()
        if not pm.isNull():
            self.thumb_lbl.setPixmap(pm.scaled(
                24, 24,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ))
        else:
            self.thumb_lbl.clear()

        if len(self._items) == 1:
            self.title_lbl.setText('选项')
            self._active_tags = list(getattr(first, 'doc_tags', []))
            cur_op = int(self.view.settings.valueOrDefault('Tags/doc_note_opacity'))
            self.note_opacity_slider.blockSignals(True)
            self.note_opacity_slider.setValue(cur_op)
            self.note_opacity_slider.blockSignals(False)
            self.note_opacity_val.setText(f'{cur_op}%')
            cur_pos = str(self.view.settings.valueOrDefault('Tags/doc_note_position'))
            if cur_pos in self._pos_buttons:
                self._pos_buttons[cur_pos].setChecked(True)
            # Always start collapsed on open so popover stays compact
            self.note_display_toggle_btn.blockSignals(True)
            self.note_display_toggle_btn.setChecked(False)
            self.note_display_toggle_btn.setText('显示设置 ▸')
            self.note_display_toggle_btn.blockSignals(False)
            self.note_opacity_widget.hide()
            self.note_header_row.show()
            self.note_edit.show()
            self.note_edit.blockSignals(True)
            self.note_edit.setPlainText(str(getattr(first, 'doc_note', '') or ''))
            self.note_edit.blockSignals(False)
        else:
            self.title_lbl.setText(f'批量编辑标签（已选 {len(self._items)} 张图片）')
            # Show tags shared by all selected images
            shared = list(getattr(first, 'doc_tags', []))
            for it in self._items[1:]:
                it_set = {t.lower() for t in getattr(it, 'doc_tags', [])}
                shared = [t for t in shared if t.lower() in it_set]
            self._active_tags = shared
            self.note_opacity_widget.hide()
            self.note_header_row.hide()
            self.note_edit.hide()

        self.tag_input.clear()
        self._rebuild_chips()
        self._position_near_anchor()
        self.show()
        self.raise_()
        self.tag_input.setFocus()
        if hasattr(self.view, 'doc_note_overlay'):
            self.view.doc_note_overlay.sync()

    def _position_near_anchor(self):
        self.layout().invalidate()
        self.layout().activate()
        target_h = self.layout().sizeHint().height()
        self.setFixedHeight(max(180, target_h))
        vw = self.view.width()
        vh = self.view.height()
        pw = self.width()
        ph = self.height()

        x = self._anchor_point.x() + 14
        y = self._anchor_point.y() + 10
        if x + pw > vw - 12:
            x = self._anchor_point.x() - pw - 14
        if y + ph > vh - 12:
            y = vh - ph - 12
        x = max(10, min(x, max(10, vw - pw - 10)))
        y = max(10, min(y, max(10, vh - ph - 10)))
        self.move(x, y)

    def _has_active_tag(self, tag: str) -> bool:
        key = tag.lower()
        return any(t.lower() == key for t in self._active_tags)

    def _add_tags_list(self, tags):
        added = []
        for raw in tags:
            t = str(raw).strip().lstrip('#').strip()
            if not t:
                continue
            if not self._has_active_tag(t):
                self._active_tags.append(t)
                added.append(t)
                self._removed_batch_tags.discard(t.lower())
                if not any(x.lower() == t.lower() for x in self._added_batch_tags):
                    self._added_batch_tags.append(t)
        if added:
            record_recent_doc_tags(added, settings=self.view.settings)
            self._rebuild_chips()
            self._position_near_anchor()

    def _remove_tag(self, tag: str):
        key = tag.lower()
        old_recent = get_recent_doc_tags(scene=self.view.scene, settings=self.view.settings)
        self._active_tags = [t for t in self._active_tags if t.lower() != key]
        self._removed_batch_tags.add(key)
        self._added_batch_tags = [t for t in self._added_batch_tags if t.lower() != key]

        # If no other image in the scene uses this tag, also clean it from Recent Tags (undoable!)
        editing_set = set(self._items)
        used_elsewhere = any(
            any(t.lower() == key for t in getattr(im, 'doc_tags', ()))
            for im in get_image_items(self.view.scene)
            if im not in editing_set
        )
        changes = []
        for im, init_tags, init_note in self._initial_states:
            cur_tags = list(getattr(im, 'doc_tags', []))
            new_tags = [t for t in cur_tags if t.lower() != key]
            if new_tags != cur_tags:
                cur_note = str(getattr(im, 'doc_note', '') or '')
                changes.append((im, cur_tags, new_tags, cur_note, cur_note))

        if not used_elsewhere:
            old_all = get_all_doc_tags(scene=self.view.scene, settings=self.view.settings)
            new_all = [t for t in old_all if t.lower() != key]
            new_recent = [t for t in old_recent if t.lower() != key]
            self.view.undo_stack.push(commands.SetDocTagMetadata(
                changes,
                old_recent=old_recent,
                new_recent=new_recent,
                old_all_tags=old_all,
                new_all_tags=new_all,
                settings=self.view.settings,
                label=f'Remove Tag {tag}',
            ))
            self._initial_states = [
                (it, [t for t in ot if t.lower() != key], on)
                for it, ot, on in self._initial_states
            ]
            if hasattr(self.view, 'show_undo_toast'):
                self.view.show_undo_toast(f'已移除并清理标签「#{tag}」')
        elif changes:
            self.view.undo_stack.push(commands.SetDocTagMetadata(
                changes, label=f'Remove Tag {tag}'))
            self._initial_states = [
                (it, [t for t in ot if t.lower() != key], on)
                for it, ot, on in self._initial_states
            ]

        self._rebuild_chips()
        self._position_near_anchor()

    def _toggle_recent_tag(self, tag: str):
        if self._has_active_tag(tag):
            self._remove_tag(tag)
        else:
            self._add_tags_list([tag])
        self.tag_input.setFocus()

    def _on_chip_armed(self, armed_chip):
        # Ensure at most one chip across all tag rows shows inline [✎ | 🗑] at a time
        for flow in (self.active_flow, self.pinned_flow, self.recent_flow):
            for i in range(flow.count()):
                item = flow.itemAt(i)
                w = item.widget() if item is not None else None
                if isinstance(w, TagChipWidget) and w is not armed_chip:
                    w.set_armed(False)
        self._relayout_heights()

    def _delete_tag_globally(self, tag: str):
        """Delete tag from recent list, active popover tags, AND all images in scene (undoable!)."""
        key = tag.lower()
        old_recent = get_recent_doc_tags(scene=self.view.scene, settings=self.view.settings)
        new_recent = [t for t in old_recent if t.lower() != key]
        old_all = get_all_doc_tags(scene=self.view.scene, settings=self.view.settings)
        new_all = [t for t in old_all if t.lower() != key]

        # Remove from current popover state
        self._active_tags = [t for t in self._active_tags if t.lower() != key]
        self._removed_batch_tags.add(key)
        self._added_batch_tags = [t for t in self._added_batch_tags if t.lower() != key]

        # Remove from all images in the scene + recent list atomically in one undo command
        changes = []
        for im in get_image_items(self.view.scene):
            old_tags = list(getattr(im, 'doc_tags', []))
            new_tags = [t for t in old_tags if t.lower() != key]
            if new_tags != old_tags:
                note = str(getattr(im, 'doc_note', '') or '')
                changes.append((im, old_tags, new_tags, note, note))

        self.view.undo_stack.push(commands.SetDocTagMetadata(
            changes,
            old_recent=old_recent,
            new_recent=new_recent,
            old_all_tags=old_all,
            new_all_tags=new_all,
            settings=self.view.settings,
            label=f'Delete Tag {tag}',
        ))
        self._initial_states = [
            (it, [t for t in ot if t.lower() != key], on)
            for it, ot, on in self._initial_states
        ]

        self._rebuild_chips()
        self._position_near_anchor()
        if hasattr(self.view, 'show_undo_toast'):
            self.view.show_undo_toast(f'已删除标签「#{tag}」')
        self.tag_input.setFocus()

    def _rename_tag_globally(self, old_tag: str, new_name: str = None):
        """Rename tag across active tags, recent list, and all images in scene (undoable!)."""
        if new_name is None:
            val, ok = QtWidgets.QInputDialog.getText(
                self,
                '重命名标签',
                f'将标签「{old_tag}」重命名为（同步更新全部图片与最近使用）：',
                text=old_tag,
            )
            if not ok:
                self._on_chip_armed(None)
                return
            new_name = val

        new_clean = str(new_name or '').strip().lstrip('#').strip()
        old_key = old_tag.lower()
        if not new_clean or new_clean == old_tag:
            self._on_chip_armed(None)
            return

        old_recent = get_recent_doc_tags(scene=self.view.scene, settings=self.view.settings)
        old_all = get_all_doc_tags(scene=self.view.scene, settings=self.view.settings)

        def _replace_in_list(lst):
            out = []
            seen = set()
            for t in lst:
                val = new_clean if t.lower() == old_key else t
                k = val.lower()
                if k not in seen:
                    seen.add(k)
                    out.append(val)
            return out

        new_recent = _replace_in_list(old_recent)
        if not any(t.lower() == new_clean.lower() for t in new_recent):
            new_recent.insert(0, new_clean)
        new_all = _replace_in_list(old_all)
        if not any(t.lower() == new_clean.lower() for t in new_all):
            new_all.insert(0, new_clean)

        self._active_tags = _replace_in_list(self._active_tags)
        self._added_batch_tags = _replace_in_list(self._added_batch_tags)
        self._removed_batch_tags.discard(old_key)

        changes = []
        for im in get_image_items(self.view.scene):
            old_tags = list(getattr(im, 'doc_tags', []))
            if any(t.lower() == old_key for t in old_tags):
                new_tags = _replace_in_list(old_tags)
                if new_tags != old_tags:
                    note = str(getattr(im, 'doc_note', '') or '')
                    changes.append((im, old_tags, new_tags, note, note))

        self.view.undo_stack.push(commands.SetDocTagMetadata(
            changes,
            old_recent=old_recent,
            new_recent=new_recent,
            old_all_tags=old_all,
            new_all_tags=new_all,
            settings=self.view.settings,
            label=f'Rename Tag {old_tag} -> {new_clean}',
        ))
        self._initial_states = [
            (it, _replace_in_list(ot), on)
            for it, ot, on in self._initial_states
        ]

        self._rebuild_chips()
        self._position_near_anchor()
        self.tag_input.setFocus()

    def sync_after_undo_redo(self):
        """Refresh open popover chips & initial snapshot after Undo/Redo."""
        if not self.isVisible() or not self._items:
            return
        self._initial_states = [
            (it, list(getattr(it, 'doc_tags', [])), str(getattr(it, 'doc_note', '') or ''))
            for it in self._items
        ]
        if len(self._items) == 1:
            self._active_tags = list(getattr(self._items[0], 'doc_tags', []))
        else:
            shared = list(getattr(self._items[0], 'doc_tags', []))
            for it in self._items[1:]:
                it_set = {t.lower() for t in getattr(it, 'doc_tags', [])}
                shared = [t for t in shared if t.lower() in it_set]
            self._active_tags = shared
        self._added_batch_tags = []
        self._removed_batch_tags = set()
        self._rebuild_chips()
        self._position_near_anchor()

    def _compute_recent_scroll_max_height(self) -> int:
        try:
            max_rows = max(1, int(self.view.settings.valueOrDefault('Tags/recent_max_rows')))
        except Exception:
            max_rows = 5
        # Each chip row is ~24px tall + 6px vertical spacing
        return max_rows * 24 + max(0, max_rows - 1) * 6 + 4

    def _update_recent_scroll_height(self):
        content_w = self.width() - 24
        if self.recent_flow.count() > 0:
            max_h = self._compute_recent_scroll_max_height()
            rh = self.recent_flow.heightForWidth(content_w)
            if rh > max_h:
                # Recompute with scrollbar width reserved so right edge never clips
                rh = self.recent_flow.heightForWidth(max(120, content_w - 8))
                self.recent_container.setFixedHeight(rh)
                self.recent_scroll.setFixedHeight(max_h)
            else:
                self.recent_container.setFixedHeight(max(24, rh))
                self.recent_scroll.setFixedHeight(max(24, rh))
        else:
            self.recent_container.setFixedHeight(0)
            self.recent_scroll.setFixedHeight(0)

    def _update_pinned_scroll_height(self):
        # Root margins (12+12) + pinned_section padding (8+8) + border (2) = 42px
        content_w = max(140, self.width() - 42)
        if not self.pinned_section.isHidden() and self.pinned_flow.count() > 0:
            max_h = 3 * 24 + 2 * 5 + 4  # up to 3 rows before scrolling
            ph = self.pinned_flow.heightForWidth(content_w)
            if ph > max_h:
                ph = self.pinned_flow.heightForWidth(max(120, content_w - 8))
                self.pinned_container.setFixedHeight(ph)
                self.pinned_scroll.setFixedHeight(max_h)
            else:
                self.pinned_container.setFixedHeight(max(22, ph))
                self.pinned_scroll.setFixedHeight(max(22, ph))
        else:
            self.pinned_container.setFixedHeight(0)
            self.pinned_scroll.setFixedHeight(0)

    def _relayout_heights(self):
        content_w = self.width() - 24
        if self._active_tags:
            ah = self.active_flow.heightForWidth(content_w)
            self.active_section.setFixedHeight(max(26, ah))
        else:
            self.active_section.setFixedHeight(0)

        self._update_pinned_scroll_height()
        self._update_recent_scroll_height()
        self.active_section.updateGeometry()
        self.pinned_container.updateGeometry()
        self.pinned_scroll.updateGeometry()
        self.pinned_section.updateGeometry()
        self.recent_container.updateGeometry()
        self.recent_scroll.updateGeometry()
        self.layout().invalidate()
        self.layout().activate()
        self._position_near_anchor()

    def _consume_input_text(self) -> bool:
        raw = self.tag_input.text().strip()
        if not raw:
            return False
        parts = [p.strip() for p in _SPLIT_TAGS_RE.split(raw) if p.strip()]
        if parts:
            self._add_tags_list(parts)
        self.tag_input.clear()
        return True

    def _on_input_return(self):
        self._consume_input_text()

    def _on_note_display_toggled(self, checked: bool):
        self.note_display_toggle_btn.setText('显示设置 ▾' if checked else '显示设置 ▸')
        self.note_opacity_widget.setVisible(checked)
        self._relayout_heights()

    def _on_note_opacity_changed(self, value: int):
        self.note_opacity_val.setText(f'{value}%')
        self.view.settings.setValue('Tags/doc_note_opacity', int(value))
        if hasattr(self.view, 'doc_note_overlay'):
            self.view.doc_note_overlay.set_idle_opacity(int(value))

    def _on_note_position_changed(self, pos_mode: str):
        self.view.settings.setValue('Tags/doc_note_position', pos_mode)
        if hasattr(self.view, 'doc_note_overlay'):
            self.view.doc_note_overlay.set_note_position(pos_mode)

    def _on_add_button(self):
        self._consume_input_text()
        self.tag_input.setFocus()

    def _rebuild_chips(self):
        # 1. Active tag chips
        self.active_flow.clear_widgets()
        if self._active_tags:
            self.empty_tags_lbl.hide()
            self.active_section.show()
            for tag in self._active_tags:
                chip = TagChipWidget(tag, mode='active', active=True, parent=self.active_section)
                chip.primary_clicked.connect(self._remove_tag)
                chip.actions_armed.connect(self._on_chip_armed)
                chip.rename_requested.connect(self._rename_tag_globally)
                chip.delete_requested.connect(self._delete_tag_globally)
                chip.show()
                self.active_flow.addWidget(chip)
        else:
            self.active_section.hide()
            self.empty_tags_lbl.show()

        # 1.5 Pinned default Level-1 category quick-pick chips (per-file independent)
        self.pinned_flow.clear_widgets()
        pinned_cat = get_pinned_doc_tag_category(
            settings=self.view.settings, filepath=self.view.filename)
        if pinned_cat:
            grouped = get_grouped_doc_tags(scene=self.view.scene, settings=self.view.settings)
            pinned_tags = []
            for c, ts in grouped:
                if c == pinned_cat:
                    pinned_tags = ts
                    break
            self.pinned_header.setText(f'★ {pinned_cat}')
            self.pinned_section.show()
            if pinned_tags:
                for tag in pinned_tags:
                    is_active = self._has_active_tag(tag)
                    chip = TagChipWidget(
                        tag, mode='recent', active=is_active, parent=self.pinned_container)
                    chip.primary_clicked.connect(self._toggle_recent_tag)
                    chip.actions_armed.connect(self._on_chip_armed)
                    chip.rename_requested.connect(self._rename_tag_globally)
                    chip.delete_requested.connect(self._delete_tag_globally)
                    chip.show()
                    self.pinned_flow.addWidget(chip)
            else:
                empty_pin = QtWidgets.QLabel(
                    '暂无标签（在右侧「所有 Tag」可右键切换默认快捷分类）',
                    self.pinned_container,
                )
                empty_pin.setStyleSheet(
                    'background: transparent; border: none; color: #7F8796; font-size: 11px;')
                empty_pin.ensurePolished()
                empty_pin.adjustSize()
                empty_pin.show()
                self.pinned_flow.addWidget(empty_pin)
        else:
            self.pinned_section.hide()

        # 2. Recent tag chips (FlowLayout inside scroll area — max count & rows from Settings)
        self.recent_flow.clear_widgets()
        try:
            max_recent = max(1, int(self.view.settings.valueOrDefault('Tags/recent_max_count')))
        except Exception:
            max_recent = 28
        recent = get_recent_doc_tags(scene=self.view.scene, settings=self.view.settings)
        self.recent_header_row.show()
        if recent:
            self.recent_header.setText('最近使用（左键选 · 右键改/删）：')
            self.recent_scroll.show()
            for tag in recent[:max_recent]:
                is_active = self._has_active_tag(tag)
                chip = TagChipWidget(tag, mode='recent', active=is_active, parent=self.recent_container)
                chip.primary_clicked.connect(self._toggle_recent_tag)
                chip.actions_armed.connect(self._on_chip_armed)
                chip.rename_requested.connect(self._rename_tag_globally)
                chip.delete_requested.connect(self._delete_tag_globally)
                chip.show()
                self.recent_flow.addWidget(chip)
        else:
            self.recent_header.setText('最近使用（暂无）：')
            self.recent_scroll.hide()

        if hasattr(self, 'all_tags_panel') and self.all_tags_panel.isVisible():
            self.all_tags_panel.refresh_data()

        self.active_section.updateGeometry()
        content_w = self.width() - 24  # left+right root margins (12 + 12)
        if self._active_tags:
            ah = self.active_flow.heightForWidth(content_w)
            self.active_section.setFixedHeight(max(26, ah))
        else:
            self.active_section.setFixedHeight(0)

        self._update_pinned_scroll_height()
        self._update_recent_scroll_height()
        self.pinned_container.updateGeometry()
        self.pinned_scroll.updateGeometry()
        self.pinned_section.updateGeometry()
        self.recent_container.updateGeometry()
        self.recent_scroll.updateGeometry()

        self.layout().invalidate()
        self.layout().activate()

    def commit_changes(self):
        """Commit any pending tag / note edits onto the undo stack."""
        if not self._items:
            return

        # Also flush any un-submitted text still sitting in tag_input
        self._consume_input_text()

        changes = []
        if len(self._items) == 1:
            item, old_tags, old_note = self._initial_states[0]
            new_tags = list(self._active_tags)
            new_note = self.note_edit.toPlainText().strip()
            if new_tags != old_tags or new_note != old_note:
                changes.append((item, old_tags, new_tags, old_note, new_note))
        else:
            for item, old_tags, old_note in self._initial_states:
                updated = [
                    t for t in old_tags if t.lower() not in self._removed_batch_tags
                ]
                existing_lower = {t.lower() for t in updated}
                for t in self._added_batch_tags:
                    if t.lower() not in existing_lower:
                        updated.append(t)
                        existing_lower.add(t.lower())
                if updated != old_tags:
                    changes.append((item, old_tags, updated, old_note, old_note))

        if changes:
            self.view.undo_stack.push(commands.SetDocTagMetadata(changes))
            used = []
            for _, _, nt, _, _ in changes:
                used.extend(nt)
            if used:
                record_recent_doc_tags(used, settings=self.view.settings)

        self._items = []
        self._initial_states = []

    def _on_all_tags_hovered(self):
        self.all_tags_panel.show_beside_popover()

    def _on_all_tags_clicked(self):
        if self.all_tags_panel.isVisible():
            self.all_tags_panel.hide()
        else:
            self.all_tags_panel.show_beside_popover()

    def _on_tag_category_changed(self, tag: str, new_category: str):
        set_doc_tag_category(tag, new_category, settings=self.view.settings)
        self._rebuild_chips()
        self._position_near_anchor()
        if self.all_tags_panel.isVisible():
            self.all_tags_panel.refresh_data()

    def _on_categories_changed(self):
        self._rebuild_chips()
        self._position_near_anchor()

    def hideEvent(self, event):
        if hasattr(self, 'all_tags_panel') and self.all_tags_panel.isVisible():
            self.all_tags_panel.hide()
        super().hideEvent(event)

    def commit_and_close(self):
        self.commit_changes()
        if hasattr(self, 'all_tags_panel') and self.all_tags_panel.isVisible():
            self.all_tags_panel.hide()
        self.hide()
        self.view.setFocus()
        if hasattr(self.view, 'doc_note_overlay'):
            self.view.doc_note_overlay.sync()

    def _open_standard_menu(self):
        anchor = QtCore.QPoint(self._anchor_point)
        self.commit_and_close()
        self.view.context_menu.exec(self.view.mapToGlobal(anchor))

    def eventFilter(self, obj, event):
        if obj is self.all_tags_btn:
            if event.type() == QtCore.QEvent.Type.Leave:
                self.all_tags_panel.schedule_hide()
            elif event.type() == QtCore.QEvent.Type.Enter:
                self.all_tags_panel.cancel_hide()
        if event.type() == QtCore.QEvent.Type.KeyPress:
            key = event.key()
            mods = event.modifiers()
            if key == Qt.Key.Key_Escape:
                self.commit_and_close()
                return True
            if mods & Qt.KeyboardModifier.ControlModifier:
                if key == Qt.Key.Key_Z:
                    # Inside empty tag_input, let Ctrl+Z undo deleted/renamed tags directly!
                    if obj is self.tag_input and not self.tag_input.text():
                        if mods & Qt.KeyboardModifier.ShiftModifier:
                            self.view.on_action_redo()
                        else:
                            self.view.on_action_undo()
                        return True
                if key == Qt.Key.Key_Y:
                    if obj is self.tag_input and not self.tag_input.text():
                        self.view.on_action_redo()
                        return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if mods & Qt.KeyboardModifier.ControlModifier:
                    self.commit_and_close()
                    return True
                # Inside note_edit, plain Enter inserts a normal newline (handled by QPlainTextEdit)
        return super().eventFilter(obj, event)
