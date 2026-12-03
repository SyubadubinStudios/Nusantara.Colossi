# GARUDA Drone (NPC companion): normalize the original Rodin model, cleanly detach the 5 real
# Rodin propellers at their motor shafts, build a 13-bone articulated armature (body, head,
# feather crest, 5 swept arms, 5 true-axis spinning rotors), skin cleanly with ZERO stretched faces,
# and author 5 lively animations: Hover, Fly, Scan, Hack, Alert.
# Run: blender -b --factory-startup -P process_drone.py
# Convention: faces Blender +Y (= glTF -Z), width = 0.6 m, centered X/Y, bottom Z = 0.
import sys, os, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy, bmesh
import numpy as np
from mathutils import Matrix, Vector, Quaternion
from common import *

FPS = 60
TAU = math.tau

reset()
bpy.context.scene.render.fps = FPS
ob = import_joined(os.path.join(RODIN, "garuda-drone.glb"), "GarudaDrone")
t0 = tri_count(ob)
rotate_deg(ob, 'X', -32)
rotate_deg(ob, 'Z', 180)
t1 = decimate(ob, 16000)
normalize(ob, 'width', 0.6)
print("DRONE tris", t0, "->", t1)

# ---------------------------------------------------------------- exact measured hubs & motor shafts
# Measured from top/side/front renders of normalized garuda-drone (+Y forward, +Z up, width 0.6 m):
# Each entry: (hub_pos, arm_root, shaft_axis, shaft_cut_proj, max_blade_radius)
# Note: in side_plusX & top_plusY_up:
#   FL/FR are the front swept rotors (y > 0.04, |x| ~ 0.174)
#   ML/MR are the mid swept rotors (y < -0.02, |x| ~ 0.181)
#   Rear is the tail pusher rotor (y < -0.23, x ~ 0)
# Exact rotor spinner centers (right above each motor pod cap, where the blades meet the shaft):
# From probe_drone_hubs.py:
#   FL/FR motor pod top z=0.135 -> rotor spinner at z=0.150, blades z=0.142..0.211
#   ML/MR motor pod top z=0.168 -> rotor spinner at z=0.180, blades z=0.172..0.211
#   Rear  motor pod at y=-0.238 -> rotor spinner at y=-0.252, z=0.090, blades y=-0.232..-0.325
HUBS = {
    "FL":   (Vector((-0.175,  0.142, 0.152)), Vector((-0.048,  0.035, 0.112)), Vector(( 0.00, -0.22, 0.975)).normalized(), -0.010, 0.155),
    "FR":   (Vector(( 0.175,  0.142, 0.152)), Vector(( 0.048,  0.035, 0.112)), Vector(( 0.00, -0.22, 0.975)).normalized(), -0.010, 0.155),
    "ML":   (Vector((-0.181, -0.090, 0.180)), Vector((-0.050, -0.042, 0.125)), Vector(( 0.00,  0.05, 0.999)).normalized(), -0.010, 0.160),
    "MR":   (Vector(( 0.181, -0.090, 0.180)), Vector(( 0.050, -0.042, 0.125)), Vector(( 0.00,  0.05, 0.999)).normalized(), -0.010, 0.160),
    "Rear": (Vector(( 0.000, -0.254, 0.086)), Vector(( 0.000, -0.115, 0.112)), Vector(( 0.00, -0.35, 0.937)).normalized(), -0.030, 0.135),
}
keys_list = list(HUBS.keys())

hub_arr = {k: np.array(v[0]) for k, v in HUBS.items()}
root_arr = {k: np.array(v[1]) for k, v in HUBS.items()}
axis_arr = {k: np.array(v[2]) for k, v in HUBS.items()}


def classify_point(p):
    # Exclude fuselage core & chin feather crest strictly
    if abs(p[0]) < 0.068 and p[1] > -0.195:
        return None
    if abs(p[0]) < 0.098 and p[1] > 0.080 and p[2] < 0.095:
        return None
    best_k = None
    best_d = 1e9
    for k, (hub_v, root_v, ax_v, cut_p, max_r) in HUBS.items():
        h = hub_arr[k]; ax = axis_arr[k]; ra = root_arr[k]
        rel = p - h
        proj = float(np.dot(rel, ax))
        rad = float(np.linalg.norm(rel - proj * ax))
        # Reject the arm boom tube strictly (keep arms 100% attached to arm.*!)
        ab = (h - ax * 0.025) - ra
        t_arm = float(np.clip(np.dot(p - ra, ab) / max(1e-8, np.dot(ab, ab)), 0.0, 1.0))
        d_arm = float(np.linalg.norm(p - (ra + t_arm * ab)))
        if k == "Rear":
            if t_arm < 0.92 and d_arm < 0.028 and p[1] > -0.242:
                continue
            if p[1] < -0.232 and rad < max_r and proj > cut_p - 0.055 and proj < 0.060:
                d = float(np.linalg.norm(rel))
                if d < best_d: best_d = d; best_k = k
        else:
            if (k.endswith("L") and p[0] > -0.055) or (k.endswith("R") and p[0] < 0.055):
                continue
            if k.startswith("F") and p[1] < 0.015:
                continue
            if k.startswith("M") and p[1] > 0.025:
                continue
            if d_arm < 0.028 and proj < 0.005:
                continue
            # Blades & spinner sit strictly above the motor pod cap (`proj > cut_p`), never below the motor pod!
            if rad < max_r and proj > cut_p and proj < 0.075:
                d = float(np.linalg.norm(rel))
                if d < best_d: best_d = d; best_k = k
    return best_k


# Do clean face labeling using a face int layer so labels survive bmesh.ops.split_edges identically!
bm = bmesh.new()
bm.from_mesh(ob.data)
bm.faces.ensure_lookup_table()
own_layer = bm.faces.layers.int.new("rotor_own")  # 0 = body/arm, 1..5 = keys_list[id-1]
key_to_id = {k: i + 1 for i, k in enumerate(keys_list)}

# Classify connected islands unanimously when an island is clearly a propeller blade (or leave body/arm intact)
visited_f = set()
for f in bm.faces:
    if f.index in visited_f:
        continue
    stack = [f]; comp = []; visited_f.add(f.index)
    while stack:
        cur = stack.pop(); comp.append(cur)
        for e in cur.edges:
            for nf in e.link_faces:
                if nf.index not in visited_f:
                    visited_f.add(nf.index); stack.append(nf)
    pts = np.array([list(cf.calc_center_median()) for cf in comp])
    owners = [classify_point(pt) for pt in pts]
    non_none = [o for o in owners if o is not None]
    # If this island touches the central fuselage, never assign it as a whole rotor island
    touches_body = bool(np.any((np.abs(pts[:, 0]) < 0.07) & (pts[:, 1] > -0.18)))
    if not touches_body and len(non_none) >= len(comp) * 0.55 and len(comp) < 2500:
        maj = key_to_id[max(set(non_none), key=non_none.count)]
        for cf in comp:
            cf[own_layer] = maj
    else:
        for cf, ow in zip(comp, owners):
            cf[own_layer] = key_to_id[ow] if ow is not None else 0

# Morphological cleanup (2 rounds): remove tiny isolated 1-10 face rotor specks on the arm/pod
for _ in range(2):
    changes = []
    for f in bm.faces:
        oid = f[own_layer]
        nbr_oids = [nf[own_layer] for e in f.edges for nf in e.link_faces if nf != f]
        if nbr_oids and all(n != oid for n in nbr_oids):
            changes.append((f, max(set(nbr_oids), key=nbr_oids.count)))
    for f, n_oid in changes:
        f[own_layer] = n_oid

seam_edges = [e for e in bm.edges if len({lf[own_layer] for lf in e.link_faces}) > 1]
if seam_edges:
    bmesh.ops.split_edges(bm, edges=seam_edges)
print("DRONE SPLIT SEAM EDGES:", len(seam_edges))

bm.verts.ensure_lookup_table()
bm.faces.ensure_lookup_table()
vert_rotor = np.zeros(len(bm.verts), dtype=np.int32)
for f in bm.faces:
    oid = f[own_layer]
    for v in f.verts:
        vert_rotor[v.index] = oid

# Refine each rotor's exact spin center from the median/center of its innermost hub vertices!
co_split = np.array([list(v.co) for v in bm.verts], dtype=np.float64)
refined_hubs = {}
for k, (hub_v, root_v, ax_v, cut_p, max_r) in HUBS.items():
    oid = key_to_id[k]
    pts = co_split[vert_rotor == oid]
    if len(pts) > 20:
        # Use median of points closest to the initial hub estimate (spinner cap center!)
        d = np.linalg.norm(pts - np.array(hub_v), axis=1)
        inner = pts[d < np.percentile(d, 20)]
        h_ref = Vector(inner.mean(0).tolist())
        refined_hubs[k] = (h_ref, root_v, ax_v)
    else:
        refined_hubs[k] = (hub_v, root_v, ax_v)

bm.to_mesh(ob.data)
bm.free()
ob.data.update()

co = verts(ob)
n_verts = len(co)

# ---------------------------------------------------------------- 13-bone armature
arm_data = bpy.data.armatures.new("GarudaDroneRig")
rig = bpy.data.objects.new("GarudaDroneRig", arm_data)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode='EDIT')
eb = arm_data.edit_bones


def bone(name, head, tail, parent=None, connect=False):
    b = eb.new(name)
    b.head = Vector(head)
    b.tail = Vector(tail)
    if parent:
        b.parent = eb[parent]
        b.use_connect = connect
    return b


bone("body",  (0.0, -0.06, 0.115), (0.0, 0.05, 0.122))
bone("head",  (0.0,  0.04, 0.122), (0.0, 0.155, 0.092), "body")
bone("crest", (0.0,  0.10, 0.050), (0.0, 0.280, 0.012), "body")

for key, (hub, root_pt, axis) in refined_hubs.items():
    bone("arm." + key, root_pt, hub, "body")
    bone("rotor." + key, hub, hub + axis * 0.055, "arm." + key)

bpy.ops.object.mode_set(mode='OBJECT')

# ---------------------------------------------------------------- clean skinning
ob.parent = rig
mod = ob.modifiers.new("Armature", 'ARMATURE')
mod.object = rig

bone_names = [b.name for b in arm_data.bones]
vgs = {n: ob.vertex_groups.new(name=n) for n in bone_names}
W = np.zeros((n_verts, len(bone_names)), dtype=np.float32)
bidx = {n: i for i, n in enumerate(bone_names)}


def seg_dist(p, a, b):
    ab = b - a
    t = np.clip(np.dot(p - a, ab) / max(1e-8, np.dot(ab, ab)), 0.0, 1.0)
    return float(np.linalg.norm(p - (a + t * ab))), float(t)


body_a, body_b = np.array([0.0, -0.08, 0.115]), np.array([0.0, 0.04, 0.120])
head_a, head_b = np.array([0.0,  0.055, 0.122]), np.array([0.0, 0.155, 0.095])
crest_a, crest_b = np.array([0.0, 0.105, 0.052]), np.array([0.0, 0.285, 0.012])

for i in range(n_verts):
    oid = int(vert_rotor[i])
    if oid > 0:
        W[i, bidx["rotor." + keys_list[oid - 1]]] = 1.0
        continue
    p = co[i]
    arm_scores = []
    for k in keys_list:
        d, t_seg = seg_dist(p, root_arr[k], hub_arr[k])
        arm_scores.append((d, t_seg, k))
    arm_scores.sort(key=lambda x: x[0])
    d_arm, t_seg, k_arm = arm_scores[0]
    d_body, _ = seg_dist(p, body_a, body_b)

    if abs(p[0]) < 0.092 and p[1] > 0.095 and p[2] < 0.088:
        t_c = np.clip((p[1] - 0.095) / 0.055, 0.0, 1.0)
        W[i, bidx["crest"]] = t_c
        W[i, bidx["body"]] = 1.0 - t_c
    elif d_arm < d_body * 0.90 and ((k_arm == "Rear" and p[1] < -0.10) or (k_arm != "Rear" and abs(p[0]) > 0.042)):
        t_a = np.clip(t_seg * 2.5, 0.0, 1.0)
        W[i, bidx["arm." + k_arm]] = t_a
        W[i, bidx["body"]] = 1.0 - t_a
    elif p[1] > 0.045 and p[2] >= 0.070:
        t_h = np.clip((p[1] - 0.045) / 0.045, 0.0, 1.0)
        W[i, bidx["head"]] = t_h
        W[i, bidx["body"]] = 1.0 - t_h
    else:
        W[i, bidx["body"]] = 1.0

# Smooth non-rotor weights slightly across non-rotor edges
adj = [[] for _ in range(n_verts)]
for e in ob.data.edges:
    a, b = e.vertices[0], e.vertices[1]
    if vert_rotor[a] == 0 and vert_rotor[b] == 0:
        adj[a].append(b); adj[b].append(a)

for _ in range(2):
    W_new = W.copy()
    for i in range(n_verts):
        if vert_rotor[i] > 0 or not adj[i]:
            continue
        W_new[i] = 0.65 * W[i] + 0.35 * W[adj[i]].mean(axis=0)
    W = W_new

rotor_counts = {k: 0 for k in keys_list}
for i in range(n_verts):
    oid = int(vert_rotor[i])
    if oid > 0:
        k = keys_list[oid - 1]
        rotor_counts[k] += 1
        vgs["rotor." + k].add([i], 1.0, 'REPLACE')
        continue
    row = W[i]
    top = np.argpartition(row, -4)[-4:]
    vals = row[top]
    s_v = float(vals.sum())
    if s_v > 1e-6:
        for gi, wv in zip(top, vals / s_v):
            if wv > 1e-4:
                vgs[bone_names[int(gi)]].add([i], float(wv), 'REPLACE')
    else:
        vgs["body"].add([i], 1.0, 'REPLACE')

print("DRONE ROTOR VERT COUNTS:", rotor_counts)

# ---------------------------------------------------------------- 5 lively animations (60 fps)
rest = {b.name: b.matrix_local.to_quaternion() for b in arm_data.bones}
rest3 = {b.name: b.matrix_local.to_3x3() for b in arm_data.bones}


def rx(d): return Quaternion((1, 0, 0), math.radians(d))
def ry(d): return Quaternion((0, 1, 0), math.radians(d))
def rz(d): return Quaternion((0, 0, 1), math.radians(d))


ROTOR_DIR = {"FL": 1, "FR": -1, "ML": -1, "MR": 1, "Rear": 1}


def make_clip(name, frames, fn, spin_turns=6):
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    rig.animation_data.action = act
    prev = {}
    for f in range(frames + 1):
        t = f / frames
        t_loop = 0.0 if f == frames else t
        pose, body_off = fn(t_loop)
        for pb in rig.pose.bones:
            if pb.name.startswith("rotor."):
                rk = pb.name.split(".")[1]
                angle = ROTOR_DIR[rk] * TAU * spin_turns * t
                q = Quaternion((0, 1, 0), angle)
            else:
                q_arm = pose.get(pb.name, Quaternion())
                B = rest[pb.name]
                q = B.inverted() @ q_arm @ B
            if pb.name in prev and prev[pb.name].dot(q) < 0:
                q = -q
            prev[pb.name] = q
            pb.rotation_quaternion = q
            pb.keyframe_insert("rotation_quaternion", frame=f, group=pb.name)
            if pb.name == "body":
                pb.location = rest3["body"].inverted() @ body_off
                pb.keyframe_insert("location", frame=f, group=pb.name)


def anim_hover(t):
    s1 = math.sin(TAU * t)
    s2 = math.sin(TAU * t * 2)
    c1 = math.cos(TAU * t)
    pose = {
        "body":  ry(3.5 * c1) @ rx(2.5 * s1),
        "head":  rz(14.0 * math.sin(TAU * t + 0.4)) @ rx(-4.0 + 4.0 * s2) @ ry(5.0 * s1),
        "crest": rx(-6.0 + 5.0 * s1),
        "arm.FL": ry(3.0 * s2), "arm.FR": ry(-3.0 * s2),
        "arm.ML": ry(2.5 * c1), "arm.MR": ry(-2.5 * c1),
        "arm.Rear": rx(3.0 * s1),
    }
    return pose, Vector((0.014 * c1, 0.008 * s2, 0.018 * s1))


def anim_fly(t):
    s1 = math.sin(TAU * t)
    pose = {
        "body":  rx(-14.0 + 2.0 * s1) @ ry(2.5 * math.cos(TAU * t)),
        "head":  rx(12.0 - 1.5 * s1) @ rz(3.0 * math.cos(TAU * t)),
        "crest": rx(10.0 + 3.0 * s1),
        "arm.FL": rz(-6.0) @ ry(4.0 + 2.0 * s1),  "arm.FR": rz(6.0) @ ry(-4.0 - 2.0 * s1),
        "arm.ML": rz(-5.0) @ ry(3.0 + 2.0 * s1),  "arm.MR": rz(5.0) @ ry(-3.0 - 2.0 * s1),
        "arm.Rear": rx(-6.0 + 2.0 * s1),
    }
    return pose, Vector((0.0, 0.010, 0.010 * s1))


def anim_scan(t):
    sweep = math.sin(TAU * t)
    pulse = math.sin(TAU * t * 3)
    pose = {
        "body":  rx(8.0 + 2.0 * pulse) @ rz(8.0 * sweep),
        "head":  rz(26.0 * sweep) @ rx(-10.0 + 3.0 * pulse),
        "crest": rx(-16.0 + 6.0 * pulse),
        "arm.FL": ry(-9.0 + 3.0 * pulse), "arm.FR": ry(9.0 - 3.0 * pulse),
        "arm.ML": ry(-7.0 + 3.0 * pulse), "arm.MR": ry(7.0 - 3.0 * pulse),
        "arm.Rear": rx(9.0 + 3.0 * pulse),
    }
    return pose, Vector((0.0, -0.006, 0.024 + 0.012 * pulse))


def anim_hack(t):
    vib = math.sin(TAU * t * 6)
    s1 = math.sin(TAU * t)
    pose = {
        "body":  rx(-10.0 + 1.5 * vib) @ ry(2.0 * s1),
        "head":  rx(8.0 + 1.5 * vib),
        "crest": rx(-12.0 + 4.0 * vib),
        "arm.FL": ry(-10.0 + 2.0 * vib) @ rz(5.0), "arm.FR": ry(10.0 - 2.0 * vib) @ rz(-5.0),
        "arm.ML": ry(-8.0 + 2.0 * vib),            "arm.MR": ry(8.0 - 2.0 * vib),
        "arm.Rear": rx(-9.0 + 2.5 * vib),
    }
    return pose, Vector((0.004 * vib, -0.012 + 0.006 * vib, 0.008 * s1))


def anim_alert(t):
    bob = math.sin(TAU * t * 2)
    glance = math.sin(TAU * t)
    pose = {
        "body":  rx(6.0 * bob) @ ry(10.0 * glance),
        "head":  rz(22.0 * glance) @ rx(-6.0 * bob),
        "crest": rx(-14.0 + 7.0 * abs(bob)),
        "arm.FL": ry(-6.0 * bob), "arm.FR": ry(6.0 * bob),
        "arm.ML": ry(-6.0 * bob), "arm.MR": ry(6.0 * bob),
        "arm.Rear": rx(8.0 * bob),
    }
    return pose, Vector((0.018 * glance, 0.0, 0.025 * bob))


if rig.animation_data is None:
    rig.animation_data_create()
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode='POSE')
for pb in rig.pose.bones:
    pb.rotation_mode = 'QUATERNION'

make_clip("Hover", 120, anim_hover, spin_turns=8)
make_clip("Fly",    60, anim_fly,   spin_turns=6)
make_clip("Scan",   96, anim_scan,  spin_turns=9)
make_clip("Hack",   60, anim_hack,  spin_turns=7)
make_clip("Alert",  54, anim_alert, spin_turns=6)

bpy.ops.object.mode_set(mode='OBJECT')
rig.animation_data.action = bpy.data.actions["Hover"]
bpy.context.scene.frame_start = 0
bpy.context.scene.frame_end = 120

print("DRONE ACTIONS:", [(a.name, tuple(a.frame_range)) for a in bpy.data.actions])
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(BLEND, "garuda-drone.blend"), compress=True)
export_glb(os.path.join(BLEND, "hires", "garuda-drone.glb"), animations=True, image_format='AUTO')
downscale_images(1024)
out = os.path.join(MODELS, "garuda-drone.glb")
export_glb(out, animations=True, image_format='JPEG', jpeg_quality=85)
validate(out)
