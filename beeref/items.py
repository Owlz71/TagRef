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

"""Classes for items that are added to the scene by the user (images,
text).
"""

from collections import defaultdict
from functools import cached_property
import logging
import math
import os.path
import time

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt

from beeref import commands
from beeref.config import BeeSettings
from beeref.constants import COLORS
from beeref.selection import SelectableMixin


logger = logging.getLogger(__name__)

ANIMATED_IMAGE_EXTS = {'.gif', '.webp', '.apng', '.mng'}


def is_animated_image_file(path) -> bool:
    """Return True if *path* is an existing local multi-frame animated image (GIF/WebP/APNG)."""
    if not path or not isinstance(path, str):
        return False
    ext = os.path.splitext(path)[1].lower()
    if ext not in ANIMATED_IMAGE_EXTS or not os.path.isfile(path):
        return False
    reader = QtGui.QImageReader(path)
    if not reader.supportsAnimation():
        return False
    count = reader.imageCount()
    return count > 1 or count == 0

item_registry = {}


def register_item(cls):
    item_registry[cls.TYPE] = cls
    return cls


def sort_by_filename(items):
    """Order items by filename.

    Items with a filename (ordered by filename) first, then items
    without a filename but with a save_id follow (ordered by
    save_id), then remaining items in the order that they have
    been inserted into the scene.
    """

    items_by_filename = []
    items_by_save_id = []
    items_remaining = []

    for item in items:
        if getattr(item, 'filename', None):
            items_by_filename.append(item)
        elif getattr(item, 'save_id', None):
            items_by_save_id.append(item)
        else:
            items_remaining.append(item)

    items_by_filename.sort(key=lambda x: x.filename)
    items_by_save_id.sort(key=lambda x: x.save_id)
    return items_by_filename + items_by_save_id + items_remaining


class BeeItemMixin(SelectableMixin):
    """Base for all items added by the user."""

    def set_pos_center(self, pos):
        """Sets the position using the item's center as the origin point."""

        self.setPos(pos - self.center_scene_coords)

    def has_selection_outline(self):
        return self.isSelected()

    def has_selection_handles(self):
        return (self.isSelected()
                and self.scene()
                and self.scene().has_single_selection())

    def selection_action_items(self):
        """The items affected by selection actions like scaling and rotating.
        """
        return [self]

    def on_selected_change(self, value):
        if (value and self.scene()
                and not self.scene().has_selection()
                and not self.scene().active_mode is None):
            self.bring_to_front()

    def update_from_data(self, **kwargs):
        self.save_id = kwargs.get('save_id', self.save_id)
        self.setPos(kwargs.get('x', self.pos().x()),
                    kwargs.get('y', self.pos().y()))
        self.setZValue(kwargs.get('z', self.zValue()))
        self.setScale(kwargs.get('scale', self.scale()))
        self.setRotation(kwargs.get('rotation', self.rotation()))
        if kwargs.get('flip', 1) != self.flip():
            self.do_flip()


@register_item
class BeePixmapItem(BeeItemMixin, QtWidgets.QGraphicsPixmapItem):
    """Class for images added by the user."""

    TYPE = 'pixmap'
    CROP_HANDLE_SIZE = 15

    def __init__(self, image, filename=None, **kwargs):
        super().__init__(QtGui.QPixmap.fromImage(image))
        self.save_id = None
        self.filename = filename
        self.source_path = (
            os.path.abspath(filename)
            if filename and os.path.exists(filename)
            else None
        )
        self.content_hash = kwargs.get('content_hash')
        self.storage_mode = kwargs.get('storage_mode')
        self.orig_source_path = kwargs.get('orig_source_path')
        self.orig_content_hash = kwargs.get('orig_content_hash')
        self.is_missing_source = False
        self.doc_tags = list(kwargs.get('doc_tags') or [])
        self.doc_note = str(kwargs.get('doc_note') or '')
        self._movie = None
        self._movie_path = None
        self._movie_paused_by_viewport = False
        self._last_paint_ts = 0.0
        self._grayscale_frame_num = -1
        self._grayscale_movie_pixmap = None
        self.reset_crop()
        logger.debug(f'Initialized {self}')
        self.is_image = True
        self.crop_mode = False
        self.init_selectable()
        self.settings = BeeSettings()
        self.grayscale = False

    def is_animated(self) -> bool:
        """Return True if this item represents a multi-frame animated image (e.g. GIF)."""
        if self._movie is not None:
            return True
        path = self.source_path or self.filename
        return bool(path and is_animated_image_file(path))

    def init_animation(self, path=None) -> bool:
        """Initialize on-demand QMovie playback on the GUI thread (CacheNone for low RAM)."""
        app = QtWidgets.QApplication.instance()
        if app is not None and QtCore.QThread.currentThread() != app.thread():
            return False
        target = path or self.source_path or self.filename
        if not target or not is_animated_image_file(target):
            self.stop_animation()
            return False
        abs_target = os.path.abspath(target)
        if self._movie is not None and self._movie_path == abs_target:
            return True
        self.stop_animation()
        movie = QtGui.QMovie(abs_target)
        if not movie.isValid():
            movie.deleteLater()
            return False
        # CacheNone avoids caching all uncompressed frames in RAM
        movie.setCacheMode(QtGui.QMovie.CacheMode.CacheNone)
        movie.frameChanged.connect(self._on_movie_frame_changed)
        self._movie = movie
        self._movie_path = abs_target
        self._movie_paused_by_viewport = False
        self._last_paint_ts = time.monotonic()
        self._grayscale_frame_num = -1
        self._grayscale_movie_pixmap = None
        movie.start()
        return True

    def stop_animation(self):
        """Stop and dispose QMovie if active."""
        if self._movie is not None:
            try:
                self._movie.frameChanged.disconnect(self._on_movie_frame_changed)
            except Exception:
                pass
            self._movie.stop()
            self._movie.deleteLater()
            self._movie = None
            self._movie_path = None
            self._movie_paused_by_viewport = False
            self._grayscale_movie_pixmap = None
            self._grayscale_frame_num = -1

    def _should_pause_for_overlay(self) -> bool:
        scene = self.scene()
        if scene is None:
            return True
        if getattr(scene, 'edit_item', None) is not None:
            return True
        for v in scene.views():
            fn = getattr(v, '_has_active_overlay', None)
            if fn is not None and fn():
                return True
        return False

    def _on_movie_frame_changed(self, _frame_num):
        if self._movie is None:
            return
        # Auto-pause when off-screen, hidden, detached, in crop mode, or while editing overlays are open
        if (self.scene() is None
                or not self.isVisible()
                or self.crop_mode
                or self._should_pause_for_overlay()
                or (time.monotonic() - self._last_paint_ts) > 0.6):
            self._movie.setPaused(True)
            self._movie_paused_by_viewport = True
            return
        self.update()

    def _current_display_pixmap(self):
        """Return the active pixmap (current movie frame if animated, else static pixmap)."""
        if self._movie is not None and not self.crop_mode:
            m_pm = self._movie.currentPixmap()
            if not m_pm.isNull():
                if not self.grayscale:
                    return m_pm
                fnum = self._movie.currentFrameNumber()
                if self._grayscale_movie_pixmap is None or self._grayscale_frame_num != fnum:
                    img = QtGui.QImage(
                        m_pm.size(), QtGui.QImage.Format.Format_Grayscale8)
                    img.fill(QtGui.QColor(*COLORS['Scene:Canvas']))
                    p = QtGui.QPainter(img)
                    p.drawPixmap(0, 0, m_pm)
                    p.end()
                    self._grayscale_movie_pixmap = QtGui.QPixmap.fromImage(img)
                    self._grayscale_frame_num = fnum
                return self._grayscale_movie_pixmap
        return self._grayscale_pixmap if self.grayscale else self.pixmap()

    def itemChange(self, change, value):
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemSceneHasChanged:
            if self._movie is not None:
                if value is None:
                    # Pause instead of destroying so Undo/Redo can resume seamlessly
                    self._movie.setPaused(True)
                    self._movie_paused_by_viewport = True
                else:
                    self._last_paint_ts = time.monotonic()
                    if self._movie.state() == QtGui.QMovie.MovieState.Paused:
                        self._movie.setPaused(False)
                    elif self._movie.state() == QtGui.QMovie.MovieState.NotRunning:
                        self._movie.start()
                    self._movie_paused_by_viewport = False
        return super().itemChange(change, value)

    @classmethod
    def create_from_data(self, **kwargs):
        item = kwargs.pop('item', None)
        qimage = kwargs.pop('qimage', None)
        data = kwargs.pop('data', {})
        if item is None:
            item = BeePixmapItem(qimage if qimage is not None else QtGui.QImage())
            item.is_missing_source = kwargs.pop('is_missing_source', False)
        item.filename = item.filename or data.get('filename')
        item.source_path = item.source_path or data.get('source_path')
        item.content_hash = item.content_hash or data.get('content_hash')
        item.storage_mode = item.storage_mode or data.get('storage_mode')
        item.orig_source_path = item.orig_source_path or data.get('orig_source_path')
        item.orig_content_hash = item.orig_content_hash or data.get('orig_content_hash')
        if 'crop' in data:
            item.crop = QtCore.QRectF(*data['crop'])
        item.setOpacity(data.get('opacity', 1))
        item.grayscale = data.get('grayscale', False)
        raw_doc_tags = data.get('doc_tags')
        if isinstance(raw_doc_tags, list):
            item.doc_tags = [str(t).strip() for t in raw_doc_tags if str(t).strip()]
        item.doc_note = str(data.get('doc_note') or '')
        if not item.is_missing_source:
            item.init_animation()
        return item

    def __str__(self):
        size = self.pixmap().size()
        return (f'Image "{self.filename}" {size.width()} x {size.height()}')

    @property
    def crop(self):
        return self._crop

    @crop.setter
    def crop(self, value):
        logger.debug(f'Setting crop for {self} to {value}')
        self.prepareGeometryChange()
        self._crop = value
        self.update()

    @property
    def grayscale(self):
        return self._grayscale

    @grayscale.setter
    def grayscale(self, value):
        logger.debug('Setting grayscale for {self} to {value}')
        self._grayscale = value
        if value is True:
            # Using the grayscale image format to convert to grayscale
            # loses an image's tranparency. So the straightworward
            # following method gives us an ugly black replacement:
            # img = img.convertToFormat(QtGui.QImage.Format.Format_Grayscale8)

            # Instead, we will fill the background with the current
            # canvas colour, so the issue is only visible if the image
            # overlaps other images. The way we do it here only works
            # as long as the canvas colour is itself grayscale,
            # though.
            img = QtGui.QImage(
                self.pixmap().size(), QtGui.QImage.Format.Format_Grayscale8)
            img.fill(QtGui.QColor(*COLORS['Scene:Canvas']))
            painter = QtGui.QPainter(img)
            painter.drawPixmap(0, 0, self.pixmap())
            painter.end()
            self._grayscale_pixmap = QtGui.QPixmap.fromImage(img)

            # Alternative methods that have their own issues:
            #
            # 1. Use setAlphaChannel of the resulting grayscale
            # image. How do we get the original alpha channel? Using
            # the whole original image also takes color values into
            # account, not just their alpha values.
            #
            # 2. QtWidgets.QGraphicsColorizeEffect() with black colour
            # on the GraphicsItem. This applys to everything the paint
            # method does, so the selection outline/handles will also
            # be gray. setGraphicsEffect is only available on some
            # widgets, so we can't apply it selectively.
            #
            # 3. Going through every pixel and doing it manually — bad
            # performance.
        else:
            self._grayscale_pixmap = None

        self.update()

    def sample_color_at(self, pos):
        ipos = self.mapFromScene(pos)
        if self.grayscale:
            pm = self._grayscale_pixmap
        else:
            pm = self.pixmap()
        img = pm.toImage()

        color = img.pixelColor(int(ipos.x()), int(ipos.y()))
        if color.alpha():
            return color

    def bounding_rect_unselected(self):
        if self.crop_mode:
            return QtWidgets.QGraphicsPixmapItem.boundingRect(self)
        else:
            return self.crop

    def get_extra_save_data(self):
        sz = self.pixmap().size()
        data = {
            'filename': self.filename,
            'opacity': self.opacity(),
            'grayscale': self.grayscale,
            'crop': [self.crop.topLeft().x(),
                     self.crop.topLeft().y(),
                     self.crop.width(),
                     self.crop.height()],
            'orig_size': [sz.width(), sz.height()],
        }
        if self.source_path:
            data['source_path'] = self.source_path
        if self.content_hash:
            data['content_hash'] = self.content_hash
        if self.storage_mode:
            data['storage_mode'] = self.storage_mode
        if self.orig_source_path:
            data['orig_source_path'] = self.orig_source_path
        if self.orig_content_hash:
            data['orig_content_hash'] = self.orig_content_hash
        if self.doc_tags:
            data['doc_tags'] = list(self.doc_tags)
        if self.doc_note:
            data['doc_note'] = self.doc_note
        return data

    def get_filename_for_export(self, imgformat, save_id_default=None):
        save_id = self.save_id or save_id_default
        assert save_id is not None

        if self.filename:
            basename = os.path.splitext(os.path.basename(self.filename))[0]
            return f'{save_id:04}-{basename}.{imgformat}'
        else:
            return f'{save_id:04}.{imgformat}'

    def get_imgformat(self, img):
        """Determines the format for storing this image."""

        formt = self.settings.valueOrDefault('Items/image_storage_format')

        if formt == 'best':
            # Images with alpha channel and small images are stored as png
            if (img.hasAlphaChannel()
                    or (img.height() < 500 and img.width() < 500)):
                formt = 'png'
            else:
                formt = 'jpg'

        logger.debug(f'Found format {formt} for {self}')
        return formt

    def pixmap_to_bytes(self, apply_grayscale=False, apply_crop=False):
        """Convert the pixmap data to PNG bytestring."""
        barray = QtCore.QByteArray()
        buffer = QtCore.QBuffer(barray)
        buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
        if apply_grayscale and self.grayscale:
            pm = self._grayscale_pixmap
        else:
            pm = self.pixmap()

        if apply_crop:
            pm = pm.copy(self.crop.toRect())

        img = pm.toImage()
        imgformat = self.get_imgformat(img)
        img.save(buffer, imgformat.upper(), quality=90)
        return (barray.data(), imgformat)

    def setPixmap(self, pixmap):
        super().setPixmap(pixmap)
        self.reset_crop()

    def pixmap_from_bytes(self, data):
        """Set image pimap from a bytestring."""
        pixmap = QtGui.QPixmap()
        pixmap.loadFromData(data)
        self.setPixmap(pixmap)

    def create_copy(self):
        item = BeePixmapItem(QtGui.QImage(), self.filename)
        item.source_path = self.source_path
        item.content_hash = self.content_hash
        item.storage_mode = self.storage_mode
        item.orig_source_path = self.orig_source_path
        item.orig_content_hash = self.orig_content_hash
        item.is_missing_source = self.is_missing_source
        item.setPixmap(self.pixmap())
        item.setPos(self.pos())
        item.setZValue(self.zValue())
        item.setScale(self.scale())
        item.setRotation(self.rotation())
        item.setOpacity(self.opacity())
        item.grayscale = self.grayscale
        if self.flip() == -1:
            item.do_flip()
        item.crop = self.crop
        item.doc_tags = list(self.doc_tags)
        item.doc_note = self.doc_note
        if self._movie_path:
            item.init_animation(self._movie_path)
        return item

    @cached_property
    def color_gamut(self):
        logger.debug(f'Calculating color gamut for {self}')
        gamut = defaultdict(int)
        img = self.pixmap().toImage()
        # Don't evaluate every pixel for larger images:
        step = max(1, int(max(img.width(), img.height()) / 1000))
        logger.debug(f'Considering every {step}. row/column')

        # Not actually faster than solution below :(
        # ptr = img.bits()
        # size = img.sizeInBytes()
        # pixelsize = int(img.sizeInBytes() / img.width() / img.height())
        # ptr.setsize(size)
        # for pixel in batched(ptr, n=pixelsize):
        #     r, g, b, alpha = tuple(map(ord, pixel))
        #     if 5 < alpha and 5 < r < 250 and 5 < g < 250 and 5 < b < 250:
        #         # Only consider pixels that aren't close to
        #         # transparent, white or black
        #         rgb = QtGui.QColor(r, g, b)
        #         gamut[rgb.hue(), rgb.saturation()] += 1

        for i in range(0, img.width(), step):
            for j in range(0, img.height(), step):
                rgb = img.pixelColor(i, j)
                rgbtuple = (rgb.red(), rgb.blue(), rgb.green())
                if (5 < rgb.alpha()
                        and min(rgbtuple) < 250 and max(rgbtuple) > 5):
                    # Only consider pixels that aren't close to
                    # transparent, white or black
                    gamut[rgb.hue(), rgb.saturation()] += 1

        logger.debug(f'Got {len(gamut)} color gamut values')
        return gamut

    def copy_to_clipboard(self, clipboard):
        if self._movie_path and os.path.isfile(self._movie_path):
            mime = QtCore.QMimeData()
            mime.setUrls([QtCore.QUrl.fromLocalFile(self._movie_path)])
            mime.setImageData(self._current_display_pixmap().toImage())
            clipboard.setMimeData(mime)
            return
        from beeref.fileio.asset_store import export_images_for_clipboard
        exported = export_images_for_clipboard([self])
        if exported:
            file_path, qimg, png_bytes = exported[0]
            mime = QtCore.QMimeData()
            mime.setUrls([QtCore.QUrl.fromLocalFile(file_path)])
            mime.setImageData(qimg)
            mime.setData('image/png', png_bytes)
            clipboard.setMimeData(mime)
        else:
            clipboard.setPixmap(self.pixmap())

    def has_original_backup(self) -> bool:
        return bool(self.orig_source_path or self.orig_content_hash)

    def load_original_qimage(self, pool_root: str = None) -> QtGui.QImage:
        """Load the un-annotated original image from disk or asset_pool backup."""
        if self.orig_source_path and os.path.isfile(self.orig_source_path):
            from beeref.fileio.image import exif_rotated_image
            img = exif_rotated_image(self.orig_source_path)
            if not img.isNull():
                return img
        if self.orig_content_hash:
            from beeref.fileio import asset_store
            img = asset_store.load_pooled_qimage(self.orig_content_hash, pool_root=pool_root)
            if not img.isNull():
                return img
        return QtGui.QImage()

    def reset_crop(self):
        self.crop = QtCore.QRectF(
            0, 0, self.pixmap().size().width(), self.pixmap().size().height())

    def compute_trimmed_crop(self, alpha_threshold=5):
        """Compute tight non-transparent bounding box in pixmap coordinates.

        Returns a new QRectF if transparent borders can be trimmed, else None.
        """
        pm = self.pixmap()
        if pm.isNull():
            return None
        qimg = pm.toImage()
        if not qimg.hasAlphaChannel():
            return None

        from PIL import Image
        rgba = qimg.convertToFormat(QtGui.QImage.Format.Format_RGBA8888)
        w, h = rgba.width(), rgba.height()
        bpl = rgba.bytesPerLine()
        ptr = rgba.bits()
        ptr.setsize(h * bpl)
        pil_img = Image.frombuffer('RGBA', (w, h), bytes(ptr), 'raw', 'RGBA', bpl, 1)
        alpha = pil_img.getchannel('A')
        if alpha_threshold > 0:
            alpha = alpha.point(lambda a: 255 if a > alpha_threshold else 0)
        bbox = alpha.getbbox()
        if not bbox:
            return None

        left, top, right, bottom = bbox
        # Clamp within current crop if user already manually cropped a sub-region
        cur = self.crop
        new_crop = QtCore.QRectF(
            max(cur.left(), float(left)),
            max(cur.top(), float(top)),
            0.0,
            0.0,
        )
        new_right = min(cur.right(), float(right))
        new_bottom = min(cur.bottom(), float(bottom))
        if new_right <= new_crop.left() + 1 or new_bottom <= new_crop.top() + 1:
            return None
        new_crop.setRight(new_right)
        new_crop.setBottom(new_bottom)

        # Only return if we actually trimmed at least 1px from any side
        if (abs(new_crop.left() - cur.left()) < 1.0
                and abs(new_crop.top() - cur.top()) < 1.0
                and abs(new_crop.right() - cur.right()) < 1.0
                and abs(new_crop.bottom() - cur.bottom()) < 1.0):
            return None
        return new_crop

    def apply_auto_trim_if_enabled(self):
        """Auto-trim transparent borders on newly imported images when enabled in settings."""
        if self.is_animated():
            return
        if self.settings.valueOrDefault('Import/auto_trim_transparent'):
            new_crop = self.compute_trimmed_crop()
            if new_crop is not None:
                self.crop = new_crop

    @property
    def crop_handle_size(self):
        return self.fixed_length_for_viewport(self.CROP_HANDLE_SIZE)

    def crop_handle_topleft(self):
        topleft = self.crop_temp.topLeft()
        return QtCore.QRectF(
            topleft.x(),
            topleft.y(),
            self.crop_handle_size,
            self.crop_handle_size)

    def crop_handle_bottomleft(self):
        bottomleft = self.crop_temp.bottomLeft()
        return QtCore.QRectF(
            bottomleft.x(),
            bottomleft.y() - self.crop_handle_size,
            self.crop_handle_size,
            self.crop_handle_size)

    def crop_handle_bottomright(self):
        bottomright = self.crop_temp.bottomRight()
        return QtCore.QRectF(
            bottomright.x() - self.crop_handle_size,
            bottomright.y() - self.crop_handle_size,
            self.crop_handle_size,
            self.crop_handle_size)

    def crop_handle_topright(self):
        topright = self.crop_temp.topRight()
        return QtCore.QRectF(
            topright.x() - self.crop_handle_size,
            topright.y(),
            self.crop_handle_size,
            self.crop_handle_size)

    def crop_handles(self):
        return (self.crop_handle_topleft,
                self.crop_handle_bottomleft,
                self.crop_handle_bottomright,
                self.crop_handle_topright)

    def crop_edge_top(self):
        topleft = self.crop_temp.topLeft()
        return QtCore.QRectF(
            topleft.x() + self.crop_handle_size,
            topleft.y(),
            self.crop_temp.width() - 2 * self.crop_handle_size,
            self.crop_handle_size)

    def crop_edge_left(self):
        topleft = self.crop_temp.topLeft()
        return QtCore.QRectF(
            topleft.x(),
            topleft.y() + self.crop_handle_size,
            self.crop_handle_size,
            self.crop_temp.height() - 2 * self.crop_handle_size)

    def crop_edge_bottom(self):
        bottomleft = self.crop_temp.bottomLeft()
        return QtCore.QRectF(
            bottomleft.x() + self.crop_handle_size,
            bottomleft.y() - self.crop_handle_size,
            self.crop_temp.width() - 2 * self.crop_handle_size,
            self.crop_handle_size)

    def crop_edge_right(self):
        topright = self.crop_temp.topRight()
        return QtCore.QRectF(
            topright.x() - self.crop_handle_size,
            topright.y() + self.crop_handle_size,
            self.crop_handle_size,
            self.crop_temp.height() - 2 * self.crop_handle_size)

    def crop_edges(self):
        return (self.crop_edge_top,
                self.crop_edge_left,
                self.crop_edge_bottom,
                self.crop_edge_right)

    def get_crop_handle_cursor(self, handle):
        """Gets the crop cursor for the given handle."""

        is_topleft_or_bottomright = handle in (
            self.crop_handle_topleft, self.crop_handle_bottomright)
        return self.get_diag_cursor(is_topleft_or_bottomright)

    def get_crop_edge_cursor(self, edge):
        """Gets the crop edge cursor for the given edge."""

        top_or_bottom = edge in (
            self.crop_edge_top, self.crop_edge_bottom)
        sideways = (45 < self.rotation() < 135
                    or 225 < self.rotation() < 315)

        if top_or_bottom is sideways:
            return Qt.CursorShape.SizeHorCursor
        else:
            return Qt.CursorShape.SizeVerCursor

    def draw_crop_rect(self, painter, rect):
        """Paint a dotted rectangle for the cropping UI."""
        pen = QtGui.QPen(QtGui.QColor(255, 255, 255))
        pen.setWidth(2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawRect(rect)
        pen.setColor(QtGui.QColor(0, 0, 0))
        pen.setStyle(Qt.PenStyle.DotLine)
        painter.setPen(pen)
        painter.drawRect(rect)

    def paint(self, painter, option, widget):
        if abs(painter.combinedTransform().m11()) < 2:
            # We want image smoothing, but only for images where we
            # are not zoomed in a lot. This is to ensure that for
            # example icons and pixel sprites can be viewed correctly.
            painter.setRenderHint(painter.RenderHint.SmoothPixmapTransform)

        if self.crop_mode:
            self.paint_debug(painter, option, widget)

            # 1. Draw full original image + darken area outside crop_temp
            full_rect = QtCore.QRectF(0, 0, self.pixmap().width(), self.pixmap().height())
            painter.drawPixmap(0, 0, self.pixmap())
            path = QtWidgets.QGraphicsPixmapItem.shape(self)
            path.addRect(self.crop_temp)
            color = QtGui.QColor(0, 0, 0, 115)
            painter.setBrush(QtGui.QBrush(color))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPath(path)
            painter.setBrush(QtGui.QBrush())

            # 2. Outer dashed frame showing full ORIGINAL image bounds (clearly visible even for transparent PNGs)
            orig_pen = QtGui.QPen(QtGui.QColor(180, 195, 215, 200), 1.5, Qt.PenStyle.DashLine)
            orig_pen.setCosmetic(True)
            painter.setPen(orig_pen)
            painter.drawRect(full_rect)

            # 3. Inner solid/dotted crop frame & handles
            for handle in self.crop_handles():
                self.draw_crop_rect(painter, handle())
            self.draw_crop_rect(painter, self.crop_temp)
        else:
            if self._movie is not None:
                self._last_paint_ts = time.monotonic()
                if self._should_pause_for_overlay():
                    if self._movie.state() == QtGui.QMovie.MovieState.Running:
                        self._movie.setPaused(True)
                        self._movie_paused_by_viewport = True
                else:
                    state = self._movie.state()
                    if state == QtGui.QMovie.MovieState.Paused:
                        self._movie.setPaused(False)
                        self._movie_paused_by_viewport = False
                    elif state == QtGui.QMovie.MovieState.NotRunning:
                        self._movie.start()
                        self._movie_paused_by_viewport = False
            pm = self._current_display_pixmap()
            scene = self.scene()
            dim_for_peek = bool(scene is not None and getattr(scene, 'tag_peek_active', False))
            if dim_for_peek:
                painter.save()
                painter.setOpacity(painter.opacity() * 0.25)
            painter.drawPixmap(self.crop, pm, self.crop)
            if dim_for_peek:
                painter.restore()
            if self.is_missing_source:
                painter.save()
                badge_h = max(16.0, self.fixed_length_for_viewport(18.0))
                badge_w = max(72.0, self.fixed_length_for_viewport(86.0))
                br = QtCore.QRectF(
                    self.crop.right() - badge_w - 4,
                    self.crop.bottom() - badge_h - 4,
                    badge_w,
                    badge_h,
                )
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QtGui.QColor(180, 105, 25, 215))
                painter.drawRoundedRect(br, 4, 4)
                font = QtGui.QFont("Segoe UI")
                font.setPixelSize(max(8, int(badge_h * 0.6)))
                painter.setFont(font)
                painter.setPen(QtGui.QColor(255, 255, 255))
                painter.drawText(br, Qt.AlignmentFlag.AlignCenter, '缩略图预览')
                painter.restore()
            self.paint_selectable(painter, option, widget)

    def enter_crop_mode(self):
        logger.debug(f'Entering crop mode on {self}')
        self.prepareGeometryChange()
        self.crop_mode = True
        self.crop_temp = QtCore.QRectF(self.crop)
        self.crop_mode_move = None
        self.crop_mode_event_start = None
        self.grabKeyboard()
        self.update()
        self.scene().crop_item = self

    def exit_crop_mode(self, confirm):
        logger.debug(f'Exiting crop mode with {confirm} on {self}')
        if confirm and self.crop != self.crop_temp:
            self.scene().undo_stack.push(
                commands.CropItem(self, self.crop_temp))
        self.prepareGeometryChange()
        self.crop_mode = False
        self.crop_temp = None
        self.crop_mode_move = None
        self.crop_mode_event_start = None
        self.ungrabKeyboard()
        self.update()
        self.scene().crop_item = None

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.exit_crop_mode(confirm=True)
        elif event.key() == Qt.Key.Key_Escape:
            self.exit_crop_mode(confirm=False)
        else:
            super().keyPressEvent(event)

    def hoverMoveEvent(self, event):
        if not self.crop_mode:
            return super().hoverMoveEvent(event)

        for handle in self.crop_handles():
            if handle().contains(event.pos()):
                self.set_cursor(self.get_crop_handle_cursor(handle))
                return
        for edge in self.crop_edges():
            if edge().contains(event.pos()):
                self.set_cursor(self.get_crop_edge_cursor(edge))
                return
        self.unset_cursor()

    def mousePressEvent(self, event):
        if not self.crop_mode:
            return super().mousePressEvent(event)

        event.accept()
        for handle in self.crop_handles():
            # Click into a handle?
            if handle().contains(event.pos()):
                self.crop_mode_event_start = event.pos()
                self.crop_mode_move = handle
                return
        for edge in self.crop_edges():
            # Click into an edge handle?
            if edge().contains(event.pos()):
                self.crop_mode_event_start = event.pos()
                self.crop_mode_move = edge
                return
        # Click not in handle: confirm & save crop (only Esc cancels)
        self.exit_crop_mode(confirm=True)

    def ensure_point_within_crop_bounds(self, point, handle):
        """Returns the point, or the nearest point within the pixmap."""

        if handle == self.crop_handle_topleft:
            topleft = QtCore.QPointF(0, 0)
            bottomright = self.crop_temp.bottomRight()
        if handle == self.crop_handle_bottomleft:
            topleft = QtCore.QPointF(0, self.crop_temp.top())
            bottomright = QtCore.QPointF(
                self.crop_temp.right(), self.pixmap().size().height())
        if handle == self.crop_handle_bottomright:
            topleft = self.crop_temp.topLeft()
            bottomright = QtCore.QPointF(
                self.pixmap().size().width(), self.pixmap().size().height())
        if handle == self.crop_handle_topright:
            topleft = QtCore.QPointF(self.crop_temp.left(), 0)
            bottomright = QtCore.QPointF(
                self.pixmap().size().width(), self.crop_temp.bottom())
        if handle == self.crop_edge_top:
            topleft = QtCore.QPointF(0, 0)
            bottomright = QtCore.QPointF(
                self.pixmap().size().width(), self.crop_temp.bottom())
        if handle == self.crop_edge_bottom:
            topleft = QtCore.QPointF(0, self.crop_temp.top())
            bottomright = QtCore.QPointF(
                self.pixmap().size().width(), self.pixmap().size().height())
        if handle == self.crop_edge_left:
            topleft = QtCore.QPointF(0, 0)
            bottomright = QtCore.QPointF(
                self.crop_temp.right(), self.pixmap().size().height())
        if handle == self.crop_edge_right:
            topleft = QtCore.QPointF(self.crop_temp.left(), 0)
            bottomright = QtCore.QPointF(
                self.pixmap().size().width(), self.pixmap().size().height())

        point.setX(min(bottomright.x(), max(topleft.x(), point.x())))
        point.setY(min(bottomright.y(), max(topleft.y(), point.y())))

        return point

    def mouseMoveEvent(self, event):
        if self.crop_mode and self.crop_mode_event_start:
            diff = event.pos() - self.crop_mode_event_start
            if self.crop_mode_move == self.crop_handle_topleft:
                new = self.ensure_point_within_crop_bounds(
                    self.crop_temp.topLeft() + diff, self.crop_mode_move)
                self.crop_temp.setTopLeft(new)
            if self.crop_mode_move == self.crop_handle_bottomleft:
                new = self.ensure_point_within_crop_bounds(
                    self.crop_temp.bottomLeft() + diff, self.crop_mode_move)
                self.crop_temp.setBottomLeft(new)
            if self.crop_mode_move == self.crop_handle_bottomright:
                new = self.ensure_point_within_crop_bounds(
                    self.crop_temp.bottomRight() + diff, self.crop_mode_move)
                self.crop_temp.setBottomRight(new)
            if self.crop_mode_move == self.crop_handle_topright:
                new = self.ensure_point_within_crop_bounds(
                    self.crop_temp.topRight() + diff, self.crop_mode_move)
                self.crop_temp.setTopRight(new)
            if self.crop_mode_move == self.crop_edge_top:
                new = self.ensure_point_within_crop_bounds(
                    self.crop_temp.topLeft() + diff, self.crop_mode_move)
                self.crop_temp.setTop(new.y())
            if self.crop_mode_move == self.crop_edge_left:
                new = self.ensure_point_within_crop_bounds(
                    self.crop_temp.topLeft() + diff, self.crop_mode_move)
                self.crop_temp.setLeft(new.x())
            if self.crop_mode_move == self.crop_edge_bottom:
                new = self.ensure_point_within_crop_bounds(
                    self.crop_temp.bottomLeft() + diff, self.crop_mode_move)
                self.crop_temp.setBottom(new.y())
            if self.crop_mode_move == self.crop_edge_right:
                new = self.ensure_point_within_crop_bounds(
                    self.crop_temp.topRight() + diff, self.crop_mode_move)
                self.crop_temp.setRight(new.x())
            self.update()
            self.crop_mode_event_start = event.pos()
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.crop_mode:
            self.crop_mode_move = None
            self.crop_mode_event_start = None
            event.accept()
        else:
            super().mouseReleaseEvent(event)


@register_item
class BeeTextItem(BeeItemMixin, QtWidgets.QGraphicsTextItem):
    """Class for text added by the user."""

    TYPE = 'text'

    def __init__(self, text=None, **kwargs):
        super().__init__(text or "Text")
        self.save_id = None
        logger.debug(f'Initialized {self}')
        self.is_image = False
        self.is_tag = kwargs.get('is_tag', True)
        if 'tag_radius' in kwargs and kwargs['tag_radius'] is not None:
            self.tag_radius = float(kwargs['tag_radius'])
        else:
            self.tag_radius = float(BeeSettings().valueOrDefault('Tags/default_radius'))
        self.bold = bool(kwargs.get('bold', False))
        self.italic = bool(kwargs.get('italic', False))
        self.underline = bool(kwargs.get('underline', False))
        self.strikeout = bool(kwargs.get('strikeout', False))
        self.has_border = bool(kwargs.get('has_border', False))
        self.font_size = int(kwargs.get('font_size', 16))
        self.font_family = kwargs.get('font_family', 'Microsoft YaHei UI')
        self.text_color = kwargs.get('text_color', '#EBEBEB')
        self.bg_color = kwargs.get('bg_color', '#ff2a2a2a')

        self.init_selectable()
        self.is_editable = True
        self.edit_mode = False
        self.document().setDocumentMargin(6)
        self.apply_text_style()

    def apply_text_style(self):
        self.prepareGeometryChange()
        font = QtGui.QFont(self.font_family or "Microsoft YaHei UI", max(6, self.font_size))
        font.setBold(self.bold)
        font.setItalic(self.italic)
        font.setUnderline(self.underline)
        font.setStrikeOut(self.strikeout)
        self.setFont(font)
        self.setDefaultTextColor(QtGui.QColor(self.text_color))
        self.update()

    @classmethod
    def create_from_data(cls, **kwargs):
        data = kwargs.get('data', {})
        item = cls(**data)
        return item

    def __str__(self):
        txt = self.toPlainText()[:40]
        return (f'Text "{txt}"')

    def get_extra_save_data(self):
        return {
            'text': self.toPlainText(),
            'is_tag': self.is_tag,
            'tag_radius': self.tag_radius,
            'bold': self.bold,
            'italic': self.italic,
            'underline': self.underline,
            'strikeout': self.strikeout,
            'has_border': self.has_border,
            'font_size': self.font_size,
            'font_family': self.font_family,
            'text_color': self.text_color,
            'bg_color': self.bg_color,
        }

    def contains(self, point):
        return self.boundingRect().contains(point)

    def paint(self, painter, option, widget):
        rect = QtWidgets.QGraphicsTextItem.boundingRect(self)
        inner = rect.adjusted(0.5, 0.5, -0.5, -0.5)
        scene = self.scene()
        peek_active = bool(
            self.is_tag
            and scene is not None
            and getattr(scene, 'tag_peek_active', False)
        )
        is_focused = bool(
            scene is not None
            and getattr(scene, 'focused_tag', None) is self
        )

        painter.save()
        # Subtle low-profile opacity during normal browsing; full brightness when active/selected/peeking
        if self.is_tag and not (self.isSelected() or self.edit_mode or peek_active or is_focused):
            idle_op = getattr(scene, 'tag_idle_opacity', 0.55) if scene is not None else 0.55
            if idle_op <= 0.005:
                painter.restore()
                self.paint_selectable(painter, option, widget)
                return
            painter.setOpacity(painter.opacity() * idle_op)

        # Gentle wobble + subtle glow emphasis while holding Ctrl (pure visual transform)
        if peek_active:
            phase = getattr(scene, 'tag_peek_phase', 0.0) + (id(self) % 7) * 0.7
            wobble_deg = math.sin(phase) * 2.8
            pulse = 1.04 + 0.025 * math.sin(phase * 1.5)
            cx, cy = inner.center().x(), inner.center().y()
            painter.translate(cx, cy)
            painter.rotate(wobble_deg)
            painter.scale(pulse, pulse)
            painter.translate(-cx, -cy)

        # Solid opaque PureRef-style note background
        bg = QtGui.QColor(self.bg_color or '#ff2a2a2a')
        if bg.isValid() and bg.alpha() > 0:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QtGui.QBrush(bg))
            painter.drawRect(inner)

        # Highlight border during Ctrl Tag Peek, or user-toggled border
        if peek_active:
            glow = QtGui.QPen(QtGui.QColor(82, 168, 242, 235), 2.0)
            glow.setCosmetic(True)
            painter.setPen(glow)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(inner.adjusted(0.5, 0.5, -0.5, -0.5))
        elif self.has_border:
            pen = QtGui.QPen(QtGui.QColor(self.text_color), 1.5)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(inner.adjusted(0.5, 0.5, -0.5, -0.5))

        option.state = QtWidgets.QStyle.StateFlag.State_Enabled
        super().paint(painter, option, widget)
        painter.restore()
        self.paint_selectable(painter, option, widget)

    def create_copy(self):
        item = BeeTextItem(
            self.toPlainText(),
            is_tag=self.is_tag,
            tag_radius=self.tag_radius,
            bold=self.bold,
            italic=self.italic,
            underline=self.underline,
            strikeout=self.strikeout,
            has_border=self.has_border,
            font_size=self.font_size,
            font_family=self.font_family,
            text_color=self.text_color,
            bg_color=self.bg_color,
        )
        item.setPos(self.pos())
        item.setZValue(self.zValue())
        item.setScale(self.scale())
        item.setRotation(self.rotation())
        if self.flip() == -1:
            item.do_flip()
        return item

    def enter_edit_mode(self, select_all=False):
        logger.debug(f'Entering edit mode on {self}')
        self.edit_mode = True
        self.old_text = self.toPlainText()
        self.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextEditorInteraction)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        if select_all:
            cursor = self.textCursor()
            cursor.select(QtGui.QTextCursor.SelectionType.Document)
            self.setTextCursor(cursor)
        self.scene().edit_item = self
        for v in self.scene().views():
            if hasattr(v, 'text_format_bar'):
                v.text_format_bar.sync_to_selection()

    def exit_edit_mode(self, commit=True):
        logger.debug(f'Exiting edit mode on {self}')
        self.edit_mode = False
        # reset selection:
        self.setTextCursor(QtGui.QTextCursor(self.document()))
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        scene = self.scene()
        scene.edit_item = None
        if commit:
            scene.undo_stack.push(
                commands.ChangeText(self, self.toPlainText(), self.old_text))
            if not self.toPlainText().strip():
                logger.debug('Removing empty text item')
                scene.undo_stack.push(
                    commands.DeleteItems(scene, [self]))
        else:
            self.setPlainText(self.old_text)
        for v in scene.views():
            if hasattr(v, 'text_format_bar'):
                v.text_format_bar.sync_to_selection()

    def has_selection_handles(self):
        return super().has_selection_handles() and not self.edit_mode

    def get_flip_bounds(self):
        # Disable edge flip handles on text items to prevent accidental mirrored text
        return []

    def keyPressEvent(self, event):
        if (event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return)
                and event.modifiers() == Qt.KeyboardModifier.NoModifier):
            self.exit_edit_mode()
            event.accept()
            return
        if (event.key() == Qt.Key.Key_Escape
                and event.modifiers() == Qt.KeyboardModifier.NoModifier):
            self.exit_edit_mode(commit=False)
            event.accept()
            return
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_B:
                self.bold = not self.bold
                self.apply_text_style()
                event.accept()
                return
            if event.key() == Qt.Key.Key_I:
                self.italic = not self.italic
                self.apply_text_style()
                event.accept()
                return
            if event.key() == Qt.Key.Key_U:
                self.underline = not self.underline
                self.apply_text_style()
                event.accept()
                return
        super().keyPressEvent(event)

    def copy_to_clipboard(self, clipboard):
        clipboard.setText(self.toPlainText())


@register_item
class BeeErrorItem(BeeItemMixin, QtWidgets.QGraphicsTextItem):
    """Class for displaying error messages when an item can't be loaded
    from a bee file.

    This item will be displayed instead of the original item. It won't
    save to bee files. The original item will be preserved in the bee
    file, unless this item gets deleted by the user, or a new bee file
    is saved.
    """

    TYPE = 'error'

    def __init__(self, text=None, **kwargs):
        super().__init__(text or "Text")
        self.original_save_id = None
        logger.debug(f'Initialized {self}')
        self.is_image = False
        self.init_selectable()
        self.is_editable = False
        self.setDefaultTextColor(QtGui.QColor(*COLORS['Scene:Text']))

    @classmethod
    def create_from_data(cls, **kwargs):
        data = kwargs.get('data', {})
        item = cls(**data)
        return item

    def __str__(self):
        txt = self.toPlainText()[:40]
        return (f'Error "{txt}"')

    def contains(self, point):
        return self.boundingRect().contains(point)

    def paint(self, painter, option, widget):
        painter.setPen(Qt.PenStyle.NoPen)
        color = QtGui.QColor(200, 0, 0)
        brush = QtGui.QBrush(color)
        painter.setBrush(brush)
        painter.drawRect(QtWidgets.QGraphicsTextItem.boundingRect(self))
        option.state = QtWidgets.QStyle.StateFlag.State_Enabled
        super().paint(painter, option, widget)
        self.paint_selectable(painter, option, widget)

    def update_from_data(self, **kwargs):
        self.original_save_id = kwargs.get('save_id', self.original_save_id)
        self.setPos(kwargs.get('x', self.pos().x()),
                    kwargs.get('y', self.pos().y()))
        self.setZValue(kwargs.get('z', self.zValue()))
        self.setScale(kwargs.get('scale', self.scale()))
        self.setRotation(kwargs.get('rotation', self.rotation()))

    def create_copy(self):
        item = BeeErrorItem(self.toPlainText())
        item.setPos(self.pos())
        item.setZValue(self.zValue())
        item.setScale(self.scale())
        item.setRotation(self.rotation())
        return item

    def flip(self, *args, **kwargs):
        """Returns the flip value (1 or -1)"""
        # Never display error messages flipped
        return 1

    def do_flip(self, *args, **kwargs):
        """Flips the item."""
        # Never flip error messages
        pass

    def copy_to_clipboard(self, clipboard):
        clipboard.setText(self.toPlainText())
