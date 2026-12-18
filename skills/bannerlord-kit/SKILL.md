---
name: bannerlord-kit
description: Everything that happens inside the Mount & Blade II Bannerlord Modding Kit (the editor), plus reverse-engineering notes so the AI can automate more of it. Use when the user mentions importing an FBX or texture in the Kit, Resource Browser, tpac, AssetSources, RuntimeDataCache, creating a material in the editor, the cloth editor, animation clips, skeletons in the Kit, GUI icons or sprites, SpriteSheetGenerator, SpriteData, AlwaysLoad, AssetPackages, publishing or packing a module, pack_nested_prefabs, the editor console, or automating, scripting or reverse-engineering the editor, even without saying "Kit". Portuguese triggers (translated) - importar FBX no Kit, criar material no editor, editor de cloth, clip de animacao, icones de GUI, publicar modulo, automatizar o editor. Geometry and FBX export live in bannerlord-art; textures in bannerlord-texturing.
---

# Bannerlord Modding Kit

Configuration (environment variables): `BANNERLORD_DIR` (game install root, default
`C:\Program Files (x86)\Steam\steamapps\common\Mount & Blade II Bannerlord`), `BL_MODULE` (your module folder name under
`Modules`), `BL_WORK_DIR` (scratch folder for exports, shots and logs). Scripts live in
`${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-kit/scripts/`.

## Safety rules

- **Assets (FBX, PNG, tpac, rdc) are written into a module only while the Kit is closed.** Writing into a module with
  the editor open freezes the Kit. ModuleData XML may be edited with the Kit open; a DLL only with the game closed
  (the game locks it). Check first: process `Bannerlord.exe` or `TaleWorlds.MountAndBlade.Launcher.exe` from
  `<BANNERLORD_DIR>\bin\Win64_Shipping_wEditor`.
- Keep script output in `BL_WORK_DIR` until the user confirms; only then copy into `<BANNERLORD_DIR>/Modules/<BL_MODULE>`.
- `.tpac` and `.rdc` belong to the editor: never create or edit them by bytes, except the cases in
  `references/animation-clips.md`.
- New ModuleData XML uses only names/attributes from the game's XSD (`${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-query/scripts/check_xml_names.py`
  and `check_xml_attrs.py`).
- The Kit is the installed game (`<BANNERLORD_DIR>\bin\Win64_Shipping_wEditor`), version 1.5.x, running on Mono.
  "It worked here" is not "tested": the user confirms in the Kit and in the game.
- `publish` processes every module checked in the launcher: never run it inside an asset workflow; only for a new full
  version, and only when the user decides.

## Where to go

| Request | Read |
|---|---|
| Import mesh or texture, create material, reimport, module folders, packing, nested prefabs | `references/import-material.md` |
| Cloth editor (preview, simulation mesh, collision, cloth materials, Save mesh settings) | `references/cloth-editor.md` |
| Skeleton, clips, animation flags | `references/animation-clips.md` |
| GUI icons and sprites, SpriteData, AlwaysLoad, why the icon does not reach players | `references/gui-sprites.md` |
| Drive the Kit from the AI, what is possible and what is not, reverse engineering | `references/reverse-engineering.md` |

## What the AI can do in the Kit

Without any bridge, through UI Automation plus synthetic mouse/keyboard, with test assets first:
1. open the Kit: `kit_launch.ps1`;
2. open the Resource Browser (the console command `resource.show_resource_browser`, or the Kit menu);
3. go to the folder: `kit_rb_goto.ps1`;
4. import FBX/PNG: `kit_import.ps1` (or `kit_import_opts.ps1` for animation-only import);
5. Create > Material and Rename: `kit_grid_menu_action.ps1` + `kit_type.ps1`;
6. textures and Save: `kit_material.ps1`;
7. close: `kit_close.ps1`;
8. change the source in `AssetSources` and reopen;
9. console `resource.pack_folder Modules/<BL_MODULE>/Assets/<folder>` reimports only what changed.

The editor bridge bundled with this plugin (`${CLAUDE_PLUGIN_ROOT}/editor-bridge`, module `BLEditorBridge` + MCP server
`bannerlord-editor`) exposes editor entities, prefabs, terrain, camera, renders/screenshots and the Kit console. It makes
steps 2 and 9 and scene work possible without clicking. Install it once with `editor-bridge/install.ps1` (game and Kit
closed); see `editor-bridge/README.md`. `kit_launch.ps1` and the pipeline use it automatically when it is installed.

Step-by-step and pitfalls: `references/reverse-engineering.md`, section "Kit automation". For a whole asset
(Blender -> FBX -> textures -> Kit) use the `bannerlord-pipeline` skill, which chains these scripts.

**Nobody may use the PC while the mouse/keyboard scripts run.**
- Windows does not let a script take focus from another window; synthetic text can land in the wrong window.
- The scripts check the active window before every click and key press, and abort if it is not the Kit.
- Run them as `powershell -NoProfile -File ${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-kit/scripts/<x>.ps1` (use a
  permission rule that allows exactly this path; otherwise synthetic mouse input may be blocked).
- Use test assets only, until the user says otherwise.

What reverse engineering showed can be added, what cannot, and how to continue the investigation:
`references/reverse-engineering.md`. Before promising a new automation, check there whether it was proven with the Kit
open or is still a hypothesis.

## Scripts

- `scripts/lint_sprites.py <module folder>`: checks `GUI\SpriteParts\Config.xml`, AlwaysLoad per category and whether
  the SpriteData is up to date. Read-only.
- `scripts/uia_dump.ps1 -Window "Resource Browser" -Depth 9 [-Filter TreeItem]`: reads the Windows automation tree of a
  Kit window without clicking. Keep the scan limited to one window: dumping the whole editor deeply slows the Kit.
- Kit UI scripts, all with a window guard:
  - `uia_subtree.ps1`: reads a subtree with value, state and position;
  - `kit_shot.ps1`: screenshot;
  - `kit_front.ps1`, `kit_click.ps1` and `kit_type.ps1`;
  - `uia_invoke_keep.ps1`, `kit_grid_menu_action.ps1`, `kit_import.ps1`, `kit_import_opts.ps1`, `kit_material.ps1`,
    `kit_clip.ps1`, `kit_close.ps1`, `kit_exit.ps1`, `kit_launch.ps1`, `kit_rb_goto.ps1`, `kit_publish.ps1`.
- `scripts/build_sprites.py <module folder> [--apply]`: runs the SpriteSheetGenerator for one module in a temp folder,
  shows what would change and copies only with `--apply` (refuses while the game or Kit is open; makes a backup).

## Pitfalls for any Kit task

- The game uses the raw mesh and ignores the object's rotation: aligning a weapon by node rotation does not work;
  rotate the vertices and zero the transform before export (details in `bannerlord-art`).
- An imported asset is packed automatically: do not run `publish` in an asset workflow. GUI sprites follow
  `references/gui-sprites.md`.
- The same asset or prefab name as a vanilla one overrides the vanilla (the last loaded module wins): always use a
  unique prefix for your assets (for example `mymod_`).
- Edits made only in the game folder can disappear on the next build if your build copies the repo module over it:
  edit the source module and check the disk after the build.
