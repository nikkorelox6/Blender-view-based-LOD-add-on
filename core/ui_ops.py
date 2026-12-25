"""Operators + the generate pipeline (M2 baseline: Decimate only).

run_generate() is a plain function returning a report list so that
`regenerate` and the headless tests can call it without an operator context.
One failing group never stops the batch (spec acceptance, exercised here
already even though batch mode lands in M4).
"""

import json

import bpy

from . import compat, triage, prep, lod_table, links, restore
from . import views as views_mod


# --------------------------------------------------------------------------
# the pipeline
# --------------------------------------------------------------------------

def _candidates(scene, settings):
    if settings.scope == 'SELECTION':
        return list(bpy.context.selected_objects), "selection"
    if settings.scope == 'COLLECTION':
        coll = bpy.data.collections.get(settings.collection_name)
        if coll is None:
            return None, "collection '%s' not found" % settings.collection_name
        return list(coll.all_objects), "collection '%s'" % coll.name
    return list(bpy.context.view_layer.objects), "all objects in view layer"


def _set_lod_props(lod, src_uuid, level, ratio):
    lod[links.K_LOD_SOURCE] = src_uuid
    lod[links.K_LOD_LEVEL] = int(level)
    lod[links.K_LOD_RATIO] = float(ratio)
    lod[links.K_LOD_JOB] = "decimate"


def _hide_source(src):
    src.hide_viewport = True
    src.hide_render = True
    try:
        for vl in bpy.context.scene.view_layers:
            src.hide_set(True, view_layer=vl)
    except (RuntimeError, TypeError):
        pass


def _remove_previous_lods(group):
    """Delete LOD objects produced by an earlier generate for this group.

    Matches by source uuid (robust across renames). Mesh datablocks are
    removed only when they lose their last user and carry the LOD suffix.
    Bookkeeping properties on the SOURCES are left untouched so that
    Show Originals can still restore the true pre-generation flags.
    """
    uuids = set()
    for m in group:
        u = m.get(links.K_UUID, None)
        if isinstance(u, str):
            uuids.add(u)
    if not uuids:
        return
    removed = 0
    for lod in links.find_lod_objects():
        if lod.get(links.K_LOD_SOURCE, None) in uuids:
            me = lod.data
            bpy.data.objects.remove(lod, do_unlink=True)
            removed += 1
            if me is not None and me.users == 0 and "_LOD" in me.name:
                bpy.data.meshes.remove(me)
    if removed:
        prep.cleanup_orphan_lod_meshes()


def _unhide(obj):
    obj.hide_viewport = False
    obj.hide_render = False
    try:
        for vl in bpy.context.scene.view_layers:
            obj.hide_set(False, view_layer=vl)
    except (RuntimeError, TypeError):
        pass


def run_generate(scene):
    report = []
    settings = scene.vlod_settings
    report.append("vLOD M2 BASELINE — Decimate only. The paper's "
                  "appearance-driven optimisation is NOT applied yet (M3).")
    report.append("Blender %s | scope: " % compat.version_string(), )

    objs, scope_desc = _candidates(scene, settings)
    if objs is None:
        report.append("ERROR: %s" % scope_desc)
        scene["vl_report"] = "\n".join(report)
        return report
    report[-1] += scope_desc

    eligible, skipped, groups = triage.triage_scene(objs)
    report.append("Candidates: %d | eligible: %d | skipped: %d"
                  % (len(objs), len(eligible), len(skipped)))
    for obj, reason in skipped:
        report.append("  SKIPPED %s: %s" % (obj.name, reason))

    transp = triage.transparent_objects(eligible)
    if transp:
        report.append("  INFO: transparent/volumetric materials (kept in M2, "
                      "matters for M3 bake): %s" % ", ".join(transp))

    resolved, missing = views_mod.resolve_all_views(scene)
    if missing:
        report.append("  WARNING: views with missing cameras: %s"
                      % ", ".join(missing))
    report.append("Views used: %d%s" % (
        len(resolved), "" if resolved else
        " (none -> offscreen policy decides every level)"))

    links.ensure_management_collection(scene)
    n_ok = 0
    n_err = 0
    for group in groups:
        rep = group[0]
        mesh_name = rep.data.name
        try:
            # re-generate safety: drop LODs from any previous run for this
            # group (name collisions + stale meshes). Hide-state records are
            # NOT cleared here -- record_hide_state is idempotent, so the
            # true pre-generation flags survive repeated generates.
            _remove_previous_lods(group)
            levels = lod_table.generated_levels_for(rep, settings)[0]
            ratios = settings.ratios
            uuid = links.get_or_create_uuid(rep)
            level_tris = {}
            shared_mesh = None
            for level in levels:
                ratio = ratios[level]
                lod, info = prep.build_lod_object(
                    rep, level, ratio, settings.min_tris)
                # move out of the scene-root staging slot into the real
                # collections (source's collections + management)
                links.link_lod_like_source(lod, rep)
                sc = bpy.context.scene.collection
                if lod.name in sc.objects:
                    sc.objects.unlink(lod)
                _set_lod_props(lod, uuid, level, info["ratio_effective"])
                _unhide(lod)
                level_tris[level] = info["tris_lod"]
                shared_mesh = lod.data
                # remaining members of the group: same mesh, own transform/
                # parent/action; modifiers must go (geometry is baked in)
                for m in group[1:]:
                    mlod = m.copy()
                    mlod.name = "%s_LOD%d" % (m.name, level)
                    mlod.data = shared_mesh
                    for mod in list(mlod.modifiers):
                        mlod.modifiers.remove(mod)
                    links.link_lod_like_source(mlod, m)
                    msc = bpy.context.scene.collection
                    if mlod.name in msc.objects:
                        msc.objects.unlink(mlod)
                    _set_lod_props(mlod, links.get_or_create_uuid(m),
                                   level, info["ratio_effective"])
                    _unhide(mlod)
            # source bookkeeping
            rep[links.K_LEVELS] = json.dumps(levels)
            for m in group:
                links.record_hide_state(m)
                if settings.hide_originals:
                    _hide_source(m)
            n_ok += 1
            report.append("  OK %s: %d object(s), levels %s, tris %s"
                          % (mesh_name, len(group), levels,
                             {k: v for k, v in level_tris.items()}))
            if any(len(o.constraints) for o in group):
                report.append("    INFO: constraints mirrored on LODs "
                              "(constraint-driven motion follows targets)")
        except Exception as e:  # one bad group never stops the batch
            n_err += 1
            report.append("  ERROR group '%s': %s: %s"
                          % (mesh_name, type(e).__name__, e))

    report.append("Generated: %d group(s) ok, %d error(s)." % (n_ok, n_err))
    n_sel = restore.update_selection(scene, report=None)
    report.append("LOD selection applied for %d source(s)." % n_sel)

    scene["vl_report"] = "\n".join(report)
    return report


# --------------------------------------------------------------------------
# view-list helpers
# --------------------------------------------------------------------------

def _unique_name(scene, base):
    names = {it.name for it in scene.vlod_views}
    if base not in names:
        return base
    i = 2
    while "%s.%03d" % (base, i) in names:
        i += 1
    return "%s.%03d" % (base, i)


def _fill_view_item(item, view):
    item.name = view["name"]
    item.kind = view["kind"]
    item.camera_name = view.get("camera_name", "")
    item.proj = view["proj"]
    item.view_matrix = view["view_matrix"]
    item.proj_matrix = view["proj_matrix"]
    item.ortho_scale = view.get("ortho_scale", 0.0)
    item.lens_mm = view.get("lens_mm", 0.0)
    item.sensor_mm = view.get("sensor_mm", 0.0)
    item.render_res = view.get("render_res", [1920, 1080])
    item.resolution_percentage = view.get("resolution_percentage", 100)
    item.full_projection = bool(view.get("full_projection", True))


# --------------------------------------------------------------------------
# operators
# --------------------------------------------------------------------------

class VIEWLOD_OT_capture_viewport(bpy.types.Operator):
    bl_idname = "viewlod.capture_viewport"
    bl_label = "Add Current Viewport as View"
    bl_description = ("Snapshot the active 3D viewport (matrices at capture "
                      "time) into the view list")
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(name="Name", default="")

    def execute(self, context):
        scene = context.scene
        view, err = views_mod.capture_viewport(self.name or None)
        if view is None:
            self.report({'WARNING'}, err or "viewport capture failed")
            return {'CANCELLED'}
        item = scene.vlod_views.add()
        view["name"] = _unique_name(scene, view["name"])
        _fill_view_item(item, view)
        if err:
            self.report({'WARNING'}, err)
        else:
            self.report({'INFO'}, "View '%s' added" % item.name)
        return {'FINISHED'}


class VIEWLOD_OT_capture_scene_camera(bpy.types.Operator):
    bl_idname = "viewlod.capture_scene_camera"
    bl_label = "Add Scene Camera as View"
    bl_description = ("Use the scene camera; matrices are re-read live, so "
                      "moving the camera updates LOD choice")
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(name="Name", default="")

    def execute(self, context):
        scene = context.scene
        cam = scene.camera
        if cam is None or cam.type != 'CAMERA':
            self.report({'ERROR'}, "scene has no active camera")
            return {'CANCELLED'}
        view = views_mod.capture_scene_camera(cam, self.name or None)
        item = scene.vlod_views.add()
        view["name"] = _unique_name(scene, view["name"])
        _fill_view_item(item, view)
        self.report({'INFO'}, "View '%s' added (live camera)" % item.name)
        return {'FINISHED'}


class VIEWLOD_OT_remove_view(bpy.types.Operator):
    bl_idname = "viewlod.remove_view"
    bl_label = "Remove View"
    bl_options = {'REGISTER', 'UNDO'}

    view_name: bpy.props.StringProperty()

    def execute(self, context):
        views = context.scene.vlod_views
        for i, item in enumerate(views):
            if item.name == self.view_name:
                views.remove(i)
                self.report({'INFO'}, "View '%s' removed" % self.view_name)
                return {'FINISHED'}
        self.report({'WARNING'}, "view '%s' not found" % self.view_name)
        return {'CANCELLED'}


class VIEWLOD_OT_preview_view(bpy.types.Operator):
    bl_idname = "viewlod.preview_view"
    bl_label = "Preview View"
    bl_description = ("Best-effort: point the active 3D viewport at this "
                      "view (position/rotation/projection); prints the "
                      "numbers. Not a pixel-perfect match for ortho views.")
    bl_options = {'REGISTER'}

    view_name: bpy.props.StringProperty()

    def execute(self, context):
        from mathutils import Matrix
        scene = context.scene
        target = None
        for item in scene.vlod_views:
            if item.name == self.view_name:
                target = views_mod.resolve_view(dict(item.as_dict_payload()))
                break
        if target is None:
            self.report({'WARNING'}, "view '%s' not found" % self.view_name)
            return {'CANCELLED'}
        rv3d, area = compat.find_view3d_region()
        if rv3d is None:
            self.report({'WARNING'}, "no viewport to preview in "
                                     "(background mode?)")
            return {'CANCELLED'}
        # target["view_matrix"] is a FLAT row-major 16-list; use the module
        # helper (mathutils.Matrix() does not accept a flat sequence).
        vm = views_mod._list_to_mat(target["view_matrix"])
        cam_m = vm.inverted()
        done = []
        try:
            rv3d.view_perspective = 'ORTHO' if target["proj"] == 'ORTHO' \
                else 'PERSP'
            done.append("projection")
        except (AttributeError, TypeError):
            pass
        try:
            rv3d.view_location = cam_m.translation
            done.append("location")
        except (AttributeError, TypeError):
            pass
        try:
            rv3d.view_rotation = cam_m.to_3x3().to_quaternion()
            done.append("rotation")
        except (AttributeError, TypeError):
            pass
        msg = "preview applied: %s" % (", ".join(done) or "nothing")
        self.report({'INFO'}, msg)
        print("[vLOD preview] %s | pos=%s" % (msg, tuple(
            round(v, 3) for v in cam_m.translation)))
        return {'FINISHED'}


class VIEWLOD_OT_generate(bpy.types.Operator):
    bl_idname = "viewlod.generate"
    bl_label = "Generate LODs (baseline: Decimate)"
    bl_description = ("Build Decimate LOD levels for eligible objects. "
                      "NO paper optimisation in this milestone.")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        report = run_generate(context.scene)
        try:
            bpy.ops.ed.undo_push(message="vLOD Generate")
        except (RuntimeError, AttributeError):
            pass  # unavailable headless
        errors = [l for l in report if l.strip().startswith("ERROR")]
        if errors:
            self.report({'WARNING'}, "%d error line(s) — see the vLOD panel "
                                     "report" % len(errors))
        else:
            self.report({'INFO'}, "LOD generation finished — see the vLOD "
                                  "panel report")
        return {'FINISHED'}


class VIEWLOD_OT_update_selection(bpy.types.Operator):
    bl_idname = "viewlod.update_selection"
    bl_label = "Update LOD Selection"
    bl_description = ("Re-pick the visible LOD level per object from the "
                      "current views (no re-generation)")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        restore.update_selection(context.scene)
        self.report({'INFO'}, "LOD selection updated")
        return {'FINISHED'}


class VIEWLOD_OT_show_originals(bpy.types.Operator):
    bl_idname = "viewlod.show_originals"
    bl_label = "Show Originals"
    bl_description = ("Un-hide sources using their recorded pre-generation "
                      "flags; hide all LODs")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n, n_lods, problems = restore.show_originals()
        if problems:
            self.report({'WARNING'}, "restored %d source(s); hide-state "
                                     "problems: %s" % (n, ", ".join(problems)))
        else:
            self.report({'INFO'}, "Showed %d original(s), hid %d LOD(s)"
                                  % (n, n_lods))
        return {'FINISHED'}


class VIEWLOD_OT_show_lods(bpy.types.Operator):
    bl_idname = "viewlod.show_lods"
    bl_label = "Show LODs"
    bl_description = ("Show the currently-chosen LOD level per object and "
                      "hide the originals")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n = restore.show_lods(context.scene)
        self.report({'INFO'}, "LODs shown for %d object(s)" % n)
        return {'FINISHED'}


class VIEWLOD_OT_hide_lods(bpy.types.Operator):
    bl_idname = "viewlod.hide_lods"
    bl_label = "Hide LODs"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n = restore.hide_lods()
        self.report({'INFO'}, "Hid %d LOD object(s)" % n)
        return {'FINISHED'}


class VIEWLOD_OT_restore(bpy.types.Operator):
    bl_idname = "viewlod.restore"
    bl_label = "Remove All LODs + Restore"
    bl_description = ("Delete every LOD object/mesh/collection, restore the "
                      "originals' hide flags from records, verify, report")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        report = restore.remove_all_lods(restore_flags=True)
        context.scene["vl_report"] = "\n".join(report)
        try:
            bpy.ops.ed.undo_push(message="vLOD Restore")
        except (RuntimeError, AttributeError):
            pass
        bad = any(l.startswith("ERROR") for l in report)
        self.report({'WARNING' if bad else 'INFO'},
                    "Restore finished — see panel report")
        return {'FINISHED'}


class VIEWLOD_OT_debug_matrices(bpy.types.Operator):
    bl_idname = "viewlod.debug_matrices"
    bl_label = "Debug: Print View Matrices"
    bl_description = ("Print every stored/resolved view + the raw viewport "
                      "matrices to the console and the report "
                      "(DESIGN_M1.md §8.4 verification)")
    bl_options = {'REGISTER'}

    def execute(self, context):
        scene = context.scene
        lines = ["--- vLOD debug matrices (Blender %s) ---"
                 % compat.version_string()]
        rv3d, area = compat.find_view3d_region()
        if rv3d is None:
            lines.append("viewport: none (headless)")
        else:
            lines.append("viewport: view_perspective=%s is_perspective=%s "
                         "area=%dx%d" % (rv3d.view_perspective,
                                         rv3d.is_perspective,
                                         area.width, area.height))
            # NB: rv3d.view_matrix / perspective_matrix are mathutils
            # Matrices (4 rows); flatten rows before rounding (probe34).
            lines.append("  view_matrix=%s" %
                         [round(x, 4)
                          for row in rv3d.view_matrix for x in row])
            try:
                lines.append("  perspective_matrix=%s" %
                             [round(x, 4) for row in rv3d.perspective_matrix
                              for x in row])
            except AttributeError:
                lines.append("  perspective_matrix: ABSENT")
        for item in scene.vlod_views:
            v = views_mod.resolve_view(dict(item.as_dict_payload()))
            if v is None:
                lines.append("view '%s': CAMERA MISSING" % item.name)
                continue
            lines.append("view '%s' kind=%s proj=%s full_proj=%s res=%s"
                         % (item.name, v["kind"], v["proj"],
                            v.get("full_projection"), v["render_res"]))
            lines.append("  view=%s" % [round(x, 4) for x in v["view_matrix"]])
            lines.append("  proj=%s" % [round(x, 4) for x in v["proj_matrix"]])
        text = "\n".join(lines)
        print(text)
        scene["vl_report"] = text
        return {'FINISHED'}