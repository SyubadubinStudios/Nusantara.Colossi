using System.Numerics;
using NusantaraColossi.Core;
using ThreeNet;

namespace NusantaraColossi.Game.Rendering;

public sealed partial class WorldRenderer
{
    private enum SubBoneKind : byte
    {
        Knee, Foot, Elbow, Hand, Chest, Jaw,
        WingMid, WingTip, SailMid, SailBot,
        SkirtF, SkirtB, SkirtL, SkirtR, TailTip
    }

    private readonly record struct SubBone(SubBoneKind Kind, int PartIndex, Node Node, Quaternion BindLocalRot, Quaternion BindWorldRot);

    private sealed class SkinnedBody
    {
        public required Node Root { get; init; }
        public required Node?[] PartNodes { get; init; }
        public required Matrix4x4[] BindToRest { get; init; }
        public required Matrix4x4 InvRootParent { get; init; }
        public required SubBone[] SubBones { get; init; }
        public required Matrix4x4[] ScratchWorld { get; init; }
    }

    private Node[] partPivots = [];
    private readonly List<(Material Material, float BaseGlow)> skinMaterials = [];
    private Node[] coreNodes = [];
    private Node[] coreRings = [];
    private Node[] coreHalos = [];
    private Material[] coreMaterials = [];
    private Node[] coreLights = [];
    private float[] coreFlash = [];
    private float[] coreSpin = [];
    private Vector3 glowColor;

    private SkinnedBody? skinnedNear, skinnedFar;
    private readonly bool[] partClimbed = new bool[32];

    private MaterialOptions SkinOptions(SurfaceKind surface, ColossusBlueprint bp)
    {
        var body = bp.BodyColor;
        var glow = bp.GlowColor;
        var seed = bp.Id.Length * 3.7f + (int)surface;
        return surface switch
        {
            SurfaceKind.Fur => StoneOptions(body * new Vector3(1.05f, .95f, .85f), .2f, new Vector3(.26f, .32f, .14f), .55f, seed, fur: true, glow: glow, glowIntensity: .15f),
            SurfaceKind.Moss => StoneOptions(body, .8f, new Vector3(.22f, .34f, .13f), 1.2f, seed, glow: glow, glowIntensity: .25f),
            SurfaceKind.Glass => StoneOptions(body, 1, Vector3.Zero, 0, seed, glass: true, glow: glow, glowIntensity: .7f),
            SurfaceKind.Wood => StoneOptions(body, .3f, new Vector3(.16f, .24f, .14f), .5f, seed, wood: true, glow: glow, glowIntensity: .12f),
            SurfaceKind.Coral => StoneOptions(new Vector3(.62f, .42f, .38f), .5f, new Vector3(.1f, .4f, .35f), .9f, seed, glow: glow, glowIntensity: .45f),
            SurfaceKind.Obsidian => StoneOptions(body * .55f, .6f, Vector3.Zero, 0, seed, glow: glow, glowIntensity: 1.1f) with { Custom2 = new Vector4(0, 0, 0, seed) },
            SurfaceKind.Gold => MaterialOptions.Pbr(new Vector4(1f, .76f, .36f, 1), 1, .3f) with { Shader = colossusShader, Custom0 = new Vector4(1f, .76f, .36f, .8f), Custom3 = new Vector4(glow, .4f) },
            SurfaceKind.Cloth => MaterialOptions.Pbr(new Vector4(.62f, .22f, .16f, 1), 0, .95f) with { CullMode = CullMode.None, Shader = colossusShader, Custom0 = new Vector4(.62f, .22f, .16f, .3f), Custom3 = new Vector4(glow, .35f) },
            SurfaceKind.Metal => StoneOptions(body, .4f, Vector3.Zero, 0, seed, glow: glow, glowIntensity: .5f) with { Metallic = .7f },
            _ => StoneOptions(body, 1, new Vector3(.2f, .3f, .12f), .45f, seed, glow: glow, glowIntensity: .3f)
        };
    }

    private void BuildColossus()
    {
        var bp = Encounter.Blueprint;
        glowColor = bp.GlowColor;
        var materials = new Dictionary<SurfaceKind, Material>();
        partPivots = new Node[bp.Parts.Length];
        var boxNodes = new Node[bp.Parts.Length];
        var detail = Quality switch { 0 => .45f, 1 => .7f, _ => 1f };
        for (var i = 0; i < bp.Parts.Length; i++)
        {
            var part = bp.Parts[i];
            if (!materials.TryGetValue(part.Surface, out var material))
            {
                var options = SkinOptions(part.Surface, bp);
                materials[part.Surface] = material = Scene.CreateMaterial(options);
                skinMaterials.Add((material, options.Custom3.W));
            }
            var pivot = Scene.CreateNode(name: $"{bp.Id}-{part.Id}");
            partPivots[i] = pivot;
            var roundness = part.Surface is SurfaceKind.Cloth ? .1f : MathF.Min(part.Half.X, MathF.Min(part.Half.Y, part.Half.Z)) * .55f;
            var noise = part.Surface switch { SurfaceKind.Glass or SurfaceKind.Cloth or SurfaceKind.Gold => .04f, SurfaceKind.Fur => .45f, SurfaceKind.Coral => .6f, _ => .3f };
            var mesh = Scene.AddMesh(MeshFactory.SculptedBox(Scene, part.Half, roundness, noise, i * 17 + bp.Id.Length, detail, 26), material, pivot);
            mesh.Position = part.Center;
            boxNodes[i] = mesh;
        }

        // Compute rest-pose part world matrices once for exact BindToRest alignment on skinned bodies.
        var restWorld = new Matrix4x4[bp.Parts.Length];
        ColossusRig.Evaluate(bp, new ColossusPose(), restWorld);

        var covered = new bool[bp.Parts.Length];
        var nearPath = AssetPaths.Body(bp.Id);
        var farPath = AssetPaths.BodyLod(bp.Id);

        // Try loading continuous smooth-skinned Rodin armatures first; fall back seamlessly to legacy split meshes.
        if (Quality > 0 || !File.Exists(farPath))
            skinnedNear = AttachSkinnedBody(nearPath, bp, restWorld, covered);
        if (File.Exists(farPath))
            skinnedFar = AttachSkinnedBody(farPath, bp, restWorld, covered);

        if (skinnedNear is not null && skinnedFar is not null)
            SetVisibleRecursive(skinnedFar.Root, false);

        if (skinnedNear is null && skinnedFar is null)
        {
            var bodyNear = Quality > 0 || !File.Exists(farPath) ? AttachBody(nearPath, bodyNearParts) : 0;
            var bodyFar = File.Exists(farPath) ? AttachBody(farPath, bodyFarParts) : 0;
            if (bodyNear > 0 && bodyFar > 0) SetVisible(bodyFarParts, false);
            foreach (var (index, _) in bodyNearParts.Concat(bodyFarParts)) covered[index] = true;
        }

        // NC_SHOW_COLLIDERS=1 keeps the box meshes too, to check where the colliders stick out of the body.
        var showColliders = Environment.GetEnvironmentVariable("NC_SHOW_COLLIDERS") == "1";
        for (var i = 0; i < covered.Length; i++)
            if (covered[i] && !showColliders) boxNodes[i].DetachMesh();

        // Without a body model: the rigged Rodin head sculpture, fitted inside the head's collision box.
        var head = bp.HeadPart;
        if (head >= 0 && !covered[head])
        {
            var headNearPath = AssetPaths.Head(bp.Id);
            var headFarPath = AssetPaths.HeadLod(bp.Id);
            headNear = Quality > 0 || !File.Exists(headFarPath) ? PlaceHead(headNearPath, head, bp) : null;
            headFar = File.Exists(headFarPath) ? PlaceHead(headFarPath, head, bp) : null;
            if (headNear is not null && headFar is not null) headFar.Visible = false;
            if (headNear is not null || headFar is not null)
                boxNodes[head].Scale = new Vector3(.82f);
        }

        // Cores: a glowing glyph-eye on the face, rotating ancient seal ring, halo ring and dynamic light.
        var cores = bp.Cores;
        coreNodes = new Node[cores.Length];
        coreRings = new Node[cores.Length];
        coreHalos = new Node[cores.Length];
        coreMaterials = new Material[cores.Length];
        coreLights = new Node[cores.Length];
        coreFlash = new float[cores.Length];
        coreSpin = new float[cores.Length];
        for (var i = 0; i < cores.Length; i++)
        {
            var core = cores[i];
            var part = bp.Parts[core.Part];
            var local = ColossusRig.FacePoint(part.Half, core.FaceAxis, core.FaceSign, core.Uv);
            var normal = Mathx.Axis(core.FaceAxis, core.FaceSign);
            var anchor = boxNodes[core.Part].CreateChild($"core-{core.Id}");
            anchor.Position = local + normal * .15f;
            anchor.Rotation = RotationFromTo(Vector3.UnitY, normal);
            if (core.Part == head && boxNodes[head].Scale.X < 1) anchor.Scale = new Vector3(1 / boxNodes[head].Scale.X);
            coreMaterials[i] = Scene.CreateMaterial(MaterialOptions.Pbr(new Vector4(glowColor, 1), .2f, .3f) with { Emissive = glowColor, EmissiveIntensity = 2 });
            coreNodes[i] = Mesh(sphere, coreMaterials[i], Vector3.Zero, new Vector3(1.1f, .45f, 1.1f), anchor);
            coreNodes[i].CastShadow = false;
            var ringMat = Mat("core-ring", () => MaterialOptions.Pbr(new Vector4(.15f, .13f, .1f, 1), .8f, .4f));
            coreRings[i] = Mesh(torus, ringMat, new Vector3(0, .05f, 0), new Vector3(1.6f, 1.6f, 1.6f), anchor);
            coreRings[i].Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitX, MathF.PI / 2);
            var haloMat = Scene.CreateMaterial(MaterialOptions.Basic(new Vector4(glowColor, .6f)) with { AlphaMode = AlphaMode.Additive, DepthWrite = false, EmissiveIntensity = 2 });
            coreHalos[i] = Mesh(torus, haloMat, new Vector3(0, .3f, 0), new Vector3(2.4f), anchor);
            coreHalos[i].Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitX, MathF.PI / 2);
            coreHalos[i].CastShadow = false;
            coreLights[i] = Scene.AddLight(Light.Point(glowColor, 0, 16), anchor);
            coreLights[i].Position = new Vector3(0, 1.2f, 0);
        }
        UpdateColossus(0);
    }

    internal static Quaternion RotationFromTo(Vector3 from, Vector3 to)
    {
        var d = Vector3.Dot(from, to);
        if (d > .9999f) return Quaternion.Identity;
        if (d < -.9999f) return Quaternion.CreateFromAxisAngle(MathF.Abs(from.X) < .9f ? Vector3.UnitX : Vector3.UnitZ, MathF.PI);
        var axis = Vector3.Normalize(Vector3.Cross(from, to));
        return Quaternion.CreateFromAxisAngle(axis, MathF.Acos(Math.Clamp(d, -1, 1)));
    }

    /// <summary>Called on a core hit to flash its glow and trigger impact recoil.</summary>
    public void FlashCore(int index)
    {
        if ((uint)index < (uint)coreFlash.Length) coreFlash[index] = 1;
    }

    private Node? headNear, headFar;
    private bool headFarShown, bodyFarShown;
    private readonly List<(int Part, Node Node)> bodyNearParts = [], bodyFarParts = [];

    /// <summary>
    /// Loads a continuous smooth-skinned guardian armature GLB (built by process_bodies.py).
    /// Returns null if the file is missing or is a legacy unskinned split-mesh body.
    /// </summary>
    private SkinnedBody? AttachSkinnedBody(string path, ColossusBlueprint bp, Matrix4x4[] restWorld, bool[] covered)
    {
        if (!File.Exists(path)) return null;
        try
        {
            var import = Scene.LoadModel(path);
            if (import.SkinCount <= 0)
            {
                import.Root.Remove();
                return null;
            }
            var partNodes = new Node?[bp.Parts.Length];
            var subList = new List<SubBone>();
            var useGpuSkin = Environment.GetEnvironmentVariable("NC_CPU_SKIN") != "1";
            var stack = new Stack<Node>();
            stack.Push(import.Root);
            while (stack.Count > 0)
            {
                var node = stack.Pop();
                if (node.Material is not null)
                {
                    node.CastShadow = true;
                    node.ReceiveShadow = true;
                    if (useGpuSkin)
                    {
                        try { node.GpuSkinning = true; }
                        catch (ThreeNetException) { }
                    }
                }
                if (node.Name is { Length: > 0 } name)
                {
                    if (name.StartsWith("part-", StringComparison.Ordinal)
                        && int.TryParse(name.AsSpan(5), out var idx) && (uint)idx < (uint)bp.Parts.Length)
                    {
                        partNodes[idx] = node;
                    }
                    else if (TryParseSubBone(name, bp.Parts.Length, out var kind, out var pIdx))
                    {
                        Matrix4x4.Decompose(node.WorldMatrix, out _, out var bindWorldRot, out _);
                        subList.Add(new SubBone(kind, pIdx, node, node.Rotation, Quaternion.Normalize(bindWorldRot)));
                    }
                }
                foreach (var child in node.Children) stack.Push(child);
            }
            if (partNodes[0] is null)
            {
                import.Root.Remove();
                return null;
            }

            var bindToRest = new Matrix4x4[bp.Parts.Length];
            for (var i = 0; i < bp.Parts.Length; i++)
            {
                if (partNodes[i] is { } bn)
                {
                    Matrix4x4.Invert(restWorld[i], out var invRest);
                    bindToRest[i] = bn.WorldMatrix * invRest;
                }
                else bindToRest[i] = Matrix4x4.Identity;
                covered[i] = true;
            }

            var rootParent = partNodes[0]!.Parent;
            var invRootParent = Matrix4x4.Identity;
            if (rootParent is not null) Matrix4x4.Invert(rootParent.WorldMatrix, out invRootParent);

            return new SkinnedBody
            {
                Root = import.Root,
                PartNodes = partNodes,
                BindToRest = bindToRest,
                InvRootParent = invRootParent,
                SubBones = [.. subList],
                ScratchWorld = new Matrix4x4[bp.Parts.Length],
            };
        }
        catch (ThreeNetException ex)
        {
            AssetWarning = $"{Path.GetFileName(path)}: {ex.Message}";
            return null;
        }
    }

    private static bool TryParseSubBone(string name, int partCount, out SubBoneKind kind, out int partIndex)
    {
        kind = default;
        partIndex = -1;
        if (!name.StartsWith("sub-", StringComparison.Ordinal)) return false;
        var dash = name.LastIndexOf('-');
        if (dash <= 4 || !int.TryParse(name.AsSpan(dash + 1), out partIndex) || (uint)partIndex >= (uint)partCount)
            return false;
        var tag = name.AsSpan(4, dash - 4);
        if (tag.SequenceEqual("knee")) { kind = SubBoneKind.Knee; return true; }
        if (tag.SequenceEqual("foot")) { kind = SubBoneKind.Foot; return true; }
        if (tag.SequenceEqual("elbow")) { kind = SubBoneKind.Elbow; return true; }
        if (tag.SequenceEqual("hand")) { kind = SubBoneKind.Hand; return true; }
        if (tag.SequenceEqual("chest")) { kind = SubBoneKind.Chest; return true; }
        if (tag.SequenceEqual("jaw")) { kind = SubBoneKind.Jaw; return true; }
        if (tag.SequenceEqual("wingmid")) { kind = SubBoneKind.WingMid; return true; }
        if (tag.SequenceEqual("wingtip")) { kind = SubBoneKind.WingTip; return true; }
        if (tag.SequenceEqual("sailmid")) { kind = SubBoneKind.SailMid; return true; }
        if (tag.SequenceEqual("sailbot")) { kind = SubBoneKind.SailBot; return true; }
        if (tag.SequenceEqual("skirtF")) { kind = SubBoneKind.SkirtF; return true; }
        if (tag.SequenceEqual("skirtB")) { kind = SubBoneKind.SkirtB; return true; }
        if (tag.SequenceEqual("skirtL")) { kind = SubBoneKind.SkirtL; return true; }
        if (tag.SequenceEqual("skirtR")) { kind = SubBoneKind.SkirtR; return true; }
        if (tag.SequenceEqual("tailtip")) { kind = SubBoneKind.TailTip; return true; }
        return false;
    }

    /// <summary>
    /// Legacy fallback: loads a rigid split body model and moves each "part-&lt;i&gt;" node under part pivot i.
    /// </summary>
    private int AttachBody(string path, List<(int Part, Node Node)> into)
    {
        if (!File.Exists(path)) return 0;
        try
        {
            var import = Scene.LoadModelCached(path, partPivots[0]);
            var stack = new Stack<Node>();
            stack.Push(import.Root);
            while (stack.Count > 0)
            {
                var node = stack.Pop();
                if (node.Name is { } name && name.StartsWith("part-", StringComparison.Ordinal)
                    && int.TryParse(name.AsSpan(5), out var index) && index >= 0 && index < partPivots.Length)
                {
                    node.Parent = partPivots[index];
                    node.SetTransform(Vector3.Zero, Quaternion.Identity, Vector3.One);
                    node.SetShadowsRecursive(true, true);
                    into.Add((index, node));
                    continue;
                }
                foreach (var child in node.Children) stack.Push(child);
            }
            import.Root.Remove();
            return into.Count;
        }
        catch (ThreeNetException ex)
        {
            AssetWarning = $"{Path.GetFileName(path)}: {ex.Message}";
            return 0;
        }
    }

    private static void SetVisible(List<(int Part, Node Node)> parts, bool visible)
    {
        foreach (var (_, node) in parts) SetVisibleRecursive(node, visible);
    }

    private static void SetVisibleRecursive(Node node, bool visible)
    {
        node.Visible = visible;
        foreach (var child in node.Children) SetVisibleRecursive(child, visible);
    }

    /// <summary>Swaps the full body for its LOD beyond about three guardian heights (15% hysteresis).</summary>
    private void UpdateBodyLod()
    {
        var hasSkinned = skinnedNear is not null && skinnedFar is not null;
        var hasRigid = bodyNearParts.Count > 0 && bodyFarParts.Count > 0;
        if (!hasSkinned && !hasRigid) return;
        var distance = Vector3.Distance(Camera.WorldPosition, partPivots[0].WorldPosition);
        var threshold = MathF.Max(60, Encounter.Blueprint.Height * 3) * (bodyFarShown ? .85f : 1f);
        var far = distance > threshold;
        if (far == bodyFarShown) return;
        bodyFarShown = far;
        if (hasSkinned)
        {
            SetVisibleRecursive(skinnedNear!.Root, !far);
            SetVisibleRecursive(skinnedFar!.Root, far);
        }
        else
        {
            SetVisible(bodyNearParts, !far);
            SetVisible(bodyFarParts, far);
        }
    }

    /// <summary>Loads a rigged head model under the head pivot, scaled and centred inside the head's box.</summary>
    private Node? PlaceHead(string path, int head, ColossusBlueprint bp)
    {
        if (!File.Exists(path)) return null;
        try
        {
            var before = Scene.Animations.Count;
            var import = Scene.LoadModel(path, partPivots[head]);
            var bounds = Scene.GetBounds(import.Root);
            if (bounds.IsEmpty) return null;
            var half = bp.Parts[head].Half;
            var scale = MathF.Min(half.X * 2.3f / MathF.Max(bounds.Size.X, .01f), MathF.Min(half.Y * 2.3f / MathF.Max(bounds.Size.Y, .01f), half.Z * 2.3f / MathF.Max(bounds.Size.Z, .01f)));
            import.Root.Scale = new Vector3(scale);
            import.Root.Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitY, MathF.PI);
            var center = (bounds.Min + bounds.Max) * .5f * scale;
            import.Root.Position = bp.Parts[head].Center - new Vector3(-center.X, center.Y, -center.Z);
            import.Root.SetShadowsRecursive(true, true);
            for (var i = before; i < Scene.Animations.Count; i++)
                if (string.Equals(Scene.Animations[i].Name, "Idle", StringComparison.OrdinalIgnoreCase))
                    Scene.Animations[i].Play(loop: true, weight: 1);
            return import.Root;
        }
        catch (ThreeNetException ex)
        {
            AssetWarning = $"{Path.GetFileName(path)}: {ex.Message}";
            return null;
        }
    }

    private void UpdateHeadLod()
    {
        if (headNear is null || headFar is null) return;
        var bp = Encounter.Colossus.Blueprint;
        var size = bp.Parts[bp.HeadPart].Half.Y * 2;
        var distance = Vector3.Distance(Camera.WorldPosition, partPivots[bp.HeadPart].WorldPosition);
        var threshold = MathF.Max(40, size * 8) * (headFarShown ? .85f : 1f);
        var far = distance > threshold;
        if (far == headFarShown) return;
        headFarShown = far;
        headNear.Visible = !far;
        headFar.Visible = far;
    }

    private void UpdateSkinnedBody(SkinnedBody body, Colossus colossus)
    {
        var bp = colossus.Blueprint;
        var parts = bp.Parts;
        var partWorld = colossus.PartWorld;
        var scratch = body.ScratchWorld;

        // 1. Exact 1:1 sync of every primary bone `part-<i>` to `Colossus.PartWorld[i]`
        for (var i = 0; i < parts.Length; i++)
        {
            var targetW = body.BindToRest[i] * partWorld[i];
            scratch[i] = targetW;
            if (body.PartNodes[i] is not { } node) continue;
            var parent = parts[i].Parent;
            Matrix4x4 local;
            if (parent < 0) local = targetW * body.InvRootParent;
            else
            {
                Matrix4x4.Invert(scratch[parent], out var invParent);
                local = targetW * invParent;
            }
            if (Matrix4x4.Decompose(local, out var scale, out var rot, out var trans))
                node.SetTransform(trans, rot, scale);
        }

        // Track which parts currently have a hunter clinging to them (moderates sub-bone bend on that
        // specific limb so Arka's hands/feet stay firmly flush against the fur/stone while climbing).
        Array.Clear(partClimbed, 0, Math.Min(parts.Length, partClimbed.Length));
        var climb = Encounter.Climb;
        foreach (var pl in Encounter.Players)
            if (pl.Mode == PlayerMode.Attached && climb[pl.Contact.Box].Owner == 0)
            {
                var pIdx = climb[pl.Contact.Box].Index;
                if ((uint)pIdx < (uint)partClimbed.Length) partClimbed[pIdx] = true;
            }

        // 2. Drive every anatomical sub-bone (knees, feet, elbows, hands, jaw, chest, wings, sails, skirt, tail tip)
        ref readonly var pose = ref colossus.Pose;
        var gaitAngle = Mathx.Tau * pose.GaitPhase;
        var walk = MathF.Min(pose.GaitWeight, 1.6f);
        var ap = pose.AttackProgress;
        var stomp = pose.Attack == AttackKind.Stomp ? ColossusRig.Lift(ap) : 0;
        var sweep = pose.Attack == AttackKind.Sweep && ap is > .12f and < .92f ? MathF.Sin((ap - .12f) / .80f * MathF.PI) : 0;
        var sweepSwing = pose.Attack == AttackKind.Sweep ? MathF.Cos(Mathx.SmoothStep(ColossusRig.SweepStart - .12f, ColossusRig.SweepEnd + .12f, ap) * MathF.PI) : 0;
        var roar = pose.Attack == AttackKind.Roar && ap is > .12f and < .88f ? MathF.Sin((ap - .12f) / .76f * MathF.PI) : 0;
        var charge = pose.Attack == AttackKind.Charge ? MathF.Sin(ap * MathF.PI) : 0;
        var breath = MathF.Sin(pose.Time * 1.05f);
        var stompLimb = ColossusRig.StompLimb(bp);
        var gust = Encounter.GustStrength;

        foreach (var sub in body.SubBones)
        {
            var part = parts[sub.PartIndex];
            var phase = gaitAngle + part.GaitPhase * Mathx.Tau;
            var swing = MathF.Sin(phase);
            var passing = MathF.Max(0, -MathF.Cos(phase));
            var isLeft = part.Role is PartRole.ArmLeft or PartRole.LegLeft or PartRole.LegFrontLeft or PartRole.LegBackLeft || part.Id.EndsWith("-l", StringComparison.Ordinal);
            var sgn = isLeft ? -1f : 1f;
            var climbDamp = (uint)sub.PartIndex < (uint)partClimbed.Length && partClimbed[sub.PartIndex] ? .45f : 1f;
            var qGame = Quaternion.Identity;

            switch (sub.Kind)
            {
                case SubBoneKind.Knee:
                {
                    var isHindQuad = part.Role is PartRole.LegBackLeft or PartRole.LegBackRight;
                    var dir = isHindQuad ? -.6f : 1f;
                    var bend = (.52f * passing * walk + .9f * pose.Kneel + .62f * pose.Collapse) * climbDamp;
                    if (part.Role == stompLimb) bend += stomp * .88f * climbDamp;
                    qGame = Quaternion.CreateFromAxisAngle(Vector3.UnitX, dir * MathF.Max(.04f, bend));
                    break;
                }
                case SubBoneKind.Foot:
                {
                    var isHindQuad = part.Role is PartRole.LegBackLeft or PartRole.LegBackRight;
                    var dir = isHindQuad ? -.6f : 1f;
                    var bend = (.52f * passing * walk + .9f * pose.Kneel + .62f * pose.Collapse) * climbDamp;
                    if (part.Role == stompLimb) bend += stomp * .88f * climbDamp;
                    qGame = Quaternion.CreateFromAxisAngle(Vector3.UnitX, -dir * bend * .48f - .24f * passing * walk * climbDamp);
                    break;
                }
                case SubBoneKind.Elbow:
                {
                    var bend = (.18f + .3f * MathF.Max(0, -swing) * walk + .06f * breath + roar * .55f + pose.Kneel * .32f + pose.Collapse * .48f) * climbDamp;
                    if (part.Role == stompLimb) bend += stomp * .68f * climbDamp;
                    if (part.Role == PartRole.ArmRight && sweep > 0) bend += sweep * .42f;
                    qGame = Quaternion.CreateFromAxisAngle(Vector3.UnitX, -bend);
                    break;
                }
                case SubBoneKind.Hand:
                {
                    var curl = (-.12f - .22f * roar - .12f * stomp) * climbDamp;
                    var twist = sgn * (.1f * sweep + .05f * breath);
                    qGame = Quaternion.CreateFromYawPitchRoll(0, curl, twist);
                    break;
                }
                case SubBoneKind.Chest:
                {
                    qGame = Quaternion.CreateFromYawPitchRoll(-MathF.Sin(gaitAngle) * .05f * walk, -.04f * breath - roar * .14f, 0);
                    break;
                }
                case SubBoneKind.Jaw:
                {
                    var open = .035f * (.5f + .5f * breath) + .36f * roar + .16f * stomp + .12f * charge + .04f * roar * MathF.Abs(MathF.Sin(pose.Time * 34f));
                    qGame = Quaternion.CreateFromAxisAngle(Vector3.UnitX, open);
                    break;
                }
                case SubBoneKind.WingMid:
                {
                    var lag = MathF.Sin(pose.Time * 1.15f + gaitAngle * .5f - .55f) * (.12f + .16f * walk);
                    var rollW = sgn * (lag + roar * .24f - pose.Collapse * .32f) * climbDamp;
                    qGame = Quaternion.CreateFromYawPitchRoll(0, .06f * breath, rollW);
                    break;
                }
                case SubBoneKind.WingTip:
                {
                    var lag = MathF.Sin(pose.Time * 1.15f + gaitAngle * .5f - 1.1f) * (.18f + .24f * walk);
                    var rollW = sgn * (lag + roar * .32f - pose.Collapse * .38f) * climbDamp;
                    qGame = Quaternion.CreateFromYawPitchRoll(sgn * .1f * MathF.Sin(pose.Time * 1.15f), 0, rollW);
                    break;
                }
                case SubBoneKind.SailMid:
                {
                    var wind = .16f + gust * .28f + .1f * MathF.Sin(pose.Time * 1.9f + sub.PartIndex) + pose.Shake * .18f * MathF.Sin(pose.Time * 12f);
                    qGame = Quaternion.CreateFromYawPitchRoll(.08f * MathF.Sin(pose.Time * .9f + sub.PartIndex), wind, 0);
                    break;
                }
                case SubBoneKind.SailBot:
                {
                    var snap = .18f + gust * .34f + .14f * MathF.Sin(pose.Time * 2.4f + sub.PartIndex - .8f) + pose.Shake * .22f * MathF.Sin(pose.Time * 15f);
                    qGame = Quaternion.CreateFromYawPitchRoll(0, snap, .06f * MathF.Cos(pose.Time * 2.1f + sub.PartIndex));
                    break;
                }
                case SubBoneKind.SkirtF:
                {
                    var sw = MathF.Sin(gaitAngle) * .16f * walk + .06f * MathF.Sin(pose.Time * 1.3f) + Encounter.Flood * .12f;
                    qGame = Quaternion.CreateFromAxisAngle(Vector3.UnitX, -.06f + sw + pose.Kneel * .22f);
                    break;
                }
                case SubBoneKind.SkirtB:
                {
                    var sw = MathF.Sin(gaitAngle) * .16f * walk + .06f * MathF.Sin(pose.Time * 1.3f + .5f) + Encounter.Flood * .12f;
                    qGame = Quaternion.CreateFromAxisAngle(Vector3.UnitX, .06f - sw - pose.Kneel * .18f);
                    break;
                }
                case SubBoneKind.SkirtL:
                {
                    var sw = MathF.Cos(gaitAngle) * .14f * walk + .05f * MathF.Cos(pose.Time * 1.2f) + pose.Shake * .14f * MathF.Sin(pose.Time * 11f);
                    qGame = Quaternion.CreateFromAxisAngle(Vector3.UnitZ, -.05f - sw);
                    break;
                }
                case SubBoneKind.SkirtR:
                {
                    var sw = MathF.Cos(gaitAngle) * .14f * walk + .05f * MathF.Cos(pose.Time * 1.2f) + pose.Shake * .14f * MathF.Sin(pose.Time * 11f);
                    qGame = Quaternion.CreateFromAxisAngle(Vector3.UnitZ, .05f + sw);
                    break;
                }
                case SubBoneKind.TailTip:
                {
                    var whip = .32f * MathF.Sin(pose.Time * 1.6f - .9f) + sweep * sweepSwing * .6f + pose.Shake * .48f * MathF.Sin(pose.Time * 13f);
                    qGame = Quaternion.CreateFromYawPitchRoll(whip, .08f * breath, 0);
                    break;
                }
            }

            // Convert rest-world anatomical delta into the sub-bone's local frame (preserves parent chain orientation!).
            var localDelta = Quaternion.Inverse(sub.BindWorldRot) * qGame * sub.BindWorldRot;
            sub.Node.Rotation = Quaternion.Normalize(sub.BindLocalRot * localDelta);
        }
    }

    private void UpdateColossus(float dt)
    {
        UpdateHeadLod();
        UpdateBodyLod();
        var colossus = Encounter.Colossus;
        var world = colossus.PartWorld;
        for (var i = 0; i < partPivots.Length; i++)
        {
            if (Matrix4x4.Decompose(world[i], out var scale, out var rotation, out var translation))
                partPivots[i].SetTransform(translation, rotation, scale);
        }

        var activeSkinned = bodyFarShown ? (skinnedFar ?? skinnedNear) : (skinnedNear ?? skinnedFar);
        if (activeSkinned is not null) UpdateSkinnedBody(activeSkinned, colossus);

        var pulse = colossus.CorePulse(colossus.Pose.Time);
        var rage = colossus.Rage;
        var dying = colossus.Pose.Collapse;
        var seam = (.55f + pulse * .9f) * (1 + rage * .5f) * (1 - dying);
        foreach (var (material, glow) in skinMaterials)
        {
            if (glow <= 0) continue;
            var w = glow * seam;
            material.Update(o => o with { Custom3 = o.Custom3 with { W = w } });
        }
        var legend = Encounter.Options.Legend;
        for (var i = 0; i < coreNodes.Length; i++)
        {
            var state = colossus.Cores[i];
            coreFlash[i] = MathF.Max(0, coreFlash[i] - dt * 2.5f);
            var open = state.SealOpen > 0;
            float intensity;
            Vector3 color;
            if (state.Destroyed) { intensity = .05f; color = new Vector3(.15f, .12f, .1f); }
            else if (open) { intensity = 2.2f + pulse * 9 + coreFlash[i] * 20; color = glowColor; }
            else { intensity = legend ? .25f : .6f + pulse * .6f; color = Vector3.Lerp(glowColor, new Vector3(.45f, .45f, .5f), .6f); }
            coreMaterials[i].Update(o => o with { Emissive = color, EmissiveIntensity = intensity });

            // Core crystal heartbeat breathing + stab-impact squash recoil!
            var coreBeat = state.Destroyed ? .75f : 1f + pulse * .16f + coreFlash[i] * .35f;
            var coreHeight = state.Destroyed ? .2f : .45f * (1f + pulse * .25f - coreFlash[i] * .28f);
            coreNodes[i].Scale = new Vector3(1.1f * coreBeat, MathF.Max(.15f, coreHeight), 1.1f * coreBeat);

            // Rotating ancient seal ring (slow mystical spin when sealed, energized spin when open!)
            coreSpin[i] += dt * (state.Destroyed ? 0f : open ? (1.8f + coreFlash[i] * 6f) : .35f);
            coreRings[i].Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitY, coreSpin[i]) * Quaternion.CreateFromAxisAngle(Vector3.UnitX, MathF.PI / 2);

            coreHalos[i].Visible = !state.Destroyed && open;
            var haloScale = 2.2f + pulse * .8f + coreFlash[i] * 2;
            coreHalos[i].Scale = new Vector3(haloScale);
            coreHalos[i].Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitY, -coreSpin[i] * .7f) * Quaternion.CreateFromAxisAngle(Vector3.UnitX, MathF.PI / 2);

            coreLights[i].Light = !state.Destroyed && (open || coreFlash[i] > 0)
                ? Light.Point(color, 30 + pulse * 120 + coreFlash[i] * 300, 18)
                : null;
        }
    }
}
