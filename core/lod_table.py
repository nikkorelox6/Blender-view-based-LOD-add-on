"""LOD table: ratios, thresholds, per-object level choice, multi-view max.

LOD levels (spec defaults, all editable in the panel):
    LOD0 100% | LOD1 50% | LOD2 20% | LOD3 5%
plus a minimum triangle count: a level is only generated when the Decimate
ratio would keep at least min_tris triangles (otherwise the level is skipped
and choices fall back to the nearest generated level).

Selection metric:
    SCREEN_PX -- the object's projected pixel size (max of bbox width/height
                 in pixels) in the most demanding view; thresholds are
                 LOWER bounds, descending: px >= thr[0] -> LOD0, etc.
    DISTANCE  -- distance from the view position to the nearest point of the
                 object's world AABB; thresholds are UPPER bounds,
                 ascending: dist <= thr[0] -> LOD0, etc.

Multi-view rule (spec): the object takes the detail of its MOST DEMANDING
view (largest px / smallest distance).

Objects outside every view (behind cameras or off-screen): the offscreen
policy decides -- LOWEST (default, LOD3), MID (LOD1) or FULL (LOD0) for
reflections/shadows that might still show them.
"""

import bpy

from . import views as views_mod
from . import compat


def level_threshold_hit(metric, thresholds, ascending):
    """Map a metric value to a level index using editable thresholds.
    ascending=False (px): first i with metric >= thresholds[i].
    ascending=True  (dist): first i with metric <= thresholds[i].
    No hit -> last level (lowest detail)."""
    n = len(thresholds)
    for i in range(n):
        t = thresholds[i]
        if ascending:
            if metric <= t:
                return i
        else:
            if metric >= t:
                return i
    return n - 1


def choose_level_for_object(obj, resolved_views, settings, generated_levels):
    """Return (level, detail_dict) for one source object.

    detail_dict carries the per-view numbers for the report/debug UI.
    generated_levels: sorted list of level indices that actually exist.
    """
    corners = compat.object_world_bbox_corners(obj)
    metric = settings.metric  # 'SCREEN_PX' | 'DISTANCE'
    ascending = (metric == 'DISTANCE')
    thresholds = settings.thresholds_for(metric)

    best = None  # (demand_score, level, view_name)
    any_visible = False
    per_view = []
    for v in resolved_views:
        on_screen = views_mod.bbox_on_screen(v, corners)
        if metric == 'SCREEN_PX':
            w, h, any_front, all_behind = views_mod.bbox_pixel_size(v, corners)
            score = max(w, h)
        else:
            score = views_mod.bbox_distance_to_view(v, corners)
            # for distance we still need visibility to call it "demanding"
            any_front = True
        per_view.append({"view": v["name"], "score": score,
                         "on_screen": on_screen})
        if not on_screen:
            continue
        any_visible = True
        # most demanding view = largest px (descending) or smallest distance
        if best is None:
            best = (score, level_threshold_hit(score, thresholds, ascending),
                    v["name"])
        else:
            if ascending:
                if score < best[0]:
                    best = (score,
                            level_threshold_hit(score, thresholds, ascending),
                            v["name"])
            else:
                if score > best[0]:
                    best = (score,
                            level_threshold_hit(score, thresholds, ascending),
                            v["name"])

    if not any_visible or best is None:
        level = {"LOWEST": 3, "MID": 1, "FULL": 0}.get(
            settings.offscreen_policy, 3)
        reason = "outside all views -> offscreen policy %s" % settings.offscreen_policy
    else:
        level = best[1]
        reason = "most demanding view '%s' (%s=%.1f)" % (
            best[2], metric, best[0])

    level = nearest_generated(level, generated_levels)
    return level, {"reason": reason, "per_view": per_view}


def nearest_generated(level, generated_levels):
    """Clamp a requested level to one that was actually generated.
    Prefers the closest index; ties go to the higher-detail level."""
    if not generated_levels:
        return level
    if level in generated_levels:
        return level
    return min(generated_levels, key=lambda g: (abs(g - level), g))


def generated_levels_for(src, settings):
    """Which levels exist for this source, given ratios + min triangle count.
    Returns (levels:list[int], per_level_info:dict level->info)."""
    from . import prep
    tris = prep.mesh_tri_count(src.evaluated_get(
        bpy.context.evaluated_depsgraph_get()).data) \
        if src.data else 0
    # evaluated tri count may differ from raw; use raw for the decision and
    # let build_lod_object re-check with min_tris.
    levels, infos = [], {}
    prev_ratio = None
    for i, ratio in enumerate(settings.ratios):
        if ratio <= 0.0:
            continue
        if prev_ratio is not None and ratio >= prev_ratio - 1e-6:
            continue  # non-monotonic table: skip duplicate/worse level
        if settings.min_tris > 0 and tris > 0 and ratio * tris < settings.min_tris:
            continue  # below minimum triangle count -> level not generated
        levels.append(i)
        prev_ratio = ratio
    if not levels:
        levels = [0]
    return levels, infos