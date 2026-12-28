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

from functools import partial
import ctypes
import logging
import os
import os.path
import sys
import time

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from beeref.actions import ActionsMixin, actions
from beeref import commands
from beeref.config import CommandlineArgs, BeeSettings, KeyboardSettings
from beeref import constants
from beeref import fileio
from beeref.fileio.errors import IMG_LOADING_ERROR_MSG
from beeref.fileio.export import exporter_registry, ImagesToDirectoryExporter
from beeref import widgets
from beeref.widgets.doc_tag_popover import DocNoteOverlay, DocTagModeBadge, DocTagPopover, UndoToast
from beeref.widgets.tag_search import TagSearchOverlay
from beeref.widgets.text_format_bar import TextFormatBar
from beeref.items import BeePixmapItem, BeeTextItem
from beeref.main_controls import MainControlsMixin
from beeref.scene import BeeGraphicsScene
from beeref.theme import apply_windows_dark_titlebar
from beeref.utils import get_file_extension_from_format, qcolor_to_hex


commandline_args = CommandlineArgs()
logger = logging.getLogger(__name__)


class BeeGraphicsView(MainControlsMixin,
                      QtWidgets.QGraphicsView,
                      ActionsMixin):

    PAN_MODE = 1
    ZOOM_MODE = 2
    SAMPLE_COLOR_MODE = 3

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.parent = parent
        self.settings = BeeSettings()
        self.keyboard_settings = KeyboardSettings()
        self.welcome_overlay = widgets.welcome_overlay.WelcomeOverlay(self)

        self.setBackgroundBrush(
            QtGui.QBrush(QtGui.QColor(*constants.COLORS['Scene:Backdrop'])))
        self.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        # FullViewportUpdate prevents any ghosting/tearing of dynamic canvas & Tag radius rings during drag
        self.setViewportUpdateMode(
            QtWidgets.QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

        self.undo_stack = QtGui.QUndoStack(self)
        self.undo_stack.setUndoLimit(100)
        self.undo_stack.canRedoChanged.connect(self.on_can_redo_changed)
        self.undo_stack.canUndoChanged.connect(self.on_can_undo_changed)
        self.undo_stack.cleanChanged.connect(self.on_undo_clean_changed)

        self.filename = None
        self.previous_transform = None
        self.active_mode = None
        self._space_held = False
        self._space_press_ts = 0.0
        self._space_panned = False
        self._suppress_next_context_menu = False

        self.scene = BeeGraphicsScene(self.undo_stack)
        self.scene.changed.connect(self.on_scene_changed)
        self.scene.selectionChanged.connect(self.on_selection_changed)
        self.scene.cursor_changed.connect(self.on_cursor_changed)
        self.scene.cursor_cleared.connect(self.on_cursor_cleared)
        self.setScene(self.scene)

        # Context menu and actions
        self.build_menu_and_actions()
        self.control_target = self
        self.init_main_controls(main_window=parent)

        # Ctrl+F floating Tag search overlay, text format bar, Document Tag popover & focus anim
        self.tag_search_overlay = TagSearchOverlay(self)
        self.text_format_bar = TextFormatBar(self)
        self.doc_tag_popover = DocTagPopover(self)
        self.doc_tag_mode_badge = DocTagModeBadge(self)
        self.doc_note_overlay = DocNoteOverlay(self)
        self.undo_toast = UndoToast(self)
        self.doc_tag_mode_badge.exit_clicked.connect(
            lambda: self.on_action_toggle_doc_tag_mode(False))
        if self.scene.doc_tag_mode:
            self.doc_tag_mode_badge.show()
            self.doc_tag_mode_badge.reposition()
        self._focus_anim = None
        self._focus_clear_timer = QtCore.QTimer(self)
        self._focus_clear_timer.setSingleShot(True)
        self._focus_clear_timer.timeout.connect(self.scene.clear_focus_highlight)

        # Hold-Alt Tag Peek mode: lightweight 50ms hardware poll when window is active
        # guarantees 100% instant, zero-miss Alt detection on Windows (even after clicking items/menus)
        self._alt_poll_timer = QtCore.QTimer(self)
        self._alt_poll_timer.setInterval(45)
        self._alt_poll_timer.timeout.connect(self._poll_alt_key)
        self._alt_poll_timer.start()

        self._ctrl_peek_anim_timer = QtCore.QTimer(self)
        self._ctrl_peek_anim_timer.setInterval(16)
        self._ctrl_peek_anim_timer.timeout.connect(self._tick_tag_peek)
        if self.parent is not None:
            self.parent.installEventFilter(self)
        self.scene.installEventFilter(self)

        # Load files given via command line
        if commandline_args.filenames:
            fn = commandline_args.filenames[0]
            if fileio.is_project_file(fn):
                self.open_from_file(fn)
            else:
                self.do_insert_images(commandline_args.filenames)

        self.update_window_title()

    @property
    def filename(self):
        return self._filename

    @filename.setter
    def filename(self, value):
        self._filename = value
        self.update_window_title()
        if value:
            self.settings.update_recent_files(value)
            self.update_menu_and_actions()

    def cancel_active_modes(self):
        if hasattr(self, 'doc_tag_popover') and self.doc_tag_popover.isVisible():
            self.doc_tag_popover.commit_and_close()
        self.scene.cancel_active_modes()
        self.cancel_sample_color_mode()
        self.active_mode = None

    def cancel_sample_color_mode(self):
        logger.debug('Cancel sample color mode')
        self.active_mode = None
        self.viewport().unsetCursor()
        if hasattr(self, 'sample_color_widget'):
            self.sample_color_widget.hide()
            del self.sample_color_widget
        if self.scene.has_multi_selection():
            self.scene.multi_select_item.bring_to_front()

    def update_window_title(self):
        clean = self.undo_stack.isClean()
        if clean and not self.filename:
            title = constants.APPNAME
        else:
            name = os.path.basename(self.filename or '[Untitled]')
            clean = '' if clean else '*'
            title = f'{name}{clean} - {constants.APPNAME}'
        self.parent.setWindowTitle(title)

    def _has_active_overlay(self) -> bool:
        return bool(
            (hasattr(self, 'doc_tag_popover') and self.doc_tag_popover.isVisible())
            or (hasattr(self, 'tag_search_overlay') and self.tag_search_overlay.isVisible())
            or (hasattr(self, 'text_format_bar') and self.text_format_bar.isVisible())
            or QtWidgets.QApplication.activeModalWidget() is not None
        )

    def on_scene_changed(self, region):
        if not self.scene.items():
            logger.debug('No items in scene')
            self.setTransform(QtGui.QTransform())
            self.welcome_overlay.setFocus()
            self.clearFocus()
            self.welcome_overlay.show()
            self.actiongroup_set_enabled('active_when_items_in_scene', False)
        else:
            if self.welcome_overlay.isVisible():
                self.welcome_overlay.clearFocus()
                self.welcome_overlay.hide()
            if not self._has_active_overlay() and not self.hasFocus():
                self.setFocus()
            self.actiongroup_set_enabled('active_when_items_in_scene', True)
        self.recalc_scene_rect()
        if hasattr(self, 'text_format_bar') and self.text_format_bar.isVisible():
            self.text_format_bar.reposition()
        if hasattr(self, 'doc_note_overlay') and self.doc_note_overlay.isVisible():
            self.doc_note_overlay.reposition()
        if hasattr(self, 'undo_toast') and self.undo_toast.isVisible():
            self.undo_toast.reposition()

    def on_can_redo_changed(self, can_redo):
        self.actiongroup_set_enabled('active_when_can_redo', can_redo)

    def on_can_undo_changed(self, can_undo):
        self.actiongroup_set_enabled('active_when_can_undo', can_undo)

    def on_undo_clean_changed(self, clean):
        self.update_window_title()

    def _has_focus_highlight(self) -> bool:
        return bool(
            getattr(self.scene, 'focus_highlight_items', None)
            or getattr(self.scene, 'focused_tag', None) is not None
        )

    def on_context_menu(self, point):
        if self._suppress_next_context_menu:
            self._suppress_next_context_menu = False
            return
        if self.tag_search_overlay.isVisible():
            self.tag_search_overlay.close_overlay()
            self.scene.clear_focus_highlight()
            return
        if self._has_focus_highlight():
            self.tag_search_overlay.open_overlay(preserve_selection=True)
            return
        if hasattr(self, 'doc_tag_popover') and self.doc_tag_popover.isVisible():
            self.doc_tag_popover.commit_and_close()

        # In Document Tag Mode, right-clicking an image pops up the floating Tag & Note editor
        # (hold Shift+Right-Click or click empty canvas to open the standard context menu).
        shift_held = bool(
            QtWidgets.QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier
        )
        if self.scene.doc_tag_mode and not shift_held:
            vp_pos = self.viewport().mapFrom(self, point)
            hit_item = self.itemAt(vp_pos)
            target_items = []
            if isinstance(hit_item, BeePixmapItem):
                selected_imgs = [
                    it for it in self.scene.selectedItems(user_only=True)
                    if isinstance(it, BeePixmapItem)
                ]
                if hit_item.isSelected() and len(selected_imgs) > 1:
                    target_items = selected_imgs
                else:
                    self.scene.deselect_all_items()
                    hit_item.setSelected(True)
                    target_items = [hit_item]
            elif hit_item is self.scene.multi_select_item:
                selected_imgs = [
                    it for it in self.scene.selectedItems(user_only=True)
                    if isinstance(it, BeePixmapItem)
                ]
                if selected_imgs:
                    target_items = selected_imgs

            if target_items:
                self.text_format_bar.hide()
                if self.tag_search_overlay.isVisible():
                    self.tag_search_overlay.close_overlay()
                self.doc_tag_popover.open_for_items(target_items, point)
                return

        self.context_menu.exec(self.mapToGlobal(point))

    def get_supported_image_formats(self, cls):
        formats = []

        for f in cls.supportedImageFormats():
            string = f'*.{f.data().decode()}'
            formats.extend((string, string.upper()))
        return ' '.join(formats)

    def get_view_center(self):
        return QtCore.QPoint(round(self.size().width() / 2),
                             round(self.size().height() / 2))

    def clear_scene(self):
        logging.debug('Clearing scene...')
        self.cancel_active_modes()
        if hasattr(self, 'text_format_bar'):
            self.text_format_bar.hide()
        if hasattr(self, 'tag_search_overlay') and self.tag_search_overlay.isVisible():
            self.tag_search_overlay.close_overlay()
        if hasattr(self, 'doc_note_overlay'):
            self.doc_note_overlay.set_hovered_image(None)
            self.doc_note_overlay.hide()
        self.scene.clear()
        self.undo_stack.clear()
        self.filename = None
        self.setTransform(QtGui.QTransform())

    def reset_previous_transform(self, toggle_item=None):
        if (self.previous_transform
                and self.previous_transform['toggle_item'] != toggle_item):
            self.previous_transform = None

    def fit_rect(self, rect, toggle_item=None):
        if toggle_item and self.previous_transform:
            logger.debug('Fit view: Reset to previous')
            self.setTransform(self.previous_transform['transform'])
            self.centerOn(self.previous_transform['center'])
            self.previous_transform = None
            return
        if toggle_item:
            self.previous_transform = {
                'toggle_item': toggle_item,
                'transform': QtGui.QTransform(self.transform()),
                'center': self.mapToScene(self.get_view_center()),
            }
        else:
            self.previous_transform = None

        logger.debug(f'Fit view: {rect}')
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        self.recalc_scene_rect()
        # It seems to be more reliable when we fit a second time
        # Sometimes a changing scene rect can mess up the fitting
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        logger.trace('Fit view done')

    def get_confirmation_unsaved_changes(self, msg):
        confirm = self.settings.valueOrDefault('Save/confirm_close_unsaved')
        if confirm and not self.undo_stack.isClean():
            answer = QtWidgets.QMessageBox.question(
                self,
                'Discard unsaved changes?',
                msg,
                QtWidgets.QMessageBox.StandardButton.Yes |
                QtWidgets.QMessageBox.StandardButton.Cancel)
            return answer == QtWidgets.QMessageBox.StandardButton.Yes

        return True

    def on_action_new_scene(self):
        confirm = self.get_confirmation_unsaved_changes(
            'There are unsaved changes. '
            'Are you sure you want to open a new scene?')
        if confirm:
            self.clear_scene()

    def on_action_new_window(self):
        """Launch a new independent TagRef window."""
        import subprocess
        import sys
        if getattr(sys, 'frozen', False):
            cmd = [sys.executable]
        else:
            cmd = [sys.executable, '-m', 'beeref']
        try:
            subprocess.Popen(cmd, cwd=os.getcwd())
        except Exception as e:
            logger.exception('Failed to launch new TagRef window: %s', e)
            widgets.BeeNotification(self, f'无法打开新窗口：{e}')

    def on_action_close_scene(self):
        """Close the current board (auto-saving if enabled); if already empty, close window."""
        if not self.scene.items() and not self.filename:
            self.parent.close()
            return
        if self.tag_search_overlay.isVisible():
            self.tag_search_overlay.close_overlay()
        if not self.handle_close_save():
            return
        closed_path = self.filename
        closed_name = os.path.basename(closed_path) if closed_path else None
        if closed_path:
            self.settings.update_recent_files(closed_path)
        self.clear_scene()
        if closed_name:
            widgets.BeeNotification(self, f'已关闭画布：{closed_name}')

    def on_action_fit_scene(self):
        self.fit_rect(self.scene.itemsBoundingRect())

    def on_action_fit_selection(self):
        self.fit_rect(self.scene.itemsBoundingRect(selection_only=True))

    def on_action_focus_selection(self):
        """PureRef-style Space toggle:
        - With selection: fit selected item(s) to window; press again to restore.
        - Without selection: zoom out to fit all items; press again to restore.
        """
        self.cancel_active_modes()
        selected = self.scene.selectedItems(user_only=True)
        if selected:
            toggle_key = tuple(id(i) for i in selected)
            rect = self.scene.itemsBoundingRect(selection_only=True)
            self.fit_rect(rect, toggle_item=toggle_key)
        elif self.scene.items():
            rect = self.scene.itemsBoundingRect()
            self.fit_rect(rect, toggle_item='__scene_all__')

    def on_action_fullscreen(self, checked):
        if checked:
            self.parent.showFullScreen()
        else:
            self.parent.showNormal()

    def on_action_always_on_top(self, checked):
        self.parent.setWindowFlag(
            Qt.WindowType.WindowStaysOnTopHint, on=checked)
        self.parent.destroy()
        self.parent.create()
        apply_windows_dark_titlebar(self.parent)
        self.parent.show()

    def on_action_show_scrollbars(self, checked):
        if checked:
            self.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        else:
            self.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def on_action_show_menubar(self, checked):
        if checked:
            self.parent.setMenuBar(self.create_menubar())
        else:
            self.parent.setMenuBar(None)

    def on_action_show_titlebar(self, checked):
        self.parent.setWindowFlag(
            Qt.WindowType.FramelessWindowHint, on=not checked)
        self.parent.destroy()
        self.parent.create()
        apply_windows_dark_titlebar(self.parent)
        self.parent.show()

    def on_action_toggle_doc_tag_mode(self, checked):
        enabled = bool(checked)
        self.scene.doc_tag_mode = enabled
        self.settings.setValue('Tags/doc_tag_mode', enabled)
        qaction = actions.actions['toggle_doc_tag_mode'].qaction
        if qaction is not None and qaction.isChecked() != enabled:
            qaction.blockSignals(True)
            qaction.setChecked(enabled)
            qaction.blockSignals(False)

        # During __init__ -> build_menu_and_actions, UI overlays aren't created yet
        if not hasattr(self, 'doc_tag_popover'):
            return

        if enabled:
            if hasattr(self, '_ctrl_peek_anim_timer'):
                self._stop_tag_peek()
            self.doc_tag_mode_badge.show()
            self.doc_tag_mode_badge.reposition()
            self.doc_tag_mode_badge.raise_()
            widgets.BeeNotification(
                self, '已开启【文档标签模式】：右键点击图片即可添加标签与备注，Ctrl+F 可搜标签和描述')
        else:
            if self.doc_tag_popover.isVisible():
                self.doc_tag_popover.commit_and_close()
            self.doc_tag_mode_badge.hide()
            widgets.BeeNotification(
                self, '已退出文档标签模式，恢复常规画布 Tag 模式')

        if hasattr(self, 'tag_search_overlay') and self.tag_search_overlay.isVisible():
            self.tag_search_overlay.refresh_results()
        if hasattr(self, 'doc_note_overlay'):
            self.doc_note_overlay.sync()
        self.scene._refresh_foreground()

    def on_action_search_tags(self):
        self.cancel_active_modes()
        self.text_format_bar.hide()
        if self.tag_search_overlay.isVisible():
            self.tag_search_overlay.search_input.setFocus()
            self.tag_search_overlay.search_input.selectAll()
        else:
            self.tag_search_overlay.open_overlay()

    def on_action_select_tag_group(self):
        self.cancel_active_modes()
        imgs = self.scene.select_tag_group()
        if not imgs:
            widgets.BeeNotification(self, '请先选中一个文字 Tag')

    def on_action_toggle_tag_links(self, checked):
        self.scene.show_all_tag_links = bool(checked)
        self.scene.update()

    def apply_radius_to_all_tags(self, radius: float):
        """Apply a unified radius to all existing text Tags and save as default for new ones."""
        radius = max(120.0, min(50000.0, float(radius)))
        self.settings.setValue('Tags/default_radius', int(round(radius)))
        # Ensure global cap doesn't override per-tag radius unless explicitly 0
        if self.settings.valueOrDefault('Tags/max_distance') != 0:
            self.settings.setValue('Tags/max_distance', int(round(radius)))
        count = 0
        for item in self.scene.items():
            if getattr(item, 'TYPE', None) == 'text':
                item.tag_radius = radius
                count += 1
        self.scene._refresh_foreground()
        widgets.BeeNotification(
            self, f'已将 {count} 个 Tag 半径统一设为 {int(round(radius))}（新建文字默认使用此半径）')

    def on_action_set_all_tag_radius(self):
        self.cancel_active_modes()
        cur = int(self.settings.valueOrDefault('Tags/default_radius'))
        val, ok = QtWidgets.QInputDialog.getInt(
            self,
            '统一设置所有 Tag 半径',
            '输入新的吸附半径（像素，后续新建文字也将默认使用此半径）：',
            value=cur,
            min=120,
            max=50000,
            step=200,
        )
        if ok:
            self.apply_radius_to_all_tags(val)

    def on_action_set_tag_idle_opacity(self):
        """Show a compact real-time slider dialog to adjust idle (non-Alt) Tag opacity."""
        self.cancel_active_modes()
        orig_pct = int(round(self.scene.tag_idle_opacity * 100))

        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle('调整平时 Tag 透明度')
        dlg.setFixedWidth(340)

        layout = QtWidgets.QVBoxLayout(dlg)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hint = QtWidgets.QLabel(
            '拖动滑块调整平时（未按住 Alt 时）所有 Tag 的透明度：\n'
            '0% = 平时完全隐藏（按住 Alt 或 Ctrl+F 时浮现），100% = 常亮',
            dlg,
        )
        hint.setWordWrap(True)
        hint.setStyleSheet('color: #B0B0B0; font-size: 12px;')
        layout.addWidget(hint)

        row = QtWidgets.QHBoxLayout()
        slider = QtWidgets.QSlider(Qt.Orientation.Horizontal, dlg)
        slider.setRange(0, 100)
        slider.setValue(orig_pct)
        row.addWidget(slider, 1)

        val_label = QtWidgets.QLabel(f'{orig_pct}%', dlg)
        val_label.setFixedWidth(42)
        val_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        val_label.setStyleSheet('color: #52A8F2; font-weight: 600;')
        row.addWidget(val_label)
        layout.addLayout(row)

        def _on_slide(val):
            val_label.setText(f'{val}%')
            self.scene.tag_idle_opacity = val / 100.0
            self.viewport().update()

        slider.valueChanged.connect(_on_slide)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel,
            dlg,
        )
        ok_btn = buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        cancel_btn = buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        if ok_btn:
            ok_btn.setText('确定')
        if cancel_btn:
            cancel_btn.setText('取消')
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)

        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            final_pct = slider.value()
            self.settings.setValue('Tags/idle_opacity', final_pct)
            self.scene.tag_idle_opacity = final_pct / 100.0
        else:
            self.scene.tag_idle_opacity = orig_pct / 100.0
        self.viewport().update()

    def smooth_focus_rect(self, target_rect, focus_tag=None, highlight_items=None):
        """Smoothly pan & zoom viewport to frame target_rect with comfortable margin."""
        if target_rect.isNull() or target_rect.isEmpty():
            return

        # Expand target_rect by 16% margin so tag + images breathe nicely
        pad_x = max(40.0, target_rect.width() * 0.16)
        pad_y = max(40.0, target_rect.height() * 0.16)
        padded = target_rect.adjusted(-pad_x, -pad_y, pad_x, pad_y)

        vp_rect = self.viewport().rect()
        if vp_rect.width() <= 0 or vp_rect.height() <= 0:
            self.fit_rect(padded)
            return

        start_scale = self.get_scale()
        start_center = self.mapToScene(self.get_view_center())

        target_scale = min(
            vp_rect.width() / max(1.0, padded.width()),
            vp_rect.height() / max(1.0, padded.height()),
        )
        # Prevent excessive zoom-in on tiny single tags
        target_scale = max(0.02, min(target_scale, 3.0))
        target_center = padded.center()

        # Ensure sceneRect covers both start and target so centering never clips
        union_rect = self.sceneRect().united(padded.adjusted(-500, -500, 500, 500))
        self.setSceneRect(union_rect)

        if self._focus_anim is not None:
            self._focus_anim.stop()

        anim = QtCore.QVariantAnimation(self)
        anim.setDuration(240)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)

        def _step(t):
            cur_scale = start_scale + (target_scale - start_scale) * t
            cx = start_center.x() + (target_center.x() - start_center.x()) * t
            cy = start_center.y() + (target_center.y() - start_center.y()) * t
            self.setTransform(QtGui.QTransform.fromScale(cur_scale, cur_scale))
            self.centerOn(QtCore.QPointF(cx, cy))

        def _done():
            self.scene.on_view_scale_change()
            self.recalc_scene_rect()

        anim.valueChanged.connect(_step)
        anim.finished.connect(_done)
        self._focus_anim = anim
        anim.start()

        # Keep matched tag + its associated images highlighted persistently
        # until the user explicitly exits with Esc or Right-Click
        self._focus_clear_timer.stop()
        self.scene.set_focus_highlight(focus_tag, highlight_items or [])

    def on_action_move_window(self):
        if self.welcome_overlay.isHidden():
            self.on_action_movewin_mode()
        else:
            self.welcome_overlay.on_action_movewin_mode()

    def show_undo_toast(self, message: str, seconds: int = None):
        if hasattr(self, 'undo_toast'):
            self.undo_toast.show_message(message, seconds=seconds)

    def on_action_undo(self):
        logger.debug('Undo: %s' % self.undo_stack.undoText())
        if hasattr(self, 'undo_toast') and self.undo_toast.isVisible():
            self.undo_toast.hide()
        if not (hasattr(self, 'doc_tag_popover') and self.doc_tag_popover.isVisible()):
            self.cancel_active_modes()
        self.undo_stack.undo()
        if hasattr(self, 'doc_tag_popover') and self.doc_tag_popover.isVisible():
            self.doc_tag_popover.sync_after_undo_redo()
        if hasattr(self, 'doc_note_overlay'):
            self.doc_note_overlay.sync()

    def on_action_redo(self):
        logger.debug('Redo: %s' % self.undo_stack.redoText())
        if not (hasattr(self, 'doc_tag_popover') and self.doc_tag_popover.isVisible()):
            self.cancel_active_modes()
        self.undo_stack.redo()
        if hasattr(self, 'doc_tag_popover') and self.doc_tag_popover.isVisible():
            self.doc_tag_popover.sync_after_undo_redo()
        if hasattr(self, 'doc_note_overlay'):
            self.doc_note_overlay.sync()

    def on_action_select_all(self):
        self.scene.select_all_items()

    def on_action_deselect_all(self):
        self.scene.deselect_all_items()

    def on_action_delete_items(self):
        logger.debug('Deleting items...')
        self.cancel_active_modes()
        items = self.scene.selectedItems(user_only=True)
        if not items:
            return
        self.undo_stack.push(commands.DeleteItems(self.scene, items))
        if hasattr(self, 'doc_note_overlay'):
            self.doc_note_overlay.sync()

    def on_action_cut(self):
        logger.debug('Cutting items...')
        self.on_action_copy()
        self.undo_stack.push(
            commands.DeleteItems(
                self.scene, self.scene.selectedItems(user_only=True)))

    def on_action_raise_to_top(self):
        self.scene.raise_to_top()

    def on_action_lower_to_bottom(self):
        self.scene.lower_to_bottom()

    def on_action_normalize_height(self):
        self.scene.normalize_height()

    def on_action_normalize_width(self):
        self.scene.normalize_width()

    def on_action_normalize_size(self):
        self.scene.normalize_size()

    def on_action_arrange_horizontal(self):
        self.scene.arrange()

    def on_action_arrange_vertical(self):
        self.scene.arrange(vertical=True)

    def on_action_arrange_natural(self):
        self.scene.arrange_natural()

    def on_action_arrange_optimal(self):
        self.scene.arrange_optimal()

    def on_action_arrange_random(self):
        self.scene.arrange_random()

    def on_action_arrange_square(self):
        self.scene.arrange_square()

    def on_action_change_opacity(self):
        images = list(filter(
            lambda item: item.is_image,
            self.scene.selectedItems(user_only=True)))
        widgets.ChangeOpacityDialog(self, images, self.undo_stack)

    def on_action_grayscale(self, checked):
        images = list(filter(
            lambda item: item.is_image,
            self.scene.selectedItems(user_only=True)))
        if images:
            self.undo_stack.push(
                commands.ToggleGrayscale(images, checked))

    def on_action_crop(self):
        self.scene.crop_items()

    def on_action_annotate_image(self):
        """Open PixPin-style inline annotation editor for the selected image (Ctrl+E)."""
        self.cancel_active_modes()
        selected = [
            it for it in self.scene.selectedItems(user_only=True)
            if isinstance(it, BeePixmapItem)
        ]
        if len(selected) != 1:
            widgets.BeeNotification(self, '请先选中单张图片再按 Ctrl+E 编辑标注')
            return
        item = selected[0]
        if item.pixmap().isNull():
            return

        from beeref.widgets.image_annotator import ImageAnnotatorDialog
        orig_qimg = item.load_original_qimage() if item.has_original_backup() else None
        dlg = ImageAnnotatorDialog(
            item.pixmap().toImage(), original_qimage=orig_qimg, parent=self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            if dlg.canvas.annotations:
                new_img = dlg.result_image()
                self.undo_stack.push(commands.ReplacePixmap(item, new_img))
                widgets.BeeNotification(self, '已保存图片标注（随时可还原编辑前原图）')
            elif dlg.restored_to_original:
                new_img = dlg.result_image()
                self.undo_stack.push(
                    commands.ReplacePixmap(item, new_img, restoring_original=True))
                widgets.BeeNotification(self, '已还原为编辑前原图')

    def on_action_restore_original_image(self):
        """Restore selected annotated image(s) back to their un-annotated original."""
        self.cancel_active_modes()
        selected = [
            it for it in self.scene.selectedItems(user_only=True)
            if isinstance(it, BeePixmapItem)
        ]
        restored = 0
        self.undo_stack.beginMacro('Restore Original Images')
        for item in selected:
            if not item.has_original_backup():
                continue
            orig_img = item.load_original_qimage()
            if not orig_img.isNull():
                self.undo_stack.push(
                    commands.ReplacePixmap(item, orig_img, restoring_original=True))
                restored += 1
        self.undo_stack.endMacro()

        if restored:
            widgets.BeeNotification(self, f'已还原 {restored} 张图片为编辑前原图')
        else:
            widgets.BeeNotification(self, '所选图片未经过标注编辑或已是原图')

    def on_action_trim_transparent_selected(self):
        n = self.scene.trim_transparent_images(all_images=False)
        if n > 0:
            widgets.BeeNotification(self, f'已自动裁切 {n} 张图片的透明边缘（Ctrl+Z 可撤销）')
        else:
            widgets.BeeNotification(self, '选中的图片没有可裁切的透明边缘')

    def on_action_trim_transparent_all(self):
        n = self.scene.trim_transparent_images(all_images=True)
        if n > 0:
            widgets.BeeNotification(self, f'已自动裁切画布上全部 {n} 张含透明边缘的图片（Ctrl+Z 可撤销）')
        else:
            widgets.BeeNotification(self, '画布上没有可裁切透明边缘的图片')

    def on_action_flip_horizontally(self):
        self.scene.flip_items(vertical=False)

    def on_action_flip_vertically(self):
        self.scene.flip_items(vertical=True)

    def on_action_reset_scale(self):
        self.cancel_active_modes()
        self.undo_stack.push(commands.ResetScale(
            self.scene.selectedItems(user_only=True)))

    def on_action_reset_rotation(self):
        self.cancel_active_modes()
        self.undo_stack.push(commands.ResetRotation(
            self.scene.selectedItems(user_only=True)))

    def on_action_reset_flip(self):
        self.cancel_active_modes()
        self.undo_stack.push(commands.ResetFlip(
            self.scene.selectedItems(user_only=True)))

    def on_action_reset_crop(self):
        self.cancel_active_modes()
        self.undo_stack.push(commands.ResetCrop(
            self.scene.selectedItems(user_only=True)))

    def on_action_reset_transforms(self):
        self.cancel_active_modes()
        self.undo_stack.push(commands.ResetTransforms(
            self.scene.selectedItems(user_only=True)))

    def on_action_show_color_gamut(self):
        widgets.color_gamut.GamutDialog(self, self.scene.selectedItems()[0])

    def on_action_sample_color(self):
        self.cancel_active_modes()
        logger.debug('Entering sample color mode')
        self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        self.active_mode = self.SAMPLE_COLOR_MODE

        if self.scene.has_multi_selection():
            # We don't want to sample the multi select item, so
            # temporarily send it to the back:
            self.scene.multi_select_item.lower_behind_selection()

        pos = self.mapFromGlobal(self.cursor().pos())
        self.sample_color_widget = widgets.SampleColorWidget(
            self,
            pos,
            self.scene.sample_color_at(self.mapToScene(pos)))

    def on_items_loaded(self, value):
        logger.debug('On items loaded: add queued items')
        self.scene.add_queued_items()

    def on_loading_finished(self, filename, errors):
        if errors:
            QtWidgets.QMessageBox.warning(
                self,
                'Problem loading file',
                ('<p>Problem loading file %s</p>'
                 '<p>%s</p>') % (filename, '<br/>'.join(str(e) for e in errors)))
        else:
            self.scene.add_queued_items()
            self.on_action_fit_scene()
            if fileio.is_pur_file(filename):
                # Read-only import from PureRef .pur: keep filename unset so user
                # saves as compact .pref without overwriting their original .pur
                self.filename = None
                count = len([i for i in self.scene.items()
                             if getattr(i, 'TYPE', None) == 'pixmap'])
                widgets.BeeNotification(
                    self,
                    f'已导入 {os.path.basename(filename)}（{count} 张图），按 Ctrl+S 可存为超省空间的 .trf 文件')
            else:
                self.filename = filename

    def on_action_open_recent_file(self, filename):
        confirm = self.get_confirmation_unsaved_changes(
            'There are unsaved changes. '
            'Are you sure you want to open a new scene?')
        if confirm:
            self.open_from_file(filename)

    def open_from_file(self, filename):
        logger.info(f'Opening file {filename}')
        self.clear_scene()
        loader = fileio.load_pur if fileio.is_pur_file(filename) else fileio.load_bee
        self.worker = fileio.ThreadedIO(
            loader, filename, self.scene)
        self.worker.progress.connect(self.on_items_loaded)
        self.worker.finished.connect(self.on_loading_finished)
        self.progress = widgets.BeeProgressDialog(
            f'Loading {filename}',
            worker=self.worker,
            parent=self)
        self.worker.start()

    def on_action_open(self):
        confirm = self.get_confirmation_unsaved_changes(
            'There are unsaved changes. '
            'Are you sure you want to open a new scene?')
        if not confirm:
            return

        self.cancel_active_modes()
        filename, f = QtWidgets.QFileDialog.getOpenFileName(
            parent=self,
            caption='Open Reference Board',
            filter=';;'.join((
                f'{constants.APPNAME} / PureRef (*.trf *.pur *.pref *.bee)',
                f'{constants.APPNAME} File (*.trf)',
                'PureRef File (*.pur)',
                'Legacy Files (*.pref *.bee)',
            )))
        if filename:
            filename = os.path.normpath(filename)
            self.open_from_file(filename)

    def on_saving_finished(self, filename, errors):
        if errors:
            QtWidgets.QMessageBox.warning(
                self,
                'Problem saving file',
                ('<p>Problem saving file %s</p>'
                 '<p>File/directory not accessible</p>') % filename)
        else:
            self.filename = filename
            self.undo_stack.setClean()

    def do_save(self, filename, create_new, embedded_portable=False):
        if not fileio.is_bee_file(filename):
            filename = f'{filename}{fileio.DEFAULT_PROJECT_EXT}'
        self.worker = fileio.ThreadedIO(
            fileio.save_bee, filename, self.scene,
            create_new=create_new,
            embedded_portable=embedded_portable)
        self.worker.finished.connect(self.on_saving_finished)
        self.progress = widgets.BeeProgressDialog(
            f'Saving {filename}',
            worker=self.worker,
            parent=self)
        self.worker.start()

    def on_action_save_as(self):
        self.cancel_active_modes()
        directory = os.path.dirname(self.filename) if self.filename else None
        filename, f = QtWidgets.QFileDialog.getSaveFileName(
            parent=self,
            caption='Save Reference Board',
            directory=directory,
            filter=f'{constants.APPNAME} File (*.trf);;Legacy BeeRef File (*.bee)')
        if filename:
            self.do_save(filename, create_new=True)

    def on_action_save_portable(self):
        """Export a self-contained .trf with all images embedded as compact WebP."""
        self.cancel_active_modes()
        directory = os.path.dirname(self.filename) if self.filename else None
        filename, f = QtWidgets.QFileDialog.getSaveFileName(
            parent=self,
            caption='Save Portable Copy (Embedded WebP)',
            directory=directory,
            filter=f'{constants.APPNAME} Portable File (*.trf)')
        if filename:
            self.do_save(filename, create_new=True, embedded_portable=True)

    def on_action_save(self):
        self.cancel_active_modes()
        if not self.filename:
            self.on_action_save_as()
        else:
            self.do_save(self.filename, create_new=False)

    def on_action_export_scene(self):
        directory = os.path.dirname(self.filename) if self.filename else None
        filename, formatstr = QtWidgets.QFileDialog.getSaveFileName(
            parent=self,
            caption='Export Scene to Image',
            directory=directory,
            filter=';;'.join(('Image Files (*.png *.jpg *.jpeg *.svg)',
                              'PNG (*.png)',
                              'JPEG (*.jpg *.jpeg)',
                              'SVG (*.svg)')))

        if not filename:
            return

        name, ext = os.path.splitext(filename)
        if not ext:
            ext = get_file_extension_from_format(formatstr)
            filename = f'{filename}.{ext}'
        logger.debug(f'Got export filename {filename}')

        exporter_cls = exporter_registry[ext]
        exporter = exporter_cls(self.scene)
        if not exporter.get_user_input(self):
            return

        self.worker = fileio.ThreadedIO(exporter.export, filename)
        self.worker.finished.connect(self.on_export_finished)
        self.progress = widgets.BeeProgressDialog(
            f'Exporting {filename}',
            worker=self.worker,
            parent=self)
        self.worker.start()

    def on_export_finished(self, filename, errors):
        if errors:
            err_msg = '</br>'.join(str(errors))
            QtWidgets.QMessageBox.warning(
                self,
                'Problem writing file',
                f'<p>Problem writing file {filename}</p><p>{err_msg}</p>')

    def on_action_export_images(self):
        directory = os.path.dirname(self.filename) if self.filename else None
        directory = QtWidgets.QFileDialog.getExistingDirectory(
            parent=self,
            caption='Export Images',
            directory=directory)

        if not directory:
            return

        logger.debug(f'Got export directory {directory}')
        self.exporter = ImagesToDirectoryExporter(self.scene, directory)
        self.worker = fileio.ThreadedIO(self.exporter.export)
        self.worker.user_input_required.connect(
            self.on_export_images_file_exists)
        self.worker.finished.connect(self.on_export_finished)
        self.progress = widgets.BeeProgressDialog(
            f'Exporting to {directory}',
            worker=self.worker,
            parent=self)
        self.worker.start()

    def on_export_images_file_exists(self, filename):
        dlg = widgets.ExportImagesFileExistsDialog(self, filename)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self.exporter.handle_existing = dlg.get_answer()
            directory = self.exporter.dirname
            self.progress = widgets.BeeProgressDialog(
                f'Exporting to {directory}',
                worker=self.worker,
                parent=self)
            self.worker.start()

    def handle_close_save(self) -> bool:
        """Auto-save existing board on close (or prompt for untitled board).

        Returns True if the window is allowed to close, False if user canceled.
        """
        # Commit any in-progress text edit, crop, or document tag edit before saving
        if hasattr(self, 'doc_tag_popover') and self.doc_tag_popover.isVisible():
            self.doc_tag_popover.commit_and_close()
        if self.scene.edit_item is not None:
            self.scene.edit_item.exit_edit_mode(commit=True)
        if self.scene.crop_item is not None:
            self.scene.crop_item.exit_crop_mode(confirm=True)

        has_items = bool(self.scene.items_for_save())
        if self.undo_stack.isClean() or not has_items:
            return True

        auto_save = self.settings.valueOrDefault('Save/auto_save_on_close')
        if auto_save and self.filename:
            try:
                fileio.save_bee(self.filename, self.scene, create_new=False)
                self.undo_stack.setClean()
                logger.info(f'Auto-saved on close: {self.filename}')
                return True
            except Exception as e:
                logger.exception(f'Auto-save on close failed: {e}')
                reply = QtWidgets.QMessageBox.warning(
                    self,
                    '自动保存失败',
                    f'关闭时自动保存到 {self.filename} 失败：\n{e}\n\n是否仍要退出？',
                    QtWidgets.QMessageBox.StandardButton.Yes
                    | QtWidgets.QMessageBox.StandardButton.Cancel,
                )
                return reply == QtWidgets.QMessageBox.StandardButton.Yes

        if self.settings.valueOrDefault('Save/confirm_close_unsaved'):
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle('保存更改？')
            box.setText('当前画布有尚未保存的更改，关闭前是否保存为 .trf 文件？')
            btn_save = box.addButton('保存', QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            btn_discard = box.addButton('不保存直接关闭', QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
            btn_cancel = box.addButton('取消', QtWidgets.QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(btn_save)
            box.exec()
            clicked = box.clickedButton()
            if clicked is btn_cancel:
                return False
            if clicked is btn_save:
                filename = self.filename
                if not filename:
                    filename, _ = QtWidgets.QFileDialog.getSaveFileName(
                        parent=self,
                        caption='保存画布',
                        filter=f'{constants.APPNAME} File (*.trf)')
                if not filename:
                    return False
                if not fileio.is_bee_file(filename):
                    filename = f'{filename}{fileio.DEFAULT_PROJECT_EXT}'
                try:
                    fileio.save_bee(filename, self.scene, create_new=(filename != self.filename))
                    self.filename = filename
                    self.undo_stack.setClean()
                except Exception as e:
                    logger.exception(f'Save on close failed: {e}')
                    return False
            # clicked is btn_discard -> proceed to close
        return True

    def on_action_quit(self):
        if self.parent is not None:
            self.parent.close()
        elif self.handle_close_save():
            self.app.quit()

    def on_action_settings(self):
        widgets.settings.SettingsDialog(self)

    def on_action_keyboard_settings(self):
        widgets.controls.ControlsDialog(self)

    def on_action_help(self):
        widgets.HelpDialog(self)

    def on_action_about(self):
        QtWidgets.QMessageBox.about(
            self,
            f'About {constants.APPNAME}',
            (f'<h2>{constants.APPNAME} {constants.VERSION}</h2>'
             f'<p>{constants.APPNAME_FULL}</p>'
             f'<p>{constants.COPYRIGHT}</p>'
             f'<p><a href="{constants.WEBSITE}">'
             f'Visit the {constants.APPNAME} website</a></p>'))

    def on_action_debuglog(self):
        widgets.DebugLogDialog(self)

    def on_insert_images_finished(self, new_scene, filename, errors):
        """Callback for when loading of images is finished.

        :param new_scene: True if the scene was empty before, else False
        :param filename: Not used, for compatibility only
        :param errors: List of filenames that couldn't be loaded
        """

        logger.debug('Insert images finished')
        if errors:
            errornames = [
                f'<li>{fn}</li>' for fn in errors]
            errornames = '<ul>%s</ul>' % '\n'.join(errornames)
            num = len(errors)
            msg = f'{num} image(s) could not be opened.<br/>'
            QtWidgets.QMessageBox.warning(
                self,
                'Problem loading images',
                msg + IMG_LOADING_ERROR_MSG + errornames)
        self.scene.add_queued_items()
        self.scene.arrange_default()
        self.undo_stack.endMacro()
        if new_scene:
            self.on_action_fit_scene()

    def do_insert_images(self, filenames, pos=None):
        if not pos:
            pos = self.get_view_center()
        self.scene.deselect_all_items()
        self.undo_stack.beginMacro('Insert Images')
        self.worker = fileio.ThreadedIO(
            fileio.load_images,
            filenames,
            self.mapToScene(pos),
            self.scene)
        self.worker.progress.connect(self.on_items_loaded)
        self.worker.finished.connect(
            partial(self.on_insert_images_finished,
                    not self.scene.items()))
        self.progress = widgets.BeeProgressDialog(
            'Loading images',
            worker=self.worker,
            parent=self)
        self.worker.start()

    def on_action_insert_images(self):
        self.cancel_active_modes()
        formats = self.get_supported_image_formats(QtGui.QImageReader)
        logger.debug(f'Supported image types for reading: {formats}')
        filenames, f = QtWidgets.QFileDialog.getOpenFileNames(
            parent=self,
            caption='Select one or more images to open',
            filter=f'Images ({formats})')
        self.do_insert_images(filenames)

    def on_action_insert_text(self):
        self.cancel_active_modes()
        item = BeeTextItem()
        pos = self.mapToScene(self.mapFromGlobal(self.cursor().pos()))
        item.setScale(1 / self.get_scale())
        self.undo_stack.push(commands.InsertItems(self.scene, [item], pos))
        # Immediately enter edit mode with default text selected so user can type right away
        item.enter_edit_mode(select_all=True)

    def on_action_copy(self):
        logger.debug('Copying to clipboard...')
        self.cancel_active_modes()
        clipboard = QtWidgets.QApplication.clipboard()
        items = self.scene.selectedItems(user_only=True)
        if not items:
            return

        # Copy all items to the internal clipboard first:
        self.scene.copy_selection_to_internal_clipboard()

        pixmap_items = [it for it in items if isinstance(it, BeePixmapItem)]
        if pixmap_items:
            from beeref.fileio.asset_store import export_images_for_clipboard
            exported = export_images_for_clipboard(pixmap_items)
            if exported:
                mime = QtCore.QMimeData()
                mime.setUrls([
                    QtCore.QUrl.fromLocalFile(path) for path, _, _ in exported
                ])
                mime.setImageData(exported[0][1])
                mime.setData('image/png', exported[0][2])
                mime.setData(
                    'beeref/items', QtCore.QByteArray.number(len(items)))
                clipboard.setMimeData(mime)
                return

        items[0].copy_to_clipboard(clipboard)

        # We set a marker for ourselves in the global clipboard so
        # that we know to look up the internal clipboard when pasting:
        clipboard.mimeData().setData(
            'beeref/items', QtCore.QByteArray.number(len(items)))

    def _extract_local_image_paths_from_mime(self, mime):
        """Return list of existing local image file paths from clipboard URLs or path text.

        Skips TagRef's own `_clipboard_export` staging folder so pasting an image
        copied from another TagRef instance falls through to image data instead of
        linking to a temporary staging file.
        """
        supported_exts = {
            f'.{bytes(fmt).decode("ascii", errors="ignore").lower()}'
            for fmt in QtGui.QImageReader.supportedImageFormats()
        }

        def _valid_local_image(raw_path: str):
            if not raw_path:
                return None
            p = os.path.normpath(raw_path)
            if '_clipboard_export' in p.replace('/', os.sep).split(os.sep):
                return None
            ext = os.path.splitext(p)[1].lower()
            if ext in supported_exts and os.path.isfile(p):
                return os.path.abspath(p)
            return None

        # 1) Standard OS file clipboard (Explorer Ctrl+C, PixPin copy file, etc.)
        if mime.hasUrls():
            paths = []
            for url in mime.urls():
                if url.isLocalFile():
                    p = _valid_local_image(url.toLocalFile())
                    if p:
                        paths.append(p)
            if paths:
                return paths

        # 2) Plain text containing local file path(s) or file:/// URI(s)
        if mime.hasText():
            raw_text = (mime.text() or '').strip()
            if raw_text:
                lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
                if lines:
                    paths = []
                    for ln in lines:
                        cleaned = ln.strip().strip('"').strip("'")
                        if cleaned.lower().startswith('file://'):
                            local_p = QtCore.QUrl(cleaned).toLocalFile()
                        else:
                            local_p = cleaned
                        p = _valid_local_image(local_p)
                        if not p:
                            paths = []
                            break
                        paths.append(p)
                    if paths:
                        return paths

        return []

    def on_action_paste(self):
        self.cancel_active_modes()
        logger.debug('Pasting from clipboard...')
        clipboard = QtWidgets.QApplication.clipboard()
        vp_pos = self.mapFromGlobal(self.cursor().pos())
        pos = self.mapToScene(vp_pos)
        mime = clipboard.mimeData()

        # See if we need to look up the internal clipboard:
        data = mime.data('beeref/items') if mime is not None else QtCore.QByteArray()
        logger.debug(f'Custom data in clipboard: {data}')
        if data and self.scene.internal_clipboard:
            # Checking that internal clipboard exists since the user
            # may have opened a new scene since copying.
            self.scene.paste_from_internal_clipboard(pos)
            return

        # Prefer local image file references (Explorer Ctrl+C, PixPin file URL / file:/// path)
        # so TagRef links directly to the original file without duplicating bytes on disk!
        if mime is not None:
            local_paths = self._extract_local_image_paths_from_mime(mime)
            if local_paths:
                self.do_insert_images(local_paths, pos=vp_pos)
                return

        img = clipboard.image()
        if not img.isNull():
            item = BeePixmapItem(img)
            item.apply_auto_trim_if_enabled()
            self.undo_stack.push(commands.InsertItems(self.scene, [item], pos))
            if len(self.scene.items()) == 1:
                # This is the first image in the scene
                self.on_action_fit_scene()
            return
        text = clipboard.text()
        if text:
            item = BeeTextItem(text)
            item.setScale(1 / self.get_scale())
            self.undo_stack.push(commands.InsertItems(self.scene, [item], pos))
            return

        msg = 'No image data or text in clipboard or image too big'
        logger.info(msg)
        widgets.BeeNotification(self, msg)

    def on_action_open_settings_dir(self):
        dirname = os.path.dirname(self.settings.fileName())
        QtGui.QDesktopServices.openUrl(
            QtCore.QUrl.fromLocalFile(dirname))

    def on_selection_changed(self):
        logger.debug('Currently selected items: %s',
                     len(self.scene.selectedItems(user_only=True)))
        self.actiongroup_set_enabled('active_when_selection',
                                     self.scene.has_selection())
        self.actiongroup_set_enabled('active_when_single_image',
                                     self.scene.has_single_image_selection())

        if self.scene.has_selection():
            item = self.scene.selectedItems(user_only=True)[0]
            grayscale = getattr(item, 'grayscale', False)
            actions.actions['grayscale'].qaction.setChecked(grayscale)
        if hasattr(self, 'text_format_bar'):
            self.text_format_bar.sync_to_selection()
        if hasattr(self, 'doc_note_overlay'):
            self.doc_note_overlay.sync()
        self.viewport().repaint()

    def on_cursor_changed(self, cursor):
        if self.active_mode is None:
            self.viewport().setCursor(cursor)

    def on_cursor_cleared(self):
        if self.active_mode is None:
            self.viewport().unsetCursor()

    def recalc_scene_rect(self):
        """Resize the scene rectangle so that it is always one view width
        wider than all items' bounding box at each side and one view
        width higher on top and bottom. This gives the impression of
        an infinite canvas."""

        if self.previous_transform:
            return
        logger.trace('Recalculating scene rectangle...')
        try:
            topleft = self.mapFromScene(
                self.scene.itemsBoundingRect().topLeft())
            topleft = self.mapToScene(QtCore.QPoint(
                topleft.x() - self.size().width(),
                topleft.y() - self.size().height()))
            bottomright = self.mapFromScene(
                self.scene.itemsBoundingRect().bottomRight())
            bottomright = self.mapToScene(QtCore.QPoint(
                bottomright.x() + self.size().width(),
                bottomright.y() + self.size().height()))
            self.setSceneRect(QtCore.QRectF(topleft, bottomright))
        except OverflowError:
            logger.info('Maximum scene size reached')
        logger.trace('Done recalculating scene rectangle')

    def get_zoom_size(self, func):
        """Calculates the size of all items' bounding box in the view's
        coordinates.

        This helps ensure that we never zoom out too much (scene
        becomes so tiny that items become invisible) or zoom in too
        much (causing overflow errors).

        :param func: Function which takes the width and height as
            arguments and turns it into a number, for ex. ``min`` or ``max``.
        """

        topleft = self.mapFromScene(
            self.scene.itemsBoundingRect().topLeft())
        bottomright = self.mapFromScene(
            self.scene.itemsBoundingRect().bottomRight())
        return func(bottomright.x() - topleft.x(),
                    bottomright.y() - topleft.y())

    def scale(self, *args, **kwargs):
        super().scale(*args, **kwargs)
        self.scene.on_view_scale_change()
        self.recalc_scene_rect()
        if hasattr(self, 'text_format_bar') and self.text_format_bar.isVisible():
            self.text_format_bar.reposition()
        if hasattr(self, 'doc_note_overlay') and self.doc_note_overlay.isVisible():
            self.doc_note_overlay.reposition()
        if hasattr(self, 'undo_toast') and self.undo_toast.isVisible():
            self.undo_toast.reposition()

    def get_scale(self):
        return self.transform().m11()

    def pan(self, delta):
        if not self.scene.items():
            logger.debug('No items in scene; ignore pan')
            return

        hscroll = self.horizontalScrollBar()
        hscroll.setValue(int(hscroll.value() + delta.x()))
        vscroll = self.verticalScrollBar()
        vscroll.setValue(int(vscroll.value() + delta.y()))
        if hasattr(self, 'text_format_bar') and self.text_format_bar.isVisible():
            self.text_format_bar.reposition()
        if hasattr(self, 'doc_note_overlay') and self.doc_note_overlay.isVisible():
            self.doc_note_overlay.reposition()
        if hasattr(self, 'undo_toast') and self.undo_toast.isVisible():
            self.undo_toast.reposition()

    def zoom(self, delta, anchor):
        if not self.scene.items():
            logger.debug('No items in scene; ignore zoom')
            return

        # We calculate where the anchor is before and after the zoom
        # and then move the view accordingly to keep the anchor fixed
        # We can't use QGraphicsView's AnchorUnderMouse since it
        # uses the current cursor position while we need the initial mouse
        # press position for zooming with Ctrl + Middle Drag
        anchor = QtCore.QPoint(round(anchor.x()),
                               round(anchor.y()))
        ref_point = self.mapToScene(anchor)
        if delta == 0:
            return
        factor = 1 + abs(delta / 1000)
        if delta > 0:
            if self.get_zoom_size(max) < 10000000:
                self.scale(factor, factor)
            else:
                logger.debug('Maximum zoom size reached')
                return
        else:
            if self.get_zoom_size(min) > 50:
                self.scale(1/factor, 1/factor)
            else:
                logger.debug('Minimum zoom size reached')
                return

        self.pan(self.mapFromScene(ref_point) - anchor)
        self.reset_previous_transform()

    def wheelEvent(self, event):
        # When hovering over a selected Tag item:
        # - No modifier + wheel: do NOT modify Tag (let canvas zoom normally)
        # - Alt + Wheel: scale ONLY Tag text size
        # - Ctrl + Wheel: scale ONLY Tag proximity radius
        mods = event.modifiers()
        if (self.scene.edit_item is None
                and mods in (Qt.KeyboardModifier.AltModifier,
                             Qt.KeyboardModifier.ControlModifier)):
            item_under = self.itemAt(event.position().toPoint())
            if (item_under is not None
                    and getattr(item_under, 'TYPE', None) == 'text'
                    and item_under.isSelected()
                    and getattr(item_under, 'is_tag', True)):
                delta = event.angleDelta().y() or event.angleDelta().x()
                if delta != 0:
                    steps = delta / 120.0
                    factor = 1.15 ** steps
                    if mods == Qt.KeyboardModifier.AltModifier:
                        # Alt + Wheel: scale ONLY text size
                        new_scale = max(0.15, min(60.0, item_under.scale() * factor))
                        item_under.setScale(new_scale, anchor=item_under.center)
                    elif mods == Qt.KeyboardModifier.ControlModifier:
                        # Ctrl + Wheel: scale ONLY proximity radius
                        old_radius = max(1.0, float(item_under.tag_radius))
                        new_radius = max(120.0, min(50000.0, old_radius * factor))
                        item_under.tag_radius = new_radius
                        self.settings.setValue('Tags/default_radius', int(round(new_radius)))
                    self.scene._refresh_foreground()
                    if hasattr(self, 'text_format_bar') and self.text_format_bar.isVisible():
                        self.text_format_bar.reposition()
                    event.accept()
                    return

        action, inverted\
            = self.keyboard_settings.mousewheel_action_for_event(event)

        if action is None and mods == Qt.KeyboardModifier.AltModifier:
            action = 'zoom'
            inverted = False

        delta = event.angleDelta().y() or event.angleDelta().x()
        if inverted:
            delta = delta * -1

        if action == 'zoom':
            self.zoom(delta, event.position())
            event.accept()
            return
        if action == 'pan_horizontal':
            self.pan(QtCore.QPointF(0, 0.5 * delta))
            event.accept()
            return
        if action == 'pan_vertical':
            self.pan(QtCore.QPointF(0.5 * delta, 0))
            event.accept()
            return

    def mousePressEvent(self, event):
        if hasattr(self, 'doc_tag_popover') and self.doc_tag_popover.isVisible():
            self.doc_tag_popover.commit_and_close()
        if event.button() == Qt.MouseButton.RightButton:
            if self.tag_search_overlay.isVisible():
                # 2nd Right-Click: close search overlay & exit highlight completely
                self.tag_search_overlay.close_overlay()
                self.scene.clear_focus_highlight()
                self._suppress_next_context_menu = True
                event.accept()
                return
            if self._has_focus_highlight():
                # 1st Right-Click: return to last search overlay with query & results preserved
                self.tag_search_overlay.open_overlay(preserve_selection=True)
                self._suppress_next_context_menu = True
                event.accept()
                return
        if self.tag_search_overlay.isVisible():
            self.tag_search_overlay.close_overlay()

        # CSP/PS-style Space + Left-drag pans the viewport smoothly
        if self._space_held and event.button() == Qt.MouseButton.LeftButton:
            self._space_panned = True
            self.active_mode = self.PAN_MODE
            self.event_start = event.position()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        if self.mousePressEventMainControls(event):
            return

        if self.active_mode == self.SAMPLE_COLOR_MODE:
            if (event.button() == Qt.MouseButton.LeftButton):
                color = self.scene.sample_color_at(
                    self.mapToScene(event.pos()))
                if color:
                    name = qcolor_to_hex(color)
                    clipboard = QtWidgets.QApplication.clipboard()
                    clipboard.setText(name)
                    self.scene.internal_clipboard = []
                    msg = f'Copied color to clipboard: {name}'
                    logger.debug(msg)
                    widgets.BeeNotification(self, msg)
                else:
                    logger.debug('No color found')
            self.cancel_sample_color_mode()
            event.accept()
            return

        action, inverted = self.keyboard_settings.mouse_action_for_event(event)

        # Allow Alt + Middle-drag to pan seamlessly while holding Alt for Tag Peek
        if (action is None
                and event.button() == Qt.MouseButton.MiddleButton
                and event.modifiers() == Qt.KeyboardModifier.AltModifier):
            action = 'pan'

        if action == 'zoom':
            self.active_mode = self.ZOOM_MODE
            self.event_start = event.position()
            self.event_anchor = event.position()
            self.event_inverted = inverted
            event.accept()
            return

        if action == 'pan':
            logger.trace('Begin pan')
            self.active_mode = self.PAN_MODE
            self.event_start = event.position()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            # ClosedHandCursor and OpenHandCursor don't work, but I
            # don't know if that's only on my system or a general
            # problem. It works with other cursors.
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.active_mode == self.PAN_MODE:
            self.reset_previous_transform()
            pos = event.position()
            self.pan(self.event_start - pos)
            self.event_start = pos
            event.accept()
            return

        if self.active_mode == self.ZOOM_MODE:
            self.reset_previous_transform()
            pos = event.position()
            delta = (self.event_start - pos).y()
            if self.event_inverted:
                delta *= -1
            self.event_start = pos
            self.zoom(delta * 20, self.event_anchor)
            event.accept()
            return

        if self.active_mode == self.SAMPLE_COLOR_MODE:
            self.sample_color_widget.update(
                event.position(),
                self.scene.sample_color_at(self.mapToScene(event.pos())))
            event.accept()
            return

        if self.mouseMoveEventMainControls(event):
            return
        super().mouseMoveEvent(event)
        if hasattr(self, 'doc_note_overlay') and self.scene.doc_tag_mode:
            if event.buttons() == Qt.MouseButton.NoButton:
                hit = self.itemAt(event.pos())
                self.doc_note_overlay.set_hovered_image(
                    hit if isinstance(hit, BeePixmapItem) else None)
            elif self.doc_note_overlay.isVisible():
                self.doc_note_overlay.reposition()

    def mouseReleaseEvent(self, event):
        if self.active_mode == self.PAN_MODE:
            logger.trace('End pan')
            self.active_mode = None
            if self._space_held:
                self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.viewport().unsetCursor()
            event.accept()
            return
        if self.active_mode == self.ZOOM_MODE:
            self.active_mode = None
            event.accept()
            return
        if self.mouseReleaseEventMainControls(event):
            return
        super().mouseReleaseEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.recalc_scene_rect()
        self.welcome_overlay.resize(self.size())
        if hasattr(self, 'tag_search_overlay'):
            self.tag_search_overlay.reposition()
        if hasattr(self, 'text_format_bar') and self.text_format_bar.isVisible():
            self.text_format_bar.reposition()
        if hasattr(self, 'doc_note_overlay') and self.doc_note_overlay.isVisible():
            self.doc_note_overlay.reposition()
        if hasattr(self, 'undo_toast') and self.undo_toast.isVisible():
            self.undo_toast.reposition()
        if hasattr(self, 'doc_tag_mode_badge') and self.doc_tag_mode_badge.isVisible():
            self.doc_tag_mode_badge.reposition()
        if hasattr(self, 'doc_note_overlay') and self.doc_note_overlay.isVisible():
            self.doc_note_overlay.reposition()
        if hasattr(self, 'undo_toast') and self.undo_toast.isVisible():
            self.undo_toast.reposition()

    def _is_alt_physically_down(self) -> bool:
        if sys.platform == 'win32':
            try:
                # VK_MENU (0x12) = Alt key physical state
                return bool(ctypes.windll.user32.GetAsyncKeyState(0x12) & 0x8000)
            except Exception:
                pass
        return bool(QtWidgets.QApplication.keyboardModifiers() & Qt.KeyboardModifier.AltModifier)

    def _poll_alt_key(self):
        if not self.isVisible() or not self.window().isActiveWindow():
            if self.scene.tag_peek_active:
                self._stop_tag_peek()
            return
        if (self.scene.doc_tag_mode
                or self.scene.edit_item is not None
                or self.tag_search_overlay.isVisible()
                or self.doc_tag_popover.isVisible()):
            if self.scene.tag_peek_active:
                self._stop_tag_peek()
            return
        alt_down = self._is_alt_physically_down()
        if alt_down and not self.scene.tag_peek_active:
            self._start_tag_peek()
        elif not alt_down and self.scene.tag_peek_active:
            self._stop_tag_peek()

    def _start_tag_peek(self):
        if (self.scene.doc_tag_mode
                or self.scene.edit_item is not None
                or self.tag_search_overlay.isVisible()
                or self.doc_tag_popover.isVisible()):
            return
        if not self.scene.tag_peek_active:
            self.scene.tag_peek_active = True
            self.scene.tag_peek_phase = 0.0
            self._ctrl_peek_anim_timer.start()
            self.viewport().update()

    def _tick_tag_peek(self):
        if not self.scene.tag_peek_active:
            self._ctrl_peek_anim_timer.stop()
            return
        if not self._is_alt_physically_down():
            self._stop_tag_peek()
            return
        self.scene.tag_peek_phase += 0.24
        self.viewport().update()

    def _stop_tag_peek(self):
        if hasattr(self, '_ctrl_peek_anim_timer'):
            self._ctrl_peek_anim_timer.stop()
        if getattr(self.scene, 'tag_peek_active', False):
            self.scene.tag_peek_active = False
            self.scene.tag_peek_phase = 0.0
            self.viewport().update()

    def eventFilter(self, obj, event):
        etype = event.type()
        if etype == QtCore.QEvent.Type.KeyPress:
            if (self.isVisible()
                    and not self.scene.doc_tag_mode
                    and self.scene.edit_item is None
                    and not self.tag_search_overlay.isVisible()
                    and not self.doc_tag_popover.isVisible()
                    and event.key() == Qt.Key.Key_Alt):
                if not event.isAutoRepeat() and not self.scene.tag_peek_active:
                    self._start_tag_peek()
        elif etype == QtCore.QEvent.Type.KeyRelease:
            if event.key() == Qt.Key.Key_Alt and not event.isAutoRepeat():
                was_peeking = self.scene.tag_peek_active
                self._stop_tag_peek()
                if was_peeking:
                    # Prevent Windows Alt-release from stealing focus to menubar
                    event.accept()
                    return True
        elif etype == QtCore.QEvent.Type.WindowDeactivate:
            self._stop_tag_peek()
            self._reset_space_hold()
        return super().eventFilter(obj, event)

    def _reset_space_hold(self):
        if getattr(self, '_space_held', False):
            self._space_held = False
            self._space_panned = False
            if getattr(self, 'active_mode', None) is None:
                self.viewport().unsetCursor()

    def keyPressEvent(self, event):
        if self.keyPressEventMainControls(event):
            return
        if self.active_mode == self.SAMPLE_COLOR_MODE:
            self.cancel_sample_color_mode()
            event.accept()
            return

        # PureRef-style single-key shortcuts (only when NOT editing text / search / doc popover)
        if (self.scene.edit_item is None
                and not self.tag_search_overlay.isVisible()
                and not self.doc_tag_popover.isVisible()):
            mods = event.modifiers()
            key = event.key()
            if key == Qt.Key.Key_Escape and self._has_focus_highlight():
                self.scene.clear_focus_highlight()
                event.accept()
                return
            # Reliable Delete / Backspace handling (including numpad Del with KeypadModifier)
            if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.scene.has_selection():
                self.on_action_delete_items()
                event.accept()
                return
            # Redo via Shift+Y (safe here since text inputs are not active)
            if key == Qt.Key.Key_Y and mods == Qt.KeyboardModifier.ShiftModifier:
                self.on_action_redo()
                event.accept()
                return
            if mods == Qt.KeyboardModifier.NoModifier:
                if key == Qt.Key.Key_T:
                    self.on_action_insert_text()
                    event.accept()
                    return
                if key == Qt.Key.Key_Space:
                    if event.isAutoRepeat():
                        event.accept()
                        return
                    self._space_held = True
                    self._space_press_ts = time.monotonic()
                    self._space_panned = False
                    if self.active_mode is None:
                        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
                    event.accept()
                    return

        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Alt and not event.isAutoRepeat():
            self._stop_tag_peek()
        elif event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            if self._space_held:
                was_panned = self._space_panned
                held_sec = time.monotonic() - self._space_press_ts
                self._space_held = False
                self._space_panned = False
                if self.active_mode is None:
                    self.viewport().unsetCursor()
                # Short tap (< 0.25s) without panning keeps zoom-to-selection toggle;
                # long hold or Space+drag pan does nothing on release (CSP habit friendly)
                if not was_panned and held_sec < 0.25:
                    self.on_action_focus_selection()
                event.accept()
                return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        self._stop_tag_peek()
        self._reset_space_hold()
        super().focusOutEvent(event)

    def leaveEvent(self, event):
        if hasattr(self, 'doc_note_overlay'):
            self.doc_note_overlay.set_hovered_image(None)
        super().leaveEvent(event)
