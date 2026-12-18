#!/usr/bin/env python3
"""build_sprites.py <module folder> [--apply] [--exe <path>] [--name <ModuleName>]

Safe single-module sprite sheet generation. The real module is never touched unless --apply.

How: SpriteSheetGenerator is run with CollectionType=AllAvailableModules on a temp
<stage>\\Modules\\<ModuleName>\\ that only contains GUI\\SpriteParts (SingleModule would name the
output "GUISpriteData.xml" when pointed at GUI). The SpriteData file is named <ModuleName>SpriteData.xml,
where ModuleName = folder name of the staged module; so it is inferred from the existing GUI\\*SpriteData.xml
of the target (or the folder name) and can be forced with --name (needed for repo folders named _Module).
Engine mode writes <module>\\GUI\\<Name>SpriteData.xml and <module>\\AssetSources\\GauntletUI\\<category>_<N>.png.
"""
import argparse
import filecmp
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lint_sprites  # noqa: E402

DEFAULT_GAME = os.environ.get("BANNERLORD_DIR", r"C:\Program Files (x86)\Steam\steamapps\common\Mount & Blade II Bannerlord")
EXE_REL = r"bin\Win64_Shipping_wEditor\TaleWorlds.TwoDimension.SpriteSheetGenerator.exe"
PROCS = ["TaleWorlds.MountAndBlade.Launcher.exe", "Bannerlord.exe", "Bannerlord.Native.exe"]


def norm(p):
    return os.path.normcase(os.path.abspath(p))


def inside(path, parent):
    p, q = norm(path), norm(parent)
    return p == q or p.startswith(q + os.sep)


def running_procs():
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout.lower()
    except Exception:
        return ["<tasklist failed>"]
    return [p for p in PROCS if f'"{p.lower()}"' in out]


def categories_alwaysload(sd_path):
    t = ET.parse(sd_path).getroot()
    res = {}
    for c in t.iter("SpriteCategory"):
        res[c.findtext("Name") or c.get("Name")] = c.find("AlwaysLoad") is not None
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("module")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--exe")
    ap.add_argument("--name", help="SpriteData prefix / module name (default: inferred)")
    ap.add_argument("--game", default=DEFAULT_GAME)
    a = ap.parse_args()

    module = os.path.abspath(a.module)
    parts = os.path.join(module, "GUI", "SpriteParts")
    if not os.path.isdir(parts):
        sys.exit(f"ERROR: {parts} not found")
    exe = a.exe or os.path.join(a.game, EXE_REL)
    if not os.path.isfile(exe):
        sys.exit(f"ERROR: generator exe not found: {exe}")

    name = a.name
    if not name:
        sds = glob.glob(os.path.join(module, "GUI", "*SpriteData.xml"))
        if len(sds) == 1:
            name = os.path.basename(sds[0])[: -len("SpriteData.xml")]
        else:
            name = os.path.basename(module)
        if name.startswith("_") or not name:
            sys.exit("ERROR: cannot infer module name (folder is '%s'); pass --name" % os.path.basename(module))
    print(f"module: {module}\nname:   {name}  (-> GUI\\{name}SpriteData.xml)\nexe:    {exe}")

    stage = tempfile.mkdtemp(prefix="bl_sprites_")
    try:
        smod = os.path.join(stage, "Modules", name)
        shutil.copytree(parts, os.path.join(smod, "GUI", "SpriteParts"))
        r = subprocess.run(
            [exe, f"SourceDirectory={os.path.join(stage, 'Modules')}", "CollectionType=AllAvailableModules",
             "OutputType=Engine"],
            input=b"\n", capture_output=True, cwd=stage, timeout=600)
        out = r.stdout.decode("utf-8", "replace")
        errs = [l for l in out.splitlines() if "!!ERROR!!" in l or "Exception" in l or "Failed to load" in l
                or "too much folder depth" in l]
        for l in errs:
            print("generator:", l.strip())
        new_sd = os.path.join(smod, "GUI", f"{name}SpriteData.xml")
        new_sheets_dir = os.path.join(smod, "AssetSources", "GauntletUI")
        if not os.path.isfile(new_sd):
            print(out[-1500:])
            sys.exit("ERROR: generator produced no SpriteData (exit code is always 0; judged by files)")
        if any("Failed to load" in l or "!!ERROR!!" in l for l in errs):
            sys.exit("ERROR: generator reported a failure (see lines above); nothing copied")
        new_cats = categories_alwaysload(new_sd)
        sheets = sorted(os.listdir(new_sheets_dir)) if os.path.isdir(new_sheets_dir) else []
        print(f"generated: {len(new_cats)} categories, {len(sheets)} sheet PNG(s)")
        print("AlwaysLoad in generated SpriteData:", sorted(k for k, v in new_cats.items() if v))
        print("categories WITHOUT AlwaysLoad:", sorted(k for k, v in new_cats.items() if not v))

        # ---- plan ----
        tgt_sd = os.path.join(module, "GUI", f"{name}SpriteData.xml")
        tgt_sheets = os.path.join(module, "AssetSources", "GauntletUI")
        plan = []  # (action, src, dst)
        for src, dst in [(new_sd, tgt_sd)] + [(os.path.join(new_sheets_dir, s), os.path.join(tgt_sheets, s)) for s in sheets]:
            if not os.path.exists(dst):
                plan.append(("NEW", src, dst))
            elif filecmp.cmp(src, dst, shallow=False):
                plan.append(("SAME", src, dst))
            else:
                plan.append(("CHANGED", src, dst))
        stale = []
        if os.path.isdir(tgt_sheets):
            pat = re.compile(r"^(%s)_(\d+)\.png$" % "|".join(re.escape(c) for c in new_cats), re.I) if new_cats else None
            for f in sorted(os.listdir(tgt_sheets)):
                if pat and pat.match(f) and f not in sheets:
                    stale.append(os.path.join(tgt_sheets, f))
        print("\n== plan (%s)" % ("APPLY" if a.apply else "dry-run"))
        for act, _s, d in plan:
            print(f"  {act:8s} {os.path.relpath(d, module)}")
        for s in stale:
            print(f"  STALE    {os.path.relpath(s, module)}  (old sheet of a regenerated category; moved to backup on --apply)")
        other = [f for f in (os.listdir(tgt_sheets) if os.path.isdir(tgt_sheets) else [])
                 if os.path.join(tgt_sheets, f) not in stale and f not in sheets]
        if other:
            print(f"  untouched: {len(other)} other file(s) in AssetSources\\GauntletUI (generator itself would have deleted them)")

        if not a.apply:
            print("\ndry-run only. Use --apply to copy.")
            return 0

        # ---- guards ----
        if inside(module, a.game):
            procs = running_procs()
            if procs:
                sys.exit(f"REFUSED: target is inside the game folder and these are running: {procs}. Close game/Kit.")
        else:
            procs = running_procs()
            if procs:
                print(f"note: processes running ({procs}); target is outside the game folder, continuing")
        ts = time.strftime("%Y%m%d_%H%M%S")
        backup = os.path.join(module, f"_sprite_backup_{ts}")
        n = 0
        for act, s, d in plan:
            if act == "SAME":
                continue
            if act == "CHANGED":
                b = os.path.join(backup, os.path.relpath(d, module))
                os.makedirs(os.path.dirname(b), exist_ok=True)
                shutil.copy2(d, b)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copy2(s, d)
            n += 1
        for s in stale:
            b = os.path.join(backup, os.path.relpath(s, module))
            os.makedirs(os.path.dirname(b), exist_ok=True)
            shutil.move(s, b)
        print(f"\napplied: {n} file(s) copied, {len(stale)} stale sheet(s) moved; backup: "
              f"{backup if os.path.isdir(backup) else '(nothing overwritten)'}")
        print("\n== lint after apply")
        res = lint_sprites.lint(module)
        for k, tag in (("errors", "ERROR"), ("warnings", "WARN "), ("info", "info ")):
            for m in res[k]:
                print(f"{tag} {m}")
        print("\nREMINDER: the editor must reimport the PNGs (open the Kit, or Resource Browser > Reimport) "
              "to produce the tpac/rdc; players only get the icons after the module's AssetPackages are "
              "repacked/published.")
        return 1 if res["errors"] else 0
    finally:
        shutil.rmtree(stage, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
