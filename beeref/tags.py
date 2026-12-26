# This file is part of PureTagRef (based on BeeRef).
# Licensed under GPLv3.

"""Spatial proximity Tag-to-Image association engine.

Automatically associates each image on the infinite canvas with the nearest
text Tag item (within an optional maximum edge-to-edge distance threshold).
"""

from dataclasses import dataclass, field
import json
import math
from typing import Dict, List, Optional, Tuple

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


# ---------------------------------------------------------------------------
# Document Tag Mode (per-image manual tags + freeform notes/descriptions)
# ---------------------------------------------------------------------------

MAX_RECENT_DOC_TAGS = 40
DEFAULT_TAG_CATEGORIES = ['感觉', '默认']
FEELING_CATEGORY = '感觉'
DEFAULT_CATEGORY = '默认'


def get_doc_tag_category_rules(settings=None) -> Dict[str, List[str]]:
    """Return {category_name: [suffix1, suffix2, ...]} auto-classification suffix rules."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    rules: Dict[str, List[str]] = {}
    try:
        raw = settings.valueOrDefault('Tags/doc_tag_category_rules')
        parsed = json.loads(raw) if isinstance(raw, str) else dict(raw)
        if isinstance(parsed, dict):
            for k, v in parsed.items():
                cat = str(k).strip()
                if not cat:
                    continue
                if isinstance(v, list):
                    sufs = [str(x).strip() for x in v if str(x).strip()]
                elif isinstance(v, str):
                    sufs = [s.strip() for s in v.replace('，', ',').split(',') if s.strip()]
                else:
                    sufs = []
                if sufs:
                    rules[cat] = sufs
    except Exception:
        rules = {FEELING_CATEGORY: ['感']}
    return rules


def _save_doc_tag_category_rules(rules: Dict[str, List[str]], settings=None):
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    clean_rules = {}
    for k, v in (rules or {}).items():
        cat = str(k).strip()
        if not cat:
            continue
        sufs = []
        seen = set()
        for x in (v or []):
            s = str(x).strip()
            if s and s not in seen:
                seen.add(s)
                sufs.append(s)
        if sufs:
            clean_rules[cat] = sufs
    settings.setValue(
        'Tags/doc_tag_category_rules',
        json.dumps(clean_rules, ensure_ascii=False),
    )


def set_doc_tag_category_suffixes(category: str, suffixes: List[str], settings=None) -> List[str]:
    """Set suffix matching rules (e.g. ['感', '欲']) for a Level-1 category."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    cat = str(category or '').strip()
    if not cat or cat == DEFAULT_CATEGORY:
        return []
    rules = get_doc_tag_category_rules(settings=settings)
    cleaned: List[str] = []
    seen = set()
    for raw in (suffixes or []):
        s = str(raw).strip()
        if s and s not in seen:
            seen.add(s)
            cleaned.append(s)
    if cleaned:
        rules[cat] = cleaned
    else:
        rules.pop(cat, None)
    _save_doc_tag_category_rules(rules, settings=settings)
    return cleaned


def infer_doc_tag_category(tag: str, settings=None) -> str:
    """Auto-classify a document tag using Level-1 category suffix rules, fallback to '默认'."""
    t = str(tag or '').strip()
    if not t:
        return DEFAULT_CATEGORY
    if settings is None:
        return FEELING_CATEGORY if t.endswith('感') else DEFAULT_CATEGORY
    cats = get_doc_tag_categories(settings=settings)
    rules = get_doc_tag_category_rules(settings=settings)
    for cat in cats:
        if cat == DEFAULT_CATEGORY:
            continue
        for suf in rules.get(cat, ()):
            if suf and t.endswith(suf):
                return cat
    return DEFAULT_CATEGORY


def get_doc_tag_categories(settings=None) -> List[str]:
    """Return ordered list of Level-1 (parent) tag categories (always includes '默认')."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    cats: List[str] = []
    try:
        raw = settings.valueOrDefault('Tags/doc_tag_categories')
        parsed = json.loads(raw) if isinstance(raw, str) else list(raw)
        if isinstance(parsed, list):
            for c in parsed:
                s = str(c).strip()
                if s and s not in cats:
                    cats.append(s)
    except Exception:
        cats = list(DEFAULT_TAG_CATEGORIES)
    if DEFAULT_CATEGORY not in cats:
        cats.append(DEFAULT_CATEGORY)
    return cats


def _get_doc_tag_parent_map(settings=None) -> Dict[str, str]:
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    try:
        raw = settings.valueOrDefault('Tags/doc_tag_parent_map')
        parsed = json.loads(raw) if isinstance(raw, str) else dict(raw)
        if isinstance(parsed, dict):
            return {
                str(k).strip().lower(): str(v).strip()
                for k, v in parsed.items()
                if str(k).strip() and str(v).strip()
            }
    except Exception:
        pass
    return {}


def _save_doc_tag_parent_map(mapping: Dict[str, str], settings=None):
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    settings.setValue('Tags/doc_tag_parent_map', json.dumps(mapping, ensure_ascii=False))


def get_doc_tag_category(tag: str, settings=None) -> str:
    """Return the Level-1 category for a given tag (explicit override or suffix rule)."""
    t = str(tag or '').strip()
    if not t:
        return DEFAULT_CATEGORY
    cats = get_doc_tag_categories(settings=settings)
    mapping = _get_doc_tag_parent_map(settings=settings)
    explicit = mapping.get(t.lower())
    if explicit and explicit in cats:
        return explicit
    return infer_doc_tag_category(t, settings=settings)


def set_doc_tag_category(tag: str, category: str, settings=None) -> str:
    """Explicitly assign a tag to a Level-1 category."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    t = str(tag or '').strip()
    cat = str(category or '').strip() or DEFAULT_CATEGORY
    if not t:
        return cat
    cats = get_doc_tag_categories(settings=settings)
    if cat not in cats:
        add_doc_tag_category(cat, settings=settings)
    mapping = _get_doc_tag_parent_map(settings=settings)
    mapping[t.lower()] = cat
    _save_doc_tag_parent_map(mapping, settings=settings)
    return cat


def add_doc_tag_category(name: str, settings=None) -> List[str]:
    """Add a new Level-1 category (placed before '默认' so '默认' stays at the bottom)."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    clean = str(name or '').strip()
    cats = get_doc_tag_categories(settings=settings)
    if not clean or clean in cats:
        return cats
    if DEFAULT_CATEGORY in cats:
        idx = cats.index(DEFAULT_CATEGORY)
        cats.insert(idx, clean)
    else:
        cats.append(clean)
    settings.setValue('Tags/doc_tag_categories', json.dumps(cats, ensure_ascii=False))
    return cats


def rename_doc_tag_category(old_name: str, new_name: str, settings=None) -> List[str]:
    """Rename a Level-1 category (except '默认') and migrate its tags & suffix rules."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    old_c = str(old_name or '').strip()
    new_c = str(new_name or '').strip()
    cats = get_doc_tag_categories(settings=settings)
    if not old_c or not new_c or old_c == DEFAULT_CATEGORY or old_c not in cats or new_c in cats:
        return cats
    cats = [new_c if c == old_c else c for c in cats]
    settings.setValue('Tags/doc_tag_categories', json.dumps(cats, ensure_ascii=False))
    mapping = _get_doc_tag_parent_map(settings=settings)
    changed = False
    for k, v in list(mapping.items()):
        if v == old_c:
            mapping[k] = new_c
            changed = True
    if changed:
        _save_doc_tag_parent_map(mapping, settings=settings)
    rules = get_doc_tag_category_rules(settings=settings)
    if old_c in rules:
        rules[new_c] = rules.pop(old_c)
        _save_doc_tag_category_rules(rules, settings=settings)
    if str(settings.valueOrDefault('Tags/doc_tag_pinned_category') or '').strip() == old_c:
        settings.setValue('Tags/doc_tag_pinned_category', new_c)
    by_file = _get_pinned_by_file_map(settings=settings)
    pf_changed = False
    for k, v in list(by_file.items()):
        if v == old_c:
            by_file[k] = new_c
            pf_changed = True
    if pf_changed:
        _save_pinned_by_file_map(by_file, settings=settings)
    return cats


def delete_doc_tag_category(name: str, settings=None) -> List[str]:
    """Delete a Level-1 category (except '默认'), clearing its rules and moving tags to '默认'."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    target = str(name or '').strip()
    cats = get_doc_tag_categories(settings=settings)
    if not target or target == DEFAULT_CATEGORY or target not in cats:
        return cats
    cats = [c for c in cats if c != target]
    settings.setValue('Tags/doc_tag_categories', json.dumps(cats, ensure_ascii=False))
    mapping = _get_doc_tag_parent_map(settings=settings)
    changed = False
    for k, v in list(mapping.items()):
        if v == target:
            del mapping[k]
            changed = True
    if changed:
        _save_doc_tag_parent_map(mapping, settings=settings)
    rules = get_doc_tag_category_rules(settings=settings)
    if target in rules:
        del rules[target]
        _save_doc_tag_category_rules(rules, settings=settings)
    if str(settings.valueOrDefault('Tags/doc_tag_pinned_category') or '').strip() == target:
        settings.setValue('Tags/doc_tag_pinned_category', '')
    by_file = _get_pinned_by_file_map(settings=settings)
    pf_changed = False
    for k, v in list(by_file.items()):
        if v == target:
            by_file[k] = ''
            pf_changed = True
    if pf_changed:
        _save_pinned_by_file_map(by_file, settings=settings)
    return cats


def _normalize_board_key(filepath: str = None) -> str:
    if not filepath:
        return ''
    import os
    return os.path.normcase(os.path.abspath(str(filepath)))


def _get_pinned_by_file_map(settings=None) -> Dict[str, str]:
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    try:
        raw = settings.valueOrDefault('Tags/doc_tag_pinned_by_file')
        parsed = json.loads(raw) if isinstance(raw, str) else dict(raw)
        if isinstance(parsed, dict):
            return {
                str(k): str(v or '').strip()
                for k, v in parsed.items()
                if str(k).strip()
            }
    except Exception:
        pass
    return {}


def _save_pinned_by_file_map(mapping: Dict[str, str], settings=None):
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    settings.setValue(
        'Tags/doc_tag_pinned_by_file',
        json.dumps(mapping, ensure_ascii=False),
    )


def get_pinned_doc_tag_category(settings=None, filepath: str = None) -> str:
    """Return the starred/pinned Level-1 category for this board file (or global default)."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    cats = get_doc_tag_categories(settings=settings)
    key = _normalize_board_key(filepath)
    if key:
        by_file = _get_pinned_by_file_map(settings=settings)
        if key in by_file:
            pinned = by_file[key]
            return pinned if (pinned and pinned in cats) else ''
    pinned = str(settings.valueOrDefault('Tags/doc_tag_pinned_category') or '').strip()
    return pinned if (pinned and pinned in cats) else ''


def set_pinned_doc_tag_category(category: str, settings=None, filepath: str = None) -> str:
    """Set (or clear with '') the starred/pinned Level-1 category for this board file."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    cat = str(category or '').strip()
    if cat:
        cats = get_doc_tag_categories(settings=settings)
        if cat not in cats:
            return get_pinned_doc_tag_category(settings=settings, filepath=filepath)
    key = _normalize_board_key(filepath)
    if key:
        by_file = _get_pinned_by_file_map(settings=settings)
        by_file[key] = cat
        _save_pinned_by_file_map(by_file, settings=settings)
        return cat
    settings.setValue('Tags/doc_tag_pinned_category', cat)
    return cat


def _get_stored_all_doc_tags(settings=None) -> List[str]:
    if settings is None:
        return []
    try:
        raw = settings.valueOrDefault('Tags/all_doc_tags')
        parsed = json.loads(raw) if isinstance(raw, str) else list(raw)
        if isinstance(parsed, list):
            return [str(t).strip() for t in parsed if str(t).strip()]
    except Exception:
        pass
    return []


def _save_stored_all_doc_tags(tags: List[str], settings=None) -> List[str]:
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    out: List[str] = []
    seen = set()
    for raw in (tags or []):
        t = str(raw).strip()
        if not t:
            continue
        k = t.lower()
        if k not in seen:
            seen.add(k)
            out.append(t)
    settings.setValue('Tags/all_doc_tags', json.dumps(out, ensure_ascii=False))
    return out


def get_all_doc_tags(scene=None, settings=None) -> List[str]:
    """Return ALL known document tags (stored pool + recent + current scene), deduplicated."""
    if settings is None and scene is not None:
        settings = getattr(scene, 'settings', None)
    merged: List[str] = []
    seen = set()

    def _add(tag_list):
        for raw in tag_list:
            t = str(raw).strip()
            if not t:
                continue
            k = t.lower()
            if k not in seen:
                seen.add(k)
                merged.append(t)

    _add(_get_stored_all_doc_tags(settings))
    _add(get_recent_doc_tags(scene=None, settings=settings))
    if scene is not None:
        _add([t for t, _ in get_scene_doc_tag_counts(scene)])
    return merged


def get_grouped_doc_tags(scene=None, settings=None) -> List[Tuple[str, List[str]]]:
    """Return [(level1_category, [child_tags...]), ...] across ALL known document tags."""
    if settings is None and scene is not None:
        settings = getattr(scene, 'settings', None)
    cats = get_doc_tag_categories(settings=settings)
    mapping = _get_doc_tag_parent_map(settings=settings)
    all_tags = get_all_doc_tags(scene=scene, settings=settings)

    groups: Dict[str, List[str]] = {c: [] for c in cats}
    for t in all_tags:
        cat = mapping.get(t.lower())
        if not cat or cat not in groups:
            cat = infer_doc_tag_category(t, settings=settings)
        groups.setdefault(cat, []).append(t)

    return [(c, groups.get(c, [])) for c in cats]


@dataclass
class DocTagGroupMatch:
    """A matched tag group in Document Tag Mode."""
    tag_name: str
    images: List[object]
    group_rect: QtCore.QRectF
    score: int


@dataclass
class DocImageMatch:
    """A matched image (via note/description or multi-tag query) in Document Tag Mode."""
    image: object
    tags: List[str]
    note: str
    matched_in_note: bool
    score: int


def _union_rect(items) -> QtCore.QRectF:
    rect = QtCore.QRectF()
    for it in items:
        r = it.sceneBoundingRect()
        rect = r if rect.isNull() else rect.united(r)
    return rect


def get_scene_doc_tag_counts(scene) -> List[Tuple[str, int]]:
    """Return [(tag_name, count)] across all images in scene, sorted by count desc."""
    counts: Dict[str, int] = {}
    canonical: Dict[str, str] = {}
    for img in get_image_items(scene):
        seen_on_img = set()
        for raw in getattr(img, 'doc_tags', ()):
            t = str(raw).strip()
            if not t:
                continue
            key = t.lower()
            if key in seen_on_img:
                continue
            seen_on_img.add(key)
            if key not in canonical:
                canonical[key] = t
            counts[key] = counts.get(key, 0) + 1
    result = [(canonical[k], cnt) for k, cnt in counts.items()]
    result.sort(key=lambda pair: (-pair[1], pair[0].lower()))
    return result


def _get_recent_max_count(settings=None) -> int:
    if settings is None:
        return MAX_RECENT_DOC_TAGS
    try:
        return max(1, int(settings.valueOrDefault('Tags/recent_max_count')))
    except Exception:
        return MAX_RECENT_DOC_TAGS


def set_recent_doc_tags(tags: List[str], settings=None) -> List[str]:
    """Persist an exact MRU recent document tags list (deduplicated)."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    limit = _get_recent_max_count(settings)
    out: List[str] = []
    seen = set()
    for raw in (tags or []):
        t = str(raw).strip()
        if not t:
            continue
        k = t.lower()
        if k not in seen:
            seen.add(k)
            out.append(t)
    out = out[:limit]
    settings.setValue('Tags/recent_doc_tags', json.dumps(out, ensure_ascii=False))
    return out


def get_recent_doc_tags(scene=None, settings=None) -> List[str]:
    """Return MRU list of recently used document tags.

    Seeds from scene tags only when the MRU list in settings is empty (e.g.
    when opening a .trf board on a fresh machine), so explicitly deleted
    recent tags stay deleted.
    """
    if settings is None and scene is not None:
        settings = getattr(scene, 'settings', None)
    recent: List[str] = []
    if settings is not None:
        raw = settings.valueOrDefault('Tags/recent_doc_tags')
        try:
            parsed = json.loads(raw) if isinstance(raw, str) else list(raw)
            if isinstance(parsed, list):
                recent = [str(t).strip() for t in parsed if str(t).strip()]
        except Exception:
            recent = []

    merged: List[str] = []
    seen = set()
    for t in recent:
        k = t.lower()
        if k not in seen:
            seen.add(k)
            merged.append(t)

    if not merged and scene is not None:
        for t, _ in get_scene_doc_tag_counts(scene):
            k = t.lower()
            if k not in seen:
                seen.add(k)
                merged.append(t)

    return merged[:_get_recent_max_count(settings)]


def record_recent_doc_tags(tags: List[str], settings=None) -> List[str]:
    """Push newly used tags to the front of the MRU list & full tag pool."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    existing = get_recent_doc_tags(scene=None, settings=settings)
    new_clean = [str(t).strip() for t in tags if str(t).strip()]
    # Also record in full unbounded tag pool for the "All Tags" cascade panel
    if new_clean:
        stored_all = _get_stored_all_doc_tags(settings)
        _save_stored_all_doc_tags(new_clean + stored_all, settings=settings)
    return set_recent_doc_tags(new_clean + existing, settings=settings)


def remove_recent_doc_tag(tag: str, settings=None) -> List[str]:
    """Permanently remove a tag from MRU recent tags, full tag pool, and parent map."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    key = (tag or '').strip().lower()
    existing = get_recent_doc_tags(scene=None, settings=settings)
    updated = [t for t in existing if t.lower() != key]
    stored_all = _get_stored_all_doc_tags(settings)
    if stored_all:
        _save_stored_all_doc_tags(
            [t for t in stored_all if t.lower() != key], settings=settings)
    mapping = _get_doc_tag_parent_map(settings=settings)
    if key in mapping:
        del mapping[key]
        _save_doc_tag_parent_map(mapping, settings=settings)
    return set_recent_doc_tags(updated, settings=settings)


def rename_recent_doc_tag(old_tag: str, new_tag: str, settings=None) -> List[str]:
    """Rename a tag in-place inside MRU recent tags, full tag pool, and parent map."""
    if settings is None:
        from beeref.config import BeeSettings
        settings = BeeSettings()
    old_key = (old_tag or '').strip().lower()
    new_clean = (new_tag or '').strip().lstrip('#').strip()
    if not old_key or not new_clean:
        return get_recent_doc_tags(scene=None, settings=settings)

    def _replace_list(src):
        out = []
        seen = set()
        replaced = False
        for t in src:
            val = new_clean if t.lower() == old_key else t
            if t.lower() == old_key:
                replaced = True
            k = val.lower()
            if k not in seen:
                seen.add(k)
                out.append(val)
        if not replaced and new_clean.lower() not in seen:
            out.insert(0, new_clean)
        return out

    existing = get_recent_doc_tags(scene=None, settings=settings)
    updated = _replace_list(existing)
    stored_all = _get_stored_all_doc_tags(settings)
    _save_stored_all_doc_tags(_replace_list(stored_all), settings=settings)

    mapping = _get_doc_tag_parent_map(settings=settings)
    if old_key in mapping:
        prev_cat = mapping.pop(old_key)
        mapping[new_clean.lower()] = prev_cat
        _save_doc_tag_parent_map(mapping, settings=settings)

    return set_recent_doc_tags(updated, settings=settings)


def search_doc_tags(scene, query: str) -> Tuple[List[DocTagGroupMatch], List[DocImageMatch]]:
    """Search per-image document tags and notes/descriptions.

    Returns (tag_group_matches, note_or_image_matches).
    - Empty query: returns all tag groups (sorted by count desc) and any
      note-only images (images with a doc_note but no doc_tags) if present.
    - Non-empty query (multi-token space-separated AND, case-insensitive):
      1) tag_group_matches: tag groups whose tag name matches all tokens.
      2) image_matches: images whose combined tags + note match all tokens
         (highlighting note matches and multi-tag combinations).
    """
    images = get_image_items(scene)
    q = (query or '').strip().lower()
    tokens = [t for t in q.split() if t]

    # Build tag -> images mapping
    tag_map: Dict[str, List[object]] = {}
    canonical: Dict[str, str] = {}
    for img in images:
        seen = set()
        for raw in getattr(img, 'doc_tags', ()):
            t = str(raw).strip()
            if not t:
                continue
            k = t.lower()
            if k in seen:
                continue
            seen.add(k)
            if k not in canonical:
                canonical[k] = t
            tag_map.setdefault(k, []).append(img)

    tag_groups: List[DocTagGroupMatch] = []
    # Also match Level-1 (parent) tag categories when user searches e.g. "感觉"
    if tokens:
        scene_settings = getattr(scene, 'settings', None)
        grouped = get_grouped_doc_tags(scene=scene, settings=scene_settings)
        for cat_name, child_tags in grouped:
            cat_lower = cat_name.lower()
            if not all(tok in cat_lower for tok in tokens):
                continue
            cat_imgs = []
            seen_imgs = set()
            for ct in child_tags:
                for im in tag_map.get(ct.lower(), ()):
                    if im not in seen_imgs:
                        seen_imgs.add(im)
                        cat_imgs.append(im)
            if cat_imgs:
                score = 110 if cat_lower == q else 90
                tag_groups.append(DocTagGroupMatch(
                    tag_name=f'{cat_name}（一级分类）',
                    images=cat_imgs,
                    group_rect=_union_rect(cat_imgs),
                    score=score,
                ))

    for k, imgs in tag_map.items():
        name = canonical[k]
        lower_name = name.lower()
        if tokens:
            if not all(tok in lower_name for tok in tokens):
                continue
            if lower_name == q:
                score = 100
            elif lower_name.startswith(q):
                score = 80
            elif any(lower_name.startswith(tok) for tok in tokens):
                score = 60
            else:
                score = 40
        else:
            score = 50
        tag_groups.append(DocTagGroupMatch(
            tag_name=name,
            images=imgs,
            group_rect=_union_rect(imgs),
            score=score,
        ))
    tag_groups.sort(key=lambda m: (-m.score, -len(m.images), m.tag_name.lower()))

    image_matches: List[DocImageMatch] = []
    if tokens:
        # Images already fully covered by a single matched tag group only need
        # to appear separately if they also matched in their note OR if no tag
        # group matched the multi-token query.
        covered_by_tag_group = set()
        for g in tag_groups:
            for im in g.images:
                covered_by_tag_group.add(im)

        for img in images:
            img_tags = [str(t).strip() for t in getattr(img, 'doc_tags', ()) if str(t).strip()]
            note = str(getattr(img, 'doc_note', '') or '').strip()
            if not img_tags and not note:
                continue
            tags_lower = ' '.join(img_tags).lower()
            note_lower = note.lower()
            combined = f'{tags_lower} {note_lower}'
            if not all(tok in combined for tok in tokens):
                continue

            matched_in_note = any(tok in note_lower for tok in tokens)
            if img in covered_by_tag_group and not matched_in_note:
                continue

            score = 70 if matched_in_note else 55
            if q in note_lower:
                score += 20
            image_matches.append(DocImageMatch(
                image=img,
                tags=img_tags,
                note=note,
                matched_in_note=matched_in_note,
                score=score,
            ))
        image_matches.sort(key=lambda m: (-m.score, m.note.lower()))
    else:
        # When query is empty, also show images that have notes (even if untagged)
        for img in images:
            img_tags = [str(t).strip() for t in getattr(img, 'doc_tags', ()) if str(t).strip()]
            note = str(getattr(img, 'doc_note', '') or '').strip()
            if note and not img_tags:
                image_matches.append(DocImageMatch(
                    image=img,
                    tags=[],
                    note=note,
                    matched_in_note=True,
                    score=30,
                ))

    return tag_groups, image_matches
