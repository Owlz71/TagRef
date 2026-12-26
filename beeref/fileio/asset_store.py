# This file is part of PureTagRef (based on BeeRef).
# Licensed under GPLv3.

"""Space-saving global content-addressed (SHA-256) WebP asset & thumbnail pool.

- Local disk images are referenced by path in .bee files (zero image duplication
  inside the project file) and get a tiny deduplicated WebP thumbnail fallback.
- Clipboard / pasted images (no local file) are compressed to WebP and stored
  once in the global deduplicated blob pool, shared across all reference boards.
"""

import datetime
import hashlib
import io
import logging
import os
import re
import sys
import threading

from PIL import Image
from PyQt6 import QtCore, QtGui

from beeref import constants


logger = logging.getLogger(__name__)

THUMB_MAX_DIM = 512
THUMB_QUALITY = 75
BLOB_QUALITY = 85
PORTABLE_QUALITY = 84


def get_app_root() -> str:
    """Return the application directory (next to exe when frozen, else project root)."""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    # beeref/fileio/asset_store.py -> project root is 2 levels up from beeref/
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def get_pool_root(custom_root=None) -> str:
    """Return (and create if needed) the deduplicated asset pool under the app directory."""
    if custom_root:
        root = custom_root
    else:
        root = os.path.join(get_app_root(), 'asset_pool')
    os.makedirs(os.path.join(root, 'thumbs'), exist_ok=True)
    os.makedirs(os.path.join(root, 'blobs'), exist_ok=True)
    return root


def _sharded_path(root: str, category: str, content_hash: str, ext: str = 'webp') -> str:
    shard = content_hash[:2] if len(content_hash) >= 2 else '00'
    folder = os.path.join(root, category, shard)
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f'{content_hash}.{ext}')


def hash_bytes_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            chunk = f.read(1024 * 256)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _qimage_to_pil(qimg: QtGui.QImage) -> Image.Image:
    """Convert QImage to a Pillow Image (preserving alpha when present)."""
    if qimg.hasAlphaChannel():
        converted = qimg.convertToFormat(QtGui.QImage.Format.Format_RGBA8888)
        mode = 'RGBA'
    else:
        converted = qimg.convertToFormat(QtGui.QImage.Format.Format_RGB888)
        mode = 'RGB'

    w = converted.width()
    h = converted.height()
    bpl = converted.bytesPerLine()
    ptr = converted.bits()
    ptr.setsize(h * bpl)
    raw = bytes(ptr)
    return Image.frombuffer(mode, (w, h), raw, 'raw', mode, bpl, 1).copy()


QUALITY_PRESET_MAP = {
    'ultra': (90, False),     # 超清 (WebP Q90)
    'high': (82, False),      # 高清均衡 (WebP Q82)
    'compact': (70, False),   # 极致省空间 (WebP Q70)
    'lossless': (100, True),  # 无损 WebP
}


def qimage_to_webp_bytes(
    qimg: QtGui.QImage,
    quality: int = BLOB_QUALITY,
    max_dim: int = None,
    lossless: bool = False,
    high_quality_resize: bool = False,
) -> bytes:
    """Encode QImage as WebP bytes with optional Lanczos downscaling & lossless mode."""
    if qimg.isNull():
        return b''
    pil_img = _qimage_to_pil(qimg)
    if max_dim and max_dim > 0 and max(pil_img.width, pil_img.height) > max_dim:
        resample = Image.Resampling.LANCZOS if high_quality_resize else Image.Resampling.BILINEAR
        pil_img.thumbnail((max_dim, max_dim), resample)
    buf = io.BytesIO()
    if lossless:
        pil_img.save(buf, format='WEBP', lossless=True, quality=75, method=1)
    else:
        pil_img.save(buf, format='WEBP', quality=quality, method=1)
    return buf.getvalue()


def _atomic_write_once(target_path: str, data: bytes):
    """Thread-safe atomic write that skips if target_path already exists."""
    if os.path.exists(target_path):
        return
    tmp = f'{target_path}.{threading.get_ident()}.tmp'
    try:
        with open(tmp, 'wb') as f:
            f.write(data)
        try:
            os.replace(tmp, target_path)
        except OSError:
            # Another thread finished writing the identical content-addressed file first
            if not os.path.exists(target_path):
                raise
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def ensure_thumbnail(
    qimg: QtGui.QImage,
    content_hash: str,
    pool_root: str = None,
) -> str:
    """Create a deduplicated WebP thumbnail if not already cached."""
    root = get_pool_root(pool_root)
    thumb_path = _sharded_path(root, 'thumbs', content_hash, 'webp')
    if not os.path.exists(thumb_path) and not qimg.isNull():
        data = qimage_to_webp_bytes(qimg, quality=THUMB_QUALITY, max_dim=THUMB_MAX_DIM)
        if data:
            _atomic_write_once(thumb_path, data)
    return thumb_path


def _fit_within_max_bytes(
    qimg: QtGui.QImage,
    data: bytes,
    max_bytes: int,
    start_quality: int,
    start_max_dim: int,
) -> bytes:
    """Adaptively tune quality (then Lanczos scale if still needed) so output <= max_bytes."""
    if max_bytes <= 0 or len(data) <= max_bytes:
        return data

    # Step 1: gently step down WebP quality while keeping resolution sharp
    cur_q = min(start_quality, 88)
    for q in (84, 76, 68, 60):
        if q >= cur_q:
            continue
        candidate = qimage_to_webp_bytes(
            qimg, quality=q, max_dim=start_max_dim or None,
            lossless=False, high_quality_resize=True)
        data = candidate
        if len(data) <= max_bytes:
            return data

    # Step 2: if still over limit (very dense/huge image), downscale gradually with Lanczos
    cur_dim = start_max_dim if (start_max_dim and start_max_dim > 0) else max(qimg.width(), qimg.height())
    for _ in range(5):
        cur_dim = max(320, int(cur_dim * 0.82))
        candidate = qimage_to_webp_bytes(
            qimg, quality=68, max_dim=cur_dim,
            lossless=False, high_quality_resize=True)
        data = candidate
        if len(data) <= max_bytes:
            return data
    return data


def store_pooled_image(qimg: QtGui.QImage, pool_root: str = None) -> str:
    """Compress a pasted/imported image according to user Import rules and deduplicate it."""
    from beeref.config import BeeSettings
    settings = BeeSettings()
    max_dim = int(settings.valueOrDefault('Import/max_dimension'))
    threshold_kb = int(settings.valueOrDefault('Import/size_threshold_kb'))
    max_output_mb = float(settings.valueOrDefault('Import/max_output_mb'))
    preset = settings.valueOrDefault('Import/quality_preset')
    target_q, target_lossless = QUALITY_PRESET_MAP.get(preset, (90, False))

    w, h = qimg.width(), qimg.height()
    exceeds_dim = (max_dim > 0 and max(w, h) > max_dim)

    # First encode: if under size threshold and under max_dim, preserve near-lossless Q94;
    # otherwise apply user's chosen compression preset & Lanczos max_dim cap.
    if threshold_kb > 0 and not exceeds_dim:
        high_data = qimage_to_webp_bytes(qimg, quality=94, max_dim=None, lossless=False)
        if len(high_data) <= threshold_kb * 1024:
            data = high_data
        else:
            data = qimage_to_webp_bytes(
                qimg, quality=target_q, max_dim=max_dim or None,
                lossless=target_lossless, high_quality_resize=True)
    else:
        data = qimage_to_webp_bytes(
            qimg, quality=target_q, max_dim=max_dim or None,
            lossless=target_lossless, high_quality_resize=True)

    # Enforce user's maximum output size cap (in MB) if configured (> 0)
    if max_output_mb > 0:
        max_bytes = int(max_output_mb * 1024 * 1024)
        if len(data) > max_bytes:
            data = _fit_within_max_bytes(qimg, data, max_bytes, target_q, max_dim)

    content_hash = hash_bytes_sha256(data)
    root = get_pool_root(pool_root)
    blob_path = _sharded_path(root, 'blobs', content_hash, 'webp')
    if not os.path.exists(blob_path):
        _atomic_write_once(blob_path, data)
    ensure_thumbnail(qimg, content_hash, pool_root=root)
    return content_hash


def _candidate_pool_roots(pool_root: str = None):
    """Yield primary pool root first, then sibling dev/dist asset_pool fallbacks."""
    primary = get_pool_root(pool_root)
    yield primary
    if pool_root:
        return
    app_root = get_app_root()
    candidates = [
        os.path.join(app_root, 'dist', 'TagRef', 'asset_pool'),
        os.path.normpath(os.path.join(app_root, '..', '..', 'asset_pool')),
    ]
    seen = {os.path.normcase(os.path.abspath(primary))}
    for cand in candidates:
        norm = os.path.normcase(os.path.abspath(cand))
        if norm not in seen and os.path.isdir(cand):
            seen.add(norm)
            yield cand


def load_pooled_qimage(content_hash: str, pool_root: str = None) -> QtGui.QImage:
    if not content_hash:
        return QtGui.QImage()
    for root in _candidate_pool_roots(pool_root):
        shard = content_hash[:2] if len(content_hash) >= 2 else '00'
        blob_path = os.path.join(root, 'blobs', shard, f'{content_hash}.webp')
        if os.path.exists(blob_path):
            return QtGui.QImage(blob_path)
    return QtGui.QImage()


def load_thumbnail_qimage(content_hash: str, pool_root: str = None) -> QtGui.QImage:
    if not content_hash:
        return QtGui.QImage()
    for root in _candidate_pool_roots(pool_root):
        shard = content_hash[:2] if len(content_hash) >= 2 else '00'
        thumb_path = os.path.join(root, 'thumbs', shard, f'{content_hash}.webp')
        if os.path.exists(thumb_path):
            return QtGui.QImage(thumb_path)
    return QtGui.QImage()


_ILLEGAL_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def get_clipboard_export_dir(pool_root: str = None) -> str:
    """Return staging directory for lossless PNG files copied to OS clipboard."""
    root = get_pool_root(pool_root)
    export_dir = os.path.join(root, '_clipboard_export')
    os.makedirs(export_dir, exist_ok=True)
    return export_dir


def _sanitize_png_stem(raw_filename: str) -> str:
    if not raw_filename:
        return ''
    # Handle URLs or paths cleanly
    base = os.path.basename(str(raw_filename).split('?')[0].split('#')[0])
    stem = os.path.splitext(base)[0]
    stem = _ILLEGAL_WIN_CHARS.sub('_', stem).strip(' .')
    return stem[:80]


def export_images_for_clipboard(items, pool_root: str = None):
    """Export selected BeePixmapItems as lossless full-resolution RGBA PNGs.

    Returns a list of (file_path, qimage, png_qbytearray) tuples so callers can
    populate QMimeData with file URLs (for Windows Explorer Ctrl+V paste),
    lossless image/png bytes (preserving alpha), and QImage data simultaneously.
    """
    export_dir = get_clipboard_export_dir(pool_root=pool_root)

    # Clear previous clipboard staging files so disk usage stays tiny
    try:
        for entry in os.listdir(export_dir):
            if entry.lower().endswith('.png'):
                try:
                    os.remove(os.path.join(export_dir, entry))
                except OSError:
                    pass
    except OSError:
        pass

    ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    used_names = set()
    results = []

    for idx, item in enumerate(items, start=1):
        pm = item.pixmap()
        if pm.isNull():
            continue
        qimg = pm.toImage()
        if qimg.isNull():
            continue

        # Encode lossless PNG once (preserves original pixel size & full alpha)
        barray = QtCore.QByteArray()
        buf = QtCore.QBuffer(barray)
        buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
        ok = qimg.save(buf, 'PNG')
        buf.close()
        if not ok or barray.isEmpty():
            continue

        stem = _sanitize_png_stem(getattr(item, 'filename', None))
        if not stem:
            stem = f'TagRef_{ts}_{idx}'

        candidate = stem
        suffix = 2
        while candidate.lower() in used_names:
            candidate = f'{stem}_{suffix}'
            suffix += 1
        used_names.add(candidate.lower())

        file_path = os.path.join(export_dir, f'{candidate}.png')
        try:
            with open(file_path, 'wb') as f:
                f.write(bytes(barray))
        except OSError as exc:
            logger.warning(f'Failed to write clipboard PNG {file_path}: {exc}')
            continue

        results.append((file_path, qimg, barray))

    return results


def _draw_cover_tile(painter: QtGui.QPainter, target: QtCore.QRect, qimg: QtGui.QImage):
    """Draw qimg into target rect with aspect-fill (center crop) and smooth scaling."""
    if qimg.isNull() or target.width() <= 0 or target.height() <= 0:
        return
    src_w, src_h = qimg.width(), qimg.height()
    if src_w <= 0 or src_h <= 0:
        return
    scale = max(target.width() / src_w, target.height() / src_h)
    crop_w = target.width() / scale
    crop_h = target.height() / scale
    sx = (src_w - crop_w) / 2.0
    sy = (src_h - crop_h) / 2.0
    src_rect = QtCore.QRectF(sx, sy, crop_w, crop_h)
    painter.drawImage(QtCore.QRectF(target), qimg, src_rect)


def get_board_preview_pixmap(
    filepath: str,
    width: int = 256,
    height: int = 176,
    pool_root: str = None,
) -> QtGui.QPixmap:
    """Return a fast cached thumbnail preview (up to 2x2 collage) for a .trf/.bee file."""
    if not filepath or not os.path.isfile(filepath):
        return QtGui.QPixmap()

    root = get_pool_root(pool_root)
    cache_dir = os.path.join(root, 'board_thumbs')
    os.makedirs(cache_dir, exist_ok=True)
    abs_path = os.path.abspath(filepath)
    cache_key = hash_bytes_sha256(abs_path.lower().encode('utf-8'))[:24]
    cache_path = os.path.join(cache_dir, f'{cache_key}.webp')

    try:
        src_mtime = os.path.getmtime(abs_path)
        if os.path.isfile(cache_path) and os.path.getmtime(cache_path) >= src_mtime:
            pm = QtGui.QPixmap(cache_path)
            if not pm.isNull():
                return pm
    except OSError:
        pass

    ext = os.path.splitext(abs_path)[1].lower()
    if ext not in ('.trf', '.pref', '.bee'):
        return QtGui.QPixmap()

    import json
    import sqlite3

    thumbs = []
    conn = None
    try:
        conn = sqlite3.connect(f'file:{abs_path}?mode=ro', uri=True)
        cur = conn.cursor()
        rows = cur.execute(
            'SELECT items.data, sqlar.data '
            'FROM items LEFT JOIN sqlar ON sqlar.item_id = items.id '
            'WHERE items.type = "pixmap" '
            'ORDER BY items.z DESC LIMIT 6'
        ).fetchall()
        for raw_json, sqlar_blob in rows:
            if len(thumbs) >= 4:
                break
            meta = json.loads(raw_json) if raw_json else {}
            qimg = QtGui.QImage()
            chash = meta.get('content_hash')
            if chash:
                qimg = load_thumbnail_qimage(chash, pool_root=pool_root)
                if qimg.isNull():
                    qimg = load_pooled_qimage(chash, pool_root=pool_root)
            if qimg.isNull():
                spath = meta.get('source_path') or meta.get('filename')
                if spath and os.path.isfile(spath):
                    reader = QtGui.QImageReader(spath)
                    reader.setAutoTransform(True)
                    sz = reader.size()
                    if sz.isValid() and max(sz.width(), sz.height()) > 320:
                        reader.setScaledSize(
                            sz.scaled(320, 320, QtCore.Qt.AspectRatioMode.KeepAspectRatio)
                        )
                    qimg = reader.read()
            if qimg.isNull() and sqlar_blob:
                qimg.loadFromData(sqlar_blob)
            if not qimg.isNull():
                thumbs.append(qimg)
    except Exception as exc:
        logger.debug(f'Could not build board preview for {filepath}: {exc}')
        return QtGui.QPixmap()
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    if not thumbs:
        return QtGui.QPixmap()

    canvas = QtGui.QImage(width, height, QtGui.QImage.Format.Format_ARGB32)
    canvas.fill(QtGui.QColor('#18181B'))
    painter = QtGui.QPainter(canvas)
    painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, True)

    gap = 3
    if len(thumbs) == 1:
        _draw_cover_tile(painter, QtCore.QRect(0, 0, width, height), thumbs[0])
    elif len(thumbs) == 2:
        hw = (width - gap) // 2
        _draw_cover_tile(painter, QtCore.QRect(0, 0, hw, height), thumbs[0])
        _draw_cover_tile(painter, QtCore.QRect(hw + gap, 0, width - hw - gap, height), thumbs[1])
    elif len(thumbs) == 3:
        hw = (width - gap) // 2
        hh = (height - gap) // 2
        _draw_cover_tile(painter, QtCore.QRect(0, 0, hw, height), thumbs[0])
        _draw_cover_tile(painter, QtCore.QRect(hw + gap, 0, width - hw - gap, hh), thumbs[1])
        _draw_cover_tile(painter, QtCore.QRect(hw + gap, hh + gap, width - hw - gap, height - hh - gap), thumbs[2])
    else:
        hw = (width - gap) // 2
        hh = (height - gap) // 2
        _draw_cover_tile(painter, QtCore.QRect(0, 0, hw, hh), thumbs[0])
        _draw_cover_tile(painter, QtCore.QRect(hw + gap, 0, width - hw - gap, hh), thumbs[1])
        _draw_cover_tile(painter, QtCore.QRect(0, hh + gap, hw, height - hh - gap), thumbs[2])
        _draw_cover_tile(painter, QtCore.QRect(hw + gap, hh + gap, width - hw - gap, height - hh - gap), thumbs[3])

    painter.end()

    try:
        webp_bytes = encode_webp_bytes(canvas, quality=80)
        if webp_bytes:
            _atomic_write_once(cache_path, webp_bytes)
    except Exception:
        pass

    return QtGui.QPixmap.fromImage(canvas)


