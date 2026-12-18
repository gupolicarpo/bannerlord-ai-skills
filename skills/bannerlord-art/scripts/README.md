# Art pipeline (armor on the human skeleton)

Headless Blender 5.1. Reads the `.blend` saved on disk, never saves over it and never writes into the game folder.
The `bannerlord-art` skill (`${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-art/SKILL.md`) explains when to use it and what to check.

- `art_check.py -- <mesh> ...`: read-only. Transform, parent, weights, UV, material, texture, LODs, skeleton.
- `art_armor.py -- --mesh <mesh> --out <folder> [--gold <fbx> --gold-mesh <mesh>] [--lods ...] [--skirt-smooth N] [--no-fit] [--cloth TOP BASE] [--sim]`
  (`--out` defaults to the `BL_WORK_DIR` environment variable):
  raw armor to FBX, with fit to the body (`--skin male|female`). `fit_to_body`: smooth radial scale by angle and height,
  measured by horizontal rays from the torso axis (it counts the armor FACE, not just the vertex: a chest cut by a long face),
  dilated before smoothing and reapplied until the skin disappears; then it pushes outward any vertex still inside the
  body; below the hip it does not move anything; arm/sleeve do not enter the field. `report.json > fit > field` carries
  `rays_with_skin_*`. Writes into the folder:
  - `<mesh>_game.fbx`: mesh + `.lod1..5` + skeleton, to import into the Kit.
  - `<mesh>_bl.blend`: small copy to touch up weights or Append from.
  - `fit.png`: close-up of the torso, four angles, with the body.
  - `fit_chest.png`: chest and shoulders very close up, five angles.
  - `cloth.png`: only with `--cloth`, cloth alpha in grayscale (black pinned, white free).
  - `clo_<mesh>.fbx`, `simulation.png`, `simulation_alpha.png`, `simulation_garment.png`: only with `--sim`, simulation mesh and checks.
  - `poses.png`: six poses, front, side and back, with the body. `lods.png`: each LOD with texture.
  - `report.json`: checks before and after, triangles per LOD, stretch per pose, differences from the reference FBX, reimport.
- `art_textures.py -- <mesh> <folder> [troop|lord]`: only the textures (PBR material to `_d/_n/_s`).
- `art_place.py --config <pieces.json> --out <prep.blend> [--sheets <folder>]`: places raw pieces on the reference body (see the docstring).
- `art_clothsim.py -- --mesh <armor> --body female --out <folder>`: offline cloth simulation during a walk cycle, with a clipping report.
- `bl_art.py`: library and the export recipe (`FBX_ARMOR`).

## art_morphs.py (race morphs)
Copies the shape keys of `head_male_a` (100) and `hands_male_a` (25) to the head and hands of a new race, and does the
same with the weights. Run it inside Blender with the .blend open (Text Editor > Run Script, in Object Mode). For your
own race, change the mesh names in `PAIRS` (and `BASE_SPACE` and the weight targets). Step by step and what to check:
section "Race morphs" of the bannerlord-art skill.
