---
name: bannerlord-texturing
description: Textures and shading for Bannerlord mod assets, up to the _d/_s/_n maps the Modding Kit imports. Use when the user mentions texturing, painting, baking, Substance Painter, a Bannerlord export preset, diffuse/normal/specular maps, PBR, metallic/roughness/glossiness, AO, material or the pbr_metallic shader, glow/emissive, transparency or alpha test, or texturing inside Blender through the Blender MCP, even without saying "texture". Geometry, weights, LODs and FBX export belong to bannerlord-art; Kit import and engine material belong to bannerlord-kit.
---

# Textures and shading for Bannerlord

Work one step at a time. Safety rules:

- Never write into the game's Modules folder while the Modding Kit is open (writing assets with the editor open
  freezes it) or while the game is running.
- Keep script output (bakes, exports) in `BL_WORK_DIR`, outside the game folder, until the user confirms.
- Never overwrite the user's original `.blend`: bake on a copy.

Two paths lead to the same destination. Ask which one the user is using if it is not clear:

- **Substance Painter** (their own painting, exported with a Bannerlord preset): section "Substance path".
- **Blender** (material built or painted in Blender, including by you through the Blender MCP): section "Blender path".

## The destination: what the Kit expects

Source: the official Material Editor doc (`moddocs.bannerlord.com/editor/resource-editors/material_editor/`).
Shader for new content: **`pbr_metallic`** (`pbr_shading` is legacy; do not use).

| File | Material slot | Content | Color space |
|---|---|---|---|
| `<name>_d.png` | Diffuse 1 (Albedo) | RGB = base color. Alpha = cutout when the material has `alpha_test` | sRGB |
| `<name>_s.png` | Specular | **R = Metallic, G = Glossiness (1 - roughness), B = AO**, A = translucency, vegetation only | Non-Color |
| `<name>_n.png` | Normal | tangent-space normal, **DirectX** convention (green inverted relative to Blender) | Non-Color |
| `<name>_c.png` | Diffuse2Map | emissive; only with the `self_illumination` flag (brightness in Vector Arguments) | sRGB |

Why it matters: the Kit does not create a material on import. The FBX references a material name, and the modder
creates a material in the Kit with **the same name**. So the material name in Blender, the Substance Texture Set and
the texture prefix must be the same lowercase name. The `_d/_n/_s` suffixes make the Kit pick the right compression
and fill the slots by itself.

File rules: 8-bit PNG, side a power of 2 (512, 1024, 2048, 4096), lowercase name without spaces. Check `_s` by
measuring channels: textures of vanilla characters have R = 0 on skin, which is not metal; high R on cloth or leather
is a channel error.

## Substance path

The export presets live in the user's Substance 3D Painter folder (`assets/export-presets`). The `.spexp` format is
binary, so do not edit it. Pick by material:

- A "Bannerlord" preset: `_d`, `_s` and `_n` (common case).
- A glow variant: adds `$textureSet_c` (emissive). In the Kit: `self_illumination` flag + `_c` in Diffuse 2.
- A transparency variant: `_d` with alpha. In the Kit: `alpha_test` or alpha blend.
(If the user has no such preset, build one with channels: `_d` = BaseColor+alpha, `_s` = Metallic, Glossiness (1 - roughness), AO in R, G, B, `_n` = Normal DirectX.)

Steps you can guide but not execute, because Substance is manual:

1. The Texture Set must have the FBX material name, lowercase. Rename in Substance before exporting.
2. Export: preset above, 8-bit PNG, power-of-2 size, padding (dilation) on.
3. Output folder: outside the game (e.g. `<BL_WORK_DIR>/textures/<asset>/`). With the Kit closed, copy to
   `<BANNERLORD_DIR>/Modules/<BL_MODULE>/AssetSources/<asset folder>/`, next to the FBX.
4. After exporting, run the check (below) before talking about the Kit.

## Blender path

Two cases, each with its own tool:

- **The mesh already has PBR textures as files** (a downloaded or AI-generated pack: baseColor, metallic, roughness,
  normal, AO): use the converter of `bannerlord-art`, `bl_art.bannerlord_textures` /
  `${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-art/scripts/art_textures.py -- <mesh> <folder> [troop|lord]`.
  `art_armor.py` already calls that converter by itself. Suggested size: troop armor 1024x1024, lord armor
  2048x2048 (`--tier`).
- **The material was built or painted in Blender** (procedural nodes, masks, painting, no file per channel): bake with
  the script below. Use the same size per tier.

`${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-texturing/scripts/bake_bannerlord_maps.py` bakes any Principled BSDF
material to `_d/_s/_n` (and `_c` with `--glow`, alpha with `--alpha`). It turns AO into B, inverts roughness into
glossiness and flips the normal green to DirectX. It writes a JSON report with mean, min and max of each channel.

Headless, always on a copy of the `.blend`, because the user's open Blender does not receive code and the original
must not be overwritten:

```bash
"$BLENDER_EXE" -b --factory-startup "<copy.blend>" --python "${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-texturing/scripts/bake_bannerlord_maps.py" -- --object <mesh> --out "<folder outside the game, e.g. $BL_WORK_DIR/bake>" --size 2048
```

Inside an open Blender, through the MCP, call the `bake(...)` function of the same file. It returns the report and
restores the render engine, selection and active object. Read `references/blender-mcp.md` before using the MCP for the
first time. No Blender MCP server needs to be registered in Claude: `scripts/blender_exec.py` talks directly to the
Blender MCP extension through its socket (localhost:9876), and the user must turn the extension on.

What you can do through the MCP, with the user's Blender open and the bridge on: build and adjust materials (nodes,
image textures, metal masks, AO dirt), assign materials per face, rename materials to the Kit standard and run the
bake. Hand painting stays with the user. Before changing anything in their scene, say what will change.

## Check (both paths)

Before saying "ready for the Kit":

1. Names match: FBX material = texture prefix, all lowercase.
2. Sizes are powers of 2 and equal across `_d`, `_s` and `_n` of the same material.
3. `_s`: R near 0 where it is not metal; G varying (constant glossiness is usually forgotten roughness); B bright
   with dark corners (AO).
4. `_n`: mean near (128, 128, 255). If relief looks inverted in the Kit, green is in OpenGL convention.

The bake script's JSON report already carries these numbers. For Substance textures, measure with Python (Pillow).

## In the Kit

Creating the material, importing the textures and linking the slots is a Kit step: see the `bannerlord-kit` skill.
Summary to guide the user: shader `pbr_metallic`, `use_specular` always on, never `use_specular_from_diffuse`, Vertex
Layout with Bump Map (and Skinning if the mesh is skinned), `Normal Depth` well away from 0.

## What not to promise

- "Bake ok" is not "looks good in game": the user confirms that, in the Kit and in the game.
- The `_s` convention comes from the official doc and matches textures measured in vanilla assets. The Substance
  preset is binary and was not decoded channel by channel; if an exported `_s` contradicts the table, what the user
  sees in the Kit wins.
