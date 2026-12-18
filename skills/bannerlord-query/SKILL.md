---
name: bannerlord-query
description: Read-only queries over the installed Bannerlord files (the game's Modules folder) with a ready-made script instead of rewriting inline Python. Use whenever you need to know if a name or string exists in a module or game DLL, find or list elements in ModuleData XML (Item, NPCCharacter, Settlement, Kingdom, by type, id or regex), list modules with version and dependencies, locate files inside a module, or compare an installed module with a release copy or backup. Also REQUIRED before asking the user to test after adding, restoring or renaming items - bl_refcheck.py checks crafted-weapon pieces in templates, meshes in tpac files and equipment references. Covers requests like "does this item exist in the game?", "does the DLL have this method?", "what is the id of this lord?", "what changed compared with the release?", even without naming the script. Also validates new XML against the game XSD (check_xml_names.py, check_xml_attrs.py). Not for editing game files or the mod's source code (use Grep in the repository).
---

# Querying the Bannerlord files

One script reads the game folder and returns only the result. Before writing `python -c` or a heredoc to open a DLL or
a game XML, use it: it already handles paths, encodings and output limits.

```bash
python "${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-query/scripts/bl_query.py" <subcommand> ...
```

The script never writes anything. The game folder comes from `--game-dir`, then the `BANNERLORD_DIR` environment
variable, then the default Steam path.

## Target

Almost every subcommand takes a target:

- a module name (`MyModule`), case-insensitive; a wrong name lists the closest ones
- `'*'` for all modules (single quotes in the shell)
- `bin` for the game's own DLLs in `bin\Win64_Shipping_Client`
- a file or folder path

## Subcommands

| Question | Command |
|---|---|
| Does this string or name exist in the DLL? | `strings <target> <term>... [--dll GLOB] [--all-dlls] [-i]` |
| Which XML elements match this? | `xml <target> [--file GLOB] [--tag T] [--attr NAME=VALUE]... [--id V] [--contains] [--grep REGEX] [--fields a,b] [--full] [--limit 20]` |
| What files does the module have? | `files <target> [--glob PAT] [--limit 50]` |
| Which modules exist, with version, DLLs and dependencies? | `modules [text]` |
| What differs between two copies of a module? | `compare <A> <B> [--file GLOB]` |

`--json` on any of them returns one JSON object instead of text.

## Reading the result

- **`strings` counts in two encodings.** `utf8` finds method, type and field names; `utf16` finds quoted text in C#
  code, which .NET stores as UTF-16. Searching only ASCII (as inline code used to) reports "absent" for text that
  exists. A term is absent only when both counts are zero.
- **`strings` with a module name** looks at the module's own DLLs and skips libraries (Harmony, System, TaleWorlds).
  With `bin`, `--dll` or `--all-dlls` is required.
- **`xml`** ignores case in tag and attribute names (`Type`, `type`), but values are exact unless you use
  `--contains` or `-i`. `--attr NAME` alone means "the attribute exists". Each result is `file:line`.
- **A broken XML file** goes into `skipped` with the reason and is still scanned by regex; those results are marked
  `[regex-fallback]` and need checking.
- **Limit:** output stops at `--limit` and ends with `... N more`. Refine the filter before raising the limit;
  `--fields` keeps each line short and `--full` cuts the element at 3000 characters.
- **Exit code:** 0 found, 1 nothing found, 2 usage or environment error. `compare` returns 0 when it finds differences.

## Examples

```bash
bl_query.py strings MyModule --dll MyModule.dll SomeClassName some_method
bl_query.py strings bin --dll TaleWorlds.MountAndBlade.dll SpawnTroop
bl_query.py xml MyModule --tag Item --attr type=HandArmor --fields id,name --limit 10
bl_query.py xml MyModule --file lords.xml --tag NPCCharacter --id my_lord_id --full
bl_query.py xml '*' --tag Settlement --grep "Town1|Town2" --fields id,name,culture
bl_query.py compare MyModule "<path to a backup copy of the module>" --file "ModuleData/*.xml"
```

## Before asking for a test: items added, restored or renamed

Whenever items are added, restored (backup restore) or renamed in the game, run the checker BEFORE telling the user
they can test. It checks the whole chain the game resolves on load, in the active modules (`--mods A,B`, or the
`BL_MODULES` environment variable, or the modules ticked in the launcher):

```bash
python "${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-query/scripts/bl_refcheck.py" --items "<regex of the ids>" [--no-assets]
```

- item or piece defined only once; `Item.<id>` references from troops, lords and equipment sets point to an item that exists;
- crafted weapon: each `<Piece>` exists, is in the `UsablePiece` list of its own `crafting_template` (XML or XSLT) and
  in some `AvailablePiece` (Weapon_descriptions). A miss here gives a NRE in `ItemObject.Deserialize` on load (typical
  after a restore that forgot the pieces in the XSLT files);
- meshes (`mesh=`, `holster_mesh=` etc.) exist as text in some `.tpac` of the folder the game loads (`Assets` if it
  exists, else `AssetPackages`). It scans GBs of tpac: about 5 min for ~190 meshes. `--no-assets` skips that part.

It does not check materials or textures inside the tpac. After a backup restore, also check that the XSLT files
(`Crafting_templates.xslt`, `Weapon_descriptions.xslt`) came back together with the item XML. Exit 0 = ok, 1 = problem.

## XML names and attributes against the XSD

New ModuleData XML may only use element and attribute names from the game's XSD (`<BANNERLORD_DIR>/XmlSchemas`):
a wrong name is a KeyNotFoundException or NRE at campaign start. Run these BEFORE opening the game:

```bash
python -P "${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-query/scripts/check_xml_names.py" "<BANNERLORD_DIR>/Modules/<BL_MODULE>"
python -P "${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-query/scripts/check_xml_attrs.py" <xml> <xsd> [id-regex]
```

## Safety rules

- This skill only reads. Never write into the game's Modules folder while the game is running (DLL locked) or while
  the Modding Kit is open (writing assets with the editor open freezes it).

## When the script does not cover it

PE headers of a DLL, GUID search in bytes, images and crash dumps in JSON are out of scope. If the same query outside
the script comes up a third time, add a subcommand or option to `bl_query.py` and a case to `test_bl_query.py`
instead of rewriting inline code.
