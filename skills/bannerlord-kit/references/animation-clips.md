# Skeleton and animation clips in the Kit

Everything here cost a crash at least once. The Blender export belongs to the `bannerlord-art` / `bannerlord-creature`
skills; there is no code API for clips.

## Import

- Accepted animation FBX: Geometry=1 + Deformer=1 (ghost mesh `empty_model`) + Pose=1, with the armature carrying its
  REAL name inside the file (`_notused` goes on the skeleton in the mesh file).
- Blender writes the CURRENT POSE as rest: reset the pose before export, or limbs arrive "curled" in the Kit.
- An animation FBX of about 0.06 MB = empty bake.
- Scene at 24 fps: resample to 30 keeping the duration.
- Import as Skeleton Animation > Owner Skeleton > clip. New clips arrive as `new_animation_clip`, `_1`, ... in import
  order. Source1 = 0, Source2 = LAST frame index, Duration = Source2/30, blend-in 0.1 to 0.2.
- The skeleton is binary inside the tpac: pack it in the SAME tpac as the meshes (a skeleton-only tpac crashes). A new
  skeleton import comes without ragdoll joints and collision.

## Importing humanoid animation through the AI

- Animation-only import: `kit_import_opts.ps1 -IdxOff 2,4,7 -IdxOn 0,5` (meshes, skeletons and physics OFF; Z-up and
  skeletal anims ON). Run with `powershell -Command "& '...ps1' -IdxOff 2,4,7 ..."`: with `-File` the list becomes text
  and nothing is switched off. With "Import skeletons" on, the Kit creates a `human_skeleton` IN THE MODULE (it overrides
  the vanilla one): delete it.
- The animation name comes from the FBX AnimStack (in Blender = scene name); a scene called "Scene" becomes animation "scene".
- Without a skeleton in the import, the animation arrives with Owner Skeleton = None: pick `human_skeleton` in the
  selector (the list flickers; check afterwards - one click once picked `human_low_skeleton`) and Save, or the clip
  refuses to save.
- FBX from a bake export (keys 0..N-1): Source1 = 0, Source2 = N-1. The Kit error "ipo[a, b]" states the right range.
- Clip: fill it with `${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-kit/scripts/kit_clip.ps1 -Clip <clip> -Json clip.json`
  (focus handled by `kit_front.ps1`), then verify by reading it back (`-ReadOnly`).
- Duration in the json with at most 3 decimals (3.6333 becomes 0 in the Kit; 3.633 works).
- `kit_import_opts.ps1`: pass the FULL PATH of the FBX; the dialog opens in the last used folder, not in AssetSources.
- **The Kit zeroes the root using FBX FRAME 0.** Frame 0 must be the rest pose (as in vanilla), or the body rises in game
  by as much as the first pose crouches (a boar: 21 cm). Add a rest frame in front of the bake; then in the clip
  Source1 = 1 and Source2 = last frame.
- A combo that advances: flag `displace_position` + Clip usages > Add clip usage > Displacement. Vector = root at the last
  frame minus the idle root (about -0.03, -0.017); +Y forward, +X right (measured on 5 vanilla clips). Without it the body
  snaps back at the end.
- Reimport of an animation with the Kit open: `kit_import_opts.ps1` with the same name > "File already exists" > Update;
  it keeps owner and clips and shows no options.
- Owner Skeleton in batch: select the animation, open the selector (inspector QToolButton), type `human_skeleton`, click
  its row and check the button Name before Save.

## Never

- **Rename a clip in the Kit**: it corrupts the tpac ("Unable to find data ... Optimized animation"). Rename only on disk,
  with the Kit closed, keeping the same size in bytes.
- **Insert or remove flags by bytes in a clip tpac**: Kit and game crash (an allocation request of 117 GB happened). By
  bytes, only the name (same size) and the 3 floats for duration, start and end.

## Flags

- `keep`: death. `restart`: reaction. `cyclic`: loop.
- Quadruped: movement clips need `quad_movement` ("Quadrupedal movement"), or an access violation happens in
  `Agent.PreloadForRendering` (values used: swim 12/0.2/60, idle 0/-0.4/0.4).
- Monster <-> skeleton link: `skeleton_scales.xml` + `<Horse monster skeleton_scale>`. A missing key in
  `monster_usage_set` crashes from 1.4.6 on.

## Reload without closing

The Kit console has `game.reload_animations` (callable through an editor bridge or the console). Not yet tested after
reimporting a clip.
