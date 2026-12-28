# This file is part of TagRef (based on BeeRef).
# Licensed under GPLv3.

"""PixPin-style inline image annotation editor (brush, rect, ellipse, arrow, line, mosaic, text)."""

from dataclasses import dataclass, field
import math
from typing import List, Optional

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from beeref.theme import apply_windows_dark_titlebar


PRESET_COLORS = [
    ('#FF3B30', '红色'),
    ('#FF9500', '橙色'),
    ('#FFCC00', '黄色'),
    ('#34C759', '绿色'),
    ('#52A8F2', '天蓝'),
    ('#FFFFFF', '白色'),
]


@dataclass
class AnnotationItem:
    tool: str  # 'pen', 'rect', 'ellipse', 'arrow', 'line', 'mosaic', 'mosaic_brush', 'text'
    color: QtGui.QColor
    width: float
    points: List[QtCore.QPointF] = field(default_factory=list)
    text: str = ''
    font_size: int = 24


def _draw_mosaic_rect(
    painter: QtGui.QPainter,
    base_image: QtGui.QImage,
    rect: QtCore.QRectF,
    block_size: int,
):
    """Draw a pixelated mosaic patch sampled from base_image inside rect."""
    img_rect = QtCore.QRect(0, 0, base_image.width(), base_image.height())
    r = rect.normalized().toAlignedRect().intersected(img_rect)
    if r.isEmpty():
        return
    sub = base_image.copy(r)
    small_w = max(1, r.width() // max(2, block_size))
    small_h = max(1, r.height() // max(2, block_size))
    tiny = sub.scaled(
        small_w, small_h,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    pixelated = tiny.scaled(
        r.width(), r.height(),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    painter.save()
    painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, False)
    painter.drawImage(r.topLeft(), pixelated)
    painter.restore()


def _draw_mosaic_brush(
    painter: QtGui.QPainter,
    base_image: QtGui.QImage,
    points: List[QtCore.QPointF],
    brush_width: float,
    block_size: int,
):
    """Draw a freehand pixelated mosaic brush stroke sampled from base_image."""
    if not points:
        return
    xs = [p.x() for p in points]
    ys = [p.y() for p in points]
    radius = max(2.0, brush_width / 2.0)
    pad = radius + 2.0
    bounds = QtCore.QRectF(
        min(xs) - pad,
        min(ys) - pad,
        (max(xs) - min(xs)) + pad * 2.0,
        (max(ys) - min(ys)) + pad * 2.0,
    )
    img_rect = QtCore.QRect(0, 0, base_image.width(), base_image.height())
    r = bounds.toAlignedRect().intersected(img_rect)
    if r.isEmpty():
        return

    sub = base_image.copy(r)
    bs = max(4, int(block_size))
    small_w = max(1, r.width() // bs)
    small_h = max(1, r.height() // bs)
    tiny = sub.scaled(
        small_w, small_h,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )
    pixelated = tiny.scaled(
        r.width(), r.height(),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )

    if len(points) == 1:
        clip_path = QtGui.QPainterPath()
        clip_path.addEllipse(points[0], radius, radius)
    else:
        stroke_path = QtGui.QPainterPath(points[0])
        for pt in points[1:]:
            stroke_path.lineTo(pt)
        stroker = QtGui.QPainterPathStroker()
        stroker.setWidth(max(4.0, brush_width))
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        clip_path = stroker.createStroke(stroke_path)

    painter.save()
    painter.setClipPath(clip_path, Qt.ClipOperation.IntersectClip)
    painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, False)
    painter.drawImage(r.topLeft(), pixelated)
    painter.restore()


def _draw_arrow(
    painter: QtGui.QPainter,
    p1: QtCore.QPointF,
    p2: QtCore.QPointF,
    color: QtGui.QColor,
    width: float,
):
    """Draw a PixPin-style crisp arrow from p1 to p2."""
    dx = p2.x() - p1.x()
    dy = p2.y() - p1.y()
    length = math.hypot(dx, dy)
    if length < 2.0:
        return

    ux, uy = dx / length, dy / length
    px, py = -uy, ux

    head_len = min(length * 0.45, max(14.0, width * 4.2))
    head_half_w = head_len * 0.46
    shaft_end = QtCore.QPointF(p2.x() - ux * head_len * 0.72, p2.y() - uy * head_len * 0.72)

    pen = QtGui.QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawLine(p1, shaft_end)

    left_pt = QtCore.QPointF(
        p2.x() - ux * head_len + px * head_half_w,
        p2.y() - uy * head_len + py * head_half_w,
    )
    right_pt = QtCore.QPointF(
        p2.x() - ux * head_len - px * head_half_w,
        p2.y() - uy * head_len - py * head_half_w,
    )
    poly = QtGui.QPolygonF([p2, left_pt, right_pt])
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QtGui.QBrush(color))
    painter.drawPolygon(poly)


def render_annotation(
    painter: QtGui.QPainter,
    ann: AnnotationItem,
    base_image: QtGui.QImage,
):
    """Render a single AnnotationItem in image pixel coordinates."""
    if not ann.points:
        return

    painter.save()
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

    if ann.tool == 'pen':
        pen = QtGui.QPen(
            ann.color, ann.width,
            Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if len(ann.points) == 1:
            painter.setBrush(QtGui.QBrush(ann.color))
            painter.setPen(Qt.PenStyle.NoPen)
            r = ann.width / 2.0
            painter.drawEllipse(ann.points[0], r, r)
        else:
            path = QtGui.QPainterPath(ann.points[0])
            for pt in ann.points[1:]:
                path.lineTo(pt)
            painter.drawPath(path)

    elif ann.tool == 'rect' and len(ann.points) >= 2:
        pen = QtGui.QPen(
            ann.color, ann.width,
            Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin,
        )
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        rect = QtCore.QRectF(ann.points[0], ann.points[-1]).normalized()
        painter.drawRect(rect)

    elif ann.tool == 'ellipse' and len(ann.points) >= 2:
        pen = QtGui.QPen(ann.color, ann.width, Qt.PenStyle.SolidLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        rect = QtCore.QRectF(ann.points[0], ann.points[-1]).normalized()
        painter.drawEllipse(rect)

    elif ann.tool == 'line' and len(ann.points) >= 2:
        pen = QtGui.QPen(ann.color, ann.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(ann.points[0], ann.points[-1])

    elif ann.tool == 'arrow' and len(ann.points) >= 2:
        _draw_arrow(painter, ann.points[0], ann.points[-1], ann.color, ann.width)

    elif ann.tool == 'mosaic' and len(ann.points) >= 2:
        block = max(6, int(round(ann.width * 1.6)))
        rect = QtCore.QRectF(ann.points[0], ann.points[-1])
        _draw_mosaic_rect(painter, base_image, rect, block)

    elif ann.tool == 'mosaic_brush' and ann.points:
        block = max(6, int(round(ann.width * 0.34)))
        _draw_mosaic_brush(painter, base_image, ann.points, ann.width, block)

    elif ann.tool == 'text' and ann.text:
        font = QtGui.QFont('Microsoft YaHei UI', max(10, int(ann.font_size)))
        font.setBold(True)
        painter.setFont(font)
        pos = ann.points[0]
        # Subtle dark drop shadow so text stays readable on bright & dark regions
        painter.setPen(QtGui.QColor(0, 0, 0, 170))
        painter.drawText(QtCore.QPointF(pos.x() + 1.5, pos.y() + 1.5), ann.text)
        painter.setPen(ann.color)
        painter.drawText(pos, ann.text)

    painter.restore()


class AnnotationCanvas(QtWidgets.QWidget):
    """Zoomable, pannable annotation canvas operating in original image pixel coords."""

    history_changed = QtCore.pyqtSignal()
    stroke_percent_changed = QtCore.pyqtSignal(int)

    def __init__(self, image: QtGui.QImage, parent=None):
        super().__init__(parent)
        self.base_image = image.convertToFormat(QtGui.QImage.Format.Format_RGBA8888)
        self.annotations: List[AnnotationItem] = []
        self.redo_stack: List[AnnotationItem] = []
        self._current_ann: Optional[AnnotationItem] = None

        self.active_tool = 'pen'
        self.active_color = QtGui.QColor('#FF3B30')
        # Scale default stroke width gently for high-res images so lines feel natural
        long_edge = max(self.base_image.width(), self.base_image.height(), 1)
        self._res_scale = max(1.0, long_edge / 1100.0)
        self.stroke_percent = 20  # 1..100%

        self._zoom = 1.0
        self._offset = QtCore.QPointF(0.0, 0.0)
        self._panning = False
        self._pan_last = QtCore.QPointF()
        self._fitted_once = False
        self._hover_pos: Optional[QtCore.QPointF] = None
        self._show_size_hint = False
        self._size_hint_timer = QtCore.QTimer(self)
        self._size_hint_timer.setSingleShot(True)
        self._size_hint_timer.timeout.connect(self._hide_size_hint)

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)

        # Inline text box for text tool
        self._text_edit = QtWidgets.QLineEdit(self)
        self._text_edit.setPlaceholderText('输入标注文字，回车确认...')
        self._text_edit.setStyleSheet("""
            QLineEdit {
                background-color: rgba(20, 20, 24, 225);
                color: #FFFFFF;
                border: 1.5px solid #52A8F2;
                border-radius: 4px;
                padding: 3px 7px;
                font-size: 14px;
                font-weight: 600;
            }
        """)
        self._text_edit.returnPressed.connect(self._commit_inline_text)
        self._text_edit.hide()
        self._text_img_pos = QtCore.QPointF()

    def _hide_size_hint(self):
        self._show_size_hint = False
        self.update()

    def set_stroke_percent(self, pct: int, show_hint: bool = False):
        val = max(1, min(100, int(pct)))
        changed = (val != self.stroke_percent)
        self.stroke_percent = val
        if show_hint:
            self._show_size_hint = True
            self._size_hint_timer.start(850)
        if changed:
            self.stroke_percent_changed.emit(val)
        self.update()

    def effective_stroke_width(self, tool: Optional[str] = None) -> float:
        t = tool or self.active_tool
        p = max(1, min(100, int(self.stroke_percent)))
        if t == 'mosaic_brush':
            # 1% -> 12px, 20% -> ~37px, 100% -> 140px (scaled for hi-res images)
            base = 12.0 + (p - 1) * (128.0 / 99.0)
            return max(8.0, base * self._res_scale)
        # 1% -> 1.5px, 20% -> ~8px, 100% -> 36px
        base = 1.5 + (p - 1) * (34.5 / 99.0)
        return max(1.5, base * self._res_scale)

    def fit_to_view(self):
        if self.width() <= 0 or self.height() <= 0:
            return
        iw, ih = max(1, self.base_image.width()), max(1, self.base_image.height())
        margin = 36
        avail_w = max(60, self.width() - margin * 2)
        avail_h = max(60, self.height() - margin * 2)
        self._zoom = min(avail_w / iw, avail_h / ih, 2.5)
        self._offset = QtCore.QPointF(
            (self.width() - iw * self._zoom) / 2.0,
            (self.height() - ih * self._zoom) / 2.0,
        )
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._fitted_once and self.width() > 20 and self.height() > 20:
            self._fitted_once = True
            self.fit_to_view()

    def _widget_to_image(self, pos: QtCore.QPointF) -> QtCore.QPointF:
        return QtCore.QPointF(
            (pos.x() - self._offset.x()) / self._zoom,
            (pos.y() - self._offset.y()) / self._zoom,
        )

    def _image_to_widget(self, pos: QtCore.QPointF) -> QtCore.QPointF:
        return QtCore.QPointF(
            pos.x() * self._zoom + self._offset.x(),
            pos.y() * self._zoom + self._offset.y(),
        )

    def _snap_end_point(
        self, start: QtCore.QPointF, end: QtCore.QPointF, modifiers
    ) -> QtCore.QPointF:
        if not (modifiers & Qt.KeyboardModifier.ShiftModifier):
            return end
        dx = end.x() - start.x()
        dy = end.y() - start.y()
        if self.active_tool in ('rect', 'ellipse'):
            side = max(abs(dx), abs(dy))
            return QtCore.QPointF(
                start.x() + (side if dx >= 0 else -side),
                start.y() + (side if dy >= 0 else -side),
            )
        if self.active_tool in ('line', 'arrow'):
            angle = math.atan2(dy, dx)
            snapped = round(angle / (math.pi / 4.0)) * (math.pi / 4.0)
            dist = math.hypot(dx, dy)
            return QtCore.QPointF(
                start.x() + math.cos(snapped) * dist,
                start.y() + math.sin(snapped) * dist,
            )
        return end

    def undo(self):
        if self._text_edit.isVisible():
            self._text_edit.hide()
            return
        if self.annotations:
            self.redo_stack.append(self.annotations.pop())
            self.history_changed.emit()
            self.update()

    def redo(self):
        if self.redo_stack:
            self.annotations.append(self.redo_stack.pop())
            self.history_changed.emit()
            self.update()

    def clear_annotations(self):
        if self._text_edit.isVisible():
            self._text_edit.hide()
        if self.annotations:
            self.annotations.clear()
            self.redo_stack.clear()
            self.history_changed.emit()
            self.update()

    def _commit_inline_text(self):
        txt = self._text_edit.text().strip()
        self._text_edit.hide()
        if txt:
            p = max(1, min(100, int(self.stroke_percent)))
            font_sz = max(14, int(round((14.0 + (p - 1) * (58.0 / 99.0)) * self._res_scale)))
            ann = AnnotationItem(
                tool='text',
                color=QtGui.QColor(self.active_color),
                width=self.effective_stroke_width(),
                points=[QtCore.QPointF(self._text_img_pos)],
                text=txt,
                font_size=font_sz,
            )
            self.annotations.append(ann)
            self.redo_stack.clear()
            self.history_changed.emit()
            self.update()
        self.setFocus()

    def bake_result_image(self) -> QtGui.QImage:
        """Render all annotations onto a full-resolution copy of base_image."""
        if self._text_edit.isVisible():
            self._commit_inline_text()
        out = self.base_image.copy()
        if not self.annotations:
            return out
        painter = QtGui.QPainter(out)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        for ann in self.annotations:
            render_annotation(painter, ann, self.base_image)
        painter.end()
        return out

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta == 0:
            return
        self._hover_pos = event.position()
        mods = event.modifiers()
        # Ctrl+Wheel or Alt+Wheel zooms canvas; plain Wheel adjusts current tool stroke/brush size
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            cursor_pos = event.position()
            img_before = self._widget_to_image(cursor_pos)
            factor = 1.15 if delta > 0 else (1.0 / 1.15)
            self._zoom = max(0.05, min(16.0, self._zoom * factor))
            self._offset = QtCore.QPointF(
                cursor_pos.x() - img_before.x() * self._zoom,
                cursor_pos.y() - img_before.y() * self._zoom,
            )
            self.update()
        else:
            step = 5 if delta > 0 else -5
            self.set_stroke_percent(self.stroke_percent + step, show_hint=True)
        event.accept()

    def leaveEvent(self, event):
        self._hover_pos = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if self._text_edit.isVisible():
            self._commit_inline_text()

        if event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton):
            self._panning = True
            self._pan_last = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            img_pt = self._widget_to_image(event.position())
            if self.active_tool == 'text':
                self._text_img_pos = img_pt
                wpt = event.position().toPoint()
                self._text_edit.clear()
                self._text_edit.setFixedWidth(220)
                tx = max(8, min(wpt.x(), self.width() - 228))
                ty = max(8, min(wpt.y() - 16, self.height() - 36))
                self._text_edit.move(tx, ty)
                self._text_edit.show()
                self._text_edit.setFocus()
                event.accept()
                return

            self._current_ann = AnnotationItem(
                tool=self.active_tool,
                color=QtGui.QColor(self.active_color),
                width=self.effective_stroke_width(),
                points=[img_pt, img_pt],
            )
            self.update()
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        self._hover_pos = event.position()
        if self._panning:
            delta = event.position() - self._pan_last
            self._pan_last = event.position()
            self._offset += delta
            self.update()
            event.accept()
            return

        if self._current_ann is not None:
            img_pt = self._widget_to_image(event.position())
            if self._current_ann.tool in ('pen', 'mosaic_brush'):
                if (img_pt - self._current_ann.points[-1]).manhattanLength() >= 0.8:
                    self._current_ann.points.append(img_pt)
            else:
                snapped = self._snap_end_point(
                    self._current_ann.points[0], img_pt, event.modifiers())
                self._current_ann.points[-1] = snapped
            self.update()
            event.accept()
            return

        if self.active_tool in ('pen', 'mosaic_brush') or self._show_size_hint:
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._panning and event.button() in (
            Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton
        ):
            self._panning = False
            self.setCursor(Qt.CursorShape.CrossCursor)
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton and self._current_ann is not None:
            ann = self._current_ann
            self._current_ann = None
            if ann.tool in ('pen', 'mosaic_brush') or (
                len(ann.points) >= 2
                and (ann.points[-1] - ann.points[0]).manhattanLength() >= 2.0
            ):
                self.annotations.append(ann)
                self.redo_stack.clear()
                self.history_changed.emit()
            self.update()
            event.accept()
            return

        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor('#141416'))

        iw, ih = self.base_image.width(), self.base_image.height()
        img_screen_rect = QtCore.QRectF(
            self._offset.x(), self._offset.y(),
            iw * self._zoom, ih * self._zoom,
        )

        # Subtle checkerboard behind transparent images
        painter.save()
        painter.setClipRect(img_screen_rect)
        painter.fillRect(img_screen_rect, QtGui.QColor('#222226'))
        tile = 12
        c2 = QtGui.QColor('#2C2C32')
        x0 = int(img_screen_rect.left())
        y0 = int(img_screen_rect.top())
        x1 = int(img_screen_rect.right()) + 1
        y1 = int(img_screen_rect.bottom()) + 1
        for y in range(y0, y1, tile):
            row_idx = (y - y0) // tile
            for x in range(x0, x1, tile):
                if ((x - x0) // tile + row_idx) % 2 == 0:
                    painter.fillRect(x, y, tile, tile, c2)
        painter.restore()

        # Draw full-res image + annotations in image coordinate space
        painter.save()
        painter.translate(self._offset)
        painter.scale(self._zoom, self._zoom)
        painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(0, 0, self.base_image)

        for ann in self.annotations:
            render_annotation(painter, ann, self.base_image)
        if self._current_ann is not None:
            render_annotation(painter, self._current_ann, self.base_image)
        painter.restore()

        # Crisp 1px border around image bounds
        painter.setPen(QtGui.QPen(QtGui.QColor('#3E414A'), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(img_screen_rect)

        # Live cursor brush/stroke size preview ring + transient percentage badge
        if (self._hover_pos is not None
                and not self._panning
                and not self._text_edit.isVisible()
                and (self.active_tool in ('pen', 'mosaic_brush') or self._show_size_hint)):
            painter.save()
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
            if self.active_tool != 'text':
                radius = max(2.5, (self.effective_stroke_width() * self._zoom) / 2.0)
                outer_pen = QtGui.QPen(QtGui.QColor(0, 0, 0, 175), 2.5)
                inner_col = (
                    QtGui.QColor('#52A8F2')
                    if self.active_tool in ('mosaic_brush', 'mosaic')
                    else QtGui.QColor(self.active_color)
                )
                inner_pen = QtGui.QPen(
                    inner_col, 1.4,
                    Qt.PenStyle.DashLine if self.active_tool == 'mosaic_brush' else Qt.PenStyle.SolidLine,
                )
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(outer_pen)
                painter.drawEllipse(self._hover_pos, radius, radius)
                painter.setPen(inner_pen)
                painter.drawEllipse(self._hover_pos, radius, radius)

            if self._show_size_hint:
                hint_txt = f'粗细 {self.stroke_percent}%'
                font = QtGui.QFont('Microsoft YaHei UI', 10)
                font.setBold(True)
                painter.setFont(font)
                fm = QtGui.QFontMetrics(font)
                tw = fm.horizontalAdvance(hint_txt) + 16
                th = fm.height() + 8
                hx = min(self.width() - tw - 8, max(8, int(self._hover_pos.x() + 14)))
                hy = max(8, int(self._hover_pos.y() - th - 12))
                badge = QtCore.QRectF(hx, hy, tw, th)
                painter.setPen(QtGui.QPen(QtGui.QColor('#52A8F2'), 1))
                painter.setBrush(QtGui.QColor(24, 26, 32, 225))
                painter.drawRoundedRect(badge, 5, 5)
                painter.setPen(QtGui.QColor('#FFFFFF'))
                painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, hint_txt)
            painter.restore()

        painter.end()


class ImageAnnotatorDialog(QtWidgets.QDialog):
    """PixPin-style modal image annotation editor dialog (Ctrl+E)."""

    def __init__(self, qimage: QtGui.QImage, original_qimage: QtGui.QImage = None, parent=None):
        super().__init__(parent)
        self._original_qimage = (
            original_qimage if (original_qimage is not None and not original_qimage.isNull())
            else None
        )
        self.restored_to_original = False
        self.setWindowTitle('图片标注编辑 (PixPin 风格) — 滚轮调粗细 · Ctrl+滚轮缩放 · 右键/中键平移 · Enter 保存')
        self.setModal(True)
        self.resize(1040, 740)
        self.setMinimumSize(720, 480)
        self.setStyleSheet('QDialog { background-color: #141416; }')

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 10)
        layout.setSpacing(8)

        self.canvas = AnnotationCanvas(qimage, self)
        self.canvas.history_changed.connect(self._update_history_buttons)
        self.canvas.stroke_percent_changed.connect(self._on_canvas_stroke_percent_changed)
        layout.addWidget(self.canvas, 1)

        # PixPin-style bottom floating dark toolbar (2 clean compact rows so buttons NEVER clip)
        toolbar_frame = QtWidgets.QFrame(self)
        toolbar_frame.setObjectName('AnnotatorToolbar')
        toolbar_frame.setStyleSheet("""
            QFrame#AnnotatorToolbar {
                background-color: #222328;
                border: 1px solid #3A3D46;
                border-radius: 10px;
            }
        """)
        tb_outer = QtWidgets.QVBoxLayout(toolbar_frame)
        tb_outer.setContentsMargins(12, 7, 12, 7)
        tb_outer.setSpacing(6)

        row1 = QtWidgets.QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(5)

        row2 = QtWidgets.QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(6)

        self._tool_group = QtWidgets.QButtonGroup(self)
        self._tool_group.setExclusive(True)
        self._tool_buttons = {}

        tools = [
            ('pen', '✎ 画笔', '自由画笔 / 画红线 (1)'),
            ('rect', '□ 矩形', '矩形框，按住 Shift 画正方形 (2)'),
            ('ellipse', '○ 椭圆', '椭圆/圆圈，按住 Shift 画正圆 (3)'),
            ('arrow', '↗ 箭头', '箭头标注 (4)'),
            ('line', '╱ 直线', '直线，按住 Shift 锁定 45° (5)'),
            ('mosaic_brush', '▦ 马赛克', '马赛克工具：支持画笔与矩形形态 (6)'),
            ('text', 'T 文字', '点击图片放置文字标注 (7)'),
        ]
        self._last_mosaic_tool = 'mosaic_brush'
        for tool_id, label, tip in tools:
            btn = QtWidgets.QPushButton(label, toolbar_frame)
            btn.setCheckable(True)
            btn.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            btn.setStyleSheet("""
                QPushButton {
                    background-color: transparent;
                    color: #D4D7DF;
                    border: 1px solid transparent;
                    border-radius: 6px;
                    padding: 4px 10px;
                    font-size: 12px;
                    min-height: 22px;
                }
                QPushButton:hover {
                    background-color: #2E3139;
                    color: #FFFFFF;
                }
                QPushButton:checked {
                    background-color: #2B5B8A;
                    border-color: #52A8F2;
                    color: #FFFFFF;
                    font-weight: 600;
                }
            """)
            btn.clicked.connect(lambda checked=False, tid=tool_id: self._select_tool(tid))
            self._tool_group.addButton(btn)
            self._tool_buttons[tool_id] = btn
            row1.addWidget(btn)
        self._tool_buttons['pen'].setChecked(True)

        row1.addWidget(self._make_sep(toolbar_frame))

        # Undo / Redo / Clear / Restore
        self.btn_undo = self._make_icon_btn('↩ 撤销', '撤销 (Ctrl+Z)', toolbar_frame)
        self.btn_undo.clicked.connect(self.canvas.undo)
        row1.addWidget(self.btn_undo)

        self.btn_redo = self._make_icon_btn('↪ 重做', '重做 (Ctrl+Y)', toolbar_frame)
        self.btn_redo.clicked.connect(self.canvas.redo)
        row1.addWidget(self.btn_redo)

        btn_clear = self._make_icon_btn('清空', '清空本次标注', toolbar_frame)
        btn_clear.clicked.connect(self.canvas.clear_annotations)
        row1.addWidget(btn_clear)

        if self._original_qimage is not None:
            self.btn_restore_orig = self._make_icon_btn(
                '↺ 还原原图', '恢复为最初未标注前的原图（即使已保存也可还原）', toolbar_frame)
            self.btn_restore_orig.setStyleSheet("""
                QPushButton {
                    background-color: #3A2C24;
                    color: #FFCA8A;
                    border: 1px solid #8A5A32;
                    border-radius: 5px;
                    padding: 4px 10px;
                    font-size: 12px;
                    font-weight: 600;
                    min-height: 22px;
                }
                QPushButton:hover {
                    background-color: #543D2E;
                    border-color: #FFA94D;
                    color: #FFFFFF;
                }
            """)
            self.btn_restore_orig.clicked.connect(self._on_restore_original)
            row1.addWidget(self.btn_restore_orig)

        # Row 2: [Mosaic sub-mode] | Stroke width % slider | Color swatches | Cancel & Done
        self._mosaic_mode_widget = QtWidgets.QWidget(toolbar_frame)
        self._mosaic_mode_widget.setStyleSheet('background: transparent;')
        mm_layout = QtWidgets.QHBoxLayout(self._mosaic_mode_widget)
        mm_layout.setContentsMargins(0, 0, 0, 0)
        mm_layout.setSpacing(4)
        mm_lbl = QtWidgets.QLabel('形态:', self._mosaic_mode_widget)
        mm_lbl.setStyleSheet('background: transparent; color: #9A9EA8; font-size: 11px;')
        mm_layout.addWidget(mm_lbl)

        self._mosaic_mode_group = QtWidgets.QButtonGroup(self)
        self._mosaic_mode_group.setExclusive(True)
        self._mosaic_mode_buttons = {}
        for m_id, m_lbl, m_tip in (
            ('mosaic_brush', '画笔', '马赛克画笔涂抹（滚轮调节笔刷大小）'),
            ('mosaic', '矩形', '矩形框选区域打马赛克'),
        ):
            mbtn = QtWidgets.QPushButton(m_lbl, self._mosaic_mode_widget)
            mbtn.setCheckable(True)
            mbtn.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
            mbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            mbtn.setToolTip(m_tip)
            mbtn.setStyleSheet("""
                QPushButton {
                    background-color: transparent;
                    color: #BDBFC8;
                    border: 1px solid #383B44;
                    border-radius: 5px;
                    padding: 3px 9px;
                    font-size: 11px;
                    min-height: 20px;
                }
                QPushButton:hover { border-color: #52A8F2; color: #FFFFFF; }
                QPushButton:checked {
                    background-color: #2B5B8A;
                    border-color: #52A8F2;
                    color: #FFFFFF;
                    font-weight: 600;
                }
            """)
            mbtn.clicked.connect(lambda checked=False, mid=m_id: self._select_mosaic_mode(mid))
            self._mosaic_mode_group.addButton(mbtn)
            self._mosaic_mode_buttons[m_id] = mbtn
            mm_layout.addWidget(mbtn)
        self._mosaic_mode_buttons['mosaic_brush'].setChecked(True)
        mm_layout.addWidget(self._make_sep(self._mosaic_mode_widget))
        self._mosaic_mode_widget.hide()
        row2.addWidget(self._mosaic_mode_widget)

        width_lbl = QtWidgets.QLabel('粗细:', toolbar_frame)
        width_lbl.setStyleSheet('background: transparent; color: #9A9EA8; font-size: 11px;')
        row2.addWidget(width_lbl)

        self.width_slider = QtWidgets.QSlider(Qt.Orientation.Horizontal, toolbar_frame)
        self.width_slider.setRange(1, 100)
        self.width_slider.setValue(self.canvas.stroke_percent)
        self.width_slider.setFixedWidth(130)
        self.width_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.width_slider.setToolTip('拖动或直接在画布滚动滚轮调整粗细 (1% ~ 100%)')
        self.width_slider.setStyleSheet("""
            QSlider::groove:horizontal {
                height: 5px;
                background: #353842;
                border-radius: 2px;
            }
            QSlider::sub-page:horizontal {
                background: #52A8F2;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #E8ECF2;
                border: 1.5px solid #52A8F2;
                width: 13px;
                height: 13px;
                margin: -5px 0;
                border-radius: 7px;
            }
            QSlider::handle:horizontal:hover {
                background: #FFFFFF;
            }
        """)
        self.width_slider.valueChanged.connect(self._on_width_slider_changed)
        row2.addWidget(self.width_slider)

        self.width_pct_lbl = QtWidgets.QLabel(f'{self.canvas.stroke_percent}%', toolbar_frame)
        self.width_pct_lbl.setFixedWidth(36)
        self.width_pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.width_pct_lbl.setStyleSheet('background: transparent; color: #DCE2EC; font-size: 11px; font-weight: 600;')
        row2.addWidget(self.width_pct_lbl)

        row2.addWidget(self._make_sep(toolbar_frame))

        color_lbl = QtWidgets.QLabel('颜色:', toolbar_frame)
        color_lbl.setStyleSheet('background: transparent; color: #9A9EA8; font-size: 11px;')
        row2.addWidget(color_lbl)

        self._color_buttons = []
        for hex_col, cname in PRESET_COLORS:
            cbtn = QtWidgets.QPushButton('', toolbar_frame)
            cbtn.setFixedSize(22, 22)
            cbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            cbtn.setToolTip(f'颜色：{cname}')
            cbtn.setProperty('hex_color', hex_col)
            cbtn.clicked.connect(lambda checked=False, h=hex_col: self._select_color(h))
            self._color_buttons.append(cbtn)
            row2.addWidget(cbtn)
        self._refresh_color_swatches()

        custom_col_btn = QtWidgets.QPushButton('调色', toolbar_frame)
        custom_col_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        custom_col_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        custom_col_btn.setToolTip('自定义颜色')
        custom_col_btn.setStyleSheet("""
            QPushButton {
                background-color: #2A2C33;
                color: #C8CCD4;
                border: 1px solid #3C404A;
                border-radius: 5px;
                padding: 3px 9px;
                font-size: 11px;
                min-height: 20px;
            }
            QPushButton:hover { border-color: #52A8F2; color: #FFFFFF; }
        """)
        custom_col_btn.clicked.connect(self._pick_custom_color)
        row2.addWidget(custom_col_btn)

        row2.addStretch(1)

        # Cancel / Confirm
        btn_cancel = QtWidgets.QPushButton('取消', toolbar_frame)
        btn_cancel.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.setToolTip('放弃本次标注 (Esc)')
        btn_cancel.setStyleSheet("""
            QPushButton {
                background-color: #2A2C32;
                color: #C8CCD4;
                border: 1px solid #3F424C;
                border-radius: 6px;
                padding: 4px 14px;
                font-size: 12px;
                min-height: 22px;
            }
            QPushButton:hover {
                background-color: #3A3D46;
                color: #FFFFFF;
            }
        """)
        btn_cancel.clicked.connect(self.reject)
        row2.addWidget(btn_cancel)

        btn_ok = QtWidgets.QPushButton('✓ 完成', toolbar_frame)
        btn_ok.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ok.setToolTip('保存标注到图片 (Enter)')
        btn_ok.setStyleSheet("""
            QPushButton {
                background-color: #2E7D4F;
                color: #FFFFFF;
                border: 1px solid #3FA368;
                border-radius: 6px;
                padding: 4px 16px;
                font-size: 12px;
                font-weight: 600;
                min-height: 22px;
            }
            QPushButton:hover {
                background-color: #399660;
                border-color: #55C482;
            }
        """)
        btn_ok.clicked.connect(self.accept)
        row2.addWidget(btn_ok)

        tb_outer.addLayout(row1)
        tb_outer.addLayout(row2)

        bar_row = QtWidgets.QHBoxLayout()
        bar_row.addStretch(1)
        bar_row.addWidget(toolbar_frame)
        bar_row.addStretch(1)
        layout.addLayout(bar_row)

        self._update_history_buttons()
        apply_windows_dark_titlebar(self)

    def _make_sep(self, parent):
        sep = QtWidgets.QFrame(parent)
        sep.setFixedSize(1, 20)
        sep.setStyleSheet('background-color: #3B3E48;')
        return sep

    def _make_icon_btn(self, text, tip, parent):
        btn = QtWidgets.QPushButton(text, parent)
        btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tip)
        btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #C8CCD4;
                border: 1px solid transparent;
                border-radius: 5px;
                padding: 3px 8px;
                font-size: 12px;
                min-height: 20px;
            }
            QPushButton:hover:enabled {
                background-color: #2E3139;
                color: #FFFFFF;
            }
            QPushButton:disabled {
                color: #555861;
            }
        """)
        return btn

    def _select_tool(self, tool_id: str):
        if tool_id in ('mosaic', 'mosaic_brush'):
            actual = self._last_mosaic_tool if tool_id == 'mosaic_brush' else tool_id
            self.canvas.active_tool = actual
            self._tool_buttons['mosaic_brush'].setChecked(True)
            self._mosaic_mode_widget.setVisible(True)
            if actual in self._mosaic_mode_buttons:
                self._mosaic_mode_buttons[actual].setChecked(True)
        else:
            self.canvas.active_tool = tool_id
            if tool_id in self._tool_buttons:
                self._tool_buttons[tool_id].setChecked(True)
            self._mosaic_mode_widget.setVisible(False)
        self.canvas.update()
        self.canvas.setFocus()

    def _select_mosaic_mode(self, mode_id: str):
        self._last_mosaic_tool = mode_id
        self.canvas.active_tool = mode_id
        self._tool_buttons['mosaic_brush'].setChecked(True)
        if mode_id in self._mosaic_mode_buttons:
            self._mosaic_mode_buttons[mode_id].setChecked(True)
        self._mosaic_mode_widget.setVisible(True)
        self.canvas.update()
        self.canvas.setFocus()

    def _on_width_slider_changed(self, value: int):
        self.width_pct_lbl.setText(f'{int(value)}%')
        self.canvas.set_stroke_percent(int(value), show_hint=False)
        self.canvas.setFocus()

    def _on_canvas_stroke_percent_changed(self, value: int):
        self.width_slider.blockSignals(True)
        self.width_slider.setValue(int(value))
        self.width_slider.blockSignals(False)
        self.width_pct_lbl.setText(f'{int(value)}%')

    def _select_color(self, hex_color: str):
        self.canvas.active_color = QtGui.QColor(hex_color)
        self._refresh_color_swatches()
        self.canvas.setFocus()

    def _pick_custom_color(self):
        chosen = QtWidgets.QColorDialog.getColor(
            self.canvas.active_color, self, '选择标注颜色')
        if chosen.isValid():
            self.canvas.active_color = chosen
            self._refresh_color_swatches()
        self.canvas.setFocus()

    def _refresh_color_swatches(self):
        cur_hex = self.canvas.active_color.name().lower()
        for btn in self._color_buttons:
            h = str(btn.property('hex_color')).lower()
            border = '2px solid #52A8F2' if h == cur_hex else '1.5px solid #4A4E5A'
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {h};
                    border: {border};
                    border-radius: 11px;
                }}
                QPushButton:hover {{
                    border: 2px solid #FFFFFF;
                }}
            """)

    def _on_restore_original(self):
        if self._original_qimage is None:
            return
        self.canvas.base_image = self._original_qimage.convertToFormat(
            QtGui.QImage.Format.Format_RGBA8888)
        self.canvas.annotations.clear()
        self.canvas.redo_stack.clear()
        self.restored_to_original = True
        self._update_history_buttons()
        self.canvas.update()
        self.canvas.setFocus()

    def _update_history_buttons(self):
        self.btn_undo.setEnabled(bool(self.canvas.annotations))
        self.btn_redo.setEnabled(bool(self.canvas.redo_stack))

    def result_image(self) -> QtGui.QImage:
        return self.canvas.bake_result_image()

    def keyPressEvent(self, event):
        if self.canvas._text_edit.isVisible():
            if event.key() == Qt.Key.Key_Escape:
                self.canvas._text_edit.hide()
                self.canvas.setFocus()
                event.accept()
                return
            super().keyPressEvent(event)
            return

        key = event.key()
        mods = event.modifiers()

        if mods & Qt.KeyboardModifier.ControlModifier:
            if key == Qt.Key.Key_Z:
                if mods & Qt.KeyboardModifier.ShiftModifier:
                    self.canvas.redo()
                else:
                    self.canvas.undo()
                event.accept()
                return
            if key == Qt.Key.Key_Y:
                self.canvas.redo()
                event.accept()
                return

        if key == Qt.Key.Key_Y and mods == Qt.KeyboardModifier.ShiftModifier:
            self.canvas.redo()
            event.accept()
            return

        if mods == Qt.KeyboardModifier.NoModifier:
            num_map = {
                Qt.Key.Key_1: 'pen',
                Qt.Key.Key_2: 'rect',
                Qt.Key.Key_3: 'ellipse',
                Qt.Key.Key_4: 'arrow',
                Qt.Key.Key_5: 'line',
                Qt.Key.Key_6: 'mosaic_brush',
                Qt.Key.Key_7: 'text',
            }
            if key in num_map:
                self._select_tool(num_map[key])
                event.accept()
                return
            if key in (Qt.Key.Key_Space, Qt.Key.Key_0):
                self.canvas.fit_to_view()
                event.accept()
                return
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.accept()
                return
            if key == Qt.Key.Key_Escape:
                self.reject()
                return

        super().keyPressEvent(event)
