# View-Based LOD add-on -- M2 BASELINE.
#
# IMPORTANT: this milestone implements the *baseline* pipeline only:
#   scene scan -> triage -> evaluated copy -> Decimate -> hide/show/restore.
# The paper's appearance-driven optimisation (Hasselgren et al. 2021,
# arXiv 2104.03989) is NOT implemented yet; that arrives in M3 via the
# separate CUDA worker. Every UI string says so on purpose.
#
# Tested against Blender 5.4.0 Alpha (primary target) and 4.4.3 (compat).
# See DESIGN_M1.md for the verified API facts this code relies on.

bl_info = {
    "name": "View-Based LOD (Baseline)",
    "author": "Geometry Optimization project",
    "version": (0, 2, 0),
    "blender": (4, 4, 0),
    "location": "3D Viewport > Sidebar (N) > vLOD",
    "description": "Baseline view-based LODs: Decimate levels + view "
                   "selection + hide/show/restore. Paper optimisation "
                   "arrives in Milestone 3 (separate CUDA worker).",
    "warning": "Milestone 2 baseline: NO appearance-driven optimisation yet.",
    "doc_url": "",
    "category": "LOD",
}

import bpy
from bpy.utils import register_class, unregister_class

from .core import compat  # noqa: F401  (records version facts, no side effects)
from .core import views, triage, prep, lod_table, links, restore  # noqa: F401
from .core import ui_ops, ui_panel  # noqa: F401

_CLASSES = (
    # property groups
    ui_panel.VIEWLOD_PG_View,
    ui_panel.VIEWLOD_PG_Settings,
    # operators
    ui_ops.VIEWLOD_OT_capture_viewport,
    ui_ops.VIEWLOD_OT_capture_scene_camera,
    ui_ops.VIEWLOD_OT_remove_view,
    ui_ops.VIEWLOD_OT_preview_view,
    ui_ops.VIEWLOD_OT_generate,
    ui_ops.VIEWLOD_OT_update_selection,
    ui_ops.VIEWLOD_OT_show_originals,
    ui_ops.VIEWLOD_OT_show_lods,
    ui_ops.VIEWLOD_OT_hide_lods,
    ui_ops.VIEWLOD_OT_restore,
    ui_ops.VIEWLOD_OT_debug_matrices,
    # panel
    ui_panel.VIEWLOD_PT_main,
)


def register():
    for cls in _CLASSES:
        register_class(cls)
    bpy.types.Scene.vlod_settings = bpy.props.PointerProperty(
        type=ui_panel.VIEWLOD_PG_Settings)
    bpy.types.Scene.vlod_views = bpy.props.CollectionProperty(
        type=ui_panel.VIEWLOD_PG_View)


def unregister():
    for name in ("vlod_settings", "vlod_views"):
        if hasattr(bpy.types.Scene, name):
            delattr(bpy.types.Scene, name)
    for cls in reversed(_CLASSES):
        unregister_class(cls)