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

MENU_SEPARATOR = 0

menu_structure = [
    {
        'menu': '&File',
        'items': [
            'new_scene',
            'new_window',
            'open',
            {
                'menu': 'Open &Recent',
                'items': '_build_recent_files',
            },
            'close_scene',
            MENU_SEPARATOR,
            'save',
            'save_as',
            'save_portable',
            'export_scene',
            'export_images',
            MENU_SEPARATOR,
            'quit',
        ],
    },
    {
        'menu': '&Edit',
        'items': [
            'undo',
            'redo',
            MENU_SEPARATOR,
            'select_all',
            'deselect_all',
            MENU_SEPARATOR,
            'cut',
            'copy',
            'paste',
            'delete',
            MENU_SEPARATOR,
            'raise_to_top',
            'lower_to_bottom',
        ],
    },
    {
        'menu': '&Tag',
        'items': [
            'toggle_doc_tag_mode',
            MENU_SEPARATOR,
            'search_tags',
            'select_tag_group',
            MENU_SEPARATOR,
            'set_all_tag_radius',
            'set_tag_idle_opacity',
            MENU_SEPARATOR,
            'toggle_tag_links',
        ],
    },
    {
        'menu': '&View',
        'items': [
            'fit_scene',
            'fit_selection',
            MENU_SEPARATOR,
            'fullscreen',
            'always_on_top',
            'show_scrollbars',
            'show_menubar',
            'show_titlebar',
            MENU_SEPARATOR,
            'move_window',
        ],
    },
    {
        'menu': '&Insert',
        'items': [
            'insert_images',
            'insert_text',
        ],
    },
    {
        'menu': '&Transform',
        'items': [
            'crop',
            'flip_horizontally',
            'flip_vertically',
            MENU_SEPARATOR,
            'reset_scale',
            'reset_rotation',
            'reset_flip',
            'reset_crop',
            'reset_transforms',
        ],
    },
    {
        'menu': '&Normalize',
        'items': [
            'normalize_height',
            'normalize_width',
            'normalize_size',
        ],
    },
    {
        'menu': '&Arrange',
        'items': [
            'arrange_natural',
            'arrange_optimal',
            'arrange_random',
            'arrange_horizontal',
            'arrange_vertical',
            'arrange_square',
        ],
    },
    {
        'menu': '&Images',
        'items': [
            'annotate_image',
            'restore_original_image',
            MENU_SEPARATOR,
            'trim_transparent_selected',
            'trim_transparent_all',
            MENU_SEPARATOR,
            'change_opacity',
            'grayscale',
            MENU_SEPARATOR,
            'show_color_gamut',
            'sample_color',
        ],
    },
    {
        'menu': '&Settings',
        'items': [
            'settings',
            'keyboard_settings',
            'open_settings_dir',
        ],
    },
    {
        'menu': '&Help',
        'items': [
            'help',
            'about',
            'debuglog',
        ],
    },
]
