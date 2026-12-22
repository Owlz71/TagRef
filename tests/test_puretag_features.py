"""Tests for PureTagRef enhancements:
- Spatial proximity Tag-to-Image association & search
- Space-saving linked path + deduplicated WebP asset pool + thumbnail fallback
- Ctrl+F TagSearchOverlay integration
"""

import os
from PIL import Image
from PyQt6 import QtCore, QtGui

from beeref.fileio import asset_store
from beeref.fileio.sql import SQLiteIO
from beeref.items import BeePixmapItem, BeeTextItem
from beeref.scene import BeeGraphicsScene
from beeref.tags import compute_tag_associations, search_tags
from beeref.view import BeeGraphicsView


def _make_qimage(w=200, h=200, color=(120, 180, 240)):
    img = QtGui.QImage(w, h, QtGui.QImage.Format.Format_RGB32)
    img.fill(QtGui.QColor(*color))
    return img


def _make_disk_png(path, w=800, h=800, color=(40, 120, 200)):
    # Create a noisy/gradient image so PNG size is non-trivial
    pil = Image.new('RGB', (w, h), color)
    px = pil.load()
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            px[x, y] = ((x * 3) % 255, (y * 5) % 255, ((x + y) * 7) % 255)
    pil.save(path, format='PNG')


def test_spatial_tag_association_and_search(qtbot):
    undo = QtGui.QUndoStack()
    scene = BeeGraphicsScene(undo)

    tag_char = BeeTextItem('角色立绘 赛博朋克')
    tag_char.setPos(0, 0)
    scene.addItem(tag_char)

    tag_env = BeeTextItem('场景光影')
    tag_env.setPos(2500, 0)
    scene.addItem(tag_env)

    img_near_char = BeePixmapItem(_make_qimage(100, 100))
    img_near_char.setPos(80, 120)
    scene.addItem(img_near_char)

    img_near_env = BeePixmapItem(_make_qimage(100, 100))
    img_near_env.setPos(2550, 90)
    scene.addItem(img_near_env)

    img_far = BeePixmapItem(_make_qimage(100, 100))
    img_far.setPos(8000, 8000)
    scene.addItem(img_far)

    assoc = compute_tag_associations(scene, max_distance=1200)
    assert assoc.tag_to_images[tag_char] == [img_near_char]
    assert assoc.tag_to_images[tag_env] == [img_near_env]
    assert assoc.untagged_images == [img_far]

    # Unlimited distance (0) binds the far image to nearest tag (tag_env)
    assoc_unlim = compute_tag_associations(scene, max_distance=0)
    assert assoc_unlim.untagged_images == []
    assert img_far in assoc_unlim.tag_to_images[tag_env]

    # Search with multi-token query
    matches = search_tags(scene, '角色 赛博', max_distance=1200)
    assert len(matches) == 1
    assert matches[0].tag is tag_char
    assert matches[0].images == [img_near_char]
    assert matches[0].group_rect.contains(img_near_char.sceneBoundingRect())


def test_space_saving_linked_storage_and_fallback(qtbot, tmp_path):
    pool_root = str(tmp_path / 'pool')
    img_path = str(tmp_path / 'big_ref.png')
    _make_disk_png(img_path, w=900, h=900)
    raw_png_size = os.path.getsize(img_path)
    assert raw_png_size > 100_000  # > 100KB raw PNG

    undo = QtGui.QUndoStack()
    scene = BeeGraphicsScene(undo)

    qimg = QtGui.QImage(img_path)
    item = BeePixmapItem(qimg, filename=img_path)
    item.setPos(100, 200)
    scene.addItem(item)

    tag = BeeTextItem('材质参考')
    tag.setPos(100, 120)
    scene.addItem(tag)

    bee_file = str(tmp_path / 'board.bee')
    io_write = SQLiteIO(bee_file, scene, create_new=True, pool_root=pool_root)
    io_write.write()

    bee_size = os.path.getsize(bee_file)
    # .bee file should be tiny (< 32KB) since image is linked, not embedded!
    assert bee_size < 32_768
    assert bee_size < raw_png_size * 0.25

    # Reload while source image exists -> full resolution loaded
    scene2 = BeeGraphicsScene(QtGui.QUndoStack())
    io_read = SQLiteIO(bee_file, scene2, readonly=True, pool_root=pool_root)
    io_read.read()
    scene2.add_queued_items()
    pixmaps = [i for i in scene2.items() if getattr(i, 'TYPE', None) == 'pixmap']
    assert len(pixmaps) == 1
    assert pixmaps[0].pixmap().width() == 900
    assert pixmaps[0].is_missing_source is False

    # Delete original image -> graceful fallback to cached WebP thumbnail
    os.remove(img_path)
    scene3 = BeeGraphicsScene(QtGui.QUndoStack())
    io_read_missing = SQLiteIO(bee_file, scene3, readonly=True, pool_root=pool_root)
    io_read_missing.read()
    scene3.add_queued_items()
    pixmaps3 = [i for i in scene3.items() if getattr(i, 'TYPE', None) == 'pixmap']
    assert len(pixmaps3) == 1
    assert not pixmaps3[0].pixmap().isNull()
    assert pixmaps3[0].is_missing_source is True
    assert pixmaps3[0].pixmap().width() == 900


def test_pooled_clipboard_deduplication_and_portable_export(qtbot, tmp_path):
    pool_root = str(tmp_path / 'pool')
    qimg = _make_qimage(400, 300, (200, 80, 90))

    # Store same clipboard image twice across two items
    scene = BeeGraphicsScene(QtGui.QUndoStack())
    item1 = BeePixmapItem(qimg)  # No filename -> clipboard pasted image
    item2 = BeePixmapItem(qimg)
    scene.addItem(item1)
    scene.addItem(item2)

    bee_file = str(tmp_path / 'pasted.bee')
    SQLiteIO(bee_file, scene, create_new=True, pool_root=pool_root).write()

    # Both items should share the exact same content hash & single blob on disk
    assert item1.storage_mode == 'pooled'
    assert item2.storage_mode == 'pooled'
    assert item1.content_hash == item2.content_hash

    blob_files = []
    for root, _, files in os.walk(os.path.join(pool_root, 'blobs')):
        blob_files.extend(files)
    assert len(blob_files) == 1

    # Portable export embeds WebP directly inside .bee
    portable_file = str(tmp_path / 'portable.bee')
    SQLiteIO(
        portable_file, scene, create_new=True,
        embedded_portable=True, pool_root=pool_root,
    ).write()
    scene_p = BeeGraphicsScene(QtGui.QUndoStack())
    # Read portable file using an empty pool to prove self-containment
    SQLiteIO(
        portable_file, scene_p, readonly=True,
        pool_root=str(tmp_path / 'empty_pool'),
    ).read()
    scene_p.add_queued_items()
    pixmaps = [i for i in scene_p.items() if getattr(i, 'TYPE', None) == 'pixmap']
    assert len(pixmaps) == 2
    assert not pixmaps[0].pixmap().isNull()


def test_tag_search_overlay_ui(qtbot):
    from PyQt6 import QtWidgets
    app = QtCore.QCoreApplication.instance()
    win = QtWidgets.QMainWindow()
    qtbot.addWidget(win)
    view = BeeGraphicsView(app, parent=win)
    win.setCentralWidget(view)
    win.resize(800, 600)
    win.show()
    qtbot.waitExposed(win)

    tag = BeeTextItem('武器设计')
    tag.setPos(300, 200)
    view.scene.addItem(tag)

    img = BeePixmapItem(_make_qimage(120, 120))
    img.setPos(340, 260)
    view.scene.addItem(img)

    # Exercise real paint() paths: selected image, selected tag, hovered tag, and foreground links
    bounds_before = view.scene.get_canvas_bounds()
    assert not bounds_before.isEmpty()

    img.setPos(1200, 900)
    bounds_after = view.scene.get_canvas_bounds()
    assert bounds_after.width() > bounds_before.width()
    assert bounds_after.height() > bounds_before.height()
    img.setPos(340, 260)

    img.setSelected(True)
    view.viewport().repaint()
    qtbot.wait(30)

    tag.setSelected(True)
    view.scene.set_hovered_tag(tag)
    view.viewport().repaint()
    qtbot.wait(30)

    view.on_action_search_tags()
    assert view.tag_search_overlay.isVisible()
    view.tag_search_overlay.search_input.setText('武器')
    assert len(view.tag_search_overlay.matches) == 1
    assert len(view.tag_search_overlay.matches[0].images) == 1

    # Trigger focus on match & render foreground dim/highlight overlay
    view.tag_search_overlay._focus_match(view.tag_search_overlay.matches[0])
    assert not view.tag_search_overlay.isVisible()
    assert view.scene.focused_tag is tag
    view.viewport().repaint()
    qtbot.wait(30)

    # Test Space key: fill window with selected image, press again to restore
    view.scene.deselect_all_items()
    img.setSelected(True)
    scale_before = view.get_scale()
    qtbot.keyPress(view, QtCore.Qt.Key.Key_Space)
    assert view.previous_transform is not None
    assert view.get_scale() != scale_before
    qtbot.keyPress(view, QtCore.Qt.Key.Key_Space)
    assert view.previous_transform is None

    # Test T key: creates new Tag and enters edit mode immediately + shows TextFormatBar
    tag_count_before = len([i for i in view.scene.items() if getattr(i, 'TYPE', None) == 'text'])
    qtbot.keyPress(view, QtCore.Qt.Key.Key_T)
    tag_count_after = len([i for i in view.scene.items() if getattr(i, 'TYPE', None) == 'text'])
    assert tag_count_after == tag_count_before + 1
    assert view.scene.edit_item is not None
    assert view.text_format_bar.isVisible()

    # Toggle Bold, Italic, Underline, Strikeout, Border via TextFormatBar
    edited = view.scene.edit_item
    view.text_format_bar.btn_bold.click()
    view.text_format_bar.btn_italic.click()
    view.text_format_bar.btn_underline.click()
    view.text_format_bar.btn_strike.click()
    view.text_format_bar.btn_border.click()
    assert edited.bold and edited.italic and edited.underline and edited.strikeout and edited.has_border
    view.viewport().repaint()
    edited.exit_edit_mode(commit=True)
    view._focus_clear_timer.stop()
    view._alt_poll_timer.stop()
    if view._focus_anim is not None:
        view._focus_anim.stop()


def test_pref_extension_and_pur_import(qtbot, tmp_path):
    import io
    import zlib
    from beeref import fileio
    from beeref.fileio.pur import extract_images_from_pur, load_pur

    assert fileio.DEFAULT_PROJECT_EXT == '.trf'
    assert fileio.is_bee_file('board.trf')
    assert fileio.is_bee_file('board.pref')
    assert fileio.is_bee_file('board.bee')
    assert fileio.is_pur_file('legacy.pur')
    assert fileio.is_project_file('legacy.pur')

    # Build a synthetic .pur binary containing PNG + JPEG + WebP + duplicate PNG
    png_buf = io.BytesIO()
    Image.new('RGBA', (64, 48), (255, 100, 50, 255)).save(png_buf, format='PNG')
    png_bytes = png_buf.getvalue()

    jpg_buf = io.BytesIO()
    Image.new('RGB', (80, 60), (40, 200, 120)).save(jpg_buf, format='JPEG')
    jpg_bytes = jpg_buf.getvalue()

    webp_buf = io.BytesIO()
    Image.new('RGB', (72, 72), (70, 90, 230)).save(webp_buf, format='WEBP')
    webp_bytes = webp_buf.getvalue()

    pur_path = str(tmp_path / 'sample.pur')
    with open(pur_path, 'wb') as f:
        f.write(b'PUREREF_HEADER_MOCK\x00\x01\x02')
        f.write(png_bytes)
        f.write(b'\x00\x00META_CHUNK\x00\x00')
        f.write(jpg_bytes)
        f.write(b'\x11\x22\x33')
        f.write(webp_bytes)
        f.write(png_bytes)  # Duplicate should be deduplicated

    extracted = extract_images_from_pur(pur_path)
    assert len(extracted) == 3

    scene = BeeGraphicsScene(QtGui.QUndoStack())
    load_pur(pur_path, scene)
    scene.add_queued_items()
    pixmaps = [i for i in scene.items() if getattr(i, 'TYPE', None) == 'pixmap']
    assert len(pixmaps) == 3

    # Also test zlib-compressed .pur payload fallback
    pur_z_path = str(tmp_path / 'compressed.pur')
    with open(pur_z_path, 'wb') as f:
        f.write(b'PUR2_HDR')
        f.write(zlib.compress(b'PADDING' + png_bytes + b'END'))
    extracted_z = extract_images_from_pur(pur_z_path)
    assert len(extracted_z) == 1


def test_text_drop_nudge_overlapping_images(qtbot):
    from PyQt6 import QtWidgets
    app = QtCore.QCoreApplication.instance()
    win = QtWidgets.QMainWindow()
    qtbot.addWidget(win)
    view = BeeGraphicsView(app, parent=win)
    win.setCentralWidget(view)
    scene = view.scene
    undo = view.undo_stack

    img = BeePixmapItem(_make_qimage(200, 200))
    img.setPos(100, 100)
    scene.addItem(img)

    # Neighbor image placed right below img so pushing img down cascades to img2
    img2 = BeePixmapItem(_make_qimage(200, 200))
    img2.setPos(100, 310)
    scene.addItem(img2)

    txt = BeeTextItem('标题')
    # Place text overlapping top edge of img
    txt.setPos(150, 95)
    scene.addItem(txt)
    txt.setSelected(True)

    assert img.sceneBoundingRect().intersects(txt.sceneBoundingRect())
    orig_pos1 = QtCore.QPointF(img.pos())
    orig_pos2 = QtCore.QPointF(img2.pos())

    undo.beginMacro('Nudge')
    scene.nudge_overlapping_images_for_texts([txt], margin=14.0)
    undo.endMacro()

    # Neither img nor img2 should overlap txt, and img should not overlap img2!
    assert not img.sceneBoundingRect().intersects(txt.sceneBoundingRect())
    assert not img.sceneBoundingRect().intersects(img2.sceneBoundingRect())
    assert img2.pos() != orig_pos2

    # Single Ctrl+Z undo restores both images back to original positions
    undo.undo()
    assert img.pos() == orig_pos1
    assert img2.pos() == orig_pos2


def test_auto_trim_transparent_borders(qtbot):
    undo = QtGui.QUndoStack()
    scene = BeeGraphicsScene(undo)

    # Create a 200x200 transparent RGBA image with a solid 60x80 subject at (50, 40)
    qimg = QtGui.QImage(200, 200, QtGui.QImage.Format.Format_RGBA8888)
    qimg.fill(QtGui.QColor(0, 0, 0, 0))
    painter = QtGui.QPainter(qimg)
    painter.fillRect(50, 40, 60, 80, QtGui.QColor(220, 80, 100, 255))
    painter.end()

    item = BeePixmapItem(qimg)
    scene.addItem(item)
    assert item.crop == QtCore.QRectF(0, 0, 200, 200)

    trimmed_count = scene.trim_transparent_images(all_images=True)
    assert trimmed_count == 1
    assert item.crop == QtCore.QRectF(50, 40, 60, 80)

    # Second run finds nothing more to trim
    assert scene.trim_transparent_images(all_images=True) == 0

    # Ctrl+Z restores full uncropped rect
    undo.undo()
    assert item.crop == QtCore.QRectF(0, 0, 200, 200)


def test_import_compression_rules(qtbot, tmp_path):
    from beeref.config import BeeSettings
    pool_root = str(tmp_path / 'pool')
    settings = BeeSettings()
    orig_max = settings.valueOrDefault('Import/max_dimension')
    try:
        settings.setValue('Import/max_dimension', 1024)
        huge_img = _make_qimage(3000, 1500, (90, 140, 210))
        h = asset_store.store_pooled_image(huge_img, pool_root=pool_root)
        loaded = asset_store.load_pooled_qimage(h, pool_root=pool_root)
        assert not loaded.isNull()
        assert max(loaded.width(), loaded.height()) == 1024
        assert loaded.width() == 1024 and loaded.height() == 512
    finally:
        settings.setValue('Import/max_dimension', orig_max)


def test_copy_image_creates_lossless_rgba_png_file_url(qtbot, tmp_path):
    from PyQt6 import QtWidgets
    # Build a 200x150 RGBA image with transparent corners and opaque center
    qimg = QtGui.QImage(200, 150, QtGui.QImage.Format.Format_RGBA8888)
    qimg.fill(QtGui.QColor(0, 0, 0, 0))
    painter = QtGui.QPainter(qimg)
    painter.fillRect(40, 30, 80, 60, QtGui.QColor(220, 60, 120, 255))
    painter.end()

    item1 = BeePixmapItem(qimg, filename='character_ref.jpg')
    # Scale down on canvas and crop — copied PNG must still restore original 200x150 RGBA
    item1.setScale(0.25)
    item1.crop = QtCore.QRectF(40, 30, 80, 60)

    item2 = BeePixmapItem(qimg, filename='character_ref.jpg')  # Same stem tests dedup

    pool_root = str(tmp_path / 'pool')
    exported = asset_store.export_images_for_clipboard([item1, item2], pool_root=pool_root)
    assert len(exported) == 2

    path1, _, _ = exported[0]
    path2, _, _ = exported[1]
    assert path1.endswith('character_ref.png')
    assert path2.endswith('character_ref_2.png')
    assert os.path.exists(path1) and os.path.exists(path2)

    # Verify PNG preserves original 200x150 resolution and full alpha transparency
    pil_out = Image.open(path1)
    assert pil_out.format == 'PNG'
    assert pil_out.size == (200, 150)
    assert pil_out.mode == 'RGBA'
    assert pil_out.getpixel((5, 5))[3] == 0        # transparent corner preserved
    assert pil_out.getpixel((60, 50)) == (220, 60, 120, 255)  # opaque pixel lossless

    # Verify view.on_action_copy sets file URL + image/png + beeref/items on OS clipboard
    app = QtCore.QCoreApplication.instance()
    win = QtWidgets.QMainWindow()
    qtbot.addWidget(win)
    view = BeeGraphicsView(app, parent=win)
    win.setCentralWidget(view)
    view.scene.addItem(item1)
    item1.setSelected(True)
    view.on_action_copy()

    mime = QtWidgets.QApplication.clipboard().mimeData()
    assert mime.hasUrls()
    pasted_path = mime.urls()[0].toLocalFile()
    assert pasted_path.lower().endswith('.png')
    assert os.path.exists(pasted_path)
    assert mime.hasFormat('image/png')
    assert mime.hasFormat('beeref/items')
    view._focus_clear_timer.stop()
    view._alt_poll_timer.stop()





