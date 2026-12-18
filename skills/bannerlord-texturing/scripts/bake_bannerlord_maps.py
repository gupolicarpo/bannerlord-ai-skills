"""Headless bake of a PBR material into Bannerlord maps (_d, _s, _n, optional _c).
Run: blender -b --factory-startup <COPY.blend> --python bake_bannerlord_maps.py -- --object NAME --out DIR [opts]
Never saves the .blend. _s: R=metallic, G=1-roughness, B=AO. _n: DirectX (G flipped).
"""
import sys, os, json, argparse
import bpy
import numpy as np


def fail(msg):
    raise ValueError(msg)


def parse():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--object", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--name")
    p.add_argument("--size", type=int, default=2048)
    p.add_argument("--samples", type=int, default=16)
    p.add_argument("--ao-samples", type=int, default=32)
    p.add_argument("--margin", type=int, default=16)
    p.add_argument("--uv")
    p.add_argument("--alpha", action="store_true")
    p.add_argument("--glow", action="store_true")
    p.add_argument("--no-flip", action="store_true", help="debug: keep OpenGL green")
    return p.parse_args(argv)


def find_principled(nt):
    out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None) \
        or next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out and out.inputs["Surface"].links:
        n = out.inputs["Surface"].links[0].from_node
        if n.type == "BSDF_PRINCIPLED":
            return out, n
    return out, next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)


def new_image(name, size):
    img = bpy.data.images.new(name, size, size, alpha=True, float_buffer=True)
    img.colorspace_settings.name = "Non-Color"
    img.generated_color = (0, 0, 0, 1)
    return img


def obj_sel(obj):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def bake_pass(obj, mats, img, btype, input_name, margin, warns):
    """Bake btype into img on all slots. With input_name, route that Principled input via Emission."""
    temp = []
    for mat in mats:
        nt = mat.node_tree
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        for n in nt.nodes:
            n.select = False
        tex.select = True
        nt.nodes.active = tex
        rec = {"nt": nt, "nodes": [tex], "restore": None}
        if input_name:
            out, pb = find_principled(nt)
            if out is None or pb is None:
                warns.append("material %s: no Principled BSDF/output, %s baked as black" % (mat.name, input_name))
            else:
                sock = pb.inputs.get(input_name)
                em = nt.nodes.new("ShaderNodeEmission")
                rec["nodes"].append(em)
                if sock is None:
                    warns.append("material %s: no input %s" % (mat.name, input_name))
                elif sock.links:
                    nt.links.new(sock.links[0].from_socket, em.inputs["Color"])
                else:
                    v = sock.default_value
                    if isinstance(v, float):
                        v = (v, v, v, 1.0)
                    em.inputs["Color"].default_value = tuple(v)[:3] + (1.0,)
                old = out.inputs["Surface"].links[0].from_socket if out.inputs["Surface"].links else None
                rec["restore"] = (out, old)
                nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
        temp.append(rec)
    obj_sel(obj)
    bpy.context.scene.render.bake.margin = margin
    try:
        bpy.ops.object.bake(type=btype)
    finally:
        for rec in temp:
            nt = rec["nt"]
            if rec["restore"]:
                out, old = rec["restore"]
                if old:
                    nt.links.new(old, out.inputs["Surface"])
            for n in rec["nodes"]:
                nt.nodes.remove(n)
    arr = np.empty(len(img.pixels), dtype=np.float32)
    img.pixels.foreach_get(arr)
    return arr.reshape(-1, 4)


def srgb_encode(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def stats(a8):
    return {"mean": round(float(a8.mean()), 2), "min": int(a8.min()), "max": int(a8.max()),
            "std": round(float(a8.std()), 2)}


def save_png(path, rgba, size, with_alpha):
    img = bpy.data.images.new(os.path.basename(path), size, size, alpha=with_alpha)
    img.colorspace_settings.name = "Non-Color"
    img.alpha_mode = "CHANNEL_PACKED" if with_alpha else "NONE"
    out = np.round(np.clip(rgba, 0, 1).astype(np.float32) * 255.0) / 255.0
    img.pixels.foreach_set(out.ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def bake(object_name, out_dir, name=None, size=2048, samples=16, alpha=False, glow=False,
         ao_samples=32, margin=16, uv=None, no_flip=False):
    """Bake into <name>_d/_s/_n(/_c).png. Restores engine, samples, bake settings, selection, active object.
    Raises ValueError on invalid input. Returns the report dict."""
    sc = bpy.context.scene
    saved = _save_state(sc)
    try:
        return _bake(sc, object_name, out_dir, name, size, samples, alpha, glow, ao_samples, margin, uv, no_flip)
    finally:
        _restore_state(sc, saved)


def _save_state(sc):
    r, b, c = sc.render, sc.render.bake, sc.cycles
    vl = bpy.context.view_layer
    return {
        "engine": r.engine, "device": c.device, "samples": c.samples, "denoise": c.use_denoising,
        "bake": {k: getattr(b, k) for k in ("use_selected_to_active", "use_clear", "target", "margin",
                                            "normal_space", "normal_r", "normal_g", "normal_b")},
        "active": vl.objects.active, "sel": [o for o in vl.objects if o.select_get()],
    }


def _restore_state(sc, st):
    sc.render.engine = st["engine"]
    c = sc.cycles
    c.device, c.samples, c.use_denoising = st["device"], st["samples"], st["denoise"]
    for k, v in st["bake"].items():
        setattr(sc.render.bake, k, v)
    vl = bpy.context.view_layer
    for o in vl.objects:
        o.select_set(False)
    for o in st["sel"]:
        try:
            o.select_set(True)
        except Exception:
            pass
    vl.objects.active = st["active"]


def _bake(sc, object_name, out_dir, name, size, samples, alpha, glow, ao_samples, margin, uv, no_flip):
    if "mount & blade ii bannerlord" in os.path.abspath(out_dir).lower():
        fail("--out inside the game folder (Mount & Blade II Bannerlord) is not allowed")
    if size < 4 or (size & (size - 1)):
        fail("size %d is not a power of 2" % size)
    obj = bpy.data.objects.get(object_name)
    if obj is None or obj.type != "MESH":
        fail("mesh object '%s' not found" % object_name)
    if not obj.data.uv_layers:
        fail("object has no UV map")
    if uv:
        uvl = obj.data.uv_layers.get(uv)
        if uvl is None:
            fail("UV map '%s' does not exist" % uv)
        obj.data.uv_layers.active = uvl
    mats = []
    for s_ in obj.material_slots:
        if s_.material and s_.material.node_tree and s_.material not in mats:
            mats.append(s_.material)
    if not mats:
        fail("object has no material with nodes")
    os.makedirs(out_dir, exist_ok=True)
    base = (name or mats[0].name or obj.name).lower().replace(" ", "_")
    a = argparse.Namespace(out=out_dir, size=size, samples=samples, alpha=alpha, glow=glow,
                           ao_samples=ao_samples, margin=margin, no_flip=no_flip)

    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.use_denoising = False
    sc.render.bake.use_selected_to_active = False
    sc.render.bake.use_clear = True
    sc.render.bake.target = "IMAGE_TEXTURES"
    warns = []
    n = a.size

    def ch(name, btype, inp, samples):
        sc.cycles.samples = samples
        img = new_image("bake_" + name, n)
        px = bake_pass(obj, mats, img, btype, inp, a.margin, warns)
        bpy.data.images.remove(img)
        return px

    d = ch("d", "EMIT", "Base Color", a.samples)
    met = ch("m", "EMIT", "Metallic", a.samples)
    rou = ch("r", "EMIT", "Roughness", a.samples)
    alp = ch("a", "EMIT", "Alpha", a.samples) if a.alpha else None
    ao = ch("ao", "AO", None, a.ao_samples)
    sc.render.bake.normal_space = "TANGENT"
    sc.render.bake.normal_r, sc.render.bake.normal_g, sc.render.bake.normal_b = "POS_X", "POS_Y", "POS_Z"
    nrm = ch("n", "NORMAL", None, a.samples)
    glow = ch("c", "EMIT", "Emission Color", a.samples) if a.glow else None

    report = {"object": obj.name, "name": base, "size": n, "files": {}, "channels": {}, "warnings": warns}

    dd = srgb_encode(d[:, :3])
    d_rgba = np.concatenate([dd, alp[:, :1] if a.alpha else np.ones((len(dd), 1), np.float32)], axis=1)
    p = os.path.join(a.out, base + "_d.png")
    save_png(p, d_rgba, n, a.alpha)
    report["files"]["d"] = p
    d8 = np.round(dd * 255)
    for i, c in enumerate("rgb"):
        report["channels"]["d_" + c] = stats(d8[:, i])
    if a.alpha:
        report["channels"]["d_a"] = stats(np.round(alp[:, 0] * 255))
        if alp[:, 0].std() < 1e-3:
            warns.append("alpha constant")

    m = np.clip(met[:, 0], 0, 1)
    g = 1.0 - np.clip(rou[:, 0], 0, 1)
    b = np.clip(ao[:, 0], 0, 1)
    s_rgba = np.stack([m, g, b, np.ones_like(m)], axis=1)
    p = os.path.join(a.out, base + "_s.png")
    save_png(p, s_rgba, n, False)
    report["files"]["s"] = p
    for k, v in (("s_r_metallic", m), ("s_g_gloss", g), ("s_b_ao", b)):
        report["channels"][k] = stats(np.round(v * 255))
    if m.std() < 1e-3:
        warns.append("metallic constant")
    if g.std() < 1e-3:
        warns.append("roughness constant")
    if b.std() < 1e-3:
        warns.append("no AO variation")

    nn = np.clip(nrm[:, :3], 0, 1).copy()
    if not a.no_flip:
        nn[:, 1] = 1.0 - nn[:, 1]
    p = os.path.join(a.out, base + "_n.png")
    save_png(p, np.concatenate([nn, np.ones((len(nn), 1), np.float32)], axis=1), n, False)
    report["files"]["n"] = p
    n8 = np.round(nn * 255)
    for i, c in enumerate("rgb"):
        report["channels"]["n_" + c] = stats(n8[:, i])
    if n8[:, :2].std() < 0.5:
        warns.append("normal map is flat")

    if glow is not None:
        gl = np.clip(glow[:, :3], 0, 1)
        p = os.path.join(a.out, base + "_c.png")
        save_png(p, np.concatenate([gl, np.ones((len(gl), 1), np.float32)], axis=1), n, False)
        report["files"]["c"] = p
        report["channels"]["c"] = stats(np.round(gl * 255))
        if gl.max() < 1e-4:
            warns.append("emission is black")
    report["notes"] = ("_s = R metallic, G glossiness, B AO, A 255 (shader pbr_metallic). "
                       "_c is NOT an official suffix: put it in the Diffuse2 slot with the self_illumination flag.")
    return report


def main():
    a = parse()
    try:
        rep = bake(a.object, a.out, a.name, a.size, a.samples, a.alpha, a.glow, a.ao_samples, a.margin, a.uv,
                   a.no_flip)
    except ValueError as e:
        print("ERROR: " + str(e))
        sys.exit(1)
    print("BAKE_REPORT_JSON " + json.dumps(rep))


if __name__ == "__main__" and "--" in sys.argv and "--object" in sys.argv:
    main()
