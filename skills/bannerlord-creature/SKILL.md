---
name: bannerlord-creature
description: New creature/monster for a Bannerlord mod - own skeleton, physics shapes/collision capsules, animations, Monster XML, action_set, mount or monster agent, or an animated scene entity (octopus, fish, snake, dragon, troll, big cat). Use when the user talks about a new monster, new skeleton, creature rig, physics shape, bone capsule, ragdoll, body_capsule, Monster XML, creature action_set, hunting monsters, or bringing a monster into the game, even without naming the steps. Armor geometry: bannerlord-art. Kit clicking, import, clips and cloth: bannerlord-kit.
---

# New creature (skeleton + physics + XML)

Safety rules: never write into the game's Modules folder while the game is running (DLL locked) or while the Modding
Kit is open (writing assets with the editor open freezes it); work on a COPY of the user's `.blend`; keep script output
in `BL_WORK_DIR` until the user confirms; new ModuleData XML uses only names/attributes from the game XSD
(`bannerlord-query`: `check_xml_names.py`, `check_xml_attrs.py`).

Before starting, decide the TYPE, because it changes everything:

| Type | Example | Needs |
|---|---|---|
| Mount with a horse skeleton | big cat, bear, deer | only an Item `Type="Horse"` + (optional) a `Monster` with `action_set="as_horse"` and `skeleton_scale`. No new skeleton. |
| Agent with its own skeleton | snake, dragon | new skeleton in the Kit + clips + `action_set` + `Monster` + `monster_usage_set` + Item/NPC. |
| Big humanoid | cave troll | human skeleton (`troll_skeleton`), `monster_usage="human"`, skins. |
| Scene entity (no Agent) | octopus, fish | skeleton + clips in the Kit; the rest is code (`CreateSimpleSkeleton`), no Monster XML. |

## 1. Blender (headless script, always on a COPY of the .blend)
`"$BLENDER_EXE" -b --factory-startup <copy.blend> --python <script> -- <args>`
- At most 63 bones (limit 64). Rename bones to their final name (the Kit strips numeric suffixes).
- Bought rig with more bones (e.g. a Biped with 187 -> 61): measure the cost of merging each bone into its parent
  across ALL animations (vertex deviation) and merge the cheapest; then decide by hand by what shows on screen (beak
  and tail stay, claw fingers go).
- BONE DIRECTION: in the dragon/horse skeletons each bone's Y axis points to the child and X to the side. Rigs from
  3ds Max/Biped point along X (Y at 90 degrees from the child). Check this at rest (not only the mesh: the mesh can
  match perfectly with wrong axes) and fix by rotating the rest: R' = R @ C and pose' = pose @ C on every frame
  (skinning does not change). Verify that 0 bones are off from their child direction.
- ZERO the pose and remove the active action before export: the FBX writes the current pose as rest (otherwise limbs
  come twisted in the Kit).
- Apply transform/scale (scale 1 on the node), at most 4 weights per vertex, LODs `.lod1..`, animations at 30 fps
  keeping the duration.

## 2. FBX export
- Skeleton + mesh: armature with the real name `<x>_skeleton`, ARMATURE+MESH, Apply Scalings "All Local", no leaf
  bones, deform bones only, no bake_anim. Axes DEPEND ON THE PATH (see section 4):
  - Path A (skeleton derived from the vanilla human/horse), per the babylettuce tutorial:
    Forward Y, Up Z, Primary X, Secondary -Y, Add Leaf Bones OFF, "Only Deform Bones" OFF.
  - Path B (own skeleton), per the guide https://docs.bannerlordmodding.lt/guides/custom_creature_skeleton/ :
    Forward -Y, Up Z, Primary Y, Secondary X, Add Leaf Bones OFF, bake_anim OFF; the guide warns that Primary X
    DOUBLED the creature. Check bone TAILS, not only heads. Import game FBX into Blender with the LEGACY FBX importer
    (manual orientation, Y forward, Z up, same bone axes). Check the clavicle roll (~-178 on one side and the opposite
    on the other) before exporting. If an export comes out crooked, check the zeroed pose before touching the axes.
- Animation: 1 FBX per action. Most accepted format: a dummy mesh `empty_model` + an armature with the real name; one
  snake needed `<x>_skeleton_notused`. Sources disagree: check in the Kit which one is accepted.
- An animation FBX of ~0.06 MB = an empty bake.
- Output to an `export/` folder next to the .blend (or `BL_WORK_DIR`); then copy to
  `<BANNERLORD_DIR>/Modules/<BL_MODULE>/AssetSources/monsters/<x>/` with the Kit CLOSED.

## 3. Kit (GUI; details and automation in the bannerlord-kit skill)
- Import the skeleton TOGETHER with the mesh in the same tpac (a skeleton-only tpac crashes). FBX Import Settings: m,
  Convert to Z-up ON.
- REQUIRED for a skeleton derived from vanilla (mount, human): after import, compare the AXES of every bone with the
  vanilla in the tpac (a rotation diff of 0,0 on all), not only the positions. A winged horse once had right
  positions and axes rotated 180: the standing animation looked right, but the engine corrects mounts on those axes
  and the body spun like a top when galloping. Proven fix: re-orient the rest in Blender (mapping found by search),
  pose_new = pose_old @ C, re-export and re-import.
- "Update" of an FBX already in AssetSources: import from ANOTHER folder (the Kit copies over the destination; a file
  over itself = nothing happens, no error).
- An animation imported into the Kit can come out with quaternions flipping sign between frames (q -> -q): fix the
  sign continuity in the source and verify there are 0 frames with `dot<0`.
- Clips: `bannerlord-kit/references/animation-clips.md` (Source2 = index of the last frame, never rename in the Kit,
  `quad_movement` mandatory in a quadruped gait).

## 4. Physics shapes / bone capsules
- The FBX does NOT carry collision bodies or ragdoll joints: a new import comes with Usage/Type "other", empty
  bodies, zero joints. Without that data the game gets a null pointer (the engine looks for data that is not on the bones).

### Path A: skeleton DERIVED from a vanilla one (same hierarchy/bone names: human, horse)
Source: the tutorial "Bannerlord Modding - FULL Skeleton/Race Tutorial" (babylettuce). Untested by us.
1. In the Kit, open the new skeleton (double click) and change the skeleton type to the vanilla one (e.g. `human`).
   Save. Editor bug: the close X does not respond with the panel focused; click outside first.
2. Close the Kit. Copy the skeleton's `*_geo.tpac` (under `<module>/Assets/...`) to a work folder that has ONLY it plus
   the vanilla tpac (e.g. the `human_skeleton` tpac).
3. Open that folder in "TpacTool Skeletons" (an older TpacTool build with a Skeletons tab; newer 0.42 builds do NOT
   have it). It crashes if you open the whole Modules folder: use only the work folder.
4. Skeletons > vanilla skeleton > Copy; reload; new skeleton > Paste; save. This copies collision capsules, ragdoll
   capsules, bone types (body part) and IK joints.
5. Put the saved tpac back in the same place under `Assets/`, Kit closed.
Rules from the same tutorial: rename the armature (e.g. `dwarf_skeleton`; two `human_skeleton` break the Kit); do not
change roll or mirror bones (move/scale is fine); the mesh material needs Vertex layout = Skinning; a race head needs
~30 shape keys (empty ones are fine), otherwise a silent crash; Monster id = race id; its own action_set for its own
animation.

### Path B: OWN skeleton (snake, dragon, fish)
Finding: the Kit has NO managed API or console command to create bone bodies (read only: `Skeleton.GetBoneBody`);
editing lives in the native Qt editor (Skeleton Editor > "Edit collision bodies", "Body Editor"). Automatic route:
a GENERATOR that writes into the tpac using `TpacTool.Lib.dll` (MIT, szszss/TpacTool; build 0.42 already has
`SkeletonUserData` read and write, only the GUI is missing).
Skeleton user data layout (SkeletonUserData.ReadData/WriteData, same order):
- Header: BoundingBoxPadding f32; BBoxMin/Max (vec4, 4th discarded); Usage string ("other"|"human"|"horse");
  UnknownString; UnknownGuid; bodyCount i32.
- Body: BoneName; EnableBlend bool; Type; BodyType; Mass f32; RagdollPos1/2 vec4; RagdollRadius f32;
  CollisionPos1/2 vec4; CollisionRadius f32; CollisionMaxRadius f32.
- Then: UnknownInt i32; constraintCount i32. Constraint: u32 version; type "hinge"|"d6"|"ik"; Name; Bone1; Bone2;
  rotation quaternion; Position vec4; d6 = 6 lock strings + 5 limit floats; ik = u32 + 4 floats; hinge = 2 floats.
- Valid bone types: `Modules/Native/ModuleData/bone_body_types.xml`.
Rules from the TAOM mod (haterade22/TAOM, docs/reviews/lessons/animation-skeleton.md): a skeleton with Usage "other"
and 0 constraints CRASHES; it worked with Usage "horse", 1 body per bone and N-1 D6 parent-child constraints. Default
capsules come out bad: fit each capsule to the vertices its bone moves (skin coverage 48% -> 98% on an elephant).
Before editing any tpac: round-trip (read and rewrite without changes) and compare BYTE BY BYTE; the upstream write
path has reported bugs, and a header with a zeroed TOC size makes the engine fail.
Not verified yet: coordinate space of p1/p2 (bone-local vs entity), meaning of Type/EnableBlend/Mass, whether the Kit
must re-cook the `.rdc` afterwards. Resolve by reading the bodies of hand-made skeletons and of the vanilla horse with
the same generator in "dump" mode.
READY-MADE TOOLS: repo https://github.com/haterade22/TAOM, branch `bannerlord-1.5.x`, folder `tools/`, MIT license
(keep the copyright notice when copying). Pure Python (lz4, numpy, xxhash, scipy), no TpacTool. Run with `python -P`.
- `tpac_skeleton_dump.py <tpac> <skel>`: reads bones, bodies and joints. ALWAYS start with it. `tpac_skeleton_scan.py`
  confirms the Skeleton item is in the tpac.
- `tpac_skeleton_transplant.py <tpac> <skel> [--dry-run] [--out] [--usage horse]`: GENERATES from scratch Usage horse,
  1 body per bone and N-1 D6 parent-child joints. Bone-name classification is calibrated for a spider
  (`classify_bone`): adapt it to your names. Joint limits are guesses.
- `skeleton_hit_capsules.py show|fit|patch [--apply]`: FITS the hit capsules to the skin (coverage ~98%). Input:
  `blender -b -P tools/blender/export_skin_for_capsules.py -- skin.json creature.fbx`. Does not touch ragdoll/joints.
- `tpac_skeleton_copy_physics.py`: copies physics from a donor (human) with the same bone names, converting rest pose.
- `tpac_skeleton_swap.py` / `tpac_skeleton_inject.py`: replace/inject the Skeleton item keeping the GUID (after a
  reimport wiped the physics).
- Order for an own skeleton: dump -> transplant (dry-run, then apply) -> export_skin + hit_capsules fit/patch -> dump
  again -> open the module in the Kit and SAVE (it cooks `RuntimeDataCache/<GUID>.rdc`; without it the edited tpac is
  invisible in game, with no log) -> test in game.
- TAOM pitfalls: only 1.5.x has the TOC size fix (header bytes 28..35; 0 = assert rglBuffer); game/TpacTool paths are
  hard-coded in `_gamedir.py`: parametrize them; never copy physics verbatim between rigs with different axes; every
  `--apply` with the game and Kit closed, `.bak-*` backup, dry-run first.
Reference guide: https://docs.bannerlordmodding.lt/guides/custom_creatures/ (skeleton, xml, animation, battle,
troubleshooting). Its facts: a healthy skeleton has ~1 constraint per bone (human_skeleton: 34 = 15 d6 + 19 ik); the
Kit's default hit capsule is a rod of radius ~1/9 of the length (bad); Type horse/human is changed in the Kit, field
Type; the guide only teaches joints BY HAND (~12 fields per joint). TAOM read tools:
`tools/dump_engine_skeleton.ps1` (vanilla skeleton -> JSON, from `Native/AssetPackages/skeletons.tpac`) and
`tools/read_anim_keyframes_tpac.ps1`, both through TpacTool.Lib.
Manual alternative (until a generator exists):
- Per-bone capsules are placed BY HAND in the Kit editor, inside the skeleton asset (binary in the tpac; no XML).
- RE-IMPORTING THE MODEL WIPES THE CAPSULES. When done, re-import only animations.
- Read check by code: `Skeleton.GetBoneBody(bone, ref CapsuleData)`.
- Not documented: the exact skeleton-editor menu, how to create ragdoll joints, and whether capsules can be generated
  by script or an editor bridge. Before promising automation, investigate (Kit open, decompiled editor) and RECORD
  what you find.
- For a scene entity, physics can be in code: `bo_sphere_collider` spheres, `Moveable`, flags before `AddPhysics`,
  inside `Scene.PhysicsAndRayCastLock`. An agent walks through a static body; only a stopped dynamic body blocks.

## 5. XML (a ModuleData folder of your module)
- `action_sets.xml(.xslt)`: `<action_set id="as_x" skeleton="x_skeleton" movement_system="quadrupedal|bipedal">`.
- `monsters.xml`: `<Monster id action_set monster_usage family_type ...ragdoll_bone_to_check_for_corpses_N, head_look_direction_bone, neck_root_bone, pelvis_bone>` + `<Capsules><body_capsule radius pos1 pos2/></Capsules>` + `<Flags/>`. The body_capsule is the agent's rigid capsule (projectiles, pushing), not the per-bone physics.
- `skeleton_scales.xml`, `monster_usage_sets.xml` (1.4.6+: a missing key = crash), `collision_infos.xml`
  (`sound_and_collision_info_class` must exist; without its own class use "horse"), `physics_materials.xml`,
  registration in `SubModule.xml` (`<XmlName id="Monsters" ...>`), `project.mbproj` only with `soln_*` ids.
- Item: `<Horse monster="Monster.x" skeleton_scale="x" is_mountable="...">`. A mount's harness `family_type` = the Monster's `family_type`.
- Check with `${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-query/scripts/check_xml_names.py <module folder>` and
  `check_xml_attrs.py <xml> Monsters.xsd`, and an isolated build.

- From the LT guide: `as_X_map` is mandatory (campaign map); an action_set without `base_set` loses new actions
  (crash in water); `jump_start_action` must be `actt_dash` (`actt_jump` crashes); never `CanAttack` on a Mountable;
  a wrong `*_bone` name silently becomes -1 (`rider_sit_bone` -1 = rider at the origin); `body_length` scales the
  mount (100 = 1:1), not the rider; a mount only shows on the map if a lord rides it.

## 6. Flying mount (profile in your own flight code)
Proven with a winged horse (tested in game):
- Flight moves the mount by teleport (`SetPosition`), so the agent's speed is 0. A clip with `quad_movement` is blended
  by the engine by speed: in the air only the `stand_for_movement_data` pose shows, in any direction.
- GAIT actions (Monster prefix + `forward_walk`, `forward_canter`, `backward_walk`, `*_strafe_*`...) require a clip
  with `quad_movement`; a clip without it there = AV in `Mission.SpawnMonster` -> `Agent.PreloadForRendering` at takeoff.
- Right pattern: the flight action set's gaits use the `quad_movement` clips (they never show), and the flight's OWN
  actions (`act_<prefix>_air_forward/fast/back/strafe_left/strafe_right` in `action_types.xml` + the action set) use
  clips WITHOUT `quad_movement` (like the hover), requested by the flight profile in code. Never swap a gait's clip.

## Pitfalls
- Never give a team to a snake (crash). Non-uniform scale on a dynamic body = invalid.
- Never edit clip flags by bytes. Two modules with `soln_action_sets` = KeyNotFound.
- Assets of old mounts may live in another module outside your repo: grep before assuming they are missing.
