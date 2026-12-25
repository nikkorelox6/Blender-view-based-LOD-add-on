"""View capture, projection and pixel-size metrics.

View kinds
  CAMERA    -- a scene camera; matrices are re-read LIVE on every evaluation
               (so moving the camera updates LOD choice without re-capture).
  VIEWPORT  -- snapshot of the current 3D viewport's matrices at capture time.
  SNAPSHOT  -- same as VIEWPORT, kept as a separate kind so the user can tell
               "the view I was looking at" from "the viewport right now".

Projection convention (verified probe31b on both builds):
  * camera projection via cam.calc_matrix_camera(depsgraph, x=int, y=int,
    scale_x, scale_y) -- handles sensor fit + ortho scale + pixel aspect.
  * view_matrix = cam.matrix_world.inverted()  (world -> view, -Z forward).
  * NDC = clip.xy / clip.w ; a point is BEHIND the camera when clip.w <= 0
    (equivalently view-space z >= 0). world_to_camera_view() mirrors x for
    behind points, so we never use it for visibility tests.

Viewport: RegionView3D has no lens property on either build, so we take
`perspective_matrix` and TEST whether it is a full projection (clip.w varies
with depth) or merely window*view (affine). Full -> use it directly.
Affine/absent -> build a projection with a documented 50 mm / 36 mm
assumption and flag it in the report. The Debug Matrices operator prints the
raw numbers for GUI verification (DESIGN_M1.md section 8, item 4).
"""

import math
import uuid

import bpy
from mathutils import Vector, Matrix

from . import compat

# viewport fallback aperture (only used when perspective_matrix is not a full
# projection -- flagged loudly in that case)
FALLBACK_LENS_MM = 50.0
FALLBACK_SENSOR_MM = 36.0


# --------------------------------------------------------------------------
# capture
# --------------------------------------------------------------------------

def _mat_to_list(m):
    return [float(v) for row in m for v in row]


def _list_to_mat(lst):
    return Matrix([lst[i * 4:i * 4 + 4] for i in range(4)])


def capture_scene_camera(camera, name=None):
    """Build a view dict from a scene camera object. Matrices are stored but
    kind == CAMERA re-reads live from the camera object at evaluation time."""
    scene = bpy.context.scene
    if camera.data.type == 'ORTHO':
        proj = 'ORTHO'
    else:
        proj = 'PERSP'
    return {
        "name": name or camera.name,
        "kind": "CAMERA",
        "camera_name": camera.name,
        "proj": proj,
        "view_matrix": _mat_to_list(camera.matrix_world.inverted()),
        "proj_matrix": [0.0] * 16,   # filled live by resolve()
        "ortho_scale": float(camera.data.ortho_scale),
        "lens_mm": float(camera.data.lens),
        "sensor_mm": float(camera.data.sensor_width),
        "render_res": [int(scene.render.resolution_x),
                       int(scene.render.resolution_y)],
        "resolution_percentage": int(scene.render.resolution_percentage),
    }


def capture_viewport(name=None):
    """Snapshot the active 3D viewport. Returns (view_dict, error_string)."""
    rv3d, area = compat.find_view3d_region()
    if rv3d is None:
        return None, ("no 3D viewport region available (headless?). "
                      "Use a scene camera view instead.")
    view_m = rv3d.view_matrix.copy()          # world -> view
    persp_mode = rv3d.view_perspective        # 'PERSP' | 'ORTHO' | 'CAMERA'
    proj = 'ORTHO' if persp_mode == 'ORTHO' else 'PERSP'

    P = None
    try:
        # rv3d.perspective_matrix IS already a mathutils Matrix (4 rows);
        # copying directly avoids the flat-16 assumption of _list_to_mat.
        P = Matrix(rv3d.perspective_matrix)
    except (AttributeError, TypeError):
        P = None

    full_projection = False
    if P is not None:
        full_projection = _is_full_projection(P)

    res = [int(area.width), int(area.height)] if area is not None else [1920, 1080]

    view = {
        "name": name or ("Viewport" if persp_mode != 'CAMERA' else "Viewport(cam)"),
        "kind": "VIEWPORT",
        "camera_name": "",
        "proj": proj,
        "view_matrix": _mat_to_list(view_m),
        "proj_matrix": _mat_to_list(P) if P is not None else [0.0] * 16,
        "ortho_scale": 0.0,
        "lens_mm": FALLBACK_LENS_MM,
        "sensor_mm": FALLBACK_SENSOR_MM,
        "render_res": res,
        "resolution_percentage": 100,
        "full_projection": bool(full_projection),
    }
    err = None
    if not full_projection:
        err = ("viewport perspective_matrix is not a full projection on this "
               "build/context; using %g mm lens fallback -- verify with the "
               "Debug Matrices button" % FALLBACK_LENS_MM)
    return view, err


def _is_full_projection(P, depth_a=1.0, depth_b=10.0):
    """A window*view matrix is affine (clip.w == 1 for every point); a real
    projection has clip.w == -z_view, which varies with depth."""
    if P is None:
        return False
    wa = (P @ Vector((0.0, 0.0, -depth_a, 1.0))).w
    wb = (P @ Vector((0.0, 0.0, -depth_b, 1.0))).w
    return abs(wa - wb) > 1e-6


# --------------------------------------------------------------------------
# resolve: live matrices for CAMERA views, snapshots for the rest
# --------------------------------------------------------------------------

def resolve_view(view_dict):
    """Return a dict with live view_matrix / proj_matrix / render_res filled
    in, or None when the referenced camera no longer exists."""
    v = dict(view_dict)
    scene = bpy.context.scene
    if v["kind"] == "CAMERA":
        cam = bpy.data.objects.get(v.get("camera_name", ""))
        if cam is None or cam.type != 'CAMERA':
            return None
        v["view_matrix"] = _mat_to_list(cam.matrix_world.inverted())
        dg = bpy.context.evaluated_depsgraph_get()
        cam_ev = cam.evaluated_get(dg)
        kwargs = compat.calc_matrix_camera_kwargs(cam_ev, scene, dg)
        v["proj_matrix"] = _mat_to_list(
            cam_ev.calc_matrix_camera(dg, **kwargs))
        v["render_res"] = [int(scene.render.resolution_x),
                           int(scene.render.resolution_y)]
        v["resolution_percentage"] = int(scene.render.resolution_percentage)
        v["proj"] = 'ORTHO' if cam.data.type == 'ORTHO' else 'PERSP'
        v["ortho_scale"] = float(cam.data.ortho_scale)
        v["lens_mm"] = float(cam.data.lens)
        v["sensor_mm"] = float(cam.data.sensor_width)
        v["full_projection"] = True
    else:
        # snapshot: proj_matrix already stored; sanity-check it is full
        if not v.get("full_projection", False):
            P = _list_to_mat(v["proj_matrix"]) if any(v["proj_matrix"]) else None
            v["full_projection"] = _is_full_projection(P)
            if not v["full_projection"] and v["proj"] == 'PERSP':
                P = _fallback_persp_matrix(v)
                v["proj_matrix"] = _mat_to_list(P)
                v["full_projection"] = True
    return v


def _fallback_persp_matrix(v):
    """Construct a perspective projection matching Blender's viewport
    convention with a 50 mm lens on a 36 mm sensor (documented assumption;
    only used when perspective_matrix is unavailable/affine)."""
    w, h = v["render_res"]
    if w <= 0 or h <= 0:
        w, h = 1920, 1080
    aspect = (w / h) * (1.0)  # pixel aspect assumed 1:1 for viewports
    sensor = FALLBACK_SENSOR_MM
    lens = FALLBACK_LENS_MM
    # Blender fits the sensor on the larger dimension
    if aspect >= 1.0:
        sensor_w, sensor_h = sensor, sensor / aspect
    else:
        sensor_w, sensor_h = sensor * aspect, sensor
    # simple symmetric perspective, near/far generous around view_distance
    n, f = 0.01, 10000.0
    left = -n * sensor_w / (2.0 * lens)
    right = -left
    bottom = -n * sensor_h / (2.0 * lens)
    top = -bottom
    P = Matrix.Identity(4)
    P[0][0] = 2.0 * n / (right - left)
    P[1][1] = 2.0 * n / (top - bottom)
    P[2][2] = -(f + n) / (f - n)
    P[2][3] = -2.0 * f * n / (f - n)
    P[3][2] = -1.0
    return P


# --------------------------------------------------------------------------
# metrics
# --------------------------------------------------------------------------

def view_position(v):
    """World-space position the view looks from (camera or viewport eye)."""
    V = _list_to_mat(v["view_matrix"])
    return V.inverted().translation


def project_point(v, world_pt):
    """Return (px_x, px_y, depth, clip_w). depth = distance along -Z view.
    clip_w <= 0 means behind the camera (px values are mirrored garbage)."""
    P = _list_to_mat(v["proj_matrix"])
    V = _list_to_mat(v["view_matrix"])
    p = Vector(world_pt)
    clip = P @ Vector((p.x, p.y, p.z, 1.0))
    z_view = (V @ p).z
    depth = -z_view
    w = clip.w
    rx = v["render_res"][0] * v.get("resolution_percentage", 100) / 100.0
    ry = v["render_res"][1] * v.get("resolution_percentage", 100) / 100.0
    if abs(w) < 1e-12:
        return 0.0, 0.0, depth, w
    ndc_x = clip.x / w
    ndc_y = clip.y / w
    return ((ndc_x * 0.5 + 0.5) * rx, (ndc_y * 0.5 + 0.5) * ry, depth, w)


def _bbox_min_max(pts):
    xs = [p.x for p in pts]
    ys = [p.y for p in pts]
    zs = [p.z for p in pts]
    return min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)


def bbox_pixel_size(v, corners):
    """Screen-space bounding box of world-space corners, in pixels.
    Returns (width_px, height_px, any_in_front, all_behind)."""
    pxs = []
    any_front = False
    all_behind = True
    for c in corners:
        x, y, depth, w = project_point(v, c)
        if w > 0:
            any_front = True
            all_behind = False
            pxs.append((x, y))
        else:
            all_behind = False if depth > 0 else all_behind
    if not pxs:
        return 0.0, 0.0, any_front, all_behind
    xs = [p[0] for p in pxs]
    ys = [p[1] for p in pxs]
    return max(xs) - min(xs), max(ys) - min(ys), any_front, all_behind


def bbox_on_screen(v, corners, margin=0.0):
    """True when at least one corner is in front of the camera AND its NDC
    position falls inside [-margin, 1+margin]^2."""
    P = _list_to_mat(v["proj_matrix"])
    for c in corners:
        clip = P @ Vector((c.x, c.y, c.z, 1.0))
        if clip.w <= 1e-12:
            continue
        nx = clip.x / clip.w
        ny = clip.y / clip.w
        if -margin <= nx <= 1.0 + margin and -margin <= ny <= 1.0 + margin:
            return True
    return False


def bbox_distance_to_view(v, corners):
    """Distance (world units) from the view position to the nearest point of
    the world-space AABB of `corners`."""
    pos = view_position(v)
    x0, x1, y0, y1, z0, z1 = _bbox_min_max(corners)
    cx = min(max(pos.x, x0), x1)
    cy = min(max(pos.y, y0), y1)
    cz = min(max(pos.z, z0), z1)
    return math.dist((pos.x, pos.y, pos.z), (cx, cy, cz))


def resolve_all_views(scene):
    """Resolve every stored view; returns (views, missing_names)."""
    out = []
    missing = []
    for item in scene.vlod_views:
        v = resolve_view(dict(item.as_dict_payload()))
        if v is None:
            missing.append(item.name)
        else:
            out.append(v)
    return out, missing