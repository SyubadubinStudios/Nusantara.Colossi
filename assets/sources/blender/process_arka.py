# Arka: normalize the original Rodin mesh (shallow A-pose), build an anatomical 26-bone humanoid
# armature fitted directly to the mesh's 3D cross-sections, skin with clean bone-heat weights +
# isolated rigid kris-sheath weights, then author all 25 gameplay clips with arka_anim.py.
# Run: blender -b --factory-startup -P process_arka.py
# Character faces Blender +Y (= glTF -Z). Character's right side = Blender +X.
import sys, os, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy, bmesh
import numpy as np
from mathutils import Matrix, Vector
from common import *

FPS = 60
reset()
bpy.context.scene.render.fps = FPS
ob = import_joined(os.path.join(RODIN, "arka.glb"), "Arka")
t0 = tri_count(ob)
rotate_deg(ob, 'Z', 180)            # Rodin faces -Y -> now faces +Y (glTF -Z)
t1 = decimate(ob, 40000)
normalize(ob, 'height', 1.8)        # feet at Z=0, centred on X/Y
print("ARKA tris", t0, "->", t1)

# ---------------------------------------------------------------- anatomical landmark extraction
co = verts(ob)
x, y, z = co[:, 0], co[:, 1], co[:, 2]
H = 1.8


def slice_center(mask, fallback):
    if mask.sum() < 5:
        return fallback
    p = co[mask]
    return np.array([
        float(0.5 * (p[:, 0].min() + p[:, 0].max())),
        float(0.5 * (p[:, 1].min() + p[:, 1].max())),
        float(0.5 * (p[:, 2].min() + p[:, 2].max())),
    ])


# Spine S-curve from torso center band (|x| < 0.12)
def spine_y(z0, dz=0.035, default=-0.025):
    m = (np.abs(x) < 0.12) & (np.abs(z - z0) < dz)
    if m.sum() < 5:
        return default
    return float(0.5 * (y[m].min() + y[m].max()))


# Fit both arms' actual 3D centerline (z and y vary with |x| because Rodin's forearms angle forward!)
arm_xs, arm_zs, arm_ys = [], [], []
for b0 in np.arange(0.24, 0.72, 0.03):
    m = (x >= b0) & (x < b0 + 0.03) & (z > 0.98)
    if m.sum() > 5:
        arm_xs.append(b0 + 0.015)
        arm_zs.append(float(0.5 * (z[m].min() + z[m].max())))
        arm_ys.append(float(0.5 * (y[m].min() + y[m].max())))


def arm_pt(ax):
    """Interpolate (y, z) along the right arm's measured 3D centerline at |x| = ax."""
    az = float(np.interp(ax, arm_xs, arm_zs))
    ay = float(np.interp(ax, arm_xs, arm_ys))
    return ay, az


tip_x = float(np.abs(x).max())
# Measured anatomical joints from the Rodin silhouette (right side x > 0 is clean without kris):
sh_x = 0.185
sh_y, sh_z = arm_pt(0.24)
sh_z = max(sh_z, 1.355)  # deltoid rotation center
elbow_x = 0.435
elbow_y, elbow_z = arm_pt(elbow_x)
wrist_x = 0.625
wrist_y, wrist_z = arm_pt(wrist_x)
knuckle_x = 0.715
knuckle_y, knuckle_z = arm_pt(knuckle_x)
finger_tip_x = tip_x - 0.005
finger_tip_y, finger_tip_z = arm_pt(0.78)

# Right leg centerline (clean, no kris on right side; mirror to left for symmetry)
def leg_xy(z0, dz=0.03):
    m = (x > 0.025) & (x < 0.27) & (np.abs(z - z0) < dz)
    if m.sum() < 5:
        return 0.15, -0.03
    return float(np.median(x[m])), float(0.5 * (y[m].min() + y[m].max()))


hip_z = 0.85
knee_z = 0.49
ankle_z = 0.105
hip_leg_x, hip_leg_y = 0.118, spine_y(0.84)
knee_x, knee_y = leg_xy(knee_z)
ankle_x, ankle_y = leg_xy(0.16)
foot_m = (x > 0.05) & (z < 0.09)
foot_front = float(y[foot_m].max()) if foot_m.any() else 0.18
ball_y = float(ankle_y + (foot_front - ankle_y) * 0.58)
toe_y = float(foot_front - 0.012)

# Detect sheathed kris on Arka's left hip (x < -0.20, 0.45 < z < 1.02)
# Measure its exact bounds to place kris_sheath bone cleanly along the hilt -> tip axis.
kris_top = Vector((-0.215, 0.045, 0.90))
kris_bot = Vector((-0.345, 0.065, 0.48))

print("ARKA JOINTS:",
      f"sh=({sh_x:.3f},{sh_y:.3f},{sh_z:.3f})",
      f"el=({elbow_x:.3f},{elbow_y:.3f},{elbow_z:.3f})",
      f"wr=({wrist_x:.3f},{wrist_y:.3f},{wrist_z:.3f})",
      f"hip_leg=({hip_leg_x:.3f},{hip_leg_y:.3f},{hip_z:.3f})",
      f"knee=({knee_x:.3f},{knee_y:.3f},{knee_z:.3f})",
      f"ankle=({ankle_x:.3f},{ankle_y:.3f},{ankle_z:.3f})")

# ---------------------------------------------------------------- 26-bone anatomical armature
arm_data = bpy.data.armatures.new("ArkaRig")
rig = bpy.data.objects.new("ArkaRig", arm_data)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode='EDIT')
eb = arm_data.edit_bones


def bone(name, head, tail, parent=None, connect=False, roll=0.0, deform=True):
    b = eb.new(name)
    b.head = Vector(head)
    b.tail = Vector(tail)
    b.roll = roll
    b.use_deform = deform
    if parent:
        b.parent = eb[parent]
        b.use_connect = connect
    return b


y_hips = spine_y(0.86)
y_spine = spine_y(1.02)
y_chest = spine_y(1.20)
y_neck = spine_y(1.43)
y_head = spine_y(1.56)
y_crown = spine_y(1.74)

# Central spine chain
bone("hips",  (0, y_hips,  0.86), (0, y_spine, 1.01))
bone("spine", (0, y_spine, 1.01), (0, y_chest, 1.19), "hips", True)
bone("chest", (0, y_chest, 1.19), (0, y_neck,  1.44), "spine", True)
bone("neck",  (0, y_neck,  1.44), (0, y_head,  1.55), "chest", True)
bone("head",  (0, y_head,  1.55), (0, y_crown, H),    "neck", True)

# Symmetrical limbs (clavicles, arms, hands, fingers, legs, feet, toes)
for s, sx in (("R", 1), ("L", -1)):
    clav_head = (sx * 0.045, y_neck - 0.005, 1.385)
    sh_pos    = (sx * sh_x, sh_y, sh_z)
    el_pos    = (sx * elbow_x, elbow_y, elbow_z)
    wr_pos    = (sx * wrist_x, wrist_y, wrist_z)
    kn_pos    = (sx * knuckle_x, knuckle_y, knuckle_z)
    ft_pos    = (sx * finger_tip_x, finger_tip_y, finger_tip_z)

    bone("clavicle."  + s, clav_head, sh_pos, "chest", False)
    bone("upper_arm." + s, sh_pos,    el_pos, "clavicle." + s, True)
    bone("lower_arm." + s, el_pos,    wr_pos, "upper_arm." + s, True)
    bone("hand."      + s, wr_pos,    kn_pos, "lower_arm." + s, True)
    bone("fingers."   + s, kn_pos,    ft_pos, "hand." + s, True)

    hip_p   = (sx * hip_leg_x, hip_leg_y, hip_z)
    knee_p  = (sx * knee_x,    knee_y + 0.015, knee_z)  # knee slightly forward for natural flexion plane
    ankle_p = (sx * ankle_x,   ankle_y - 0.015, ankle_z)
    ball_p  = (sx * ankle_x,   ball_y,  0.032)
    toe_p   = (sx * ankle_x,   toe_y,   0.025)

    bone("upper_leg." + s, hip_p,   knee_p,  "hips", False)
    bone("lower_leg." + s, knee_p,  ankle_p, "upper_leg." + s, True)
    bone("foot."      + s, ankle_p, ball_p,  "lower_leg." + s, True)
    bone("toe."       + s, ball_p,  toe_p,   "foot." + s, True)

# Sheathed kris bone at left hip (prevents left thigh from warping the scabbard/blade)
bone("kris_sheath", kris_top, kris_bot, "hips", False, deform=True)

# Right-hand weapon socket (kept deform=False, exported as a real node under hand.R for drawn Energy Kris)
_hd = (eb["hand.R"].tail - eb["hand.R"].head).normalized()
_w = eb.new("weapon.R")
_w.head = eb["hand.R"].head + _hd * 0.055
_w.tail = _w.head + Vector((0, 0.12, 0))
_w.parent = eb["hand.R"]
_w.use_deform = False

bpy.ops.object.mode_set(mode='OBJECT')

# ---------------------------------------------------------------- skinning (bone-heat + kris isolation)
# First identify sheathed-kris vertices using connected components + spatial bounds
bm = bmesh.new()
bm.from_mesh(ob.data)
bm.verts.ensure_lookup_table()
visited = set()
kris_verts = set()
for v in bm.verts:
    if v.index in visited:
        continue
    stack = [v]
    comp = []
    visited.add(v.index)
    while stack:
        cur = stack.pop()
        comp.append(cur.index)
        for e in cur.link_edges:
            o = e.other_vert(cur)
            if o.index not in visited:
                visited.add(o.index)
                stack.append(o)
    pts = co[comp]
    # A component whose centroid lies clearly on the left-hip blade zone (outside the left leg contour)
    cx, cy, cz = pts.mean(0)
    if cx < -0.205 and 0.44 < cz < 1.04 and cy > -0.02 and len(comp) < 2500:
        kris_verts.update(comp)
# Also grab any protruding blade tip vertices outside the left thigh cylinder (x < -0.245, 0.45 < z < 0.94)
for idx in range(len(co)):
    vx, vy, vz = co[idx]
    if vx < -0.245 and 0.44 < vz < 0.96 and vy > -0.03:
        kris_verts.add(idx)
bm.free()
print("KRIS ISOLATED VERTS:", len(kris_verts))

# Temporarily set kris_sheath deform=False during automatic heat weighting so it doesn't steal thigh weights
arm_data.bones["kris_sheath"].use_deform = False

bpy.ops.object.select_all(action='DESELECT')
ob.select_set(True)
rig.select_set(True)
bpy.context.view_layer.objects.active = rig
skin_method = "automatic"
bpy.ops.object.parent_set(type='ARMATURE_AUTO')


def unweighted_ratio():
    n = 0
    for v in ob.data.vertices:
        if not any(g.weight > 1e-4 for g in v.groups):
            n += 1
    return n / len(ob.data.vertices)


ur = unweighted_ratio()
print("AUTO WEIGHTS unweighted ratio %.4f" % ur)
if ur > 0.03:
    skin_method = "envelope"
    for g in list(ob.vertex_groups):
        ob.vertex_groups.remove(g)
    ob.parent = None
    for m in list(ob.modifiers):
        ob.modifiers.remove(m)
    for b in arm_data.bones:
        b.envelope_distance = 0.10
        b.head_radius = b.tail_radius = 0.045
    bpy.ops.object.select_all(action='DESELECT')
    ob.select_set(True)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.parent_set(type='ARMATURE_ENVELOPE')
    ur = unweighted_ratio()
    print("ENVELOPE WEIGHTS unweighted ratio %.4f" % ur)

# Re-enable kris_sheath deform and cleanly assign isolated kris vertices 100% to kris_sheath
arm_data.bones["kris_sheath"].use_deform = True
vg_kris = ob.vertex_groups.get("kris_sheath") or ob.vertex_groups.new(name="kris_sheath")
if kris_verts:
    kris_list = sorted(kris_verts)
    for g in ob.vertex_groups:
        if g.name != "kris_sheath":
            g.remove(kris_list)
    vg_kris.add(kris_list, 1.0, 'REPLACE')

# Assign any remaining unweighted vertices to their nearest deforming bone segment
vg = {g.name: g for g in ob.vertex_groups}
segs = [
    (b.name, np.array(b.head_local), np.array(b.tail_local))
    for b in arm_data.bones
    if b.use_deform and b.name != "kris_sheath"
]
fixed = 0
for v in ob.data.vertices:
    if any(g.weight > 1e-4 for g in v.groups):
        continue
    p = np.array(v.co)
    best = None
    for n, a, b in segs:
        ab = b - a
        denom = max(1e-8, float(np.dot(ab, ab)))
        t = np.clip(np.dot(p - a, ab) / denom, 0.0, 1.0)
        d = float(np.linalg.norm(p - (a + t * ab)))
        if best is None or d < best[0]:
            best = (d, n)
    if best[1] not in vg:
        vg[best[1]] = ob.vertex_groups.new(name=best[1])
    vg[best[1]].add([v.index], 1.0, 'REPLACE')
    fixed += 1

# Pure-Python Laplacian weight smoothing (works reliably in headless mode without UI poll context)
# Smooths shoulder/clavicle/hip blends while keeping rigid kris_sheath and crisp fingers intact.
n_verts = len(ob.data.vertices)
n_groups = len(ob.vertex_groups)
W = np.zeros((n_verts, n_groups), dtype=np.float32)
for v in ob.data.vertices:
    for g in v.groups:
        W[v.index, g.group] = g.weight

# Build vertex adjacency
adj = [[] for _ in range(n_verts)]
for e in ob.data.edges:
    a, b = e.vertices[0], e.vertices[1]
    adj[a].append(b); adj[b].append(a)

kris_idx = ob.vertex_groups["kris_sheath"].index
for _ in range(2):
    W_new = W.copy()
    for i in range(n_verts):
        if i in kris_verts or not adj[i]:
            continue
        nbrs = [j for j in adj[i] if j not in kris_verts]
        if not nbrs:
            continue
        avg = W[nbrs].mean(axis=0)
        W_new[i] = 0.65 * W[i] + 0.35 * avg
    W = W_new

# Reinforce crisp finger curl weights beyond knuckle_x (z > 0.98)
for s, sx in (("R", 1), ("L", -1)):
    fg = ob.vertex_groups["fingers." + s].index
    hg = ob.vertex_groups["hand." + s].index
    for i in range(n_verts):
        if co[i, 2] > 0.98 and co[i, 0] * sx > knuckle_x - 0.01:
            t_f = np.clip((co[i, 0] * sx - (knuckle_x - 0.01)) / 0.04, 0.0, 1.0)
            tot = W[i, fg] + W[i, hg]
            if tot > 0.2:
                W[i, fg] = tot * (0.25 + 0.75 * t_f)
                W[i, hg] = tot - W[i, fg]

# Enforce 100% rigid kris_sheath
for i in kris_verts:
    W[i, :] = 0.0
    W[i, kris_idx] = 1.0

# Limit to top 4 weights per vertex and normalize, then write back
for g in ob.vertex_groups:
    g.remove(list(range(n_verts)))
for i in range(n_verts):
    row = W[i]
    top = np.argpartition(row, -4)[-4:]
    vals = row[top]
    s_val = float(vals.sum())
    if s_val > 1e-6:
        for gi, wv in zip(top, vals / s_val):
            if wv > 1e-4:
                ob.vertex_groups[int(gi)].add([i], float(wv), 'REPLACE')
print("SKIN", skin_method, "bones", len(arm_data.bones), "nearest-bone fixups", fixed)

# ---------------------------------------------------------------- animation (arka_anim.py)
import importlib, arka_anim
importlib.reload(arka_anim)
report = arka_anim.build_all(rig, ob)

rig.animation_data.action = bpy.data.actions["Idle"]
bpy.context.scene.frame_start = 0
bpy.context.scene.frame_end = 180
print("ACTIONS (%d):" % len(report), report)
print("MESH VALIDATE changed:", ob.data.validate(verbose=False))
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(BLEND, "arka.blend"), compress=True)
export_glb(os.path.join(BLEND, "hires", "arka.glb"), animations=True, image_format='AUTO')  # 2048 px reference
downscale_images(1024)                                   # mobile budget: 1024 px JPEG, <= 3 MB
out = os.path.join(MODELS, "arka.glb")
export_glb(out, animations=True, image_format='JPEG', jpeg_quality=85)
validate(out)
