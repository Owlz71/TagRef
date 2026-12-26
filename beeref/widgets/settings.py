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
import logging

from PyQt6 import QtWidgets
from PyQt6.QtCore import Qt

from beeref import constants
from beeref.config import BeeSettings, settings_events
from beeref.i18n import tr_ui


logger = logging.getLogger(__name__)


class GroupBase(QtWidgets.QGroupBox):
    TITLE = None
    HELPTEXT = None
    KEY = None

    def __init__(self):
        super().__init__()
        self.settings = BeeSettings()
        self.update_title()
        self.layout = QtWidgets.QVBoxLayout()
        self.setLayout(self.layout)
        settings_events.restore_defaults.connect(self.on_restore_defaults)

        if self.HELPTEXT:
            helptxt = QtWidgets.QLabel(tr_ui(self.HELPTEXT))
            helptxt.setWordWrap(True)
            self.layout.addWidget(helptxt)

    def update_title(self):
        title = [tr_ui(self.TITLE)]
        if self.settings.value_changed(self.KEY):
            title.append(constants.CHANGED_SYMBOL)
        self.setTitle(' '.join(title))

    def on_value_changed(self, value):
        if self.ignore_value_changed:
            return

        value = self.convert_value_from_qt(value)
        if value != self.settings.valueOrDefault(self.KEY):
            logger.debug(f'Setting {self.KEY} changed to: {value}')
            self.settings.setValue(self.KEY, value)
            self.update_title()

    def convert_value_from_qt(self, value):
        return value

    def on_restore_defaults(self):
        new_value = self.settings.valueOrDefault(self.KEY)
        self.ignore_value_changed = True
        self.set_value(new_value)
        self.ignore_value_changed = False
        self.update_title()


class RadioGroup(GroupBase):
    OPTIONS = None

    def __init__(self):
        super().__init__()

        self.ignore_value_changed = True
        self.buttons = {}
        for (value, label, helptext) in self.OPTIONS:
            btn = QtWidgets.QRadioButton(tr_ui(label))
            self.buttons[value] = btn
            btn.setToolTip(tr_ui(helptext))
            btn.toggled.connect(partial(self.on_value_changed, value=value))
            if value == self.settings.valueOrDefault(self.KEY):
                btn.setChecked(True)
            self.layout.addWidget(btn)

        self.ignore_value_changed = False
        self.layout.addStretch(100)

    def set_value(self, value):
        for old_value, btn in self.buttons.items():
            btn.setChecked(old_value == value)


class IntegerGroup(GroupBase):
    MIN = None
    MAX = None

    def __init__(self):
        super().__init__()
        self.input = QtWidgets.QSpinBox()
        self.input.setRange(self.MIN, self.MAX)
        self.set_value(self.settings.valueOrDefault(self.KEY))
        self.input.valueChanged.connect(self.on_value_changed)
        self.layout.addWidget(self.input)
        self.layout.addStretch(100)
        self.ignore_value_changed = False

    def set_value(self, value):
        self.input.setValue(value)


class FloatGroup(GroupBase):
    MIN = 0.0
    MAX = 50.0
    STEP = 0.5
    DECIMALS = 1
    SUFFIX = ''

    def __init__(self):
        super().__init__()
        self.input = QtWidgets.QDoubleSpinBox()
        self.input.setDecimals(self.DECIMALS)
        self.input.setSingleStep(self.STEP)
        self.input.setRange(self.MIN, self.MAX)
        if self.SUFFIX:
            self.input.setSuffix(self.SUFFIX)
        self.set_value(float(self.settings.valueOrDefault(self.KEY)))
        self.input.valueChanged.connect(self.on_value_changed)
        self.layout.addWidget(self.input)
        self.layout.addStretch(100)
        self.ignore_value_changed = False

    def set_value(self, value):
        self.input.setValue(float(value))


class SingleCheckboxGroup(GroupBase):
    LABEL = None

    def __init__(self):
        super().__init__()
        self.input = QtWidgets.QCheckBox(tr_ui(self.LABEL))
        self.set_value(self.settings.valueOrDefault(self.KEY))
        self.input.checkStateChanged.connect(self.on_value_changed)
        self.layout.addWidget(self.input)
        self.layout.addStretch(100)
        self.ignore_value_changed = False

    def set_value(self, value):
        self.input.setChecked(value)

    def convert_value_from_qt(self, value):
        return value == Qt.CheckState.Checked


class ArrangeDefaultWidget(RadioGroup):
    TITLE = 'Default Arrange Method:'
    HELPTEXT = ('How images are arranged when inserted in batch')
    KEY = 'Items/arrange_default'
    OPTIONS = (
        ('optimal', 'Optimal', 'Arrange Optimal'),
        ('horizontal', 'Horizontal (by filename)',
         'Arrange Horizontal (by filename)'),
        ('vertical', 'Vertical (by filename)',
         'Arrange Vertical (by filename)'),
        ('square', 'Square (by filename)', 'Arrannge Square (by filename)'))


class ImageStorageFormatWidget(RadioGroup):
    TITLE = 'Image Storage Format:'
    HELPTEXT = ('How images are stored inside bee files.'
                ' Changes will only take effect on newly saved images.')
    KEY = 'Items/image_storage_format'
    OPTIONS = (
        ('best', 'Best Guess',
         ('Small images and images with alpha channel are stored as png,'
          ' everything else as jpg')),
        ('png', 'Always PNG', 'Lossless, but large bee file'),
        ('jpg', 'Always JPG',
         'Small bee file, but lossy and no transparency support'))


class ArrangeGapWidget(IntegerGroup):
    TITLE = 'Arrange Gap:'
    HELPTEXT = ('The gap between images when using arrange actions.')
    KEY = 'Items/arrange_gap'
    MIN = 0
    MAX = 200


class AllocationLimitWidget(IntegerGroup):
    TITLE = 'Maximum Image Size:'
    HELPTEXT = ('The maximum image size that can be loaded (in megabytes). '
                'Set to 0 for no limitation.')
    KEY = 'Items/image_allocation_limit'
    MIN = 0
    MAX = 10000


class LanguageWidget(RadioGroup):
    TITLE = 'Language / 语言:'
    HELPTEXT = 'Choose the interface language (applied immediately to menus).'
    KEY = 'General/language'
    OPTIONS = (
        ('zh_CN', '简体中文', '使用简体中文界面'),
        ('en', 'English', 'Use English interface'),
    )


class ImportMaxDimensionWidget(IntegerGroup):
    TITLE = 'Max Resolution (Long Edge, px):'
    HELPTEXT = (
        'Images pasted from clipboard/web exceeding this long edge are '
        'smoothly downscaled with Lanczos (0 = unlimited).')
    KEY = 'Import/max_dimension'
    MIN = 0
    MAX = 16000


class ImportSizeThresholdWidget(IntegerGroup):
    TITLE = 'Compression Size Threshold (KB):'
    HELPTEXT = (
        'Only apply compression preset when image exceeds this size in KB '
        '(0 = always apply).')
    KEY = 'Import/size_threshold_kb'
    MIN = 0
    MAX = 100000


class ImportMaxOutputMBWidget(FloatGroup):
    TITLE = 'Max Compressed Output Size (MB):'
    HELPTEXT = (
        'Cap each saved image in asset_pool to at most this many MB '
        '(0 = unlimited). Adaptively adjusts quality to stay sharp.')
    KEY = 'Import/max_output_mb'
    MIN = 0.0
    MAX = 50.0
    STEP = 0.5
    DECIMALS = 1
    SUFFIX = ' MB'


class ImportQualityPresetWidget(RadioGroup):
    TITLE = 'Compression Quality Preset:'
    HELPTEXT = 'Quality level used when saving pasted/imported images into asset_pool.'
    KEY = 'Import/quality_preset'
    OPTIONS = (
        ('ultra', 'Ultra HD (Recommended, WebP Q90)', 'WebP Q90'),
        ('high', 'High Balanced (WebP Q82)', 'WebP Q82'),
        ('compact', 'Compact (WebP Q70)', 'WebP Q70'),
        ('lossless', 'Lossless WebP (100% Pixel Exact)', 'Lossless WebP'),
    )


class ImportAutoTrimWidget(SingleCheckboxGroup):
    TITLE = 'Auto-Trim Transparent Borders on Import:'
    HELPTEXT = (
        'Automatically crop empty transparent margins on newly imported/pasted '
        'PNGs (non-destructive, can always restore via Crop).')
    LABEL = 'Auto-trim transparent borders'
    KEY = 'Import/auto_trim_transparent'


class AutoSaveOnCloseWidget(SingleCheckboxGroup):
    TITLE = 'Auto-save existing board on close:'
    HELPTEXT = 'Automatically save changes to the current .trf file when closing TagRef.'
    LABEL = 'Auto-save on close'
    KEY = 'Save/auto_save_on_close'


class ConfirmCloseUnsavedWidget(SingleCheckboxGroup):
    TITLE = 'Confirm when closing an unsaved file:'
    HELPTEXT = (
        'When about to close an unsaved file, should TagRef ask for '
        'confirmation?')
    LABEL = 'Confirm when closing'
    KEY = 'Save/confirm_close_unsaved'


class RecentTagsMaxCountWidget(IntegerGroup):
    TITLE = 'Recent Tags Max Count:'
    HELPTEXT = (
        'Maximum number of recently used document tags kept and shown in the '
        'popup (1-100).')
    KEY = 'Tags/recent_max_count'
    MIN = 1
    MAX = 100


class RecentTagsMaxRowsWidget(IntegerGroup):
    TITLE = 'Recent Tags Visible Rows (before scroll):'
    HELPTEXT = (
        'Maximum visible rows in the recent tags box; extra tags scroll '
        'inside it (1-12).')
    KEY = 'Tags/recent_max_rows'
    MIN = 1
    MAX = 12


class UndoToastSecondsWidget(IntegerGroup):
    TITLE = 'Undo Toast Duration (seconds):'
    HELPTEXT = (
        'How many seconds the clickable Undo popup stays visible after '
        'deleting a tag (1-15).')
    KEY = 'Tags/undo_toast_seconds'
    MIN = 1
    MAX = 15


class DefaultTagRadiusWidget(IntegerGroup):
    TITLE = 'Default Tag Proximity Radius (px):'
    HELPTEXT = (
        'Default adsorption radius used when creating new canvas Tags '
        '(120-50000).')
    KEY = 'Tags/default_radius'
    MIN = 120
    MAX = 50000


class CanvasTagIdleOpacityWidget(IntegerGroup):
    TITLE = 'Canvas Tag Idle Opacity (%):'
    HELPTEXT = (
        'Opacity of canvas Tags when Alt is not held '
        '(0 = hidden, 100 = always visible).')
    KEY = 'Tags/idle_opacity'
    MIN = 0
    MAX = 100


class DocNoteIdleOpacityWidget(IntegerGroup):
    TITLE = 'Document Note Idle Opacity (%):'
    HELPTEXT = (
        'Opacity of floating note caption above images before hovering the '
        'note text (0-100).')
    KEY = 'Tags/doc_note_opacity'
    MIN = 0
    MAX = 100


class DocNotePositionWidget(RadioGroup):
    TITLE = 'Document Note Position:'
    HELPTEXT = 'Where the floating note caption appears relative to the image.'
    KEY = 'Tags/doc_note_position'
    OPTIONS = (
        ('top_out', 'Outside Top', 'Outside Top'),
        ('bottom_out', 'Outside Bottom', 'Outside Bottom'),
        ('top_in', 'Inside Top', 'Inside Top'),
        ('bottom_in', 'Inside Bottom', 'Inside Bottom'),
    )


class SettingsDialog(QtWidgets.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(f'{constants.APPNAME} {tr_ui("Settings")}')
        tabs = QtWidgets.QTabWidget()

        # Miscellaneous (General + Language)
        misc = QtWidgets.QWidget()
        misc_layout = QtWidgets.QGridLayout()
        misc.setLayout(misc_layout)
        misc_layout.addWidget(LanguageWidget(), 0, 0)
        misc_layout.addWidget(AutoSaveOnCloseWidget(), 1, 0)
        misc_layout.addWidget(ConfirmCloseUnsavedWidget(), 2, 0)
        tabs.addTab(misc, tr_ui('&Miscellaneous'))

        # Images & Items
        items = QtWidgets.QWidget()
        items_layout = QtWidgets.QGridLayout()
        items.setLayout(items_layout)
        items_layout.addWidget(ImageStorageFormatWidget(), 0, 0)
        items_layout.addWidget(AllocationLimitWidget(), 0, 1)
        items_layout.addWidget(ArrangeGapWidget(), 1, 0)
        items_layout.addWidget(ArrangeDefaultWidget(), 1, 1)
        tabs.addTab(items, tr_ui('&Images && Arranging'))

        # Import & Compression rules
        imp = QtWidgets.QWidget()
        imp_layout = QtWidgets.QGridLayout()
        imp.setLayout(imp_layout)
        imp_layout.addWidget(ImportMaxDimensionWidget(), 0, 0)
        imp_layout.addWidget(ImportSizeThresholdWidget(), 0, 1)
        imp_layout.addWidget(ImportMaxOutputMBWidget(), 1, 0)
        imp_layout.addWidget(ImportQualityPresetWidget(), 1, 1)
        imp_layout.addWidget(ImportAutoTrimWidget(), 2, 0, 1, 2)
        tabs.addTab(imp, tr_ui('&Import && Compression'))

        # Tags & Notes rules
        tags_tab = QtWidgets.QWidget()
        tags_layout = QtWidgets.QGridLayout()
        tags_tab.setLayout(tags_layout)
        tags_layout.addWidget(RecentTagsMaxCountWidget(), 0, 0)
        tags_layout.addWidget(RecentTagsMaxRowsWidget(), 0, 1)
        tags_layout.addWidget(UndoToastSecondsWidget(), 1, 0)
        tags_layout.addWidget(DefaultTagRadiusWidget(), 1, 1)
        tags_layout.addWidget(CanvasTagIdleOpacityWidget(), 2, 0)
        tags_layout.addWidget(DocNoteIdleOpacityWidget(), 2, 1)
        tags_layout.addWidget(DocNotePositionWidget(), 3, 0, 1, 2)
        tabs.addTab(tags_tab, tr_ui('&Tags && Notes'))

        layout = QtWidgets.QVBoxLayout()
        self.setLayout(layout)
        layout.addWidget(tabs)

        # Bottom row of buttons
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close)
        close_btn = buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Close)
        if close_btn:
            close_btn.setText(tr_ui('Close'))
        buttons.rejected.connect(self.reject)
        reset_btn = QtWidgets.QPushButton(tr_ui('Restore Defaults'))
        reset_btn.setAutoDefault(False)
        reset_btn.clicked.connect(self.on_restore_defaults)
        buttons.addButton(reset_btn,
                          QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)

        layout.addWidget(buttons)
        self.show()

    def on_restore_defaults(self, *args, **kwargs):
        reply = QtWidgets.QMessageBox.question(
            self,
            'Restore defaults?',
            'Do you want to restore all settings to their default values?')

        if reply == QtWidgets.QMessageBox.StandardButton.Yes:
            BeeSettings().restore_defaults()
