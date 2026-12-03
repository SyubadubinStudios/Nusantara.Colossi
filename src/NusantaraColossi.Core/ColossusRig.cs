using System.Numerics;

namespace NusantaraColossi.Core;

/// <summary>Everything needed to reproduce a colossus pose. Small enough to replicate every network tick.</summary>
public struct ColossusPose
{
    /// <summary>Ground (or water) point under the root pivot.</summary>
    public Vector3 Position;
    public float Yaw;
    /// <summary>Gait cycles travelled (one cycle = one full stride).</summary>
    public float GaitPhase;
    /// <summary>0 when standing, 1 when walking, above 1 when charging.</summary>
    public float GaitWeight;
    public float Time;
    public AttackKind Attack;
    public float AttackProgress;
    public float Kneel;
    public float Shake;
    public float Collapse;
    /// <summary>Head turn toward the target, radians, relative to the body.</summary>
    public float HeadYaw;
}

/// <summary>
/// Pure function from <see cref="ColossusPose"/> to part transforms. Gameplay collision (climbing,
/// cores, attack contacts) and rendering both read these matrices, so what you see is what you grip.
/// </summary>
public static class ColossusRig
{
    public const float StompImpact = .62f;
    public const float RoarImpact = .5f;
    public const float SweepStart = .42f;
    public const float SweepEnd = .68f;

    public static float Duration(AttackKind kind) => kind switch
    {
        AttackKind.Stomp => 2.6f,
        AttackKind.Sweep => 2.4f,
        AttackKind.Roar => 2.8f,
        AttackKind.Charge => 4f,
        AttackKind.ShakeOff => 2.6f,
        _ => 0
    };

    /// <summary>Limb that delivers a stomp for this blueprint.</summary>
    public static PartRole StompLimb(ColossusBlueprint blueprint) => blueprint.Archetype switch
    {
        Archetype.Quadruped => PartRole.LegFrontLeft,
        Archetype.Serpent => PartRole.Head,
        Archetype.Ship => PartRole.Head,
        _ => blueprint.Id == "orangutan-purba" ? PartRole.ArmRight : PartRole.LegRight
    };

    /// <summary>Raise-then-slam curve: rises to 1 by 55% then drops to 0 at the impact moment.</summary>
    public static float Lift(float p) => p < .55f ? Mathx.SmoothStep(0, .55f, p) : p < StompImpact ? 1 - (p - .55f) / (StompImpact - .55f) : 0;

    private static float Bell(float p, float start, float end) =>
        p <= start || p >= end ? 0 : MathF.Sin((p - start) / (end - start) * MathF.PI);

    /// <summary>Heavy asymmetric stride wave: slower grounded stance, brisker forward lift.</summary>
    private static float StrideWave(float angle) => MathF.Sin(angle) + .14f * MathF.Sin(angle * 2f - .4f);

    public static void Evaluate(ColossusBlueprint bp, in ColossusPose pose, Span<Matrix4x4> world)
    {
        if (world.Length < bp.Parts.Length) throw new ArgumentException("Pose buffer too small.", nameof(world));
        var parts = bp.Parts;
        var gaitAngle = Mathx.Tau * pose.GaitPhase;
        var walk = MathF.Min(pose.GaitWeight, 1.6f);
        var p = pose.AttackProgress;
        var stomp = pose.Attack == AttackKind.Stomp ? Lift(p) : 0;
        var stompRecoil = pose.Attack == AttackKind.Stomp ? Bell(p, StompImpact, .88f) : 0;
        var sweep = pose.Attack == AttackKind.Sweep ? Bell(p, .12f, .92f) : 0;
        var sweepSwing = pose.Attack == AttackKind.Sweep ? MathF.Cos(Mathx.SmoothStep(SweepStart - .12f, SweepEnd + .12f, p) * MathF.PI) : 0; // 1 → -1
        var roarCrouch = pose.Attack == AttackKind.Roar ? Bell(p, 0, .22f) : 0;
        var roar = pose.Attack == AttackKind.Roar ? Bell(p, .12f, .88f) : 0;
        var roarTremor = roar * MathF.Sin(pose.Time * 34f);
        var charge = pose.Attack == AttackKind.Charge ? Bell(p, 0, 1) : 0;
        var stompLimb = StompLimb(bp);
        var isGaruda = bp.Id == "garuda-agung";
        var isKomodo = bp.Id == "komodo-agung";

        // ---- root ----
        float pitch = 0, roll = 0, rootYaw = 0, lift = 0, swayX = 0;
        var breath = MathF.Sin(pose.Time * 1.05f);
        switch (bp.Archetype)
        {
            case Archetype.Quadruped:
                lift -= MathF.Abs(MathF.Sin(gaitAngle * 2)) * .38f * walk;
                swayX += MathF.Sin(gaitAngle) * (isKomodo ? .55f : .28f) * walk;
                roll += MathF.Sin(gaitAngle) * (isKomodo ? .04f : .025f) * walk;
                if (isKomodo) rootYaw += MathF.Sin(gaitAngle) * .08f * walk; // lizard lateral undulation
                pitch -= stomp * .17f - stompRecoil * .07f;
                lift -= stompRecoil * .45f;
                pitch += charge * .09f;
                lift -= pose.Kneel * bp.RootHeight * .3f;
                pitch += pose.Kneel * .12f;
                break;
            case Archetype.Biped:
                lift -= MathF.Abs(MathF.Sin(gaitAngle * 2)) * .5f * walk;
                swayX += MathF.Sin(gaitAngle) * .55f * walk;
                roll += MathF.Sin(gaitAngle) * .036f * walk;
                rootYaw += MathF.Sin(gaitAngle) * .045f * walk;
                // Weight shifts slightly back & away from the rising stomp limb, then compresses on impact
                pitch -= stomp * .11f - stompRecoil * .08f;
                roll += (stompLimb == PartRole.LegRight || stompLimb == PartRole.ArmRight ? -1 : 1) * stomp * .06f;
                lift -= stompRecoil * .55f + roarCrouch * bp.RootHeight * .08f;
                pitch += roarCrouch * .08f - roar * .06f;
                lift -= pose.Kneel * bp.RootHeight * .38f;
                pitch += pose.Kneel * .18f;
                break;
            case Archetype.Serpent:
                lift += MathF.Sin(pose.Time * .65f) * .45f - pose.Kneel * 2.5f;
                roll += MathF.Sin(pose.Time * .48f + gaitAngle * .3f) * .055f;
                pitch -= roar * .24f - roarCrouch * .08f;
                break;
            case Archetype.Ship:
                roll += MathF.Sin(pose.Time * .7f) * .058f + MathF.Sin(pose.Time * 1.27f) * .018f;
                pitch += MathF.Sin(pose.Time * .53f + 1) * .03f + MathF.Sin(pose.Time * .91f) * .01f;
                lift += MathF.Sin(pose.Time * .9f) * .42f - pose.Kneel * 1.6f;
                roll += sweep * .12f;
                break;
        }
        lift += breath * .14f;
        roll += pose.Shake * (MathF.Sin(pose.Time * 9.3f) * .08f + MathF.Sin(pose.Time * 15.1f) * .028f) * (bp.Archetype == Archetype.Ship ? 2.1f : 1);
        pitch += pose.Shake * MathF.Sin(pose.Time * 7.1f + .6f) * .05f;
        roll += pose.Collapse * 1.15f;
        pitch += pose.Collapse * .18f;
        lift -= pose.Collapse * bp.RootHeight * .62f;

        var rootLocal = Quaternion.CreateFromYawPitchRoll(rootYaw, pitch, roll);
        var rootOffset = Vector3.Transform(new Vector3(swayX, lift, 0), Matrix4x4.CreateRotationY(pose.Yaw));
        world[0] = Matrix4x4.CreateFromQuaternion(rootLocal) * Matrix4x4.CreateRotationY(pose.Yaw) *
                   Matrix4x4.CreateTranslation(pose.Position + new Vector3(0, bp.RootHeight, 0) + rootOffset);

        // ---- children (parents always precede children in the blueprint) ----
        for (var i = 1; i < parts.Length; i++)
        {
            var part = parts[i];
            float rx = 0, ry = 0, rz = 0;
            var phase = gaitAngle + part.GaitPhase * Mathx.Tau;
            var swing = StrideWave(phase);
            var isLeft = part.Role is PartRole.ArmLeft or PartRole.LegLeft or PartRole.LegFrontLeft or PartRole.LegBackLeft || part.Id.EndsWith("-l", StringComparison.Ordinal);
            var sgn = isLeft ? -1f : 1f;
            switch (part.Role)
            {
                case PartRole.LegFrontLeft or PartRole.LegFrontRight or PartRole.LegBackLeft or PartRole.LegBackRight
                    or PartRole.LegLeft or PartRole.LegRight:
                    rx = part.GaitAmplitude * swing * walk;
                    if (part.Role == stompLimb) rx -= stomp * 1.05f - stompRecoil * .08f;
                    if (pose.Kneel > 0)
                        rx += part.Role is PartRole.LegFrontLeft or PartRole.LegFrontRight or PartRole.LegLeft or PartRole.LegRight
                            ? -pose.Kneel * .55f : pose.Kneel * .3f;
                    if (pose.Collapse > 0)
                    {
                        rx += (isLeft ? -.28f : .22f) * pose.Collapse;
                        rz += sgn * .16f * pose.Collapse;
                    }
                    break;
                case PartRole.ArmLeft or PartRole.ArmRight:
                    if (isGaruda)
                    {
                        // Colossal eagle wings: gentle majestic flap & glide roll (keeps wing runways walkable!)
                        var flap = MathF.Sin(pose.Time * 1.15f + gaitAngle * .5f) * (.07f + .06f * walk);
                        rz = sgn * (flap + roar * .28f - pose.Kneel * .22f - pose.Collapse * .32f);
                        ry = sgn * (-roar * .16f + sweep * sweepSwing * .38f);
                        rx = pose.Shake * MathF.Sin(pose.Time * 10.5f + sgn) * .12f;
                    }
                    else
                    {
                        rx = part.GaitAmplitude * swing * walk + breath * .025f;
                        if (part.Role == stompLimb) rx -= stomp * 1.9f - stompRecoil * .12f;
                        if (part.Role == PartRole.ArmRight)
                        {
                            rz += sweep * 1.1f;
                            ry += sweep * sweepSwing * .9f;
                        }
                        rx -= roar * .36f - roarCrouch * .16f;
                        rz += sgn * (roar * .46f + breath * .03f);
                        rz += pose.Shake * MathF.Sin(pose.Time * 11.2f + sgn * 1.2f) * .14f;
                        rx += pose.Kneel * .24f;
                    }
                    break;
                case PartRole.Tail:
                    ry = part.GaitAmplitude * MathF.Sin(pose.Time * 1.35f + part.GaitPhase * Mathx.Tau) + part.GaitAmplitude * swing * walk * .72f;
                    ry += sweep * sweepSwing * 1.25f + pose.Shake * MathF.Sin(pose.Time * 11.5f + part.GaitPhase * 5f) * .32f;
                    rx = breath * .035f - roar * .12f;
                    break;
                case PartRole.Segment:
                    ry = part.GaitAmplitude * MathF.Sin(gaitAngle * .55f + pose.Time * .45f - part.GaitPhase * Mathx.Tau);
                    ry += sweep * sweepSwing * .24f + pose.Shake * MathF.Sin(pose.Time * 10.2f - part.GaitPhase * 6f) * .22f;
                    rx = MathF.Sin(pose.Time * .55f - part.GaitPhase * 4.2f) * .035f - roar * (i <= 2 ? .08f : 0);
                    rz = MathF.Sin(pose.Time * .45f - part.GaitPhase * 3.5f) * .025f;
                    break;
                case PartRole.Head:
                    rx = MathF.Sin(gaitAngle * 2) * .04f * walk + breath * .028f + roarCrouch * .16f - roar * .56f + charge * .28f + pose.Kneel * .32f + stompRecoil * .12f;
                    if (part.Role == stompLimb) rx -= stomp * .82f; // serpent rears its head, then slams it down
                    ry = pose.HeadYaw + pose.Shake * MathF.Sin(pose.Time * 11.8f - .4f) * .28f;
                    rz = roarTremor * .045f + pose.Shake * MathF.Cos(pose.Time * 9.5f) * .1f;
                    break;
                case PartRole.Neck:
                    rx = roarCrouch * .12f - roar * .26f + charge * .16f + pose.Kneel * .22f + breath * .02f;
                    ry = pose.HeadYaw * .35f + pose.Shake * MathF.Sin(pose.Time * 11.2f - .25f) * .18f;
                    break;
                case PartRole.Torso:
                    ry = -MathF.Sin(gaitAngle) * .075f * walk + sweep * sweepSwing * .28f + pose.Shake * MathF.Sin(pose.Time * 10.2f - .15f) * .14f;
                    rx = roarCrouch * .12f - roar * .15f + breath * .022f + stompRecoil * .08f + pose.Kneel * .14f;
                    rz = -MathF.Sin(gaitAngle) * .028f * walk + pose.Shake * MathF.Cos(pose.Time * 9.8f) * .07f;
                    break;
                case PartRole.Mast:
                    rz = part.GaitAmplitude * MathF.Sin(pose.Time * .82f) + pose.Shake * MathF.Sin(pose.Time * 6.8f) * .06f;
                    rx = MathF.Sin(pose.Time * .58f + .6f) * .022f;
                    break;
                case PartRole.Sail:
                    ry = part.GaitAmplitude * MathF.Sin(pose.Time * .52f + i * .6f) + sweep * sweepSwing * .62f;
                    rx = MathF.Sin(pose.Time * 1.4f + i) * .04f + pose.Shake * MathF.Sin(pose.Time * 12f) * .08f;
                    break;
                case PartRole.Fin:
                    rz = MathF.Sin(pose.Time * 1.1f - part.GaitPhase * 4f) * .07f;
                    break;
            }
            var local = Matrix4x4.CreateFromYawPitchRoll(ry, rx, rz) *
                        Matrix4x4.CreateFromYawPitchRoll(part.Tilt.Y, part.Tilt.X, part.Tilt.Z) *
                        Matrix4x4.CreateTranslation(part.Joint);
            world[i] = local * world[part.Parent];
        }
    }

    /// <summary>World transform of a part's collision box (centre-origin, no scale).</summary>
    public static Matrix4x4 BoxWorld(PartBlueprint part, in Matrix4x4 partWorld) => Matrix4x4.CreateTranslation(part.Center) * partWorld;

    /// <summary>Point on a box face in box-local coordinates. uv ∈ [-1, 1] spans the face.</summary>
    public static Vector3 FacePoint(Vector3 half, int axis, float sign, Vector2 uv)
    {
        var u = (axis + 1) % 3;
        var v = (axis + 2) % 3;
        var point = Mathx.WithComponent(Vector3.Zero, axis, sign * Mathx.Component(half, axis));
        point = Mathx.WithComponent(point, u, uv.X * Mathx.Component(half, u));
        return Mathx.WithComponent(point, v, uv.Y * Mathx.Component(half, v));
    }

    public static (Vector3 Position, Vector3 Normal) CoreWorld(ColossusBlueprint bp, CoreBlueprint core, ReadOnlySpan<Matrix4x4> world)
    {
        var part = bp.Parts[core.Part];
        var box = BoxWorld(part, world[core.Part]);
        var local = FacePoint(part.Half, core.FaceAxis, core.FaceSign, core.Uv);
        return (Vector3.Transform(local, box), Vector3.Normalize(Vector3.TransformNormal(Mathx.Axis(core.FaceAxis, core.FaceSign), box)));
    }

    /// <summary>World position of the far end of a limb (foot, fist, head tip) used for stomp contacts.</summary>
    public static Vector3 LimbTip(ColossusBlueprint bp, int partIndex, ReadOnlySpan<Matrix4x4> world)
    {
        var part = bp.Parts[partIndex];
        var tip = part.Center + Vector3.Normalize(part.Center == Vector3.Zero ? Vector3.UnitZ : part.Center) * MathF.Max(part.Half.Y, part.Half.Z) * 1.0f;
        if (part.Role is PartRole.LegLeft or PartRole.LegRight or PartRole.LegFrontLeft or PartRole.LegFrontRight
            or PartRole.LegBackLeft or PartRole.LegBackRight or PartRole.ArmLeft or PartRole.ArmRight)
            tip = part.Center + new Vector3(0, -part.Half.Y, 0);
        return Vector3.Transform(tip, world[partIndex]);
    }
}
