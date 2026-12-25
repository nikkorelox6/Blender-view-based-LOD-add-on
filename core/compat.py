"""Blender-version compatibility helpers.

Every API fact in here was verified on BOTH installed builds:
  - 4.4.3  (C:\\Program Files\\Blender Foundation\\Blender 4.4)
  - 5.4.0 Alpha (D:\\SteamLibrary\\steamapps\\common\\Blender)  <- primary target

Rules learned the hard way (DESIGN_M1.md risk 2):
  * never probe capability with class-level hasattr/dir -- use instances or
    bl_rna.properties;
  * node/link comparisons must use == (never `is`);
  * bpy.ops existence cannot be trusted via hasattr -- but operators we call
    here (modifier_apply, quads-free bmesh path) were verified by real runs.
"""

import bpy
import warnings

VERSION = bpy.app.version  # tuple (major, minor, micro)
IS_54_PLUS = VERSION >= (5, 4, 0)
IS_44 = VERSION[:2] == (4, 4)


def version_string():
    return "%d.%d.%d" % VERSION[:3]


def has_rna_prop(rna_type, name):
    """Check an RNA property by bl_rna (instance-level hasattr is unreliable
    on class objects in these builds)."""
    try:
        rna_type.bl_rna.properties[name]
        return True
    except KeyError:
        return False


def enum_identifiers(rna_type, name):
    """Identifier list of an enum RNA prop, or None when absent."""
    try:
        return [e.identifier for e in rna_type.bl_rna.properties[name].enum_items]
    except KeyError:
        return None


# --------------------------------------------------------------------------
# Material transparency / volume detection (verified probe31 on both builds)
#
#   surface_render_method enum: ['DITHERED', 'BLENDED']      (both builds)
#   blend_method enum:          ['OPAQUE', 'CLIP', 'HASHED', 'BLEND']
#   `use_transparency` does NOT exist (that was a 2.7x relic).
#
# In the M2 baseline (Decimate only, materials stay shared) transparency is
# NOT a skip reason -- the LOD keeps the original material. This helper exists
# for the M3 bake triage and for an informational report line.
# --------------------------------------------------------------------------

def material_is_transparent(mat):
    if mat is None:
        return False
    # 5.x / 4.x Eevee Next + legacy blend modes
    blend = getattr(mat, "blend_method", None)
    if blend in ("BLEND", "HASHED"):
        return True
    srm = getattr(mat, "surface_render_method", None)
    if srm == "BLENDED":
        return True
    # Principled alpha / transmission below 1.0, or a linked volume output
    if mat.use_nodes and mat.node_tree is not None:
        for node in mat.node_tree.nodes:
            if node.type == 'BSDF_PRINCIPLED':
                alpha = node.inputs.get("Alpha")
                if alpha is not None and not alpha.is_linked and alpha.default_value < 1.0:
                    return True
                trans = node.inputs.get("Transmission Weight")
                if trans is None:
                    trans = node.inputs.get("Transmission")  # 4.x name
                if trans is not None and not trans.is_linked and trans.default_value > 0.0:
                    return True
        out = mat.node_tree.nodes.get("Material Output")
        if out is not None and out.inputs.get("Volume") is not None \
                and out.inputs["Volume"].is_linked:
            return True
    return False


def set_use_nodes_quietly(mat, value):
    """Material.use_nodes is deprecated on 5.4.0 (removal expected in 6.0).
    Set it inside a warnings filter so the add-on stays quiet and keeps
    working if the attribute disappears."""
    if not hasattr(mat, "use_nodes"):
        return
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        mat.use_nodes = value


# --------------------------------------------------------------------------
# Misc verified landmines
# --------------------------------------------------------------------------

def calc_matrix_camera_kwargs(cam, scene, depsgraph):
    """Object.calc_matrix_camera demands INT x/y on both builds (probe31b:
    floats raise TypeError). Returns the kwargs dict ready to use."""
    rx = int(scene.render.resolution_x * scene.render.resolution_percentage / 100.0)
    ry = int(scene.render.resolution_y * scene.render.resolution_percentage / 100.0)
    return dict(
        x=max(rx, 1),
        y=max(ry, 1),
        scale_x=scene.render.pixel_aspect_x,
        scale_y=scene.render.pixel_aspect_y,
    )


def object_world_bbox_corners(obj):
    """8 world-space corners of the object's bounding box (evaluated)."""
    from mathutils import Vector
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    mw = ev.matrix_world
    bb = [Vector(c) for c in ev.bound_box]
    return [mw @ c for c in bb]


def find_view3d_region():
    """Return (region_3d, area) of the first VIEW_3D window region, or
    (None, None) in background mode / when no viewport exists.

    RegionView3D on both builds exposes: view_matrix, perspective_matrix,
    view_perspective ('PERSP'|'ORTHO'|'CAMERA'), view_distance, view_location,
    view_rotation, window_matrix, is_perspective -- but NO lens property
    (probe31), so viewport FOV must be derived from perspective_matrix."""
    wm = bpy.context.window_manager
    if wm is None:
        return None, None
    for window in wm.windows:
        for area in window.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            for region in area.regions:
                if region.type == 'WINDOW':
                    rv3d = area.spaces.active.region_3d
                    if rv3d is not None:
                        return rv3d, area
    return None, None