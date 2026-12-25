"""Custom properties + collection bookkeeping (survives save + reload).

Everything the add-on needs to find its own output later lives in IDProperty
custom properties (verified round-trip on both builds, probe31: list and
group props survive; dict access obj['x'] works on 4.4.3 and 5.4.0):

  source objects:
      vlod_uuid          str   stable id, created on first generate
      vlod_prev_hide_vp  int   0/1 hide_viewport before we hid it
      vlod_prev_hide_re  int   0/1 hide_render  before we hid it
      vlod_prev_hidden   str   JSON {view_layer_name: bool} (eye icon state)
      vlod_levels        str   JSON list of generated level indices
      vlod_lod_mesh      str   name of the shared LOD mesh (per group)
  LOD objects:
      vlod_lod_source    str   the source's vlod_uuid
      vlod_lod_level     int   0..3
      vlod_lod_ratio     float effective decimate ratio
      vlod_lod_job       str   "decimate" (M2) / "optimized" (M3+)
  scene:
      vl_report          str   last report text (shown in the panel)

The management collection "vlod_LODs" holds every LOD object as well, so
"Remove all LODs" has one authoritative place to look (plus the property
scan, which is the fallback).
"""

import json
import uuid

import bpy

MANAGEMENT_COLLECTION = "vlod_LODs"

# custom-property keys (module-level constants so restore.py can't typo them)
K_UUID = "vlod_uuid"
K_PREV_HIDE_VP = "vlod_prev_hide_vp"
K_PREV_HIDE_RE = "vlod_prev_hide_re"
K_PREV_HIDDEN = "vlod_prev_hidden"
K_LEVELS = "vlod_levels"
K_LOD_MESH = "vlod_lod_mesh"
K_LOD_SOURCE = "vlod_lod_source"
K_LOD_LEVEL = "vlod_lod_level"
K_LOD_RATIO = "vlod_lod_ratio"
K_LOD_JOB = "vlod_lod_job"


def get_or_create_uuid(obj):
    u = obj.get(K_UUID, None)
    if isinstance(u, str) and u:
        return u
    u = str(uuid.uuid4())
    obj[K_UUID] = u
    return u


def record_hide_state(obj):
    """Snapshot the object's visibility flags before hiding (idempotent:
    never overwrites an existing record)."""
    if K_PREV_HIDE_VP in obj.keys():
        return  # already recorded; re-recording would lose the true original
    obj[K_PREV_HIDE_VP] = int(obj.hide_viewport)
    obj[K_PREV_HIDE_RE] = int(obj.hide_render)
    hidden = {}
    vl = bpy.context.view_layer
    if vl is not None:
        try:
            for vl in bpy.context.scene.view_layers:
                hidden[vl.name] = bool(obj.hide_get(view_layer=vl))
        except (RuntimeError, TypeError):
            pass
    obj[K_PREV_HIDDEN] = json.dumps(hidden)


def restore_hide_state(obj):
    """Undo exactly what hide_originals did. Returns True on success."""
    ok = True
    if K_PREV_HIDE_VP in obj.keys():
        obj.hide_viewport = bool(int(obj[K_PREV_HIDE_VP]))
    if K_PREV_HIDE_RE in obj.keys():
        obj.hide_render = bool(int(obj[K_PREV_HIDE_RE]))
    if K_PREV_HIDDEN in obj.keys():
        try:
            hidden = json.loads(obj[K_PREV_HIDDEN])
        except ValueError:
            hidden = {}
        for vl in bpy.context.scene.view_layers:
            if vl.name in hidden:
                try:
                    obj.hide_set(bool(hidden[vl.name]), view_layer=vl)
                except (RuntimeError, TypeError):
                    ok = False
    return ok


def clear_recorded_state(obj):
    for k in (K_UUID, K_PREV_HIDE_VP, K_PREV_HIDE_RE, K_PREV_HIDDEN,
              K_LEVELS, K_LOD_MESH):
        if k in obj.keys():
            del obj[k]


def find_lod_objects():
    """All LOD objects, found by custom property (works after reload and
    regardless of collection placement)."""
    return [o for o in bpy.data.objects if K_LOD_SOURCE in o.keys()]


def find_sources_by_uuid(uuid_str):
    return [o for o in bpy.data.objects if o.get(K_UUID, None) == uuid_str]


def ensure_management_collection(scene):
    name = MANAGEMENT_COLLECTION
    coll = bpy.data.collections.get(name)
    if coll is None:
        coll = bpy.data.collections.new(name)
        scene.collection.children.link(coll)
    return coll


def remove_management_collection_if_empty():
    coll = bpy.data.collections.get(MANAGEMENT_COLLECTION)
    if coll is not None and len(coll.objects) == 0 and len(coll.children) == 0:
        bpy.data.collections.remove(coll)


def link_lod_like_source(lod, src):
    """Link the LOD into every collection the source belongs to, plus the
    management collection. Transforms/parenting are already copied by
    object.copy(); this only fixes membership."""
    mgmt = ensure_management_collection(bpy.context.scene)
    target_collections = {mgmt}
    for coll in src.users_collection:
        target_collections.add(coll)
    for coll in target_collections:
        if lod.name not in coll.objects:
            coll.objects.link(lod)