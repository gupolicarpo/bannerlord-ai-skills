# GUI icons and sprites

Sources: decompilation of `TaleWorlds.TwoDimension.SpriteSheetGenerator`, plus lint runs on real modules.

## How an icon reaches the game

1. PNG in `<Module>\GUI\SpriteParts\<category>\...\<name>.png`. Only PNG counts: jpg is ignored without warning.
2. The SpriteSheetGenerator builds the sheets (`<Module>\AssetSources\GauntletUI\<category>_<N>.png`) and writes
   `<Module>\GUI\<Module>SpriteData.xml`. It is 100% managed, does not need the Kit and **does not create tpac or rdc**.
3. The **Kit** creates `Assets\GauntletUI\<sheet>_tex.tpac` (about 500 bytes, registry only) and the `.rdc` when it
   reimports the sheets: by opening the Kit, or through the Resource Browser.
4. **Players only receive the icon if the module's `AssetPackages` is packed again.** A loose sheet and the editor's
   SpriteData work on the author's machine and fail on a player's.

## AlwaysLoad (blank sprite on a mod screen)

A mod screen needs `<AlwaysLoad />` on the SpriteData category; without it the sprite is blank. The generator **does not
remove** the flag. It writes AlwaysLoad **only** for categories listed with `<AlwaysLoad/>` in
`<Module>\GUI\SpriteParts\Config.xml`. A category with no Config entry comes out without the flag, which is why SpriteData
seemed to "lose" AlwaysLoad. Real causes, read in the code:

- Config in the wrong place. The right path is `GUI\SpriteParts\Config.xml` (a `GUI\Config.xml` is ignored).
- `<?xml ...?>` or a comment before the root: the generator reads `FirstChild` and sees no category.
- Repeated Name or a missing attribute: the exception is swallowed and ALL configs of the module are cleared.

Working format:

```xml
<Config>
  <SpriteCategory Name="ui_my_overhaul"><AlwaysLoad/></SpriteCategory>
</Config>
```

Permanent fix: every category in the Config with `<AlwaysLoad/>`.

## Tools

```bash
python "${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-kit/scripts/lint_sprites.py" "<module folder>"
python "${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-kit/scripts/build_sprites.py" "<module folder>" [--name <Module>] [--apply]
```

- The lint is read-only: Config in place and format, category without AlwaysLoad, ignored jpg, PNG with uppercase,
  sprite that exists in SpriteParts and is missing from SpriteData (SpriteData is stale).
- The build runs the generator on a temporary copy. This matters because, in Engine mode, the generator **empties the
  whole `AssetSources\GauntletUI`** before writing. It shows what would change and copies only with `--apply`: it refuses
  if the game or Kit is open and the target is the game folder, backs up to `_sprite_backup_<date>\` and runs the lint at
  the end. For a repo folder named `_Module`, pass `--name`.
- On the command line the generator ends with `ReadKey` and always exits with code 0. The build sends Enter and judges
  by what was written.

## Module fonts

`GUI\Fonts\*.fnt` with the atlas as a SpritePart in a category with AlwaysLoad. The atlas comes from
`TaleWorlds.GauntletUI.FontAtlas.exe` (native; options `-font -o -atlassize -size -padding -range -mode
sdf|msdf|combined`).
