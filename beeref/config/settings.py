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

import argparse
import logging
import os
import os.path

from PyQt6 import QtCore, QtGui

from beeref import constants


logger = logging.getLogger(__name__)


parser = argparse.ArgumentParser(
    description=f'{constants.APPNAME_FULL} {constants.VERSION}')
parser.add_argument(
    'filenames',
    nargs='*',
    default=None,
    help=('Bee file or images to open. '
          'If the first file is a bee file, it will be opened and all '
          'further files will be ignored. If the first argument isn\'t a '
          'bee file, all files will be treated as images and inserted as '
          'if opened with "Insert -> Images".'))
parser.add_argument(
    '--settings-dir',
    help='settings directory to use instead of default location')
parser.add_argument(
    '-l', '--loglevel',
    default='INFO',
    choices=list(logging._nameToLevel.keys()),
    help='log level for console output')
parser.add_argument(
    '--debug-boundingrects',
    default=False,
    action='store_true',
    help='draw item\'s bounding rects for debugging')
parser.add_argument(
    '--debug-shapes',
    default=False,
    action='store_true',
    help='draw item\'s mouse event shapes for debugging')
parser.add_argument(
    '--debug-handles',
    default=False,
    action='store_true',
    help='draw item\'s transform handle areas for debugging')
parser.add_argument(
    '--debug-raise-error',
    default='',
    help='immediately exit with given error message')


class CommandlineArgs:
    """Wrapper around argument parsing.

    Checking for unknown arguments is configurable so that it can be
    deliberately enabled from the main() function while ignored for
    other imports so that unit tests won't fail.

    This is a singleton so that arguments are only parsed once, unless
    ``with_check`` is ``True``.
    """

    _instance = None

    def __new__(cls, *args, **kwargs):
        if not cls._instance or kwargs.get('with_check'):
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self, with_check=False):
        if not hasattr(self, '_args'):
            if with_check:
                self._args = parser.parse_args()
            else:
                self._args = parser.parse_known_args()[0]

    def __getattribute__(self, name):
        if name == '_args':
            return super().__getattribute__(name)
        else:
            return getattr(self._args, name)


class BeeSettingsEvents(QtCore.QObject):
    restore_defaults = QtCore.pyqtSignal()
    restore_keyboard_defaults = QtCore.pyqtSignal()
    language_changed = QtCore.pyqtSignal(str)


# We want to send and receive settings events globally, not per
# BeeSettings instance. Since we can't instantiate BeeSettings
# globally on module level (because the Qt app doesn't exist yet), we
# use this events proxy
settings_events = BeeSettingsEvents()


class BeeSettings(QtCore.QSettings):

    FIELDS = {
        'General/language': {
            'default': 'zh_CN',
            'validate': lambda x: x in ('zh_CN', 'en'),
            'post_save_callback': lambda val: settings_events.language_changed.emit(val),
        },
        'Save/auto_save_on_close': {
            'default': True,
            'cast': lambda x: x if isinstance(x, bool) else str(x).lower() in ('1', 'true', 'yes'),
        },
        'Save/confirm_close_unsaved': {
            'default': True,
            'cast': bool,
        },
        'Items/image_storage_format': {
            'default': 'best',
            'validate': lambda x: x in ('png', 'jpg', 'best'),
        },
        'Items/arrange_gap': {
            'default': 0,
            'cast': int,
            'validate': lambda x: 0 <= x <= 200,
        },
        'Items/arrange_default': {
            'default': 'optimal',
            'validate': lambda x: x in (
                'optimal', 'horizontal', 'vertical', 'square'),
        },
        'Items/image_allocation_limit': {
            'default': 256,
            'cast': int,
            'validate': lambda x: x >= 0,
            'post_save_callback': QtGui.QImageReader.setAllocationLimit,
        },
        'Tags/max_distance': {
            'default': 1500,
            'cast': int,
            'validate': lambda x: 0 <= x <= 50000,
        },
        'Tags/default_radius': {
            'default': 1500,
            'cast': int,
            'validate': lambda x: 120 <= x <= 50000,
        },
        'Tags/idle_opacity': {
            'default': 55,
            'cast': int,
            'validate': lambda x: 0 <= x <= 100,
        },
        'Tags/show_all_links': {
            'default': False,
            'cast': lambda x: x if isinstance(x, bool) else str(x).lower() in ('1', 'true', 'yes'),
        },
        'Tags/doc_tag_mode': {
            'default': False,
            'cast': lambda x: x if isinstance(x, bool) else str(x).lower() in ('1', 'true', 'yes'),
        },
        'Tags/recent_doc_tags': {
            'default': '[]',
            'cast': str,
        },
        'Tags/all_doc_tags': {
            'default': '[]',
            'cast': str,
        },
        'Tags/doc_tag_categories': {
            'default': '["感觉", "默认"]',
            'cast': str,
        },
        'Tags/doc_tag_category_rules': {
            'default': '{"感觉": ["感"]}',
            'cast': str,
        },
        'Tags/doc_tag_parent_map': {
            'default': '{}',
            'cast': str,
        },
        'Tags/doc_tag_pinned_category': {
            'default': '感觉',
            'cast': str,
        },
        'Tags/doc_tag_pinned_by_file': {
            'default': '{}',
            'cast': str,
        },
        'Tags/doc_note_opacity': {
            'default': 58,
            'cast': int,
            'validate': lambda x: 0 <= x <= 100,
        },
        'Tags/doc_note_position': {
            'default': 'top_out',
            'validate': lambda x: x in ('top_out', 'bottom_out', 'top_in', 'bottom_in'),
        },
        'Tags/recent_max_count': {
            'default': 28,
            'cast': int,
            'validate': lambda x: 1 <= x <= 100,
        },
        'Tags/recent_max_rows': {
            'default': 5,
            'cast': int,
            'validate': lambda x: 1 <= x <= 12,
        },
        'Tags/undo_toast_seconds': {
            'default': 3,
            'cast': int,
            'validate': lambda x: 1 <= x <= 15,
        },
        'Storage/mode': {
            'default': 'linked',
            'validate': lambda x: x in ('linked', 'embedded'),
        },
        'Import/max_dimension': {
            'default': 2560,
            'cast': int,
            'validate': lambda x: 0 <= x <= 16000,
        },
        'Import/size_threshold_kb': {
            'default': 2000,
            'cast': int,
            'validate': lambda x: 0 <= x <= 100000,
        },
        'Import/max_output_mb': {
            'default': 2.0,
            'cast': float,
            'validate': lambda x: 0.0 <= x <= 50.0,
        },
        'Import/quality_preset': {
            'default': 'ultra',
            'validate': lambda x: x in ('ultra', 'high', 'compact', 'lossless'),
        },
        'Import/auto_trim_transparent': {
            'default': True,
            'cast': lambda x: x if isinstance(x, bool) else str(x).lower() in ('1', 'true', 'yes'),
        },
    }

    def __init__(self):
        settings_format = QtCore.QSettings.Format.IniFormat
        settings_scope = QtCore.QSettings.Scope.UserScope
        settings_dir = self.get_settings_dir()
        if settings_dir:
            QtCore.QSettings.setPath(
                settings_format, settings_scope, settings_dir)
        super().__init__(
            settings_format,
            settings_scope,
            constants.APPNAME,
            constants.APPNAME)

    def on_startup(self):
        """Settings to be applied on application startup."""

        if os.environ.get('QT_IMAGEIO_MAXALLOC'):
            alloc = int(os.environ['QT_IMAGEIO_MAXALLOC'])
        else:
            alloc = self.valueOrDefault('Items/image_allocation_limit')
        QtGui.QImageReader.setAllocationLimit(alloc)

    def setValue(self, key, value):
        super().setValue(key, value)
        if key in self.FIELDS and 'post_save_callback' in self.FIELDS[key]:
            self.FIELDS[key]['post_save_callback'](value)

    def remove(self, key):
        super().remove(key)
        if key in self.FIELDS and 'post_save_callback' in self.FIELDS[key]:
            value = self.valueOrDefault(key)
            self.FIELDS[key]['post_save_callback'](value)

    def valueOrDefault(self, key):
        """Get the value for key, or the default value specified in FIELDS.

        This is the method to be used for configurable settings (as
        opposed to settings that BeeRef stores on its own.)

        This will validate and type cast the given value if 'cast' and
        'validate' are specified in the FIELDS entry for the given
        key. The default value will be returned if validation or type
        casting fails.
        """

        val = self.value(key)
        conf = self.FIELDS[key]
        if val is None:
            val = conf['default']
        if 'cast' in conf:
            try:
                val = conf['cast'](val)
            except (ValueError, TypeError):
                val = conf['default']
        if 'validate' in conf:
            if not conf['validate'](val):
                val = conf['default']
        return val

    def value_changed(self, key):
        """Whether the value for given key has changed from its default."""

        return self.valueOrDefault(key) != self.FIELDS[key]['default']

    def restore_defaults(self):
        """Restore all the values specified in FILEDS to their default values
        by removing them from the settings file.
        """

        logger.debug('Restoring settings to defaults')
        for key in self.FIELDS.keys():
            self.remove(key)
        settings_events.restore_defaults.emit()

    def fileName(self):
        return os.path.normpath(super().fileName())

    def get_settings_dir(self):  # pragma: no cover
        args = CommandlineArgs()
        return args.settings_dir

    def update_recent_files(self, filename):
        filename = os.path.abspath(filename)
        norm = os.path.normcase(filename)
        values = [
            f for f in self.get_recent_files()
            if f and os.path.normcase(os.path.abspath(f)) != norm
        ]
        values.insert(0, filename)

        self.beginWriteArray('RecentFiles')
        for i, fname in enumerate(values[:10]):
            self.setArrayIndex(i)
            self.setValue('path', fname)
        self.endArray()
        self.sync()

    def get_recent_files(self, existing_only=False):
        values = []
        size = self.beginReadArray('RecentFiles')
        for i in range(size):
            self.setArrayIndex(i)
            values.append(self.value('path'))
        self.endArray()

        if existing_only:
            values = [f for f in values if os.path.exists(f)]
        return values
