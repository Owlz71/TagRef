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

from PyQt6 import QtCore, QtGui


class InsertItems(QtGui.QUndoCommand):

    def __init__(self, scene, items, position=None, ignore_first_redo=False):
        super().__init__('Insert items')
        self.scene = scene
        self.items = items
        self.position = position
        self.ignore_first_redo = ignore_first_redo

    def redo(self):
        if self.ignore_first_redo:
            self.ignore_first_redo = False
            return

        self.scene.deselect_all_items()
        if self.position:
            self.old_positions = []
            rect = self.scene.itemsBoundingRect(items=self.items)
            for item in self.items:
                self.old_positions.append(item.pos())
                item.setPos(item.pos() + self.position - rect.center())
        for item in self.items:
            self.scene.addItem(item)
            item.setSelected(True)
            item.bring_to_front()

    def undo(self):
        self.scene.deselect_all_items()
        for item in self.items:
            self.scene.removeItem(item)
        if self.position:
            for item, pos in zip(self.items, self.old_positions):
                item.setPos(pos)


class DeleteItems(QtGui.QUndoCommand):
    def __init__(self, scene, items):
        super().__init__('Delete items')
        self.scene = scene
        self.items = items

    def redo(self):
        for item in self.items:
            self.scene.removeItem(item)

    def undo(self):
        self.scene.deselect_all_items()
        for item in self.items:
            item.setSelected(True)
            self.scene.addItem(item)


class MoveItemsBy(QtGui.QUndoCommand):

    def __init__(self, items, delta, ignore_first_redo=False):
        super().__init__('Move items')
        self.items = items
        self.delta = delta
        self.ignore_first_redo = ignore_first_redo

    def redo(self):
        if self.ignore_first_redo:
            self.ignore_first_redo = False
            return
        for item in self.items:
            item.moveBy(self.delta.x(), self.delta.y())

    def undo(self):
        for item in self.items:
            item.moveBy(-self.delta.x(), -self.delta.y())


class ScaleItemsBy(QtGui.QUndoCommand):
    """Scale items by a given factor around the given anchor."""

    def __init__(self, items, factor, anchor, ignore_first_redo=False):
        super().__init__('Scale items')
        self.ignore_first_redo = ignore_first_redo
        self.items = items
        self.factor = factor
        self.anchor = anchor

    def redo(self):
        if self.ignore_first_redo:
            self.ignore_first_redo = False
            return
        for item in self.items:
            item.setScale(item.scale() * self.factor,
                          item.mapFromScene(self.anchor))

    def undo(self):
        for item in self.items:
            item.setScale(item.scale() / self.factor,
                          item.mapFromScene(self.anchor))


class RotateItemsBy(QtGui.QUndoCommand):
    """Rotate items by a given delta around the given anchor."""

    def __init__(self, items, delta, anchor, ignore_first_redo=False):
        super().__init__('Rotate items')
        self.ignore_first_redo = ignore_first_redo
        self.items = items
        self.delta = delta
        self.anchor = anchor

    def redo(self):
        if self.ignore_first_redo:
            self.ignore_first_redo = False
            return
        for item in self.items:
            item.setRotation(
                item.rotation() + self.delta * item.flip(),
                item.mapFromScene(self.anchor))

    def undo(self):
        for item in self.items:
            item.setRotation(item.rotation() - self.delta * item.flip(),
                             item.mapFromScene(self.anchor))


class NormalizeItems(QtGui.QUndoCommand):

    def __init__(self, items, scale_factors):
        super().__init__('Normalize items')
        self.items = items
        self.scale_factors = scale_factors

    def redo(self):
        self.old_scale_factors = []
        for item, factor in zip(self.items, self.scale_factors):
            self.old_scale_factors.append(item.scale())
            item.setScale(item.scale() * factor, item.center)

    def undo(self):
        for item, factor in zip(self.items, self.old_scale_factors):
            item.setScale(factor, item.center)


class FlipItems(QtGui.QUndoCommand):

    def __init__(self, items, anchor, vertical):
        super().__init__('Flip items')
        self.items = items
        self.anchor = anchor
        self.vertical = vertical

    def redo(self):
        for item in self.items:
            item.do_flip(self.vertical, item.mapFromScene(self.anchor))

    def undo(self):
        self.redo()


class ResetScale(QtGui.QUndoCommand):

    def __init__(self, items):
        super().__init__('Reset Scale')
        self.items = items

    def redo(self):
        self.old_scale_factors = []
        for item in self.items:
            self.old_scale_factors.append(item.scale())
            item.setScale(1, anchor=item.center)

    def undo(self):
        for item, scale_factor in zip(self.items, self.old_scale_factors):
            item.setScale(scale_factor, anchor=item.center)


class ResetRotation(QtGui.QUndoCommand):

    def __init__(self, items):
        super().__init__('Reset Rotation')
        self.items = items

    def redo(self):
        self.old_rotations = []
        for item in self.items:
            self.old_rotations.append(item.rotation())
            item.setRotation(0, anchor=item.center)

    def undo(self):
        for item, rotation in zip(self.items, self.old_rotations):
            item.setRotation(rotation, anchor=item.center)


class ResetFlip(QtGui.QUndoCommand):

    def __init__(self, items):
        super().__init__('Reset Flip')
        self.items = items

    def redo(self):
        self.old_flips = []
        for item in self.items:
            self.old_flips.append(item.flip())
            if item.flip() == -1:
                item.do_flip(anchor=item.center)

    def undo(self):
        for item, flip in zip(self.items, self.old_flips):
            if flip == -1:
                item.do_flip(anchor=item.center)


class ResetCrop(QtGui.QUndoCommand):

    def __init__(self, items):
        super().__init__('Reset Crop')
        self.items = [item for item in items if item.is_image]

    def redo(self):
        self.old_crops = []
        for item in self.items:
            self.old_crops.append(item.crop)
            item.reset_crop()

    def undo(self):
        for item, crop in zip(self.items, self.old_crops):
            item.crop = crop


class ResetTransforms(QtGui.QUndoCommand):

    def __init__(self, items):
        super().__init__('Reset All Transformations')
        self.items = items

    def redo(self):
        self.old_values = []
        for item in self.items:
            values = {
                'scale': item.scale(),
                'rotation': item.rotation(),
                'flip': item.flip(),
            }
            if item.is_image:
                values['crop'] = item.crop
                item.reset_crop()
            self.old_values.append(values)

            item.setScale(1, anchor=item.center)
            item.setRotation(0, anchor=item.center)
            if item.flip() == -1:
                item.do_flip(anchor=item.center)

    def undo(self):
        for item, old in zip(self.items, self.old_values):
            item.setScale(old['scale'], anchor=item.center)
            item.setRotation(old['rotation'], anchor=item.center)
            if old['flip'] == -1:
                item.do_flip(anchor=item.center)
            if item.is_image:
                item.crop = old['crop']


class ArrangeItems(QtGui.QUndoCommand):

    def __init__(self, scene, items, positions):
        super().__init__('Arrange items')
        self.scene = scene
        self.items = items
        self.positions = positions

    def redo(self):
        self.old_positions = []
        for item, pos in zip(self.items, self.positions):
            self.old_positions.append(item.pos())
            orig_topleft = item.mapToScene(QtCore.QPointF(0, 0))
            rect_topleft = self.scene.itemsBoundingRect(
                items=[item]).topLeft()
            item.setPos(pos + orig_topleft - rect_topleft)

    def undo(self):
        for item, pos in zip(self.items, self.old_positions):
            item.setPos(pos)


class CropItem(QtGui.QUndoCommand):
    def __init__(self, item, crop):
        super().__init__('Crop item')
        self.item = item
        self.crop = crop

    def redo(self):
        self.old_crop = self.item.crop
        self.item.crop = self.crop

    def undo(self):
        self.item.crop = self.old_crop


class ChangeText(QtGui.QUndoCommand):

    def __init__(self, item, new_text, old_text):
        super().__init__('Change text')
        self.item = item
        self.new_text = new_text
        self.old_text = old_text

    def redo(self):
        self.item.setPlainText(self.new_text)

    def undo(self):
        self.item.setPlainText(self.old_text)


class ChangeOpacity(QtGui.QUndoCommand):
    """Change opacity on images."""

    def __init__(self, items, opacity, ignore_first_redo=False):
        super().__init__('Change Opacity')
        self.ignore_first_redo = ignore_first_redo
        self.items = list(filter(lambda item: item.is_image, items))
        self.opacity = opacity
        self.old_opacities = [item.opacity() for item in items]

    def redo(self):
        if self.ignore_first_redo:
            self.ignore_first_redo = False
            return

        for item in self.items:
            item.setOpacity(self.opacity)

    def undo(self):
        for item, opacity in zip(self.items, self.old_opacities):
            item.setOpacity(opacity)


class ToggleGrayscale(QtGui.QUndoCommand):
    """Toggle grayscale mode on images."""

    def __init__(self, items, grayscale):
        super().__init__('Toggle Grayscale')
        self.items = list(filter(lambda item: item.is_image, items))
        self.grayscale = grayscale
        self.old_grayscales = [item.grayscale for item in items]

    def redo(self):
        for item in self.items:
            item.grayscale = self.grayscale

    def undo(self):
        for item, grayscale in zip(self.items, self.old_grayscales):
            item.grayscale = grayscale


class SetDocTagMetadata(QtGui.QUndoCommand):
    """Update per-image document tags/notes and optionally recent_doc_tags (Undo/Redo)."""

    def __init__(
        self,
        changes,
        old_recent=None,
        new_recent=None,
        old_all_tags=None,
        new_all_tags=None,
        settings=None,
        label='Edit Document Tags',
    ):
        """changes: list of (item, old_tags, new_tags, old_note, new_note)."""
        super().__init__(label)
        self.changes = [
            (item, list(ot), list(nt), str(on), str(nn))
            for item, ot, nt, on, nn in changes
        ]
        self.old_recent = list(old_recent) if old_recent is not None else None
        self.new_recent = list(new_recent) if new_recent is not None else None
        self.old_all_tags = list(old_all_tags) if old_all_tags is not None else None
        self.new_all_tags = list(new_all_tags) if new_all_tags is not None else None
        self.settings = settings

    def redo(self):
        for item, _, new_tags, _, new_note in self.changes:
            item.doc_tags = list(new_tags)
            item.doc_note = new_note
        if self.new_recent is not None:
            from beeref.tags import set_recent_doc_tags
            set_recent_doc_tags(self.new_recent, settings=self.settings)
        if self.new_all_tags is not None:
            from beeref.tags import _save_stored_all_doc_tags
            _save_stored_all_doc_tags(self.new_all_tags, settings=self.settings)

    def undo(self):
        for item, old_tags, _, old_note, _ in self.changes:
            item.doc_tags = list(old_tags)
            item.doc_note = old_note
        if self.old_recent is not None:
            from beeref.tags import set_recent_doc_tags
            set_recent_doc_tags(self.old_recent, settings=self.settings)
        if self.old_all_tags is not None:
            from beeref.tags import _save_stored_all_doc_tags
            _save_stored_all_doc_tags(self.old_all_tags, settings=self.settings)


class ReplacePixmap(QtGui.QUndoCommand):
    """Replace a BeePixmapItem's pixmap (e.g. after PixPin-style annotation).

    Automatically preserves the un-annotated original in `orig_source_path` /
    `orig_content_hash` so the user can restore the original image even after
    saving and reopening the .trf file.
    """

    def __init__(
        self,
        item,
        new_qimage: QtGui.QImage,
        restoring_original: bool = False,
        pool_root: str = None,
    ):
        super().__init__('Restore Original Image' if restoring_original else 'Annotate Image')
        self.item = item
        self.restoring_original = restoring_original
        self.old_pixmap = QtGui.QPixmap(item.pixmap())
        self.new_pixmap = QtGui.QPixmap.fromImage(new_qimage)
        self.old_crop = QtCore.QRectF(item.crop)
        self.old_source_path = item.source_path
        self.old_content_hash = item.content_hash
        self.old_storage_mode = item.storage_mode
        self.old_save_id = item.save_id
        self.old_orig_source_path = getattr(item, 'orig_source_path', None)
        self.old_orig_content_hash = getattr(item, 'orig_content_hash', None)

        if restoring_original:
            self.new_source_path = self.old_orig_source_path
            self.new_content_hash = self.old_orig_content_hash
            self.new_storage_mode = 'linked' if self.old_orig_source_path else (
                'pooled' if self.old_orig_content_hash else None
            )
            self.new_orig_source_path = None
            self.new_orig_content_hash = None
        else:
            # First time annotating this image -> record original backup hash/path
            orig_sp = self.old_orig_source_path or self.old_source_path
            orig_ch = self.old_orig_content_hash or self.old_content_hash
            if not orig_ch:
                try:
                    from beeref.fileio import asset_store
                    orig_ch = asset_store.store_pooled_image(
                        self.old_pixmap.toImage(), pool_root=pool_root
                    )
                except Exception:
                    orig_ch = None
            self.new_source_path = None
            self.new_content_hash = None
            self.new_storage_mode = None
            self.new_orig_source_path = orig_sp
            self.new_orig_content_hash = orig_ch

    def _apply(
        self, pm, source_path, content_hash, storage_mode, save_id,
        orig_source_path, orig_content_hash,
    ):
        was_gray = self.item.grayscale
        self.item.setPixmap(pm)
        self.item.crop = QtCore.QRectF(self.old_crop)
        self.item.source_path = source_path
        self.item.content_hash = content_hash
        self.item.storage_mode = storage_mode
        self.item.save_id = save_id
        self.item.orig_source_path = orig_source_path
        self.item.orig_content_hash = orig_content_hash
        if was_gray:
            self.item.grayscale = True
        self.item.update()

    def redo(self):
        self._apply(
            self.new_pixmap,
            self.new_source_path,
            self.new_content_hash,
            self.new_storage_mode,
            None,
            self.new_orig_source_path,
            self.new_orig_content_hash,
        )

    def undo(self):
        self._apply(
            self.old_pixmap,
            self.old_source_path,
            self.old_content_hash,
            self.old_storage_mode,
            self.old_save_id,
            self.old_orig_source_path,
            self.old_orig_content_hash,
        )
