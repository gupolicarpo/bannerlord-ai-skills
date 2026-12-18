"""Bannerlord art pipeline orchestrator (plain Python 3, runs OUTSIDE Blender). Per-asset manifest.json in the work dir.

Stages: a export | b textures | c copy to AssetSources | d kit_import (Kit UI automation) | e close Kit | f reimport.
  asset_pipeline.py --blend X.blend --object Y --module MyModule --folder F [--kind static|armor]
      [--textures DIR] [--stage a|b|c|d|e|f|all] [--dry-run] [--i-am-away] [--modules-root PATH]
Config (environment): BANNERLORD_DIR (game root), BL_MODULE (default for --module), BLENDER_EXE (default "blender"),
BL_WORK_DIR (work folder; default: next to the .blend), BL_EDITOR_MCP_CALL (editor console helper; default: the bundled editor-bridge/mcp_server/mcp_call.py when the
BLEditorBridge module is installed in the game).
'all' = a,b,c,d,e. 'f' is explicit only (always runs; forces a/b again). Stages already 'ok' in the manifest are skipped
unless --force. --dry-run prints every command and touches nothing (the manifest is not written either).
Needs numpy + Pillow for the texture checks. No publish stage on purpose.
"""
import argparse, hashlib, json, os, shlex, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
SK = os.path.abspath(os.path.join(HERE, "..", ".."))  # <plugin>/skills
KIT = os.path.join(SK, "bannerlord-kit", "scripts")
BAKE = os.path.join(SK, "bannerlord-texturing", "scripts", "bake_bannerlord_maps.py")
ARMOR = os.path.join(SK, "bannerlord-art", "scripts", "art_armor.py")
EXPORT_STATIC = os.path.join(HERE, "export_static_fbx.py")
BLENDER = os.environ.get("BLENDER_EXE", "blender")
GAME_DIR = os.environ.get("BANNERLORD_DIR", r"C:\Program Files (x86)\Steam\steamapps\common\Mount & Blade II Bannerlord")
GAME_MODULES = os.path.join(GAME_DIR, "Modules")
# Helper that sends a console command to the running Kit through the bundled editor bridge (editor-bridge/ in this
# plugin). Used only when the BLEditorBridge module is installed in the game, or when BL_EDITOR_MCP_CALL is set.
_BUNDLED_CALL = os.path.normpath(os.path.join(HERE, "..", "..", "..", "editor-bridge", "mcp_server", "mcp_call.py"))
MCP_CALL = os.environ.get("BL_EDITOR_MCP_CALL") or (
    _BUNDLED_CALL if os.path.isdir(os.path.join(GAME_MODULES, "BLEditorBridge")) and os.path.isfile(_BUNDLED_CALL) else "")
STAGES = ["a", "b", "c", "d", "e"]


class Fail(Exception):
    pass


class Ctx:
    pass


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def ps(script, *args):
    return ["powershell", "-NoProfile", "-File", os.path.join(KIT, script)] + [str(a) for a in args]


def run(c, cmd, label, timeout=900):
    """Run (or just print, in dry-run) a command. Returns (rc, output)."""
    shown = " ".join('"%s"' % x if (" " in x or "&" in x) else x for x in cmd)
    if c.dry:
        print("  DRY[%s] %s" % (label, shown))
        return 0, ""
    print("  RUN[%s] %s" % (label, shown))
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="replace")
        out, rc = (r.stdout or "") + (r.stderr or ""), r.returncode
    except subprocess.TimeoutExpired:
        out, rc = "TIMEOUT after %ss" % timeout, 124
    os.makedirs(os.path.join(c.work, "logs"), exist_ok=True)
    with open(os.path.join(c.work, "logs", label + ".log"), "w", encoding="utf-8") as f:
        f.write(out)
    tail = [l for l in out.strip().splitlines() if l.strip()][-3:]
    for l in tail:
        print("      | " + l[:200])
    return rc, out


def kit_running(c):
    if c.pretend_kit:
        return True
    q = ("Get-Process -Name Bannerlord,TaleWorlds.MountAndBlade.Launcher -ErrorAction SilentlyContinue | "
         "Where-Object { $_.Path -like '*Win64_Shipping_wEditor*' } | Select-Object -First 1 | ForEach-Object { $_.Id }")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", q], capture_output=True, text=True)
    return bool(r.stdout.strip())


def load_manifest(c):
    p = os.path.join(c.work, "manifest.json")
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {"asset": c.asset, "object": c.a.object, "module": c.a.module, "folder": c.a.folder, "kind": c.a.kind,
            "stages": {}, "copied": {}}


def save_manifest(c):
    if c.dry:
        return
    os.makedirs(c.work, exist_ok=True)
    with open(os.path.join(c.work, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(c.m, f, indent=1)


def expected_files(c):
    """(fbx list, texture list) as full paths: from the manifest outputs, else predicted from the asset name."""
    st = c.m["stages"]
    fbx = st.get("a", {}).get("fbx") or [os.path.join(c.work, "export", c.asset + ".fbx")]
    tex = st.get("b", {}).get("textures") or [os.path.join(c.work, "tex", c.asset + s + ".png") for s in ("_d", "_s", "_n")]
    return fbx, tex


# ---------------------------------------------------------------- stage a
def stage_a(c):
    src = os.path.join(c.work, "src", c.asset + ".blend")
    exp = os.path.join(c.work, "export")
    if c.dry:
        print("  DRY[copy] %s -> %s" % (c.a.blend, src))
    else:
        os.makedirs(os.path.dirname(src), exist_ok=True)
        os.makedirs(exp, exist_ok=True)
        shutil.copy2(c.a.blend, src)
    if c.a.kind == "armor":
        cmd = [c.a.blender, "-b", "--factory-startup", src, "--python", ARMOR, "--", "--mesh", c.a.object, "--out", exp]
        cmd += shlex.split(c.a.armor_args or "")
    else:
        cmd = [c.a.blender, "-b", "--factory-startup", src, "--python", EXPORT_STATIC, "--", "--object", c.a.object,
               "--out", exp, "--name", c.asset]
        if c.a.lods:
            cmd += ["--lods", c.a.lods]
    rc, out = run(c, cmd, "a_export", 900)
    if c.dry:
        return {}
    if rc != 0:
        raise Fail("export rc=%d" % rc)
    res = {"blend_copy": src, "kind": c.a.kind}
    if c.a.kind == "armor":
        line = next((l for l in out.splitlines() if l.startswith("ARMOR_OK")), None)
        if not line:
            raise Fail("ARMOR_OK not printed by art_armor.py")
        res["armor_report"] = line.split(None, 1)[1].strip()
        res["note"] = "armor report must be read by a human; rotation not auto-checked"
    else:
        line = next((l for l in out.splitlines() if l.startswith("EXPORT_REPORT_JSON ")), None)
        if not line:
            raise Fail("EXPORT_REPORT_JSON missing; see logs/a_export.log")
        rep = json.loads(line.split(" ", 1)[1])
        res["report"] = rep
        if not rep.get("rotation_zero"):
            raise Fail("re-imported FBX has rotation != 0: %s" % rep.get("objects"))
        o = rep["objects"][0]
        print("      rotation 0 ok; dims %s verts %s mats %s" % (o["dims"], o["verts"], o["materials"]))
    res["fbx"] = sorted(os.path.join(exp, f) for f in os.listdir(exp) if f.lower().endswith(".fbx"))
    if not res["fbx"]:
        raise Fail("no .fbx in " + exp)
    return res


# ---------------------------------------------------------------- stage b
def check_textures(c, d):
    import numpy as np
    from PIL import Image
    names = os.listdir(d)
    sizes, warns, means = {}, [], {}
    for suf in ("_d", "_s", "_n"):
        fn = c.asset + suf + ".png"
        if fn not in names:
            hit = [n for n in names if n.lower() == fn.lower()]
            raise Fail("texture %s missing in %s%s" % (fn, d, " (wrong case: %s)" % hit[0] if hit else ""))
        im = Image.open(os.path.join(d, fn))
        w, h = im.size
        if w & (w - 1) or h & (h - 1):
            raise Fail("%s is %dx%d: not power of two" % (fn, w, h))
        sizes[fn] = (w, h)
        if suf == "_s":
            arr = np.asarray(im.convert("RGBA")).reshape(-1, 4)
            means[fn] = [round(float(arr[:, i].mean()), 1) for i in range(4)]
            frac = float((arr[:, 0] > 128).mean())
            print("      %s channel means RGBA = %s ; R>128 on %.0f%% of pixels" % (fn, means[fn], frac * 100))
            if frac > 0.5:
                warns.append("%s: R (metallic) > 128 on %.0f%% of pixels: check channel packing (R metallic, G gloss, B AO)" % (fn, frac * 100))
    if len(set(sizes.values())) != 1:
        raise Fail("texture sizes differ: %s" % sizes)
    for w in warns:
        print("      WARN " + w)
    return {"sizes": {k: list(v) for k, v in sizes.items()}, "s_means": means, "warnings": warns}


def stage_b(c):
    tex = os.path.join(c.work, "tex")
    if c.a.textures:
        src = os.path.abspath(c.a.textures)
        print("  textures from %s" % src)
        if c.dry:
            print("  DRY[check+copy] %s_d/_s/_n.png -> %s" % (c.asset, tex))
            return {}
        res = check_textures(c, src)
        os.makedirs(tex, exist_ok=True)
        for suf in ("_d", "_s", "_n"):
            shutil.copy2(os.path.join(src, c.asset + suf + ".png"), tex)
        res["source"] = "substance:" + src
    else:
        blend = os.path.join(c.work, "src", c.asset + ".blend")
        cmd = [c.a.blender, "-b", "--factory-startup", blend, "--python", BAKE, "--", "--object", c.a.object,
               "--out", tex, "--name", c.asset, "--size", str(c.a.size)]
        if c.a.alpha:
            cmd.append("--alpha")
        if c.a.glow:
            cmd.append("--glow")
        if not c.dry:
            os.makedirs(tex, exist_ok=True)
            if not os.path.isfile(blend):
                raise Fail("blend copy missing: run stage a first")
        rc, out = run(c, cmd, "b_bake", 1800)
        if c.dry:
            return {}
        if rc != 0:
            raise Fail("bake rc=%d" % rc)
        line = next((l for l in out.splitlines() if l.startswith("BAKE_REPORT_JSON ")), None)
        if not line:
            raise Fail("BAKE_REPORT_JSON missing; see logs/b_bake.log")
        res = check_textures(c, tex)
        res["source"] = "bake"
        res["bake_report"] = json.loads(line.split(" ", 1)[1])
    res["textures"] = [os.path.join(tex, c.asset + s + ".png") for s in ("_d", "_s", "_n")]
    return res


# ---------------------------------------------------------------- stage c
def dest_dir(c):
    return os.path.join(c.modules_root, c.a.module, "AssetSources", c.a.folder)


def copy_sources(c, update=False):
    """Copy fbx+textures to AssetSources/<folder>. update=True (stage f): copy only files whose hash changed.
    Refuses if the Kit runs, or if the folder holds files not listed in this manifest."""
    if kit_running(c):
        raise Fail("Kit/editor process is running (Win64_Shipping_wEditor): close it first" + (" [pretended]" if c.pretend_kit else ""))
    mod = os.path.join(c.modules_root, c.a.module)
    if not os.path.isdir(os.path.join(mod, "AssetSources")):
        raise Fail("%s does not exist" % os.path.join(mod, "AssetSources"))
    dst = dest_dir(c)
    known = set(c.m["copied"])
    if os.path.isdir(dst):
        stray = []
        for dp, _, fs in os.walk(dst):
            for f in fs:
                rel = os.path.relpath(os.path.join(dp, f), dst).replace("\\", "/")
                if rel not in known:
                    stray.append(rel)
        if stray:
            raise Fail("%s already exists with files not in this manifest (only NEW assets allowed): %s" % (dst, stray[:8]))
    fbx, tex = expected_files(c)
    changed = []
    for p in fbx + tex:
        name = os.path.basename(p)
        if c.dry:
            print("  DRY[copy] %s -> %s" % (p, os.path.join(dst, name)))
            changed.append(name)
            continue
        h = sha256(p)
        if update and c.m["copied"].get(name, {}).get("sha256") == h:
            continue
        os.makedirs(dst, exist_ok=True)
        shutil.copy2(p, os.path.join(dst, name))
        c.m["copied"][name] = {"sha256": h, "src": p, "dest": os.path.join(dst, name)}
        changed.append(name)
    return changed


def stage_c(c):
    changed = copy_sources(c)
    return {"dest": dest_dir(c), "files": changed, "hashes": {k: v["sha256"] for k, v in c.m["copied"].items()}}


# ---------------------------------------------------------------- stage d / e / f
WARN = """
################################################################
#  STAGE d: THE MODDING KIT WILL BE DRIVEN WITH A REAL MOUSE   #
#  AND KEYBOARD. NOBODY MAY TOUCH THE PC UNTIL IT FINISHES.    #
#  Game closed, no other editor open. New assets only.         #
################################################################"""


def kit_steps(c):
    name = c.asset
    fbx, tex = expected_files(c)
    dst = dest_dir(c)
    rbp = "%s/Assets/%s" % (c.a.module, c.a.folder)
    attach = ["-Attach"] if (not c.dry and kit_running(c)) else []
    steps = [("d1_launch", ps("kit_launch.ps1", *attach), 1300)]
    if MCP_CALL:
        steps.append(("d2_browser", [sys.executable, MCP_CALL, "console", '{"command":"resource.show_resource_browser"}'], 120))
    steps.append(("d3_goto", ps("kit_rb_goto.ps1", "-Path", rbp), 180))
    # one kit_import call per file: with `powershell -File` a comma list reaches [string[]] as ONE string
    for i, p in enumerate(fbx + tex):
        steps.append(("d4_import_%d" % i, ps("kit_import.ps1", "-Files", os.path.join(dst, os.path.basename(p)), "-Commit"), 300))
    steps += [("d5_create_material", ps("kit_grid_menu_action.ps1", "-Item", "Create", "-SubItem", "Material"), 120),
              ("d5_rename_pick", ps("kit_grid_menu_action.ps1", "-Item", "Rename", "-OnItem", "new_material"), 120),
              ("d5_rename_type", ps("kit_type.ps1", "-Text", name + "_mat", "-SelectAll", "-Enter"), 120),
              ("d6_material", ps("kit_material.ps1", "-Material", name + "_mat", "-Diffuse", name + "_d",
                                 "-Normal", name + "_n", "-Specular", name + "_s"), 300),
              ("d7_proof", ps("kit_shot.ps1", "-Out", os.path.join(c.work, "proof_" + name + ".png")), 60)]
    return steps


def run_steps(c, steps):
    rec = []
    for label, cmd, to in steps:
        rc, out = run(c, cmd, label, to)
        rec.append({"step": label, "rc": rc, "tail": [l for l in out.strip().splitlines() if l.strip()][-3:]})
        if rc != 0:
            return {"steps": rec, "failed_at": label}, "step %s exited %d" % (label, rc)
    return {"steps": rec}, None


def stage_d(c):
    print(WARN)
    if not c.a.i_am_away and not c.dry:
        raise Fail("stage d refuses to run without --i-am-away (nobody may use the PC)")
    if c.dry and not c.a.i_am_away:
        print("  (dry-run: a real run would require --i-am-away)")
    if not c.dry and c.m["stages"].get("c", {}).get("status") != "ok":
        raise Fail("stage c is not ok: copy the sources first")
    res, err = run_steps(c, kit_steps(c))
    if err:
        c.m["stages"]["d"] = dict(res, status="fail", error=err, time=time.ctime())
        save_manifest(c)
        raise Fail(err)
    return res


def stage_e(c):
    rc, out = run(c, ps("kit_close.ps1", "-Answer", "No"), "e_close", 200)
    if rc != 0:
        raise Fail("kit_close exited %d" % rc)
    return {"output_tail": out.strip().splitlines()[-3:] if out.strip() else []}


def stage_f(c):
    print("  stage f: re-export + re-bake/check, copy changed, pack_folder")
    for s, fn in (("a", stage_a), ("b", stage_b)):
        res = fn(c)
        if not c.dry:
            c.m["stages"][s] = dict(res, status="ok", time=time.ctime())
            save_manifest(c)
    changed = copy_sources(c, update=True)
    print("  changed sources: %s" % (changed or "none"))
    if not changed and not c.dry:
        return {"changed": [], "note": "nothing changed, no reimport needed"}
    if not MCP_CALL:
        raise Fail("stage f needs the editor bridge (install editor-bridge/ from this plugin, or set BL_EDITOR_MCP_CALL); "
                   "alternatively re-import the changed files by hand in the Kit")
    steps = [("f1_launch", ps("kit_launch.ps1"), 1300),
             ("f2_pack", [sys.executable, MCP_CALL, "console",
                          json.dumps({"command": "resource.pack_folder Modules/%s/Assets/%s" % (c.a.module, c.a.folder)})], 600),
             ("f3_close", ps("kit_close.ps1", "-Answer", "No"), 200)]
    res, err = run_steps(c, steps)
    res["changed"] = changed
    if err:
        c.m["stages"]["f"] = dict(res, status="fail", error=err, time=time.ctime())
        save_manifest(c)
        raise Fail(err)
    return res


FUNCS = {"a": stage_a, "b": stage_b, "c": stage_c, "d": stage_d, "e": stage_e, "f": stage_f}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--blend", required=True)
    p.add_argument("--object", required=True)
    p.add_argument("--module", default=os.environ.get("BL_MODULE"), help="module folder name under Modules (default: $BL_MODULE)")
    p.add_argument("--folder", required=True)
    p.add_argument("--kind", choices=["static", "armor"], default="static")
    p.add_argument("--textures")
    p.add_argument("--stage", default="all", choices=STAGES + ["f", "all"])
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--i-am-away", action="store_true")
    p.add_argument("--modules-root", default=GAME_MODULES)
    p.add_argument("--force", action="store_true")
    p.add_argument("--workdir")
    p.add_argument("--name", help="asset name (default: lowercase object name)")
    p.add_argument("--lods", default="", help="static: decimate ratios, e.g. 0.5,0.25")
    p.add_argument("--size", type=int, default=2048, help="bake texture size")
    p.add_argument("--alpha", action="store_true")
    p.add_argument("--glow", action="store_true")
    p.add_argument("--armor-args", default="", help="extra args for art_armor.py, e.g. '--gold X.fbx --gold-mesh M --no-fit'")
    p.add_argument("--blender", default=BLENDER)
    p.add_argument("--pretend-kit-running", action="store_true", help="TEST ONLY: simulate the Kit process")
    a = p.parse_args()
    c = Ctx()
    c.a, c.dry, c.pretend_kit = a, a.dry_run, a.pretend_kit_running
    a.blend = os.path.abspath(a.blend)
    c.asset = (a.name or a.object).lower()
    wd_root = os.environ.get("BL_WORK_DIR") or os.path.join(os.path.dirname(a.blend), "bl_pipeline")
    c.work = os.path.abspath(a.workdir) if a.workdir else os.path.join(wd_root, c.asset)
    c.modules_root = os.path.abspath(a.modules_root)
    if not os.path.isfile(a.blend):
        sys.exit("blend not found: " + a.blend)
    if not a.module:
        sys.exit("--module or BL_MODULE is required")
    c.m = load_manifest(c)
    if (c.m["module"], c.m["folder"]) != (a.module, a.folder):
        sys.exit("manifest in %s was made for %s/%s, not %s/%s: use another --workdir or --name" % (c.work, c.m["module"], c.m["folder"], a.module, a.folder))
    stages = STAGES if a.stage == "all" else [a.stage]
    print("asset=%s kind=%s work=%s%s" % (c.asset, a.kind, c.work, "  [DRY-RUN]" if c.dry else ""))
    for s in stages:
        st = c.m["stages"].get(s, {})
        if st.get("status") == "ok" and not a.force and s != "f":
            print("[%s] already ok in manifest, skipped (use --force)" % s)
            continue
        print("[%s] %s" % (s, FUNCS[s].__name__))
        try:
            res = FUNCS[s](c)
        except Fail as e:
            print("[%s] FAIL: %s" % (s, e))
            if not c.dry:
                c.m["stages"][s] = dict(c.m["stages"].get(s, {}), status="fail", error=str(e), time=time.ctime())
                save_manifest(c)
            sys.exit(2)
        if not c.dry:
            c.m["stages"][s] = dict(res, status="ok", time=time.ctime())
            save_manifest(c)
        print("[%s] ok" % s)


if __name__ == "__main__":
    main()
