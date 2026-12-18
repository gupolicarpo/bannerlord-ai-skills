---
name: bannerlord-pipeline
description: Full pipeline of an asset for a Bannerlord mod, from Blender to a finished asset in the Modding Kit, without the user clicking. Use when the user says they finished or exported a model and wants it in the game or the Kit, asks "send it to the Kit", "do the rest", "import this", "put it in the mod", "asset pipeline", or when an asset must go through FBX export + textures + import + material + reimport, even without naming the steps. For a single step, the step skills are more direct - bannerlord-art (geometry and armor FBX), bannerlord-texturing (textures), bannerlord-kit (anything inside the editor).
---

# Asset pipeline: Blender -> Kit

Work one step at a time. Why it exists: manual work in the Kit is the heavy part for the modder; they model or export
and the AI does the rest.

The orchestrator `scripts/asset_pipeline.py` calls the scripts of the three step skills and keeps each asset's
progress in `manifest.json` (default work folder: `$BL_WORK_DIR/<asset>/`, or `<folder of the .blend>/bl_pipeline/<asset>/`
if `BL_WORK_DIR` is not set). It resumes where it stopped; `--force` redoes a stage.

Configuration (environment variables): `BANNERLORD_DIR` (game root), `BL_MODULE` (your module folder under
`Modules`), `BLENDER_EXE` (default `blender` on PATH), `BL_WORK_DIR` (scratch/output folder).

```bash
python "${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-pipeline/scripts/asset_pipeline.py" --blend "<file.blend>" --object <mesh> --module <BL_MODULE> --folder <new folder> [--kind static|armor] [--textures <Substance export folder>] [--stage a|b|c|d|e|f|all] [--dry-run] [--i-am-away]
```

ALWAYS start with `--dry-run`: it prints each command and touches nothing outside the work folder.

## Stages

| | Stage | What it does | User needed |
|---|---|---|---|
| a | export | copies the `.blend`; `static`: `export_static_fbx.py` bakes the object matrix into the vertices and zeroes the transform (the game uses the raw mesh and ignores object rotation), lowercase names, optional LODs; `armor`: `art_armor.py` from `bannerlord-art` | no |
| b | textures | `--textures`: checks `<name>_d/_s/_n.png` (lowercase, power of 2, same size, `_s` channels); without `--textures`: bake with `bake_bannerlord_maps.py` | no |
| c | copy | to `Modules/<Module>/AssetSources/<folder>/`; refuses if the Kit is open and refuses a folder holding files that are not from this asset | no |
| d | Kit | opens the Kit, Resource Browser, imports FBX and PNGs, creates the material, renames, links textures, takes a screenshot | **away from the PC** |
| e | close | closes the Kit without saving the scene | away from the PC |
| f | reimport | after an edit: redoes a and b, copies only what changed (Kit closed), opens the Kit, `resource.pack_folder` on that folder only, closes | away from the PC |

`--stage all` = a..e. There is no publish stage: the asset is packed automatically; `publish` is only for a brand new
full version after a big update, and the user decides that.

Optional editor console helper: stages d (Resource Browser step) and f use a helper that sends console commands to the
running Kit (`resource.pack_folder`). It uses the bundled editor bridge (`${CLAUDE_PLUGIN_ROOT}/editor-bridge`) when the `BLEditorBridge` module is installed; `BL_EDITOR_MCP_CALL` overrides the helper script.
Without it, stage f stops with a message and you re-import the changed files by hand.

## Safety rules (the script already enforces them; do not work around them)

- **Stages d, e, f use synthetic mouse and keyboard.** They go to the active window. Ask the user first and only pass
  `--i-am-away` once they confirm they left the PC. Text has already ended up in a wrong window before.
- Destination folder must be **new** (tests and new assets never touch what already exists). Never point at a Native
  folder or the module root: `pack_folder` reimports the whole folder and subfolders.
- Never write into `AssetSources` or the game's Modules folder while the Kit is open (it freezes the editor) or while
  the game is running (DLL locked). Keep script output in `BL_WORK_DIR` until the user confirms.
- A test asset in the mod is deleted by the user, through the editor (the Resource Browser cleans the `RuntimeDataCache`).
- New ModuleData XML uses only names/attributes from the game XSD (see `bannerlord-query`).

## Not proven yet (tell the user before using)

- **FBX recipe for props/weapons**: `export_static_fbx.py` uses the recipe recorded for a monster (FBX_SCALE_NONE, -Y/Z,
  no leaf bones); the report marks `UNVERIFIED for props`. `--scale-opt` swaps it. The first real asset needs the
  user's eye in the Kit.
- **Stages d, e, f have never run through the orchestrator**, only the `kit_*.ps1` scripts one by one (see
  `bannerlord-kit`). The first time, follow along with the `kit_shot.ps1` screenshots.
- **New folder in the Resource Browser**: `kit_rb_goto.ps1` needs `Assets/<folder>` to already show in the Resource
  Browser. Without a Create > Folder command, the new folder is created by hand once.
- `--kind armor`: assembled from the `bannerlord-art` CLI, untested; the rotation check does not run on this path.

Details of each stage: `bannerlord-art`, `bannerlord-texturing` and `bannerlord-kit` (SKILL.md and `references/`).
