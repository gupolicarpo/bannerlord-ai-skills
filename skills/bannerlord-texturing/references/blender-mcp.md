# Blender MCP: talking to the user's open Blender

## What must be installed

- The official Blender Lab **"MCP"** extension (v1.0.0 at the time of writing, requires Blender 5.1) in the user's
  Blender. If Blender reports a conflict between two copies of the extension (`user_default` and `lab_blender_org`
  under `%APPDATA%\Blender Foundation\Blender\5.1\extensions`), ask the user to disable one.
- The extension opens a **TCP server on localhost only** (default port **9876**) that runs Python code inside
  Blender. The protocol is null-byte-terminated JSON: `{"type": "execute", "code": "...", "strict_json": true}`. The
  code fills the dict `result`, and the response carries `status`, `result`, `stdout` and `stderr`.
- **No Blender MCP server needs to be registered in Claude.** The client `scripts/blender_exec.py` speaks the
  extension's protocol directly over the socket.
- The community `blender-mcp` package (ahujasid) is NOT the same thing: it speaks another protocol
  (`get_scene_info` and others) with its own `addon.py`. Its default port is also 9876, so with the official
  extension on, that server receives error responses. Do not mix the two.
- Some 3D-generation bridges (e.g. Tripo) use WebSocket on another port (60600): do not confuse it with 9876.

## Turning it on in the user's Blender (the user does this)

1. Edit > Preferences > System: **Allow Online Access** on. Without it the extension refuses to start.
2. Preferences > Add-ons > MCP: check the port (9876) and click **Start MCP server**, or enable auto-start in the
   extension preferences.
3. Test: `python scripts/blender_exec.py --port 9876 --code "result['file']=bpy.data.filepath"`.

## Using it

```bash
python "${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-texturing/scripts/blender_exec.py" --port 9876 --file snippet.py
```

The snippet runs in the user's Blender, in their open scene. Rules, because the file is theirs and is open:

- Say beforehand what will change. Reading (listing materials, nodes, UVs, image sizes) is fine without asking.
- Never save the `.blend` through the socket (`bpy.ops.wm.save_mainfile`). The user saves.
- A long operation (2048 bake with many samples) freezes their UI while it runs. Warn them and use `--timeout`.
- Bake through the socket: load the script and call the function, which restores engine, selection and active object:

```python
import runpy
m = runpy.run_path(r"<CLAUDE_PLUGIN_ROOT>/skills/bannerlord-texturing/scripts/bake_bannerlord_maps.py")
result['bake'] = m['bake']("mesh_name", r"<BL_WORK_DIR>/bake_test", size=2048)
```

(Replace the placeholders with real absolute paths: the snippet runs inside Blender and does not expand them.)

## Without the user's Blender

To work on a copied `.blend` without a window, use the script directly (`-b --python`), as in SKILL.md. If an
interactive windowless session is needed, `blender -b --online-mode <copy.blend> --command blender_mcp --port 9911`
starts the same bridge on a separate port. End the process at the end by PID or by command line containing
`--port 9911`, never "all blender.exe": the user's own Blender may be open.
