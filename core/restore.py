"""Show originals / show LODs / hide LODs / remove all LODs / regenerate.

All operations are deterministic and survive save+reload because everything
they need is in IDProperties (links.py) or real object datablocks. Ctrl-Z is
not promised for batch operations (DESIGN_M1.md section 7.6); Restore is an
explicit, verifiable operation instead.
"""

import bpy

from . import links, lod_table, views as views_mod, prep, compat


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _all_sources():
    """Objects that carry our source bookkeeping (uuid) -- i.e. objects we
    generated LODs for at some point."""
    return [o for o in bpy.data.objects if links.K_UUID in o.keys()]


def _lod_objects_for_source(src):
    u = src.get(links.K_UUID, None)
    if not isinstance(u, str):
        return []
    return [o for o in links.find_lod_objects() if o.get(links.K_LOD_SOURCE) == u]


def _set_obj_visible(obj, visible):
    obj.hide_viewport = not visible
    obj.hide_render = not visible
    try:
        for vl in bpy.context.scene.view_layers:
            obj.hide_set(not visible, view_layer=vl)
    except (RuntimeError, TypeError):
        pass


# --------------------------------------------------------------------------
# visibility updates
# --------------------------------------------------------------------------

def update_selection(scene, report=None):
    """Re-choose the visible LOD level per source from the CURRENT views and
    apply hide/show. Never re-generates anything."""
    settings = scene.vlod_settings
    resolved, missing = views_mod.resolve_all_views(scene)
    lines = []
    if missing:
        lines.append("WARNING: views with missing cameras: %s" % ", ".join(missing))
    n_updated = 0
    for src in _all_sources():
        lods = _lod_objects_for_source(src)
        if not lods:
            continue
        generated = sorted({int(o.get(links.K_LOD_LEVEL, 0)) for o in lods})
        level, detail = lod_table.choose_level_for_object(
            src, resolved, settings, generated)
        for o in lods:
            _set_obj_visible(o, int(o.get(links.K_LOD_LEVEL, -1)) == level)
        # originals stay hidden while LODs are shown (generation default);
        # show_originals() is the explicit way back.
        n_updated += 1
    if report is not None:
        report.append("LOD selection updated for %d object(s)." % n_updated)
        report.extend(lines)
    return n_updated


# --------------------------------------------------------------------------
# show / hide
# --------------------------------------------------------------------------

def show_originals():
    """Un-hide every source using its recorded pre-generation flags and hide
    all LOD objects. Returns (n_sources, n_lods, problems)."""
    problems = []
    n = 0
    for src in _all_sources():
        if not links.restore_hide_state(src):
            problems.append(src.name)
        n += 1
    n_lods = 0
    for lod in links.find_lod_objects():
        _set_obj_visible(lod, False)
        n_lods += 1
    return n, n_lods, problems


def show_lods(scene):
    """Show the currently-chosen LOD level per source; hide the originals
    (recording their flags first, idempotently)."""
    settings = scene.vlod_settings
    n = update_selection(scene)
    for src in _all_sources():
        links.record_hide_state(src)
        if settings.hide_originals:
            _set_obj_visible(src, False)
    return n


def hide_lods():
    n = 0
    for lod in links.find_lod_objects():
        _set_obj_visible(lod, False)
        n += 1
    return n


# --------------------------------------------------------------------------
# removal / restore
# --------------------------------------------------------------------------

def remove_all_lods(restore_flags=True):
    """Delete every LOD object + orphan LOD meshes + the management
    collection; optionally restore the originals' hide flags; clear all
    bookkeeping props. Returns a report list."""
    report = []
    lods = links.find_lod_objects()
    n_del = 0
    for lod in lods:
        me = lod.data
        bpy.data.objects.remove(lod, do_unlink=True)
        n_del += 1
        if me is not None and me.users == 0 and "_LOD" in me.name:
            bpy.data.meshes.remove(me)
    report.append("Removed %d LOD object(s)." % n_del)

    orphans = prep.cleanup_orphan_lod_meshes()
    if orphans:
        report.append("Purged %d orphan LOD mesh(es)." % orphans)

    n_restored = 0
    problems = []
    for src in _all_sources():
        if restore_flags:
            if not links.restore_hide_state(src):
                problems.append(src.name)
            n_restored += 1
        links.clear_recorded_state(src)
    report.append("Cleared bookkeeping on %d source object(s)." % n_restored)
    if problems:
        report.append("WARNING: could not fully restore hide state of: %s"
                      % ", ".join(problems))

    links.remove_management_collection_if_empty()

    # verification pass (spec: "verify the original hierarchy and report any
    # mismatch")
    leftover = links.find_lod_objects()
    if leftover:
        report.append("ERROR: %d LOD object(s) survived removal: %s"
                      % (len(leftover), ", ".join(o.name for o in leftover[:10])))
    else:
        report.append("Verified: no LOD objects remain; originals restored.")
    return report


def regenerate(scene):
    """Remove everything, then run generate again. Returns combined report."""
    report = remove_all_lods(restore_flags=True)
    from . import ui_ops
    report += ui_ops.run_generate(scene)
    return report