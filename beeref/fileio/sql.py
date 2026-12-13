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

"""BeeRef's native file format is using SQLite. Embedded files are
stored in an sqlar table so that they can be extracted using sqlite's
archive command line option.

For more info, see:

https://www.sqlite.org/appfileformat.html
https://www.sqlite.org/sqlar.html
"""

from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
import pathlib
import shutil
import sqlite3
import tempfile

from PyQt6 import QtCore, QtGui

from beeref import constants
from beeref.items import BeePixmapItem, BeeErrorItem
from . import asset_store
from .errors import BeeFileIOError, IMG_LOADING_ERROR_MSG
from .image import exif_rotated_image
from .schema import SCHEMA, USER_VERSION, MIGRATIONS, APPLICATION_ID


logger = logging.getLogger(__name__)


DEFAULT_PROJECT_EXT = '.trf'
PROJECT_EXTENSIONS = ('.trf', '.pref', '.bee')


def is_bee_file(path):
    """Check whether the file at the given path is a TagRef/BeeRef file (.trf, .pref, or .bee)."""

    return os.path.splitext(path)[1].lower() in PROJECT_EXTENSIONS


def handle_sqlite_errors(func):
    def wrapper(self, *args, **kwargs):
        try:
            func(self, *args, **kwargs)
        except Exception as e:
            logger.exception(f'Error while reading/writing {self.filename}')
            try:
                # Try to roll back transaction if there is any
                if (hasattr(self, '_connection')
                        and self._connection.in_transaction):
                    self.ex('ROLLBACK')
                    logger.debug('Transaction rolled back')
            except sqlite3.Error:
                pass
            self._close_connection()
            if self.worker:
                self.worker.finished.emit(self.filename, [str(e)])
            else:
                raise BeeFileIOError(msg=str(e), filename=self.filename) from e

    return wrapper


class SQLiteIO:

    def __init__(self, filename, scene, create_new=False, readonly=False,
                 worker=None, embedded_portable=False, pool_root=None):
        self.scene = scene
        self.create_new = create_new
        self.filename = filename
        self.readonly = readonly
        self.worker = worker
        self.embedded_portable = embedded_portable
        self.pool_root = pool_root
        self.retry = False

    def __del__(self):
        self._close_connection()

    def _close_connection(self):
        if hasattr(self, '_connection'):
            self._connection.close()
            delattr(self, '_connection')
        if hasattr(self, '_cursor'):
            delattr(self, '_cursor')
        if hasattr(self, '_tmpdir'):
            self._tmpdir.cleanup()
            delattr(self, '_tmpdir')

    def _establish_connection(self):
        if (self.create_new
                and not self.readonly
                and os.path.exists(self.filename)):
            os.remove(self.filename)

        if self.create_new:
            self.scene.clear_save_ids()

        uri = pathlib.Path(self.filename).resolve().as_uri()
        if self.readonly:
            uri = f'{uri}?mode=rw'
        self._connection = sqlite3.connect(uri, uri=True)
        self._cursor = self.connection.cursor()
        if not self.create_new:
            try:
                self._migrate()
            except Exception:
                # Updating a file failed; try creating it from scratch instead
                logger.exception('Error migrating bee file')
                self.create_new = True
                self._establish_connection()

    def _migrate(self):
        """Migrate database if necessary."""

        version = self.fetchone('PRAGMA user_version')[0]
        logger.debug(f'Found bee file version: {version}')
        if version >= USER_VERSION:
            logger.debug('Version ok; no migrations necessary')
            return

        if self.readonly:
            try:
                # See whether file is writable so we can migrate it directly
                self.ex('PRAGMA application_id=%s' % APPLICATION_ID)
            except sqlite3.Error:
                logger.debug('File not writable; use temporary copy instead')
                self._connection.close()
                self._tmpdir = tempfile.TemporaryDirectory(
                    prefix=constants.APPNAME)
                tmpname = os.path.join(self._tmpdir.name, 'mig.bee')
                shutil.copyfile(self.filename, tmpname)
                self._connection = sqlite3.connect(tmpname)
                self._cursor = self.connection.cursor()

        self.ex('BEGIN TRANSACTION')
        for i in range(version, USER_VERSION):
            logger.debug(f'Migrating from version {i} to {i + 1}...')
            for migration in MIGRATIONS[i + 1]:
                self.ex(migration)
        self.write_meta()
        self.connection.commit()
        logger.debug('Migration finished')

    @property
    def connection(self):
        if not hasattr(self, '_connection'):
            self._establish_connection()
        return self._connection

    @property
    def cursor(self):
        if not hasattr(self, '_cursor'):
            self._establish_connection()
        return self._cursor

    def ex(self, *args, **kwargs):
        return self.cursor.execute(*args, **kwargs)

    def exmany(self, *args, **kwargs):
        return self.cursor.executemany(*args, **kwargs)

    def fetchone(self, *args, **kwargs):
        self.ex(*args, **kwargs)
        return self.cursor.fetchone()

    def fetchall(self, *args, **kwargs):
        self.ex(*args, **kwargs)
        return self.cursor.fetchall()

    def write_meta(self):
        self.ex('PRAGMA application_id=%s' % APPLICATION_ID)
        self.ex('PRAGMA user_version=%s' % USER_VERSION)
        self.ex('PRAGMA foreign_keys=ON')

    def create_schema_on_new(self):
        if self.create_new:
            self.write_meta()
            for schema in SCHEMA:
                self.ex(schema)

    def _decode_pixmap_qimage(self, item_data, sqlar_blob):
        """Thread-safe QImage decoder supporting linked, pooled, and legacy embedded modes."""
        storage_mode = item_data.get('storage_mode')
        source_path = item_data.get('source_path') or item_data.get('filename')
        content_hash = item_data.get('content_hash')
        orig_size = item_data.get('orig_size')

        img = QtGui.QImage()
        missing_source = False

        if storage_mode == 'linked':
            if source_path and os.path.exists(source_path):
                img = exif_rotated_image(source_path)
            if img.isNull() and content_hash:
                img = asset_store.load_thumbnail_qimage(
                    content_hash, pool_root=self.pool_root)
                if not img.isNull():
                    missing_source = True
                    if orig_size and len(orig_size) == 2 and orig_size[0] > 0 and orig_size[1] > 0:
                        img = img.scaled(
                            int(orig_size[0]), int(orig_size[1]),
                            QtCore.Qt.AspectRatioMode.IgnoreAspectRatio,
                            QtCore.Qt.TransformationMode.SmoothTransformation,
                        )
        elif storage_mode == 'pooled':
            if content_hash:
                img = asset_store.load_pooled_qimage(
                    content_hash, pool_root=self.pool_root)
                if img.isNull():
                    img = asset_store.load_thumbnail_qimage(
                        content_hash, pool_root=self.pool_root)
                    missing_source = not img.isNull()

        if img.isNull() and sqlar_blob:
            img.loadFromData(sqlar_blob)

        return (img, missing_source)

    @handle_sqlite_errors
    def read(self):
        pixmap_rows = self.fetchall(
            'SELECT items.id, type, x, y, z, scale, rotation, flip, '
            'items.data, sqlar.data '
            'FROM items LEFT JOIN sqlar on sqlar.item_id = items.id '
            'WHERE items.type = "pixmap"')
        text_rows = self.fetchall(
            'SELECT items.id, type, x, y, z, scale, rotation, flip, '
            ' items.data, null as data '
            'FROM items '
            'WHERE items.type = "text"')
        total = len(pixmap_rows) + len(text_rows)
        if self.worker:
            self.worker.begin_processing.emit(total)

        # Decode all pixmaps in parallel across CPU cores (QImage is thread-safe)
        decoded_results = []
        if pixmap_rows:
            parsed_meta = [json.loads(r[8]) if r[8] else {} for r in pixmap_rows]
            workers = min(8, max(2, os.cpu_count() or 4))

            def _decode_one(idx_row_meta):
                r, meta = idx_row_meta
                return self._decode_pixmap_qimage(meta, r[9])

            with ThreadPoolExecutor(max_workers=workers) as pool:
                decoded_results = list(pool.map(
                    _decode_one, zip(pixmap_rows, parsed_meta)))

            for i, (row, item_json, (qimg, missing_source)) in enumerate(
                zip(pixmap_rows, parsed_meta, decoded_results)
            ):
                data = {
                    'save_id': row[0],
                    'type': row[1],
                    'x': row[2],
                    'y': row[3],
                    'z': row[4],
                    'scale': row[5],
                    'rotation': row[6],
                    'flip': row[7],
                    'data': item_json,
                }
                if qimg.isNull():
                    fname = item_json.get('source_path') or item_json.get('filename')
                    data['data']['text'] = (
                        f'Image could not be loaded: {fname}\n'
                        + IMG_LOADING_ERROR_MSG)
                    data['type'] = BeeErrorItem.TYPE
                else:
                    data['qimage'] = qimg
                    data['is_missing_source'] = missing_source

                self.scene.add_item_later(data)

                if self.worker:
                    if (i + 1) % 32 == 0 or i + 1 == len(pixmap_rows):
                        self.worker.progress.emit(i + 1)
                    if self.worker.canceled:
                        self.worker.finished.emit('', [])
                        return

        base_idx = len(pixmap_rows)
        for j, row in enumerate(text_rows):
            item_json = json.loads(row[8]) if row[8] else {}
            data = {
                'save_id': row[0],
                'type': row[1],
                'x': row[2],
                'y': row[3],
                'z': row[4],
                'scale': row[5],
                'rotation': row[6],
                'flip': row[7],
                'data': item_json,
            }
            self.scene.add_item_later(data)
            if self.worker and ((j + 1) % 32 == 0 or j + 1 == len(text_rows)):
                self.worker.progress.emit(base_idx + j + 1)

        if self.worker:
            self.worker.finished.emit(self.filename, [])

    @handle_sqlite_errors
    def write(self):
        if self.readonly:
            raise sqlite3.OperationalError(
                'Attempt to write to a readonly database')
        try:
            self.create_schema_on_new()
            self.write_data()
        except Exception:
            if self.retry:
                # Trying to recover failed
                raise
            else:
                self.retry = True
                # Try creating file from scratch and save again
                logger.exception(
                    f'Updating to existing file {self.filename} failed')
                self.create_new = True
                self._close_connection()
                self.write()

    def write_data(self):
        to_delete = {row[0] for row in self.fetchall('SELECT id from ITEMS')}
        # We don't want to touch existing items that are displayed as errors:
        keep = {item.original_save_id
                for item in self.scene.items_by_type(BeeErrorItem.TYPE)}
        logger.debug(f'Not saving error items: {keep}')
        to_delete = to_delete - keep

        to_save = list(self.scene.items_for_save())
        if self.worker:
            self.worker.begin_processing.emit(len(to_save))

        # Pre-process new pixmap items in parallel (hashing + WebP pool/thumbnail encoding)
        new_pixmaps = [
            item for item in to_save
            if not item.save_id and hasattr(item, 'pixmap_to_bytes')
        ]
        prepared_blobs = {}
        if new_pixmaps:
            qimages = [(item, item.pixmap().toImage()) for item in new_pixmaps]
            workers = min(8, max(2, os.cpu_count() or 4))

            def _prep_one(pair):
                item, qimg = pair
                return (item, self._prepare_pixmap_storage(item, qimg=qimg))

            with ThreadPoolExecutor(max_workers=workers) as pool:
                for item, res in pool.map(_prep_one, qimages):
                    prepared_blobs[id(item)] = res

        # Batch all SQLite writes in a single transaction (1 fsync instead of N fsyncs!)
        for i, item in enumerate(to_save):
            logger.debug(f'Saving {item} with id {item.save_id}')
            if item.save_id:
                self.update_item(item, commit=False)
                to_delete.discard(item.save_id)
            else:
                blob_info = prepared_blobs.get(id(item), (None, None))
                self.insert_item(item, commit=False, precomputed_blob=blob_info)
            if self.worker:
                if (i + 1) % 32 == 0 or i + 1 == len(to_save):
                    self.worker.progress.emit(i + 1)
                if self.worker.canceled:
                    break

        if to_delete:
            self.delete_items(to_delete, commit=False)
        self.connection.commit()
        if to_delete:
            self.ex('VACUUM')
            self.connection.commit()
        if self.worker:
            self.worker.finished.emit(self.filename, [])

    def delete_items(self, to_delete, commit=True):
        to_delete = [(pk,) for pk in to_delete]
        self.exmany('DELETE FROM items WHERE id=?', to_delete)
        self.exmany('DELETE FROM sqlar WHERE item_id=?', to_delete)
        if commit:
            self.connection.commit()

    def _prepare_pixmap_storage(self, item, qimg=None):
        """Prepare space-saving metadata (linked path or deduplicated WebP pool).

        Returns (blob_bytes, imgformat) if the image should be embedded into
        sqlar, or (None, None) when stored externally to keep .pref tiny.
        """
        if qimg is None:
            qimg = item.pixmap().toImage()

        if self.embedded_portable:
            item.storage_mode = 'embedded'
            webp_data = asset_store.qimage_to_webp_bytes(
                qimg, quality=asset_store.PORTABLE_QUALITY)
            return (webp_data, 'webp')

        settings = getattr(self.scene, 'settings', None)
        pref_mode = (
            settings.valueOrDefault('Storage/mode')
            if settings is not None else 'linked'
        )

        if pref_mode == 'embedded':
            item.storage_mode = 'embedded'
            return item.pixmap_to_bytes()

        # Default space-saving mode:
        # 1) Local disk file -> store path reference + deduplicated WebP thumbnail
        source_path = item.source_path
        if not source_path and item.filename and os.path.exists(item.filename):
            source_path = os.path.abspath(item.filename)
            item.source_path = source_path

        if source_path and os.path.exists(source_path):
            if not item.content_hash:
                item.content_hash = asset_store.hash_file_sha256(source_path)
            asset_store.ensure_thumbnail(
                qimg,
                item.content_hash,
                pool_root=self.pool_root,
            )
            item.storage_mode = 'linked'
            return (None, None)

        # 2) Clipboard / non-local image -> compress once into global WebP pool
        if item.storage_mode != 'pooled' or not item.content_hash:
            item.content_hash = asset_store.store_pooled_image(
                qimg,
                pool_root=self.pool_root,
            )
            item.storage_mode = 'pooled'
        return (None, None)

    def insert_item(self, item, commit=True, precomputed_blob=None):
        if precomputed_blob is not None:
            blob_data, imgformat = precomputed_blob
        elif hasattr(item, 'pixmap_to_bytes'):
            blob_data, imgformat = self._prepare_pixmap_storage(item)
        else:
            blob_data, imgformat = (None, None)

        self.ex(
            'INSERT INTO items (type, x, y, z, scale, rotation, flip, '
            'data) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (item.TYPE, item.pos().x(), item.pos().y(), item.zValue(),
             item.scale(), item.rotation(), item.flip(),
             json.dumps(item.get_extra_save_data())))
        item.save_id = self.cursor.lastrowid

        if blob_data is not None:
            name = item.get_filename_for_export(imgformat)
            self.ex(
                'INSERT INTO sqlar (item_id, name, mode, sz, data) '
                'VALUES (?, ?, ?, ?, ?)',
                (item.save_id, name, 0o644, len(blob_data), blob_data))
        if commit:
            self.connection.commit()

    def update_item(self, item, commit=True):
        """Update item data.

        We only update the item data, not the pixmap data, as pixmap
        data never changes and is also time-consuming to save.
        """
        self.ex(
            'UPDATE items SET x=?, y=?, z=?, scale=?, rotation=?, flip=?, '
            'data=? '
            'WHERE id=?',
            (item.pos().x(), item.pos().y(), item.zValue(), item.scale(),
             item.rotation(), item.flip(),
             json.dumps(item.get_extra_save_data()),
             item.save_id))
        if commit:
            self.connection.commit()
