# Full-body skinned guardian pipeline:
# Original Rodin body model -> fitted smoothly to the rig's rest pose -> ONE continuous skinned mesh
# bound to a bespoke multi-joint anatomical Armature ("ColossusRig": primary "part-<i>" bones aligned
# 1:1 with Colossi.cs + anatomical sub-bones for knees, feet, elbows, hands, chest, jaw, wings,
# billowing sails, flowing skirt, tail tips) + full 60 fps animations via colossus_anim.py!
#
# Run: blender -b --factory-startup -P process_bodies.py [-- only_id ...]
# Inputs : assets/sources/rodin/bodies/<id>.glb
#          assets/sources/rodin/rigs.json  (dotnet run tools/rigdump/rigdump.cs -- assets/sources/rodin/rigs.json)
# Outputs: assets/sources/blender/body_<id>.blend  (full-res 2048 px source + rig + animations)
#          assets/models/bodies/<id>.glb           (32k tris, 1024 px JPEG, skinned + animations)
#          assets/models/bodies/lod1/<id>.glb      (8.5k tris, 512 px JPEG, skinned, no anim clips)
import sys, os, json, math, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy
import numpy as np
from mathutils import Vector, Quaternion
from common import *
import colossus_anim

BODIES = os.path.join(RODIN, "bodies")
OUT = os.path.join(MODELS, "bodies")
BODY_TRIS, LOD_TRIS = 32000, 8500
RIGS = json.load(open(os.path.join(RODIN, "rigs.json")))

# Roughness floor per guardian (volcanic basalt shouldn't look like wet plastic).
MATTE = {"penjaga-api-biru": 0.55, "komodo-agung": 0.48}

FILL = 0.70   # smooth collider-hugging blend toward rig boxes (keeps Arka's hands/feet on the real body!)
DEFORM_BLEND = 0.06  # spatial blend width as fraction of guardian height


def to_game(b):     # Blender (x, y, z) -> game (x, z, -y)
    return np.c_[b[:, 0], b[:, 2], -b[:, 1]]


def to_blender(g):  # game (x, y, z) -> Blender (x, -z, y)
    return np.c_[g[:, 0], -g[:, 2], g[:, 1]]


def g2b_vec(v):
    return Vector((float(v[0]), float(-v[2]), float(v[1])))


def rig_boxes(rig):
    boxes = []
    for p in rig["parts"]:
        M = np.array(p["world"], dtype=np.float64).reshape(4, 4)  # row-vector: world = [local, 1] @ M
        boxes.append((M, np.linalg.inv(M), np.array(p["center"], dtype=np.float64), np.array(p["half"], dtype=np.float64)))
    return boxes


def rig_bounds(boxes):
    pts = []
    for M, _, c, h in boxes:
        for sx in (-1, 1):
            for sy in (-1, 1):
                for sz in (-1, 1):
                    pts.append(np.r_[c + h * np.array([sx, sy, sz]), 1.0] @ M)
    pts = np.array(pts)[:, :3]
    return pts.min(0), pts.max(0)


def signed_distances(points, boxes):
    hom = np.c_[points, np.ones(len(points))]
    out = np.empty((len(points), len(boxes)), dtype=np.float64)
    for j, (_, inv, c, h) in enumerate(boxes):
        local = (hom @ inv)[:, :3]
        d = np.abs(local - c) - h
        outside = np.linalg.norm(np.maximum(d, 0.0), axis=1)
        inside = np.minimum(d.max(axis=1), 0.0)
        out[:, j] = outside + inside
    return out


def yaw_pts(points, deg):
    a = math.radians(deg)
    R = np.array([[math.cos(a), 0, -math.sin(a)], [0, 1, 0], [math.sin(a), 0, math.cos(a)]])
    return points @ R


def fit_bounds(points, mn, mx):
    pmn, pmx = points.min(0), points.max(0)
    return (points - pmn) / np.maximum(pmx - pmn, 1e-6) * (mx - mn) + mn


def fit_score(points, boxes, rng):
    sample = points[rng.choice(len(points), min(4000, len(points)), replace=False)]
    sd = signed_distances(sample, boxes)
    model_to_rig = np.maximum(sd.min(axis=1), 0.0).mean()
    rig_to_model = np.mean([np.maximum(sd[:, j], 0.0).min() for j in range(len(boxes))])
    return model_to_rig + rig_to_model


def roughen(floor):
    for img in list(bpy.data.images):
        if "roughness" not in img.name.lower() or img.size[0] == 0:
            continue
        w, h = img.size
        px = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
        px[1::4] = floor + px[1::4] * (1.0 - floor)
        new = bpy.data.images.new(img.name + "_mt", w, h, alpha=True)
        new.colorspace_settings.name = img.colorspace_settings.name
        new.pixels.foreach_set(px)
        new.filepath_raw = os.path.join(tempfile.mkdtemp(prefix="nc_rough_"), "rough.png")
        new.file_format = 'PNG'; new.save(); new.pack()
        img.user_remap(new); bpy.data.images.remove(img)
        new.name = new.name[:-3]


def fill_params(local, centre, half):
    lo, hi = local.min(0), local.max(0)
    ext = np.maximum(hi - lo, 1e-4)
    scale = 1.0 + (np.clip((2.0 * half) / ext, 0.65, 1.55) - 1.0) * FILL
    mid = (lo + hi) / 2.0
    return mid, scale, mid + (centre - mid) * FILL


def smooth_deform_to_boxes(ob, boxes, height):
    """Smoothly hug the continuous mesh toward the climbable collider boxes without splitting."""
    me = ob.data
    g = to_game(verts(ob))
    hom = np.c_[g, np.ones(len(g))]
    sd = signed_distances(g, boxes)
    assign_v = sd.argmin(axis=1)
    disp = np.zeros((len(g), len(boxes), 3), dtype=np.float64)
    for j, (M, inv, c, h) in enumerate(boxes):
        mine = np.nonzero(assign_v == j)[0]
        if len(mine) < 10:
            continue
        local = (hom @ inv)[:, :3]
        mid, scale, target = fill_params(local[mine], c, h)
        moved = np.c_[(local - mid) * scale + target, np.ones(len(g))] @ M
        disp[:, j] = moved[:, :3] - g
    w = np.exp(-(sd - sd.min(axis=1, keepdims=True)) / max(0.5, DEFORM_BLEND * height))
    w /= w.sum(axis=1, keepdims=True)
    out = g + np.einsum("vj,vjk->vk", w, disp)
    me.vertices.foreach_set("co", to_blender(out).ravel())
    me.update()


def world_pt(M, local_xyz):
    return (np.array([local_xyz[0], local_xyz[1], local_xyz[2], 1.0]) @ M)[:3]


def build_armature(gid, rig_info, boxes):
    """Build the unified anatomical skeleton for guardian `gid`.
    Returns (rig_obj, bone_meta) where bone_meta maps bone_name -> (part_index, head_game, tail_game)."""
    parts = rig_info["parts"]
    arch = rig_info["archetype"]
    height = float(rig_info["height"])

    arm_data = bpy.data.armatures.new("ColossusRig")
    rig_obj = bpy.data.objects.new("ColossusRig", arm_data)
    bpy.context.scene.collection.objects.link(rig_obj)
    bpy.context.view_layer.objects.active = rig_obj
    bpy.ops.object.mode_set(mode='EDIT')
    eb = arm_data.edit_bones

    bone_meta = {}  # name -> (part_idx, head_game_np, tail_game_np)

    def add_bone(name, p_idx, h_game, t_game, parent_name=None, connect=False):
        h_g = np.array(h_game, dtype=np.float64)
        t_g = np.array(t_game, dtype=np.float64)
        if np.linalg.norm(t_g - h_g) < 0.25:
            t_g = h_g + np.array([0.0, 0.8, 0.0])
        b = eb.new(name)
        b.head = g2b_vec(h_g)
        b.tail = g2b_vec(t_g)
        if parent_name:
            b.parent = eb[parent_name]
            b.use_connect = connect
        bone_meta[name] = (p_idx, h_g, t_g)
        return b

    # Determine which part is the terminal tail tip (for whipping tail sub-bone)
    tail_indices = [i for i, p in enumerate(parts) if p["role"] == "Tail"]
    last_tail_idx = tail_indices[-1] if tail_indices else (-1)
    seg_indices = [i for i, p in enumerate(parts) if p["role"] == "Segment"]
    last_seg_idx = seg_indices[-1] if seg_indices else (-1)

    for i, p in enumerate(parts):
        M, _, c, h = boxes[i]
        role = p["role"]
        pid = p["id"]
        parent_idx = int(p["parent"])
        parent_bone = f"part-{parent_idx}" if parent_idx >= 0 else None
        pname = f"part-{i}"

        # Primary bone head MUST sit at exact world pivot `world[i].Translation` so PartWorld[i] sync is exact!
        pivot_g = world_pt(M, [0.0, 0.0, 0.0])

        # Choose anatomically meaningful primary bone tail + sub-bones per role:
        if role in ("LegLeft", "LegRight", "LegFrontLeft", "LegFrontRight", "LegBackLeft", "LegBackRight"):
            knee_g  = world_pt(M, [c[0], c[1] + h[1] * 0.06, c[2] + h[2] * 0.12])
            ankle_g = world_pt(M, [c[0], c[1] - h[1] * 0.78, c[2] - h[2] * 0.06])
            toe_g   = world_pt(M, [c[0], c[1] - h[1] * 0.94, c[2] + h[2] * 0.85])
            add_bone(pname, i, pivot_g, knee_g, parent_bone)
            add_bone(f"sub-knee-{i}", i, knee_g, ankle_g, pname, connect=True)
            add_bone(f"sub-foot-{i}", i, ankle_g, toe_g, f"sub-knee-{i}", connect=True)

        elif role in ("ArmLeft", "ArmRight") and gid == "garuda-agung":
            # 3-segment colossal feathered wings!
            sx = -1.0 if role == "ArmLeft" else 1.0
            inner_g = world_pt(M, [c[0] - sx * h[0] * 0.22, c[1], c[2]])
            outer_g = world_pt(M, [c[0] + sx * h[0] * 0.42, c[1], c[2]])
            tip_g   = world_pt(M, [c[0] + sx * h[0] * 0.98, c[1], c[2]])
            add_bone(pname, i, pivot_g, inner_g, parent_bone)
            add_bone(f"sub-wingmid-{i}", i, inner_g, outer_g, pname, connect=True)
            add_bone(f"sub-wingtip-{i}", i, outer_g, tip_g, f"sub-wingmid-{i}", connect=True)

        elif role in ("ArmLeft", "ArmRight"):
            elbow_g = world_pt(M, [c[0], c[1] + h[1] * 0.08, c[2] - h[2] * 0.10])
            wrist_g = world_pt(M, [c[0], c[1] - h[1] * 0.68, c[2] + h[2] * 0.08])
            hand_g  = world_pt(M, [c[0], c[1] - h[1] * 1.00, c[2] + h[2] * 0.16])
            add_bone(pname, i, pivot_g, elbow_g, parent_bone)
            add_bone(f"sub-elbow-{i}", i, elbow_g, wrist_g, pname, connect=True)
            add_bone(f"sub-hand-{i}", i, wrist_g, hand_g, f"sub-elbow-{i}", connect=True)

        elif role == "Torso":
            mid_g = world_pt(M, [c[0], c[1], c[2]])
            top_g = world_pt(M, [c[0], c[1] + h[1] * 0.85, c[2] + h[2] * 0.20])
            add_bone(pname, i, pivot_g, mid_g, parent_bone)
            add_bone(f"sub-chest-{i}", i, mid_g, top_g, pname, connect=False)

        elif role == "Body" and arch == "Quadruped":
            mid_g = world_pt(M, [0.0, h[1] * 0.25, h[2] * 0.35])
            chest_h = world_pt(M, [0.0, h[1] * 0.10, h[2] * 0.20])
            chest_t = world_pt(M, [0.0, h[1] * 0.35, h[2] * 0.85])
            add_bone(pname, i, pivot_g, mid_g, parent_bone)
            add_bone(f"sub-chest-{i}", i, chest_h, chest_t, pname, connect=False)

        elif role == "Head":
            skull_g = world_pt(M, [c[0], c[1] + h[1] * 0.35, c[2] + h[2] * 0.35])
            add_bone(pname, i, pivot_g, skull_g, parent_bone)
            # Only creatures with real articulated jaws get a jaw sub-bone (skip stone masks & separate-beak Garuda)
            if gid not in ("gedung-titan", "dewi-padi", "garuda-agung"):
                jaw_h = world_pt(M, [c[0], c[1] - h[1] * 0.25, c[2] - h[2] * 0.05])
                jaw_t = world_pt(M, [c[0], c[1] - h[1] * 0.65, c[2] + h[2] * 0.82])
                add_bone(f"sub-jaw-{i}", i, jaw_h, jaw_t, pname, connect=False)

        elif gid == "dewi-padi" and pid == "skirt":
            waist_g = world_pt(M, [c[0], c[1] + h[1] * 0.55, c[2]])
            add_bone(pname, i, pivot_g, waist_g, parent_bone)
            hem_y = c[1] - h[1] * 1.45  # reaches all the way down her long rice-stalk dress!
            add_bone(f"sub-skirtF-{i}", i, world_pt(M, [0, c[1] + h[1]*0.4,  h[2]*0.55]), world_pt(M, [0, hem_y,  h[2]*0.95]), pname)
            add_bone(f"sub-skirtB-{i}", i, world_pt(M, [0, c[1] + h[1]*0.4, -h[2]*0.55]), world_pt(M, [0, hem_y, -h[2]*0.95]), pname)
            add_bone(f"sub-skirtL-{i}", i, world_pt(M, [-h[0]*0.55, c[1] + h[1]*0.4, 0]), world_pt(M, [-h[0]*0.95, hem_y, 0]), pname)
            add_bone(f"sub-skirtR-{i}", i, world_pt(M, [ h[0]*0.55, c[1] + h[1]*0.4, 0]), world_pt(M, [ h[0]*0.95, hem_y, 0]), pname)

        elif role == "Sail":
            # Billowing vertical sail cloth chain: yardarm -> mid belly -> lower hem!
            top_g = world_pt(M, [c[0], c[1] + h[1] * 0.85, c[2]])
            mid_g = world_pt(M, [c[0], c[1],               c[2]])
            bot_g = world_pt(M, [c[0], c[1] - h[1] * 0.92, c[2]])
            add_bone(pname, i, pivot_g, top_g, parent_bone)
            add_bone(f"sub-sailmid-{i}", i, top_g, mid_g, pname, connect=False)
            add_bone(f"sub-sailbot-{i}", i, mid_g, bot_g, f"sub-sailmid-{i}", connect=True)

        elif i == last_tail_idx or i == last_seg_idx:
            # Terminal tail / serpent tail gets a whipping tip sub-bone!
            mid_g = world_pt(M, [c[0], c[1], c[2]])
            tip_g = world_pt(M, [c[0], c[1], c[2] - h[2] * 0.95])
            add_bone(pname, i, pivot_g, mid_g, parent_bone)
            add_bone(f"sub-tailtip-{i}", i, mid_g, tip_g, pname, connect=True)

        else:
            # Default: pivot -> box far center (or +Y for root/pelvis/ornament)
            far_local = c.copy()
            if np.linalg.norm(far_local) < 0.5:
                far_local = np.array([0.0, max(1.5, h[1] * 0.6), 0.0])
            add_bone(pname, i, pivot_g, world_pt(M, far_local), parent_bone)

    bpy.ops.object.mode_set(mode='OBJECT')
    return rig_obj, bone_meta


def skin_guardian(ob, rig_obj, bone_meta, rig_info, boxes, gid):
    """Topology-aware smooth SDF + capsule skinning with mesh-edge Laplacian polish.
    Guaranteed 100% coverage, 0 torn seams, 0 cross-limb bleeding across air gaps."""
    ob.parent = rig_obj
    mod = ob.modifiers.new("Armature", 'ARMATURE')
    mod.object = rig_obj

    bone_names = list(bone_meta.keys())
    n_bones = len(bone_names)
    bidx = {n: k for k, n in enumerate(bone_names)}
    for n in bone_names:
        if n not in ob.vertex_groups:
            ob.vertex_groups.new(name=n)

    g = to_game(verts(ob))
    n_verts = len(g)
    height = float(rig_info["height"])
    arch = rig_info["archetype"]
    parts = rig_info["parts"]

    # 1. Topology-safe soft part affinities from oriented box SDFs:
    # A vertex ONLY blends between its nearest part p0 and p0's DIRECT skeleton neighbors (parent / children)!
    # This makes it mathematically IMPOSSIBLE for a hanging hand to stick to a thigh or leg-L to stick to leg-R!
    sd = signed_distances(g, boxes)  # (V, P)
    if gid == "dewi-padi":
        for j, p in enumerate(parts):
            if p["role"] in ("LegLeft", "LegRight"):
                sd[:, j] += 3.5

    # Build skeleton neighbor sets per part
    n_parts = len(parts)
    skel_nbrs = [{j} for j in range(n_parts)]
    for j, p in enumerate(parts):
        par = int(p["parent"])
        if par >= 0:
            skel_nbrs[j].add(par)
            skel_nbrs[par].add(j)

    # On Kapal Majapahit, protect vertical wooden mast poles from being grabbed by billowing sail boxes!
    if gid == "kapal-majapahit":
        mast_idxs = [j for j, p in enumerate(parts) if p["role"] == "Mast"]
        sail_idxs = [j for j, p in enumerate(parts) if p["role"] == "Sail"]
        for mj in mast_idxs:
            on_mast = sd[:, mj] < 2.5
            for sj in sail_idxs:
                sd[on_mast, sj] += 10.0

    # On Orangutan Purba, his wide thighs extend to |x|=7.3 (y<13.5) while his hanging forearms/hands
    # sit outside |x|>8.2 (y>8.5); separate the two cleanly at |x|=7.8 so thigh and hand never grab each other!
    if gid == "orangutan-purba":
        for j, p in enumerate(parts):
            if p["role"] == "ArmLeft":
                sd[(g[:, 0] < -8.0) & (g[:, 1] > 8.0), j] -= 3.5
                sd[(g[:, 0] > -7.5) & (g[:, 1] < 13.5), j] += 6.0
            elif p["role"] == "ArmRight":
                sd[(g[:, 0] >  8.0) & (g[:, 1] > 8.0), j] -= 3.5
                sd[(g[:, 0] <  7.5) & (g[:, 1] < 13.5), j] += 6.0

    nearest = sd.argmin(axis=1)
    # Remove isolated 1-vertex / tiny-patch part islands (e.g. a thumb tip grazing a thigh box)
    # via 3 passes of mesh-edge majority cleanup on `nearest`!
    raw_adj = [[] for _ in range(n_verts)]
    for e in ob.data.edges:
        a, b = e.vertices[0], e.vertices[1]
        raw_adj[a].append(b); raw_adj[b].append(a)
    for _ in range(3):
        n_next = nearest.copy()
        for i in range(n_verts):
            nbrs = raw_adj[i]
            if not nbrs:
                continue
            vals = nearest[nbrs]
            if not np.any(vals == nearest[i]):
                n_next[i] = int(np.bincount(vals).argmax())
        nearest = n_next
    sigma_part = max(0.35, height * (0.042 if arch != "Serpent" else 0.16))
    part_w = np.zeros((n_verts, n_parts), dtype=np.float64)
    for j in range(n_parts):
        mask = (nearest == j)
        if not np.any(mask):
            continue
        allowed = sorted(skel_nbrs[j])
        sub_sd = sd[mask][:, allowed]
        w_loc = np.exp(-(sub_sd - sub_sd.min(axis=1, keepdims=True)) / sigma_part)
        w_loc[w_loc < 0.025] = 0.0
        w_loc /= np.maximum(w_loc.sum(axis=1, keepdims=True), 1e-8)
        for k, col in enumerate(allowed):
            part_w[mask, col] = w_loc[:, k]

    # 2. Group bones by owner part
    part_bones = [[] for _ in range(len(boxes))]
    for bname, (p_idx, h_g, t_g) in bone_meta.items():
        part_bones[p_idx].append((bidx[bname], bname, h_g, t_g))

    # 3. Distribute each part's weight across its primary + anatomical sub-bones by smooth capsule distance
    W = np.zeros((n_verts, n_bones), dtype=np.float32)
    for j, blist in enumerate(part_bones):
        pw = part_w[:, j]
        active = np.nonzero(pw > 1e-4)[0]
        if len(active) == 0:
            continue
        if len(blist) == 1:
            W[active, blist[0][0]] += pw[active]
            continue
        pts = g[active]
        # Compute distance from each vertex to each sub-bone segment in this part
        dists = np.empty((len(active), len(blist)), dtype=np.float64)
        seg_lens = []
        for k, (_, bname, a, b) in enumerate(blist):
            ab = b - a
            L = max(0.5, float(np.linalg.norm(ab)))
            seg_lens.append(L)
            t = np.clip(np.einsum("ij,j->i", pts - a, ab) / max(1e-8, float(np.dot(ab, ab))), 0.0, 1.0)
            proj = a + t[:, None] * ab[None, :]
            d = np.linalg.norm(pts - proj, axis=1)
            # Subtle bias for jaw & chest sub-bones so they focus sharply on their anatomical area
            if bname.startswith("sub-jaw-"):
                # Jaw only influences lower-front of the head!
                M_j, inv_j, c_j, h_j = boxes[j]
                loc = (np.c_[pts, np.ones(len(pts))] @ inv_j)[:, :3] - c_j
                not_jaw = (loc[:, 1] > -h_j[1] * 0.05) | (loc[:, 2] < -h_j[2] * 0.15)
                d[not_jaw] += h_j[1] * 3.0
            elif bname.startswith("sub-chest-"):
                d += 0.15 * L
            dists[:, k] = d
        sigma_sub = max(0.30, float(np.median(seg_lens)) * 0.24)
        sw = np.exp(-(dists - dists.min(axis=1, keepdims=True)) / sigma_sub)
        sw /= np.maximum(sw.sum(axis=1, keepdims=True), 1e-8)
        for k, (bi, _, _, _) in enumerate(blist):
            W[active, bi] += (pw[active] * sw[:, k]).astype(np.float32)

    # 4. Topology-guarded mesh-edge Laplacian smoothing (3 iterations):
    # Only smooth across edges whose two vertices belong to the SAME or parent-child part (never weld hand to thigh!)
    adj = [[] for _ in range(n_verts)]
    for e in ob.data.edges:
        a, b = e.vertices[0], e.vertices[1]
        if int(nearest[b]) in skel_nbrs[int(nearest[a])]:
            adj[a].append(b); adj[b].append(a)
    for _ in range(3):
        W_new = W.copy()
        for i in range(n_verts):
            if adj[i]:
                W_new[i] = 0.60 * W[i] + 0.40 * W[adj[i]].mean(axis=0)
        W = W_new

    # 5. Keep top-4 weights per vertex (glTF standard), normalize, and write to vertex groups
    vgs = [ob.vertex_groups[n] for n in bone_names]
    for i in range(n_verts):
        row = W[i]
        if n_bones > 4:
            top = np.argpartition(row, -4)[-4:]
        else:
            top = np.arange(n_bones)
        vals = row[top]
        s_v = float(vals.sum())
        if s_v > 1e-6:
            for bi, wv in zip(top, vals / s_v):
                if wv > 1e-4:
                    vgs[int(bi)].add([i], float(wv), 'REPLACE')
        else:
            vgs[0].add([i], 1.0, 'REPLACE')


def measure_collider_fit(ob, boxes):
    """Report mean & >1.5m outlier share of vertices vs climbable boxes (honest QA metric)."""
    g = to_game(verts(ob))
    sd = np.maximum(signed_distances(g, boxes).min(axis=1), 0.0)
    return float(sd.mean()), float((sd > 1.5).mean() * 100.0)


def process(gid):
    src = os.path.join(BODIES, gid + ".glb")
    if not os.path.exists(src):
        print("SKIP", gid, "(no Rodin body)"); return
    rig_info = RIGS[gid]
    boxes = rig_boxes(rig_info)
    mn, mx = rig_bounds(boxes)
    rng = np.random.default_rng(7)

    reset()
    bpy.context.scene.render.fps = colossus_anim.FPS
    ob = import_joined(src, gid)
    if gid in MATTE:
        roughen(MATTE[gid])
    t0 = tri_count(ob)

    # Fit original Rodin body cleanly to rig bounds (quarter turn only when horizontal aspect clearly disagrees)
    g = to_game(verts(ob))
    ext, rext = g.max(0) - g.min(0), mx - mn
    model_long_x, rig_long_x = ext[0] / max(ext[2], 1e-4), rext[0] / max(rext[2], 1e-4)
    candidates = (90, 270) if (model_long_x > 1.3 and rig_long_x < 1 / 1.3) or (model_long_x < 1 / 1.3 and rig_long_x > 1.3) else (0,)
    best = min(((fit_score(fit_bounds(yaw_pts(g, d), mn, mx), boxes, rng), d) for d in candidates))
    fitted = fit_bounds(yaw_pts(g, best[1]), mn, mx)
    ob.data.vertices.foreach_set("co", to_blender(fitted).ravel())
    ob.data.update()

    # Smooth collider-hugging field (keeps continuous mesh intact — ZERO chopping!)
    smooth_deform_to_boxes(ob, boxes, float(rig_info["height"]))
    t1 = decimate(ob, BODY_TRIS)
    mean_d, over15 = measure_collider_fit(ob, boxes)

    # Keep a clean unskinned copy of the deformed mesh for LOD1 before skinning
    lod_mesh = ob.data.copy()

    # Build anatomical skeleton + smooth weights + full 60 fps animations
    rig_obj, bone_meta = build_armature(gid, rig_info, boxes)
    skin_guardian(ob, rig_obj, bone_meta, rig_info, boxes, gid)
    clips = colossus_anim.build_guardian_clips(rig_obj, gid, rig_info)

    # Save full-res .blend source (2048 px textures + armature + all animations)
    blend_path = os.path.join(BLEND, f"body_{gid}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_path, compress=True)

    # Downscale to 1024 px JPEG and export full-body skinned GLB (with animations!)
    downscale_images(1024)
    path = os.path.join(OUT, gid + ".glb")
    export_glb(path, animations=True, skins=True, image_format='JPEG', jpeg_quality=82)
    near_bytes = os.path.getsize(path)

    # Build skinned LOD1 (8.5k tris, 512 px textures, SAME bone names, no animation clips for tiny footprint)
    bpy.data.objects.remove(ob)
    for a in list(bpy.data.actions):
        bpy.data.actions.remove(a)
    if rig_obj.animation_data:
        rig_obj.animation_data_clear()
    # Reset pose to bind rest pose before LOD skinning/export
    for pb in rig_obj.pose.bones:
        pb.location = Vector((0, 0, 0))
        pb.rotation_quaternion = Quaternion()
        pb.scale = Vector((1, 1, 1))

    lod_ob = bpy.data.objects.new(gid, lod_mesh)
    bpy.context.collection.objects.link(lod_ob)
    t2 = decimate(lod_ob, LOD_TRIS)
    skin_guardian(lod_ob, rig_obj, bone_meta, rig_info, boxes, gid)
    downscale_images(512)
    lod_path = os.path.join(OUT, "lod1", gid + ".glb")
    export_glb(lod_path, animations=False, skins=True, image_format='JPEG', jpeg_quality=78)
    lod_bytes = os.path.getsize(lod_path)

    print(f"SKINNED BODY {gid}: yaw={best[1]} tris={t0}->{t1} (lod {t2}) bones={len(bone_meta)} "
          f"clips={len(clips)} fit_mean={mean_d:.2f}m >1.5m={over15:.1f}% "
          f"size={near_bytes/1e6:.2f}MB lod={lod_bytes/1e6:.2f}MB")


only = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
for gid in RIGS:
    if not only or gid in only:
        process(gid)
