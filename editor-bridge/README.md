# Bannerlord Editor Bridge

Lets Claude (or any MCP client) drive the Modding Kit's scene editor. Three parts:

- **Loader** (`bridge/`, `BLEditorBridge.dll`, module `BLEditorBridge`). Installed in the game. Inside the Kit it opens
  a TCP port on `127.0.0.1:41917` only, queues commands and runs them on the main thread (`OnApplicationTick`).
  Outside the Kit the module does nothing.
- **Commands** (`bridge/commands/`, `BLEditorBridge.Commands.dll`). Loaded from bytes, so the file is never locked;
  when it changes, the loader reloads it with the Kit open. By default it lives in the module's `commands/` folder;
  `bridge_commands_path.txt` can point to another copy (see `install.ps1 -HotReload`).
- **MCP server** (`mcp_server/bl_editor_mcp.py`, FastMCP). Turns Claude tools into bridge commands. The plugin
  registers it as `bannerlord-editor`.

The bridge **never saves the scene**. Saving is Ctrl+S, by you.

## Install (once, with the game and the Kit CLOSED)

Needs the .NET SDK (6+) and Python 3.10+.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1
```

It builds both DLLs against your game (`BANNERLORD_DIR`), copies `Module/BLEditorBridge` to `<game>/Modules` and
installs the MCP server's Python packages. Then enable **Bannerlord Editor Bridge** in the Kit launcher (the
`kit_launch.ps1` script of the bannerlord-kit skill adds it for you).

## Use

- Through the plugin's MCP server `bannerlord-editor` (approve it when Claude Code asks).
- From a shell: `python mcp_server/mcp_call.py <tool> '<json>'`. Images go to `shots_out/`.
- Offline test, no Kit needed: `python mcp_server/test_client.py` (uses a fake bridge).

| Tool | What it does |
|---|---|
| `ping`, `bridge_log` | Bridge state, and the log in `%TEMP%\bl_editor_bridge\bridge.log`. |
| `list_entities`, `get_selection` | List entities (name/tag) or read the editor selection. |
| `spawn_prefab`, `set_transform`, `delete_entities`, `select_entities` | Create, move/rotate/scale, delete, select. |
| `find_prefabs` | Search prefab names in every module's `Prefabs/*.xml` (no bridge needed). |
| `terrain_height`, `raycast` | Terrain height and normal; ray against entities and terrain. |
| `focus_camera`, `camera_move`, `get_camera` | Editor camera (translation only; the API does not rotate it). |
| `render_view` | Render the scene from any position/direction without moving the editor camera (~1.5 s). |
| `screenshot`, `window_screenshot` | Editor 3D view; capture of the Kit window itself (PrintWindow). |
| `scene_env` | Atmosphere, winter, snow, rain, fog, sky brightness. Preview only: not saved. |
| `terrain_generate` | Rebuild the terrain with heights, material layers and weights (`TerrainEditContext`). |
| `console`, `bridge_raw` | Any engine console command (`help` lists them; see `console_commands_kit_1.5.6.txt`) and raw commands. |

## Extending

Add a command in `bridge/commands/Commands.cs`, a tool in `mcp_server/bl_editor_mcp.py`, and rebuild
`bridge/commands`. With `install.ps1 -HotReload` the Kit picks it up in under a second. Only changes to the loader
(`bridge/src`) need the Kit closed and a reinstall.

## Limits

Cannot save the scene, draw navmesh, drive the Resource Browser (the bannerlord-kit UI scripts do that) or edit entity
script variables.

## Security

The port accepts only local connections and has no password: any local program can send commands while the Kit is open
with the module enabled. That is why commands are closed and typed: there is no command that runs arbitrary code. To
remove the bridge, disable the module in the launcher or delete `Modules\BLEditorBridge` with the Kit closed.

Tested with Bannerlord / Modding Kit 1.5.6.
