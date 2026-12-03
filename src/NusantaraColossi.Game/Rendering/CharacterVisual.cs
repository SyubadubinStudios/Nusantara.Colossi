using System.Numerics;
using NusantaraColossi.Core;
using ThreeNet;

namespace NusantaraColossi.Game.Rendering;

/// <summary>
/// Arka (and his holographic decoy). Uses the 25-bone rigged Rodin model (assets/models/arka.glb) with
/// 25 biomechanical clips, drawn glowing Energy Kris, post-animation Hand &amp; Foot Climbing IK, and subtle
/// head look-at. Falls back gracefully to a procedural figure if the asset is absent.
/// </summary>
internal sealed class CharacterVisual
{
    public Node Root { get; }
    private readonly Node body;
    private readonly bool hologram;
    private readonly Node? hips, torso, head, armL, armR, legL, legR, blade;
    private readonly Dictionary<string, AnimationPlayer> clips = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string, float> durations = new(StringComparer.OrdinalIgnoreCase);
    private readonly AnimationPlayer[] allPlayers = [];
    private readonly float[] savedWeights = [];
    private static readonly HashSet<string> OneShots = new(StringComparer.OrdinalIgnoreCase)
        { "Death", "Dodge", "StabRelease", "ClimbStabRelease", "Land", "Mantle", "Jump" };
    private readonly AnimationMixer mixer = new();
    private string currentClip = "";
    private float phase;
    private Quaternion smoothedRotation = Quaternion.Identity;
    private Vector3 smoothedPosition;
    private bool first = true;

    public bool HasModel => clips.Count > 0 || modelLoaded;
    private readonly bool modelLoaded;
    private readonly (Node Upper, Node Lower, Node End)?[] arms = [];
    private readonly (Node Upper, Node Lower, Node End)?[] legs = [];
    private readonly Node? headBone;
    private readonly Node? drawnKris;
    private readonly Material? krisBladeMat;
    private readonly Material? krisAuraMat;
    private Quaternion lookOffset = Quaternion.Identity;
    private bool isVisible = true;
    private bool appliedPostAnim;

    // Animation state transitions & true surface-relative climbing motion
    private PlayerMode prevMode = PlayerMode.Ground;
    private bool prevStanding;
    private float lastAirVelY;
    private int prevContactBox = -1;
    private Vector3 prevContactLocal;
    private float smoothClimbRight, smoothClimbUp, smoothSurfaceSpeed;
    private float stabRelease, dodgeHold, landHold, mantleHold, oneShotElapsed;
    private bool wasClimbStab;
    private bool hadPrev;

    public CharacterVisual(WorldRenderer world, Scene scene, string name, Vector3 jacket, bool hologram = false)
    {
        this.hologram = hologram;
        Root = scene.CreateNode(name: name);
        body = Root.CreateChild("body");
        var path = AssetPaths.Model("arka");
        if (File.Exists(path))
        {
            try
            {
                var before = scene.Animations.Count;
                var import = scene.LoadModel(path, body);
                import.Root.Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitY, MathF.PI); // model faces -Z
                var useGpuSkin = Environment.GetEnvironmentVariable("NC_CPU_SKIN") != "1";
                ConfigureRiggedMeshes(import.Root, hologram, useGpuSkin);

                var count = scene.Animations.Count - before;
                allPlayers = new AnimationPlayer[count];
                savedWeights = new float[count];
                for (var i = 0; i < count; i++)
                {
                    var clip = scene.Animations[before + i];
                    var player = clip.Play(loop: true, weight: 0);
                    clips[clip.Name] = player;
                    durations[clip.Name] = clip.Duration;
                    allPlayers[i] = player;
                }
                modelLoaded = true;
                arms =
                [
                    FindChain(import.Root, "upper_arm.R", "lower_arm.R", "hand.R"),
                    FindChain(import.Root, "upper_arm.L", "lower_arm.L", "hand.L")
                ];
                legs =
                [
                    FindChain(import.Root, "upper_leg.R", "lower_leg.R", "foot.R"),
                    FindChain(import.Root, "upper_leg.L", "lower_leg.L", "foot.L")
                ];
                headBone = FindNode(import.Root, "head");
                if (!hologram && FindNode(import.Root, "weapon.R") is { } weaponSocket)
                    (drawnKris, krisBladeMat, krisAuraMat) = BuildEnergyKris(scene, weaponSocket);

                Play(hologram ? Pick("StandBrace", "Idle") : "Idle", 0);
                return;
            }
            catch (ThreeNetException) { /* fall back to the procedural figure */ }
        }

        MaterialOptions Look(Vector3 c, float rough = .8f) => hologram
            ? MaterialOptions.Basic(new Vector4(.25f, .85f, .82f, .35f)) with { AlphaMode = AlphaMode.Additive, DepthWrite = false, EmissiveIntensity = 1.5f }
            : MaterialOptions.Pbr(new Vector4(c, 1), 0, rough);
        var jacketMat = scene.CreateMaterial(Look(jacket));
        var skin = scene.CreateMaterial(Look(new Vector3(.55f, .36f, .24f), .6f));
        var dark = scene.CreateMaterial(Look(new Vector3(.08f, .09f, .1f)));
        var batik = scene.CreateMaterial(Look(new Vector3(.78f, .55f, .2f), .7f));
        var visor = scene.CreateMaterial(hologram ? Look(Vector3.One) : MaterialOptions.Pbr(new Vector4(.1f, .5f, .5f, 1), .5f, .2f) with { Emissive = new Vector3(.25f, .85f, .82f), EmissiveIntensity = 2 });
        var bladeMat = scene.CreateMaterial(hologram ? Look(Vector3.One) : MaterialOptions.Pbr(new Vector4(1f, .75f, .35f, 1), 1, .2f) with { Emissive = new Vector3(1f, .65f, .25f), EmissiveIntensity = 1.5f });
        var capsule = scene.CreateCapsuleGeometry(.5f, 1, 12, 4);
        var ball = scene.CreateSphereGeometry(1, 14, 10);
        var cube = scene.CreateBoxGeometry();

        Node Part(Node parent, Geometry g, Material m, Vector3 p, Vector3 s)
        {
            var n = scene.AddMesh(g, m, parent);
            n.Position = p;
            n.Scale = s;
            n.CastShadow = !hologram;
            return n;
        }
        hips = body.CreateChild("hips");
        hips.Position = new Vector3(0, .95f, 0);
        torso = hips.CreateChild("torso");
        Part(torso, capsule, jacketMat, new Vector3(0, .3f, 0), new Vector3(.4f, .5f, .26f));
        Part(torso, cube, batik, new Vector3(0, .58f, .02f), new Vector3(.36f, .08f, .28f)); // batik scarf
        Part(torso, cube, dark, new Vector3(0, .32f, -.18f), new Vector3(.3f, .38f, .16f));  // climbing pack
        head = torso.CreateChild("head");
        head.Position = new Vector3(0, .72f, 0);
        Part(head, ball, skin, new Vector3(0, .02f, 0), new Vector3(.12f, .14f, .13f));
        Part(head, ball, dark, new Vector3(0, .08f, -.01f), new Vector3(.125f, .1f, .13f)); // hair
        Part(head, cube, visor, new Vector3(0, .03f, .11f), new Vector3(.2f, .045f, .03f));
        Node Limb(Node parent, Vector3 pivot, Material m, float length, float width)
        {
            var joint = parent.CreateChild();
            joint.Position = pivot;
            Part(joint, capsule, m, new Vector3(0, -length * .5f, 0), new Vector3(width, length, width));
            return joint;
        }
        armL = Limb(torso, new Vector3(-.24f, .55f, 0), jacketMat, .62f, .11f);
        armR = Limb(torso, new Vector3(.24f, .55f, 0), jacketMat, .62f, .11f);
        legL = Limb(hips, new Vector3(-.1f, 0, 0), dark, .92f, .14f);
        legR = Limb(hips, new Vector3(.1f, 0, 0), dark, .92f, .14f);
        blade = Part(armR, cube, bladeMat, new Vector3(0, -.68f, .12f), new Vector3(.03f, .05f, .42f)); // keris-shaped energy blade
    }

    private static void ConfigureRiggedMeshes(Node root, bool hologram, bool useGpuSkin)
    {
        var stack = new Stack<Node>();
        stack.Push(root);
        while (stack.Count > 0)
        {
            var n = stack.Pop();
            if (n.Material is { } mat)
            {
                if (hologram)
                {
                    mat.Update(_ => MaterialOptions.Basic(new Vector4(.25f, .9f, .88f, .38f)) with
                    {
                        AlphaMode = AlphaMode.Additive,
                        DepthWrite = false,
                        EmissiveIntensity = 1.8f
                    });
                }
                n.CastShadow = !hologram;
                n.ReceiveShadow = false;
                if (useGpuSkin)
                {
                    try { n.GpuSkinning = true; }
                    catch (ThreeNetException) { }
                }
            }
            foreach (var c in n.Children) stack.Push(c);
        }
    }

    /// <summary>
    /// Sculpted glowing Energy Kris mounted on Arka's <c>weapon.R</c> bone socket: dark bronze hilt, gold
    /// Indonesian mendak guard, wavy three-luk glowing blade, and additive energy aura.
    /// </summary>
    private static (Node Root, Material BladeMat, Material AuraMat) BuildEnergyKris(Scene scene, Node socket)
    {
        var kris = socket.CreateChild("energy-kris");
        var cube = scene.CreateBoxGeometry();
        var cyl = scene.CreateCylinderGeometry(.5f, .5f, 1, 10);
        var hiltMat = scene.CreateMaterial(MaterialOptions.Pbr(new Vector4(.16f, .12f, .09f, 1), .3f, .5f));
        var goldMat = scene.CreateMaterial(MaterialOptions.Pbr(new Vector4(.96f, .76f, .32f, 1), .95f, .25f));
        var bladeMat = scene.CreateMaterial(MaterialOptions.Pbr(new Vector4(.65f, .96f, 1f, 1), .7f, .15f) with
        {
            Emissive = new Vector3(.35f, .92f, 1f),
            EmissiveIntensity = 3.2f
        });
        var auraMat = scene.CreateMaterial(MaterialOptions.Basic(new Vector4(.35f, .95f, 1f, .42f)) with
        {
            AlphaMode = AlphaMode.Additive,
            DepthWrite = false,
            EmissiveIntensity = 2.6f
        });

        Node Add(Geometry g, Material m, Vector3 pos, Vector3 scale, float tiltZ = 0)
        {
            var n = scene.AddMesh(g, m, kris);
            n.Position = pos;
            n.Scale = scale;
            if (tiltZ != 0) n.Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitZ, tiltZ);
            n.CastShadow = false;
            return n;
        }

        // Handle & carved crossguard (ganja)
        Add(cyl, hiltMat, new Vector3(0, -.045f, 0), new Vector3(.026f, .12f, .026f));
        Add(cube, goldMat, new Vector3(0, .022f, 0), new Vector3(.095f, .024f, .028f), .18f);
        // Wavy luk kris blade segments extending along weapon.R +Y
        Add(cube, bladeMat, new Vector3(.009f, .105f, 0), new Vector3(.036f, .14f, .010f), -.16f);
        Add(cube, bladeMat, new Vector3(-.009f, .235f, 0), new Vector3(.030f, .14f, .009f), .18f);
        Add(cube, bladeMat, new Vector3(.007f, .355f, 0), new Vector3(.022f, .13f, .008f), -.16f);
        Add(cube, bladeMat, new Vector3(0, .455f, 0), new Vector3(.012f, .10f, .006f), .06f);
        // Energy aura sheath around the blade
        Add(cube, auraMat, new Vector3(0, .265f, 0), new Vector3(.062f, .44f, .022f));

        kris.Visible = false;
        return (kris, bladeMat, auraMat);
    }

    internal static Node? FindNode(Node node, string name)
    {
        if (node.Name == name) return node;
        foreach (var child in node.Children)
            if (FindNode(child, name) is { } found) return found;
        return null;
    }

    private static (Node, Node, Node)? FindChain(Node root, string upperName, string lowerName, string endName) =>
        FindNode(root, upperName) is { } upper && FindNode(root, lowerName) is { } lower && FindNode(root, endName) is { } end
            ? (upper, lower, end) : null;

    /// <summary>Advances the holographic decoy's clip mixer and rotates it gently toward the colossus.</summary>
    public void UpdateDecoy(Vector3 targetPos, float dt, float time)
    {
        var toTarget = Mathx.Flat(targetPos - Root.Position);
        if (toTarget.LengthSquared() > .01f)
            Root.Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitY, Mathx.YawOf(toTarget));
        if (clips.Count > 0) mixer.Update(dt);
        else if (hips is not null) hips.Position = new Vector3(0, .95f + MathF.Sin(time * 3f) * .04f, 0);
    }

    private string Pick(string preferred, string fallback) => clips.ContainsKey(preferred) ? preferred : fallback;

    private void Play(string name, float fade)
    {
        if (currentClip == name || !clips.TryGetValue(name, out var next)) return;
        if (OneShots.Contains(name)) { next.Time = 0; next.Speed = 1; oneShotElapsed = 0; }
        if (clips.TryGetValue(currentClip, out var previous)) mixer.CrossFade(previous, next, fade);
        else { next.Weight = 1; next.Time = 0; }
        currentClip = name;
    }

    public void Update(Player p, ClimbWorld climb, RegionDefinition region, float shake, float gust, float dt, bool visible = true)
    {
        isVisible = visible && (p.Mode != PlayerMode.Dead || (modelLoaded && clips.ContainsKey("Death")));
        Root.Visible = isVisible;
        appliedPostAnim = false;

        var up = Mathx.SafeNormalize(p.Up, Vector3.UnitY);
        var forward = p.Facing - up * Vector3.Dot(p.Facing, up);
        forward = Mathx.SafeNormalize(forward, Vector3.Cross(Vector3.UnitX, up));
        var right = Vector3.Cross(up, forward);
        var basis = new Matrix4x4(right.X, right.Y, right.Z, 0, up.X, up.Y, up.Z, 0, forward.X, forward.Y, forward.Z, 0, 0, 0, 0, 1);
        var target = Quaternion.Normalize(Quaternion.CreateFromRotationMatrix(basis));
        if (first) { smoothedRotation = target; smoothedPosition = p.Position; first = false; }
        smoothedRotation = Quaternion.Slerp(smoothedRotation, target, 1 - MathF.Exp(-14 * dt));
        smoothedPosition = Vector3.Distance(smoothedPosition, p.Position) > 3 ? p.Position : Mathx.Damp(smoothedPosition, p.Position, 25, dt);
        // Never sink boots underground when clinging to the lowest ankle of a stepping/kneeling guardian.
        var renderedPos = smoothedPosition;
        if (p.Mode == PlayerMode.Attached && !p.IsStanding)
        {
            var ground = region.Height(renderedPos.X, renderedPos.Z);
            if (renderedPos.Y < ground) renderedPos.Y = ground;
        }
        Root.Position = renderedPos;
        Root.Rotation = smoothedRotation;

        // Track true surface-local climbing / walking displacement on moving colossi
        // (Player.Velocity stores the colossus's own velocity while attached, not Arka's climbing motion!)
        var climbRightVel = 0f;
        var climbUpVel = 0f;
        var surfaceSpeed = 0f;
        if (p.Mode == PlayerMode.Attached && (uint)p.Contact.Box < (uint)climb.Count)
        {
            if (prevContactBox == p.Contact.Box && dt > 1e-4f)
            {
                var localDelta = p.Contact.Local - prevContactLocal;
                var worldDisp = Vector3.TransformNormal(localDelta, climb[p.Contact.Box].World) / dt;
                // Anatomical right = Cross(forward, up) because arka.glb is rotated PI around Y!
                var anatRight = Mathx.SafeNormalize(Vector3.Cross(forward, up), Vector3.UnitX);
                climbRightVel = Vector3.Dot(worldDisp, anatRight);
                climbUpVel = Vector3.Dot(worldDisp, up);
                surfaceSpeed = worldDisp.Length();
            }
            prevContactBox = p.Contact.Box;
            prevContactLocal = p.Contact.Local;
        }
        else
        {
            prevContactBox = -1;
        }
        var velSmooth = 1 - MathF.Exp(-12 * dt);
        smoothClimbRight += (climbRightVel - smoothClimbRight) * velSmooth;
        smoothClimbUp += (climbUpVel - smoothClimbUp) * velSmooth;
        smoothSurfaceSpeed += (surfaceSpeed - smoothSurfaceSpeed) * velSmooth;

        var climbing = p.Mode == PlayerMode.Attached && !p.IsStanding;
        var hanging = climbing && p.Up.Y < .1f && Vector3.Dot(p.Facing, Vector3.UnitY) > .5f;

        // Detect impact landing & ledge mantle transitions
        if (p.Mode == PlayerMode.Air)
        {
            if (p.Velocity.Y < lastAirVelY) lastAirVelY = p.Velocity.Y;
        }
        else if (hadPrev)
        {
            if (prevMode == PlayerMode.Air && (p.Mode == PlayerMode.Ground || (p.Mode == PlayerMode.Attached && p.IsStanding)) && lastAirVelY < -6.5f)
                landHold = .38f;
            if (prevMode == PlayerMode.Attached && !prevStanding && p.Mode == PlayerMode.Attached && p.IsStanding)
                mantleHold = .48f;
            lastAirVelY = 0;
        }
        prevMode = p.Mode;
        prevStanding = p.IsStanding;
        hadPrev = true;

        if (clips.Count > 0)
        {
            var horizontal = p.Mode == PlayerMode.Attached
                ? smoothSurfaceSpeed
                : new Vector2(p.Velocity.X, p.Velocity.Z).Length();

            if (p.Charging) wasClimbStab = climbing;
            if (p.PendingStabRelease) stabRelease = .45f;
            stabRelease = MathF.Max(0, stabRelease - dt);
            if (p.DodgeTimer > 0) dodgeHold = .48f;
            dodgeHold = MathF.Max(0, dodgeHold - dt);
            landHold = MathF.Max(0, landHold - dt);
            mantleHold = MathF.Max(0, mantleHold - dt);
            if (p.Charging || dodgeHold > 0 || p.Mode == PlayerMode.Air || p.IsRiding || p.Gliding)
            {
                landHold = 0;
                mantleHold = 0;
            }
            else if (p.IsMoving && horizontal > 2.2f)
            {
                landHold = 0;
            }

            // Pick best clip across all 25 authored actions (graceful fallback if an older rig is present)
            var bracing = p.Mode == PlayerMode.Attached && (shake > .32f || gust > .48f);
            string clip;
            if (p.Mode == PlayerMode.Dead) clip = Pick("Death", "Idle");
            else if (p.IsRiding) clip = Pick("Ride", "Idle");
            else if (p.Gliding) clip = Pick("Glide", "Hang");
            else if (p.Charging) clip = climbing ? Pick("ClimbStab", "Stab") : "Stab";
            else if (stabRelease > 0) clip = wasClimbStab ? Pick("ClimbStabRelease", Pick("StabRelease", "Stab")) : Pick("StabRelease", "Stab");
            else if (dodgeHold > 0 && p.Mode != PlayerMode.Attached) clip = Pick("Dodge", "Run");
            else if (p.Mode == PlayerMode.Swim) clip = Pick("Swim", "Run");
            else if (p.Mode == PlayerMode.Air) clip = p.Velocity.Y < -4.5f || p.AirTime > .58f ? Pick("Fall", "Jump") : "Jump";
            else if (mantleHold > 0 && p.Mode == PlayerMode.Attached && p.IsStanding) clip = Pick("Mantle", "Climb");
            else if (hanging) clip = "Hang";
            else if (climbing)
            {
                if (bracing) clip = Pick("ClimbBrace", "ClimbIdle");
                else if (p.IsMoving)
                {
                    if (MathF.Abs(smoothClimbRight) > MathF.Abs(smoothClimbUp) * 1.15f && MathF.Abs(smoothClimbRight) > .35f)
                        clip = smoothClimbRight > 0 ? Pick("ClimbRight", "Climb") : Pick("ClimbLeft", "Climb");
                    else if (smoothClimbUp < -.35f)
                        clip = Pick("ClimbDown", "Climb");
                    else
                        clip = "Climb";
                }
                else clip = Pick("ClimbIdle", "Hang");
            }
            else if (bracing && p.IsStanding) clip = Pick("StandBrace", "Idle");
            else if (landHold > 0) clip = Pick("Land", "Idle");
            else if (p.IsMoving)
            {
                clip = horizontal > 7.0f ? Pick("Sprint", "Run")
                    : horizontal < 2.9f ? Pick("Walk", "Run")
                    : "Run";
            }
            else clip = "Idle";

            var fade = clip is "Dodge" or "StabRelease" or "ClimbStabRelease" or "Land" or "Mantle" ? .08f
                : clip is "ClimbBrace" or "StandBrace" or "ClimbStab" or "Stab" ? .12f
                : .18f;
            Play(clip, fade);
            mixer.Update(dt);

            if (OneShots.Contains(currentClip) && clips.TryGetValue(currentClip, out var shot) && durations.TryGetValue(currentClip, out var length)
                && (oneShotElapsed += dt) >= length - 1 / 60f)
            {
                shot.Time = length - 1 / 60f;
                shot.Speed = 0;
            }

            // Velocity-scaled playback speeds so footsteps and hand-reaches stay crisp & slip-free
            var climbSpeed = p.IsMoving ? Math.Clamp(MathF.Max(smoothSurfaceSpeed, 1.8f) / 2.5f, .65f, 1.55f) : 0f;
            if (clips.TryGetValue("Climb", out var cUp)) cUp.Speed = climbSpeed;
            if (clips.TryGetValue("ClimbDown", out var cDn)) cDn.Speed = climbSpeed;
            if (clips.TryGetValue("ClimbLeft", out var cLt)) cLt.Speed = climbSpeed;
            if (clips.TryGetValue("ClimbRight", out var cRt)) cRt.Speed = climbSpeed;
            if (clips.TryGetValue("Walk", out var walk)) walk.Speed = Math.Clamp(horizontal / 2.2f, .65f, 1.45f);
            if (clips.TryGetValue("Run", out var run)) run.Speed = Math.Clamp(horizontal / 5.5f, .65f, 1.55f);
            if (clips.TryGetValue("Sprint", out var sprint)) sprint.Speed = Math.Clamp(horizontal / 8.5f, .75f, 1.4f);

            // Drawn glowing Energy Kris on weapon.R during stab charge & plunge
            if (drawnKris is not null)
            {
                var showKris = p.Charging || stabRelease > 0;
                drawnKris.Visible = showKris;
                if (showKris && krisBladeMat is not null && krisAuraMat is not null)
                {
                    var power = p.Charging ? p.StabCharge : MathF.Min(1f, stabRelease / .35f);
                    var bladeColor = Vector3.Lerp(new Vector3(.35f, .92f, 1f), new Vector3(1f, .86f, .38f), power);
                    krisBladeMat.Update(o => o with { Emissive = bladeColor, EmissiveIntensity = 2.6f + power * 6.5f });
                    krisAuraMat.Update(o => o with { BaseColor = new Vector4(bladeColor, .32f + power * .45f), EmissiveIntensity = 2f + power * 5f });
                }
            }
            return;
        }

        if (hips is null) return;
        // ---- procedural fallback animation ----
        var speed = p.Mode == PlayerMode.Attached ? (p.IsMoving ? 1 : 0) : MathF.Min(1, new Vector2(p.Velocity.X, p.Velocity.Z).Length() / 8);
        phase += dt * (climbing ? 5 : 4 + speed * 7) * (p.IsMoving || speed > .1f ? 1 : 0);
        var s = MathF.Sin(phase);
        float lArm, rArm, lLeg, rLeg, lean = 0, spread = 0;
        if (p.Charging)
        {
            var c = p.StabCharge;
            lArm = rArm = -2.6f - c * .4f;
            lLeg = .2f; rLeg = -.2f;
            lean = -.15f * c;
        }
        else if (climbing)
        {
            lArm = -2.4f + s * .5f; rArm = -2.4f - s * .5f;
            lLeg = .5f - s * .4f; rLeg = .5f + s * .4f;
            spread = .25f;
        }
        else if (p.Mode == PlayerMode.Air)
        {
            lArm = -1.2f; rArm = -1.4f; lLeg = .9f; rLeg = .3f;
        }
        else
        {
            var stride = .9f * speed;
            lArm = -s * stride * .8f; rArm = s * stride * .8f;
            lLeg = s * stride; rLeg = -s * stride;
            lean = .18f * speed;
        }
        armL!.Rotation = Quaternion.CreateFromYawPitchRoll(0, lArm, -spread);
        armR!.Rotation = Quaternion.CreateFromYawPitchRoll(0, rArm, spread);
        legL!.Rotation = Quaternion.CreateFromYawPitchRoll(0, lLeg, -spread * .4f);
        legR!.Rotation = Quaternion.CreateFromYawPitchRoll(0, rLeg, spread * .4f);
        torso!.Rotation = Quaternion.CreateFromYawPitchRoll(0, lean, 0);
        hips.Position = new Vector3(0, .95f + MathF.Abs(MathF.Cos(phase)) * .05f * speed, climbing ? -.15f : 0);
        blade!.Visible = p.Charging || p.Mode == PlayerMode.Attached;
    }

    /// <summary>
    /// Runs AFTER <c>Scene.UpdateAnimations(dt)</c> so analytical Hand &amp; Foot Climbing IK and Head Look-At
    /// are applied on top of the current animated frame rather than overwritten by the animation player!
    /// Returns true if any bone was adjusted and needs a zero-weight skin commit pass.
    /// </summary>
    public bool ApplyPostAnimation(Player p, Vector3 lookTarget, float dt)
    {
        appliedPostAnim = false;
        if (!modelLoaded || hologram || !isVisible || p.Mode == PlayerMode.Dead) return false;

        var climbing = p.Mode == PlayerMode.Attached && !p.IsStanding;
        var hanging = climbing && p.Up.Y < .1f && Vector3.Dot(p.Facing, Vector3.UnitY) > .5f;
        var standBrace = p.Mode == PlayerMode.Attached && p.IsStanding && currentClip == "StandBrace";

        // 1. Hand & Foot Climbing IK (toggleable with NC_NO_HAND_IK=1 for A/B checks)
        if ((climbing || standBrace) && Environment.GetEnvironmentVariable("NC_NO_HAND_IK") != "1")
        {
            var up = Mathx.SafeNormalize(p.Up, Vector3.UnitY);
            var normal = standBrace ? up : -Mathx.SafeNormalize(p.Facing, Vector3.UnitZ);
            var bodyCenter = Root.Position + up * (Player.BodyHeight * .5f);
            var plane = standBrace ? Root.Position : bodyCenter - normal * ClimbWorld.SurfaceOffset;
            var steadyGrip = currentClip is "ClimbIdle" or "ClimbBrace" or "Hang" or "StandBrace";
            var leftOnly = standBrace || currentClip is "ClimbStab" or "ClimbStabRelease";

            for (var i = 0; i < arms.Length; i++)
            {
                if (leftOnly && i == 0) continue; // right arm free to cock & plunge the kris!
                if (arms[i] is not var (upper, lower, hand)) continue;
                var wrist = hand.WorldPosition;
                var gap = Vector3.Dot(wrist - plane, normal);
                var weight = steadyGrip
                    ? Mathx.SmoothStep(.62f, .06f, gap)
                    : Mathx.SmoothStep(.42f, .10f, gap);
                if (weight <= .001f) continue;
                var onWall = wrist - normal * (gap - .065f);
                if (SolveTwoBone(upper, lower, hand, Vector3.Lerp(wrist, onWall, weight), fallbackBend: normal))
                    appliedPostAnim = true;
            }

            if (climbing && !hanging && currentClip != "Mantle")
            {
                for (var i = 0; i < legs.Length; i++)
                {
                    if (legs[i] is not var (upper, lower, foot)) continue;
                    var ankle = foot.WorldPosition;
                    var gap = Vector3.Dot(ankle - plane, normal);
                    var weight = steadyGrip
                        ? Mathx.SmoothStep(.55f, .06f, gap)
                        : Mathx.SmoothStep(.40f, .10f, gap);
                    if (weight <= .001f) continue;
                    var onWall = ankle - normal * (gap - .085f);
                    if (SolveTwoBone(upper, lower, foot, Vector3.Lerp(ankle, onWall, weight), fallbackBend: -normal))
                        appliedPostAnim = true;
                }
            }
        }

        // 2. Subtle Head Look-At toward the towering colossus head or nearest active core
        if (headBone is not null && lookTarget != Vector3.Zero)
        {
            var canLook = currentClip is "Idle" or "Walk" or "Run" or "ClimbIdle" or "ClimbBrace" or "StandBrace";
            var desiredOffset = Quaternion.Identity;
            if (canLook)
            {
                var headPos = headBone.WorldPosition;
                var toTarget = lookTarget - headPos;
                if (toTarget.LengthSquared() > 2.25f)
                {
                    var dirW = Vector3.Normalize(toTarget);
                    var upW = Mathx.SafeNormalize(p.Up, Vector3.UnitY);
                    var fwdW = Mathx.SafeNormalize(p.Facing - upW * Vector3.Dot(p.Facing, upW), Vector3.UnitZ);
                    var rightW = Mathx.SafeNormalize(Vector3.Cross(fwdW, upW), Vector3.UnitX);
                    var localFwd = Vector3.Dot(dirW, fwdW);
                    if (localFwd > .15f)
                    {
                        var yaw = Math.Clamp(MathF.Atan2(Vector3.Dot(dirW, rightW), localFwd), -.62f, .62f);
                        var pitch = Math.Clamp(MathF.Asin(Math.Clamp(Vector3.Dot(dirW, upW), -1f, 1f)), -.35f, .52f);
                        var worldDelta = Quaternion.CreateFromAxisAngle(upW, -yaw) * Quaternion.CreateFromAxisAngle(rightW, pitch);
                        var gh = WorldRotation(headBone);
                        desiredOffset = Quaternion.Normalize(Quaternion.Inverse(gh) * worldDelta * gh);
                    }
                }
            }
            lookOffset = Quaternion.Slerp(lookOffset, desiredOffset, 1 - MathF.Exp(-7f * dt));
            if (MathF.Abs(lookOffset.W) < .99995f)
            {
                headBone.Rotation = Quaternion.Normalize(headBone.Rotation * lookOffset);
                appliedPostAnim = true;
            }
        }

        return appliedPostAnim;
    }

    internal void MuteClips()
    {
        for (var i = 0; i < allPlayers.Length; i++)
        {
            savedWeights[i] = allPlayers[i].Weight;
            allPlayers[i].Weight = 0;
        }
    }

    internal void RestoreClips()
    {
        for (var i = 0; i < allPlayers.Length; i++)
            allPlayers[i].Weight = savedWeights[i];
    }

    private static Quaternion WorldRotation(Node node)
    {
        Matrix4x4.Decompose(node.WorldMatrix, out _, out var rotation, out _);
        return Quaternion.Normalize(rotation);
    }

    private static float AngleBetween(Vector3 a, Vector3 b) =>
        MathF.Acos(Math.Clamp(Vector3.Dot(Mathx.SafeNormalize(a, Vector3.UnitY), Mathx.SafeNormalize(b, Vector3.UnitY)), -1, 1));

    private static bool SolveTwoBone(Node upper, Node lower, Node end, Vector3 target, Vector3 fallbackBend)
    {
        var a = upper.WorldPosition;
        var b = lower.WorldPosition;
        var c = end.WorldPosition;
        var lab = Vector3.Distance(a, b);
        var lcb = Vector3.Distance(b, c);
        if (lab < 1e-4f || lcb < 1e-4f) return false;
        var lat = Math.Clamp(Vector3.Distance(a, target), .02f, lab + lcb - .015f);

        var acAb0 = AngleBetween(c - a, b - a);
        var baBc0 = AngleBetween(a - b, c - b);
        var acAt0 = AngleBetween(c - a, target - a);
        var acAb1 = MathF.Acos(Math.Clamp((lcb * lcb - lab * lab - lat * lat) / (-2 * lab * lat), -1, 1));
        var baBc1 = MathF.Acos(Math.Clamp((lat * lat - lab * lab - lcb * lcb) / (-2 * lab * lcb), -1, 1));

        var bendAxis = Vector3.Cross(c - a, b - a);
        if (bendAxis.LengthSquared() < 1e-7f)
            bendAxis = Vector3.Cross(c - a, fallbackBend);
        if (bendAxis.LengthSquared() < 1e-7f) return false;
        bendAxis = Vector3.Normalize(bendAxis);
        var swingAxis = Vector3.Cross(c - a, target - a);
        var r0 = Quaternion.CreateFromAxisAngle(bendAxis, acAb1 - acAb0);
        var r1 = Quaternion.CreateFromAxisAngle(bendAxis, baBc1 - baBc0);
        var r2 = swingAxis.LengthSquared() > 1e-8f ? Quaternion.CreateFromAxisAngle(Vector3.Normalize(swingAxis), acAt0) : Quaternion.Identity;

        // New world rotations: upper = r2·r0·Gu, lower inherits that plus r1 about the joint.
        var gu = WorldRotation(upper);
        var gl = WorldRotation(lower);
        lower.Rotation = Quaternion.Normalize(lower.Rotation * Quaternion.Inverse(gl) * r1 * gl);
        upper.Rotation = Quaternion.Normalize(upper.Rotation * Quaternion.Inverse(gu) * (r2 * r0) * gu);
        return true;
    }
}

/// <summary>
/// GARUDA: the pentacopter bird drone companion. Uses the 13-bone rigged Rodin model (garuda-drone.glb)
/// with 5 spinning real propellers, 5 behavior clips (Hover/Fly/Scan/Hack/Alert), hub-aligned cyan blur
/// rings, aerodynamic banking, and head look-at toward the colossus.
/// </summary>
internal sealed class DroneVisual
{
    private static readonly (string Bone, float Diameter)[] RotorSpecs =
    [
        ("rotor.FL", .24f), ("rotor.FR", .24f),
        ("rotor.ML", .25f), ("rotor.MR", .25f),
        ("rotor.Rear", .19f)
    ];

    public Node Root { get; }
    private readonly Node[] fallbackRotors = [];
    private readonly Node light;
    private readonly Dictionary<string, AnimationPlayer> clips = new(StringComparer.OrdinalIgnoreCase);
    private readonly AnimationPlayer[] allPlayers = [];
    private readonly float[] savedWeights = [];
    private readonly AnimationMixer mixer = new();
    private readonly Node? headBone;
    private readonly bool modelLoaded;
    private string currentClip = "";
    private Vector3 position;
    private Vector3 velocity;
    private float smoothedYaw;
    private Quaternion headLookOffset = Quaternion.Identity;
    private float rise;
    private float hackTimer;
    private bool initialised;
    private bool isVisible;

    public DroneVisual(Scene scene, string name)
    {
        Root = scene.CreateNode(name: name);
        var path = AssetPaths.Model("garuda-drone");
        var disc = scene.CreateCylinderGeometry(.5f, .5f, .014f, 18);
        var blur = scene.CreateMaterial(MaterialOptions.Basic(new Vector4(.45f, .95f, .96f, .18f)) with
        {
            AlphaMode = AlphaMode.Additive,
            DepthWrite = false,
            EmissiveIntensity = 1.5f
        });

        if (File.Exists(path))
        {
            try
            {
                var before = scene.Animations.Count;
                var import = scene.LoadModel(path, Root);
                import.Root.Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitY, MathF.PI); // model faces -Z
                var useGpuSkin = Environment.GetEnvironmentVariable("NC_CPU_SKIN") != "1";
                var stack = new Stack<Node>();
                stack.Push(import.Root);
                while (stack.Count > 0)
                {
                    var n = stack.Pop();
                    if (n.Material is not null)
                    {
                        n.CastShadow = true;
                        n.ReceiveShadow = false;
                        if (useGpuSkin)
                        {
                            try { n.GpuSkinning = true; }
                            catch (ThreeNetException) { }
                        }
                    }
                    foreach (var c in n.Children) stack.Push(c);
                }

                var count = scene.Animations.Count - before;
                allPlayers = new AnimationPlayer[count];
                savedWeights = new float[count];
                for (var i = 0; i < count; i++)
                {
                    var clip = scene.Animations[before + i];
                    var player = clip.Play(loop: true, weight: 0);
                    clips[clip.Name] = player;
                    allPlayers[i] = player;
                }
                headBone = CharacterVisual.FindNode(import.Root, "head");
                // Attach subtle translucent cyan rotor-blur rings right onto each real Rodin rotor shaft!
                foreach (var (boneName, diameter) in RotorSpecs)
                {
                    if (CharacterVisual.FindNode(import.Root, boneName) is not { } rotor) continue;
                    var ring = scene.AddMesh(disc, blur, rotor);
                    ring.Position = new Vector3(0, .016f, 0);
                    ring.Scale = new Vector3(diameter, 1, diameter);
                    ring.CastShadow = false;
                }
                modelLoaded = true;
                Play("Hover", 0);
            }
            catch (ThreeNetException) { }
        }

        if (!modelLoaded)
        {
            var ball = scene.CreateSphereGeometry(1, 16, 10);
            var cube = scene.CreateBoxGeometry();
            var shell = scene.CreateMaterial(MaterialOptions.Pbr(new Vector4(.92f, .9f, .86f, 1), .1f, .35f));
            var gold = scene.CreateMaterial(MaterialOptions.Pbr(new Vector4(.95f, .72f, .3f, 1), 1, .3f));
            var eye = scene.CreateMaterial(MaterialOptions.Basic(new Vector4(.25f, .9f, .85f, 1)) with { EmissiveIntensity = 4 });
            scene.AddMesh(ball, shell, Root).Scale = new Vector3(.18f, .1f, .24f);
            var wingL = scene.AddMesh(cube, gold, Root);
            wingL.Position = new Vector3(-.26f, .02f, -.02f);
            wingL.Scale = new Vector3(.32f, .02f, .12f);
            wingL.Rotation = Quaternion.CreateFromYawPitchRoll(-.3f, 0, .15f);
            var wingR = scene.AddMesh(cube, gold, Root);
            wingR.Position = new Vector3(.26f, .02f, -.02f);
            wingR.Scale = new Vector3(.32f, .02f, .12f);
            wingR.Rotation = Quaternion.CreateFromYawPitchRoll(.3f, 0, -.15f);
            scene.AddMesh(ball, eye, Root).Position = new Vector3(0, 0, .22f);
            Root.Children[^1].Scale = new Vector3(.05f);

            fallbackRotors = new Node[4];
            for (var i = 0; i < 4; i++)
            {
                fallbackRotors[i] = scene.AddMesh(disc, blur, Root);
                fallbackRotors[i].Position = new Vector3(i % 2 == 0 ? -.3f : .3f, .08f, i < 2 ? .18f : -.18f);
                fallbackRotors[i].Scale = new Vector3(.22f, 1, .22f);
                fallbackRotors[i].CastShadow = false;
            }
        }

        light = scene.AddLight(Light.Point(new Vector3(.3f, .9f, .85f), 4, 6), Root);
        light.Light = null; // Lit only while its hunter is in the hunt.
    }

    /// <summary>Removes the drone's light while its slot is empty (lights cost every pixel).</summary>
    public void Hide()
    {
        isVisible = false;
        Root.Visible = false;
        light.Light = null;
    }

    public Vector3 Position => position;

    public void Scan() => rise = 1.6f;
    public void Hack() => hackTimer = 1.0f;

    private string Pick(string preferred, string fallback) => clips.ContainsKey(preferred) ? preferred : fallback;

    private void Play(string name, float fade)
    {
        if (currentClip == name || !clips.TryGetValue(name, out var next)) return;
        if (clips.TryGetValue(currentClip, out var previous)) mixer.CrossFade(previous, next, fade);
        else { next.Weight = 1; next.Time = 0; }
        currentClip = name;
    }

    public void Update(Player p, Vector3 lookTarget, bool alert, float dt, float time)
    {
        isVisible = p.Mode != PlayerMode.Dead;
        Root.Visible = isVisible;
        rise = MathF.Max(0, rise - dt);
        hackTimer = MathF.Max(0, hackTimer - dt);

        var side = Vector3.Cross(Vector3.UnitY, Mathx.SafeNormalize(Mathx.Flat(p.Facing), Vector3.UnitZ));
        var target = p.BodyCenter
            + Vector3.UnitY * (1.35f + MathF.Sin(time * 1.7f) * .12f + rise * 2.2f + (hackTimer > 0 ? .6f : 0f))
            - side * .95f
            + (p.Mode == PlayerMode.Attached ? -p.Facing * 1.65f : Vector3.Zero);
        if (!initialised) { position = target; smoothedYaw = Mathx.YawOf(Mathx.Flat(p.Facing)); initialised = true; }

        // Critically damped spring: drifts like a hovering bird, never overshoots into walls.
        var k = 9f;
        var accel = (target - position) * k * k - velocity * 2 * k;
        velocity += accel * dt;
        position += velocity * dt;
        Root.Position = position;

        // Smooth heading: lock onto the colossus while scanning/hacking/alert, otherwise track hunter
        float desiredYaw;
        if ((hackTimer > 0 || rise > 0 || alert) && lookTarget != Vector3.Zero && Mathx.Flat(lookTarget - position).LengthSquared() > 1f)
            desiredYaw = Mathx.YawOf(Mathx.Flat(lookTarget - position));
        else
            desiredYaw = Mathx.YawOf(Mathx.Flat(p.Facing));
        smoothedYaw += Mathx.WrapAngle(desiredYaw - smoothedYaw) * (1 - MathF.Exp(-8f * dt));

        // Aerodynamic pitch & roll in the drone's own heading frame!
        var fwd = Mathx.Forward(smoothedYaw);
        var right = Vector3.Cross(Vector3.UnitY, fwd);
        var fwdSpeed = Vector3.Dot(velocity, fwd);
        var rightSpeed = Vector3.Dot(velocity, right);
        var pitch = Math.Clamp(fwdSpeed * .035f, -.32f, .32f);
        var roll = Math.Clamp(-rightSpeed * .045f, -.42f, .42f);
        Root.Rotation = Quaternion.CreateFromYawPitchRoll(smoothedYaw, pitch, roll);

        if (clips.Count > 0)
        {
            var speed = velocity.Length();
            var clip = hackTimer > 0 ? Pick("Hack", "Scan")
                : rise > 0 ? Pick("Scan", "Hover")
                : alert ? Pick("Alert", "Hover")
                : speed > 3.2f ? Pick("Fly", "Hover")
                : "Hover";
            Play(clip, clip is "Hack" or "Alert" ? .12f : .22f);
            mixer.Update(dt);
        }
        else
        {
            foreach (var r in fallbackRotors) r.Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitY, time * 40);
        }

        if (p.Mode == PlayerMode.Dead)
        {
            light.Light = null;
        }
        else
        {
            var alertGlow = alert && hackTimer <= 0 && rise <= 0;
            var col = alertGlow
                ? Vector3.Lerp(new Vector3(.3f, .9f, .85f), new Vector3(1f, .42f, .2f), .5f + .5f * MathF.Sin(time * 12f))
                : new Vector3(.3f, .9f, .85f);
            var intensity = 4 + rise * 28 + (hackTimer > 0 ? 32 : 0) + (alertGlow ? 6 : 0);
            var range = 6 + rise * 10 + (hackTimer > 0 ? 8 : 0);
            light.Light = Light.Point(col, intensity, range);
        }
    }

    /// <summary>Subtle drone head tracking toward the colossus (called after Scene.UpdateAnimations).</summary>
    public bool ApplyPostAnimation(Vector3 lookTarget, float dt)
    {
        if (!modelLoaded || headBone is null || !isVisible || lookTarget == Vector3.Zero) return false;
        var toTarget = lookTarget - headBone.WorldPosition;
        if (toTarget.LengthSquared() < 1f) return false;
        var dirW = Vector3.Normalize(toTarget);
        var fwdW = Mathx.Forward(smoothedYaw);
        var rightW = Vector3.Cross(fwdW, Vector3.UnitY);
        var localFwd = Vector3.Dot(dirW, fwdW);
        var desired = Quaternion.Identity;
        if (localFwd > .1f)
        {
            var yaw = Math.Clamp(MathF.Atan2(Vector3.Dot(dirW, rightW), localFwd), -.45f, .45f);
            var pitch = Math.Clamp(MathF.Asin(Math.Clamp(dirW.Y, -1f, 1f)), -.45f, .45f);
            var worldDelta = Quaternion.CreateFromAxisAngle(Vector3.UnitY, -yaw) * Quaternion.CreateFromAxisAngle(rightW, pitch);
            Matrix4x4.Decompose(headBone.WorldMatrix, out _, out var gh, out _);
            gh = Quaternion.Normalize(gh);
            desired = Quaternion.Normalize(Quaternion.Inverse(gh) * worldDelta * gh);
        }
        headLookOffset = Quaternion.Slerp(headLookOffset, desired, 1 - MathF.Exp(-8f * dt));
        if (MathF.Abs(headLookOffset.W) >= .99995f) return false;
        headBone.Rotation = Quaternion.Normalize(headBone.Rotation * headLookOffset);
        return true;
    }

    internal void MuteClips()
    {
        for (var i = 0; i < allPlayers.Length; i++)
        {
            savedWeights[i] = allPlayers[i].Weight;
            allPlayers[i].Weight = 0;
        }
    }

    internal void RestoreClips()
    {
        for (var i = 0; i < allPlayers.Length; i++)
            allPlayers[i].Weight = savedWeights[i];
    }
}
