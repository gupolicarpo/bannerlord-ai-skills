#!/usr/bin/env python3
"""lint_sprites.py <module folder> [--json]

Read-only. Checks <module>\\GUI\\SpriteParts against what TaleWorlds.TwoDimension.SpriteSheetGenerator
expects, and against the generated <module>\\GUI\\*SpriteData.xml.
Exit 1 when there are errors.
"""
import argparse
import glob
import json
import os
import sys
import xml.etree.ElementTree as ET


def lint(module):
    errors, warns, info = [], [], []
    gui = os.path.join(module, "GUI")
    parts = os.path.join(gui, "SpriteParts")
    if not os.path.isdir(parts):
        errors.append(f"no GUI\\SpriteParts folder in {module}")
        return dict(module=module, errors=errors, warnings=warns, info=info)

    # ---- files ----
    cats = {}  # category -> set of sprite names (relative, '/' separated, no .png)
    odd_case, odd_space, ignored = [], [], []
    for root, _dirs, files in os.walk(parts):
        for f in files:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, parts).replace("\\", "/")
            low = f.lower()
            if rel.lower() == "config.xml":
                continue
            if low.endswith(".png"):
                segs = rel.split("/")
                cat = segs[0] if len(segs) > 1 else "Default"
                inner = "/".join(segs[1:]) if len(segs) > 1 else rel
                cats.setdefault(cat, set()).add(inner[:-4])
                if f != low:
                    odd_case.append(rel)
                if " " in f:
                    odd_space.append(rel)
                if len(rel.split("/")) > 5:
                    warns.append(f"folder depth too high (generator max 8): {rel}")
            elif low.endswith(".xml"):
                pass  # NineRegionSprite descriptor
            else:
                ignored.append(rel)
    if ignored:
        warns.append(f"{len(ignored)} non-PNG/non-XML file(s) ignored by the generator, e.g. {ignored[:5]}")
    if odd_case:
        warns.append(f"{len(odd_case)} PNG name(s) not lowercase, e.g. {odd_case[:5]}")
    if odd_space:
        warns.append(f"{len(odd_space)} PNG name(s) with spaces, e.g. {odd_space[:5]}")

    # ---- Config.xml ----
    cfg_path = os.path.join(parts, "Config.xml")
    wrong_cfg = os.path.join(gui, "Config.xml")
    configs = {}  # name -> dict(alwaysload=bool)
    if os.path.isfile(wrong_cfg):
        msg = "Config.xml found at GUI\\Config.xml: the generator ignores it (must be GUI\\SpriteParts\\Config.xml)"
        (warns if os.path.isfile(cfg_path) else errors).append(msg)
    if not os.path.isfile(cfg_path):
        warns.append("GUI\\SpriteParts\\Config.xml missing: no category gets AlwaysLoad")
    else:
        raw = open(cfg_path, "rb").read()
        if raw.startswith(b"\xef\xbb\xbf"):
            raw = raw[3:]
        stripped = raw.lstrip()
        if stripped.startswith(b"<?xml"):
            errors.append("Config.xml starts with an <?xml?> declaration: generator reads FirstChild "
                          "(the declaration) and loads NO config")
        elif stripped.startswith(b"<!--"):
            errors.append("Config.xml has a comment before the root element: generator reads FirstChild "
                          "(the comment) and loads NO config")
        try:
            tree = ET.fromstring(raw)
            for ch in list(tree):
                if not isinstance(ch.tag, str):
                    continue
                name = ch.get("Name")
                if name is None:
                    errors.append(f"Config.xml: <{ch.tag}> without Name attribute (generator clears ALL configs)")
                    continue
                if name in configs:
                    errors.append(f"Config.xml: duplicate Name '{name}' (generator clears ALL configs)")
                    continue
                flags = [c.tag for c in ch if isinstance(c.tag, str)]
                for c in ch:
                    if isinstance(c.tag, str) and c.tag == "EdgeSize":
                        try:
                            int(c.get("Value"))
                        except Exception:
                            errors.append(f"Config.xml: bad EdgeSize Value in '{name}' (clears ALL configs)")
                configs[name] = dict(alwaysload="AlwaysLoad" in flags)
        except ET.ParseError as e:
            errors.append(f"Config.xml is not valid XML: {e}")

    cfg_lower = {n.lower(): n for n in configs}
    for cat in sorted(cats):
        if cat in configs:
            if not configs[cat]["alwaysload"]:
                warns.append(f"category '{cat}': Config entry has no <AlwaysLoad/>")
        elif cat.lower() in cfg_lower:
            warns.append(f"category '{cat}': Config has '{cfg_lower[cat.lower()]}' (case differs, generator is case-sensitive)")
        else:
            warns.append(f"category '{cat}': no entry in Config.xml (no AlwaysLoad)")
    for n in sorted(configs):
        if n not in cats:
            warns.append(f"Config.xml entry '{n}' has no folder with PNGs (ignored)")

    # ---- generated SpriteData ----
    sd_files = sorted(glob.glob(os.path.join(gui, "*SpriteData.xml")))
    if not sd_files:
        warns.append("no GUI\\*SpriteData.xml found: not generated yet")
    for sd in sd_files:
        label = os.path.basename(sd)
        try:
            t = ET.parse(sd).getroot()
        except ET.ParseError as e:
            errors.append(f"{label}: invalid XML: {e}")
            continue
        sd_cats = {}
        for c in t.iter("SpriteCategory"):
            n = c.findtext("Name") or c.get("Name")
            sd_cats[n] = c.find("AlwaysLoad") is not None
        sd_parts = {}
        for p in t.iter("SpritePart"):
            sd_parts.setdefault(p.findtext("CategoryName") or p.get("CategoryName"), set()).add(
                (p.findtext("Name") or p.get("Name") or "").replace("\\", "/"))
        info.append(f"{label}: categories={len(sd_cats)} alwaysload={sorted(k for k, v in sd_cats.items() if v)}")
        for cat in sorted(cats):
            if cat not in sd_cats:
                warns.append(f"{label}: category '{cat}' missing (stale, regenerate)")
                continue
            if cat in configs and configs[cat]["alwaysload"] and not sd_cats[cat]:
                warns.append(f"{label}: category '{cat}' is AlwaysLoad in Config but not in SpriteData (regenerate)")
            missing = sorted(cats[cat] - sd_parts.get(cat, set()))
            if missing:
                warns.append(f"{label}: {len(missing)} sprite(s) of '{cat}' missing from SpriteData, e.g. {missing[:5]}")
        extra = sorted(set(sd_cats) - set(cats))
        if extra:
            info.append(f"{label}: categories in SpriteData with no SpriteParts folder: {extra}")
    return dict(module=module, errors=errors, warnings=warns, info=info)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("module")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = lint(os.path.abspath(a.module))
    if a.json:
        print(json.dumps(r, indent=2, ensure_ascii=False))
    else:
        print(f"== {r['module']}")
        for k, tag in (("errors", "ERROR"), ("warnings", "WARN "), ("info", "info ")):
            for m in r[k]:
                print(f"{tag} {m}")
        print(f"-- {len(r['errors'])} error(s), {len(r['warnings'])} warning(s)")
    return 1 if r["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
