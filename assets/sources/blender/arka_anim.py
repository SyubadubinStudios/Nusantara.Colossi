# Arka's 25 gameplay clips, authored with biomechanical curves and baked at 60 fps.
# Used by process_arka.py (full rebuild from Rodin arka.glb) and reanimate_arka.py (re-author on arka.blend).
#
# Coordinate conventions (Blender armature rest space; character faces +Y = glTF -Z, right = +X, up = +Z):
#   hips/spine/chest/neck/head : Rx(-a) leans forward, Rz(+a) turns left, Ry(+a) bends right
#   clavicle.R/L               : Ry(-s*shrug) lifts shoulder, Rz(+s*fwd) protracts forward
#   upper_arm.R/L              : arm() drops from A-pose, lifts sideways (`out`), swings forward/overhead (`fwd`)
#   lower_arm.R/L              : `bend` is true anatomical elbow angle (compensating Rodin's natural elbow bend)
#   hand / fingers             : `wrist` flexes wrist, `grip` curls fingers into a fist/hold
#   upper_leg / lower_leg      : `fwd` hip flexion, `knee` knee bend, `out` hip abduction
#   foot / toe                 : `foot` ankle angle (+ up/dorsiflex, - down/plantarflex), `toe` toe extension
#   kris_sheath                : secondary hip-sway on the sheathed energy kris
import math
import bpy
from mathutils import Quaternion, Vector

FPS = 60
TAU = math.tau


def rx(d): return Quaternion((1, 0, 0), math.radians(d))
def ry(d): return Quaternion((0, 1, 0), math.radians(d))
def rz(d): return Quaternion((0, 0, 1), math.radians(d))


def clamp01(t): return 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
def smooth(t): t = clamp01(t); return t * t * (3.0 - 2.0 * t)
def smoother(t): t = clamp01(t); return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)
def lerp(a, b, t): return a + (b - a) * t
def wave(t, phase=0.0): return math.sin(TAU * (t + phase))


def key_lerp(t, keys, cyclic=False):
    """Smooth piecewise interpolation through [(t, v), ...] in 0..1."""
    if cyclic:
        t = t % 1.0
    if t <= keys[0][0]:
        return keys[0][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t <= t1:
            u = (t - t0) / max(1e-6, t1 - t0)
            return lerp(v0, v1, smoother(u))
    return keys[-1][1]


def key_hermite(t, keys, cyclic=False):
    """Catmull-Rom spline through [(t, v), ...] for organic, non-robotic motion curves."""
    if cyclic:
        t = t % 1.0
    n = len(keys)
    if n < 2:
        return keys[0][1]
    if t <= keys[0][0]:
        return keys[0][1]
    if t >= keys[-1][0]:
        return keys[-1][1]
    i = 0
    for k in range(n - 1):
        if t <= keys[k + 1][0]:
            i = k
            break
    t0, v0 = keys[i]
    t1, v1 = keys[i + 1]
    u = (t - t0) / max(1e-6, t1 - t0)
    if i > 0:
        tm, vm = keys[i - 1]
    elif cyclic:
        tm, vm = keys[-2][0] - 1.0, keys[-2][1]
    else:
        tm, vm = t0 - (t1 - t0), v0
    if i + 2 < n:
        tp, vp = keys[i + 2]
    elif cyclic:
        tp, vp = keys[1][0] + 1.0, keys[1][1]
    else:
        tp, vp = t1 + (t1 - t0), v1
    m0 = ((v1 - vm) / max(1e-6, t1 - tm)) * (t1 - t0)
    m1 = ((vp - v0) / max(1e-6, tp - t0)) * (t1 - t0)
    u2 = u * u
    u3 = u2 * u
    return (2*u3 - 3*u2 + 1)*v0 + (u3 - 2*u2 + u)*m0 + (-2*u3 + 3*u2)*v1 + (u3 - u2)*m1


class Pose(dict):
    """bone name -> armature-space delta rotation; '_hips_loc' -> armature-space root offset."""

    def rot(self, bone, q):
        self[bone] = q @ self.get(bone, Quaternion())
        return self


# Measured from the rig in build_all()
ARM_DOWN = 62.0
ELBOW_REST = 25.0
LEG_OUT_REST = 5.0


def arm(p, side, fwd=0.0, out=0.0, bend=0.0, twist=0.0, wrist=0.0, wrist_yaw=0.0, grip=0.25,
        shrug=None, clav_fwd=None):
    """Anatomical arm pose with scapulohumeral clavicle coupling & natural elbow/finger articulation.
    `twist` > 0 turns the forearm/hand INWARD toward the body's centerline (internal humerus rotation)."""
    s = 1 if side == "R" else -1
    # Automatic clavicle elevation/protraction when arm lifts high or reaches forward
    auto_shrug = max(0.0, (fwd - 75.0) * 0.18) + max(0.0, (out - 45.0) * 0.16)
    auto_cfwd = max(-8.0, min(14.0, (fwd - 20.0) * 0.12 - max(0.0, out - 35.0) * 0.10))
    sh = auto_shrug if shrug is None else shrug
    cf = auto_cfwd if clav_fwd is None else clav_fwd

    p.rot("clavicle." + side, rz(s * cf) @ ry(-s * sh))
    eff_out = out - sh * 0.65
    # Axial rotation around the rest humerus (+-X) BEFORE dropping down: rx(-twist) turns BOTH arms inward!
    p.rot("upper_arm." + side, rx(fwd) @ ry(s * (ARM_DOWN - eff_out)) @ rx(-twist))
    eff_bend = max(-10.0, bend - ELBOW_REST)
    p.rot("lower_arm." + side, rz(s * eff_bend))
    if wrist or wrist_yaw:
        p.rot("hand." + side, rz(s * wrist_yaw) @ ry(s * wrist))
    if grip:
        p.rot("fingers." + side, ry(s * (grip * 76.0)))


def leg(p, side, fwd=0.0, knee=0.0, foot=0.0, toe=0.0, out=0.0, yaw=0.0):
    """Anatomical leg pose with hip rotation, knee flexion, ankle pitch and toe articulation."""
    s = 1 if side == "R" else -1
    # Compensate Rodin's slight leg A-stance spread so out=0 brings feet closer under hips
    p.rot("upper_leg." + side, rx(fwd) @ ry(-s * (out - LEG_OUT_REST)) @ rz(s * yaw))
    p.rot("lower_leg." + side, rx(-max(0.0, knee)))
    p.rot("foot." + side, rx(foot))
    if toe:
        p.rot("toe." + side, rx(toe))


def torso(p, lean=0.0, twist=0.0, side=0.0, chest_lean=None, head_pitch=0.0, head_turn=0.0, head_tilt=0.0):
    """Articulated spine + chest + neck + head."""
    cl = lean * 0.55 if chest_lean is None else chest_lean
    sl = lean * 0.45
    p.rot("spine", rz(twist * 0.45) @ ry(side * 0.45) @ rx(-sl))
    p.rot("chest", rz(twist * 0.55) @ ry(side * 0.55) @ rx(-cl))
    p.rot("neck", rz(head_turn * 0.40) @ ry(head_tilt * 0.40) @ rx(head_pitch * 0.40))
    p.rot("head", rz(head_turn * 0.60) @ ry(head_tilt * 0.60) @ rx(head_pitch * 0.60))


def hips(p, lift=0.0, fwd=0.0, side=0.0, pitch=0.0, yaw=0.0, roll=0.0, kris_swing=0.0, kris_out=0.0):
    p["_hips_loc"] = Vector((side, fwd, lift))
    p.rot("hips", rz(yaw) @ ry(roll) @ rx(-pitch))
    if kris_swing or kris_out:
        p.rot("kris_sheath", rx(kris_swing) @ ry(kris_out))


# ---------------------------------------------------------------- GROUND LOCOMOTION

def idle(t):
    """Relaxed explorer stance: contrapposto hip shift, layered breathing, curious head scan."""
    p = Pose()
    b1 = wave(t)                        # primary slow breath
    b2 = wave(t, 0.14)                  # delayed shoulder/elbow settle
    sway = wave(t, 0.25)
    # Contrapposto: weight slightly on right leg, left leg relaxed slightly forward & out
    hips(p, lift=-0.014 + 0.005 * b1, side=0.018 + 0.010 * sway,
         yaw=-4.0 + 1.5 * sway, roll=2.2 + 1.1 * sway, pitch=1.5,
         kris_swing=1.2 * b2, kris_out=1.5)
    head_scan = key_hermite(t, [(0, 0), (0.22, 9), (0.48, 5), (0.72, -10), (0.88, -5), (1, 0)], True)
    torso(p, lean=3.0 + 1.2 * b1, chest_lean=-1.6 * b1, twist=5.0 - 1.5 * sway, side=-2.2 - 0.8 * sway,
          head_pitch=-1.5 + 1.8 * b2, head_turn=head_scan, head_tilt=-1.2 * sway)
    # Subtle clavicle breathing lift
    arm(p, "R", fwd=5.0 + 1.8 * b2, out=9.0 + 1.2 * b1, bend=18.0 + 3.0 * b2, twist=-6, grip=0.30, shrug=1.5 * b1)
    arm(p, "L", fwd=2.0 + 1.5 * b2, out=11.0 + 1.2 * b1, bend=24.0 + 3.0 * b2, twist=5, grip=0.35, shrug=1.5 * b1)
    # Weight-bearing right leg nearly straight; relaxed left leg slightly bent and forward
    leg(p, "R", fwd=-2.0, knee=4.0, foot=-2.0, out=3.0, yaw=4.0)
    leg(p, "L", fwd=9.0,  knee=11.0, foot=2.0, toe=4.0, out=6.0, yaw=8.0)
    return p


def walk(t):
    """Natural explorer walk cycle: true heel-strike, weight absorption, mid-stance, toe-off."""
    p = Pose()
    # Two vertical arcs per full stride (low at contact/double-support, high at mid-stance)
    lift = key_hermite((t * 2.0) % 1.0, [(0, -0.028), (0.18, -0.042), (0.50, 0.012), (0.82, -0.012), (1, -0.028)], True)
    sway = math.cos(TAU * t)            # shifts over stance foot
    pelvis_yaw = -7.0 * math.sin(TAU * t)
    pelvis_roll = 4.2 * math.sin(TAU * t)
    hips(p, lift=lift, side=0.024 * sway, pitch=4.0 + 1.5 * math.cos(TAU * t * 2),
         yaw=pelvis_yaw, roll=pelvis_roll, kris_swing=-5.0 * math.sin(TAU * t + 0.35), kris_out=2.0)
    torso(p, lean=5.5, twist=-pelvis_yaw * 1.45, side=-pelvis_roll * 0.75,
          head_pitch=-3.5, head_turn=-pelvis_yaw * 0.45, head_tilt=pelvis_roll * 0.3)

    for side, off in (("R", 0.0), ("L", 0.5)):
        u = (t + off) % 1.0
        # u=0.0: heel strike | 0.12: flat foot load | 0.35: mid-stance | 0.52: toe-off | 0.76: passing swing
        hip_f = key_hermite(u, [(0.0, 26), (0.14, 15), (0.35, -3), (0.52, -19), (0.72, 6), (0.88, 30), (1.0, 26)], True)
        knee  = key_hermite(u, [(0.0, 7),  (0.14, 17), (0.35, 6),  (0.52, 22),  (0.72, 56), (0.88, 20), (1.0, 7)], True)
        foot  = key_hermite(u, [(0.0, 14), (0.14, -2), (0.35, -3), (0.52, -24), (0.72, -8), (0.88, 10), (1.0, 14)], True)
        toe   = key_hermite(u, [(0.0, 4),  (0.14, 0),  (0.35, 0),  (0.52, 28),  (0.72, 4),  (0.88, 4),  (1.0, 4)], True)
        leg(p, side, fwd=hip_f, knee=knee, foot=foot, toe=toe, out=2.5)

        # Opposite arm swing with slight elbow follow-through lag
        ua = (u + 0.5) % 1.0
        arm_f = key_hermite(ua, [(0.0, 22), (0.25, 4), (0.50, -18), (0.75, 2), (1.0, 22)], True)
        elbow = key_hermite(ua, [(0.0, 34), (0.25, 22), (0.50, 16), (0.75, 26), (1.0, 34)], True)
        arm(p, side, fwd=arm_f, out=8.5, bend=elbow, grip=0.32)
    return p


def run(t):
    """Athletic explorer run: real flight phase, loading squash, crisp knee drive and counter-swing."""
    p = Pose()
    # Two bounces per cycle: lowest at loading (0.12, 0.62), highest in flight (0.40, 0.90)
    lift = key_hermite((t * 2.0) % 1.0, [(0.0, -0.03), (0.16, -0.075), (0.42, 0.045), (0.75, 0.02), (1.0, -0.03)], True)
    pelvis_yaw = -11.0 * math.sin(TAU * t)
    pelvis_roll = 5.5 * math.sin(TAU * t)
    hips(p, lift=lift, side=0.018 * math.cos(TAU * t), pitch=9.5 + 2.5 * math.cos(TAU * t * 2),
         yaw=pelvis_yaw, roll=pelvis_roll, kris_swing=-10.0 * math.sin(TAU * t + 0.4), kris_out=4.0)
    torso(p, lean=13.0, twist=-pelvis_yaw * 1.5, side=-pelvis_roll * 0.8,
          head_pitch=8.5, head_turn=-pelvis_yaw * 0.5, head_tilt=pelvis_roll * 0.35)

    for side, off in (("R", 0.0), ("L", 0.5)):
        u = (t + off) % 1.0
        hip_f = key_hermite(u, [(0.0, 42), (0.16, 18), (0.38, -28), (0.55, -24), (0.74, 24), (0.90, 50), (1.0, 42)], True)
        knee  = key_hermite(u, [(0.0, 18), (0.16, 42), (0.38, 12),  (0.58, 92),  (0.76, 98), (0.90, 38), (1.0, 18)], True)
        foot  = key_hermite(u, [(0.0, 12), (0.16, 8),  (0.38, -32), (0.58, -26), (0.76, -8), (0.90, 10), (1.0, 12)], True)
        toe   = key_hermite(u, [(0.0, 2),  (0.16, 0),  (0.38, 34),  (0.58, 8),   (0.76, 0),  (0.90, 2),  (1.0, 2)], True)
        leg(p, side, fwd=hip_f, knee=knee, foot=foot, toe=toe, out=2.0)

        ua = (u + 0.5) % 1.0
        arm_f = key_hermite(ua, [(0.0, 52), (0.24, 10), (0.50, -38), (0.75, 14), (1.0, 52)], True)
        elbow = key_hermite(ua, [(0.0, 96), (0.24, 80), (0.50, 68),  (0.75, 86), (1.0, 96)], True)
        arm(p, side, fwd=arm_f, out=11.0, bend=elbow, twist=-10 if ua < 0.5 else 4, grip=0.65)
    return p


def sprint(t):
    """Full-out predatory sprint: aggressive lean, explosive knee drive, long air phase."""
    p = Pose()
    lift = key_hermite((t * 2.0) % 1.0, [(0.0, -0.04), (0.15, -0.095), (0.44, 0.068), (0.78, 0.03), (1.0, -0.04)], True)
    pelvis_yaw = -15.0 * math.sin(TAU * t)
    pelvis_roll = 7.0 * math.sin(TAU * t)
    hips(p, lift=lift, side=0.016 * math.cos(TAU * t), pitch=15.0 + 3.0 * math.cos(TAU * t * 2),
         yaw=pelvis_yaw, roll=pelvis_roll, kris_swing=-16.0 * math.sin(TAU * t + 0.45), kris_out=7.0)
    torso(p, lean=21.0, twist=-pelvis_yaw * 1.6, side=-pelvis_roll * 0.85,
          head_pitch=16.0, head_turn=-pelvis_yaw * 0.55, head_tilt=pelvis_roll * 0.4)

    for side, off in (("R", 0.0), ("L", 0.5)):
        u = (t + off) % 1.0
        hip_f = key_hermite(u, [(0.0, 56), (0.14, 22), (0.36, -38), (0.54, -30), (0.74, 36), (0.90, 66), (1.0, 56)], True)
        knee  = key_hermite(u, [(0.0, 22), (0.14, 48), (0.36, 10),  (0.56, 112), (0.76, 114),(0.90, 46), (1.0, 22)], True)
        foot  = key_hermite(u, [(0.0, 10), (0.14, 12), (0.36, -38), (0.56, -28), (0.76, -6), (0.90, 8),  (1.0, 10)], True)
        toe   = key_hermite(u, [(0.0, 0),  (0.14, 0),  (0.36, 38),  (0.56, 6),   (0.76, 0),  (0.90, 0),  (1.0, 0)], True)
        leg(p, side, fwd=hip_f, knee=knee, foot=foot, toe=toe, out=1.5)

        ua = (u + 0.5) % 1.0
        arm_f = key_hermite(ua, [(0.0, 74), (0.25, 16), (0.50, -52), (0.76, 20), (1.0, 74)], True)
        elbow = key_hermite(ua, [(0.0, 106),(0.25, 90), (0.50, 76),  (0.76, 94), (1.0, 106)], True)
        arm(p, side, fwd=arm_f, out=13.0, bend=elbow, twist=-14, grip=0.80)
    return p


def dodge(t):
    """Athletic shoulder-tuck combat roll: crouch dive -> right shoulder roll -> spring recovery."""
    p = Pose()
    # Asymmetric diagonal shoulder roll so Arka's head tucks safely to the left as he rolls over right shoulder
    turn = 360.0 * smoother((t - 0.10) / 0.64)
    tuck = key_lerp(t, [(0.0, 0.0), (0.12, 0.9), (0.45, 1.0), (0.74, 0.85), (1.0, 0.15)])
    lift = key_lerp(t, [(0.0, -0.04), (0.14, -0.28), (0.42, -0.44), (0.72, -0.24), (1.0, -0.05)])
    roll_tilt = key_lerp(t, [(0.0, 0), (0.16, -22), (0.45, -18), (0.76, -8), (1.0, 0)])
    hips(p, lift=lift, fwd=key_lerp(t, [(0, 0), (0.18, 0.12), (0.5, 0.0), (1, 0)]),
         pitch=turn, roll=roll_tilt, yaw=key_lerp(t, [(0, 0), (0.2, 16), (0.7, 10), (1, 0)]),
         kris_swing=25 * tuck, kris_out=12 * tuck)
    torso(p, lean=lerp(12, 52, tuck), twist=lerp(0, 18, tuck), head_pitch=lerp(-4, -38, tuck), head_turn=lerp(0, 22, tuck))
    arm(p, "R", fwd=lerp(25, 105, tuck), out=lerp(14, 18, tuck), bend=lerp(35, 108, tuck), grip=0.85)
    arm(p, "L", fwd=lerp(15, 78, tuck),  out=lerp(14, 24, tuck), bend=lerp(30, 102, tuck), grip=0.85)
    leg(p, "R", fwd=lerp(18, 112, tuck), knee=lerp(32, 136, tuck), foot=lerp(0, -24, tuck), out=6)
    leg(p, "L", fwd=lerp(-6, 98, tuck),  knee=lerp(22, 128, tuck), foot=lerp(-8, -24, tuck), out=6)
    return p


# ---------------------------------------------------------------- AIRBORNE

def jump(t):
    """Explosive athletic jump: spring extension -> ascending knee drive -> airborne tuck."""
    p = Pose()
    # One-shot curve that settles cleanly into a dynamic apex tuck at the end (holds cleanly while ascending)
    launch = smoother(min(1.0, t / 0.25))
    apex = smoother(clamp01((t - 0.20) / 0.55))
    lift = key_lerp(t, [(0.0, -0.10), (0.18, 0.08), (0.55, 0.10), (1.0, 0.06)])
    hips(p, lift=lift, pitch=lerp(10, -4, apex), yaw=lerp(6, -6, apex), roll=lerp(-2, 3, apex),
         kris_swing=lerp(-8, 16, launch))
    torso(p, lean=lerp(14, 6, apex), twist=lerp(-6, 6, apex), head_pitch=lerp(6, -8, apex))
    arm(p, "R", fwd=lerp(30, 132, launch) - 18 * apex, out=lerp(14, 34, apex), bend=lerp(75, 42, apex), grip=0.55)
    arm(p, "L", fwd=lerp(15, 105, launch) - 12 * apex, out=lerp(16, 40, apex), bend=lerp(65, 52, apex), grip=0.55)
    # Staggered athletic stride in air (right knee drives high, left trails then tucks)
    leg(p, "R", fwd=lerp(12, 68, launch) - 10 * apex, knee=lerp(32, 92, launch), foot=lerp(-28, -12, apex), out=6)
    leg(p, "L", fwd=lerp(-18, 18, apex), knee=lerp(10, 58, apex), foot=lerp(-35, -22, apex), out=8)
    return p


def fall(t):
    """Balanced wind-buffeted descent: arms searching for equilibrium, legs bracing for touchdown."""
    p = Pose()
    w1, w2 = wave(t), wave(t, 0.33)
    hips(p, lift=0.02 * w1, pitch=-9 + 3 * w1, roll=4 * w2, kris_swing=22 + 6 * w1, kris_out=10)
    torso(p, lean=-8 + 3 * w1, twist=5 * w2, side=4 * w1, head_pitch=-16 + 3 * w2)
    arm(p, "R", fwd=72 + 18 * w1, out=68 + 12 * w2, bend=36 + 10 * w2, twist=-14, grip=0.30)
    arm(p, "L", fwd=64 - 16 * w1, out=72 - 10 * w2, bend=42 - 8 * w2,  twist=-14, grip=0.30)
    leg(p, "R", fwd=34 + 12 * w2, knee=46 + 14 * w1, foot=-18 + 6 * w1, out=10)
    leg(p, "L", fwd=12 - 10 * w2, knee=62 - 12 * w1, foot=-22 - 6 * w1, out=12)
    return p


def land(t):
    """Heavy athletic landing absorption: deep knee/hip squash, arms out for balance, smooth rise."""
    p = Pose()
    sq = key_lerp(t, [(0.0, 0.15), (0.28, 1.0), (0.55, 0.82), (1.0, 0.0)])
    hips(p, lift=-0.34 * sq, fwd=0.05 * sq, pitch=20 * sq, yaw=-4 * sq, kris_swing=18 * sq)
    torso(p, lean=26 * sq, head_pitch=18 * sq)
    arm(p, "R", fwd=lerp(6, 48, sq), out=lerp(9, 44, sq), bend=lerp(18, 52, sq), grip=0.55)
    arm(p, "L", fwd=lerp(4, 38, sq), out=lerp(11, 48, sq), bend=lerp(22, 58, sq), grip=0.55)
    leg(p, "R", fwd=lerp(2, 68, sq),  knee=lerp(5, 108, sq), foot=lerp(0, 26, sq), toe=16 * sq, out=lerp(3, 12, sq))
    leg(p, "L", fwd=lerp(8, 56, sq),  knee=lerp(10, 96, sq), foot=lerp(0, 20, sq), toe=14 * sq, out=lerp(5, 14, sq))
    return p


# ---------------------------------------------------------------- CLIMBING & MOUNTING COLOSSI

def _wall_base(p, lift=0.0, fwd=0.11, side=0.0, pitch=7.0, yaw=0.0, roll=0.0):
    """Core wall-hugging frame: chest close to colossus (+Y), eyes looking up toward next hold."""
    hips(p, lift=lift, fwd=fwd, side=side, pitch=pitch, yaw=yaw, roll=roll, kris_swing=-6.0, kris_out=5.0)


def climb(t):
    """Authentic 3-points-of-contact rock-climbing cadence!
    While one hand stays locked holding weight, the other releases, reaches high, grabs, and pulls
    the body upward with natural hip flagging (twisting hip toward the wall) and opposite foot drive."""
    p = Pose()
    # Pelvis shifts toward the supporting side and surges upward during each pull phase
    hip_side = key_hermite(t, [(0.0, -0.045), (0.25, 0.01), (0.50, 0.045), (0.75, -0.01), (1.0, -0.045)], True)
    hip_lift = key_hermite((t * 2.0) % 1.0, [(0.0, -0.025), (0.28, -0.045), (0.65, 0.042), (0.88, 0.015), (1.0, -0.025)], True)
    # Hip flagging: twist pelvis slightly toward the reaching hand's side for longer natural reach
    hip_yaw = key_hermite(t, [(0.0, 12), (0.25, 4), (0.50, -12), (0.75, -4), (1.0, 12)], True)
    hip_roll = key_hermite(t, [(0.0, -5), (0.50, 5), (1.0, -5)], True)

    _wall_base(p, lift=hip_lift, fwd=0.115, side=hip_side, pitch=8.0, yaw=hip_yaw, roll=hip_roll)
    torso(p, lean=5.0, twist=-hip_yaw * 0.6, side=-hip_roll * 0.9,
          head_pitch=22.0 + 3.0 * math.cos(TAU * t * 2), head_turn=-hip_yaw * 0.45)

    for side, off in (("R", 0.0), ("L", 0.5)):
        u = (t + off) % 1.0
        # u=0.00..0.38: RELEASE & REACH HIGH (hand arcs off wall slightly, fingers open then grab)
        # u=0.38..0.52: PLANT & LOCK (fingers clench)
        # u=0.52..0.95: PULL DOWN (hand holds stationary on rock while body rises -> arm drops from 170 to 112)
        arm_fwd  = key_hermite(u, [(0.0, 114), (0.18, 146), (0.38, 174), (0.54, 166), (0.80, 134), (1.0, 114)], True)
        arm_out  = key_hermite(u, [(0.0, 26),  (0.18, 34),  (0.38, 16),  (0.54, 15),  (0.80, 22),  (1.0, 26)], True)
        arm_bend = key_hermite(u, [(0.0, 96),  (0.18, 56),  (0.38, 14),  (0.54, 24),  (0.80, 72),  (1.0, 96)], True)
        grip     = key_lerp(u,    [(0.0, 0.85),(0.12, 0.20),(0.34, 0.35),(0.44, 0.95),(0.92, 0.95),(1.0, 0.85)], True)
        arm(p, side, fwd=arm_fwd, out=arm_out, bend=arm_bend, wrist=18, grip=grip)

        # Contralateral foot steps up while opposite hand reaches, then pushes powerfully down
        ul = (u + 0.5) % 1.0
        leg_fwd = key_hermite(ul, [(0.0, 16), (0.20, 48), (0.40, 68), (0.62, 46), (0.85, 22), (1.0, 16)], True)
        knee    = key_hermite(ul, [(0.0, 26), (0.20, 76), (0.40, 102),(0.62, 68), (0.85, 34), (1.0, 26)], True)
        foot    = key_hermite(ul, [(0.0, -14),(0.20, 8),  (0.40, 18), (0.62, 6),  (0.85, -18),(1.0, -14)], True)
        toe     = key_hermite(ul, [(0.0, 18), (0.20, 6),  (0.40, 22), (0.62, 24), (0.85, 20), (1.0, 18)], True)
        leg(p, side, fwd=leg_fwd, knee=knee, foot=foot, toe=toe, out=16.0, yaw=12.0)
    return p


def climb_down(t):
    """Controlled down-climbing: eyes glance downward, feet probe lower holds first, hands follow."""
    p = Pose()
    # Reverse cadence with lower center of gravity and downward gaze
    hip_side = key_hermite(t, [(0.0, 0.04), (0.50, -0.04), (1.0, 0.04)], True)
    hip_lift = key_hermite((t * 2.0) % 1.0, [(0.0, 0.02), (0.35, -0.045), (0.75, 0.015), (1.0, 0.02)], True)
    hip_yaw = key_hermite(t, [(0.0, -10), (0.50, 10), (1.0, -10)], True)
    _wall_base(p, lift=hip_lift, fwd=0.10, side=hip_side, pitch=4.0, yaw=hip_yaw, roll=-hip_yaw * 0.35)
    torso(p, lean=2.0, twist=-hip_yaw * 0.5, head_pitch=-16.0, head_turn=-hip_yaw * 0.6)

    for side, off in (("R", 0.0), ("L", 0.5)):
        u = (t + off) % 1.0
        # Hand starts high, lowers down to chest height while supporting, then steps down
        arm_fwd  = key_hermite(u, [(0.0, 168), (0.35, 152), (0.60, 118), (0.82, 138), (1.0, 168)], True)
        arm_out  = key_hermite(u, [(0.0, 18),  (0.35, 22),  (0.60, 32),  (0.82, 24),  (1.0, 18)], True)
        arm_bend = key_hermite(u, [(0.0, 20),  (0.35, 48),  (0.60, 88),  (0.82, 52),  (1.0, 20)], True)
        grip     = key_lerp(u, [(0.0, 0.95), (0.52, 0.95), (0.65, 0.25), (0.88, 0.90), (1.0, 0.95)], True)
        arm(p, side, fwd=arm_fwd, out=arm_out, bend=arm_bend, wrist=14, grip=grip)

        ul = (u + 0.35) % 1.0
        leg_fwd = key_hermite(ul, [(0.0, 60), (0.32, 32), (0.58, 12), (0.82, 46), (1.0, 60)], True)
        knee    = key_hermite(ul, [(0.0, 92), (0.32, 52), (0.58, 18), (0.82, 74), (1.0, 92)], True)
        leg(p, side, fwd=leg_fwd, knee=knee, foot=-10, toe=18, out=15.0, yaw=10.0)
    return p


def _climb_traverse(t, dir_sign):
    """Lateral side-traverse climbing (dir_sign=+1 for Right, -1 for Left)."""
    p = Pose()
    lead = "R" if dir_sign > 0 else "L"
    trail = "L" if dir_sign > 0 else "R"
    # Phase 0..0.45: lead hand & foot reach outward; 0.45..0.90: body pulls sideways and trail matches
    shift = key_hermite(t, [(0.0, -0.055), (0.28, -0.03), (0.58, 0.055), (0.85, 0.02), (1.0, -0.055)], True) * dir_sign
    lift = key_hermite(t, [(0.0, -0.02), (0.30, 0.025), (0.65, -0.025), (1.0, -0.02)], True)
    _wall_base(p, lift=lift, fwd=0.115, side=shift, pitch=8.0, yaw=-8.0 * dir_sign, roll=5.0 * dir_sign * wave(t))
    torso(p, lean=5.0, twist=6.0 * dir_sign, side=-4.0 * dir_sign * wave(t),
          head_pitch=10.0, head_turn=-26.0 * dir_sign)

    # Lead arm reaches far sideways then pulls body across
    l_out  = key_hermite(t, [(0.0, 22), (0.28, 62), (0.52, 56), (0.82, 24), (1.0, 22)], True)
    l_fwd  = key_hermite(t, [(0.0, 142),(0.28, 134),(0.52, 148),(0.82, 146),(1.0, 142)], True)
    l_bend = key_hermite(t, [(0.0, 62), (0.28, 22), (0.52, 34), (0.82, 68), (1.0, 62)], True)
    l_grip = key_lerp(t, [(0.0, 0.9), (0.14, 0.25), (0.36, 0.95), (1.0, 0.9)], True)
    arm(p, lead, fwd=l_fwd, out=l_out, bend=l_bend, wrist=15, grip=l_grip)

    # Trail arm holds while lead reaches, then releases and steps across
    t_out  = key_hermite(t, [(0.0, 48), (0.35, 36), (0.62, 12), (0.84, 24), (1.0, 48)], True)
    t_fwd  = key_hermite(t, [(0.0, 144),(0.35, 148),(0.62, 136),(0.84, 146),(1.0, 144)], True)
    t_bend = key_hermite(t, [(0.0, 32), (0.35, 48), (0.62, 76), (0.84, 54), (1.0, 32)], True)
    t_grip = key_lerp(t, [(0.0, 0.95), (0.50, 0.95), (0.64, 0.25), (0.84, 0.95), (1.0, 0.95)], True)
    arm(p, trail, fwd=t_fwd, out=t_out, bend=t_bend, wrist=15, grip=t_grip)

    # Legs step sideways in rhythm
    leg(p, lead,  fwd=key_hermite(t, [(0, 38), (0.30, 56), (0.65, 34), (1, 38)], True),
        knee=key_hermite(t, [(0, 62), (0.30, 88), (0.65, 56), (1, 62)], True),
        foot=4, toe=18, out=key_hermite(t, [(0, 14), (0.30, 34), (0.65, 16), (1, 14)], True), yaw=14)
    leg(p, trail, fwd=key_hermite(t, [(0, 42), (0.45, 34), (0.72, 54), (1, 42)], True),
        knee=key_hermite(t, [(0, 68), (0.45, 54), (0.72, 86), (1, 68)], True),
        foot=4, toe=18, out=key_hermite(t, [(0, 26), (0.45, 18), (0.72, 10), (1, 26)], True), yaw=10)
    return p


def climb_left(t): return _climb_traverse(t, -1)
def climb_right(t): return _climb_traverse(t, 1)


def climb_idle(t):
    """Resting on a vertical colossus surface: asymmetric holds, deep breathing, alert look-up."""
    p = Pose()
    b = wave(t)
    b2 = wave(t, 0.2)
    _wall_base(p, lift=0.010 * b, fwd=0.115 + 0.008 * b, side=0.010 * b2, pitch=7.5 + 1.0 * b, yaw=5.0)
    torso(p, lean=4.5 + 1.5 * b, twist=-4.0, side=2.0 * b2,
          head_pitch=20.0 + 2.5 * b, head_turn=10.0 * wave(t, 0.35))
    arm(p, "R", fwd=160 + 2.5 * b, out=18, bend=30 - 3 * b, wrist=18, grip=0.92)
    arm(p, "L", fwd=138 - 2.0 * b, out=24, bend=62 + 3 * b, wrist=16, grip=0.92)
    leg(p, "R", fwd=44, knee=78, foot=6, toe=20, out=15, yaw=12)
    leg(p, "L", fwd=20, knee=38, foot=-8, toe=18, out=14, yaw=10)
    return p


def climb_brace(t):
    """Desperate Shadow-of-the-Colossus grip while the guardian thrashes or storm gusts hit!
    Chest pressed tightly into the fur/stone, elbows bent hard, head tucked, body shuddering."""
    p = Pose()
    sh = math.sin(TAU * t * 3)          # heavy lateral thrash
    trem = math.sin(TAU * t * 7)        # muscle strain tremor
    _wall_base(p, lift=-0.065 + 0.012 * trem, fwd=0.155, side=0.032 * sh,
               pitch=14.0 + 3.0 * trem, yaw=6.0 * sh, roll=7.0 * sh)
    torso(p, lean=12.0 + 2.0 * trem, twist=-5.0 * sh, side=-5.0 * sh,
          head_pitch=-14.0 + 3.0 * trem, head_turn=8.0 * sh)
    arm(p, "R", fwd=146 + 4 * trem, out=24 - 4 * sh, bend=68 + 6 * trem, wrist=22, grip=1.0, shrug=14)
    arm(p, "L", fwd=142 - 4 * trem, out=24 + 4 * sh, bend=72 - 6 * trem, wrist=22, grip=1.0, shrug=14)
    leg(p, "R", fwd=54 + 4 * sh, knee=94 + 5 * trem, foot=10, toe=24, out=20, yaw=16)
    leg(p, "L", fwd=48 - 4 * sh, knee=88 - 5 * trem, foot=10, toe=24, out=20, yaw=16)
    return p


def hang(t):
    """Hanging under a belly or overhang: stretched shoulders, clenched hands, gravity pendulum sway."""
    p = Pose()
    sw = wave(t)
    sw2 = wave(t, 0.25)
    hips(p, lift=-0.03 + 0.012 * abs(sw), fwd=0.03, pitch=-6.0 * sw, roll=5.0 * sw2, yaw=4.0 * sw2,
         kris_swing=10 * sw, kris_out=8)
    torso(p, lean=-4.0 * sw, side=4.0 * sw2, head_pitch=18.0 + 3.0 * sw)
    # Shoulders pulled way up by body weight!
    arm(p, "R", fwd=174, out=16, bend=10 + 3 * sw, wrist=14, grip=1.0, shrug=22)
    arm(p, "L", fwd=174, out=16, bend=10 - 3 * sw, wrist=14, grip=1.0, shrug=22)
    # Legs dangling & gently bicycling searching for purchase
    leg(p, "R", fwd=10 + 16 * sw, knee=20 + 14 * max(0.0, sw),  foot=-28, out=6)
    leg(p, "L", fwd=4 - 14 * sw,  knee=28 + 14 * max(0.0, -sw), foot=-28, out=6)
    return p


def mantle(t):
    """Athletic ledge vault / mount onto a colossus back or head:
    pull chest over ledge -> press down with palms -> drive right knee up -> rise to ready stance."""
    p = Pose()
    lift = key_lerp(t, [(0.0, -0.42), (0.30, -0.22), (0.62, -0.14), (1.0, -0.02)])
    fwd  = key_lerp(t, [(0.0, -0.14), (0.35, 0.06),  (0.70, 0.08),  (1.0, 0.0)])
    pitch = key_lerp(t, [(0.0, 22), (0.35, 34), (0.68, 18), (1.0, 3)])
    hips(p, lift=lift, fwd=fwd, pitch=pitch, yaw=key_lerp(t, [(0, 6), (0.45, -10), (1, -3)]),
         kris_swing=key_lerp(t, [(0, -10), (0.4, 15), (1, 0)]))
    torso(p, lean=key_lerp(t, [(0, 20), (0.35, 38), (0.68, 22), (1, 4)]),
          head_pitch=key_lerp(t, [(0, 18), (0.4, 24), (1, -2)]))
    # Arms start overhead gripping ledge, press down past chest, then release to ready
    arm(p, "R", fwd=key_lerp(t, [(0, 138), (0.32, 62), (0.65, 22), (1, 8)]),
        out=key_lerp(t, [(0, 26), (0.35, 30), (1, 10)]),
        bend=key_lerp(t, [(0, 82), (0.32, 92), (0.65, 42), (1, 20)]), grip=key_lerp(t, [(0, 1), (0.55, 0.9), (1, 0.3)]))
    arm(p, "L", fwd=key_lerp(t, [(0, 132), (0.32, 54), (0.65, 26), (1, 5)]),
        out=key_lerp(t, [(0, 28), (0.35, 34), (1, 11)]),
        bend=key_lerp(t, [(0, 88), (0.32, 86), (0.65, 48), (1, 24)]), grip=key_lerp(t, [(0, 1), (0.55, 0.9), (1, 0.35)]))
    # Right knee drives up onto the ledge first, left trails behind and steps up
    leg(p, "R", fwd=key_lerp(t, [(0, 48), (0.35, 96), (0.68, 52), (1, 4)]),
        knee=key_lerp(t, [(0, 80), (0.35, 118),(0.68, 72), (1, 8)]), foot=12, toe=16, out=12)
    leg(p, "L", fwd=key_lerp(t, [(0, 12), (0.35, 26), (0.68, 42), (1, 8)]),
        knee=key_lerp(t, [(0, 24), (0.35, 62), (0.68, 66), (1, 12)]), foot=-8, toe=12, out=10)
    return p


def stand_brace(t):
    """Wide low crouch gripping the top/back of a colossus while it walks, shakes, or in storm gusts."""
    p = Pose()
    sw = wave(t)
    trem = math.sin(TAU * t * 4)
    hips(p, lift=-0.30 + 0.018 * trem, fwd=0.04, side=0.035 * sw,
         pitch=22 + 3 * trem, yaw=-14 + 4 * sw, roll=6 * sw, kris_swing=10)
    torso(p, lean=30 + 3 * trem, twist=12 - 4 * sw, side=-5 * sw, head_pitch=24, head_turn=-8 * sw)
    # Left hand reaches down gripping the fur/stone; right hand stabilizes out to side
    arm(p, "L", fwd=66 + 5 * trem, out=16, bend=36 + 6 * trem, wrist=-24, grip=1.0)
    arm(p, "R", fwd=34 - 5 * sw,   out=48 + 8 * sw, bend=44, grip=0.75)
    leg(p, "R", fwd=64, knee=104, foot=24, toe=14, out=18, yaw=12)
    leg(p, "L", fwd=44, knee=86,  foot=16, toe=16, out=18, yaw=10)
    return p


# ---------------------------------------------------------------- COMBAT / CORE STABBING

def stab(t):
    """Iconic Shadow-of-the-Colossus two-handed overhead charge (standing on back/head/core)."""
    p = Pose()
    trem = math.sin(TAU * t * 10)
    breath = wave(t)
    hips(p, lift=-0.12 + 0.008 * breath, fwd=-0.04, pitch=-5 + 1.2 * trem, yaw=-12, roll=-2,
         kris_swing=-8)
    torso(p, lean=-14 + 1.5 * trem, chest_lean=-8 + 1.2 * trem, twist=8,
          head_pitch=-8 + 1.0 * trem, head_turn=4)
    # Both hands raised high overhead & centered together gripping the drawn Energy Kris blade
    arm(p, "R", fwd=158 + 1.8 * trem, out=16, bend=58 + 2.0 * trem, twist=28, wrist=-14, grip=1.0, shrug=11)
    arm(p, "L", fwd=154 - 1.5 * trem, out=18, bend=64 - 2.0 * trem, twist=28, wrist=-14, grip=1.0, shrug=11)
    leg(p, "R", fwd=38, knee=62, foot=12, toe=8,  out=12, yaw=10)
    leg(p, "L", fwd=-16, knee=34, foot=-10, toe=14, out=12, yaw=12)
    return p


def stab_release(t):
    """Explosive two-handed downward plunge into the core with deep lunge and impact recoil!"""
    p = Pose()
    drive = smoother(min(1.0, t / 0.26))
    recoil = key_lerp(t, [(0.0, 0.0), (0.24, 0.0), (0.34, 1.0), (0.58, 0.15), (1.0, 0.0)])
    hips(p, lift=lerp(-0.12, -0.34, drive) + 0.02 * recoil,
         fwd=lerp(-0.04, 0.14, drive),
         pitch=lerp(-5, 24, drive) - 4 * recoil,
         yaw=lerp(-12, 8, drive), kris_swing=lerp(-8, 22, drive))
    torso(p, lean=lerp(-14, 40, drive) - 5 * recoil, twist=lerp(8, -6, drive),
          head_pitch=lerp(-8, -22, drive))
    arm(p, "R", fwd=lerp(158, 48, drive) + 5 * recoil, out=lerp(16, 12, drive),
        bend=lerp(58, 34, drive) + 8 * recoil, twist=lerp(28, 34, drive), wrist=lerp(-14, 18, drive), grip=1.0)
    arm(p, "L", fwd=lerp(154, 52, drive) + 5 * recoil, out=lerp(18, 12, drive),
        bend=lerp(64, 38, drive) + 8 * recoil, twist=lerp(28, 34, drive), wrist=lerp(-14, 16, drive), grip=1.0)
    leg(p, "R", fwd=lerp(38, 72, drive), knee=lerp(62, 106, drive), foot=lerp(12, 22, drive), toe=12, out=14, yaw=10)
    leg(p, "L", fwd=lerp(-16, -24, drive), knee=lerp(34, 58, drive), foot=lerp(-10, -24, drive), toe=24, out=14, yaw=12)
    return p


def climb_stab(t):
    """Vertical-wall stab charge: LEFT hand locked tightly onto the colossus, torso coiled open,
    RIGHT arm cocked back gripping the Energy Kris trembling at peak tension!"""
    p = Pose()
    trem = math.sin(TAU * t * 10)
    _wall_base(p, lift=-0.03, fwd=0.11, side=-0.04, pitch=6.0, yaw=-24.0, roll=-5.0)
    torso(p, lean=-4.0 + 1.2 * trem, twist=-20.0 + 1.5 * trem, side=4.0,
          head_pitch=14.0, head_turn=28.0)
    # LEFT hand stays firmly planted high on the wall!
    arm(p, "L", fwd=154, out=18, bend=36, wrist=18, grip=1.0, shrug=12)
    # RIGHT arm cocked wide and back ready to drive forward into the vertical core
    arm(p, "R", fwd=126 + 2.0 * trem, out=46, bend=94 + 2.5 * trem, twist=-14, wrist=-10, grip=1.0, shrug=10)
    leg(p, "R", fwd=44, knee=78, foot=6, toe=20, out=18, yaw=14)
    leg(p, "L", fwd=28, knee=52, foot=-4, toe=18, out=16, yaw=12)
    return p


def climb_stab_release(t):
    """Vertical-wall plunge: LEFT hand stays anchored while RIGHT arm whips forward driving the kris in!"""
    p = Pose()
    drive = smoother(min(1.0, t / 0.24))
    recoil = key_lerp(t, [(0.0, 0.0), (0.22, 0.0), (0.34, 1.0), (0.60, 0.0), (1.0, 0.0)])
    _wall_base(p, lift=-0.03, fwd=lerp(0.11, 0.15, drive), side=lerp(-0.04, 0.02, drive),
               pitch=lerp(6, 14, drive), yaw=lerp(-24, 14, drive), roll=lerp(-5, 4, drive))
    torso(p, lean=lerp(-4, 14, drive) - 3 * recoil, twist=lerp(-20, 18, drive),
          head_pitch=lerp(14, 8, drive), head_turn=lerp(28, -10, drive))
    arm(p, "L", fwd=154, out=18, bend=44, wrist=18, grip=1.0, shrug=12)
    arm(p, "R", fwd=lerp(126, 94, drive) + 4 * recoil, out=lerp(46, 12, drive),
        bend=lerp(94, 18, drive) + 6 * recoil, twist=lerp(-14, 16, drive), wrist=lerp(-10, 14, drive), grip=1.0)
    leg(p, "R", fwd=46, knee=82, foot=6, toe=22, out=18, yaw=14)
    leg(p, "L", fwd=30, knee=56, foot=-4, toe=20, out=16, yaw=12)
    return p


# ---------------------------------------------------------------- SWIM / RIDE / GLIDE / DEATH

def swim(t):
    """Fluid freestyle crawl with body roll, high-elbow recovery, deep pull-through & flutter kick."""
    p = Pose()
    roll = 18.0 * wave(t)
    hips(p, lift=-0.18 + 0.02 * math.cos(TAU * t * 2), pitch=76.0, roll=roll, yaw=-6 * wave(t))
    torso(p, lean=4.0, twist=-8 * wave(t), side=-4 * wave(t),
          head_pitch=50.0, head_turn=14.0 * max(0.0, wave(t)))
    for side, off in (("R", 0.0), ("L", 0.5)):
        u = (t + off) % 1.0
        fwd  = key_hermite(u, [(0.0, 172), (0.28, 95), (0.54, 12), (0.76, 86), (1.0, 172)], True)
        out  = key_hermite(u, [(0.0, 12),  (0.28, 22), (0.54, 18), (0.76, 62), (1.0, 12)], True)
        bend = key_hermite(u, [(0.0, 14),  (0.28, 76), (0.54, 18), (0.76, 98), (1.0, 14)], True)
        arm(p, side, fwd=fwd, out=out, bend=bend, wrist=-10, grip=0.10)
        kick = math.sin(TAU * t * 3 + (0 if side == "R" else math.pi))
        leg(p, side, fwd=-2 + 16 * kick, knee=14 + 14 * max(0.0, -kick), foot=-42, toe=-12, out=4)
    return p


def ride(t):
    """Seated on trail bike / jet ski: hands gripping handlebars, knees gripping tank, suspension absorb."""
    p = Pose()
    bump = 0.65 * wave(t) + 0.35 * wave(t * 2 % 1.0, 0.25)
    hips(p, lift=0.01 + 0.018 * bump, fwd=-0.06, pitch=-3 * bump, roll=2.5 * wave(t, 0.25), kris_swing=-12)
    torso(p, lean=26 + 3.0 * bump, side=-2 * wave(t, 0.25), head_pitch=20 - 2 * bump)
    arm(p, "R", fwd=62 - 2 * bump, out=22, bend=42 + 6 * bump, twist=12, wrist=-14, grip=0.95)
    arm(p, "L", fwd=62 - 2 * bump, out=22, bend=42 + 6 * bump, twist=12, wrist=-14, grip=0.95)
    leg(p, "R", fwd=74, knee=92 + 3 * bump, foot=6, toe=4, out=16, yaw=8)
    leg(p, "L", fwd=74, knee=92 + 3 * bump, foot=6, toe=4, out=16, yaw=8)
    return p


def glide(t):
    """Aerodynamic GARUDA glider flight: hands gripping overhead bar, body swept smoothly in airflow."""
    p = Pose()
    s1 = wave(t)
    s2 = wave(t, 0.25)
    hips(p, lift=0.04, pitch=20 + 3 * s1, roll=5 * s2, yaw=2 * s2, kris_swing=18 + 4 * s1)
    torso(p, lean=6 + 2 * s1, side=-3 * s2, head_pitch=18 + 2 * s1)
    arm(p, "R", fwd=166, out=34, bend=16 + 3 * s2, wrist=12, grip=0.95, shrug=18)
    arm(p, "L", fwd=166, out=34, bend=16 - 3 * s2, wrist=12, grip=0.95, shrug=18)
    leg(p, "R", fwd=-14 + 4 * s1, knee=18 + 4 * s2, foot=-36, toe=-10, out=4)
    leg(p, "L", fwd=-10 - 4 * s1, knee=26 - 4 * s2, foot=-36, toe=-10, out=4)
    return p


def death(t):
    """Weighted dramatic collapse: stagger -> knees buckle -> crumple backward/side -> final settle."""
    p = Pose()
    buckle = smoother(clamp01(t / 0.30))
    fall_  = smoother(clamp01((t - 0.22) / 0.46))
    settle = smoother(clamp01((t - 0.64) / 0.36))
    hips(p,
         lift=lerp(lerp(0.0, -0.34, buckle), -0.74, fall_),
         fwd=lerp(0.0, -0.22, fall_),
         side=lerp(0.0, 0.08, fall_),
         pitch=lerp(lerp(0.0, 14.0, buckle), -88.0, fall_),
         roll=lerp(0.0, 14.0, fall_),
         yaw=lerp(0.0, -12.0, fall_),
         kris_swing=lerp(0, -35, fall_))
    torso(p,
          lean=lerp(lerp(0, 28, buckle), -4, fall_),
          twist=lerp(0, 12, fall_),
          head_pitch=lerp(lerp(0, -24, buckle), 10 + 8 * settle, fall_),
          head_turn=26 * settle)
    arm(p, "R", fwd=lerp(lerp(8, 34, buckle), 124, fall_), out=lerp(10, 62, fall_),
        bend=lerp(24, 42 - 22 * settle, fall_), grip=lerp(0.6, 0.15, settle))
    arm(p, "L", fwd=lerp(lerp(6, 22, buckle), 102, fall_), out=lerp(12, 48, fall_),
        bend=lerp(24, 58 - 14 * settle, fall_), grip=lerp(0.6, 0.15, settle))
    leg(p, "R", fwd=lerp(lerp(4, 46, buckle), -4 + 12 * settle, fall_),
        knee=lerp(lerp(6, 88, buckle), 12 + 24 * settle, fall_), foot=-14 * fall_, out=10 * fall_)
    leg(p, "L", fwd=lerp(lerp(6, 28, buckle), -8, fall_),
        knee=lerp(lerp(8, 66, buckle), 16, fall_), foot=-14 * fall_, out=16 * fall_)
    return p


# (name, fn, frames_at_60fps, loop)
CLIPS = [
    ("Idle",             idle,               216, True),
    ("Walk",             walk,                60, True),
    ("Run",              run,                 44, True),
    ("Sprint",           sprint,              34, True),
    ("Jump",             jump,                40, False),
    ("Fall",             fall,                48, True),
    ("Land",             land,                24, False),
    ("Dodge",            dodge,               34, False),
    ("Climb",            climb,               60, True),
    ("ClimbDown",        climb_down,          60, True),
    ("ClimbLeft",        climb_left,          54, True),
    ("ClimbRight",       climb_right,         54, True),
    ("ClimbIdle",        climb_idle,         156, True),
    ("ClimbBrace",       climb_brace,         48, True),
    ("Hang",             hang,               108, True),
    ("Mantle",           mantle,              32, False),
    ("StandBrace",       stand_brace,         48, True),
    ("Stab",             stab,                60, True),
    ("StabRelease",      stab_release,        28, False),
    ("ClimbStab",        climb_stab,          60, True),
    ("ClimbStabRelease", climb_stab_release,  28, False),
    ("Swim",             swim,                66, True),
    ("Death",            death,               78, False),
    ("Ride",             ride,                60, True),
    ("Glide",            glide,               84, True),
]


def build_all(rig, ob=None):
    """Delete existing actions and author all 25 clips on `rig`. Returns [(name, frames)]."""
    global ARM_DOWN, ELBOW_REST, LEG_OUT_REST
    bones = rig.data.bones

    # Measure exact rest angles directly from the armature so zero-angle poses are truly neutral
    du = (bones["upper_arm.R"].tail_local - bones["upper_arm.R"].head_local).normalized()
    ARM_DOWN = 90.0 - math.degrees(math.asin(max(-1.0, min(1.0, -du.z)))) - 4.0
    dl = (bones["lower_arm.R"].tail_local - bones["lower_arm.R"].head_local).normalized()
    ELBOW_REST = math.degrees(math.atan2(dl.y, dl.x) - math.atan2(du.y, du.x))
    dlg = (bones["upper_leg.R"].tail_local - bones["upper_leg.R"].head_local).normalized()
    LEG_OUT_REST = math.degrees(math.atan2(dlg.x, -dlg.z))
    print("ARKA REST COMP: ARM_DOWN=%.1f ELBOW_REST=%.1f LEG_OUT_REST=%.1f" % (ARM_DOWN, ELBOW_REST, LEG_OUT_REST))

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

    report = []
    for name, fn, frames, loop in CLIPS:
        act = bpy.data.actions.new(name)
        act.use_fake_user = True
        rig.animation_data.action = act
        prev = {}
        for f in range(frames + 1):
            t = (f / frames) if loop else min(1.0, f / frames)
            if loop and f == frames:
                t = 0.0  # exact loop seam
            pose = fn(t)
            for pb in rig.pose.bones:
                if not bones[pb.name].use_deform and pb.name != "weapon.R":
                    continue
                q_arm = pose.get(pb.name, Quaternion())
                B = rest[pb.name]
                q = B.inverted() @ q_arm @ B
                if pb.name in prev and prev[pb.name].dot(q) < 0:
                    q = -q
                prev[pb.name] = q
                pb.rotation_quaternion = q
                pb.keyframe_insert("rotation_quaternion", frame=f, group=pb.name)
                if pb.name == "hips":
                    off = pose.get("_hips_loc", Vector())
                    pb.location = rest3["hips"].inverted() @ off
                    pb.keyframe_insert("location", frame=f, group=pb.name)
        report.append((name, frames))
    bpy.ops.object.mode_set(mode='OBJECT')
    return report
