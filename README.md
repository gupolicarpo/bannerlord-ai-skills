# Bannerlord Modding Skills for Claude Code

A set of [Claude Code](https://claude.com/claude-code) skills that let an AI assistant do the repetitive parts of
Mount & Blade II: Bannerlord modding: taking an asset from Blender to the Modding Kit, texturing it, setting up
creatures, and checking your mod against the game's data.

You keep doing the creative work (modeling, design). You say "send it to the Kit" and the assistant does the rest.

## What's inside

| Skill | What it does |
|---|---|
| **bannerlord-pipeline** | The whole path of an asset: FBX export, textures, Kit import, material, reimport. |
| **bannerlord-art** | Headless Blender: fit armor to the human body (male/female), rig to the game skeleton, weight paint, cloth painting, LODs, FBX export, morph/shape-key transfer to new races, plus review renders (poses, close-ups, LODs, cloth). Includes a Bannerlord-style cloth simulation preview. |
| **bannerlord-texturing** | `_d` / `_s` / `_n` maps in Bannerlord's format: baking, Substance Painter preset, PBR conversion, glow, alpha. |
| **bannerlord-kit** | Drives the Modding Kit through Windows UI automation: launch, Resource Browser, import, materials, animation clips, GUI sprite sheets, publishing the module. Includes reverse-engineering notes on the editor. |
| **bannerlord-creature** | New monsters/creatures: custom skeleton, physics capsules, Monster XML, action sets, mounts. |
| **editor-bridge** (not a skill) | A Modding Kit module + MCP server (`bannerlord-editor`) that lets the assistant control the scene editor: spawn and move prefabs, read the selection, raycast, render views, edit terrain and run any Kit console command. Used automatically by the Kit and pipeline skills when installed. See `editor-bridge/README.md`. |
| **bannerlord-query** | Read-only lookups in the installed game: does this item/id exist, search ModuleData XML, list modules, check broken references before testing, validate XML names against the XSD. |

## Requirements

- Windows (the Modding Kit automation uses PowerShell + UI Automation)
- [Claude Code](https://claude.com/claude-code)
- Mount & Blade II: Bannerlord and the **Bannerlord Modding Kit**
- [Blender](https://www.blender.org/) 4.x
- Python 3.10+ (for the query and sprite scripts, and the editor bridge's MCP server)
- .NET SDK 6+ (only to build the editor bridge)
- Optional: Substance Painter (texturing)

## Install

In Claude Code:

```
/plugin marketplace add gupolicarpo/bannerlord-ai-skills
/plugin install bannerlord-modding@bannerlord-modding
```

### Install from the zip

1. Unzip the package anywhere (for example `C:\Tools\bannerlord-ai-skills`). Make sure the hidden `.claude-plugin`
   folder came along.
2. In Claude Code, add the unzipped folder as a local plugin source and install it:

   ```
   /plugin marketplace add C:\Tools\bannerlord-ai-skills
   /plugin install bannerlord-modding@bannerlord-modding
   ```

3. Restart Claude Code.

Install it as a plugin: do not just copy `skills/` into `.claude/skills`. The skills find their scripts and the editor
bridge through `${CLAUDE_PLUGIN_ROOT}`, which Claude Code sets only for installed plugins, and the editor tools
(`bannerlord-editor` MCP server) come only with the plugin.

Optional, for scene-editor control and one-step reimport: install the editor bridge once, with the game and the Kit closed
(needs the .NET SDK):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File editor-bridge/install.ps1
```

## Configure

Set these environment variables (or tell the assistant the values in your project's `CLAUDE.md`):

| Variable | Meaning | Default |
|---|---|---|
| `BANNERLORD_DIR` | Game install folder | `C:\Program Files (x86)\Steam\steamapps\common\Mount & Blade II Bannerlord` |
| `BL_MODULE` | Your module's folder name under `Modules` | (required) |
| `BLENDER_EXE` | Blender executable | `blender` on PATH |
| `BL_WORK_DIR` | Scratch folder for exports, renders and reports | (required) |

## Usage examples

- "Check this armor and export it for the Kit" (Blender file open or path given)
- "Send this model to the Kit and make the material"
- "Bake Bannerlord textures for this mesh"
- "Does the item `my_sword_t3` exist in the game?"
- "Set up a new creature skeleton with physics capsules"

## Safety rules the skills follow

- Never write into the game's `Modules` folder while the game is running (the DLL is locked) or while the
  Modding Kit is open (writing assets with the editor open freezes it).
- Script output goes to `BL_WORK_DIR` until you confirm.
- Source `.blend` files are never overwritten by the export scripts.
- "It compiles" is not "it was tested in game": you test in the game.

## Status

These skills come from real use on a large mod. The Blender and query parts are the most tested. The Kit UI
automation depends on the Kit's window layout and may need adjustment for other Kit versions.

## License

MIT
