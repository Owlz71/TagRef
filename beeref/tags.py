# This file is part of PureTagRef (based on BeeRef).
# Licensed under GPLv3.

"""Spatial proximity Tag-to-Image association engine.

Automatically associates each image on the infinite canvas with the nearest
text Tag item (within an optional maximum edge-to-edge distance threshold).
"""

from dataclasses import dataclass, field
import math
from typing import Dict, List, Optional

from PyQt6 import QtCore


DEFAULT_MAX_TAG_DISTANCE = 1500.0  # 0 means unlimited (always match nearest)


def rect_edge_distance(r1: QtCore.QRectF, r2: QtCore.QRectF) -> float:
    """Compute shortest Euclidean distance between two axis-aligned rects.

    Returns 0.0 if the rectangles overlap or touch.
    """
    dx = max(0.0, r1.left() - r2.right(), r2.left() - r1.right())
    dy = max(0.0, r1.top() - r2.bottom(), r2.top() - r1.bottom())
    return math.hypot(dx, dy)


@dataclass
class TagAssociationResult:
    tag_to_images: Dict[object, List[object]] = field(default_factory=dict)
    image_to_tag: Dict[object, Optional[object]] = field(default_factory=dict)
    untagged_images: List[object] = field(default_factory=list)

    def group_rect(self, tag) -> QtCore.QRectF:
        """Bounding rect in scene coords covering the tag and all its images."""
        rect = QtCore.QRectF(tag.sceneBoundingRect())
        for img in self.tag_to_images.get(tag, ()):
            rect = rect.united(img.sceneBoundingRect())
        return rect


@dataclass
class TagSearchMatch:
    tag: object
    text: str
    images: List[object]
    group_rect: QtCore.QRectF
    score: int


def get_tag_items(scene) -> list:
    """Return all active (non-empty, is_tag=True) text items in the scene."""
    tags = []
    for item in scene.items():
        if getattr(item, 'TYPE', None) == 'text':
            if not getattr(item, 'is_tag', True):
                continue
            txt = item.toPlainText().strip()
            if txt:
                tags.append(item)
    return tags


def get_image_items(scene) -> list:
    """Return all image items in the scene."""
    return [item for item in scene.items()
            if getattr(item, 'TYPE', None) == 'pixmap']


def point_to_rect_distance(pt: QtCore.QPointF, rect: QtCore.QRectF) -> float:
    """Shortest Euclidean distance from point pt to axis-aligned rect."""
    dx = max(0.0, rect.left() - pt.x(), pt.x() - rect.right())
    dy = max(0.0, rect.top() - pt.y(), pt.y() - rect.bottom())
    return math.hypot(dx, dy)


def get_effective_tag_radius(tag, global_max_distance: float) -> float:
    """Return effective radius for a tag.

    If global_max_distance <= 0 (unlimited mode), returns 0 (no cap).
    Otherwise uses the tag's own `tag_radius` when set, falling back to
    global_max_distance.
    """
    if global_max_distance <= 0:
        return 0.0
    own = getattr(tag, 'tag_radius', None)
    if own is not None and own > 0:
        return float(own)
    return float(global_max_distance)


def compute_tag_associations(
    scene,
    max_distance: Optional[float] = None,
) -> TagAssociationResult:
    """Associate every image with its nearest Tag anchor within that Tag's radius.

    Distance is measured from each Tag's center to the nearest edge of the image
    rectangle, matching the visual radius circle drawn around selected Tags.
    """
    if max_distance is None:
        settings = getattr(scene, 'settings', None)
        if settings is not None:
            max_distance = float(settings.valueOrDefault('Tags/max_distance'))
        else:
            max_distance = DEFAULT_MAX_TAG_DISTANCE

    tags = get_tag_items(scene)
    images = get_image_items(scene)

    result = TagAssociationResult(
        tag_to_images={tag: [] for tag in tags},
        image_to_tag={},
        untagged_images=[],
    )

    if not tags:
        result.untagged_images = list(images)
        for img in images:
            result.image_to_tag[img] = None
        return result

    tag_info = [
        (tag, tag.sceneBoundingRect().center(), get_effective_tag_radius(tag, max_distance))
        for tag in tags
    ]
    tag_image_dists: Dict[object, List[tuple]] = {tag: [] for tag in tags}

    for img in images:
        img_rect = img.sceneBoundingRect()
        best_tag = None
        best_dist = float('inf')

        for tag, tcenter, tradius in tag_info:
            dist = point_to_rect_distance(tcenter, img_rect)
            within = (tradius <= 0) or (dist <= tradius)
            if within and dist < best_dist:
                best_dist = dist
                best_tag = tag

        if best_tag is not None:
            result.image_to_tag[img] = best_tag
            tag_image_dists[best_tag].append((best_dist, img))
        else:
            result.image_to_tag[img] = None
            result.untagged_images.append(img)

    for tag, pairs in tag_image_dists.items():
        pairs.sort(key=lambda pair: pair[0])
        result.tag_to_images[tag] = [img for _, img in pairs]

    return result


def search_tags(
    scene,
    query: str,
    max_distance: Optional[float] = None,
) -> List[TagSearchMatch]:
    """Search tags by query string and return ranked TagSearchMatch list.

    Supports multi-token AND matching (space-separated, case-insensitive).
    Empty query returns all tags sorted by image count descending, then name.
    """
    assoc = compute_tag_associations(scene, max_distance=max_distance)
    q = (query or '').strip().lower()
    tokens = [t for t in q.split() if t]

    matches: List[TagSearchMatch] = []
    for tag, images in assoc.tag_to_images.items():
        raw_text = tag.toPlainText().strip()
        lower_text = raw_text.lower()

        if tokens:
            if not all(tok in lower_text for tok in tokens):
                continue
            if lower_text == q:
                score = 100
            elif lower_text.startswith(q):
                score = 80
            elif any(lower_text.startswith(tok) for tok in tokens):
                score = 60
            else:
                score = 40
        else:
            score = 50

        matches.append(TagSearchMatch(
            tag=tag,
            text=raw_text,
            images=images,
            group_rect=assoc.group_rect(tag),
            score=score,
        ))

    matches.sort(key=lambda m: (-m.score, -len(m.images), m.text.lower()))
    return matches
