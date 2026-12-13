#!/usr/bin/env python3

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

from importlib.resources import files as rsc_files
import logging

from PyQt6 import QtCore, QtGui, QtWidgets


logger = logging.getLogger(__name__)


class BeeAssets:
    _instance = None
    PATH = rsc_files('beeref.assets')
    CURSOR_LOGICAL_SIZE = 22  # Match standard Windows cursor logical size across all DPIs

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super().__new__(cls, *args, **kwargs)
            cls._instance.on_new()
        return cls._instance

    def on_new(self):
        logger.debug(f'Assets path: {self.PATH}')

        self.logo = QtGui.QIcon(str(self.PATH.joinpath('logo.png')))
        assert self.logo.isNull() is False
        self._cursor_cache = {}
        self._images = {}
        for fn in ('cursor_rotate.png', 'cursor_flip_h.png', 'cursor_flip_v.png'):
            img = QtGui.QImage(str(self.PATH.joinpath(fn)))
            assert img.isNull() is False
            self._images[fn] = img

    def _current_dpr(self) -> float:
        """Return devicePixelRatio of the screen currently under the mouse cursor."""
        app = QtWidgets.QApplication.instance()
        if app is None:
            return 1.0
        screen = QtGui.QGuiApplication.screenAt(QtGui.QCursor.pos())
        if screen is None:
            screen = app.primaryScreen()
        return float(screen.devicePixelRatio()) if screen is not None else 1.0

    def cursor_from_image(self, filename, hotspot):
        dpr = round(self._current_dpr(), 2)
        cache_key = (filename, dpr)
        cached = self._cursor_cache.get(cache_key)
        if cached is not None:
            return cached

        img = self._images.get(filename)
        if img is None:
            img = QtGui.QImage(str(self.PATH.joinpath(filename)))
            assert img.isNull() is False
            self._images[filename] = img

        phys_size = max(16, int(round(self.CURSOR_LOGICAL_SIZE * dpr)))
        scaled_img = img.scaled(
            phys_size, phys_size,
            QtCore.Qt.AspectRatioMode.KeepAspectRatio,
            QtCore.Qt.TransformationMode.SmoothTransformation,
        )
        pixmap = QtGui.QPixmap.fromImage(scaled_img)
        pixmap.setDevicePixelRatio(dpr)
        hot = int(round(self.CURSOR_LOGICAL_SIZE / 2))
        cursor = QtGui.QCursor(pixmap, hot, hot)
        self._cursor_cache[cache_key] = cursor
        return cursor

    @property
    def cursor_rotate(self):
        return self.cursor_from_image('cursor_rotate.png', (11, 11))

    @property
    def cursor_flip_h(self):
        return self.cursor_from_image('cursor_flip_h.png', (11, 11))

    @property
    def cursor_flip_v(self):
        return self.cursor_from_image('cursor_flip_v.png', (11, 11))
