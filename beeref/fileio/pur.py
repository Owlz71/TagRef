# This file is part of PureTagRef (based on BeeRef).
# Licensed under GPLv3.

"""PureRef (.pur) read-only importer.

Supports:
1. PureRef 2.x (.pur): Native rotated SQLite container! Losslessly restores
   all embedded full-resolution images, exact canvas positions/scales/rotations/
   flips/z-order/opacity, and text Notes (automatically becoming searchable Tags).
2. PureRef 1.x (.pur): Fallback binary image stream extractor (PNG / JPEG / WebP).
"""

import hashlib
import logging
import math
import os
import sqlite3
import struct
import tempfile
import zlib

from PyQt6 import QtCore, QtGui

from beeref.items import BeePixmapItem, BeeTextItem


logger = logging.getLogger(__name__)

SQLITE_MAGIC = b'SQLite format 3\x00'
PNG_SIG = b'\x89PNG\r\n\x1a\n'
JPEG_SOI = b'\xff\xd8\xff'
WEBP_RIFF = b'RIFF'


def is_pur_file(path: str) -> bool:
    return os.path.splitext(path)[1].lower() == '.pur'


def _decode_qtransform(val) -> QtGui.QTransform:
    """Decode PureRef 2.x serialized QVariant(QTransform) into QtGui.QTransform."""
    if not val:
        return QtGui.QTransform()
    raw = val.encode('latin1') if isinstance(val, str) else bytes(val)
    if len(raw) >= 77 and raw[:5] == b'\x00\x00\x00P\x00':
        m11, m12, m13, m21, m22, m23, m31, m32, m33 = struct.unpack('>9d', raw[5:77])
        return QtGui.QTransform(m11, m12, m13, m21, m22, m23, m31, m32, m33)
    return QtGui.QTransform()


def _decompose_transform(xf: QtGui.QTransform):
    """Decompose 2D affine QTransform into (x, y, scale, rotation_deg, flip)."""
    det = xf.m11() * xf.m22() - xf.m12() * xf.m21()
    flip = -1 if det < 0 else 1

    # Column/row lengths for scale (Qt row-vector convention: [x y 1] * M)
    sx = math.hypot(xf.m11(), xf.m12())
    sy = math.hypot(xf.m21(), xf.m22())
    scale = (sx + sy) / 2.0 if (sx > 1e-6 and sy > 1e-6) else 1.0

    # Rotation angle in degrees
    if flip == -1:
        rot_rad = math.atan2(-xf.m12(), -xf.m11())
    else:
        rot_rad = math.atan2(xf.m12(), xf.m11())
    rotation = math.degrees(rot_rad) % 360.0

    return (xf.dx(), xf.dy(), scale, rotation, flip)


def _html_to_plain_text(html: str) -> str:
    if not html:
        return ''
    doc = QtGui.QTextDocument()
    doc.setHtml(html)
    return doc.toPlainText().strip()


def _load_pur_v2_sqlite(raw: bytes, sqlite_idx: int, filename: str, scene, worker=None):
    """Losslessly import a PureRef 2.x rotated-SQLite .pur file."""
    tail_len = len(raw) - sqlite_idx
    if tail_len <= 0 or tail_len >= sqlite_idx:
        return False

    tmp_path = None
    try:
        # Un-rotate the SQLite database: header is stored at [sqlite_idx:], rest at [tail_len:sqlite_idx]
        with tempfile.NamedTemporaryFile(delete=False, suffix='.sqlite') as tf:
            tmp_path = tf.name
            tf.write(raw[sqlite_idx:])
            tf.write(raw[tail_len:sqlite_idx])

        con = sqlite3.connect(tmp_path)
        cur = con.cursor()

        # Load item hierarchy & transforms
        items_meta = {}
        for row in cur.execute(
            'SELECT id, parent, name, transform, z, opacity FROM items'
        ):
            item_id, parent_id, name, xf_raw, z, opacity = row
            items_meta[item_id] = {
                'parent': parent_id,
                'name': name or '',
                'transform': _decode_qtransform(xf_raw),
                'z': float(z) if z is not None else 0.0,
                'opacity': float(opacity) if opacity is not None else 1.0,
            }

        def world_transform(item_id):
            xf = QtGui.QTransform()
            seen = set()
            cur_id = item_id
            while cur_id in items_meta and cur_id not in seen:
                seen.add(cur_id)
                meta = items_meta[cur_id]
                xf = xf * meta['transform']
                parent = meta['parent']
                if parent is None or parent < 0:
                    break
                cur_id = parent
            return xf

        # Load image blobs into memory map (shared if referenced multiple times)
        image_rows = {}
        for row in cur.execute(
            'SELECT id, source, format, data, width, height FROM images'
        ):
            img_id, source, fmt, blob, w, h = row
            image_rows[img_id] = (source, fmt, blob, w, h)

        img_items = cur.execute(
            'SELECT id, image, image_transform FROM items_images'
        ).fetchall()

        note_items = []
        try:
            note_items = cur.execute(
                'SELECT id, text_color, background_color, text FROM items_notes'
            ).fetchall()
        except sqlite3.OperationalError:
            pass

        total = len(img_items) + len(note_items)
        if total == 0:
            con.close()
            return False

        if worker:
            worker.begin_processing.emit(total)

        progress_idx = 0
        # Normalize z values to BeeRef's small z-step scale
        z_values = [m['z'] for m in items_meta.values()]
        min_z = min(z_values) if z_values else 0.0

        # 1. Import all images with exact transforms
        qimg_cache = {}
        for item_id, img_id, img_xf_raw in img_items:
            if img_id not in image_rows or item_id not in items_meta:
                continue
            source, fmt, blob, w, h = image_rows[img_id]
            if img_id not in qimg_cache:
                qimg = QtGui.QImage()
                if blob:
                    qimg.loadFromData(bytes(blob))
                qimg_cache[img_id] = qimg
            qimg = qimg_cache[img_id]
            if qimg.isNull():
                continue

            meta = items_meta[item_id]
            img_xf = _decode_qtransform(img_xf_raw)
            full_xf = img_xf * world_transform(item_id)
            x, y, scale, rotation, flip = _decompose_transform(full_xf)

            # Prefer existing local path if still valid on disk, else pooled WebP on save
            display_name = meta['name'] or source or f'pur_img_{item_id}.png'
            item = BeePixmapItem(qimg, filename=display_name)
            if source and os.path.exists(source):
                item.source_path = os.path.abspath(source)
            else:
                item.source_path = None
            item.content_hash = None

            data = {
                'type': 'pixmap',
                'item': item,
                'x': x,
                'y': y,
                'z': (meta['z'] - min_z) * 0.001,
                'scale': scale,
                'rotation': rotation,
                'flip': flip,
                'data': {
                    'opacity': max(0.05, min(1.0, meta['opacity'])),
                },
            }
            scene.add_item_later(data)

            progress_idx += 1
            if worker:
                worker.progress.emit(progress_idx)
                if worker.canceled:
                    con.close()
                    worker.finished.emit('', [])
                    return True
                if progress_idx % 8 == 0:
                    worker.msleep(2)

        # 2. Import all PureRef text Notes as searchable PureTagRef text items
        for item_id, text_color, bg_color, html_text in note_items:
            if item_id not in items_meta:
                continue
            plain = _html_to_plain_text(html_text)
            if not plain:
                continue
            meta = items_meta[item_id]
            full_xf = world_transform(item_id)
            x, y, scale, rotation, flip = _decompose_transform(full_xf)

            color_str = text_color if (text_color and text_color.startswith('#')) else '#EBEBEB'
            bg_str = '#2A2A2A'
            if bg_color and bg_color.startswith('#'):
                # PureRef stores ARGB hex like #ff2a2a2a -> normalize to opaque #2a2a2a
                bg_str = f'#{bg_color[-6:]}' if len(bg_color) >= 7 else bg_color
            data = {
                'type': 'text',
                'x': x,
                'y': y,
                'z': (meta['z'] - min_z) * 0.001 + 1.0,
                'scale': scale,
                'rotation': rotation,
                'flip': 1,
                'data': {
                    'text': plain,
                    'is_tag': True,
                    'text_color': color_str,
                    'bg_color': bg_str,
                },
            }
            scene.add_item_later(data)

            progress_idx += 1
            if worker:
                worker.progress.emit(progress_idx)

        con.close()
        if worker:
            worker.finished.emit(filename, [])
        return True
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


# ---- Legacy PureRef 1.x fallback scanner ----

def _extract_png_at(buf: bytes, start: int):
    pos = start + 8
    n = len(buf)
    while pos + 12 <= n:
        length = struct.unpack('>I', buf[pos:pos + 4])[0]
        ctype = buf[pos + 4:pos + 8]
        next_pos = pos + 12 + length
        if next_pos > n:
            return None, start + 8
        if ctype == b'IEND':
            return buf[start:next_pos], next_pos
        if not all(65 <= b <= 90 or 97 <= b <= 122 for b in ctype):
            return None, start + 8
        pos = next_pos
    return None, start + 8


def _extract_webp_at(buf: bytes, start: int):
    if start + 12 > len(buf) or buf[start + 8:start + 12] != b'WEBP':
        return None, start + 4
    riff_size = struct.unpack('<I', buf[start + 4:start + 8])[0]
    end = start + 8 + riff_size
    if riff_size < 12 or end > len(buf):
        return None, start + 4
    return buf[start:end], end


def _extract_jpeg_at(buf: bytes, start: int):
    pos = start + 2
    n = len(buf)
    while pos + 2 <= n:
        if buf[pos] != 0xFF:
            return None, start + 3
        while pos < n and buf[pos] == 0xFF:
            pos += 1
        if pos >= n:
            return None, start + 3
        marker = buf[pos]
        pos += 1
        if marker == 0xD9:
            return buf[start:pos], pos
        if marker in (0x01, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8):
            continue
        if marker == 0xDA:
            if pos + 2 > n:
                return None, start + 3
            seg_len = struct.unpack('>H', buf[pos:pos + 2])[0]
            pos += seg_len
            while pos < n - 1:
                idx = buf.find(b'\xff', pos)
                if idx < 0 or idx + 1 >= n:
                    return None, start + 3
                nxt = buf[idx + 1]
                if nxt == 0x00 or (0xD0 <= nxt <= 0xD7) or nxt == 0xFF:
                    pos = idx + 2
                    continue
                if nxt == 0xD9:
                    return buf[start:idx + 2], idx + 2
                pos = idx
                break
            else:
                return None, start + 3
        else:
            if pos + 2 > n:
                return None, start + 3
            seg_len = struct.unpack('>H', buf[pos:pos + 2])[0]
            if seg_len < 2 or pos + seg_len > n:
                return None, start + 3
            pos += seg_len
    return None, start + 3


def _try_append_image(blob: bytes, seen_hashes: set, out_images: list):
    digest = hashlib.sha256(blob).hexdigest()
    if digest in seen_hashes:
        return
    qimg = QtGui.QImage()
    if not qimg.loadFromData(blob):
        return
    if qimg.width() < 16 or qimg.height() < 16:
        return
    seen_hashes.add(digest)
    out_images.append((qimg, digest))


def _scan_images_in_buffer(buf: bytes, seen_hashes: set, out_images: list):
    for sig, extractor in (
        (PNG_SIG, _extract_png_at),
        (WEBP_RIFF, _extract_webp_at),
        (JPEG_SOI, _extract_jpeg_at),
    ):
        pos = 0
        while True:
            idx = buf.find(sig, pos)
            if idx < 0:
                break
            blob, pos = extractor(buf, idx)
            if blob:
                _try_append_image(blob, seen_hashes, out_images)


def extract_images_from_pur(filename: str):
    """Extract embedded images from a PureRef .pur file (v2 SQLite or v1 raw)."""
    with open(filename, 'rb') as f:
        raw = f.read()

    # PureRef 2.x SQLite container
    sqlite_idx = raw.find(SQLITE_MAGIC)
    if sqlite_idx > 0:
        tail_len = len(raw) - sqlite_idx
        if 0 < tail_len < sqlite_idx:
            tmp_path = None
            try:
                with tempfile.NamedTemporaryFile(delete=False, suffix='.sqlite') as tf:
                    tmp_path = tf.name
                    tf.write(raw[sqlite_idx:])
                    tf.write(raw[tail_len:sqlite_idx])
                con = sqlite3.connect(tmp_path)
                out = []
                for (blob,) in con.execute('SELECT data FROM images'):
                    if blob:
                        qimg = QtGui.QImage()
                        if qimg.loadFromData(bytes(blob)):
                            out.append((qimg, hashlib.sha256(bytes(blob)).hexdigest()))
                con.close()
                if out:
                    return out
            except Exception:
                logger.exception('PureRef 2.x SQLite read failed, falling back to scanner')
            finally:
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass

    # PureRef 1.x raw/zlib scanner
    seen_hashes = set()
    images = []
    _scan_images_in_buffer(raw, seen_hashes, images)
    if not images:
        for header in (b'\x78\x9c', b'\x78\xda', b'\x78\x01'):
            pos = 0
            while True:
                idx = raw.find(header, pos)
                if idx < 0:
                    break
                try:
                    decomp = zlib.decompress(raw[idx:])
                    if len(decomp) >= 64:
                        _scan_images_in_buffer(decomp, seen_hashes, images)
                except zlib.error:
                    pass
                pos = idx + 2
    return images


def load_pur(filename: str, scene, worker=None):
    """Import PureRef .pur file (2.x full fidelity + 1.x fallback)."""
    logger.info(f'Importing PureRef file {filename}...')
    try:
        with open(filename, 'rb') as f:
            raw = f.read()

        # 1. Try native PureRef 2.x SQLite lossless import (exact layout + notes!)
        sqlite_idx = raw.find(SQLITE_MAGIC)
        if sqlite_idx > 0:
            if _load_pur_v2_sqlite(raw, sqlite_idx, filename, scene, worker=worker):
                return

        # 2. Fallback to PureRef 1.x scanner
        extracted = extract_images_from_pur(filename)
    except Exception as e:
        logger.exception(f'Error reading PureRef file {filename}')
        if worker:
            worker.finished.emit(filename, [str(e)])
        return

    if not extracted:
        msg = '未在该 .pur 文件中解析到可用图片'
        if worker:
            worker.finished.emit(filename, [msg])
        return

    if worker:
        worker.begin_processing.emit(len(extracted))

    cols = max(1, math.ceil(math.sqrt(len(extracted))))
    gap = 36.0
    cur_x = 0.0
    cur_y = 0.0
    row_max_h = 0.0
    base_name = os.path.splitext(os.path.basename(filename))[0]

    for i, (qimg, digest) in enumerate(extracted):
        item = BeePixmapItem(qimg, filename=f'{base_name}_{i + 1:03d}.png')
        item.source_path = None
        item.content_hash = None
        w, h = qimg.width(), qimg.height()
        scene.add_item_later({
            'type': 'pixmap',
            'item': item,
            'x': cur_x,
            'y': cur_y,
            'z': i * 0.001,
            'scale': 1.0,
            'rotation': 0.0,
            'flip': 1,
            'data': {},
        })
        cur_x += w + gap
        row_max_h = max(row_max_h, h)
        if (i + 1) % cols == 0:
            cur_x = 0.0
            cur_y += row_max_h + gap
            row_max_h = 0.0
        if worker:
            worker.progress.emit(i)
            if worker.canceled:
                worker.finished.emit('', [])
                return
            worker.msleep(3)

    if worker:
        worker.finished.emit(filename, [])
