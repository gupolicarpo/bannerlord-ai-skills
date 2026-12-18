# Mesh and texture import, material and packages

Sources: official moddocs (Asset Naming Conventions, Adding & Overriding Assets, Material Editor) and reverse
engineering of the Kit. The Kit steps are manual unless you use the automation scripts; you guide and verify.

## Module folders

| Folder | What it is | Who writes |
|---|---|---|
| `AssetSources\` | sources: FBX, PNG, PSD | you/the user, **with the Kit closed** |
| `Assets\` | editable `.tpac` (asset metadata only) | only the Kit |
| `RuntimeDataCache\` | `<GUID>.rdc` with converted pixels and geometry | only the Kit (can be deleted; slow to regenerate) |
| `AssetPackages\`, `EmAssetPackages\` | read-only packages for the player and for the editor | the Kit, on publish or pack |

- Moving an asset between modules = `.tpac` + the `.rdc` with the same GUID (bytes 8..24 of the tpac,
  `uuid.UUID(bytes_le=...)`).
- A module with an `Assets` folder loads from it. A loose `.tpac` dropped into some module's `AssetPackages` is not loaded.
- Packing: an imported asset is packed automatically; an asset pipeline needs no pack step. `publish`/`publish_for_em`
  only generate a new full version after a big update, and the user decides to run them (they process all modules).

## Names the importer understands (official doc)

- LOD: `name.lod1`, `name.lod2`... (or `name_lod1` if the program rejects dots). Meshes in one file with the same base
  name become one MetaMesh.
- Submeshes: the import splits by material and numbers `name.1`, `name.2`.
- Collision: prefix `bo_` (`bo_capsule...`, `bo_sphere...`, `bo_composite...` with children).
- Skeleton: name of the root node; bones end in unique indices `_0`, `_1`... starting at zero. `_notused` in the skeleton
  name = import only a skinned mesh or an animation, without creating a new skeleton.
- Textures: `_d` albedo, `_n` normal, `_s` specular, `_h` height. The suffix selects compression and fills the slot.
- **The import does not create a material.** The FBX references a name; the material with that name is created by hand.

## Order for a new asset

1. Geometry and FBX: `bannerlord-art` skill (rotation: the game uses the raw mesh and ignores object rotation).
2. Textures: `bannerlord-texturing` skill.
3. With the Kit **closed**: copy the FBX and PNGs to `Modules\<BL_MODULE>\AssetSources\<folder>\`. Never write there with
   the Kit open: the editor freezes.
4. The user opens the Kit, Resource Browser, enters the module folder and imports the FBX and textures (or use
   `kit_import.ps1`). The import creates the `.tpac` in `Assets\` and the `.rdc`.
5. Material: right click > Create > Material, with the exact name the FBX uses. Shader `pbr_metallic`, slots Diffuse 1 =
   `_d`, Normal = `_n`, Specular = `_s`; `use_specular` on; Vertex Layout with Bump Map, and Skinning if the mesh is
   skinned (REQUIRED for mounts/creatures: without it the mesh is stiff in game; check the string 'skinning' in the
   material tpac; `kit_material.ps1 -Skinning`). Details: `bannerlord-texturing` skill.
6. Check in the Model Viewer or a scene. Then the user saves (Ctrl+S) and you check what changed on disk.
7. There is no pack step: the asset is packed automatically. `publish` only for a new full version, by the user.

## Reimport

The Kit watches `AssetSources` (`rglResource_modification_checker`; `delay_time_of_auto_reimport = 2.0` in
`editor_config.txt`). A source newer than the asset triggers a reimport. With the Kit closed, the change is noticed on
opening. An asset that does not exist yet needs its first import through the Resource Browser (see
`reverse-engineering.md`).

## Pitfalls that were expensive

- A `_d` texture imported alone, with no material using it: on next open the module hits an assert saying the texture
  has no material. Every imported texture needs a material.
- A prefab or asset with the same name as a vanilla one overrides the vanilla, because the last loaded module wins. Always
  use your own prefix.
- Nested prefabs only load from `<Module>\AssetPackages\nested_prefabs_packed.xml`. After any edit run
  `pack_nested_prefabs <Module>` in the Kit console; forgetting it causes a NRE. `EmAssetPackages` and `AssetPackages`
  must stay equal.
- If your build copies the repo module over the game module, edits made only in the game folder are lost. Edit the source
  module and check the disk after the build.
- `GetFirstMesh().SetMaterial()` in code changes the shared prefab; `Material.GetFromResource` never returns null (it
  returns a default material).
- Setting `ModuleCategory` on a third-party module makes the Kit validate hundreds of duplicate tpacs.
- A purchased weapon pack often comes with rotation -90/180 and scale 0.01: apply the transform before export.
