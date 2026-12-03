# Process the 8 fallback Rodin guardian heads into lightly rigged, living game-ready GLBs
# (3-bone rig: head_root, jaw, crown + Idle & Roar clips, preserving exact 1.0 m normalized bounds).
# Note: garuda-drone is now rigged and animated by process_drone.py (13-bone pentacopter rig).
# Run: blender -b --factory-startup -P process_static.py [-- only_name ...]
import sys, os, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bpy
import numpy as np
from mathutils import Vector, Quaternion
from common import *

HEADS = ["gedung-titan", "kerbau-langit", "dewi-padi", "leviathan",
         "orangutan-purba", "komodo-agung", "penjaga-api-biru", "kapal-majapahit"]

MOBILE_TEX = 1024
FPS = 60
TAU = math.tau


def rx(d): return Quaternion((1, 0, 0), math.radians(d))
def ry(d): return Quaternion((0, 1, 0), math.radians(d))
def rz(d): return Quaternion((0, 0, 1), math.radians(d))


def rig_and_animate_head(ob, name):
    co = verts(ob)
    mn, mx = co.min(0), co.max(0)
    cx = float(0.5 * (mn[0] + mx[0]))
    cy = float(0.5 * (mn[1] + mx[1]))
    h = float(mx[2] - mn[2])
    y_span = float(mx[1] - mn[1])

    arm_data = bpy.data.armatures.new("HeadRig")
    rig = bpy.data.objects.new("HeadRig", arm_data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    eb = arm_data.edit_bones

    b_root = eb.new("head_root")
    b_root.head = Vector((cx, cy, mn[2] + h * 0.42))
    b_root.tail = Vector((cx, cy, mn[2] + h * 0.72))

    b_jaw = eb.new("jaw")
    b_jaw.head = Vector((cx, cy - y_span * 0.05, mn[2] + h * 0.28))
    b_jaw.tail = Vector((cx, mx[1] - y_span * 0.12, mn[2] + h * 0.14))
    b_jaw.parent = b_root

    b_crown = eb.new("crown")
    b_crown.head = Vector((cx, cy, mn[2] + h * 0.72))
    b_crown.tail = Vector((cx, cy, mx[2]))
    b_crown.parent = b_root

    bpy.ops.object.mode_set(mode='OBJECT')

    ob.parent = rig
    mod = ob.modifiers.new("Armature", 'ARMATURE')
    mod.object = rig
    vg_r = ob.vertex_groups.new(name="head_root")
    vg_j = ob.vertex_groups.new(name="jaw")
    vg_c = ob.vertex_groups.new(name="crown")

    # Smooth height & front-jaw weighting (front is +Y)
    jaw_z = mn[2] + h * 0.34
    crown_z = mn[2] + h * 0.70
    jaw_y = cy + y_span * 0.02
    for i in range(len(co)):
        vx, vy, vz = co[i]
        wj = float(np.clip((jaw_z - vz) / (h * 0.16), 0.0, 1.0) * np.clip((vy - jaw_y + y_span * 0.15) / (y_span * 0.30), 0.0, 1.0))
        wc = float(np.clip((vz - crown_z) / (h * 0.16), 0.0, 1.0))
        wr = max(0.0, 1.0 - wj - wc)
        tot = wr + wj + wc
        if wr > 1e-4: vg_r.add([i], wr / tot, 'REPLACE')
        if wj > 1e-4: vg_j.add([i], wj / tot, 'REPLACE')
        if wc > 1e-4: vg_c.add([i], wc / tot, 'REPLACE')

    # Author Idle (living breathing) & Roar (jaw open + tremor) clips
    rest = {b.name: b.matrix_local.to_quaternion() for b in arm_data.bones}
    rig.animation_data_create()
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='POSE')
    for pb in rig.pose.bones:
        pb.rotation_mode = 'QUATERNION'

    def write_clip(cname, frames, fn):
        act = bpy.data.actions.new(cname)
        act.use_fake_user = True
        rig.animation_data.action = act
        prev = {}
        for f in range(frames + 1):
            t = 0.0 if f == frames else f / frames
            pose = fn(t)
            for pb in rig.pose.bones:
                q_arm = pose.get(pb.name, Quaternion())
                B = rest[pb.name]
                q = B.inverted() @ q_arm @ B
                if pb.name in prev and prev[pb.name].dot(q) < 0:
                    q = -q
                prev[pb.name] = q
                pb.rotation_quaternion = q
                pb.keyframe_insert("rotation_quaternion", frame=f, group=pb.name)

    write_clip("Idle", 120, lambda t: {
        "head_root": rx(1.5 * math.sin(TAU * t)) @ rz(2.0 * math.sin(TAU * t * 0.5)),
        "jaw":       rx(-3.0 * (0.5 + 0.5 * math.sin(TAU * t))),
        "crown":     rx(1.0 * math.sin(TAU * t + 0.4)),
    })
    write_clip("Roar", 90, lambda t: (
        lambda env, vib: {
            "head_root": rx(14.0 * env + 1.5 * vib * env) @ ry(2.5 * vib * env),
            "jaw":       rx(-22.0 * env - 2.0 * vib * env),
            "crown":     rx(-4.0 * env + 2.0 * vib * env),
        }
    )(math.sin(math.pi * t) ** 1.4, math.sin(TAU * t * 9)))

    bpy.ops.object.mode_set(mode='OBJECT')
    rig.animation_data.action = bpy.data.actions["Idle"]
    bpy.context.scene.frame_start = 0
    bpy.context.scene.frame_end = 120
    return rig


only = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
for name in HEADS:
    if only and name not in only:
        continue
    v2 = "head_%s_v2.glb" % name
    src = v2 if os.path.exists(os.path.join(RODIN, v2)) else "head_%s.glb" % name
    out = os.path.join(MODELS, "heads", name + ".glb")
    reset()
    bpy.context.scene.render.fps = FPS
    ob = import_joined(os.path.join(RODIN, src), name)
    t0 = tri_count(ob)
    rotate_deg(ob, 'Z', 180)
    t1 = decimate(ob, 24000)
    normalize(ob, 'height', 1.0)
    rig_and_animate_head(ob, name)
    mn, mx = bounds(ob)
    print("PROCESSED HEAD", name, "tris", t0, "->", t1, "bounds", mn.round(3).tolist(), mx.round(3).tolist())
    stem = "head_" + name
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(BLEND, stem + ".blend"), compress=True)
    export_glb(os.path.join(BLEND, "hires", stem + ".glb"), animations=True, image_format='AUTO')
    downscale_images(MOBILE_TEX)
    export_glb(out, animations=True, image_format='JPEG', jpeg_quality=85)
    validate(out)
