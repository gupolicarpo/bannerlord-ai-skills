"""Raw armor -> FBX ready for the Kit: transform, fit to the human body, weights, LODs, export and checks.
Never saves the source .blend and never writes into the game folder.
blender -b --factory-startup <file.blend> --python art_armor.py -- --mesh <name> --out <folder> [--gold <fbx>] [--gold-mesh <name>] [--lods 0.7,0.5,0.3,0.15,0.08] [--skirt-smooth 120] [--no-fit] [--cloth 1.03 0.70] [--sim]"""
import argparse
import hashlib
import json
import os
import sys
import bpy
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bl_art

ap = argparse.ArgumentParser()
ap.add_argument("--mesh", required=True)
ap.add_argument("--out", default=os.environ.get("BL_WORK_DIR"), help="output folder (default: the BL_WORK_DIR environment variable)")
ap.add_argument("--gold")
ap.add_argument("--gold-mesh")
ap.add_argument("--lods", default=",".join(str(x) for x in bl_art.DEFAULT_LODS))
ap.add_argument("--skeleton", default=bl_art.SKELETON)
ap.add_argument("--sim", action="store_true", help="with --cloth: also writes the simulation mesh clo_<mesh> as its own FBX")
ap.add_argument("--cloth", nargs=2, type=float, metavar=("TOP", "BASE"), help="cloth paint: z where black ends and z where white begins, in meters")
ap.add_argument("--tier", choices=["troop", "lord"], default="troop", help="textures 1024 (troop) or 2048 (lord)")
ap.add_argument("--no-fit", dest="fit", action="store_false", help="mesh already fitted to the body: skip the fit")
ap.add_argument("--skin", choices=["male", "female"], default="male", help="reference body: fit, weights and images (female = body_female_a4 etc., already rigged to the skeleton)")
ap.add_argument("--skirt-smooth", type=int, default=0, help="smoothing iterations below the hip; 120 removed the skirt tear on one test armor but can look worse, use with care")
args = ap.parse_args(bl_art.script_args())
if not args.out:
    sys.exit("Give --out or set BL_WORK_DIR")
SKIN = bl_art.SKIN_SETS[args.skin]

out_dir = os.path.abspath(args.out)
low = out_dir.replace("\\", "/").lower()
if "mount & blade ii bannerlord" in low:
    sys.exit("REFUSED: --out points into the game folder")
source = bpy.data.filepath


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


source_sha = sha(source)
os.makedirs(out_dir, exist_ok=True)
fbx_path = os.path.join(out_dir, args.mesh + "_game.fbx")
blend_path = os.path.join(out_dir, args.mesh + "_bl.blend")
report = dict(mesh=args.mesh, source=source, fbx=fbx_path, blend=blend_path)

ob = bpy.data.objects[args.mesh]
arm = bpy.data.objects[args.skeleton]
bones = [b.name for b in arm.data.bones]
report["before"] = bl_art.check_mesh(ob, arm)
bl_art.print_checks("before", report["before"])

report["pose_reset"] = len(bl_art.rest_pose(arm))
ob.hide_set(False)
bl_art.bind_to_skeleton(ob, arm)
if args.fit:
    _p, _t, skin_tree = bl_art._skin_tree([SKIN[0], SKIN[3]])
    before = bl_art.verts_world(ob)
    report["fit"] = dict(before=bl_art.fit_measure(before, skin_tree))
    report["fit"]["field"] = bl_art.fit_to_body(ob, arm, body=SKIN[0], collide=(SKIN[0], SKIN[1], SKIN[3]))  # feet included: the pants cover the shin
    after = bl_art.verts_world(ob)
    moved = np.linalg.norm(after[:len(before)] - before, axis=1)  # the skin step splits long faces: new vertices go at the end
    report["fit"]["new_vertices"] = len(after) - len(before)
    report["fit"]["after"] = bl_art.fit_measure(after, skin_tree)
    report["fit"]["displacement_mm"] = dict(p50=round(float(np.percentile(moved, 50)) * 1000, 1), p90=round(float(np.percentile(moved, 90)) * 1000, 1), max=round(float(moved.max()) * 1000, 1))
W, far = bl_art.transfer_from_skin(ob, bones, SKIN)
if args.skirt_smooth:
    W = bl_art.smooth_skirt(ob, W, arm, args.skirt_smooth)
bl_art.write_weights(ob, W, bones)
report["max_distance_from_skin_m"] = round(far, 3)

ratios = [float(x) for x in args.lods.split(",") if x]
lods = bl_art.make_lods(ob, ratios, bones)
bpy.context.view_layer.update()
report["lods"] = {l.name: sum(len(p.vertices) - 2 for p in l.data.polygons) for l in lods}

report["after"] = bl_art.check_mesh(ob, arm)
for l in lods:
    bad = [r for r in bl_art.check_mesh(l, arm) if r[0] == "ERROR"]
    if bad:
        report["after"].append(("ERROR", "%s: %s" % (l.name, bad)))
bl_art.print_checks("after", report["after"])

meshes = [ob] + lods
report["textures"] = bl_art.bannerlord_textures(ob, os.path.join(out_dir, "textures"), tier=args.tier)
if args.cloth:
    report["cloth"] = {m.name: bl_art.paint_cloth(m, *args.cloth) for m in meshes}
bl_art.export_fbx(fbx_path, arm, meshes)
expected = {m.name: bl_art.verts_world(m) for m in meshes}
if args.cloth:
    report["cloth_in_fbx"] = bl_art.fbx_alpha(fbx_path)
sim = None
if args.cloth and args.sim:
    sim, report["simulation"] = bl_art.make_sim_mesh(ob, arm, args.cloth[0], bones, body=SKIN[0])
    report["simulation"]["alpha"] = bl_art.paint_cloth(sim, *args.cloth)
    sim_path = os.path.join(out_dir, sim.name + ".fbx")
    bl_art.export_fbx(sim_path, arm, [sim])
    expected[sim.name] = bl_art.verts_world(sim)
    report["simulation"]["fbx"] = sim_path
    report["simulation"]["alpha_in_fbx"] = bl_art.fbx_alpha(sim_path)
    if args.gold:
        report["simulation"]["differences_from_gold"] = bl_art.compare_fbx(bl_art.read_fbx(sim_path), bl_art.read_fbx(args.gold), sim.name, args.gold_mesh)
    report["simulation"]["stretch"] = {}
    for pose in bl_art.POSES:
        bl_art.set_pose(arm, pose)
        report["simulation"]["stretch"][pose] = bl_art.stretch_report(sim)
    bl_art.set_pose(arm, None)

# check 1: structure against an FBX that already works
new = bl_art.read_fbx(fbx_path)
report["fbx"] = dict(path=fbx_path, size_mb=round(os.path.getsize(fbx_path) / 1e6, 2), bones=len(new["limb"]), meshes=sorted(new["mesh"]), clusters=new["clusters"])
if args.gold:
    gold = bl_art.read_fbx(args.gold)
    report["differences_from_gold"] = bl_art.compare_fbx(new, gold, args.mesh, args.gold_mesh)
    print("GOLD differences:", report["differences_from_gold"] or "none")

# check 2: how much each pose stretches the edges
report["stretch"] = {}
for pose in bl_art.POSES:
    bl_art.set_pose(arm, pose)
    report["stretch"][pose] = bl_art.stretch_report(ob)
bl_art.set_pose(arm, None)

# check sheets for the human eye
colors = {args.mesh: (0.75, 0.45, 0.15, 1)}
for n in SKIN:
    colors[n] = (0.55, 0.6, 0.75, 1)
dressed = [args.mesh] + SKIN
bl_art.render_sheet(os.path.join(out_dir, "fit.png"), [("", dressed)], arm, colors, size=(520, 760), views=(0, 45, 90, 180), ortho=1.15, cam_z=1.15)
# close up, on the chest and shoulders: a distant render hides skin poking through
bl_art.render_sheet(os.path.join(out_dir, "fit_chest.png"), [("", dressed)], arm, colors, size=(460, 460), views=(0, 35, 325, 90, 180), ortho=0.62, cam_z=1.25)
bl_art.render_sheet(os.path.join(out_dir, "poses.png"), [(p, dressed) for p in ("", "walk", "crouch", "arms", "twist", "ride")], arm, colors, views=(0, 90, 180))
bl_art.render_sheet(os.path.join(out_dir, "lods.png"), [("", [m.name]) for m in meshes], arm, colors, color_type="TEXTURE", views=(0, 180))
if args.cloth:
    # layer only for viewing: goes into the small .blend, never into the FBX
    for m in meshes:
        bl_art.add_cloth_preview(m)
    bl_art.render_sheet(os.path.join(out_dir, "cloth.png"), [("", [args.mesh])], arm, colors, size=(520, 760), color_type="VERTEX", views=(0, 90, 180), ortho=1.15, cam_z=1.05)
if sim:
    bl_art.add_cloth_preview(sim)
    colors[sim.name] = (0.2, 0.75, 0.35, 1)
    with_body = [sim.name] + SKIN
    bl_art.render_sheet(os.path.join(out_dir, "simulation.png"), [("", with_body), ("andar", with_body)], arm, colors, size=(420, 600), views=(0, 90, 180), ortho=1.3, cam_z=0.95)
    bl_art.render_sheet(os.path.join(out_dir, "simulation_alpha.png"), [("", [sim.name])], arm, colors, size=(420, 600), color_type="VERTEX", views=(0, 90, 180), ortho=1.3, cam_z=0.95)
    sc_shading = bpy.context.scene.display.shading
    sc_shading.show_xray, sc_shading.xray_alpha = True, 0.45
    bl_art.render_sheet(os.path.join(out_dir, "simulation_garment.png"), [("", [sim.name, args.mesh])], arm, colors, size=(420, 600), views=(0, 90, 180), ortho=1.3, cam_z=0.95)
    sc_shading.show_xray = False

# small .blend with only what matters: open it to touch up weights or Append from it
keep = {ob.name, arm.name, *[l.name for l in lods], *SKIN}
if sim:
    keep.add(sim.name)
for o in list(bpy.data.objects):
    if o.name not in keep:
        bpy.data.objects.remove(o, do_unlink=True)
bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
bpy.ops.wm.save_as_mainfile(filepath=blend_path, copy=True)

# check 3: reopen the FBX from scratch and compare position and weights
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=fbx_path, use_manual_orientation=True, axis_forward="-Y", axis_up="Z", primary_bone_axis="X", secondary_bone_axis="Y", automatic_bone_orientation=False)
if sim_name := report.get("simulation", {}).get("fbx"):
    bpy.ops.import_scene.fbx(filepath=sim_name, use_manual_orientation=True, axis_forward="-Y", axis_up="Z", primary_bone_axis="X", secondary_bone_axis="Y", automatic_bone_orientation=False)
reimport = {}
for name, want in expected.items():
    o = bpy.data.objects.get(name)
    if o is None:
        reimport[name] = "MISSING FROM FBX"
        continue
    got = bl_art.verts_world(o)
    from mathutils.kdtree import KDTree
    tree = KDTree(len(got))
    for i, p in enumerate(got):
        tree.insert(p, i)
    tree.balance()
    worst = max(tree.find(p)[2] for p in want[:: max(1, len(want) // 2000)])
    w = bl_art.read_weights(o, [g.name for g in o.vertex_groups])
    s = w.sum(1)
    reimport[name] = dict(vertices=len(got), position_error_m=round(float(worst), 6), weight_sum_min=round(float(s.min()), 3), weight_sum_max=round(float(s.max()), 3), max_bones=int((w > 1e-5).sum(1).max()), parent=o.parent.name if o.parent else None)
report["reimport"] = reimport
report["source_untouched"] = sha(source) == source_sha

json_path = os.path.join(out_dir, "report.json")
with open(json_path, "w", encoding="utf8") as f:
    json.dump(report, f, indent=1, ensure_ascii=False, default=str)
print("ARMOR_OK", json_path)
