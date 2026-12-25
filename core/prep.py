"""LOD mesh preparation: evaluated copy -> modifiers applied -> Decimate.

Verified facts this relies on (DESIGN_M1.md sections 3.2-3.3, probe30/31):
  * object.copy() SHARES mesh data (probe31: COPY_DATA_SHARED True) and
    modifier_apply then fails with "Modifiers cannot be applied to
    multi-user data" -> we must data.copy() first.
  * object.copy() also shares the action (COPY_ACTION_SHARED True) -- that is
    what we WANT: the LOD follows the original's F-curve animation.
  * DECIMATE modifier + use_collapse_triangulate=True + modifier_apply in
    object mode preserves UV layers (probe30: ratio 0.35 -> 78-336 tris,
    uv_layers == 1 on both builds).
  * bmesh.ops.triangulate + bm.to_mesh() DROPS UV layers on both builds
    (probe30) -> we do NOT triangulate LOD0; it keeps source topology. The
    M3 worker triangulates internally when it needs triangles.
  * modifier_apply needs the object linked, active and selected; object mode.
"""

import bpy


class PrepError(RuntimeError):
    pass


def _activate(obj):
    """Link (if needed), select and make active. Returns the view layer."""
    vl = bpy.context.view_layer
    if vl.objects.get(obj.name) is None:
        bpy.context.scene.collection.objects.link(obj)
    for o in vl.objects:
        o.select_set(False)
    obj.select_set(True)
    vl.objects.active = obj
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    return vl


def apply_all_modifiers(obj):
    """Apply every modifier on `obj` (already a single-user copy)."""
    _activate(obj)
    for m in list(obj.modifiers):
        try:
            r = bpy.ops.object.modifier_apply(modifier=m.name)
        except RuntimeError as e:
            raise PrepError("modifier_apply('%s') failed on %s: %s"
                            % (m.name, obj.name, e))
        if 'FINISHED' not in r:
            raise PrepError("modifier_apply('%s') returned %s on %s"
                            % (m.name, sorted(r), obj.name))


def mesh_tri_count(me):
    return sum(len(p.vertices) - 2 for p in me.polygons)


def build_lod_object(src, level, ratio, min_tris):
    """Create the LOD object for `src` at `level` with Decimate `ratio`.

    Returns (lod_obj, info_dict). Raises PrepError on failure. The caller
    owns linking/renaming/hiding; this function leaves the object linked to
    the scene collection and visible.
    """
    if src.data.shape_keys is not None:
        raise PrepError("%s has shape keys" % src.name)

    lod = src.copy()                      # shares mesh, action, parent, slots
    lod.name = "%s_LOD%d" % (src.name, level)
    if lod.data is not None:
        lod.data = src.data.copy()        # single-user, else apply fails
        lod.data.name = lod.name

    # apply the source's modifier stack on the copy (evaluated geometry)
    try:
        apply_all_modifiers(lod)
    except PrepError:
        _safe_remove(lod)
        raise

    src_tris = mesh_tri_count(lod.data)
    if src_tris == 0:
        _safe_remove(lod)
        raise PrepError("%s evaluates to an empty mesh" % src.name)

    # Decimate (also triangulates via collapse) unless ratio is 1.0 or the
    # mesh is already below the minimum triangle count.
    eff_ratio = ratio
    if min_tris > 0 and src_tris > min_tris:
        eff_ratio = max(ratio, min(min_tris / float(src_tris), 1.0))
    decimated = False
    if eff_ratio < 1.0 - 1e-6:
        mod = lod.modifiers.new("vlod_decimate", 'DECIMATE')
        mod.ratio = eff_ratio
        mod.use_collapse_triangulate = True
        mod.decimate_type = 'COLLAPSE'
        try:
            _activate(lod)
            r = bpy.ops.object.modifier_apply(modifier=mod.name)
        except RuntimeError as e:
            _safe_remove(lod)
            raise PrepError("decimate apply failed on %s: %s" % (lod.name, e))
        if 'FINISHED' not in r:
            _safe_remove(lod)
            raise PrepError("decimate apply returned %s on %s"
                            % (sorted(r), lod.name))
        decimated = True

    # strip any leftover modifiers (constraints are kept on purpose: the LOD
    # then follows the same constraint-driven motion as the source)
    _activate(lod)
    for m in list(lod.modifiers):
        try:
            bpy.ops.object.modifier_apply(modifier=m.name)
        except RuntimeError:
            lod.modifiers.remove(m)

    out_tris = mesh_tri_count(lod.data)
    info = {
        "level": level,
        "ratio_requested": ratio,
        "ratio_effective": eff_ratio,
        "tris_source": src_tris,
        "tris_lod": out_tris,
        "decimated": decimated,
        "uv_layers": len(lod.data.uv_layers),
    }
    return lod, info


def _safe_remove(obj):
    me = obj.data if obj.data is not None else None
    bpy.data.objects.remove(obj, do_unlink=True)
    if me is not None and me.users == 0:
        bpy.data.meshes.remove(me)


def cleanup_orphan_lod_meshes():
    """Remove LOD mesh datablocks with zero users (called after restores).
    Only meshes whose name carries the LOD suffix are purgeable, so user
    data is never touched."""
    removed = 0
    for me in list(bpy.data.meshes):
        if "_LOD" in me.name and me.users == 0:
            bpy.data.meshes.remove(me)
            removed += 1
    return removed