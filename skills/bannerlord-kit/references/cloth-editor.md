# Cloth editor, step by step

Source: `moddocs.bannerlord.com/editor/resource-editors/cloth_simulation/`, plus what the `bannerlord-art` skill already
produces (`--cloth` and `--sim`). The cloth editor has no code API (reverse engineering): everything is manual or done by
UI automation.

## Before the Kit (bannerlord-art)

- Vertex color alpha = maximum distance, in meters, the vertex may move from its skinning position, times the Max distance
  multiplier. **Black (0) = pinned** and follows skinning only; white = loose.
- Direct simulation: the rendered mesh itself is simulated. Only for simple, low-vertex meshes.
- Mapped simulation: a separate simulation mesh (`clo_<mesh>`, empty material `<mesh>_simmat`) drives the rendered mesh.
  Required for layered, double-sided or high-poly clothing. The simulation mesh must wrap the rendered one **without ever
  being covered by it**: if the rendered mesh pokes through the simulation mesh you get artifacts (a leg through the
  skirt). `--sim` in bannerlord-art only does skirts; capes and cloaks not yet.

## In the Kit

1. Open the cloth editor from the toolbar (see "Done by scripts" below for where).
2. **Preview mesh**: the armor. In **Render mesh properties**, tick **Use cloth** on the submeshes that simulate. If the
   alpha is right, the preview already moves.
3. **Simulation mesh** (mapped simulation): `clo_<mesh>`. It also needs painted alpha. On the rendered mesh, alpha above 0
   maps the vertex to the simulation mesh; alpha 0 keeps the original skinning.
4. **Helper mesh** (optional, preview only): for example a horse, to check a mane.
5. **Skeleton** (in Preview properties; the label in the Kit is just "Skeleton"): the mesh skeleton (human:
   `human_skeleton`), to see capsules and animation.
6. **Collision body** (dropdown in Other properties; there is no "Preview body" in the Kit): an existing collision body.
   Create or edit in **Edit > Edit collision bodies**: two-point capsules, each point attached to up to 2 weighted bones.
7. **Preview animation name**: the folder name of the animation asset, **not** the id in `animations*.xml`, plus start
   frame, end frame and duration. **Toggle Animation** plays and stops.
8. Properties:
   - without a simulation mesh: in Render mesh properties, **Assign material preset** per submesh and **Max distance**
     (alpha 0.5 x 3.0 = 1.5 m);
   - with a simulation mesh: **Max distance** and the cloth material of Simulation mesh properties apply to all submeshes.
9. Cloth material: **Edit > Edit merial templates** (the menu is spelled that way). A preset does not change an existing
   mesh: to change a mesh use **Change parameters** > **Mesh specific parameters**. Parameters: Bending, Stretching,
   Shearing, Stiffness, Anchor Stiffness (raise if it stretches too much), Damping, Linear Inertia, Air drag, Wind (only
   with wind in the scene), Gravity (lower = silk), Iteration Frequency (raise if a capsule passes through a large
   triangle), Precise Simulation, Dummy Collision Particles (expensive; last resort).
10. **Save mesh settings**. Nothing is stored without it.
11. The Kit generates `.tcc` (preprocessed simulation) and `.tcm` (render > simulation mapping). They ship with the module;
    without them the baking happens when the scene loads.

## Checking the result

- Cloth does not move: alpha 0 where it should be white, or the submesh is not ticked.
- Cloth stretches: low Anchor Stiffness, or alpha too high near the seam with the pinned part.
- Leg goes through: the rendered mesh pierces the simulation mesh, or a collision capsule is missing at that bone.
- The official doc says nothing about LOD in cloth. Do not invent it: ask the user what they saw.

## Window layout (observed)

Only the menus **Edit** and **Display** exist. Viewport on the left, collapsible panel on the right, top to bottom:
**Render mesh properties**, **Simulation mesh properties** (collapsed), **Other properties** (Collision body + buttons),
**Preview properties** (Helper mesh, Variable timesteps, Scene update coef, Animation/Skeleton, Preview animation name,
start/end frame, duration, Wind). Footer buttons: **Reset mesh**, **Re-cook**, **Toggle animation**, **Save mesh
settings**.

When a mesh loads, Render mesh properties expands by itself: "Always keep state" (checkbox, unticked) and one row per
submesh with **Use cloth**, **Sub mesh** (name), **Assign material preset** (dropdown), **Max distance** (default 1.000)
and **Change parameters** ("..." button). The **Collision body** often comes pre-filled (for example
`legs_little_smaller`). Presets seen: `heavy_leather`, `feather`. With Skeleton = None, no helper mesh and default Wind
(Direction 0.71/0.71, Speed 17.250, Gust 1.000) the preview already simulates once Use cloth is ticked.

## Done by scripts (worked on a test armor)

- Open: the "Edit Mode" toolbar icon, group `Editors`, 3rd button (cape silhouette), with the window maximized. It is not
  in the Window/View menus. It opens a maximized "Cloth Editor" window with the last used mesh.
- Render mesh: click the name field to open a searchable picker. Wait about 1.5 s before typing and type slowly
  (`kit_type -NoActivate -SelectAll -DelayMs 200`), or the filter drops letters. Then **double-click** the item; a single
  click closes without choosing.
- Preset: click the dropdown and type the name (`heavy_leather`) + Enter. Collision body: same. Use cloth: UIA
  TogglePattern on the row's QCheckBox (the state is reliable; the drawing is not).
- **Re-cook reloads the SAVED state**: pressed before saving, it undoes Use cloth and the preset. Correct order:
  configure -> Save mesh settings -> Re-cook (doubles as a check: if everything is still ticked, it was stored).
- Save writes into `<mesh>_game_geo.tpac` (it grew by 38 bytes) and the module's `.rdc`.
- Careful: the whole "Always keep state" row is clickable (a stray click near it ticks the box).
- `msrdc` (Remote Desktop) steals focus and closes popups: click and type in the same command.
- The mesh picker closes when `kit_click`/`kit_shot` activate the window. For the double-click on the item use a raw click
  (SetCursorPos + mouse_event, checking first that the foreground is the Kit). With the full name typed, the list shows
  None + the mesh: the item is on the 2nd row.
- After an FBX Update, the mesh kept Use cloth and the collision but lost the preset: redo preset -> Save -> Re-cook.
- Simulator (`${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-art/scripts/art_clothsim.py`): `--collide-legs-only` imitates the
  Kit's `legs*` collision body (no buttocks); the metric `layer_through`/`layer_pairs` flags an inner layer showing
  through; the final phase bends the elbow (`ELBOW_DEG`).
