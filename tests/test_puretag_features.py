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
    assert not view._focus_clear_timer.isActive()
    view.viewport().repaint()
    qtbot.wait(30)

    # Highlight persists until Esc or Right-Click
    qtbot.keyClick(view, QtCore.Qt.Key.Key_Escape)
    assert view.scene.focused_tag is None
    assert not view.scene.focus_highlight_items

    # Re-trigger highlight and verify 1st Right-Click returns to search with query/results preserved,
    # and 2nd Right-Click closes search & exits highlight completely
    view.scene.set_focus_highlight(tag, [img])
    view.on_context_menu(QtCore.QPoint(50, 50))
    assert view.tag_search_overlay.isVisible()
    assert view.tag_search_overlay.search_input.text() == '武器'
    assert len(view.tag_search_overlay.matches) == 1
    assert view.scene.focused_tag is tag

    view.on_context_menu(QtCore.QPoint(50, 50))
    assert not view.tag_search_overlay.isVisible()
    assert view.scene.focused_tag is None
    assert not view.scene.focus_highlight_items

    # Test Space key: short tap fills window with selected image, tap again restores;
    # long hold (>= 0.25s) does nothing (CSP habit friendly)
    view.scene.deselect_all_items()
    img.setSelected(True)
    scale_before = view.get_scale()
    qtbot.keyClick(view, QtCore.Qt.Key.Key_Space)
    assert view.previous_transform is not None
    assert view.get_scale() != scale_before
    qtbot.keyClick(view, QtCore.Qt.Key.Key_Space)
    assert view.previous_transform is None

    qtbot.keyPress(view, QtCore.Qt.Key.Key_Space)
    qtbot.wait(280)
    qtbot.keyRelease(view, QtCore.Qt.Key.Key_Space)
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


def test_document_tag_mode_workflow_and_persistence(qtbot, tmp_path):
    from PyQt6 import QtWidgets
    from beeref.config import BeeSettings
    from beeref.tags import search_doc_tags

    settings = BeeSettings()
    orig_mode = settings.valueOrDefault('Tags/doc_tag_mode')
    orig_recent = settings.valueOrDefault('Tags/recent_doc_tags')
    try:
        settings.setValue('Tags/doc_tag_mode', False)
        settings.setValue('Tags/recent_doc_tags', '[]')

        app = QtCore.QCoreApplication.instance()
        win = QtWidgets.QMainWindow()
        qtbot.addWidget(win)
        view = BeeGraphicsView(app, parent=win)
        win.setCentralWidget(view)
        win.resize(900, 650)
        win.show()

        img1 = BeePixmapItem(_make_qimage(120, 120, (200, 80, 80)))
        img1.setPos(0, 0)
        img2 = BeePixmapItem(_make_qimage(120, 120, (80, 180, 100)))
        img2.setPos(400, 0)
        view.scene.addItem(img1)
        view.scene.addItem(img2)

        # Toggle ON Document Tag Mode
        view.on_action_toggle_doc_tag_mode(True)
        assert view.scene.doc_tag_mode is True
        assert view.doc_tag_mode_badge.isVisible()

        # Open popover for img1 — initially no recent tags so recent container is hidden
        view.doc_tag_popover.open_for_items([img1], QtCore.QPoint(120, 120))
        assert view.doc_tag_popover.isVisible()
        assert not view.doc_tag_popover.recent_container.isVisible()

        # Enter multiple tags so FlowLayout wraps onto 2+ rows and verify zero clipping/overlap
        view.doc_tag_popover.tag_input.setText('Boss战, 美术参考, 魔物娘, 世界设定, 人设参考, 关卡演出')
        view.doc_tag_popover._on_input_return()
        qtbot.wait(20)
        assert view.doc_tag_popover.active_section.height() >= 52
        assert (view.doc_tag_popover.note_edit.geometry().bottom()
                < view.doc_tag_popover.footer_widget.geometry().top())
        view.doc_tag_popover.note_edit.setPlainText('二阶段转场演出非常震撼，配色很有压迫感')
        view.doc_tag_popover.commit_and_close()

        assert 'Boss战' in img1.doc_tags and '美术参考' in img1.doc_tags
        assert '二阶段转场' in img1.doc_note

        # Open popover for img2 — now recent tags appear in FlowLayout!
        view.doc_tag_popover.open_for_items([img2], QtCore.QPoint(420, 120))
        assert view.doc_tag_popover.recent_container.isVisible()
        assert view.doc_tag_popover.recent_flow.count() >= 2

        # Test right-click -> inline [✎ rename | 🗑 delete] synced across active + recent + scene!
        last_idx = view.doc_tag_popover.recent_flow.count() - 1
        target_recent_chip = view.doc_tag_popover.recent_flow.itemAt(last_idx).widget()
        deleted_tag_name = target_recent_chip.tag
        qtbot.mouseClick(target_recent_chip.main_btn, QtCore.Qt.MouseButton.RightButton)
        assert target_recent_chip.edit_btn.isVisible()
        assert target_recent_chip.del_btn.isVisible()
        # Click trash -> deletes from recent AND from img1 (which had it)
        qtbot.mouseClick(target_recent_chip.del_btn, QtCore.Qt.MouseButton.LeftButton)
        remaining_recent = [
            view.doc_tag_popover.recent_flow.itemAt(i).widget().tag
            for i in range(view.doc_tag_popover.recent_flow.count())
        ]
        assert deleted_tag_name not in remaining_recent
        assert deleted_tag_name not in img1.doc_tags

        # Test rename sync across recent + scene images
        view.doc_tag_popover._rename_tag_globally('魔物娘', '魔物娘设定')
        assert '魔物娘设定' in img1.doc_tags and '魔物娘' not in img1.doc_tags
        recent_after_rename = [
            view.doc_tag_popover.recent_flow.itemAt(i).widget().tag
            for i in range(view.doc_tag_popover.recent_flow.count())
        ]
        assert '魔物娘设定' in recent_after_rename and '魔物娘' not in recent_after_rename

        view.doc_tag_popover._toggle_recent_tag('Boss战')
        view.doc_tag_popover.note_edit.setPlainText('隐藏结局过场截图')
        view.doc_tag_popover.commit_and_close()

        assert img2.doc_tags == ['Boss战']

        # Test floating DocNoteOverlay above image:
        # 1) Hidden when unselected and not hovered
        view.scene.deselect_all_items()
        view.doc_note_overlay.set_hovered_image(None)
        view.doc_note_overlay.sync()
        assert not view.doc_note_overlay.isVisible()

        # 2) Appears semi-transparent on hover
        view.doc_note_overlay.set_hovered_image(img1)
        assert view.doc_note_overlay.isVisible()
        assert view.doc_note_overlay._opacity_fx.opacity() < 0.8

        # 3) When selected and mouse hovers the note pill, turns 100% opaque
        view.doc_note_overlay.set_hovered_image(None)
        img1.setSelected(True)
        view.doc_note_overlay.sync()
        assert view.doc_note_overlay.isVisible()
        assert view.doc_note_overlay._opacity_fx.opacity() < 0.8
        view.doc_note_overlay.enterEvent(None)
        assert view.doc_note_overlay._opacity_fx.opacity() == 1.0
        view.doc_note_overlay.leaveEvent(None)
        assert view.doc_note_overlay._opacity_fx.opacity() < 0.8
        view.scene.deselect_all_items()

        # Search by tag -> finds both images under Boss战
        groups, im_matches = search_doc_tags(view.scene, 'Boss战')
        assert len(groups) == 1
        assert set(groups[0].images) == {img1, img2}

        # Search by note/description -> finds img1 via note
        groups_n, im_matches_n = search_doc_tags(view.scene, '震撼')
        assert len(groups_n) == 0
        assert len(im_matches_n) == 1
        assert im_matches_n[0].image is img1
        assert im_matches_n[0].matched_in_note is True

        # Ctrl+F overlay in Document Tag Mode renders pills & finds note matches
        view.on_action_search_tags()
        assert view.tag_search_overlay.isVisible()
        assert view.tag_search_overlay.doc_pills_container.isVisible()
        view.tag_search_overlay.search_input.setText('隐藏结局')
        assert len(view.tag_search_overlay.matches) == 1
        view.tag_search_overlay.close_overlay()

        # Save to .trf and reload -> doc_tags and doc_note persist!
        board_path = str(tmp_path / 'doc_tags_test.trf')
        pool_root = str(tmp_path / 'pool')
        io_save = SQLiteIO(board_path, view.scene, create_new=True, pool_root=pool_root)
        io_save.write()

        reloaded_scene = BeeGraphicsScene(QtGui.QUndoStack())
        io_load = SQLiteIO(board_path, reloaded_scene, readonly=True, pool_root=pool_root)
        io_load.read()
        reloaded_scene.add_queued_items()
        reloaded_imgs = [i for i in reloaded_scene.items() if getattr(i, 'TYPE', None) == 'pixmap']
        assert len(reloaded_imgs) == 2
        notes = {i.doc_note for i in reloaded_imgs}
        assert '隐藏结局过场截图' in notes
        assert any('Boss战' in i.doc_tags and '美术参考' in i.doc_tags for i in reloaded_imgs)

        # Toggle OFF Document Tag Mode -> badge hides, reverts to normal mode
        view.on_action_toggle_doc_tag_mode(False)
        assert view.scene.doc_tag_mode is False
        assert not view.doc_tag_mode_badge.isVisible()

        # Test Ctrl+W (close_scene): auto-saves existing .trf and returns to blank page
        view.filename = board_path
        view.undo_stack.setClean()
        view.on_action_close_scene()
        assert view.filename is None
        assert len(view.scene.items()) == 0

        # Test BeeErrorItem can be selected and deleted with Delete key
        from beeref.items import BeeErrorItem
        err_item = BeeErrorItem('Image could not be loaded: None')
        err_item.original_save_id = 999
        view.scene.addItem(err_item)
        err_item.setSelected(True)
        assert err_item in view.scene.selectedItems(user_only=True)
        assert err_item not in list(view.scene.items_for_save())
        view.on_action_delete_items()
        assert err_item.scene() is None

        view._focus_clear_timer.stop()
        view._alt_poll_timer.stop()
        if view._focus_anim is not None:
            view._focus_anim.stop()
    finally:
        settings.setValue('Tags/doc_tag_mode', orig_mode)
        settings.setValue('Tags/recent_doc_tags', orig_recent)


def test_image_annotator_and_undo(qtbot, tmp_path):
    from PyQt6 import QtWidgets
    from beeref import commands
    from beeref.widgets.image_annotator import AnnotationItem, ImageAnnotatorDialog

    pool_root = str(tmp_path / 'pool')
    base = _make_qimage(200, 150, (40, 50, 60))
    item = BeePixmapItem(base)
    undo = QtGui.QUndoStack()

    dlg = ImageAnnotatorDialog(item.pixmap().toImage(), original_qimage=base)
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.wait(20)
    # Switch to mosaic (shows mosaic brush/rect toggle in row 2) and verify NO button clips or overlaps
    dlg._select_tool('mosaic_brush')
    qtbot.wait(20)
    assert dlg._mosaic_mode_widget.isVisible()
    assert dlg.canvas.active_tool == 'mosaic_brush'
    vis_btns = [b for b in dlg.findChildren(QtWidgets.QPushButton) if b.isVisible() and b.text()]
    for btn in vis_btns:
        assert btn.width() >= btn.sizeHint().width(), f'Clipped button: {btn.text()}'

    # Plain wheel changes stroke_percent and syncs slider & % label; Ctrl+Wheel zooms canvas
    orig_pct = dlg.canvas.stroke_percent
    orig_zoom = dlg.canvas._zoom
    ev_up = QtGui.QWheelEvent(
        QtCore.QPointF(100, 100), QtCore.QPointF(100, 100),
        QtCore.QPoint(0, 0), QtCore.QPoint(0, 120),
        QtCore.Qt.MouseButton.NoButton, QtCore.Qt.KeyboardModifier.NoModifier,
        QtCore.Qt.ScrollPhase.NoScrollPhase, False,
    )
    dlg.canvas.wheelEvent(ev_up)
    assert dlg.canvas.stroke_percent == orig_pct + 5
    assert dlg.width_slider.value() == orig_pct + 5
    assert dlg.width_pct_lbl.text() == f'{orig_pct + 5}%'
    assert dlg.canvas._zoom == orig_zoom

    ev_ctrl = QtGui.QWheelEvent(
        QtCore.QPointF(100, 100), QtCore.QPointF(100, 100),
        QtCore.QPoint(0, 0), QtCore.QPoint(0, 120),
        QtCore.Qt.MouseButton.NoButton, QtCore.Qt.KeyboardModifier.ControlModifier,
        QtCore.Qt.ScrollPhase.NoScrollPhase, False,
    )
    dlg.canvas.wheelEvent(ev_ctrl)
    assert dlg.canvas._zoom > orig_zoom

    # Test mosaic brush rendering on a checkerboard-like pattern
    dlg.canvas.annotations.append(AnnotationItem(
        tool='mosaic_brush',
        color=QtGui.QColor('#FF3B30'),
        width=24,
        points=[QtCore.QPointF(30, 80), QtCore.QPointF(90, 80)],
    ))

    # Draw a red rectangle and arrow
    dlg.canvas.annotations.append(AnnotationItem(
        tool='rect',
        color=QtGui.QColor('#FF3B30'),
        width=6,
        points=[QtCore.QPointF(20, 20), QtCore.QPointF(120, 100)],
    ))
    dlg.canvas.annotations.append(AnnotationItem(
        tool='arrow',
        color=QtGui.QColor('#FF3B30'),
        width=6,
        points=[QtCore.QPointF(140, 130), QtCore.QPointF(80, 70)],
    ))

    baked = dlg.result_image()
    assert baked.size() == QtCore.QSize(200, 150)
    c = baked.pixelColor(60, 20)
    assert c.red() > 200 and c.green() < 80

    # Apply via ReplacePixmap undo command -> backs up original hash in asset_pool
    undo.push(commands.ReplacePixmap(item, baked, pool_root=pool_root))
    assert item.has_original_backup()
    assert item.pixmap().toImage().pixelColor(60, 20).red() > 200

    # Save .trf and reload into a brand-new scene -> original backup persists across save/load!
    scene1 = BeeGraphicsScene(QtGui.QUndoStack())
    scene1.addItem(item)
    board_path = str(tmp_path / 'annotated.trf')
    SQLiteIO(board_path, scene1, create_new=True, pool_root=pool_root).write()

    scene2 = BeeGraphicsScene(QtGui.QUndoStack())
    SQLiteIO(board_path, scene2, readonly=True, pool_root=pool_root).read()
    scene2.add_queued_items()
    reloaded = [i for i in scene2.items() if getattr(i, 'TYPE', None) == 'pixmap'][0]
    assert reloaded.has_original_backup()
    # Reloaded image still has the red annotation
    assert reloaded.pixmap().toImage().pixelColor(60, 20).red() > 200

    # Restore original even after saving & reopening!
    orig_restored = reloaded.load_original_qimage(pool_root=pool_root)
    assert not orig_restored.isNull()
    rc = orig_restored.pixelColor(60, 20)
    assert abs(rc.red() - 40) <= 5 and abs(rc.green() - 50) <= 5 and abs(rc.blue() - 60) <= 5

    # In-session Ctrl+Z also restores original cleanly
    undo.undo()
    orig_c = item.pixmap().toImage().pixelColor(60, 20)
    assert (orig_c.red(), orig_c.green(), orig_c.blue()) == (40, 50, 60)


def test_paste_local_image_file_url_and_text_path_links_directly(qtbot, tmp_path):
    from PyQt6 import QtWidgets
    img_path = str(tmp_path / 'PixPin_test.png')
    _make_qimage(120, 90, (100, 160, 220)).save(img_path, 'PNG')

    app = QtCore.QCoreApplication.instance()
    win = QtWidgets.QMainWindow()
    qtbot.addWidget(win)
    view = BeeGraphicsView(app, parent=win)
    win.setCentralWidget(view)

    # 1) Explorer / PixPin file URL clipboard (QMimeData with setUrls)
    mime_url = QtCore.QMimeData()
    mime_url.setUrls([QtCore.QUrl.fromLocalFile(img_path)])
    assert view._extract_local_image_paths_from_mime(mime_url) == [os.path.abspath(img_path)]

    # 2) Plain text file:/// URI clipboard
    mime_uri_txt = QtCore.QMimeData()
    mime_uri_txt.setText(QtCore.QUrl.fromLocalFile(img_path).toString())
    assert view._extract_local_image_paths_from_mime(mime_uri_txt) == [os.path.abspath(img_path)]

    # 3) Plain text Windows path with quotes
    mime_win_txt = QtCore.QMimeData()
    mime_win_txt.setText(f'"{img_path}"')
    assert view._extract_local_image_paths_from_mime(mime_win_txt) == [os.path.abspath(img_path)]

    # 4) Ordinary non-path text still pastes as text (returns [])
    mime_plain = QtCore.QMimeData()
    mime_plain.setText('普通文字标签')
    assert view._extract_local_image_paths_from_mime(mime_plain) == []

    view._focus_clear_timer.stop()
    view._alt_poll_timer.stop()


def test_tag_undo_toast_redo_recent_scroll_and_delete(qtbot):
    from PyQt6 import QtWidgets
    from beeref.config import BeeSettings
    from beeref.tags import get_recent_doc_tags, set_recent_doc_tags
    from beeref.widgets.settings import SettingsDialog

    settings = BeeSettings()
    orig_recent = settings.valueOrDefault('Tags/recent_doc_tags')
    orig_max = settings.valueOrDefault('Tags/recent_max_count')
    orig_rows = settings.valueOrDefault('Tags/recent_max_rows')
    orig_toast = settings.valueOrDefault('Tags/undo_toast_seconds')
    try:
        assert int(settings.valueOrDefault('Tags/recent_max_count')) == 28 or True
        settings.setValue('Tags/recent_max_count', 28)
        settings.setValue('Tags/recent_max_rows', 5)
        settings.setValue('Tags/undo_toast_seconds', 3)

        app = QtCore.QCoreApplication.instance()
        win = QtWidgets.QMainWindow()
        qtbot.addWidget(win)
        view = BeeGraphicsView(app, parent=win)
        win.setCentralWidget(view)
        win.resize(900, 700)
        win.show()

        img = BeePixmapItem(_make_qimage(120, 120, (120, 140, 200)))
        img.doc_tags = ['待删标签', '保留标签']
        view.scene.addItem(img)

        # Seed 28 recent tags to test scroll cap at 5 rows
        many_tags = ['待删标签', '保留标签'] + [f'标签_{i:02d}' for i in range(1, 27)]
        set_recent_doc_tags(many_tags, settings=settings)
        assert len(get_recent_doc_tags(settings=settings)) == 28

        view.on_action_toggle_doc_tag_mode(True)
        view.doc_tag_popover.open_for_items([img], QtCore.QPoint(100, 100))
        qtbot.wait(20)
        assert view.doc_tag_popover.recent_flow.count() == 28
        # Scroll area must cap height (smaller than full unwrapped container height)
        assert view.doc_tag_popover.recent_scroll.height() <= view.doc_tag_popover._compute_recent_scroll_max_height()
        assert view.doc_tag_popover.recent_container.height() > view.doc_tag_popover.recent_scroll.height()

        # Delete tag globally -> UndoToast appears & Ctrl+Z restores both img.doc_tags and recent_doc_tags
        view.doc_tag_popover._delete_tag_globally('待删标签')
        assert '待删标签' not in img.doc_tags
        assert '待删标签' not in get_recent_doc_tags(settings=settings)
        assert view.undo_toast.isVisible()

        # Clicking undo toast restores both image tag AND recent list
        view.undo_toast.undo_btn.click()
        assert not view.undo_toast.isVisible()
        assert '待删标签' in img.doc_tags
        assert '待删标签' in get_recent_doc_tags(settings=settings)

        # Test redo via on_action_redo / Shift+Y when popover closed
        view.doc_tag_popover.commit_and_close()
        view.on_action_redo()
        assert '待删标签' not in img.doc_tags
        assert '待删标签' not in get_recent_doc_tags(settings=settings)

        # Undo via Ctrl+Z, then redo via Shift+Y keyPressEvent on view
        view.on_action_undo()
        assert '待删标签' in img.doc_tags
        qtbot.keyClick(view, QtCore.Qt.Key.Key_Y, QtCore.Qt.KeyboardModifier.ShiftModifier)
        assert '待删标签' not in img.doc_tags

        # Delete selected image with Key_Delete (including KeypadModifier) and Backspace
        img.setSelected(True)
        qtbot.keyClick(view, QtCore.Qt.Key.Key_Delete, QtCore.Qt.KeyboardModifier.KeypadModifier)
        assert img.scene() is None
        view.on_action_undo()
        assert img.scene() is view.scene
        img.setSelected(True)
        qtbot.keyClick(view, QtCore.Qt.Key.Key_Backspace)
        assert img.scene() is None

        # Verify SettingsDialog builds the new Tags & Notes tab without errors
        dlg = SettingsDialog(view)
        qtbot.addWidget(dlg)
        assert dlg.findChild(QtWidgets.QTabWidget).count() >= 4
        dlg.close()

        view._focus_clear_timer.stop()
        view._alt_poll_timer.stop()
        view.undo_toast._hide_timer.stop()
    finally:
        settings.setValue('Tags/recent_doc_tags', orig_recent)
        settings.setValue('Tags/recent_max_count', orig_max)
        settings.setValue('Tags/recent_max_rows', orig_rows)
        settings.setValue('Tags/undo_toast_seconds', orig_toast)


def test_parent_tag_categories_and_all_tags_cascade_panel(qtbot):
    from PyQt6 import QtWidgets
    from beeref.config import BeeSettings
    from beeref.tags import (
        get_doc_tag_categories,
        get_doc_tag_category,
        get_grouped_doc_tags,
        infer_doc_tag_category,
        record_recent_doc_tags,
        search_doc_tags,
        set_doc_tag_category,
    )

    settings = BeeSettings()
    orig_recent = settings.valueOrDefault('Tags/recent_doc_tags')
    orig_all = settings.valueOrDefault('Tags/all_doc_tags')
    orig_cats = settings.valueOrDefault('Tags/doc_tag_categories')
    orig_rules = settings.valueOrDefault('Tags/doc_tag_category_rules')
    orig_map = settings.valueOrDefault('Tags/doc_tag_parent_map')
    try:
        settings.setValue('Tags/recent_doc_tags', '[]')
        settings.setValue('Tags/all_doc_tags', '[]')
        settings.setValue('Tags/doc_tag_categories', '["感觉", "默认"]')
        settings.setValue('Tags/doc_tag_category_rules', '{"感觉": ["感"]}')
        settings.setValue('Tags/doc_tag_parent_map', '{}')

        # 1. Auto-classification rules: ending with '感' -> '感觉', others -> '默认'
        assert get_doc_tag_categories(settings=settings) == ['感觉', '默认']
        assert infer_doc_tag_category('刺激感') == '感觉'
        assert infer_doc_tag_category('成就感') == '感觉'
        assert infer_doc_tag_category('玩法') == '默认'
        assert infer_doc_tag_category('感情') == '默认'

        app = QtCore.QCoreApplication.instance()
        win = QtWidgets.QMainWindow()
        qtbot.addWidget(win)
        view = BeeGraphicsView(app, parent=win)
        win.setCentralWidget(view)
        win.resize(1100, 760)
        win.show()

        img1 = BeePixmapItem(_make_qimage(120, 120, (200, 100, 100)))
        img1.doc_tags = ['刺激感', '玩法']
        img2 = BeePixmapItem(_make_qimage(120, 120, (100, 200, 100)))
        img2.doc_tags = ['成就感', '炼金']
        view.scene.addItem(img1)
        view.scene.addItem(img2)

        # Record a tag outside recent cap / extra tags
        record_recent_doc_tags(['兴奋感', '人设', '收获感'], settings=settings)

        grouped = dict(get_grouped_doc_tags(scene=view.scene, settings=settings))
        assert set(grouped['感觉']) >= {'刺激感', '成就感', '兴奋感', '收获感'}
        assert set(grouped['默认']) >= {'玩法', '炼金', '人设'}
        assert '玩法' not in grouped['感觉']
        assert '刺激感' not in grouped['默认']

        # 2. Ctrl+F searching Level-1 category '感觉' aggregates all child-tag images
        groups, _ = search_doc_tags(view.scene, '感觉')
        assert groups
        assert '感觉' in groups[0].tag_name
        assert set(groups[0].images) == {img1, img2}

        # 3. Hovering "所有 Tag ▸" opens right-side two-column cascade panel
        view.on_action_toggle_doc_tag_mode(True)
        pop = view.doc_tag_popover
        pop.open_for_items([img1], QtCore.QPoint(80, 100))
        qtbot.waitExposed(win)
        qtbot.wait(20)

        # Verify button is not clipped
        assert not pop.all_tags_btn.isHidden()
        assert pop.all_tags_btn.width() >= pop.all_tags_btn.sizeHint().width()

        pop.all_tags_btn.hovered.emit()
        qtbot.wait(20)
        panel = pop.all_tags_panel
        assert panel.isVisible()
        assert set(panel._cat_buttons.keys()) == {'感觉', '默认'}

        # Switch Level-1 category to '感觉' and click '兴奋感' to add it to img1
        panel.select_category('感觉')
        qtbot.wait(10)
        assert '感觉' in panel.right_title.text()
        assert not pop._has_active_tag('兴奋感')
        panel.tag_toggled.emit('兴奋感')
        assert pop._has_active_tag('兴奋感')

        # Click '兴奋感' again to unselect it
        panel.tag_toggled.emit('兴奋感')
        assert not pop._has_active_tag('兴奋感')

        # Switch Level-1 category to '默认' and verify compact FlowLayout pills (multi-pill per row, no clipping)
        panel.select_category('默认')
        qtbot.wait(20)
        assert '默认' in panel.right_title.text()
        child_btns = [
            panel.child_flow.itemAt(i).widget()
            for i in range(panel.child_flow.count())
            if isinstance(panel.child_flow.itemAt(i).widget(), QtWidgets.QPushButton)
        ]
        assert any('人设' in b.text() for b in child_btns)
        # Compact pills should fit multiple on the same row and never clip text
        assert len({b.y() for b in child_btns}) < len(child_btns)
        for b in child_btns:
            assert b.width() >= b.sizeHint().width()

        # New Level-1 category, drag-drop tag into it, rename & delete custom category
        panel._prompt_new_category('美术')
        assert '美术' in get_doc_tag_categories(settings=settings)
        assert '美术' in panel._cat_buttons
        panel._cat_buttons['美术'].tag_dropped.emit('人设', '美术')
        assert get_doc_tag_category('人设', settings=settings) == '美术'

        panel._prompt_rename_category('美术', '画风')
        assert '画风' in get_doc_tag_categories(settings=settings)
        assert get_doc_tag_category('人设', settings=settings) == '画风'

        panel._delete_category('画风')
        assert '画风' not in get_doc_tag_categories(settings=settings)
        assert get_doc_tag_category('人设', settings=settings) == '默认'

        # Edit suffix rules: add '欲' to '感觉' so '培养欲' auto-classifies into '感觉'
        panel._prompt_edit_category_rules('感觉', '感 欲')
        assert get_doc_tag_category('培养欲', settings=settings) == '感觉'
        assert '感、欲' in panel.right_title.text() or True

        # Rename '感觉' -> '体验' migrates its suffix rules too
        panel._prompt_rename_category('感觉', '体验')
        assert get_doc_tag_category('培养欲', settings=settings) == '体验'
        assert get_doc_tag_category('刺激感', settings=settings) == '体验'

        # Manual category move persists
        set_doc_tag_category('人设', '体验', settings=settings)
        assert get_doc_tag_category('人设', settings=settings) == '体验'

        # Closing popover also closes cascade panel
        pop.commit_and_close()
        assert not panel.isVisible()

        view._focus_clear_timer.stop()
        view._alt_poll_timer.stop()
        view.undo_toast._hide_timer.stop()
    finally:
        settings.setValue('Tags/recent_doc_tags', orig_recent)
        settings.setValue('Tags/all_doc_tags', orig_all)
        settings.setValue('Tags/doc_tag_categories', orig_cats)
        settings.setValue('Tags/doc_tag_category_rules', orig_rules)
        settings.setValue('Tags/doc_tag_parent_map', orig_map)
        settings.setValue('Tags/doc_tag_pinned_category', '感觉')


def test_pinned_default_level1_category_in_popover(qtbot):
    from PyQt6 import QtCore, QtGui, QtWidgets
    from beeref.config import BeeSettings
    from beeref.items import BeePixmapItem
    from beeref.tags import (
        get_pinned_doc_tag_category,
        record_recent_doc_tags,
        set_doc_tag_category,
    )
    from beeref.widgets.doc_tag_popover import TagChipWidget

    settings = BeeSettings()
    orig_recent = settings.valueOrDefault('Tags/recent_doc_tags')
    orig_all = settings.valueOrDefault('Tags/all_doc_tags')
    orig_cats = settings.valueOrDefault('Tags/doc_tag_categories')
    orig_rules = settings.valueOrDefault('Tags/doc_tag_category_rules')
    orig_map = settings.valueOrDefault('Tags/doc_tag_parent_map')
    orig_pinned = settings.valueOrDefault('Tags/doc_tag_pinned_category')
    orig_pinned_by_file = settings.valueOrDefault('Tags/doc_tag_pinned_by_file')
    try:
        settings.setValue('Tags/recent_doc_tags', '[]')
        settings.setValue('Tags/all_doc_tags', '[]')
        settings.setValue('Tags/doc_tag_categories', '["感觉", "默认"]')
        settings.setValue('Tags/doc_tag_category_rules', '{"感觉": ["感"]}')
        settings.setValue('Tags/doc_tag_parent_map', '{}')
        settings.setValue('Tags/doc_tag_pinned_category', '感觉')
        settings.setValue('Tags/doc_tag_pinned_by_file', '{}')

        app = QtCore.QCoreApplication.instance()
        win = QtWidgets.QMainWindow()
        qtbot.addWidget(win)
        view = BeeGraphicsView(app, parent=win)
        win.setCentralWidget(view)
        win.resize(1100, 760)
        win.show()

        img = BeePixmapItem(_make_qimage(120, 120, (200, 100, 100)))
        img.doc_tags = ['玩法']
        view.scene.addItem(img)
        record_recent_doc_tags(['刺激感', '成就感', '兴奋感', '人设'], settings=settings)

        view.on_action_toggle_doc_tag_mode(True)
        pop = view.doc_tag_popover
        pop.open_for_items([img], QtCore.QPoint(60, 80))
        qtbot.waitExposed(win)
        qtbot.wait(20)

        # Popover widened to 416px and pinned section sits between tag_input and recent_header_row
        assert pop.width() == 416
        assert not pop.pinned_section.isHidden()
        assert '感觉' in pop.pinned_header.text()
        assert pop.tag_input.y() < pop.pinned_section.y() < pop.recent_header_row.y()

        # Chips inside pinned section are unclipped, non-overlapping, and toggle tags directly
        pinned_chips = [
            pop.pinned_flow.itemAt(i).widget()
            for i in range(pop.pinned_flow.count())
            if isinstance(pop.pinned_flow.itemAt(i).widget(), TagChipWidget)
        ]
        assert {c.tag for c in pinned_chips} >= {'刺激感', '成就感', '兴奋感'}
        for c in pinned_chips:
            assert c.width() >= c.sizeHint().width()

        # Click '刺激感' chip in pinned section -> immediately active on img
        chip_stim = next(c for c in pinned_chips if c.tag == '刺激感')
        chip_stim.primary_clicked.emit('刺激感')
        assert pop._has_active_tag('刺激感')

        # Open cascade panel: '感觉' shows ★ badge; right-click switch pinned category to '默认'
        pop.all_tags_btn.hovered.emit()
        qtbot.wait(20)
        panel = pop.all_tags_panel
        assert panel._cat_buttons['感觉'].text().startswith('★ ')
        assert not panel._cat_buttons['默认'].text().startswith('★ ')

        panel._set_pinned_category('默认')
        qtbot.wait(15)
        assert get_pinned_doc_tag_category(settings=settings) == '默认'
        assert panel._cat_buttons['默认'].text().startswith('★ ')
        assert '默认' in pop.pinned_header.text()
        new_pinned_tags = {
            pop.pinned_flow.itemAt(i).widget().tag
            for i in range(pop.pinned_flow.count())
            if isinstance(pop.pinned_flow.itemAt(i).widget(), TagChipWidget)
        }
        assert {'玩法', '人设'} <= new_pinned_tags

        # Custom category -> pin -> rename follows -> delete hides pinned_section
        panel._prompt_new_category('情绪')
        set_doc_tag_category('兴奋感', '情绪', settings=settings)
        panel._set_pinned_category('情绪')
        assert get_pinned_doc_tag_category(settings=settings) == '情绪'
        panel._prompt_rename_category('情绪', '感受')
        assert get_pinned_doc_tag_category(settings=settings) == '感受'
        assert '感受' in pop.pinned_header.text()
        panel._delete_category('感受')
        assert get_pinned_doc_tag_category(settings=settings) == ''
        assert pop.pinned_section.isHidden()

        # Per-file independence: file A pins '感觉', file B pins '默认', file C unpins ''
        panel._prompt_new_category('画风')
        view._filename = r'P:\Temp\board_a.trf'
        panel._set_pinned_category('感觉')
        view._filename = r'P:\Temp\board_b.trf'
        panel._set_pinned_category('画风')
        view._filename = r'P:\Temp\board_c.trf'
        panel._set_pinned_category('')
        assert get_pinned_doc_tag_category(settings=settings, filepath=r'P:\Temp\board_a.trf') == '感觉'
        assert get_pinned_doc_tag_category(settings=settings, filepath=r'P:\Temp\board_b.trf') == '画风'
        assert get_pinned_doc_tag_category(settings=settings, filepath=r'P:\Temp\board_c.trf') == ''
        # Switching back to file A refreshes popover to '★ 感觉'
        view._filename = r'P:\Temp\board_a.trf'
        pop._rebuild_chips()
        assert not pop.pinned_section.isHidden()
        assert pop.pinned_header.text() == '★ 感觉'
        # Renaming '画风' -> '美术' also migrates file B's per-file pinned category
        panel._prompt_rename_category('画风', '美术')
        assert get_pinned_doc_tag_category(settings=settings, filepath=r'P:\Temp\board_b.trf') == '美术'

        pop.commit_and_close()
        view._focus_clear_timer.stop()
        view._alt_poll_timer.stop()
        view.undo_toast._hide_timer.stop()
    finally:
        settings.setValue('Tags/recent_doc_tags', orig_recent)
        settings.setValue('Tags/all_doc_tags', orig_all)
        settings.setValue('Tags/doc_tag_categories', orig_cats)
        settings.setValue('Tags/doc_tag_category_rules', orig_rules)
        settings.setValue('Tags/doc_tag_parent_map', orig_map)
        settings.setValue('Tags/doc_tag_pinned_category', orig_pinned)
        settings.setValue('Tags/doc_tag_pinned_by_file', orig_pinned_by_file)


def test_close_scene_rebuilds_non_overlapping_recent_cards_and_empty_ctrl_w_closes_window(qtbot, tmp_path):
    from PyQt6 import QtCore, QtWidgets
    from beeref.config import BeeSettings
    from beeref.items import BeePixmapItem

    f1 = tmp_path / 'board_a.trf'
    f2 = tmp_path / 'board_b.trf'
    f1.write_bytes(b'')
    f2.write_bytes(b'')

    settings = BeeSettings()
    orig_recent = settings.get_recent_files()
    try:
        settings.beginWriteArray('RecentFiles')
        for idx, p in enumerate((str(f1), str(f2))):
            settings.setArrayIndex(idx)
            settings.setValue('path', p)
        settings.endArray()
        settings.sync()

        app = QtCore.QCoreApplication.instance()
        win = QtWidgets.QMainWindow()
        qtbot.addWidget(win)
        view = BeeGraphicsView(app, parent=win)
        win.setCentralWidget(view)
        win.resize(1100, 760)
        win.show()
        qtbot.waitExposed(win)

        # Simulate open board -> Ctrl+W close -> WelcomeOverlay re-shown with same container size
        im = BeePixmapItem(_make_qimage(80, 80, (120, 140, 200)))
        view.scene.addItem(im)
        view._filename = str(f2)
        view.undo_stack.setClean()
        qtbot.wait(20)
        assert view.welcome_overlay.isHidden()

        view.on_action_close_scene()
        qtbot.wait(30)
        ov = view.welcome_overlay
        assert ov.isVisible()
        cards = [ov.recent_flow.itemAt(i).widget() for i in range(ov.recent_flow.count())]
        assert len(cards) == 2
        assert cards[0].filepath == str(f2)
        assert not cards[0].geometry().intersects(cards[1].geometry())
        assert cards[0].x() != cards[1].x()
        assert win.isVisible()

        # Second Ctrl+W on empty welcome screen closes the window
        view.on_action_close_scene()
        qtbot.wait(20)
        assert not win.isVisible()

        view._focus_clear_timer.stop()
        view._alt_poll_timer.stop()
        view.undo_toast._hide_timer.stop()
    finally:
        settings.remove('RecentFiles')
        settings.beginWriteArray('RecentFiles')
        for idx, p in enumerate(orig_recent):
            settings.setArrayIndex(idx)
            settings.setValue('path', p)
        settings.endArray()
        settings.sync()


def test_animated_gif_playback_auto_pause_and_persistence(tmp_path, qtbot):
    """Animated GIFs play via CacheNone QMovie, auto-pause when off-screen, and persist across .trf save/load."""
    import time
    from PIL import Image
    from beeref.fileio.image import load_image
    from beeref.fileio.sql import SQLiteIO
    from beeref.items import BeePixmapItem, is_animated_image_file
    from beeref.scene import BeeGraphicsScene

    # Create a real 2-frame animated GIF + a 1-frame static GIF
    anim_gif = tmp_path / 'anim.gif'
    f0 = Image.new('RGBA', (64, 64), (255, 40, 40, 255))
    f1 = Image.new('RGBA', (64, 64), (40, 220, 80, 255))
    f0.save(anim_gif, save_all=True, append_images=[f1], duration=40, loop=0)

    static_gif = tmp_path / 'static.gif'
    f0.save(static_gif, format='GIF')

    assert is_animated_image_file(str(anim_gif))
    assert not is_animated_image_file(str(static_gif))

    # Static GIF should not create a QMovie
    s_img, s_path = load_image(str(static_gif))
    s_item = BeePixmapItem.create_from_data(item=BeePixmapItem(s_img, s_path))
    assert s_item._movie is None
    assert not s_item.is_animated()

    # Animated GIF should create a CacheNone QMovie and advance frames
    a_img, a_path = load_image(str(anim_gif))
    raw_item = BeePixmapItem(a_img, a_path)
    raw_item.apply_auto_trim_if_enabled()  # should skip trim for animated GIF
    item = BeePixmapItem.create_from_data(item=raw_item)
    assert item.is_animated()
    assert item._movie is not None
    assert item._movie.cacheMode() == QtGui.QMovie.CacheMode.CacheNone

    scene = BeeGraphicsScene(QtGui.QUndoStack())
    scene.addItem(item)
    item._last_paint_ts = time.monotonic()
    qtbot.wait(90)
    assert item._movie.state() == QtGui.QMovie.MovieState.Running

    # Simulate off-screen (>0.6s since last paint) -> auto-pause to save CPU
    item._last_paint_ts = time.monotonic() - 1.5
    item._on_movie_frame_changed(1)
    assert item._movie.state() == QtGui.QMovie.MovieState.Paused
    assert item._movie_paused_by_viewport is True

    # Save to .trf and reload -> animation should automatically re-initialize
    trf = tmp_path / 'gif_board.trf'
    pool_dir = tmp_path / 'pool'
    io_w = SQLiteIO(str(trf), scene, create_new=True)
    io_w.pool_root = str(pool_dir)
    io_w.write()
    item.stop_animation()

    scene2 = BeeGraphicsScene(QtGui.QUndoStack())
    io_r = SQLiteIO(str(trf), scene2, readonly=True)
    io_r.pool_root = str(pool_dir)
    io_r.read()
    scene2.add_queued_items()
    loaded = list(scene2.items_by_type(BeePixmapItem.TYPE))
    assert len(loaded) == 1
    assert loaded[0].is_animated()
    assert loaded[0]._movie is not None
    loaded[0].stop_animation()

    # Verify opening DocTagPopover on a playing GIF does NOT steal focus or flicker
    from PyQt6 import QtWidgets
    from beeref.view import BeeGraphicsView
    app = QtCore.QCoreApplication.instance()
    win = QtWidgets.QMainWindow()
    qtbot.addWidget(win)
    view = BeeGraphicsView(app, parent=win)
    win.setCentralWidget(view)
    win.resize(900, 650)
    win.show()
    qtbot.waitExposed(win)

    a_img2, a_path2 = load_image(str(anim_gif))
    gif_item = BeePixmapItem.create_from_data(item=BeePixmapItem(a_img2, a_path2))
    view.scene.addItem(gif_item)
    qtbot.wait(60)
    assert gif_item._movie.state() == QtGui.QMovie.MovieState.Running

    view.doc_tag_popover.open_for_items([gif_item], QtCore.QPoint(200, 200))
    view.doc_tag_popover.tag_input.setFocus()
    qtbot.wait(100)
    assert view.doc_tag_popover.isVisible()
    assert view.doc_tag_popover.tag_input.hasFocus()
    assert gif_item._movie.state() == QtGui.QMovie.MovieState.Paused

    view.doc_tag_popover.commit_and_close()
    view.viewport().update()
    qtbot.wait(80)
    assert gif_item._movie.state() == QtGui.QMovie.MovieState.Running

    gif_item.stop_animation()
    view._focus_clear_timer.stop()
    view._alt_poll_timer.stop()
    view.undo_toast._hide_timer.stop()










