"""Static prop / weapon FBX export for Bannerlord (Blender headless, on a COPY of the .blend; never saves).

blender -b --factory-startup <copy.blend> --python export_static_fbx.py -- --object NAME --out DIR [--name ASSET] [--lods 0.5,0.25]
Prints EXPORT_REPORT_JSON {...}. Exit 1 on error.
Recipe: community-confirmed for a monster mesh: Forward -Y, Up Z,
Apply Unit ON, Use Space Transform ON, Apply Transform OFF, Smoothing Normals Only, no leaf bones, FBX_SCALE_NONE.
It was NOT verified for static props/weapons in the Kit (UNVERIFIED); --scale-opt overrides apply_scale_options.
"""
import sys, os, json, argparse, math
import bpy


def parse():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--object", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--name")
    p.add_argument("--lods", default="")
    p.add_argument("--scale-opt", default="FBX_SCALE_NONE")
    return p.parse_args(argv)


def fail(msg):
    print("ERROR: " + msg)
    sys.exit(1)


def select_only(objs):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]


def dims_of(o):
    return [round(v, 5) for v in o.dimensions]


def main():
    a = parse()
    warns = []
    obj = bpy.data.objects.get(a.object)
    if not obj or obj.type != "MESH":
        fail("mesh object '%s' not found" % a.object)
    name = (a.name or a.object).lower()
    os.makedirs(a.out, exist_ok=True)

    # 1. bake the whole world matrix (rotation, scale, location) into the vertices; object transform -> identity.
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    mw = obj.matrix_world.copy()
    if obj.parent:
        warns.append("object had a parent; parent cleared (world matrix baked)")
        obj.parent = None
    if obj.animation_data:
        warns.append("object has animation_data (ignored)")
    me = obj.data
    me.transform(mw)
    if mw.determinant() < 0:
        me.flip_normals()
        warns.append("negative scale: normals flipped")
    obj.rotation_mode = "XYZ"
    obj.location = (0, 0, 0); obj.rotation_euler = (0, 0, 0); obj.scale = (1, 1, 1)
    bpy.context.view_layer.update()
    for m in list(obj.modifiers):
        warns.append("modifier '%s' kept; applied on export (use_mesh_modifiers)" % m.name)

    # 2. names
    obj.name = name
    me.name = name
    mats = [s.material for s in obj.material_slots if s.material]
    if not mats:
        warns.append("object has no material")
    for i, m in enumerate(mats):
        m.name = name if i == 0 else "%s_%d" % (name, i)
    pre_dims = dims_of(obj)
    pre_verts = len(me.vertices)

    # 3. LODs
    lod_objs = []
    ratios = [float(x) for x in a.lods.split(",") if x.strip()]
    for i, r in enumerate(ratios, 1):
        select_only([obj])
        bpy.ops.object.duplicate()
        lo = bpy.context.view_layer.objects.active
        lo.name = "%s.lod%d" % (name, i)
        lo.data = lo.data.copy()
        lo.data.name = lo.name
        md = lo.modifiers.new("decimate", "DECIMATE")
        md.ratio = r
        select_only([lo])
        bpy.ops.object.modifier_apply(modifier=md.name)
        lod_objs.append(lo)

    # 4. export
    fbx = os.path.join(a.out, name + ".fbx")
    select_only([obj] + lod_objs)
    bpy.ops.export_scene.fbx(
        filepath=fbx, use_selection=True, object_types={"MESH"}, use_mesh_modifiers=True,
        mesh_smooth_type="OFF", add_leaf_bones=False, axis_forward="-Y", axis_up="Z",
        apply_unit_scale=True, apply_scale_options=a.scale_opt, use_space_transform=True,
        bake_space_transform=False, global_scale=1.0, path_mode="STRIP")

    lod_names = [o.name for o in lod_objs]

    # 5. re-open in a fresh scene
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=fbx)
    objs = []
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        objs.append({
            "name": o.name,
            "rotation_deg": [round(math.degrees(v), 4) for v in o.rotation_euler],
            "scale": [round(v, 5) for v in o.scale],
            "dims": dims_of(o),
            "verts": len(o.data.vertices),
            "materials": [s.material.name for s in o.material_slots if s.material],
        })
    main_o = next((x for x in objs if x["name"] == name), objs[0] if objs else None)
    rot_ok = bool(main_o) and all(abs(v) < 0.01 for o in objs for v in o["rotation_deg"])
    if not rot_ok:
        warns.append("re-imported object rotation != 0")
    rep = {
        "fbx": fbx, "name": name, "recipe": "static-prop (UNVERIFIED for props)", "scale_opt": a.scale_opt,
        "pre_dims": pre_dims, "pre_verts": pre_verts, "objects": objs, "rotation_zero": rot_ok,
        "dims_match": bool(main_o) and all(abs(x - y) < 1e-3 for x, y in zip(main_o["dims"], pre_dims)),
        "lods": lod_names, "warnings": warns,
    }
    with open(os.path.join(a.out, name + "_export_report.json"), "w") as f:
        json.dump(rep, f, indent=1)
    print("EXPORT_REPORT_JSON " + json.dumps(rep))


main()
