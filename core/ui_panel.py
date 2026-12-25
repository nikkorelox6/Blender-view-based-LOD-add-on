"""Property groups + the main sidebar panel.

Property groups carry the captured views and the user settings. Everything
here survives save+reload natively (Blender serialises PropertyGroups on
Scene). The panel is intentionally plain: M2 is a baseline, polish arrives
in M5.

Threshold semantics (lod_table.level_threshold_hit):
  SCREEN_PX  -- LOWER bounds, descending.  px >= thr[0] -> LOD0, etc.
  DISTANCE   -- UPPER bounds, ascending.   dist <= thr[0] -> LOD0, etc.
Defaults are documented here and in DESIGN_M1.md; users edit them.
"""

import bpy

from . import compat

# defaults (spec: LOD table 100/50/20/5 %, min triangle count)
DEFAULT_RATIOS = [1.0, 0.5, 0.2, 0.05]
DEFAULT_MIN_TRIS = 200
DEFAULT_PX_THRESHOLDS = [600.0, 300.0, 150.0, 60.0]
DEFAULT_DIST_THRESHOLDS = [5.0, 15.0, 40.0, 10000.0]


def _flat16(m):
    """Flatten a stored matrix property to a row-major list of 16 floats.

    Accepts both representations Blender may hand back for
    FloatVectorProperty(size=16, subtype='MATRIX'): a mathutils.Matrix
    (4 rows of 4) or a flat 16-float sequence.
    """
    out = []
    for row in m:
        try:
            out.extend(float(x) for x in row)
        except TypeError:
            out.append(float(row))
    if len(out) != 16:
        raise ValueError("matrix property has %d components, expected 16"
                         % len(out))
    return out


class VIEWLOD_PG_View(bpy.types.PropertyGroup):
    """One captured view. Matrices are row-major 4x4 stored flat (16 floats).

    kind == 'CAMERA' stores only camera_name; matrices are re-read LIVE at
    evaluation time (moving the camera updates LOD choice for free).
    VIEWPORT/SNAPSHOT store frozen matrices.
    """

    name: bpy.props.StringProperty(name="Name", default="View")
    kind: bpy.props.EnumProperty(
        name="Kind",
        items=[
            ('VIEWPORT', "Viewport", "Frozen snapshot of a 3D viewport"),
            ('CAMERA', "Scene camera", "Live: matrices follow the camera"),
            ('SNAPSHOT', "Saved snapshot", "Viewport snapshot kept as a "
                                           "named reference"),
        ],
        default='VIEWPORT',
    )
    camera_name: bpy.props.StringProperty(name="Camera", default="")
    proj: bpy.props.EnumProperty(
        name="Projection",
        items=[('PERSP', "Perspective", ""), ('ORTHO', "Orthographic", "")],
        default='PERSP',
    )
    view_matrix: bpy.props.FloatVectorProperty(
        name="View matrix", size=16, subtype='MATRIX')
    proj_matrix: bpy.props.FloatVectorProperty(
        name="Projection matrix", size=16, subtype='MATRIX')
    ortho_scale: bpy.props.FloatProperty(name="Ortho scale", default=0.0,
                                         min=0.0)
    lens_mm: bpy.props.FloatProperty(name="Lens (mm)", default=50.0, min=0.0)
    sensor_mm: bpy.props.FloatProperty(name="Sensor (mm)", default=36.0,
                                       min=0.0)
    render_res: bpy.props.IntVectorProperty(name="Resolution", size=2,
                                            default=(1920, 1080))
    resolution_percentage: bpy.props.IntProperty(
        name="Res %", default=100, min=1, max=100)
    full_projection: bpy.props.BoolProperty(
        name="Full projection captured", default=True,
        description="True when the captured projection matrix behaves like a "
                    "real clip matrix (clip.w varies with depth). False means "
                    "the 50 mm fallback lens was used -- check Debug "
                    "Matrices.")

    def as_dict_payload(self):
        """Plain-dict form used by core.views.resolve_view (keeps the views
        module independent of PropertyGroup internals).

        NB: on both 4.4 and 5.x, reading a FloatVectorProperty with
        subtype='MATRIX', size=16 returns a mathutils.Matrix (4 rows of
        Vectors), NOT a flat 16-float sequence (probe34). Flatten both
        representations defensively."""
        return {
            "name": self.name,
            "kind": self.kind,
            "camera_name": self.camera_name,
            "proj": self.proj,
            "view_matrix": _flat16(self.view_matrix),
            "proj_matrix": _flat16(self.proj_matrix),
            "ortho_scale": float(self.ortho_scale),
            "lens_mm": float(self.lens_mm),
            "sensor_mm": float(self.sensor_mm),
            "render_res": [int(self.render_res[0]), int(self.render_res[1])],
            "resolution_percentage": int(self.resolution_percentage),
            "full_projection": bool(self.full_projection),
        }


class VIEWLOD_PG_Settings(bpy.types.PropertyGroup):
    """Scene-level settings. Defaults are spec values; all editable."""

    scope: bpy.props.EnumProperty(
        name="Scope",
        items=[
            ('ALL', "All objects", "Everything in the view layer"),
            ('SELECTION', "Selection", "Only selected objects"),
            ('COLLECTION', "Collection", "Only one collection's objects"),
        ],
        default='ALL',
    )
    collection_name: bpy.props.StringProperty(
        name="Collection", default="",
        description="Name of the collection to LOD (scope=Collection)")

    metric: bpy.props.EnumProperty(
        name="Metric",
        items=[
            ('SCREEN_PX', "Screen size (px)",
             "Projected pixel size of the object; thresholds are lower "
             "bounds, descending"),
            ('DISTANCE', "Distance",
             "Distance to the nearest point of the object's bounding box; "
             "thresholds are upper bounds, ascending"),
        ],
        default='SCREEN_PX',
    )

    # LOD table: ratio per level (LOD0..LOD3) + minimum triangle count
    ratios: bpy.props.FloatVectorProperty(
        name="Decimate ratios", size=4, min=0.0, max=1.0,
        default=DEFAULT_RATIOS,
        description="LOD0..LOD3 fractions of the source triangle count. "
                    "Levels whose ratio would drop below Min triangles are "
                    "skipped (choices fall back to the nearest generated "
                    "level).")
    min_tris: bpy.props.IntProperty(
        name="Min triangles", default=DEFAULT_MIN_TRIS, min=0,
        description="A level is not generated when its ratio would keep "
                    "fewer triangles than this")

    # per-metric thresholds (editable; semantics documented on the class)
    px_thresholds: bpy.props.FloatVectorProperty(
        name="Pixel-size thresholds (LOD0..LOD3)", size=4, min=0.0,
        default=DEFAULT_PX_THRESHOLDS,
        description="SCREEN_PX mode: px >= thr -> that level. Descending.")
    dist_thresholds: bpy.props.FloatVectorProperty(
        name="Distance thresholds (LOD0..LOD3)", size=4, min=0.0,
        default=DEFAULT_DIST_THRESHOLDS,
        description="DISTANCE mode: dist <= thr -> that level. Ascending.")

    offscreen_policy: bpy.props.EnumProperty(
        name="Offscreen objects",
        items=[
            ('LOWEST', "Lowest LOD",
             "Objects outside every view get the lowest detail (default; "
             "cheapest)"),
            ('MID', "Mid LOD (LOD1)",
             "Keep a middle level -- for shadows/reflections that may still "
             "show them"),
            ('FULL', "Full LOD (LOD0)",
             "Never downgrade offscreen objects (expensive; for scenes where "
             "everything can reflect them)"),
        ],
        default='LOWEST',
    )

    hide_originals: bpy.props.BoolProperty(
        name="Hide originals after generate", default=True,
        description="Hide source objects once their LODs exist (Show "
                    "Originals restores their pre-generation flags)")

    def thresholds_for(self, metric):
        if metric == 'DISTANCE':
            return [float(t) for t in self.dist_thresholds]
        return [float(t) for t in self.px_thresholds]


class VIEWLOD_PT_main(bpy.types.Panel):
    bl_label = "vLOD (M2 Baseline)"
    bl_idname = "VIEWLOD_PT_main"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "vLOD"

    def _report(self, context):
        return context.scene.get("vl_report", "")

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        settings = scene.vlod_settings

        box = layout.box()
        box.label(text="M2 BASELINE — Decimate only.", icon='ERROR')
        box.label(text="Paper optimisation arrives in M3 "
                       "(separate CUDA worker).")

        # ---- views ------------------------------------------------------
        box = layout.box()
        box.label(text="Views", icon='RESTRICT_VIEW_OFF')
        views = scene.vlod_views
        if len(views) == 0:
            box.label(text="No views — everything uses the offscreen "
                           "policy.", icon='INFO')
        for i, item in enumerate(views):
            row = box.row(align=True)
            sub = row.row(align=True)
            sub.prop(item, "name", text="", emboss=False)
            kind_icon = 'CAMERA_DATA' if item.kind == 'CAMERA' else 'VIEW_ZOOM'
            sub.label(text=item.proj, icon=kind_icon)
            op = row.operator("viewlod.preview_view", text="",
                              icon='HIDE_OFF')
            op.view_name = item.name
            op = row.operator("viewlod.remove_view", text="", icon='X')
            op.view_name = item.name
        row = box.row(align=True)
        row.operator("viewlod.capture_viewport", text="Add Viewport")
        row.operator("viewlod.capture_scene_camera", text="Add Camera")

        # ---- scope / metric / table ------------------------------------
        box = layout.box()
        box.label(text="LOD settings", icon='PREFERENCES')
        box.prop(settings, "scope")
        if settings.scope == 'COLLECTION':
            box.prop(settings, "collection_name")
        box.prop(settings, "metric")
        if settings.metric == 'SCREEN_PX':
            box.prop(settings, "px_thresholds")
        else:
            box.prop(settings, "dist_thresholds")
        box.prop(settings, "ratios")
        box.prop(settings, "min_tris")
        box.prop(settings, "offscreen_policy")
        box.prop(settings, "hide_originals")

        # ---- actions ----------------------------------------------------
        box = layout.box()
        box.label(text="Actions", icon='PLAY')
        box.operator("viewlod.generate", icon='FILE_REFRESH')
        row = box.row(align=True)
        row.operator("viewlod.update_selection", icon='FILE_REFRESH')
        row.operator("viewlod.show_originals", icon='HIDE_ON')
        row = box.row(align=True)
        row.operator("viewlod.show_lods", icon='HIDE_OFF')
        row.operator("viewlod.hide_lods", icon='HIDE_ON')
        box.operator("viewlod.restore", icon='TRASH',
                     text="Remove All LODs + Restore")
        box.operator("viewlod.debug_matrices", icon='CONSOLE')

        # ---- report -----------------------------------------------------
        rep = self._report(context)
        if rep:
            box = layout.box()
            box.label(text="Report", icon='INFO')
            for line in rep.split("\n")[:40]:
                box.label(text=line[:80] if line else "")
            if len(rep.split("\n")) > 40:
                box.label(text="... (full text in the console)")


_CLASSES = (VIEWLOD_PG_View, VIEWLOD_PG_Settings, VIEWLOD_PT_main)
