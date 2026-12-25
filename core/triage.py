"""Triage: which objects are eligible for LOD generation, and why not.

M2 baseline policy (from DESIGN_M1.md section 3.1 + section 7.7):
  * Geometry-level blockers are SKIPPED with an explicit report line:
      - non-mesh objects
      - shape keys
      - armature / deform modifiers
      - particle systems (incl. hair)
      - library-linked objects or mesh data
      - collection / dupli instancers (v1: skip + report, never silent)
      - objects that are already an LOD of this add-on
      - NLA-only animation (shared-action mirroring covers F-curves only)
  * Material-level blockers (transparent / volumetric / unsupported nodes)
    are NOT skipped in M2 -- the baseline keeps the original material, so
    they are harmless. They matter from M3 (bake) onward; the detection
    helper lives in compat.material_is_transparent and the generate report
    lists them informationally.

Objects sharing one mesh datablock are grouped: one Decimated LOD mesh is
built per group, every object in the group gets its own LOD object sharing
that mesh (spec: "instances share one LOD set sized for the most demanding
instance"). Groups whose members disagree on modifiers or object-linked
material slots are split (the evaluated geometry would differ).
"""

import bpy

from . import compat


def _modifier_signature(obj):
    """Stable string describing the modifier stack (applied on the copy)."""
    parts = []
    for m in obj.modifiers:
        parts.append("%s:%s" % (m.type, m.name))
    return "|".join(parts)


def _material_signature(obj):
    parts = []
    for slot in obj.material_slots:
        mat_name = slot.material.name if slot.material else "<none>"
        parts.append("%s:%s" % (mat_name, slot.link))
    return "|".join(parts)


def group_key(obj):
    return (obj.data.name_full, _modifier_signature(obj), _material_signature(obj))


def triage_object(obj):
    """Return (eligible: bool, reason: str|None)."""
    if obj.type != 'MESH':
        return False, "not a mesh (type=%s)" % obj.type
    if obj.get("vlod_lod_source", None) is not None:
        return False, "already an LOD object"
    if obj.data.shape_keys is not None:
        return False, "mesh has shape keys"
    # deform modifiers of any kind (armature, lattice, curve, mesh deform)
    # change shape per frame; the evaluated copy would freeze one pose
    for m in obj.modifiers:
        if m.type in ('ARMATURE', 'LATTICE', 'CURVE', 'MESH_DEFORM'):
            return False, "%s modifier (deforms per frame)" % m.type
    if len(obj.particle_systems) > 0:
        return False, "particle system / hair emitter"
    if obj.library is not None or obj.data.library is not None \
            or getattr(obj, "override_library", None) is not None:
        return False, "linked library data"
    if obj.instance_type != 'NONE':
        return False, "instancer (instance_type=%s) -- v1 does not LOD instancers" % obj.instance_type
    ad = obj.animation_data
    if ad is not None and ad.action is None and len(ad.nla_tracks) > 0:
        return False, "NLA-only animation (LOD would not follow it)"
    return True, None


def triage_scene(objects, settings_scope="ALL", selection=None,
                   collection=None):
    """Filter + group. Returns:
        eligible: list of objects (in stable name order)
        skipped:  list of (obj, reason)
        groups:   list of (key, [objs]) -- objects sharing one LOD mesh
    `selection` / `collection` narrow the candidate list per settings.scope.
    """
    if selection is not None:
        objects = [o for o in objects if o in selection]
    if collection is not None:
        objects = [o for o in objects if o.name in collection.all_objects]

    eligible, skipped = [], []
    for obj in sorted(objects, key=lambda o: o.name):
        ok, reason = triage_object(obj)
        if ok:
            eligible.append(obj)
        else:
            skipped.append((obj, reason))

    groups = {}
    for obj in eligible:
        groups.setdefault(group_key(obj), []).append(obj)
    return eligible, skipped, list(groups.values())


def transparent_objects(eligible):
    """Informational list for the report (not a skip reason in M2)."""
    out = []
    for obj in eligible:
        mats = {slot.material for slot in obj.material_slots if slot.material}
        if any(compat.material_is_transparent(m) for m in mats):
            out.append(obj.name)
    return out