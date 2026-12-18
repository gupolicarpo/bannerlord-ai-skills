r"""Item reference check over the game's Modules folder (read-only).

For the items whose id matches --items (regex), checks the whole chain the game resolves on load:
  1. Item/CraftedItem/CraftingPiece defined (unique id across the active modules);
  2. CraftedItem: each <Piece> exists as a CraftingPiece, is in the UsablePiece list of its own crafting_template
     (XML or XSLT) and in some WeaponDescription AvailablePiece; otherwise the game throws a NRE in ItemObject.Deserialize;
  3. meshes (mesh=, holster_mesh=, etc. of the item and its pieces) exist as text in some .tpac of the active modules
     (the Assets folder if it exists, else AssetPackages/EmAssetPackages - the folder the game loads);
  4. Item.<id> references in troops, lords and equipment sets point to a defined item.

Usage: python bl_refcheck.py --items "my_sword" [--mods MyModule,OtherModule,...] [--no-assets]
Without --mods: the modules ticked in the launcher (LauncherData.xml), or the list in env BL_MODULES (comma separated).
Exit: 0 all ok, 1 problem found, 2 usage error.
Game folder: env BANNERLORD_DIR (default: the Steam install path).
"""
import argparse, os, re, sys
from collections import defaultdict

GAME = os.environ.get("BANNERLORD_DIR", r"C:\Program Files (x86)\Steam\steamapps\common\Mount & Blade II Bannerlord")
MODS = os.path.join(GAME, "Modules")
LAUNCHER = os.path.join(os.path.expanduser("~"), "Documents", "Mount and Blade II Bannerlord", "Configs", "LauncherData.xml")
VANILLA = {"native", "sandboxcore", "sandbox", "storymode", "custombattle", "birthanddeath", "multiplayer", "navaldlc"}
MESH_ATTRS = ("mesh", "holster_mesh", "holster_mesh_with_weapon", "flying_mesh", "body_mesh", "item_holster")


def active_mods():
    # 1st: env BL_MODULES (comma separated); else the modules ticked in the launcher
    env = os.environ.get("BL_MODULES")
    if env:
        print("module list: env BL_MODULES")
        return [x.strip() for x in env.split(",") if x.strip()]
    t = open(LAUNCHER, encoding="utf-8", errors="ignore").read()
    print("module list: LauncherData.xml")
    out = []
    for blk in re.findall(r"<UserModData>(.*?)</UserModData>", t, re.S):
        mid = re.search(r"<Id>([^<]+)</Id>", blk)
        if mid and "<IsSelected>true</IsSelected>" in blk:
            out.append(mid.group(1).strip())
    return out


def mod_dir(mid):
    # the Id in SubModule.xml may differ from the folder name
    for d in os.listdir(MODS):
        sm = os.path.join(MODS, d, "SubModule.xml")
        if d.lower() == mid.lower():
            return os.path.join(MODS, d)
        if os.path.exists(sm) and re.search(r'<Id\s+value="%s"' % re.escape(mid), open(sm, encoding="utf-8", errors="ignore").read(), re.I):
            return os.path.join(MODS, d)
    return None


def xml_files(md):
    for dp, dn, fn in os.walk(os.path.join(md, "ModuleData")):
        for f in fn:
            if f.lower().endswith((".xml", ".xslt")):
                yield os.path.join(dp, f)


def attrs(tag_text):
    return {k.lower(): v for k, v in re.findall(r'([\w:]+)\s*=\s*"([^"]*)"', tag_text)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", required=True, help="regex of the item/piece ids to check")
    ap.add_argument("--mods", help="comma-separated module Ids (default: launcher)")
    ap.add_argument("--no-assets", action="store_true", help="skip the mesh search in the .tpac files")
    a = ap.parse_args()
    rx = re.compile(a.items, re.I)
    ids = [m.strip() for m in a.mods.split(",")] if a.mods else active_mods()
    dirs = []
    for i in ids:
        d = mod_dir(i)
        if d:
            dirs.append(d)
        else:
            print("module not found:", i)
    print("modules:", len(dirs))

    items = defaultdict(list)     # id -> [(file, attrs, body)]
    pieces = defaultdict(list)
    usable = defaultdict(set)     # template -> pieces (XML and XSLT)
    usable_any = set(); available = set()
    eqrefs = defaultdict(set)     # id -> files that reference it
    for d in dirs:
        for p in xml_files(d):
            t = open(p, encoding="utf-8", errors="ignore").read()
            rel = os.path.relpath(p, MODS)
            for m in re.finditer(r"<(Item|CraftedItem)\b([^>]*?)/>|<(Item|CraftedItem)\b([^>]*)>(.*?)</\3>", t, re.S):
                at = attrs(m.group(2) if m.group(1) else m.group(4)); body = m.group(5) or ""
                if "id" in at:
                    items[at["id"]].append((rel, m.group(1) or m.group(3), at, body))
            for m in re.finditer(r"<CraftingPiece\b([^>]*)>", t):
                at = attrs(m.group(1))
                if "id" in at:
                    pieces[at["id"]].append((rel, at))
            # UsablePiece per template: XML (<CraftingTemplate id=..>) e XSLT (match="CraftingTemplate[@id='X']...")
            for m in re.finditer(r"""<CraftingTemplate\b[^>]*\bid="([^"]+)"(.*?)</CraftingTemplate>|CraftingTemplate\[@id='([^']+)'\][^"]*"\s*>(.*?)</xsl:template>""", t, re.S):
                tid = m.group(1) or m.group(3); body = m.group(2) or m.group(4)
                for pid in re.findall(r'UsablePiece\s+piece_id="([^"]+)"', body):
                    usable[tid].add(pid)
            usable_any.update(re.findall(r'UsablePiece\s+piece_id="([^"]+)"', t))
            available.update(re.findall(r'AvailablePiece\s+id="([^"]+)"', t))
            for iid in re.findall(r'\bid="Item\.([^"]+)"', t):
                eqrefs[iid].add(rel)

    probs = []
    meshes = defaultdict(set)     # mesh -> who uses it
    tgt_items = [i for i in items if rx.search(i)]
    tgt_pieces = set(p for p in pieces if rx.search(p))
    for iid in tgt_items:
        defs = items[iid]
        if len(defs) > 1:
            probs.append(f"duplicate item {iid}: " + ", ".join(x[0] for x in defs))
        rel, kind, at, body = defs[-1]
        for k in MESH_ATTRS:
            if at.get(k):
                meshes[at[k]].add(iid)
        if kind == "CraftedItem":
            tpl = at.get("crafting_template", "")
            for pid in re.findall(r'<Piece\s+id="([^"]+)"', body):
                tgt_pieces.add(pid)
                if pid not in pieces:
                    probs.append(f"{iid}: piece {pid} does not exist as a CraftingPiece")
                elif tpl in usable and pid not in usable[tpl]:
                    probs.append(f"{iid}: piece {pid} is not in template {tpl} (Crafting_templates) -> NRE on load")
                elif pid not in usable_any:
                    probs.append(f"{iid}: piece {pid} is not in any UsablePiece")
                if pid not in available:
                    probs.append(f"{iid}: piece {pid} is not in any AvailablePiece (Weapon_descriptions)")
    for pid in tgt_pieces:
        for rel, at in pieces.get(pid, []):
            for k in MESH_ATTRS:
                if at.get(k):
                    meshes[at[k]].add(pid)
    for iid, files in eqrefs.items():
        if rx.search(iid) and iid not in items:
            probs.append(f"Item.{iid} referenced but not defined: " + ", ".join(sorted(files)[:3]))
    print(f"target items: {len(tgt_items)} | pieces: {len(tgt_pieces)} | meshes: {len(meshes)} | equipment refs: "
          f"{sum(1 for i in eqrefs if rx.search(i))}")

    if not a.no_assets and meshes:
        left = set(meshes)
        order = sorted(dirs, key=lambda d: os.path.basename(d).lower() in VANILLA)
        for d in order:
            if not left:
                break
            roots = [os.path.join(d, "Assets")] if os.path.isdir(os.path.join(d, "Assets")) else \
                [os.path.join(d, "AssetPackages"), os.path.join(d, "EmAssetPackages")]
            for r in roots:
                for dp, dn, fn in os.walk(r):
                    for f in fn:
                        if not f.lower().endswith(".tpac") or not left:
                            continue
                        b = open(os.path.join(dp, f), "rb").read()
                        pat = re.compile(b"(?<![A-Za-z0-9_])(" + b"|".join(re.escape(x.encode()) for x in sorted(left, key=len, reverse=True)) + b")(?![A-Za-z0-9_])")
                        for hit in set(pat.findall(b)):
                            left.discard(hit.decode())
        for ms in sorted(left):
            probs.append(f"mesh {ms} not found in any loaded .tpac (used by {', '.join(sorted(meshes[ms])[:3])})")

    for p in probs:
        print("PROBLEM", p)
    print("OK" if not probs else f"{len(probs)} problem(s)")
    return 1 if probs else 0


if __name__ == "__main__":
    sys.exit(main())
