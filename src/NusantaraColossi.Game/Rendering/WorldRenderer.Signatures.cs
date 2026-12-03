using System.Numerics;
using NusantaraColossi.Core;
using ThreeNet;
using ThreeNet.Effects;

namespace NusantaraColossi.Game.Rendering;

/// <summary>Signature mechanics (flood, shards, cannons, data bolts), articulated vehicles and the unfolding GARUDA glider.</summary>
public sealed partial class WorldRenderer
{
    private sealed class VehicleVisual
    {
        public required Node Root { get; init; }
        public required Node Body { get; init; }
        public required Node SteerPivot { get; init; }
        public required Node[] Wheels { get; init; }
        public required VehicleKind Kind { get; init; }
        public float WheelAngle;
        public float PrevSpeed;
        public float SmoothedSteer;
        public float SmoothedPitch;
        public float SmoothedRoll;
    }

    private sealed class GliderVisual
    {
        public required Node Root { get; init; }
        public required Node LeftWing { get; init; }
        public required Node RightWing { get; init; }
        public float Deploy;
        public float PrevYaw;
        public float SmoothedBank;
        public bool HasPrevYaw;
    }

    private const int StrikePool = 32;
    private readonly Node[] strikeBodies = new Node[StrikePool];
    private readonly Node[] strikeRings = new Node[StrikePool];
    private Material strikeRingMaterial = null!;
    private Material strikeRingBoltMaterial = null!;
    private readonly List<VehicleVisual> vehicles = [];
    private readonly GliderVisual?[] gliders = new GliderVisual?[Coop.MaxPlayers];
    private Emitter? boltSparks;
    private float floodRestLevel;

    private void BuildSignatures()
    {
        var signature = Encounter.Blueprint.Signature;
        if (signature == Signature.Flood && water is null)
        {
            var size = Encounter.Region.ArenaRadius * 2.4f;
            floodRestLevel = Encounter.WaterLevel;
            water = new WaterSurface(Scene, new Vector3(0, Encounter.WaterLevel, 0), size, Encounter.WaterLevel - 6, Quality == 0 ? 64 : 112, Quality == 0 ? 80 : 128)
            {
                Style = WaterStyle.Ocean with { DeepColor = new(.05f, .16f, .1f), ShallowColor = new(.3f, .5f, .32f), Absorption = .2f, Detail = .04f, Caustics = .4f },
                SunDirection = Encounter.Region.SunDirection
            };
            water.Node.CastShadow = false;
            water.Node.Visible = false;
        }

        if (signature is Signature.GlassShards or Signature.Cannons or Signature.Firewall)
        {
            var bodyMaterial = signature switch
            {
                Signature.GlassShards => Mat("shard", () => MaterialOptions.Pbr(new Vector4(.6f, .85f, .95f, .75f), .1f, .05f) with { AlphaMode = AlphaMode.Blend, Emissive = new Vector3(.3f, .7f, .8f), EmissiveIntensity = 1.2f }),
                Signature.Cannons => Mat("cannonball", () => MaterialOptions.Pbr(new Vector4(.08f, .08f, .09f, 1), .9f, .35f) with { Emissive = new Vector3(1f, .45f, .15f), EmissiveIntensity = .6f }),
                _ => Mat("databolt", () => MaterialOptions.Basic(new Vector4(.35f, 1f, .95f, .9f)) with { AlphaMode = AlphaMode.Additive, DepthWrite = false, EmissiveIntensity = 6 })
            };
            var bodyGeometry = signature == Signature.Cannons ? sphere : box;
            strikeRingMaterial = Scene.CreateMaterial(MaterialOptions.Basic(new Vector4(.88f, .38f, .23f, .7f)) with { AlphaMode = AlphaMode.Additive, DepthWrite = false, EmissiveIntensity = 3 });
            strikeRingBoltMaterial = Scene.CreateMaterial(MaterialOptions.Basic(new Vector4(.3f, .95f, 1f, .7f)) with { AlphaMode = AlphaMode.Additive, DepthWrite = false, EmissiveIntensity = 3 });
            for (var i = 0; i < StrikePool; i++)
            {
                strikeBodies[i] = Mesh(bodyGeometry, bodyMaterial, Vector3.Zero, Vector3.One, name: $"strike-{i}");
                strikeBodies[i].Visible = false;
                strikeBodies[i].CastShadow = signature == Signature.Cannons;
                strikeRings[i] = Mesh(torus, signature == Signature.Firewall ? strikeRingBoltMaterial : strikeRingMaterial, Vector3.Zero, Vector3.One);
                strikeRings[i].Visible = false;
                strikeRings[i].CastShadow = false;
                strikeRings[i].Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitX, MathF.PI / 2);
            }
            if (signature == Signature.Firewall)
            {
                boltSparks = AddEmitter(600, ParticleEffect.GlowMaterial(particleShader, new Vector3(.4f, 1, .95f), new Vector3(.1f, .4f, .5f), 3), e =>
                {
                    e.Shape = EmitterShape.Sphere;
                    e.EmitterRadius = .4f;
                    e.Lifetime = .7f;
                    e.Size = .14f;
                    e.Radial = true;
                    e.Direction = Vector3.UnitY;
                    e.Spread = 1;
                    e.Gravity = new Vector3(0, -6, 0);
                    e.StretchBySpeed = .08f;
                });
            }
        }

        // Vehicles are built on demand: a co-op peer's bike appears once that hunter joins.
        SyncVehicleVisuals();

        // The GARUDA glider: articulated two-wing batik/cyan wing unfolding above Arka's overhead hands.
        var metal = Mat("vehicle-metal", () => MaterialOptions.Pbr(new Vector4(.12f, .13f, .14f, 1), .8f, .35f));
        var wingMaterial = Mat("glider", () => MaterialOptions.Pbr(new Vector4(.85f, .7f, .35f, .92f), .3f, .4f) with { AlphaMode = AlphaMode.Blend, CullMode = CullMode.None, Emissive = new Vector3(.2f, .6f, .6f), EmissiveIntensity = .4f });
        var edgeMaterial = Mat("glider-edge", () => MaterialOptions.Basic(new Vector4(.3f, .95f, .9f, 1)) with { EmissiveIntensity = 3 });
        for (var i = 0; i < gliders.Length && i < hunters.Count; i++)
        {
            var root = hunters[i].Root.CreateChild($"glider-{i}");
            root.Position = new Vector3(0, 2.08f, .06f);
            // Center keel, vertical drop struts & grip bar matching Arka's overhead Glide pose
            Mesh(box, metal, new Vector3(0, 0, 0), new Vector3(.12f, .06f, 1.35f), root);
            Mesh(box, metal, new Vector3(-.34f, -.22f, 0), new Vector3(.035f, .44f, .035f), root);
            Mesh(box, metal, new Vector3(.34f, -.22f, 0), new Vector3(.035f, .44f, .035f), root);
            Mesh(box, metal, new Vector3(0, -.42f, 0), new Vector3(.82f, .04f, .04f), root);

            var leftWing = root.CreateChild("wing-l");
            leftWing.Position = new Vector3(-.05f, 0, 0);
            Mesh(box, wingMaterial, new Vector3(-1.18f, 0, -.04f), new Vector3(2.35f, .045f, 1.28f), leftWing).CastShadow = true;
            Mesh(box, edgeMaterial, new Vector3(-1.18f, 0, .61f), new Vector3(2.38f, .055f, .05f), leftWing);

            var rightWing = root.CreateChild("wing-r");
            rightWing.Position = new Vector3(.05f, 0, 0);
            Mesh(box, wingMaterial, new Vector3(1.18f, 0, -.04f), new Vector3(2.35f, .045f, 1.28f), rightWing).CastShadow = true;
            Mesh(box, edgeMaterial, new Vector3(1.18f, 0, .61f), new Vector3(2.38f, .055f, .05f), rightWing);

            root.Visible = false;
            gliders[i] = new GliderVisual { Root = root, LeftWing = leftWing, RightWing = rightWing };
        }
    }

    private void SyncVehicleVisuals()
    {
        // Articulated trail bikes (steering fork, suspension body, exact rolling wheels) and jet skis.
        var metal = Mat("vehicle-metal", () => MaterialOptions.Pbr(new Vector4(.12f, .13f, .14f, 1), .8f, .35f));
        var rubber = Mat("vehicle-rubber", () => MaterialOptions.Pbr(new Vector4(.03f, .03f, .03f, 1), 0, .9f));
        var paint = Mat("vehicle-paint", () => MaterialOptions.Pbr(new Vector4(.78f, .55f, .2f, 1), .4f, .3f));
        var glow = Mat("vehicle-glow", () => MaterialOptions.Basic(new Vector4(.3f, .95f, .9f, 1)) with { EmissiveIntensity = 3 });
        while (vehicles.Count < Encounter.VehicleCount)
        {
            var i = vehicles.Count;
            var kind = Encounter.Vehicles[i].Kind;
            var root = Scene.CreateNode(name: $"vehicle-{i}");
            var body = root.CreateChild("body");
            Node steerPivot;
            var wheels = Array.Empty<Node>();
            if (kind == VehicleKind.Trail)
            {
                Mesh(box, metal, new Vector3(0, .62f, 0), new Vector3(.22f, .3f, 1.1f), body).CastShadow = true;   // frame
                Mesh(box, paint, new Vector3(0, .9f, .25f), new Vector3(.3f, .22f, .5f), body).CastShadow = true;  // tank
                Mesh(box, rubber, new Vector3(0, .98f, -.3f), new Vector3(.26f, .08f, .6f), body);                  // seat
                // Articulated front steering head: handlebar, twin fork tubes, headlight & front wheel
                steerPivot = body.CreateChild("steer");
                steerPivot.Position = new Vector3(0, .86f, .56f);
                Mesh(box, metal, new Vector3(0, .26f, .02f), new Vector3(.72f, .04f, .04f), steerPivot);            // handlebar
                Mesh(box, metal, new Vector3(-.11f, -.18f, .03f), new Vector3(.04f, .68f, .04f), steerPivot);       // fork L
                Mesh(box, metal, new Vector3(.11f, -.18f, .03f), new Vector3(.04f, .68f, .04f), steerPivot);        // fork R
                Mesh(box, glow, new Vector3(0, .09f, .19f), new Vector3(.12f, .08f, .04f), steerPivot);             // headlight
                var front = Mesh(torus, rubber, new Vector3(0, -.50f, .06f), new Vector3(.36f, .36f, 2.4f), steerPivot);
                var back = Mesh(torus, rubber, new Vector3(0, .36f, -.58f), new Vector3(.36f, .36f, 2.4f), root);
                front.Rotation = back.Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitY, MathF.PI / 2);
                wheels = [front, back];
            }
            else
            {
                Mesh(box, paint, new Vector3(0, .25f, 0), new Vector3(.55f, .32f, 1.4f), body).CastShadow = true;  // hull
                Mesh(box, paint, new Vector3(0, .28f, 1.25f), new Vector3(.38f, .24f, .4f), body).Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitX, -.35f); // nose
                Mesh(box, rubber, new Vector3(0, .6f, -.25f), new Vector3(.3f, .12f, .7f), body);                  // seat
                Mesh(box, glow, new Vector3(0, .5f, 1.38f), new Vector3(.3f, .05f, .03f), body);
                steerPivot = body.CreateChild("steer");
                steerPivot.Position = new Vector3(0, .85f, .5f);
                Mesh(box, metal, new Vector3(0, .1f, 0), new Vector3(.72f, .04f, .04f), steerPivot);               // handlebar
                Mesh(box, metal, new Vector3(0, -.12f, 0), new Vector3(.08f, .42f, .08f), steerPivot);             // steering column
            }
            vehicles.Add(new VehicleVisual { Root = root, Body = body, SteerPivot = steerPivot, Wheels = wheels, Kind = kind });
        }
    }

    private void UpdateSignatures(float dt)
    {
        var e = Encounter;
        if (vehicles.Count < e.VehicleCount) SyncVehicleVisuals();
        if (e.Blueprint.Signature == Signature.Flood && water is not null)
        {
            var flood = e.Flood;
            water.Node.Visible = flood > .01f;
            // The surface mesh is built at the dry level; raise the whole node with the flood.
            water.Node.Position = new Vector3(0, e.WaterLevel - floodRestLevel, 0);
        }

        var strikes = e.Strikes;
        var t = e.SignatureTime;
        for (var i = 0; i < StrikePool && strikeBodies[i] is not null; i++)
        {
            var active = i < strikes.Length && strikes[i].Active;
            strikeBodies[i].Visible = active;
            strikeRings[i].Visible = active;
            if (!active) continue;
            var s = strikes[i];
            var p = s.Progress(t);
            var body = strikeBodies[i];
            body.Position = s.PositionAt(t);
            switch (s.Kind)
            {
                case StrikeKind.Shard:
                    body.Scale = new Vector3(1.6f, .1f, 2.4f);
                    body.Rotation = Quaternion.CreateFromYawPitchRoll(t * 3 + i, t * 2.3f + i * .7f, 0);
                    break;
                case StrikeKind.Cannonball:
                    body.Scale = new Vector3(.55f);
                    break;
                default:
                    // A falling bolt: a thin streak that grows as it nears the target.
                    body.Scale = new Vector3(.12f, 1.5f + p * 4, .12f);
                    body.Rotation = RotationFromTo(Vector3.UnitY, Mathx.SafeNormalize(s.Origin - s.Target, Vector3.UnitY));
                    break;
            }
            // Telegraph: a ring that tightens and brightens on the landing spot.
            var ring = strikeRings[i];
            ring.Position = s.Target + Vector3.UnitY * .25f;
            var radius = s.Radius * (1.6f - .6f * p);
            ring.Scale = new Vector3(radius, radius, radius * 5);
        }
        var pulse = .45f + .4f * MathF.Sin(Time * 16);
        strikeRingMaterial?.Update(o => o with { BaseColor = new Vector4(.88f, .38f, .23f, pulse) });
        strikeRingBoltMaterial?.Update(o => o with { BaseColor = new Vector4(.3f, .95f, 1f, pulse) });

        var smooth = 1 - MathF.Exp(-10f * dt);
        for (var i = 0; i < vehicles.Count; i++)
        {
            ref readonly var v = ref e.Vehicles[i];
            var vis = vehicles[i];
            var steerTarget = v.Rider >= 0 && v.Rider < e.Players.Count
                ? Math.Clamp(Mathx.WrapAngle(e.Players[v.Rider].Yaw - v.Yaw) * 1.8f, -.42f, .42f)
                : 0f;
            var accel = dt > 1e-4f ? (v.Speed - vis.PrevSpeed) / dt : 0f;
            vis.PrevSpeed = v.Speed;
            vis.SmoothedSteer += (steerTarget - vis.SmoothedSteer) * smooth;

            var absSpeed = MathF.Abs(v.Speed);
            if (vis.Kind == VehicleKind.Trail)
            {
                var targetPitch = Math.Clamp(-accel * .014f, -.14f, .16f); // squat under throttle, dive under braking
                var targetRoll = Math.Clamp(vis.SmoothedSteer * (.35f + absSpeed * .045f), -.34f, .34f);
                vis.SmoothedPitch += (targetPitch - vis.SmoothedPitch) * smooth;
                vis.SmoothedRoll += (targetRoll - vis.SmoothedRoll) * smooth;

                vis.Root.Position = v.Position;
                vis.Root.Rotation = Quaternion.CreateFromYawPitchRoll(v.Yaw, 0, vis.SmoothedRoll);
                // Suspension bounce over uneven savanna/terrain when rolling + idle engine hum
                var bounce = absSpeed > .4f
                    ? MathF.Sin(Time * (11f + absSpeed * 1.1f) + i) * MathF.Min(.045f, absSpeed * .004f)
                    : (v.Rider >= 0 ? MathF.Sin(Time * 22f) * .006f : 0f);
                vis.Body.Position = new Vector3(0, bounce, 0);
                vis.Body.Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitX, vis.SmoothedPitch);
                vis.SteerPivot.Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitY, vis.SmoothedSteer);

                vis.WheelAngle -= dt * v.Speed / .36f;
                var wheelRot = Quaternion.CreateFromAxisAngle(Vector3.UnitY, MathF.PI / 2)
                    * Quaternion.CreateFromAxisAngle(Vector3.UnitZ, vis.WheelAngle);
                foreach (var wheel in vis.Wheels) wheel.Rotation = wheelRot;
            }
            else
            {
                var waveBob = MathF.Sin(Time * 2.1f + i * 1.3f) * .07f + MathF.Sin(Time * 3.7f + i) * .025f;
                var wavePitch = MathF.Cos(Time * 1.9f + i) * .04f;
                var waveRoll = MathF.Sin(Time * 1.6f + i * 2.1f) * .055f;
                var targetPitch = -MathF.Min(.24f, absSpeed * .016f) + Math.Clamp(-accel * .01f, -.08f, .1f) + wavePitch;
                var targetRoll = Math.Clamp(vis.SmoothedSteer * (.35f + absSpeed * .04f), -.35f, .35f) + waveRoll;
                vis.SmoothedPitch += (targetPitch - vis.SmoothedPitch) * smooth;
                vis.SmoothedRoll += (targetRoll - vis.SmoothedRoll) * smooth;

                vis.Root.Position = v.Position + Vector3.UnitY * waveBob;
                vis.Root.Rotation = Quaternion.CreateFromYawPitchRoll(v.Yaw, vis.SmoothedPitch, vis.SmoothedRoll);
                vis.SteerPivot.Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitY, vis.SmoothedSteer);
            }
        }

        // Unfolding & aerodynamic banking GARUDA glider
        var gust = e.GustStrength;
        for (var i = 0; i < gliders.Length; i++)
        {
            if (gliders[i] is not { } g) continue;
            var active = i < e.Players.Count && e.Players[i].Gliding;
            var targetDeploy = active ? 1f : 0f;
            g.Deploy += (targetDeploy - g.Deploy) * (1 - MathF.Exp((active ? -11f : -16f) * dt));
            var shown = g.Deploy > .02f;
            g.Root.Visible = shown;
            if (!shown) { g.HasPrevYaw = false; continue; }

            var p = e.Players[i];
            var yawRate = g.HasPrevYaw && dt > 1e-4f ? Mathx.WrapAngle(p.Yaw - g.PrevYaw) / dt : 0f;
            g.PrevYaw = p.Yaw;
            g.HasPrevYaw = true;
            var targetBank = Math.Clamp(-yawRate * .24f, -.38f, .38f);
            g.SmoothedBank += (targetBank - g.SmoothedBank) * (1 - MathF.Exp(-8f * dt));

            var speed = new Vector2(p.Velocity.X, p.Velocity.Z).Length();
            var pitch = Math.Clamp((speed - Glider.CruiseSpeed) * .03f, -.16f, .24f);
            g.Root.Rotation = Quaternion.CreateFromYawPitchRoll(0, pitch, g.SmoothedBank);

            // Smooth spring-unfold + subtle aerodynamic wing flutter amplified by wind gusts
            var span = .12f + .88f * g.Deploy;
            var flutter = MathF.Sin(Time * (12f + gust * 14f) + i) * (.025f + gust * .07f);
            var dihedral = -0.58f * (1f - g.Deploy) + .08f + flutter;
            g.LeftWing.Scale = new Vector3(span, 1, .6f + .4f * g.Deploy);
            g.RightWing.Scale = new Vector3(span, 1, .6f + .4f * g.Deploy);
            g.LeftWing.Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitZ, -dihedral);
            g.RightWing.Rotation = Quaternion.CreateFromAxisAngle(Vector3.UnitZ, dihedral);
        }
    }

    private void OnSignatureEvent(in GameEvent ev)
    {
        switch (ev.Kind)
        {
            case GameEventKind.StrikeImpact:
                var kind = (StrikeKind)(int)ev.Value;
                var wet = !float.IsNaN(Encounter.WaterLevel) && ev.Position.Y <= Encounter.WaterLevel + .1f;
                if (wet)
                {
                    Burst(splash, ev.Position, kind == StrikeKind.Cannonball ? 160 : 60);
                    water?.Splash(ev.Position, kind == StrikeKind.Cannonball ? 2.4f : 1.2f, .3f);
                }
                else
                {
                    dust.Effect.EmitterRadius = Signatures.StrikeRadius(kind) * .5f;
                    Burst(dust, ev.Position + Vector3.UnitY * .3f, Quality == 0 ? 30 : 80);
                }
                if (kind == StrikeKind.DataBolt && boltSparks is not null) Burst(boltSparks, ev.Position, 120);
                else Burst(sparks, ev.Position, kind == StrikeKind.Shard ? 60 : 30);
                break;
            case GameEventKind.Volley when Encounter.Blueprint.Signature == Signature.Cannons:
                Burst(dust, ev.Position + Vector3.UnitY * 5, 40); // gun smoke
                break;
            case GameEventKind.DiveStart or GameEventKind.Surface:
                Burst(splash, ev.Position with { Y = Encounter.Region.WaterLevel }, 260);
                water?.Splash(ev.Position, 6, .5f);
                break;
        }
    }
}
