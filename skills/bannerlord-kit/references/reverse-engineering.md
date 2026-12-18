# Kit reverse engineering: what the AI can do in the editor

Marks: **[PROVEN]** = observed in code or on disk; **[HYPOTHESIS]** = needs the Kit open to confirm. Findings are from
Kit 1.5.7 (native decompilation with Ghidra, managed decompilation with ilspycmd, UI Automation experiments).

## How the editor is built

- The Kit is the installed game, binary `bin\Win64_Shipping_wEditor`. Engine and editor are the native
  `TaleWorlds.Native.dll` (26 MB, C++), with a **Qt 5.11.2** interface and embedded Mono for the C#. [PROVEN]
- C# talks to native through 41 scripting interfaces (2250 functions: 1563 Engine and 687 MountAndBlade), bound at start
  by `EngineApiMethodInterfaceInitializer`. Only 83 have no managed caller, and almost none serve the editor. **The public
  API already exposes nearly everything; there is no hidden treasure.** [PROVEN]
- Native calls 198 C# callbacks. The editor ones are `ScriptComponentBehavior.OnEditorInit/Tick/Validate/
  VariableChanged/OnSceneSave/OnSaveAsPrefab/OnCheckForProblems`, `MBEditor_Set/CloseEditorScene`,
  `Module_OnEnterEditMode` and `CollectCommandLineFunctions`. There is no "asset imported" callback. [PROVEN]
- FBX import and the Resource Browser live only in native/Qt: `libfbxsdk` with `FbxImporter` (no `FbxExporter`, so the
  Kit does not export FBX), Qt slots `on_reimport` and `on_file_import_settings`. No scripting function imports, exports or
  saves a scene. [PROVEN]

## Editor bridge (bundled: `editor-bridge/`)

The `BLEditorBridge` module exposes entities, camera, screenshot, render of any camera, environment, terrain and a
`console` command that runs **any** of the Kit console commands (`Utilities.ExecuteCommandLineCommand`; list in
`editor-bridge/console_commands_kit_1.5.6.txt`) to the `bannerlord-editor` MCP server. "Through the bridge" below means
that. New capabilities are added as commands in `editor-bridge/bridge/commands/` and hot-reload while the Kit is open.
The UI-automation scripts need no bridge.

## What can be unlocked, in order of value

| # | Capability | Basis | State |
|---|---|---|---|
| 1 | Reimport without clicking: source changed in `AssetSources` (written with the Kit **closed**) + console `pack_folder <folder>`, or a favorite Resource Browser folder at Kit start | Ghidra: `pack_folder` -> `FUN_180064fe0` -> the item's import slot | **[PROVEN]**: `resource.pack_folder Modules/<Module>/Assets/<folder>` reimports only what changed |
| 2 | Pack and publish without UI: `publish`, `publish_for_em`, `pack_nested_prefabs editor`, `save_prefab_files`, `resave_scenes` | Ghidra: UI-less handlers, arguments read | handlers [PROVEN]; where `publish` writes [HYPOTHESIS] |
| 3 | Automatic audit after import: `resource.print_problematic_materials`, `check_texture_source_files`, `prefab.check_for_problems`, `Utilities.FindMeshesWithoutLods`, `CheckSceneForProblems`, plus `MetaMesh`/`Material` (LOD, shader, textures, GPU) | public API + console; output goes to `rgl_log` | [PROVEN in API]; needs a bridge command to capture the log |
| 4 | Material/texture preview without importing: `Texture.LoadTextureFromPath` + `Material.CreateCopy/SetTexture/SetShader` + `GameEntity.SetMaterialForAllMeshes` | public API | [PROVEN in API]; memory only, not persisted |
| 5 | Extract a game mesh to Blender: `export_meta_mesh_as_obj <metamesh> [folder]` (the only native export; default folder `OBJ_Exports`) | Ghidra: handler and arguments | arguments [PROVEN]; loses weights and skeleton |
| 6 | Operate the Resource Browser like a human (Import, Reimport, Create > Material) via UI Automation | `scripts/uia_dump.ps1` (.NET UIA, nothing to install) with the Kit open | **[PROVEN]** end to end: import, Create > Material, Rename, slots, Save and close (section "Kit automation") |
| 7 | Sprites without the Kit: SpriteSheetGenerator per module | `scripts/build_sprites.py` | [PROVEN], tested on a copy |
| 8 | Open the Kit straight into a scene, without dialogs: `... /suppress_message_boxes no_watchdog /open_scene <scene>` (`/open_scene` last) | Ghidra: parser `FUN_18002c830` | syntax [PROVEN in code]; not tested |
| 9 | Own editor hooks: your own console commands (`[CommandLineFunctionality]`) and validation when saving a scene or prefab (`OnSceneSave`, `OnSaveAsPrefab`) | managed callbacks | mechanism [PROVEN] |
| 10 | Batch Workshop upload: `TaleWorlds.MountAndBlade.SteamWorkshop.exe` with an `UpdateItem` XML | decompiled | [PROVEN]; high risk: publishes the whole folder; only on explicit user request |

Does not exist, do not search for it: native FBX export, import through the scripting interface, an imported-asset
callback, a `/resave`, `/build` or headless command-line flag. The cloth editor and animation clips have no API: they
stay manual (or UI automation).

## Native engine results (Ghidra)

**Reimport and import (the main finding)**

- Central import: `FUN_180065580` (rglAsset_manager.cpp) imports by extension and creates or updates the package item. It
  is only called by Qt UI lambdas (Resource Browser). **The first import of a new asset stays manual (or UI-automated).** [PROVEN]
- New source with no package item: the scan (`rglNew_asset_discovery_task`) only records it in a list and logs "New asset
  source(%s) is found". It does not import and does not ask. [PROVEN]
- Source newer than an existing item: `FUN_180064fe0(folder)` reimports by itself. It logs "Importing %s::%s" and calls the
  item's virtual slot `+0x140`; for geometry that slot reaches the FBX import (`FbxImporter`). [PROVEN]
- Callers of `FUN_180064fe0`:
  - Kit start, only on the Resource Browser's **favorite folders** (`check_favorite_folders_at_startup`, on by default;
    list in QSettings `TaleWorlds/RGL/DataFavoritesModel`);
  - the console command **`pack_folder <folder>`**, which recursively reimports what is out of date, without UI.

  **Consequence: after the first import by the user, the AI reimports changed FBX and PNG through the console
  (`pack_folder <folder>`), without clicking.**
- The real-time watcher (`ReadDirectoryChangesW`) only notes path and date. That the Check Resource Modifications menu and
  `Utilities.CheckResourceModifications()` lead to a reimport is [HYPOTHESIS].

**Console commands** (handler `std::function(out, args)`, none needs a window) [PROVEN]

| Command | Arguments | Effect |
|---|---|---|
| `pack_folder` | exactly 1: folder | reimports what is out of date, recursive. Does not build a package |
| `publish` | none | all modules, filter `MB_Asset_publish_filter` (generating `AssetPackages` is [HYPOTHESIS]) |
| `publish_for_em` | none | all modules, no filter (generating `EmAssetPackages` is [HYPOTHESIS]) |
| `publish_for_ds` | none | Native only |
| `pack_nested_prefabs` | `editor` or `server` | packs nested prefabs of all modules |
| `resave_scenes` | none | suppresses message boxes and re-saves every scene in `<module>\SceneObj` |
| `save_prefab_files` | none | saves all prefabs |
| `check_texture_source_files` | none | lists textures whose source file is missing |
| `export_meta_mesh_as_obj` | metamesh name, output folder (default `OBJ_Exports`) | exports OBJ |

Careful: `publish` processes **all** loaded modules. Before running it, check which modules are ticked in the launcher and
get the user's OK.

**Command line** (parser `FUN_18002c830`) [PROVEN in logic, not tested]

- `/open_scene` uses the **rest of the line** after it as the scene name, so it must be the last argument. It also
  suppresses message boxes.
- On/off, no value: `/suppress_message_boxes`, `/editor_only`, `/dont_save_cache`, `/use_custom_log`,
  `/enable_full_memory_dump`.
- `/forced_config` accepts `/forced_config:value`.
- `no_watchdog` is found anywhere on the line (`/no_watchdog`, `-no_watchdog`...).

**Still needs the Kit running**

1. The exact `<folder>` format of `pack_folder`, tested with a changed PNG (answered below).
2. Where `publish` writes.
3. Whether `CheckResourceModifications` calls `FUN_180064fe0`.

## Kit automation (proven end to end, with test assets)

1. **Open until the editor:** `scripts/kit_launch.ps1` (starts `Bannerlord.exe /singleplayer /suppress_message_boxes
   _MODULES_..`, waits for `GauntletInitialScreen::HandleResume` in rgl_log; a large mod can take about 5 min) + **Ctrl+E by
   scancode** (keybd_event with LCtrl 0x1D and E 0x12, flag 0x8). With a VK and no scancode the game ignores it.
   `-Attach` acts on a Kit already at the menu. [PROVEN]
2. **Resource Browser:** console `resource.show_resource_browser`. [PROVEN]
3. **Navigate:** `scripts/kit_rb_goto.ps1 -Path "<BL_MODULE>/Assets/<folder>"`: Invoke on the `Modules/` button + double
   click on grid items. [PROVEN]
4. **Import:** `scripts/kit_import.ps1 -Files <full path> [-Commit]`:
   - right click on the grid > "Import new asset";
   - the Windows file dialog (#32770) opens in the equivalent `AssetSources` folder; the name goes by WM_SETTEXT into the
     Edit of ComboBoxEx id 1148, and Open by BM_CLICK on id 1;
   - then "FBX Import Settings". All fields are readable: unit `m`, blend shapes `as_separate_meshes`, Convert to Z-up
     ON, Import meshes ON, skeletons OFF, skeletal/morph anims OFF, physics shapes ON; Import/Cancel buttons.

   A source from outside the game is accepted: the Kit copies the file into `AssetSources`. An existing file becomes
   "File already exists > Update/Cancel", which is the reimport through the UI. The Qt dialogs ignore WM_CLOSE: cancel by
   the Cancel button through UIA Invoke. [PROVEN]
5. **Material:** right click on the grid > Create > Material creates `new_material`. The Create menu also has Folder,
   Shader, Particle System, Gpu particle System, Procedural Vector Field and Animation clip. [PROVEN]
   **Rename:** `kit_grid_menu_action.ps1 -Item Rename -OnItem new_material`, then
   `kit_type.ps1 -Text <name> -SelectAll -Enter`. Right click on the item opens a menu with "Rename", which creates an
   editor inside the item. The inspector's Name field is always disabled. [PROVEN]
6. **Material inspector:** it lives inside the Resource Browser (`rqWidgetBrowser`, "Material Inspector") and shows the item
   selected in the grid. A new material already has the `pbr_metallic` shader.
   - Each slot is an `rqTextureSearchandSelectWidget`, with a label (DiffuseMap, NormalMap, SpecularMap...), a
     `QToolButton` with the texture name and two 14 px buttons: reset on the left, clear (x) on the right.
   - UIA Invoke on the QToolButton opens a picker (`QMenu` + `QWidgetAction`) with search and list. The content is not
     visible to UIA, so the script clicks the search, types the name and clicks the 2nd row (the 1st is "None").
   - **Choosing `<base>_d` fills NormalMap = `<base>_n` and SpecularMap = `<base>_s` by itself.**
   - The Save button (Invoke) writes `Assets/<folder>/<material>_mtl.tpac`. The `.tpac` stores the textures' GUIDs: the 16
     bytes at offset 52 of the `_tex.tpac` appear inside the `_mtl.tpac`.
   - All in `kit_material.ps1 -Material <m> -Diffuse <t> [-Normal] [-Specular]`. [PROVEN]
7. **Close:** File > Exit does not open through UIA (Expand on the QMenuBar does nothing). This works:
   - `kit_close.ps1` sends WM_CLOSE to the `QEditWindow`;
   - the `rqMessageBox` "Closing / Do you want to save your changes?" (Save/No/Cancel) appears, referring to the SCENE;
   - the script answers **No** by Invoke, and the process exits in about 30 s. [PROVEN]
8. **Reimport:**
   - With the Kit closed, change the source in `AssetSources`.
   - Opening the Kit does not reimport by itself: nothing in rgl_log.
   - Through the console, `resource.pack_folder Modules/<Module>/Assets/<folder>` answers "Done", and rgl_log shows
     `Importing Texture::<name>_d` + `signal_package_item_change`. It reimports only what changed: the `_tex.tpac` was
     rewritten and the others were not. [PROVEN]
   - Path format: `Modules/<Module>/Assets/<folder>`, no trailing slash.
   - `<Module>/Assets/...` and `$BASE/.../AssetSources/...` answer "Done" and do nothing. With a trailing slash, or rerun
     with no change, it also does not reimport.
9. **Focus and safety:**
   - Windows refuses SetForegroundWindow from a background process, and the active window may be another one (browser,
     chat app, `msrdc`).
   - Synthetic keyboard and mouse go to whatever is in front.
   - So `kit_type.ps1`, `kit_click.ps1` and `kit_launch.ps1` (Ctrl+E) check the process of the active window or of the
     point under the cursor before every key, and abort if it is not the Kit. `kit_front.ps1` brings the Kit forward when
     Windows allows. The texture picker closes if another window takes focus.
   - **Run only while the user is away from the PC.**

## Opening the Kit without the user

- `bin\Win64_Shipping_wEditor\Bannerlord.exe /singleplayer _MODULES_*Native*SandBoxCore*Sandbox*StoryMode*CustomBattle*<BL_MODULE>*_MODULES_`
  (working directory = `bin\Win64_Shipping_wEditor`) skips the launcher screen. The arguments are the ones the launcher
  writes to `rgl_log` ("Command Args"). [PROVEN]
- It stops at the **game main menu**, not in the editor. Without `/suppress_message_boxes`, assert boxes ("Always
  Ignore?") wait for a click (about 5 min to reach the menu for a big mod). `kit_launch.ps1` passes it.
- `/editor_only` does NOT open the editor: it loads resources and quits by itself ("OK!" in the log). [PROVEN]
- From the menu to the editor: the Editor button calls `MBInitialScreenBase.OnEditModeEnterPress()`, and the menu also
  accepts **Ctrl+E** (`OnFrameTick`). Ctrl+E by `keybd_event` with a plain VK did NOT work (the game reads the keyboard
  directly); with scancodes it works (see step 1).
- With the editor open, console `resource.show_resource_browser` opens the Resource Browser, no mouse. [PROVEN]
- **UIA Invoke works without a mouse and without stealing focus** (`scripts/uia_invoke_read.ps1 -Button <name>`): the
  Resource Browser "Extras" button opened a readable QMenu (QueryMode, Show Ignored Assets, Show Assets With Warnings) and
  closed with Esc posted to the menu window. There is no Import in "Extras". The path buttons (`Modules/`, `Native/`,
  `EmAssetPackages/`) also accept Invoke. Unnamed (icon) buttons are not identified yet. [PROVEN]
- Import = right click on the grid, inside the folder, > Import (opens an options menu). Without a mouse it did NOT open:
  the grid (`ThumbnailListView`) refuses UIA SetFocus, and the Menu key posted to the window does not raise the context
  menu (`scripts/uia_grid_menu.ps1`). Opening that menu needs a real right click. [PROVEN]
- First import: none of the ~138 console commands imports a new asset, and the native routine `FUN_180065580` receives
  internal C++ objects (5 opaque parameters). Calling by address is fragile and breaks on every game update. [PROVEN in code]
- Synthetic right click may be blocked by the AI tool's permission classifier. To drive the Kit UI with the mouse, the
  user must allow it or do the click.

## Publish ONE module without the user

`scripts/kit_publish.ps1 -Module <Id> -OutDir <folder OUTSIDE the game>` does File > Publish Module > Client and waits:
it prints `RESULT=CRASH` (with the WER offset), `RESULT=DONE` or `RESULT=TIMEOUT`. Open the Kit first with
`kit_launch.ps1 -Modules "...*<Id>"`. The console `publish` does NOT fit: it processes all modules.
- File menu: the QMenuBar ignores UIA Expand and the QMenu exposes no children. Real click on File and, in Kit 1.5.7,
  "Publish Module" sits 291 px below the base of the File item (x +70). The first click with no hover on the item does not
  open the dialog: move the mouse onto the item before clicking.
- `Publish Module` dialog (rqDialogCustom): combo `MyQComboBox` already holds the loaded module; `QCheckBox` boxes in
  vertical order Compile Shaders, Client, Dedicated Server, Editor (TogglePattern reads the state; a real click changes it).
- Then a QDialog "IMPORTANT NOTE ... backup" (OK) and the native "Select Destination Folder" picker (#32770), which is a
  CHILD of the Edit Mode window, not a top-level window. In UIA its controls are Panes with no patterns: use Win32 -
  `GetDlgItem(1152)` + `WM_SETTEXT` in the Folder field, `PostMessage BM_CLICK` on button id 1.
- Output: `<OutDir>\<Module>\AssetPackages\packN.tpac` (+ EmAssetPackages). The real end is in rgl_log: lines
  `\tpackN(xxx Mb)`. After a successful publish the Kit ignores WM_CLOSE: kill the process.
- Requirements: Steam running (without it the Kit exits on load with "Unable to initialize Steam API"); the module's
  `GUI`/`GauntletUI` folder present (without it the Kit hangs before the menu with "Unable to find texture: ui_...").
- Bisecting a publish crash: bisect by folders, then by meshes (geo.tpac + fbx), rerunning `kit_publish.ps1` each round
  (about 4 min per round).

## Tools for further investigation (optional, install yourself)

- **Ghidra** (12.x) with a portable JDK, plus a project analyzed from a copy of the Kit's `TaleWorlds.Native.dll` (analysis
  took about 18 min and 16 GB of heap). Query it with headless Ghidra scripts (`analyzeHeadless ... -process
  TaleWorlds.Native.dll -noanalysis -readOnly -postScript <Script>.java`). Headless Ghidra needs `XDG_CONFIG_HOME` and
  `XDG_CACHE_HOME` pointing to your own folders (with the defaults in `%APPDATA%`, Felix/OSGi aborts with "The data file
  must be inside the data dir") and `GHIDRA_HEADLESS_MAXMEM=16G` (the 2 GB default runs out of heap). If the game
  updates, the DLL changes and the project must be rebuilt.
- **REA** (reverse-engineering MCP server) is an alternative front end; on Windows it does not reuse an existing Ghidra
  project, so every analysis starts from zero.
- To decompile the managed side: `ilspycmd -p -o <folder> <dll>`.
- To observe the running Kit: Frida (`instrument-with-frida`); installing it may need npm install scripts allowed. Only
  with the user's OK.

## Next steps (plan)

1. With the Kit open, a short session with the user:
   1. run `help <command>` for `publish`, `pack_folder` and `export_meta_mesh_as_obj`;
   2. test reimport with a changed PNG and `CheckResourceModifications()`;
   3. select a folder through the UIA tree and open the context menu (Import, Create > Material) with the user watching.
      Use a small depth: scanning the whole editor at 7 levels slows the Kit; `-Window "Resource Browser" -Depth 9`
      takes a few seconds.
2. Bridge (if you build one): add closed, specific commands (never generic reflection: the safety classifier denies it).
   In order: `audit_assets` (3), `check_resources` + `rgl_log` capture (1 and 3), `preview_material` (4), `export_obj`
   (5) and `publish_module` (2, only with user confirmation). Changing only the commands project allows hot reload without
   closing the Kit.
3. Frida (optional): with the user's OK, observe which native functions run on a manual Import, to find a UI-less import path.
