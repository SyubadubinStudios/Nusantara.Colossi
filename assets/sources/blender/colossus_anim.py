# Procedural-biomechanical 60 fps skeletal animations for all 9 Nusantara Colossi guardians.
# Works on the unified skinned armature built by process_bodies.py:
#   - Primary bones: "part-<i>" (aligned 1:1 with Colossi.cs blueprint parts)
#   - Anatomical sub-bones: "sub-knee-<i>", "sub-foot-<i>", "sub-elbow-<i>", "sub-hand-<i>",
#     "sub-chest-<i>", "sub-jaw-<i>", "sub-wingmid-<i>", "sub-wingtip-<i>",
#     "sub-sailmid-<i>", "sub-sailbot-<i>", "sub-skirtF/B/L/R-<i>", "sub-tailtip-<i>".
#
# Coordinate space: Blender Z-up, guardians face Blender -Y (= glTF +Z)!
# Let's double-check Blender axes for a guardian facing -Y (game +Z):
#   game (gx, gy, gz) <-> Blender (gx, -gz, gy)
#   - Game +X (guardian's left/right)  = Blender +X
#   - Game +Y (up)                     = Blender +Z
#   - Game +Z (guardian forward)       = Blender -Y
#   So in Blender space, a game-space rotation around:
#     game X (pitch: positive pitches +Y toward +Z = lean forward): Blender Rx(-a)
#     game Y (yaw:   positive turns +Z toward +X = turn left):      Blender Rz(+a)
#     game Z (roll:  positive tilts +X toward +Y = roll right):     Blender Ry(-a)
import math
import bpy
from mathutils import Quaternion, Vector

FPS = 60
TAU = math.tau


def grx(rad): return Quaternion((1, 0, 0),  rad)   # game X pitch (+Y -> +Z = lean forward) -> Blender +X (+Z -> -Y)
def gry(rad): return Quaternion((0, 0, 1),  rad)   # game Y yaw   (+Z -> +X = turn left)    -> Blender +Z (-Y -> +X)
def grz(rad): return Quaternion((0, 1, 0), -rad)   # game Z roll  (+X -> +Y = roll left)    -> Blender -Y (+X -> +Z)


def gvec(gx, gy, gz):
    """Convert game-space offset (x, y_up, z_fwd) to Blender space (x, -z, y)."""
    return Vector((gx, -gz, gy))


def smoothstep(e0, e1, x):
    t = max(0.0, min(1.0, (x - e0) / max(1e-6, e1 - e0)))
    return t * t * (3.0 - 2.0 * t)


def bell(p, s, e):
    if p <= s or p >= e:
        return 0.0
    return math.sin((p - s) / (e - s) * math.pi)


def lift_curve(p):
    """Exact match to ColossusRig.Lift: rises smoothly to 1 by 0.55, slams to 0 at 0.62."""
    if p < 0.55:
        return smoothstep(0.0, 0.55, p)
    if p < 0.62:
        return 1.0 - (p - 0.55) / 0.07
    return 0.0


def eval_colossus_pose(gid, rig_info, t, state):
    """Compute (bone_name -> Blender armature-space Quaternion, root_offset_Blender) for one frame."""
    arch = rig_info["archetype"]
    parts = rig_info["parts"]
    height = float(rig_info["height"])
    root_h = float(rig_info["rootHeight"])
    stomp_role = rig_info.get("stompRole", "LegRight")

    walk = 1.0 if state == "Walk" else (1.45 if state == "Charge" else 0.0)
    gait_angle = TAU * t if state in ("Walk", "Charge") else 0.0
    phase_t = t * (3.6 if state == "Idle" else 2.6)

    stomp = lift_curve(t) if state == "Stomp" else 0.0
    stomp_recoil = bell(t, 0.62, 0.88) if state == "Stomp" else 0.0
    sweep = bell(t, 0.12, 0.92) if state == "Sweep" else 0.0
    sweep_swing = math.cos(smoothstep(0.32, 0.78, t) * math.pi) if state == "Sweep" else 0.0
    roar = bell(t, 0.08, 0.88) if state == "Roar" else 0.0
    roar_vib = math.sin(TAU * t * 11.0) * roar
    charge = bell(t, 0.0, 1.0) if state == "Charge" else 0.0
    shake = bell(t, 0.05, 0.95) if state == "ShakeOff" else 0.0
    kneel = smoothstep(0.0, 0.45, t) * (1.0 - smoothstep(0.75, 1.0, t)) if state == "Kneel" else 0.0
    collapse = smoothstep(0.0, 0.85, t) if state == "Collapse" else 0.0

    breath = math.sin(TAU * t) if state == "Idle" else math.sin(phase_t * 1.4)
    rots = {}

    # ---- Root (part-0) ----
    pitch = 0.0; roll = 0.0; yaw = 0.0; lift = 0.0; sway_x = 0.0
    if arch == "Quadruped":
        lift -= abs(math.sin(gait_angle * 2.0)) * 0.42 * walk
        sway_x += math.sin(gait_angle) * 0.35 * walk
        roll += math.sin(gait_angle) * 0.035 * walk
        pitch -= stomp * 0.18 - stomp_recoil * 0.07
        pitch += charge * 0.10
        lift -= kneel * root_h * 0.32
        pitch += kneel * 0.14
    elif arch == "Biped":
        lift -= abs(math.sin(gait_angle * 2.0)) * 0.55 * walk
        sway_x += math.sin(gait_angle) * 0.55 * walk
        roll += math.sin(gait_angle) * 0.042 * walk
        yaw += math.sin(gait_angle) * 0.05 * walk
        pitch -= stomp * 0.12 - stomp_recoil * 0.08
        lift -= kneel * root_h * 0.38
        pitch += kneel * 0.20
    elif arch == "Serpent":
        lift += math.sin(TAU * t) * 0.55 - kneel * 2.5
        roll += math.sin(TAU * t) * 0.08
        pitch -= roar * 0.28
    elif arch == "Ship":
        roll += math.sin(TAU * t) * 0.075
        pitch += math.sin(TAU * t + 1.1) * 0.038
        lift += math.sin(TAU * t) * 0.55 - kneel * 1.6
        roll += sweep * 0.14

    lift += breath * (0.18 if arch != "Serpent" else 0.10)
    roll += shake * (math.sin(TAU * t * 4.0) * 0.12 + math.sin(TAU * t * 7.0) * 0.04) * (1.8 if arch == "Ship" else 1.0)
    pitch += shake * math.sin(TAU * t * 3.0 + 0.6) * 0.07
    roll += collapse * 1.15
    pitch += collapse * 0.25
    lift -= collapse * root_h * 0.62

    rots["part-0"] = gry(yaw) @ grx(pitch) @ grz(roll)
    root_off = gvec(sway_x, lift, 0.0)

    # ---- Per-part & anatomical sub-bone poses ----
    for i, part in enumerate(parts):
        pname = f"part-{i}"
        role = part["role"]
        gp = float(part.get("gaitPhase", 0.0))
        ga = float(part.get("gaitAmplitude", 0.0))
        phase = gait_angle + gp * TAU
        swing = math.sin(phase)
        passing = max(0.0, -math.cos(phase))   # peaks while limb swings forward through mid-air!
        is_left = ("Left" in role) or part["id"].endswith("-l")
        sgn = -1.0 if is_left else 1.0

        if i > 0:
            px = 0.0; py = 0.0; pz = 0.0
            if role in ("LegFrontLeft", "LegFrontRight", "LegBackLeft", "LegBackRight", "LegLeft", "LegRight"):
                px = ga * swing * walk
                if role == stomp_role:
                    px -= stomp * 1.05
                    px += stomp_recoil * 0.08
                if kneel > 0:
                    px += (-0.58 if role in ("LegFrontLeft", "LegFrontRight", "LegLeft", "LegRight") else 0.35) * kneel
                if collapse > 0:
                    px += (-0.35 if is_left else 0.25) * collapse
                    pz += sgn * 0.22 * collapse
            elif role in ("ArmLeft", "ArmRight"):
                if gid == "garuda-agung":
                    # Wing flapping & majestic soaring sweep
                    flap = math.sin(TAU * t) * (0.14 if state == "Idle" else 0.26)
                    pz = sgn * (flap + roar * 0.38 - kneel * 0.28 - collapse * 0.42)
                    py = sgn * (-roar * 0.22 + sweep * sweep_swing * 0.45)
                    px = shake * math.sin(TAU * t * 5.0 + sgn) * 0.18
                else:
                    px = ga * swing * walk + 0.04 * breath
                    if role == stomp_role:
                        px -= stomp * 1.85
                    if role == "ArmRight":
                        pz += sweep * 1.10
                        py += sweep * sweep_swing * 0.90
                    px -= roar * 0.38
                    pz += sgn * (roar * 0.48 + 0.05 * breath)
                    pz += shake * math.sin(TAU * t * 5.0 + sgn) * 0.22
                    px += kneel * 0.30
            elif role == "Tail":
                py = ga * math.sin(TAU * t + gp * TAU) + ga * swing * walk * 0.75
                py += sweep * sweep_swing * 1.25 + shake * math.sin(TAU * t * 5.0 + gp * 4) * 0.45
                px = 0.06 * breath - roar * 0.15
            elif role == "Segment":
                py = ga * math.sin(TAU * t - gp * TAU) * (1.4 if walk > 0 else 0.7)
                py += sweep * sweep_swing * 0.30 + shake * math.sin(TAU * t * 4.0 - gp * 5) * 0.35
                px = math.sin(TAU * t - gp * 4.0) * 0.06 - roar * (0.12 if i <= 2 else 0.0)
            elif role == "Head":
                px = math.sin(gait_angle * 2.0) * 0.045 * walk + breath * 0.035 - roar * 0.58 + charge * 0.28 + kneel * 0.34
                if role == stomp_role:
                    px -= stomp * 0.85
                py = (0.18 * math.sin(TAU * t) if state == "Idle" else 0.0) + shake * math.sin(TAU * t * 5.0) * 0.40
                pz = roar_vib * 0.06 + shake * math.cos(TAU * t * 4.0) * 0.14
            elif role == "Neck":
                px = -roar * 0.28 + charge * 0.16 + kneel * 0.22 + breath * 0.025
                py = (0.10 * math.sin(TAU * t - 0.3) if state == "Idle" else 0.0) + shake * math.sin(TAU * t * 5.0 - 0.4) * 0.25
            elif role == "Torso":
                py = -math.sin(gait_angle) * 0.08 * walk + sweep * sweep_swing * 0.30 + shake * math.sin(TAU * t * 4.0) * 0.20
                px = -roar * 0.18 + breath * 0.03 + kneel * 0.18 + stomp * 0.08
                pz = -math.sin(gait_angle) * 0.03 * walk + shake * math.cos(TAU * t * 5.0) * 0.10
            elif role == "Mast":
                pz = ga * math.sin(TAU * t) * 1.4 + shake * math.sin(TAU * t * 4.0) * 0.10
                px = 0.03 * math.sin(TAU * t + 0.7)
            elif role == "Sail":
                py = ga * math.sin(TAU * t + 0.4) * 1.3 + sweep * sweep_swing * 0.65
                px = 0.08 * math.sin(TAU * t * 2.0) + shake * math.sin(TAU * t * 6.0) * 0.12
            elif role == "Fin":
                pz = math.sin(TAU * t - gp * 4.0) * 0.12 + shake * 0.18
            rots[pname] = gry(py) @ grx(px) @ grz(pz)

        # ---- Anatomical Sub-Bones (the magic that makes every Rodin guardian look truly ALIVE!) ----
        if role in ("LegFrontLeft", "LegFrontRight", "LegBackLeft", "LegBackRight", "LegLeft", "LegRight"):
            # True knee / hock flexion!
            is_hind_quad = role in ("LegBackLeft", "LegBackRight")
            # For bipeds & front legs, knee bends backward (+X in game space); hind hocks flex opposite on Komodo/Buffalo
            knee_dir = -0.65 if is_hind_quad else 1.0
            knee_bend = (0.58 * passing * walk) + (0.95 * kneel) + (0.65 * collapse)
            if role == stomp_role:
                knee_bend += stomp * 0.92
            knee_bend = max(0.05, knee_bend)
            rots[f"sub-knee-{i}"] = grx(knee_dir * knee_bend)
            # Ankle counter-rotates so the foot stays flat on the ground during stance & dips during lift
            foot_pitch = -knee_dir * knee_bend * 0.52 - (0.28 * passing * walk)
            rots[f"sub-foot-{i}"] = grx(foot_pitch)

        elif role in ("ArmLeft", "ArmRight"):
            if gid == "garuda-agung":
                # 3-segment feathered wing articulation: mid-wing & primary feather tips lag gracefully behind shoulder!
                lag1 = math.sin(TAU * t - 0.55) * (0.18 if state == "Idle" else 0.34)
                lag2 = math.sin(TAU * t - 1.05) * (0.24 if state == "Idle" else 0.46)
                rots[f"sub-wingmid-{i}"] = grz(sgn * (lag1 + roar * 0.25 - collapse * 0.35)) @ grx(0.08 * breath)
                rots[f"sub-wingtip-{i}"] = grz(sgn * (lag2 + roar * 0.32 - collapse * 0.40)) @ gry(sgn * 0.12 * math.sin(TAU * t))
            else:
                # Natural elbow bend (arms bend forward = -X in game space) + fist/hand articulation
                elbow_bend = 0.22 + 0.32 * max(0.0, -swing) * walk + 0.08 * breath
                if role == stomp_role:
                    elbow_bend += stomp * 0.72
                if role == "ArmRight" and sweep > 0:
                    elbow_bend += sweep * 0.45
                elbow_bend += roar * 0.62 + kneel * 0.35 + collapse * 0.50
                rots[f"sub-elbow-{i}"] = grx(-elbow_bend)
                rots[f"sub-hand-{i}"] = grx(-0.14 - 0.22 * roar) @ grz(sgn * (0.12 * sweep + 0.06 * breath))

        elif role in ("Torso", "Body") and arch != "Ship":
            # Ribcage breathing expansion + upper-spine counter-twist
            rots[f"sub-chest-{i}"] = grx(-0.045 * breath - roar * 0.16) @ gry(-math.sin(gait_angle) * 0.06 * walk)

        elif role == "Head":
            # Articulated jaw opens on Roar, Stomp windup, and subtle breath!
            jaw_open = 0.04 * (0.5 + 0.5 * breath) + 0.36 * roar + 0.16 * stomp + 0.12 * charge + 0.05 * abs(roar_vib)
            rots[f"sub-jaw-{i}"] = grx(jaw_open)

        elif gid == "dewi-padi" and part["id"] == "skirt":
            # Flowing rice-stalk robe panels swaying organically with walk, flood, and breeze
            sw = math.sin(gait_angle) * 0.20 * walk + 0.08 * math.sin(TAU * t)
            sw2 = math.cos(gait_angle) * 0.16 * walk + 0.06 * math.cos(TAU * t)
            rots[f"sub-skirtF-{i}"] = grx(-0.08 + sw + kneel * 0.28)
            rots[f"sub-skirtB-{i}"] = grx( 0.08 - sw - kneel * 0.22)
            rots[f"sub-skirtL-{i}"] = grz(-0.06 - sw2 - 0.14 * shake)
            rots[f"sub-skirtR-{i}"] = grz( 0.06 + sw2 + 0.14 * shake)

        elif role == "Sail":
            # Billowing crimson tanja sail cloth waves!
            billow = 0.18 + 0.14 * math.sin(TAU * t * 2.0 + i) + 0.22 * shake
            snap = 0.22 * math.sin(TAU * t * 2.0 + i - 0.7) + 0.28 * shake * math.sin(TAU * t * 5.0)
            rots[f"sub-sailmid-{i}"] = grx(billow) @ gry(0.10 * math.sin(TAU * t + i))
            rots[f"sub-sailbot-{i}"] = grx(snap)   @ grz(0.08 * math.cos(TAU * t * 2.0 + i))

        elif f"sub-tailtip-{i}":
            # Tail whip lag (only applied if the bone exists in the armature)
            whip = 0.35 * math.sin(TAU * t - 0.9) + sweep * sweep_swing * 0.65 + shake * math.sin(TAU * t * 6.0) * 0.55
            rots[f"sub-tailtip-{i}"] = gry(whip) @ grx(0.10 * breath)

    return rots, root_off


CLIPS = [
    ("Idle",     144, True),
    ("Walk",     120, True),
    ("Stomp",    156, False),
    ("Sweep",    144, False),
    ("Roar",     168, False),
    ("Charge",    96, True),
    ("ShakeOff", 156, True),
    ("Kneel",    120, False),
    ("Collapse", 180, False),
]


def build_guardian_clips(rig, gid, rig_info):
    """Author all relevant clips for this guardian onto `rig`. Returns [(name, frames)]."""
    attacks = set(rig_info.get("attacks", []))
    bones = rig.data.bones
    rest = {b.name: b.matrix_local.to_quaternion() for b in bones}
    rest3 = {b.name: b.matrix_local.to_3x3() for b in bones}

    for a in list(bpy.data.actions):
        bpy.data.actions.remove(a)
    if rig.animation_data is None:
        rig.animation_data_create()
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='POSE')
    for pb in rig.pose.bones:
        pb.rotation_mode = 'QUATERNION'

    # Keep Idle, Walk, Kneel, Collapse + whichever attacks this guardian actually uses (plus Roar/ShakeOff)
    want = {"Idle", "Walk", "Kneel", "Collapse", "ShakeOff"} | attacks
    report = []
    # Sample every 3 frames (20 keyframes/sec -> glTF linear/cubic interpolation is silky smooth & tiny file size!)
    STEP = 3
    for name, frames, loop in CLIPS:
        if name not in want:
            continue
        act = bpy.data.actions.new(name)
        act.use_fake_user = True
        rig.animation_data.action = act
        prev = {}
        key_frames = list(range(0, frames, STEP)) + [frames]
        for f in key_frames:
            t = 0.0 if (loop and f == frames) else (f / frames)
            rots, root_off = eval_colossus_pose(gid, rig_info, t, name)
            for pb in rig.pose.bones:
                q_arm = rots.get(pb.name, Quaternion())
                B = rest[pb.name]
                q = B.inverted() @ q_arm @ B
                if pb.name in prev and prev[pb.name].dot(q) < 0:
                    q = -q
                prev[pb.name] = q
                pb.rotation_quaternion = q
                pb.keyframe_insert("rotation_quaternion", frame=f, group=pb.name)
                if pb.name == "part-0":
                    pb.location = rest3["part-0"].inverted() @ root_off
                    pb.keyframe_insert("location", frame=f, group=pb.name)
        report.append((name, frames))
    bpy.ops.object.mode_set(mode='OBJECT')
    if "Idle" in bpy.data.actions:
        rig.animation_data.action = bpy.data.actions["Idle"]
    return report
