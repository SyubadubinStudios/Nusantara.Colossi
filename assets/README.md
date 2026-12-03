# Nusantara Colossi — Assets / Aset

Dibuat oleh Ariana Mischa Fadhila dari Syubadubin Studios (Made by Ariana Mischa Fadhila of Syubadubin Studios).

**English** | [Bahasa Indonesia](#bahasa-indonesia)

All art is original to Nusantara Colossi. Full generation prompts are in
[`sources/rodin/prompts.md`](sources/rodin/prompts.md). The Blender pipeline is in
[`sources/blender/`](sources/blender/) and runs headless:
`blender -b --factory-startup -P assets/sources/blender/process_static.py` and `... -P process_arka.py`.

The game loads assets by the exact paths below. If a file is missing, it falls back to procedural geometry.

## Conventions

- glTF 2.0 binary (`.glb`), +Y up, **front faces −Z** for Arka, drone and heads (**+Z** for full-body colossi matching `ColossusRig`), metres.
- Arka and the drone stand on Y = 0, centred on X/Z. Heads are centred on X/Z with the bottom at Y = 0 and are **1.0 m tall**, so the game scales them. Full-body colossi are fitted in world metres to `sources/rodin/rigs.json`.
- Mobile budget: textures are 1024 px and stored as **JPEG** inside the GLB (base color, metallic-roughness and normal maps), with 512 px LOD1s (≤ 0.5 MB) for colossus bodies and fallback heads.
- Full-resolution versions are kept: `sources/blender/*.blend` holds 2048 px textures, and `sources/blender/hires/*.glb` holds 2048 px PNG exports with the same geometry and orientation.

## 2D art — Rodin `GenerateImageWithGptImageFlare`

| File | Size | Quality | Prompt ref. |
|---|---|---|---|
| `art/keyart.png` | 1536×1024 | high | prompts.md › keyart |
| `art/arka.png` | 1024×1536 | medium | › arka |
| `art/icon.png` | 1024×1024 | medium | › icon |
| `art/colossi/gedung-titan.png` | 1536×1024 | medium | › gedung-titan |
| `art/colossi/kerbau-langit.png` | 1536×1024 | medium | › kerbau-langit |
| `art/colossi/dewi-padi.png` | 1536×1024 | medium | › dewi-padi |
| `art/colossi/leviathan.png` | 1536×1024 | medium | › leviathan |
| `art/colossi/orangutan-purba.png` | 1536×1024 | medium | › orangutan-purba |
| `art/colossi/komodo-agung.png` | 1536×1024 | medium | › komodo-agung |
| `art/colossi/penjaga-api-biru.png` | 1536×1024 | medium | › penjaga-api-biru |
| `art/colossi/kapal-majapahit.png` | 1536×1024 | medium | › kapal-majapahit |

(`art/icon.ico` was created by another part of the pipeline, not by this asset pass.)

## 3D models — generated with **Rodin 3D** (`Generate3DFromPrompt`)

Hunyuan 3D was tried first, and **all 10 jobs failed** (`ResourceInsufficient`). Following the user's instruction, every model was regenerated once with Rodin 3D. **None of the shipped models came from Hunyuan.**

Bounds are in glTF space (X, Y, Z), in metres, as measured by re-importing each exported GLB.

| File | Generator | Blender step | Tris (raw → final) | Rig / Clips | Size |
|---|---|---|---|---|---|
| `models/arka.glb` | Rodin 3D | `process_arka.py` + `arka_anim.py` | 34,075 → 34,075 | 25 bones / 25 clips (60 fps) | 2.14 MB |
| `models/garuda-drone.glb` | Rodin 3D | `process_drone.py` | 35,525 → 15,520 | 13 bones (5 spinning rotors) / 5 clips | 0.98 MB |
| `models/bodies/*.glb` (9 guardians) | Rodin 3D | `process_bodies.py` + `colossus_anim.py` | ~36k → ~31k (LOD1 ~8.2k) | Continuous smooth-skinned (12–24 bones) / 7–8 clips | 1.66–1.87 MB (LOD1 0.42–0.50 MB) |
| `models/heads/*.glb` (8 fallback heads) | Rodin 3D | `process_static.py` + `process_lods.py` | ~35k → ~24k (LOD1 ~6k) | 3 bones (`head_root`, `jaw`, `crown`) / 2 clips | 1.08–1.30 MB (LOD1 0.33–0.43 MB) |

What the Blender processing does:

1. Imports the GLB, joins the meshes and applies transforms.
2. Rotates the model 180° about the vertical axis, because Rodin outputs face glTF +Z. The drone first gets a −32° pitch to level it, because Rodin delivered it nose-up.
3. Applies a collapse decimate where the mesh is over budget.
4. Normalises size: Arka is 1.8 m tall, the drone is 0.6 m wide, and heads are 1.0 m tall. It then centres the model.
5. Saves the `.blend`, exports the hi-res GLB, downscales textures to 1024 px and exports the JPEG GLB.
6. Validates each GLB by re-importing it into an empty scene (`common.validate`).

The heads' front orientation was checked in rendered previews. Some heads are relief-like and have flat backs (komodo-agung, leviathan, kapal-majapahit). That is fine for a front-facing reveal shot, but they are not fully sculpted in the round.

### Arka, GARUDA Drone & Colossus rigs and animations

- **Arka (`ArkaRig`, 25 bones):** `hips`, `spine`, `chest`, `neck`, `head`, `clavicle.L/R`, `upper_arm.L/R`, `lower_arm.L/R`, `hand.L/R`, `fingers.L/R`, `upper_leg.L/R`, `lower_leg.L/R`, `foot.L/R`, `toe.L/R`, rigid `kris_sheath`, and `weapon.R`. Fitted to Rodin's natural A-pose anatomy with 2-pass Laplacian weight smoothing and isolated rigid sheath vertices. **25 biomechanical 60 fps clips** authored in `arka_anim.py` covering ground locomotion (`Idle`, `Walk`, `Run`, `Sprint`, `Jump`, `Fall`, `Land`, `Dodge`), directional climbing & mounting (`Climb`, `ClimbDown`, `ClimbLeft`, `ClimbRight`, `ClimbIdle`, `ClimbBrace`, `Hang`, `Mantle`, `StandBrace`), combat (`Stab`, `StabRelease`, `ClimbStab`, `ClimbStabRelease`), and traversal (`Swim`, `Ride`, `Glide`, `Death`).
- **GARUDA Drone (`GarudaDroneRig`, 13 bones):** `body`, `head`, `crest`, `arm.FL/FR/ML/MR/Rear`, and cleanly detached spinning `rotor.FL/FR/ML/MR/Rear` on true motor shaft axes, with **5 clips** (`Hover`, `Fly`, `Scan`, `Hack`, `Alert`).
- **Colossus Bodies (`ColossusRig`, 12–24 bones each):** All 9 original Rodin guardian models are exported as **continuous smooth-skinned meshes** (`part-0..N-1` plus anatomical sub-bones for knees, feet, elbows, hands, chest, jaws, 3-segment eagle wings, billowing sails, flowing skirt panels, and whipping tail tips), with topology-guarded SDF + capsule weighting and 7–8 baked 60 fps clips in `.blend`/`.glb` (near + skinned LOD1). In-game, `WorldRenderer.Colossus.cs` syncs primary `part-<i>` bones 1:1 to deterministic `Colossus.PartWorld[i]` and drives all sub-bones in real time with GPU skinning.

## Voice — Rodin `GenerateVoiceWithElevenLabsV3` (voice "Aria", language `id`)

The ElevenLabs MP3s were converted with ffmpeg to 44.1 kHz, mono, 16-bit PCM WAV.

| File | Line | Duration |
|---|---|---|
| `audio/voice/intro.wav` | Arka, sinyal GARUDA NET mendeteksi kebangkitan Penjaga Nusantara. Kita harus bergerak. | 6.51 s |
| `audio/voice/scan.wav` | Pemindaian selesai. Titik inti terdeteksi. | 3.29 s |
| `audio/voice/grip.wav` | Stamina genggaman menipis! Cari pijakan! | 3.76 s |
| `audio/voice/core.wav` | Inti hancur. Penjaga itu melemah. | 3.21 s |
| `audio/voice/victory.wav` | Penjaga telah tenang. Sejarah Nusantara terbuka kembali. | 4.81 s |
| `audio/voice/enrage.wav` | Hati-hati! Ia mengamuk! | 1.93 s |
| `audio/voice/flood.wav`, `dive.wav`, `breath.wav`, `immune.wav`, `finale.wav` | The five signature/finale lines (Indonesian, text in `Loc.cs`) | 4–5 s |
| `audio/voice/<line>-en.wav` | English recordings of all 11 lines (voice "Aria", language `en`) | 2–6 s |

`GameAudio.SayLine` plays `<line>-<lang>.wav` first and falls back to the Indonesian `<line>.wav`.

(The other files in `audio/`, such as the music, ambience and SFX, come from a different part of the pipeline.)

## Failures and caveats

- **Hunyuan 3D:** all 10 generations failed (`ResourceInsufficient`). They were replaced by Rodin 3D and not retried on Hunyuan.
- **Arka pose:** Rodin returned an A-pose, not the T-pose that was requested. The rig handles it.
- **Blender MCP live connection:** the live session's MCP addon was disconnected during processing, because `read_factory_settings` unloaded it. All processing was therefore done with headless Blender 5.2 using the scripts in `sources/blender/`. Visual checks were done with headless workbench renders instead of `look`. Re-enable the MCP addon in the running Blender to use the live tools again.

### Pipeline scripts (`sources/blender/`)

| Script | Purpose |
|---|---|
| `common.py` | import, join, normalise, decimate, texture downscale, export (with optional skinned LOD) and validate helpers |
| `process_arka.py` + `arka_anim.py` | builds Arka's 25-bone rig, isolated rigid `kris_sheath` weights, and 25 biomechanical 60 fps clips |
| `process_drone.py` | detaches GARUDA's 5 real propellers, builds the 13-bone pentacopter rig, and authors 5 clips |
| `process_bodies.py` + `colossus_anim.py` | builds continuous smooth-skinned armatures (near + skinned LOD1) and 60 fps clips for all 9 Rodin colossi |
| `process_static.py` + `process_lods.py` | rigs and exports the 8 fallback guardian heads (3-bone jaw/crown rig) and 512 px LOD1s |

---

## Bahasa Indonesia

Semua karya seni adalah orisinal untuk Nusantara Colossi. Prompt lengkap ada di
[`sources/rodin/prompts.md`](sources/rodin/prompts.md). Pipeline Blender ada di
[`sources/blender/`](sources/blender/) dan dijalankan tanpa GUI (headless):
`blender -b --factory-startup -P assets/sources/blender/process_static.py` dan `... -P process_arka.py`.

Game memuat aset dari path persis di atas. Jika sebuah file tidak ada, game memakai geometri prosedural sebagai gantinya.

### Konvensi
- glTF 2.0 biner (`.glb`), sumbu +Y ke atas, **bagian depan menghadap −Z**, satuan meter.
- Arka dan drone berdiri di Y = 0, di tengah sumbu X/Z. Kepala colossus di tengah X/Z, alasnya di Y = 0, dan **tingginya 1,0 m**, jadi game yang menskalakannya.
- Anggaran mobile: tekstur 1024 px dalam format **JPEG** di dalam GLB. Setiap GLB game ≤ 1,5 MB.
- Versi resolusi penuh tetap disimpan: `sources/blender/*.blend` (tekstur 2048 px) dan `sources/blender/hires/*.glb` (ekspor PNG 2048 px dengan geometri dan orientasi yang sama).

### Ringkasan aset
- **Seni 2D (GPT Image Flare):** key art, potret Arka, ikon aplikasi, dan 8 gambar establishing shot colossus. Lihat tabel di bagian English untuk ukuran dan kualitasnya.
- **Model 3D (Rodin 3D, bukan Hunyuan):**
  - `arka.glb` (34.075 segitiga, tinggi 1,8 m, **25 tulang** dengan isolasi kaku `kris_sheath` & soket `weapon.R`, **25 klip 60 fps** termasuk memanjat 4 arah, `ClimbBrace`, `Mantle`, `StandBrace`, `ClimbStab`, `Ride`, `Glide`; 2,14 MB).
  - `garuda-drone.glb` (15.520 segitiga, lebar 0,6 m, **13 tulang pentacopter** dengan 5 baling-baling asli berputar bersih + kepala & jambul emas, **5 klip**: `Hover`, `Fly`, `Scan`, `Hack`, `Alert`; 0,98 MB).
  - `models/bodies/*.glb` (**9 penjaga full-body continuous smooth-skinned**, 12–24 tulang dengan sub-tulang lutut/siku/rahang/sayap/layar/rok/ekor, 7–8 klip 60 fps + LOD1 ber-skin; 1,66–1,87 MB, LOD1 0,42–0,50 MB).
  - `models/heads/*.glb` (8 kepala fallback ber-rig 3 tulang `head_root`/`jaw`/`crown` + klip `Idle`/`Roar` dan LOD1; 1,08–1,30 MB).
- **Suara (ElevenLabs v3, suara "Aria", bahasa `id` & `en`):** 11 dialog GARUDA di `audio/voice/`, dalam format WAV 44,1 kHz mono 16-bit.

### Kegagalan dan catatan
- **Hunyuan 3D:** ke-10 generasi gagal (`ResourceInsufficient`). Semuanya diganti dengan Rodin 3D dan tidak dicoba ulang dengan Hunyuan.
- **Pose Arka:** Rodin menghasilkan pose A, bukan pose T seperti yang diminta. Rig sudah menyesuaikannya.
- **Koneksi live Blender MCP:** addon MCP di sesi Blender yang berjalan terputus karena `read_factory_settings`. Semua pemrosesan dilakukan dengan Blender 5.2 headless. Aktifkan kembali addon MCP di Blender agar alat live bisa dipakai lagi.
- Beberapa kepala berbentuk relief dengan bagian belakang datar (komodo-agung, leviathan, kapal-majapahit). Ini cocok untuk tampilan dari depan, tetapi kepala-kepala itu tidak dipahat penuh ke segala sisi.
