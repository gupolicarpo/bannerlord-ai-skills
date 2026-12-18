---
name: bannerlord-art
description: Headless Blender art pipeline for Mount & Blade II Bannerlord mods, following Bannerlord conventions. Use when the user asks to check, weight paint, rig to the human skeleton, generate LODs or export an FBX for armor or clothing, to place raw pieces (helmets, boots, bracers) on the reference body, to simulate cloth, to transfer head and hand morphs (shape keys) to a new race, or says "prepare for the Kit", "export to the game", "armor pipeline", "weight the armor", "fit armor to body", "LODs", "cloth paint", "race morphs". Textures, Substance Painter and materials are covered by bannerlord-texturing; Kit import, the cloth editor and Kit GUI work by bannerlord-kit.
---

# Bannerlord art pipeline (Blender, headless)

Work one step at a time, without information overload.

Scripts live in `${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-art/scripts/`: `bl_art.py` (library), `art_check.py`, `art_armor.py`, `art_textures.py`, `art_place.py`, `art_clothsim.py`, `art_morphs.py`. Details: `scripts/README.md`.
Blender: `$BLENDER_EXE` (default `blender` on PATH), always with `-b --factory-startup`. Output goes to `$BL_WORK_DIR` (scratch folder), never to the game.

Environment names used by this plugin: `BANNERLORD_DIR` (game install root), `BL_MODULE` (your module folder under `Modules`), `BLENDER_EXE`, `BL_WORK_DIR`.

## Safety rules

- Never write into the game's `Modules` folder while the game is running (the DLL is locked) or while the Modding Kit is open (writing assets with the editor open freezes it). Copy FBX/tpac/PNG into `<BANNERLORD_DIR>/Modules/<BL_MODULE>` only with the Kit closed and after the user confirms. `art_armor.py` and `art_place.py` refuse an `--out` inside the game folder.
- Keep all script output in `BL_WORK_DIR` until the user confirms it looks right.
- Never save over the user's source `.blend`. `art_armor.py` verifies this by hash and reports `source_untouched`.
- New ModuleData XML uses only element and attribute names from the game's XSD.
- "It passed here" is not "tested". Only the user, in the Kit and in game, confirms.

## Before running

1. These scripts run headless and read the `.blend` saved on disk. If the user has Blender open, tell them to save after the last edit (check the window title, e.g. `Get-Process blender | Select MainWindowTitle`). Running inside an open Blender session needs a Blender MCP or the Text Editor (see bannerlord-texturing).
2. Output always goes to `<BL_WORK_DIR>/<mesh>/` (or the `--out` you pass).

## Ready-made steps

Check, read-only:

```bash
$BLENDER_EXE -b --factory-startup "<file.blend>" --python ${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-art/scripts/art_check.py -- <mesh> [<mesh> ...]
```

Raw armor to FBX. Applies the transform, binds to `human_skeleton_notused`, fits the mesh to the human body, transfers weights (max 3 bones, sum 1), generates `.lod1` to `.lod5`, exports, reopens the FBX and checks it:

```bash
$BLENDER_EXE -b --factory-startup "<file.blend>" --python ${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-art/scripts/art_armor.py -- --mesh <mesh> --out "<folder>" --gold "<an FBX that already works>" --gold-mesh <mesh in the gold FBX>
```

The fit runs by default and only suits the human body (`body_male_a`; `--skin female` for the female set). For a mesh already fitted by hand pass `--no-fit`. Ask the user which body the garment is for before running: the wrong body swallows the armor.

Raw pieces (helmet, hat, boots, bracers, shoulders) can first be placed on the reference body with `art_place.py` (scale + position search so the piece covers the skin region); it writes ANOTHER `.blend` and a `place_report.json`.

After running, open `fit.png`, `poses.png` and `lods.png` and read `report.json`. Show `fit.png` to the user before talking about importing into the Kit. Four checks:

- `fit`: `inside_pct` close to 1% and clearance close to that of an armor already fitted by hand (roughly 15 to 22 mm on the torso).
- `differences_from_gold`: must be empty.
- `reimport`: position error 0, weight sum 1, at most 3 bones, parent is the skeleton.
- `stretch` and `poses.png`: look at the image. The number alone does not decide (see below).

## What cannot be promised

- **Fit to the body:** it resolves the body poking through the garment, but it is a scale field. Shoulders and collars can end up wide or stiff; proportion and taste remain with the user's eye, and fine retouching is done in their own Blender.
- **Skirts:** skinning does not solve a skirt between the legs. In a wide-stride pose the skirt opens in the middle or folds, like on hand-made armors. `--skirt-smooth 120` lowers the stretch number but in testing looked worse (the leg crosses the skirt and the cloth crumples). Do not use it as a default; hand retouching or cloth remain the way.
- **The Kit is manual only:** importing FBX, tpac, engine materials, clips, ragdoll and the cloth editor (submeshes, cloth material, max distance, collision bodies, Save mesh settings).
- **No script yet:** animation export and a new creature rig. Do not invent those flows: ask the user before writing them.

## Textures (conventions)

Always convert to `_d`, `_n` and `_s`: `art_armor.py` does it by itself, or only the textures with `art_textures.py -- <mesh> <folder> [troop|lord]`.
`_s` of pbr_metallic: R = metallic, G = glossiness (1 - roughness), B = AO. `_n` in DirectX (inverted green).
Armor texture size: troop 1024x1024 (`--tier troop`, default), lord 2048x2048 (`--tier lord`). Ask if unsure.

## Cloth

`--cloth <top> <base>` paints vertex alpha on all meshes: black (pinned) above `top`, white (free) below `base`, gradient in between, z in meters, RGB white. It writes `cloth.png` for checking; in the small `_bl.blend` the `bl_cloth_preview` layer shows the same under Viewport Shading > Attribute. Black must cover whatever sits against the body.

Official docs (`moddocs.bannerlord.com/editor/resource-editors/cloth_simulation/`): alpha = maximum distance from the skinned position, times the max distance multiplier set in the Kit. Garments with several layers, double sides or many polygons need a separate simulation mesh; in that case the alpha of the rendered mesh only says what is mapped. Only the Kit confirms how the cloth behaves.

`--cloth <top> <base> --sim` also writes `clo_<mesh>.fbx`: a 264-vertex grid tube under the skirt, with smoothed weights, the same alpha and an empty material `<mesh>_simmat`. It suits skirt-shaped garments around the body; not capes or cloaks yet. Check `simulation.png`, `simulation_alpha.png`, `simulation_garment.png` and `simulation` in `report.json`. The tube does not show in game: it only drives the rendered mesh.

`art_clothsim.py` runs a rough offline cloth simulation (own PBD solver) of a rigged armor during a walk cycle, measures clipping against the body and writes a report plus images. It approximates the engine's PhysX cloth; only the Kit and the game confirm real behavior. The Kit cloth editor step by step lives in the bannerlord-kit skill.

## Race morphs (head and hands)

Transfers the human shape keys to the head and hands of a new race, so the face sliders and automatic adjustments work. Script: `${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-art/scripts/art_morphs.py`. It runs inside Blender with the `.blend` open (Text Editor > Run Script, Object Mode), or headless with `-b --factory-startup`. It can run again and rebuilds the `Morph_` keys of the same name. For your race, edit the mesh names in `PAIRS`, `BASE_SPACE` and the weight targets (defaults: `myrace_head`, `myrace_hands`, `myrace_body`).

- **Sources:** `head_male_a` (100 keys) goes to the head and `hands_male_a` (25 keys) to the hands. Key names and order stay equal to the human ones: `skins.xml` points each slider by `key_time_point`, which is the frame number.
- **Before transferring,** apply the transform to the vertices and to all keys. The mesh must have the same parent and matrices (identity) as the human meshes. A raw mesh may come scaled and rotated 180 degrees.
- **Base:** Surface Deform on the Basis. A vertex 6-16 mm from the human skin uses the nearest point on it. Farther than 16 mm it uses harmonic extension.
- **Special parts (each is rebuilt once and marked):**
  - Mouth: 4 rings over the human pocket, bound as a hinge, and each lip bound only to the human lip on the same side.
  - Eyes: the eyeball becomes a sphere cap behind the eyelid and rotates like the human eyeball. Skin within 34 mm of the eye is bound only to human skin, never to the eyeball.
  - Non-human ear: follows the human ear as a rigid piece (Umeyama). Without this filter, the face-width morphs drag the temple along.
- **Automatic frames you must redo by hand:** 51 = `hide_ears` (group -1, key_max 1.5). In it the ear lies flat on the head so it does not poke through a helmet. Frames 43 (`lips_forward`) and 38 (`chin_forward`) apply when the mouth is covered. Head frames 60-63 move the gaze (left, right, up, down): they are not blinks.
- **Weights:** the head gets those of `head_male_a`, the hands those of `hands_male_a` and the body those of `body_male_a` + `feet_male_a`. Sum 1 and at most 3 bones per vertex (same as the human). Add the Armature modifier and parent to `human_skeleton_notused` keeping position.
- **Check:** old vertices did not move, key names and order are equal, weights sum to 1. Pose the skeleton to test. Test a helmet with `hide_ears` at 0, 1.0 and 1.5.
- **Feet:** the human skin has separate pieces (body, feet, hands, face). Separate the race's feet, otherwise boots do not replace them.
- **Open issues:** an open mouth can still show facets, and meshes without UV or material need them added. Always test in the Kit and in game.
- Run with `blender -b --factory-startup`. Do not use a BMVert as a dict key (use a bmesh layer). New faces get `smooth = True`.

## Hard-won facts

- A distant render hides a bad fit: always check `inside_pct` by height and the close-up image. One FBX once came out with every technical check green and the armor poked through by the body, because none of them measured fit.
- The game uses the raw mesh and ignores the object's rotation (measured on a static weapon with no skeleton): rotate the vertices and zero the transform before export. For armor, `bind_to_skeleton` already does that. The 180 degrees left in the FBX comes from the skeleton and equals that of working FBX files: do not "fix" it.
- Armor recipe on the human skeleton: `primary X / secondary Y`, `FBX_SCALE_ALL`, forward `-Y`, up `Z`, no leaf bones. Measured against a working armor FBX, error 0. The creature recipe is different (`X / -Y`).
- Nearest-point transfer, unsmoothed, matches 93 to 95% of the weights of hand-weighted armors.
- Bones already carry noise of up to 0.06 degree and 0.2 mm in working files. Keep it: zeroing it makes the FBX diverge from the ones that work.

## Weights for sashes, tips and dangling pieces (approved in the Kit)

- A tip/sash that HANGS from a knot (falls and sways): ALL vertices at pelvis 1.0, no thigh; alpha 0 at the knot (z above the tie point) ramping up to 0.20 at the tip. Stiffness comes from the single bone; the sway comes from alpha; the `legs` collision pushes it. A mixed pelvis/thigh weight makes the tip ALWAYS bend at the same place. Vertices touching the knot keep the knot's weight (otherwise a seam opens).
- A sash WRAPPED around the waist: separate it as its own island (split the border edges, never delete) and remove the leg weight (renormalize into the rest: spine/pelvis). Find it by UV shell, never by texture color (the red goes down onto the hip). Touching the coat/skirt weights around it (the transition) BREAKS the skirt side: do not.
- A small loose piece (tassel, beads) stuck to the skirt with alpha 0 and thigh weight stays STILL IN THE AIR when the sash/skirt sways: delete it (remove duplicates and loose bits) or give it the same weight + alpha as the piece it hangs from.
- "Top/bottom sash" means the layer above/below, not the height: confirm with a colored image of the selection before touching anything. Zero weight is NOT loose: loose = alpha.
- Re-import in an OPEN Kit: copy the FBX over the one in AssetSources and run `resource.pack_folder <folder>` through the Kit's command console (do not close the Kit: reopening can take many minutes). Then check the collision body of BOTH meshes (the re-import may swap `legs` for `legs_little_smaller`).
