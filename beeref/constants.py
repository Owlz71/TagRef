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

APPNAME = 'TagRef'
APPNAME_FULL = 'TagRef Reference Image Viewer'
VERSION = '1.0.0'
WEBSITE = 'https://github.com/rbreu/beeref'
COPYRIGHT = 'Based on BeeRef (Copyright © 2021-2024 Rebecca Breu)'

CHANGED_SYMBOL = '✎'

# PureRef-inspired dark minimalist color palette
COLORS = {
    # Qt:
    'Active:Base': (36, 36, 36),
    'Active:AlternateBase': (44, 44, 44),
    'Active:Window': (28, 28, 28),
    'Active:Button': (42, 42, 42),
    'Active:Text': (232, 232, 232),
    'Active:HighlightedText': (255, 255, 255),
    'Active:WindowText': (220, 220, 220),
    'Active:ButtonText': (225, 225, 225),
    'Active:Highlight': (66, 133, 200),
    'Active:Link': (82, 168, 242),

    'Disabled:Base': (30, 30, 30),
    'Disabled:Window': (28, 28, 28, 80),
    'Disabled:WindowText': (110, 110, 110),
    'Disabled:Light': (0, 0, 0, 0),
    'Disabled:Text': (120, 120, 120),

    # Canvas & items (PureRef dark backdrop + dynamic charcoal canvas + crisp blue selection):
    'Scene:Selection': (82, 168, 242),
    'Scene:Backdrop': (18, 18, 18),
    'Scene:Canvas': (44, 44, 44),
    'Scene:CanvasBorder': (64, 64, 64),
    'Scene:Text': (235, 235, 235),

    # Spatial Tag Association visuals:
    'Scene:TagBg': (24, 24, 26, 215),
    'Scene:TagBorder': (82, 168, 242, 170),
    'Scene:TagLink': (82, 168, 242, 185),
    'Scene:TagGlow': (82, 168, 242, 215),
    'Scene:TagBadge': (58, 128, 198, 235),
}
