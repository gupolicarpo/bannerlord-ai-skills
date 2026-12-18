"""Library of the Bannerlord art pipeline (headless Blender 5.1). Imported by art_check.py and art_armor.py."""
import os
import math
import numpy as np
import bpy
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree
from io_scene_fbx import parse_fbx

# Export recipe measured against a known-good armor FBX: reproduces its bones and mesh with zero error.
FBX_ARMOR = dict(
    use_selection=True, object_types={"ARMATURE", "MESH"}, axis_forward="-Y", axis_up="Z",
    primary_bone_axis="X", secondary_bone_axis="Y", apply_scale_options="FBX_SCALE_ALL", apply_unit_scale=True,
    use_space_transform=True, bake_space_transform=False, add_leaf_bones=False, bake_anim=False,
    mesh_smooth_type="OFF", use_mesh_modifiers=False)
SKELETON = "human_skeleton_notused"
SKIN = ["body_male_a", "feet_male_a", "hands_male_a", "head_male_a"]
# fixed order: body, feet, hands, head. The female set must be rigged to the skeleton (art_place.py does that)
SKIN_SETS = {"male": SKIN, "female": ["body_female_a4", "feet_female_a", "hands_female_a", "head_female_a"]}
MAX_INFLUENCES = 3  # same as the base human meshes and working armors; the engine accepts up to 4
MAX_BONES = 64
DEFAULT_LODS = (0.7, 0.5, 0.3, 0.15, 0.08)
LIMB_KEYS = ("Lcl Translation", "Lcl Rotation", "PreRotation", "Lcl Scaling")


def script_args():
    import sys
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def verts_world(ob):
    me = ob.data
    co = np.empty(len(me.vertices) * 3)
    (me.shape_keys.key_blocks[0].data if me.shape_keys else me.vertices).foreach_get("co", co)
    M = np.array(ob.matrix_world)
    return co.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]


def read_weights(ob, bones):
    col = {n: i for i, n in enumerate(bones)}
    names = {g.index: g.name for g in ob.vertex_groups}
    W = np.zeros((len(ob.data.vertices), len(bones)))
    for v in ob.data.vertices:
        for g in v.groups:
            j = col.get(names.get(g.group))
            if j is not None:
                W[v.index, j] = g.weight
    return W


def limit_weights(W, k=MAX_INFLUENCES):
    W = np.clip(W, 0, None)
    cut = np.sort(W, axis=1)[:, -k][:, None]
    W = np.where((W >= cut) & (W > 1e-4), W, 0.0)
    return W / np.maximum(W.sum(1, keepdims=True), 1e-12)


def write_weights(ob, W, bones):
    ob.vertex_groups.clear()
    for j, name in enumerate(bones):
        g = ob.vertex_groups.new(name=name)
        for i in np.nonzero(W[:, j])[0].tolist():
            g.add([i], float(W[i, j]), "REPLACE")


def transfer_from_skin(ob, bones, skin_names=SKIN):
    """Weights from the nearest skin point (barycentric), unsmoothed: the closest match to hand-weighted armors."""
    P, T, W = [], [], []
    off = 0
    for n in skin_names:
        s = bpy.data.objects[n]
        s.data.calc_loop_triangles()
        P.append(verts_world(s))
        W.append(read_weights(s, bones))
        T += [tuple(i + off for i in t.vertices) for t in s.data.loop_triangles]
        off += len(s.data.vertices)
    P, W = np.concatenate(P), np.concatenate(W)
    bvh = BVHTree.FromPolygons([tuple(p) for p in P], T)
    Q = verts_world(ob)
    out = np.zeros((len(Q), len(bones)))
    far = 0.0
    for i, q in enumerate(Q):
        loc, _n, fi, d = bvh.find_nearest(Vector(q))
        far = max(far, d)
        a, b, c = T[fi]
        v0, v1, v2 = P[b] - P[a], P[c] - P[a], np.array(loc) - P[a]
        d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
        den = d00 * d11 - d01 * d01
        w1 = (d11 * d20 - d01 * d21) / den if den > 1e-20 else 0.0
        w2 = (d00 * d21 - d01 * d20) / den if den > 1e-20 else 0.0
        out[i] = (1 - w1 - w2) * W[a] + w1 * W[b] + w2 * W[c]
    return limit_weights(out), far


CLOTH_LAYER = "COLOR_0"
CLOTH_PREVIEW = "bl_cloth_preview"


def cloth_alpha(Q, top, bottom):
    """Black above top, white below bottom, smooth gradient in between (z in meters)."""
    t = np.clip((top - Q[:, 2]) / (top - bottom), 0, 1)
    return t * t * (3 - 2 * t)


def _color_layer(ob, name, rgba):
    me = ob.data
    if name in me.color_attributes:
        me.color_attributes.remove(me.color_attributes[name])
    layer = me.color_attributes.new(name, "FLOAT_COLOR", "POINT")
    layer.data.foreach_set("color", rgba.ravel())
    return layer


def paint_cloth(ob, top, bottom):
    """Engine cloth paint: alpha = how far the vertex may move from its skinned position (0 = pinned). RGB white, as in working clo_ FBX files."""
    me = ob.data
    for name in [c.name for c in me.color_attributes]:
        me.color_attributes.remove(me.color_attributes[name])
    a = cloth_alpha(verts_world(ob), top, bottom)
    rgba = np.ones((len(a), 4), dtype=np.float32)
    rgba[:, 3] = a
    _color_layer(ob, CLOTH_LAYER, rgba)
    me.color_attributes.active_color_name = CLOTH_LAYER
    me.color_attributes.render_color_index = me.color_attributes.find(CLOTH_LAYER)
    return dict(mean_alpha=round(float(a.mean()), 3), pinned_pct=round(100 * float((a == 0).mean()), 1), free_pct=round(100 * float((a == 1).mean()), 1))


def add_cloth_preview(ob):
    """Copies alpha to RGB in a separate layer, for viewing in Blender only. The exporter writes every layer: use only after the export."""
    me = ob.data
    src = np.empty(len(me.vertices) * 4, dtype=np.float32)
    me.color_attributes[CLOTH_LAYER].data.foreach_get("color", src)
    a = src[3::4]
    rgba = np.stack([a, a, a, np.ones_like(a)], axis=1)
    _color_layer(ob, CLOTH_PREVIEW, rgba)
    me.color_attributes.active_color_name = CLOTH_PREVIEW


def fbx_alpha(path):
    """Alpha stored in the FBX, per geometry: (value count, min, max, min RGB)."""
    root, _ = parse_fbx.parse(path)
    out = {}
    for e in root.elems:
        if e.id != b"Objects":
            continue
        for m in e.elems:
            if m.id != b"Geometry":
                continue
            for s in m.elems:
                if s.id == b"LayerElementColor":
                    for c in s.elems:
                        if c.id == b"Colors":
                            a = np.array(c.props[0]).reshape(-1, 4)
                            out[m.props[1].split(b"\x00")[0].decode()] = (len(a), round(float(a[:, 3].min()), 3), round(float(a[:, 3].max()), 3), round(float(a[:, :3].min()), 3))
    return out


def make_sim_mesh(ob, arm, top, bones, columns=24, rows=10, gap=0.005, body_gap=0.004, smooth=15, body="body_male_a"):
    """Simulation mesh clo_<name>: grid tube under the skirt. Per the docs it must fit the rendered mesh without covering it, so the radius
    follows the inner face of the garment without touching the body. The first ring sits above top so it has pinned vertices."""
    Q = verts_world(ob)
    N = _vertex_normals(ob)
    S = _torso_samples(body, arm)
    z_rings = np.linspace(top + 0.03, Q[:, 2].min(), rows + 1)
    zs = np.linspace(S[:, 2].min(), S[:, 2].max(), 40)
    cy_all = np.array([0.5 * (S[np.abs(S[:, 2] - z) < 0.03, 1].min() + S[np.abs(S[:, 2] - z) < 0.03, 1].max()) if (np.abs(S[:, 2] - z) < 0.03).any() else np.nan for z in zs])
    good = ~np.isnan(cy_all)

    def angle_radius(P):
        c = np.interp(P[:, 2], zs[good], cy_all[good])
        dx, dy = P[:, 0], P[:, 1] - c
        return (np.arctan2(dy, dx) + np.pi) / (2 * np.pi) * columns, np.hypot(dx, dy), dx, dy

    a_q, r_q, dx, dy = angle_radius(Q)
    outward = (N[:, 0] * dx + N[:, 1] * dy) > 0
    dz = abs(z_rings[1] - z_rings[0]) * 0.75
    R = np.full((columns, rows + 1), np.nan)
    for j, z in enumerate(z_rings):
        near_q = np.abs(Q[:, 2] - z) < dz
        for i in range(columns):
            wrap_q = np.abs((a_q - (i + 0.5) + columns / 2) % columns - columns / 2) < 1.0
            vals = r_q[near_q & outward & wrap_q]
            if len(vals) >= 3:
                R[i, j] = np.percentile(vals, 8)
    R = _smooth_grid(R, 0.8, 0.8) - gap
    verts = []
    for j, z in enumerate(z_rings):
        cz = float(np.interp(z, zs[good], cy_all[good]))
        for i in range(columns):
            t = (i + 0.5) / columns * 2 * np.pi - np.pi
            verts.append((R[i, j] * np.cos(t), cz + R[i, j] * np.sin(t), z))
    # keep off the body: push along the skin normal
    _p, _t, tree = _skin_tree([body])
    raised = 0
    for k, v in enumerate(verts):
        loc, nor, _f, dist = tree.find_nearest(Vector(v))
        sd = dist if nor.dot(Vector(v) - loc) >= 0 else -dist
        if sd < body_gap:
            verts[k] = tuple(Vector(v) + nor * (body_gap - sd))
            raised += 1
    faces = []
    for j in range(rows):
        for i in range(columns):
            a, b = j * columns + i, j * columns + (i + 1) % columns
            c, d = (j + 1) * columns + (i + 1) % columns, (j + 1) * columns + i
            # ring top to bottom with increasing angle: this order leaves the normal pointing out; diagonals alternate
            faces += [(a, d, c), (a, c, b)] if (i + j) % 2 == 0 else [(a, d, b), (b, d, c)]
    name = "clo_" + ob.name
    old = bpy.data.objects.get(name)
    if old:
        bpy.data.objects.remove(old, do_unlink=True)
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    uv = me.uv_layers.new(name="UVMap")
    for poly in me.polygons:
        poly.use_smooth = True
        for li in poly.loop_indices:
            vi = me.loops[li].vertex_index
            uv.data[li].uv = ((vi % columns) / columns, 1 - (vi // columns) / rows)
    mat_name = ob.name + "_simmat"
    me.materials.append(bpy.data.materials.get(mat_name) or bpy.data.materials.new(mat_name))
    sim = bpy.data.objects.new(name, me)
    for col in ob.users_collection:
        col.objects.link(sim)
    sim.parent = arm
    sim.matrix_parent_inverse = arm.matrix_world.inverted()
    sim.modifiers.new("Armature", "ARMATURE").object = arm
    bpy.context.view_layer.update()
    W, _far = transfer_from_skin(sim, bones)
    if smooth:
        W = smooth_skirt(sim, W, arm, smooth)
    write_weights(sim, W, bones)
    # check: how much of the garment ends up inside the tube (the docs say it must not)
    in_range = (Q[:, 2] <= z_rings[0]) & (Q[:, 2] >= z_rings[-1])
    fj = np.clip((z_rings[0] - Q[:, 2]) / (z_rings[0] - z_rings[-1]) * rows, 0, rows - 1e-6)
    j0 = fj.astype(int)
    tj = fj - j0
    fi = a_q - 0.5
    i0 = np.floor(fi).astype(int)
    ti = fi - i0
    V = np.array(verts)
    final_r, *_rest = angle_radius(V)[1], None
    final_r = final_r.reshape(rows + 1, columns).T
    tube = ((1 - ti) * (1 - tj) * final_r[i0 % columns, j0] + ti * (1 - tj) * final_r[(i0 + 1) % columns, j0]
            + (1 - ti) * tj * final_r[i0 % columns, j0 + 1] + ti * tj * final_r[(i0 + 1) % columns, j0 + 1])
    under = (r_q < tube) & in_range
    stats = dict(vertices=len(verts), triangles=len(faces), z_rings=[round(float(z_rings[0]), 3), round(float(z_rings[-1]), 3)],
                 garment_inside_outer_pct=round(100 * float((under & outward).sum() / max((in_range & outward).sum(), 1)), 1),
                 garment_inside_inner_pct=round(100 * float((under & ~outward).sum() / max((in_range & ~outward).sum(), 1)), 1),
                 vertices_pushed_by_body=raised,
                 inside_by_height={"z%.2f-%.2f" % (lo, hi): round(100 * float((under & outward & (Q[:, 2] >= lo) & (Q[:, 2] < hi)).sum() / max((in_range & outward & (Q[:, 2] >= lo) & (Q[:, 2] < hi)).sum(), 1)), 1)
                                        for lo, hi in ((0.95, 1.06), (0.85, 0.95), (0.75, 0.85), (0.65, 0.75), (0.5, 0.65))})
    return sim, stats


def _material_maps(mat):
    """Images linked to the Principled BSDF by role: base, normal, roughness, metallic, ao."""
    found = {}
    if not mat or not mat.use_nodes:
        return found
    for n in mat.node_tree.nodes:
        if n.type != "TEX_IMAGE" or not n.image:
            continue
        for l in n.outputs[0].links:
            to, sock = l.to_node, l.to_socket.name
            if to.type == "NORMAL_MAP":
                found["normal"] = n.image
            elif sock == "Base Color":
                found["base"] = n.image
            elif sock == "Roughness":
                found["roughness"] = n.image
            elif sock == "Metallic":
                found["metallic"] = n.image
            elif "ao" in n.image.name.lower() or "occlusion" in n.image.name.lower():
                found["ao"] = n.image
    return found


def _pixels(im):
    w, h = im.size
    px = np.empty(w * h * 4, dtype=np.float32)
    im.pixels.foreach_get(px)
    return px.reshape(h, w, 4)


TEXTURE_SIZE = {"troop": 1024, "lord": 2048}  # convention: troop armor 1024, lord armor 2048


def _save_png(path, arr, size=None):
    h, w = arr.shape[:2]
    out = bpy.data.images.new("bl_tex_out", w, h, alpha=True, float_buffer=False)
    out.colorspace_settings.name = "Non-Color"
    out.pixels.foreach_set(np.ascontiguousarray(arr, dtype=np.float32).ravel())
    if size and (w, h) != (size, size):
        out.scale(size, size)
    out.filepath_raw = path
    out.file_format = "PNG"
    out.save()
    bpy.data.images.remove(out)


def bannerlord_textures(ob, out_dir, base_name=None, tier="troop"):
    """Blender PBR -> Bannerlord _d, _n, _s (pbr_metallic); always convert.
    _s: R = metallic, G = glossiness (1 - roughness), B = AO (1 without a map), per the Material Editor docs.
    _n: DirectX normal: inverted green (Blender and most generators use OpenGL)."""
    base_name = (base_name or ob.name).lower()
    size = TEXTURE_SIZE[tier]
    maps = {}
    for mat in ob.data.materials:
        for k, v in _material_maps(mat).items():
            maps.setdefault(k, v)
    os.makedirs(out_dir, exist_ok=True)
    done = {}
    for im in maps.values():
        im.colorspace_settings.name = "Non-Color"  # read the raw file values, no color conversion
    if "base" in maps:
        d = _pixels(maps["base"]).copy()
        d[..., 3] = 1.0
        p = os.path.join(out_dir, base_name + "_d.png")
        _save_png(p, d, size)
        done["_d"] = p
    if "normal" in maps:
        n = _pixels(maps["normal"]).copy()
        n[..., 1] = 1.0 - n[..., 1]
        n[..., 3] = 1.0
        p = os.path.join(out_dir, base_name + "_n.png")
        _save_png(p, n, size)
        done["_n"] = p
    if "roughness" in maps or "metallic" in maps:
        ref = maps.get("roughness") or maps.get("metallic")
        h, w = ref.size[1], ref.size[0]
        s = np.ones((h, w, 4), dtype=np.float32)
        for key, ch, inv in (("metallic", 0, False), ("roughness", 1, True), ("ao", 2, False)):
            if key in maps:
                src = _pixels(maps[key])
                if src.shape[:2] != (h, w):
                    maps[key].scale(w, h)
                    src = _pixels(maps[key])
                s[..., ch] = 1.0 - src[..., 0] if inv else src[..., 0]
            elif key == "metallic":
                s[..., ch] = 0.0
        p = os.path.join(out_dir, base_name + "_s.png")
        _save_png(p, s, size)
        done["_s"] = p
    done["missing"] = [k for k in ("base", "normal", "roughness") if k not in maps]
    return done


def posed_bones(arm):
    """Bones really off the rest pose. Up to 0.1 degree and 1 mm is file noise, also present in FBX files that already work."""
    import math
    moved = []
    for pb in arm.pose.bones:
        loc, rot, sc = pb.matrix_basis.decompose()
        if math.degrees(rot.angle) > 0.1 or loc.length > 0.001 or max(abs(s - 1) for s in sc) > 0.001:
            moved.append(pb.name)
    return moved


ARM_BONE_PARTS = ("upperarm", "foretwist", "hand", "finger")
LEG_BONE_PARTS = ("thigh", "calf", "foot", "toe")


def _skin_tree(names):
    P, T, off = [], [], 0
    for n in names:
        s = bpy.data.objects[n]
        s.data.calc_loop_triangles()
        P.append(verts_world(s))
        T += [tuple(i + off for i in t.vertices) for t in s.data.loop_triangles]
        off += len(s.data.vertices)
    P = np.concatenate(P)
    return P, T, BVHTree.FromPolygons([tuple(p) for p in P], T)


def _torso_samples(body_name, arm):
    """Torso surface points: body triangles without dominant arm or leg weight, sub-sampled."""
    body = bpy.data.objects[body_name]
    bones = [b.name for b in arm.data.bones]
    W = read_weights(body, bones)
    bad = [i for i, n in enumerate(bones) if any(p in n for p in ARM_BONE_PARTS + LEG_BONE_PARTS)]
    limb = W[:, bad].sum(1) >= 0.5
    body.data.calc_loop_triangles()
    P = verts_world(body)
    tris = np.array([t.vertices[:] for t in body.data.loop_triangles])
    tris = tris[~limb[tris].any(1)]
    bary = np.array([(a, b, 1 - a - b) for a in np.linspace(0, 1, 6) for b in np.linspace(0, 1, 6) if a + b <= 1])
    return (P[tris][:, None, :, :] * bary[None, :, :, None]).sum(2).reshape(-1, 3)


def _smooth_grid(G, sig_a, sig_z):
    """Smooths an [angle, height] grid ignoring empty cells (nan); angle is periodic."""
    ka = np.exp(-0.5 * (np.arange(-4, 5) / sig_a) ** 2)
    kz = np.exp(-0.5 * (np.arange(-4, 5) / sig_z) ** 2)
    val = np.nan_to_num(G)
    wei = (~np.isnan(G)).astype(float)

    def conv(A):
        A = sum(k * np.roll(A, s, axis=0) for k, s in zip(ka, range(-4, 5)))
        B = np.pad(A, ((0, 0), (4, 4)), mode="edge")
        return sum(k * B[:, 4 + s:B.shape[1] - 4 + s] for k, s in zip(kz, range(-4, 5)))
    return conv(val) / np.maximum(conv(wei), 1e-9)


def _set_world_verts(ob, Q):
    """Writes world positions; ob must have its transform applied (identity world matrix)."""
    ob.data.vertices.foreach_set("co", Q.ravel())
    ob.data.update()


def _vertex_normals(ob):
    n = np.empty(len(ob.data.vertices) * 3)
    ob.data.vertex_normals.foreach_get("vector", n)
    return n.reshape(-1, 3)


def fit_measure(Q, tree, bands=((1.45, 1.6), (1.3, 1.45), (1.15, 1.3), (1.0, 1.15), (0.9, 1.0))):
    """Per height band: % of vertices inside the body and median clearance in mm."""
    d = np.zeros(len(Q))
    for i, q in enumerate(Q):
        loc, nor, _f, dist = tree.find_nearest(Vector(q))
        d[i] = dist if nor.dot(Vector(q) - loc) >= 0 else -dist
    rows = {}
    for lo, hi in bands:
        m = (Q[:, 2] >= lo) & (Q[:, 2] < hi)
        if m.any():
            rows["z%.2f-%.2f" % (lo, hi)] = dict(inside_pct=round(100 * float((d[m] < 0).mean()), 1), clearance_p50_mm=round(float(np.median(d[m])) * 1000, 1))
    return rows


def _torso_tris(body_name, arm):
    """Torso triangles (no dominant arm or leg weight) and the body points."""
    body = bpy.data.objects[body_name]
    bones = [b.name for b in arm.data.bones]
    W = read_weights(body, bones)
    bad = [i for i, n in enumerate(bones) if any(p in n for p in ARM_BONE_PARTS + LEG_BONE_PARTS)]
    limb = W[:, bad].sum(1) >= 0.5
    body.data.calc_loop_triangles()
    P = verts_world(body)
    tris = np.array([t.vertices[:] for t in body.data.loop_triangles])
    return P, tris[~limb[tris].any(1)]


def _ray_radii(bvh, origins, dirs, reach):
    """For each horizontal ray leaving the axis: the largest radius at which it crosses the mesh, up to `reach` (nan if no crossing).
    The largest crossing is the outer wall; inner walls and flipped normals do not matter."""
    out = np.full(len(origins), np.nan)
    for k, (o, d, rmax) in enumerate(zip(origins, dirs, reach)):
        o, d, t = Vector(o), Vector(d), 0.0
        while t < rmax:
            hit = bvh.ray_cast(o + d * t, d, rmax - t)
            if hit[0] is None:
                break
            t += hit[3] + 1e-4
            out[k] = t
    return out


def _max_filter(G, ra, rz):
    """Dilation (max) on an [angle, height] grid, periodic angle; nan is left out."""
    V = np.where(np.isnan(G), -np.inf, G)
    M = V.copy()
    for s in range(-ra, ra + 1):
        A = np.roll(V, s, axis=0)
        for t in range(-rz, rz + 1):
            B = np.full_like(A, -np.inf)
            if t >= 0:
                B[:, t:] = A[:, :A.shape[1] - t]
            else:
                B[:, :t] = A[:, -t:]
            M = np.maximum(M, B)
    return np.where(np.isinf(M), np.nan, M)


def _skin_cover(ob, names, arm, clearance=0.006, radius=0.04, reach=0.15, deep=0.03, rounds=40, min_gap=0.005, hip_z=0.80):
    """Skin showing ANYWHERE (arm/sleeve, shoulder, neck, leg), measured along the SKIN normal (the human mesh has clean
    normals; a generated armor mesh often does not). For each skin sample: if there is no armor outside up to `reach` and
    there is armor inside (up to `deep`, before the ray leaves the body), the armor face passed under the skin; deeper
    than that is an inner piece seen through an opening. That face (all its vertices) and the neighborhood up to `radius`
    move outward along the skin normal, depth + clearance, with smooth falloff.
    In the same round, a vertex inside the body (above `hip_z`) is pushed out along the body normal up to `min_gap`: both
    corrections use the same rule (largest push, not average) so they do not fight.
    Returns per round [torso, arm, leg, vertices inside]."""
    from mathutils.kdtree import KDTree
    bones = [b.name for b in arm.data.bones]
    ia = [i for i, n in enumerate(bones) if any(t in n for t in ARM_BONE_PARTS)]
    il = [i for i, n in enumerate(bones) if any(t in n for t in LEG_BONE_PARTS)]
    S, N, R = [], [], []
    bary = np.array([(1 / 3, 1 / 3, 1 / 3), (.6, .2, .2), (.2, .6, .2), (.2, .2, .6)])
    for n in names:
        o = bpy.data.objects[n]
        o.data.calc_loop_triangles()
        P = verts_world(o)
        VN = _vertex_normals(o) @ np.array(o.matrix_world.to_3x3().inverted().transposed()).T
        W = read_weights(o, bones)
        reg = np.where(W[:, ia].sum(1) >= 0.5, 1, np.where(W[:, il].sum(1) >= 0.5, 2, 0))
        T = np.array([t.vertices[:] for t in o.data.loop_triangles])
        S.append(np.einsum("bk,tkc->tbc", bary, P[T]).reshape(-1, 3))
        nn = np.einsum("bk,tkc->tbc", bary, VN[T]).reshape(-1, 3)
        N.append(nn / np.maximum(np.linalg.norm(nn, axis=1, keepdims=True), 1e-9))
        R.append(np.repeat(np.array([np.bincount(r, minlength=3).argmax() for r in reg[T]]), len(bary)))
    S, N, R = np.concatenate(S), np.concatenate(N), np.concatenate(R)
    _P, _T, body = _skin_tree(list(names))
    # skin of a mesh hidden inside another (body neck inside the head) is not visible: leave it out
    src = np.concatenate([np.full(len(bpy.data.objects[n].data.loop_triangles) * len(bary), i) for i, n in enumerate(names)])
    keep = np.ones(len(S), bool)
    for i, n in enumerate(names):
        others = [m for m in names if m != n]
        if not others:
            continue
        _p, _t, other = _skin_tree(others)
        for k in np.nonzero(src == i)[0]:
            loc, nor, _f, _d = other.find_nearest(Vector(S[k]))
            if loc is not None and _d < 0.05 and nor.dot(Vector(S[k]) - loc) < 0:
                keep[k] = False
    S, N, R = S[keep], N[keep], R[keep]
    hist = []
    splits = 0
    for rnd in range(rounds + 1):
        Q = verts_world(ob)
        ob.data.calc_loop_triangles()
        tri = [t.vertices[:] for t in ob.data.loop_triangles]
        bvh = BVHTree.FromPolygons([tuple(q) for q in Q], tri)
        bad = []
        for k, (sp, nv) in enumerate(zip(S, N)):
            sp, nv = Vector(sp), Vector(nv)
            if bvh.ray_cast(sp + nv * 1e-4, nv, reach)[0] is not None:
                continue  # covered from outside
            o = sp - nv * 1e-4
            exit_ = body.ray_cast(o, -nv, 0.3)
            lim = exit_[3] if exit_[0] is not None else 0.3
            hit = bvh.ray_cast(o, -nv, min(lim, deep))
            if hit[0] is not None:
                bad.append((k, hit[2], hit[3]))
        inside = []
        for j, q in enumerate(Q):
            if q[2] < hip_z:
                continue
            loc, nor, _f, dist = body.find_nearest(Vector(q))
            if loc is None or dist >= 0.09:
                continue
            sd = dist if nor.dot(Vector(q) - loc) >= 0 else -dist
            if sd < min_gap:
                inside.append((j, np.array(nor), min_gap - sd))
        hist.append([int(sum(R[k] == r for k, _f, _d in bad)) for r in (0, 1, 2)] + [len(inside)])
        if (not bad and not inside) or rnd == rounds:
            break
        # a long face (hem, collar, 15-25 cm) cannot bend out of the skin: split only its long edges
        longf = {ob.data.loop_triangles[f].polygon_index for k, f, d in bad
                 if max(np.linalg.norm(Q[j] - (S[k] - N[k] * d)) for j in tri[f]) > 2 * radius}
        if bad and longf and splits < 16:
            splits += 1
            import bmesh
            bm = bmesh.new()
            bm.from_mesh(ob.data)
            bm.faces.ensure_lookup_table()
            edges = {e for i in longf for e in bm.faces[i].edges if e.calc_length() > 2 * radius}
            if edges:
                res = bmesh.ops.subdivide_edges(bm, edges=list(edges), cuts=1, use_grid_fill=False)
                faces = {f for v in res["geom_inner"] if isinstance(v, bmesh.types.BMVert) for f in v.link_faces}
                bmesh.ops.triangulate(bm, faces=list(faces))
                bm.to_mesh(ob.data)
                ob.data.update()
                bm.free()
                continue
            bm.free()
        kd = KDTree(len(Q))
        for i, q in enumerate(Q):
            kd.insert(q, i)
        kd.balance()
        amt = np.zeros(len(Q))
        disp = np.zeros_like(Q)
        for k, f, d in bad:
            need = d + clearance * min(1 + 0.25 * rnd, 3)  # stubborn sample (long face) asks for a bit more
            h = S[k] - N[k] * d
            cand = [(j, need) for j in tri[f] if np.linalg.norm(Q[j] - h) < 2 * radius]
            cand += [(j, need * 0.5 * (1 + math.cos(math.pi * r / radius))) for _co, j, r in kd.find_range(h, radius)]
            for j, w in cand:
                if w > amt[j]:
                    amt[j] = w
                    disp[j] = N[k] * w
        for i, nv, need in inside:
            for j, w in [(i, need)] + [(j, need * 0.5 * (1 + math.cos(math.pi * r / radius))) for _co, j, r in kd.find_range(Q[i], radius)]:
                if w > amt[j]:
                    amt[j] = w
                    disp[j] = nv * w
        # armpit and crotch: the inner arm normal points at the torso. A vertex that would end up inside another
        # body part stays where it is (otherwise the arm pushes the sleeve into the torso and the correction oscillates)
        for j in np.nonzero(amt)[0]:
            dest = Vector(Q[j] + disp[j])
            loc, nor, _f, _dd = body.find_nearest(dest)
            if loc is not None and nor.dot(dest - loc) < 0:
                disp[j] = 0
        _set_world_verts(ob, Q + disp)
    Q = verts_world(ob)
    where = [[round(float(x), 2) for x in S[k]] + [int(R[k]), round(float(d) * 1000, 1),
             round(float(max(np.linalg.norm(Q[j] - (S[k] - N[k] * d)) for j in tri[f])) * 1000)] for k, f, d in bad[:40]]
    return dict(skin_per_round_torso_arm_leg_inside=hist, samples=len(S), long_face_splits=splits,
                remaining_xyz_region_depth_mm_face_mm=where)


def _rot_between(a, b):
    """3x3 matrix of the smallest rotation taking direction a to b."""
    return np.array(Vector(a).rotation_difference(Vector(b)).to_matrix())


def _smooth01(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


HOPS = 3  # sleeve transition band; 1 tears the cuff on some meshes


def align_sleeves(ob, arm, body="body_male_a", min_len=0.12, min_angle=4.0, cone_in=25.0, cone_out=40.0):
    """Puts each sleeve on the skeleton's arm axis (generated meshes often come with the arm lower and further forward than
    the skeleton: 19-34 degrees on the cases measured). Sleeve centerline by slices from the shoulder; the upper part
    rotates at the shoulder to the arm bone, the forearm rotates at the elbow to the forearm bone. What is sleeve: a cone
    around the sleeve axis from the shoulder (and elbow), with smooth transition; torso and armpit stay outside the cone.
    A short sleeve (centerline < min_len) or one already aligned (< min_angle degrees) is left alone.
    Skirt, belt and torso do not rotate: a vertex closer to the torso/hip skin than to the sleeve stays, and only what is
    reached through edges from the sleeve core without leaving it rotates (in a T-pose the wrist touches the skirt flounce)."""
    Q = verts_world(ob)
    bo = bpy.data.objects[body]
    bn = [b.name for b in arm.data.bones]
    BW = read_weights(bo, bn)
    armw = BW[:, [i for i, n in enumerate(bn) if any(t in n for t in ARM_BONE_PARTS)]].sum(1) >= 0.5
    bo.data.calc_loop_triangles()
    TP = verts_world(bo)
    TT = np.array([t.vertices[:] for t in bo.data.loop_triangles])
    TT = TT[~armw[TT].any(1)]  # body without the arms: torso, hips and legs
    torso = BVHTree.FromPolygons([tuple(p) for p in TP], [tuple(t) for t in TT])
    d_t = np.array([torso.find_nearest(Vector(q))[3] for q in Q])
    ed = np.empty(len(ob.data.edges) * 2, dtype=np.int64)
    ob.data.edges.foreach_get("vertices", ed)
    ed = ed.reshape(-1, 2)
    M = arm.matrix_world
    B = arm.data.bones
    out = {}
    newQ = Q.copy()
    for side in ("l", "r"):
        if side + "_upperarm_twist" not in B or side + "_foretwist" not in B:
            continue
        S = np.array(M @ B[side + "_upperarm_twist"].head_local)
        E = np.array(M @ B[side + "_foretwist"].head_local)
        Wr = np.array(M @ (B[side + "_hand"].head_local if side + "_hand" in B else B[side + "_foretwist1"].tail_local))
        Lu, Lf = np.linalg.norm(E - S), np.linalg.norm(Wr - E)
        bu, bf = (E - S) / Lu, (Wr - E) / Lf
        V = Q - S
        dist = np.maximum(np.linalg.norm(V, axis=1), 1e-9)
        d = bu.copy()
        cent = []
        for cone in (45.0, 35.0, 35.0):
            m = (dist > 0.04) & ((V @ d) / dist > math.cos(math.radians(cone)))
            s = V @ d
            cent = []
            for lo in np.arange(0.03, Lu + Lf + 0.06, 0.02):
                k = m & (s >= lo) & (s < lo + 0.02)
                if k.sum() >= 4:
                    cent.append((lo + 0.01, Q[k].mean(0)))
            up = [c for t, c in cent if t <= Lu]
            if len(up) < 2:
                break
            d = np.sum([(c - S) / np.linalg.norm(c - S) for c in up], axis=0)
            d /= np.linalg.norm(d)
        length = max([t for t, _c in cent], default=0.0)
        ang_u = math.degrees(math.acos(float(np.clip(d @ bu, -1, 1))))
        rep = dict(length_m=round(length, 3), arm_angle=round(ang_u, 1))
        if length < min_len or ang_u < min_angle:
            rep["aligned"] = False
            out[side] = rep
            continue
        e = S + d * Lu
        fore = [c for t, c in cent if t > Lu + 0.03]
        if len(fore) >= 2:
            df = np.sum([(c - e) / np.linalg.norm(c - e) for c in fore], axis=0)
            df /= np.linalg.norm(df)
        else:
            df = d.copy()
        # the shoulder cone cuts the underside of a bent forearm and pulls the line up (one case came out straight, above
        # the arm): redo the forearm with a cone from the elbow, around its own line
        fcent = []
        if len(fore) >= 2:
            Ve0 = Q - e
            de0 = np.maximum(np.linalg.norm(Ve0, axis=1), 1e-9)
            rlim = 0.12  # only near the current line, median per slice: a flap or skirt beside the cuff does not pull the line
            for _ in range(4):
                sf = Ve0 @ df
                lin = np.linalg.norm(Ve0 - np.outer(sf, df), axis=1)
                mfc = (de0 > 0.03) & ((Ve0 @ df) / de0 > math.cos(math.radians(35.0))) & (V @ d > Lu * 0.8) & (lin < rlim)
                if mfc.sum() >= 8:
                    rlim = float(np.clip(np.percentile(lin[mfc], 80) + 0.02, 0.06, 0.12))
                fcent = []
                for lo in np.arange(0.03, Lf + 0.10, 0.02):
                    k = mfc & (sf >= lo) & (sf < lo + 0.02)
                    if k.sum() >= 4:
                        fcent.append((lo + 0.01, np.median(Q[k], axis=0)))
                if len(fcent) < 2:
                    break
                df = np.sum([(c - e) / np.linalg.norm(c - e) for _t, c in fcent], axis=0)
                df /= np.linalg.norm(df)
        Ru = _rot_between(d, bu)
        e2 = S + Ru @ (e - S)
        Rf = _rot_between(Ru @ df, bf)
        rep["forearm_angle"] = round(math.degrees(math.acos(float(np.clip((Ru @ df) @ bf, -1, 1)))), 1)
        # belongs to the sleeve: shoulder cone (upper part) or elbow cone (forearm), near the axis (radius measured from the
        # sleeve itself) and only up to the arm length; otherwise the skirt beside the hip enters the cone and rotates too
        def tube(Vx, dx, length, probe, ext=0.0):
            al = Vx @ dx
            dd = np.maximum(np.linalg.norm(Vx, axis=1), 1e-9)
            rp = np.linalg.norm(Vx - al[:, None] * dx, axis=1)
            c = al / dd
            cone_w = _smooth01((c - math.cos(math.radians(cone_out))) / (math.cos(math.radians(cone_in)) - math.cos(math.radians(cone_out))))
            sel = (cone_w > 0.5) & (al > 0.06) & (al < probe)  # radius measured near the joint: far from it the cone catches the skirt
            R = float(np.percentile(rp[sel], 90)) if sel.sum() >= 8 else 0.08
            w = cone_w * _smooth01((R + 0.03 - rp) / 0.03) * _smooth01((length + 0.06 - al) / 0.04)
            if ext:  # cuff beyond the wrist: only the cuff's own ring (radius measured at the wrist, short margin), without the skirt
                ring = (cone_w > 0.5) & (al > length - 0.07) & (al < length)
                Re = float(np.percentile(rp[ring], 90)) if ring.sum() >= 8 else R
                we = _smooth01((Re + 0.015 - rp) / 0.015) * _smooth01((length + ext - al) / 0.03)
                w = np.where(al > length, we * (cone_w > 0.2), w)
            return w, al, R, rp
        mu, alu, Ru_, rpu = tube(V, d, Lu + 0.05, 0.25)
        mu *= _smooth01((dist - 0.03) / 0.06)
        mf, alf, Rfr, rpf = tube(Q - e, df, Lf - 0.03, 0.15, ext=0.15)  # in a T-pose the skirt can hug the wrist
        mf *= _smooth01((alu - Lu * 0.7) / (Lu * 0.3))  # only after a good part of the arm
        d_s = np.maximum(np.minimum(np.where(mu > 0, rpu - Ru_, 9), np.where(mf > 0, rpf - Rfr, 9)), 0)
        near = _smooth01((d_t - d_s + 0.02) / 0.04)  # closer to the torso than the sleeve: stays
        rep["sleeve_radius_m"] = [round(Ru_, 3), round(Rfr, 3)]
        memb = np.maximum(mu, mf) * near
        reach = (mu > 0.9) & (alu > 0.08) & (alu < Lu) & (rpu < Ru_)  # sleeve core
        ok = memb > 0
        while True:
            hit = reach[ed[:, 0]] | reach[ed[:, 1]]
            new = reach.copy()
            new[ed[hit].ravel()] = True
            new &= ok
            if (new == reach).all():
                break
            reach = new
        memb = memb * reach
        # cuff: follow edges from the end of the sleeve, even if wide (bell cuff), while the vertex
        # is closer to the forearm axis than to the torso/skirt; otherwise the wide cuff stays behind and hangs loose
        # applies to the whole forearm: the elbow cone loses the wide part of the sleeve near the elbow
        cand = (alf > -0.03) & (alf < Lf + 0.20) & (rpf < 0.13) & (rpf < d_t) & (alu > Lu * 0.7)
        cuff = cand & (memb >= 0.5) & (alf > 0.03) & (alf < Lf - 0.03)
        while True:
            hit = cuff[ed[:, 0]] | cuff[ed[:, 1]]
            new = cuff.copy()
            new[ed[hit].ravel()] = True
            new &= cand
            if (new == cuff).all():
                break
            cuff = new
        mf = np.where(cuff, 1.0, mf)
        memb = np.where(cuff, 1.0, memb)
        rep["cuff_vertices"] = int(cuff.sum())
        wf = _smooth01(((Q - e) @ df + 0.03) / 0.06) * (mf > 0)
        p1 = S + (Q - S) @ Ru.T
        p2 = e2 + (p1 - e2) @ Rf.T
        target = (1 - wf)[:, None] * p1 + wf[:, None] * p2
        # rotating is not enough: the sleeve centerline can pass beside the bone (3-4 cm above the forearm in one case).
        # Shift the sleeve so its center passes through the bone: arm from the middle, whole forearm (with the cuff)
        def _perp(v, ax):
            return v - (v @ ax) * ax

        def _cap(v, m=0.06):
            n = np.linalg.norm(v)
            return v * (m / n) if n > m else v
        up_c = [S + Ru @ (c - S) for t, c in cent if Lu * 0.5 < t <= Lu]
        fo_c = [e2 + Rf @ (S + Ru @ (c - S) - e2) for t, c in (fcent or [(t, c) for t, c in cent if t > Lu + 0.05])]
        off_u = _cap(np.mean([_perp(c - S, bu) for c in up_c], axis=0)) if up_c else np.zeros(3)
        off_f = _cap(np.mean([_perp(c - E, bf) for c in fo_c], axis=0)) if len(fo_c) >= 2 else off_u
        ramp = _smooth01((alu - 0.05) / (Lu * 0.5))
        target = target - ((1 - wf) * ramp)[:, None] * off_u - wf[:, None] * off_f
        rep["center_mm"] = [round(float(np.linalg.norm(off_u)) * 1000), round(float(np.linalg.norm(off_f)) * 1000)]
        # long sleeve made for a shorter arm (ends 10 cm before the wrist): stretch the forearm along the
        # bone up to the wrist. A short sleeve (ends before mid-forearm) is left as is
        fm = (memb > 0.5) & (wf > 0.5)
        if fm.sum() >= 8:
            af = (target - E) @ bf
            f_end = float(np.percentile(af[fm], 98))
            if 0.5 * Lf < f_end < Lf - 0.01:
                k = min(Lf / f_end, 1.35)
                st = wf * (af > 0)
                target = target + (st * af * (k - 1))[:, None] * bf
                rep["forearm_stretched"] = round(float(k), 2)
        # past the wrist: a vertex that, once rotated, would stretch an edge (> 2x + 2 cm) is a skirt/trim stuck to the cuff, not sleeve
        band = (mf > 0) & (alf > Lf - 0.03)
        L0 = np.linalg.norm(Q[ed[:, 0]] - Q[ed[:, 1]], axis=1)
        for _ in range(6):
            new = Q + memb[:, None] * (target - Q)
            L1 = np.linalg.norm(new[ed[:, 0]] - new[ed[:, 1]], axis=1)
            torn = np.zeros(len(Q), bool)
            torn[ed[L1 > 2 * L0 + 0.02].ravel()] = True
            torn &= band & (memb > 0) & ~cuff
            if not torn.any():
                break
            memb[torn] = 0
        rep["tear_avoided"] = int((band & (memb == 0) & (mf > 0)).sum())
        # a rigid rotation tears where the sleeve is glued to the hem/skirt (hands at the waist in a T-pose): the core rotates,
        # the far part stays, and a band of 3 edges between them is interpolated (neighbor average) - it bends instead of tearing
        D = memb[:, None] * (target - Q)
        core = memb >= 0.95
        near = memb > 0
        for _ in range(HOPS):
            nb = np.zeros(len(Q), bool)
            nb[ed[near[ed[:, 0]] | near[ed[:, 1]]].ravel()] = True
            near |= nb
        free = near & ~core
        D[~near] = 0
        deg = np.zeros(len(Q))
        np.add.at(deg, ed[:, 0], 1)
        np.add.at(deg, ed[:, 1], 1)
        deg = np.maximum(deg, 1)[:, None]
        for _ in range(200):
            acc = np.zeros_like(D)
            np.add.at(acc, ed[:, 0], D[ed[:, 1]])
            np.add.at(acc, ed[:, 1], D[ed[:, 0]])
            D[free] = (acc / deg)[free]
        newQ += D
        rep.update(aligned=True, vertices=int((memb > 0.5).sum()))
        out[side] = rep
    _set_world_verts(ob, newQ)
    return out


def tighten_to_body(ob, arm, body, feet=None, head=None, gap=0.012, keep=0.4, torso_band=0.10, leg_band=0.07,
                    hip_z=0.85, clearance=0.006, smooth=8, leg_reach=0.12):
    """Tightens the armor onto the skin without losing its shape: the clearance d (to the nearest torso/leg skin) becomes
    gap + keep*(d - gap). Monotonic: the outer layer stays outside (skirt over pants, strap over cloth). Reference
    measurement: a hand-tightened chest went from p50 19/p90 41 mm to 14/28 mm; gap 12 mm and keep 0.4 gives 15/24.
    Only touches the torso up to `torso_band` of clearance and, below the hip, only the pants (up to `leg_band`): a wide skirt stays.
    Sleeve and collar (closer to the arm or head than to the torso) stay. Displacement is smoothed along edges."""
    bo = bpy.data.objects[body]
    bones = [b.name for b in arm.data.bones]
    W = read_weights(bo, bones)
    armi = [i for i, n in enumerate(bones) if any(q in n for q in ARM_BONE_PARTS)]
    armw = W[:, armi].sum(1) >= 0.5
    bo.data.calc_loop_triangles()
    BP = verts_world(bo)
    TT = np.array([t.vertices[:] for t in bo.data.loop_triangles])
    TT = TT[~armw[TT].any(1)]
    polys, tris = [tuple(q) for q in BP], [tuple(t) for t in TT]
    if feet and feet in bpy.data.objects:
        fo = bpy.data.objects[feet]
        fo.data.calc_loop_triangles()
        off = len(polys)
        polys += [tuple(q) for q in verts_world(fo)]
        tris += [tuple(np.array(t.vertices[:]) + off) for t in fo.data.loop_triangles]
    core = BVHTree.FromPolygons(polys, tris)
    _P, _T, full = _skin_tree([n for n in (body, feet, head) if n and n in bpy.data.objects])
    Q = verts_world(ob)
    ob.data.calc_loop_triangles()
    own = BVHTree.FromPolygons([tuple(q) for q in Q], [tuple(t.vertices[:]) for t in ob.data.loop_triangles])
    near = [core.find_nearest(Vector(q)) for q in Q]
    # skirt hem: below it there are only pants (the layer test fails on pants that have an inner wall)
    # a skirt passes through the middle, between the legs; pants do not (only at the crotch). The pants end at the ankle fools a clearance measure
    mid = Q[(np.abs(Q[:, 0]) < 0.03) & (Q[:, 2] < hip_z)]
    hem_z = float(np.percentile(mid[:, 2], 2)) if len(mid) >= 10 else hip_z
    D = np.zeros_like(Q)
    w = np.zeros(len(Q))
    for i, q in enumerate(Q):
        loc, nor, _ix, d = near[i]
        if loc is None or d < gap:
            continue
        if Vector(q - np.array(loc)).dot(nor) < 0:
            continue  # inside the body: the skin step handles it
        df = full.find_nearest(Vector(q))[3]
        if df < d - 0.005:
            continue  # closer to arm/head: sleeve, collar
        if loc[2] > hip_z:
            wi = _smooth01((torso_band - d) / 0.03)
        else:
            # leg: only the inner layer (pants). A ray to the skin hitting another armor face = skirt on top: stays
            dv = Vector((np.array(loc) - q) / d)
            if d > leg_reach or (q[2] > hem_z - 0.02 and d > 0.025 and own.ray_cast(Vector(q) + dv * 0.02, dv, d - 0.021)[0] is not None):  # the pants' own inner wall is < 2 cm away
                continue
            wi = _smooth01((leg_reach - d) / 0.03)
        if wi <= 0:
            continue
        new_d = gap + keep * (d - gap)
        D[i] = (np.array(loc) - q) / d * (d - new_d)
        w[i] = wi
    D *= w[:, None]
    ed = np.empty(len(ob.data.edges) * 2, dtype=np.int64)
    ob.data.edges.foreach_get("vertices", ed)
    ed = ed.reshape(-1, 2)
    deg = np.zeros(len(Q))
    np.add.at(deg, ed[:, 0], 1)
    np.add.at(deg, ed[:, 1], 1)
    deg = np.maximum(deg, 1)[:, None]
    for _ in range(smooth):  # detail stuck to the cloth moves with it
        acc = np.zeros_like(D)
        np.add.at(acc, ed[:, 0], D[ed[:, 1]])
        np.add.at(acc, ed[:, 1], D[ed[:, 0]])
        D = 0.5 * D + 0.5 * acc / deg
    new = Q + D
    back = 0
    for i in np.where(np.linalg.norm(D, axis=1) > 1e-5)[0]:
        loc, nor, _ix, d = full.find_nearest(Vector(new[i]))
        if loc is not None and (d < clearance or Vector(new[i] - np.array(loc)).dot(nor) < 0):
            new[i] = Q[i]
            back += 1
    _set_world_verts(ob, new)
    mv = np.linalg.norm(new - Q, axis=1)
    return dict(vertices_tightened=int((mv > 0.001).sum()), max_mm=round(float(mv.max()) * 1000),
                p90_mm=round(float(np.percentile(mv[mv > 0.001], 90)) * 1000) if (mv > 0.001).any() else 0,
                returned_for_touching=back, skirt_hem_z=round(hem_z, 3))


def _islands(ob):
    """Island (loose part) label of each vertex."""
    n = len(ob.data.vertices)
    ed = np.empty(len(ob.data.edges) * 2, dtype=np.int64)
    ob.data.edges.foreach_get("vertices", ed)
    par = np.arange(n)

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for a, b in ed.reshape(-1, 2):
        ra, rb = find(a), find(b)
        if ra != rb:
            par[ra] = rb
    return np.array([find(i) for i in range(n)])


def align_legs(ob, arm, body, min_verts=200):
    """Generated pants often come in another posture (legs more open/closed than the body): the shin pokes through the pants.
    The pants are their own island (waist to ankle): each 2 cm slice of each leg moves, without changing shape, to the
    leg bone axis (l/r_thigh -> _calf -> _foot) at the same height; the slice center is the middle of the ring's box
    (an inner wall does not shift it). Above the crotch the shift fades out up to the waist, which stays at the hip.
    Pants only: skirt and coat stay. Afterwards tighten_to_body and _skin_cover dress the leg."""
    Q = verts_world(ob)
    lab = _islands(ob)
    best, bz = None, None
    for k in np.unique(lab):
        m = lab == k
        if m.sum() < min_verts:
            continue
        z = Q[m, 2]
        if z.min() < 0.2 and (z < 0.85).mean() > 0.6 and (Q[m, 0] > 0.03).any() and (Q[m, 0] < -0.03).any():
            if best is None or m.sum() > best.sum():
                best = m
    if best is None:
        return dict(pants=False)
    M = arm.matrix_world
    Bn = arm.data.bones
    bo = bpy.data.objects[body]
    BP = verts_world(bo)
    mid = BP[np.abs(BP[:, 0]) < 0.01]
    crotch = float(mid[mid[:, 2] < 1.0, 2].min()) if (mid[:, 2] < 1.0).any() else 0.80
    newQ = Q.copy()
    rep = dict(pants=True, vertices=int(best.sum()), crotch_z=round(crotch, 3))
    for side, sgn in (("l", 1), ("r", -1)):
        if side + "_thigh" not in Bn:
            continue
        pts = [np.array(M @ Bn[side + n].head_local) for n in ("_thigh", "_calf", "_foot")]
        pts.sort(key=lambda q: -q[2])
        zs = np.array([q[2] for q in pts])[::-1]
        xs = np.array([q[0] for q in pts])[::-1]
        ys = np.array([q[1] for q in pts])[::-1]
        m = best & (sgn * Q[:, 0] > 0)
        z = Q[m, 2]
        bins = np.arange(z.min(), z.max() + 0.02, 0.02)
        cz, cx, cy = [], [], []
        for lo in bins:
            k = m & (Q[:, 2] >= lo) & (Q[:, 2] < lo + 0.02)
            if k.sum() >= 4:
                cz.append(lo + 0.01)
                cx.append((Q[k, 0].min() + Q[k, 0].max()) / 2)
                cy.append((Q[k, 1].min() + Q[k, 1].max()) / 2)
        cz, cx, cy = np.array(cz), np.array(cx), np.array(cy)
        if len(cz) < 5:
            continue
        ker = np.ones(5) / 5  # smooth the centerline along the height
        cx = np.convolve(np.pad(cx, 2, mode="edge"), ker, "valid")
        cy = np.convolve(np.pad(cy, 2, mode="edge"), ker, "valid")
        vz = Q[m, 2]
        # generated pants reach the floor and bunch over the foot: from the knee down the leg shrinks in height until the hem
        # sits at the ankle (foot bone + 1 cm); the foot stays out, like real pants
        knee, hem = zs[1], zs[0] + 0.01
        vz2 = vz.copy()
        if vz.min() < hem:
            low = vz < knee
            vz2[low] = knee - (knee - vz[low]) * (knee - hem) / (knee - vz.min())
        dx = np.interp(vz2, zs, xs) - np.interp(vz, cz, cx)
        dy = np.interp(vz2, zs, ys) - np.interp(vz, cz, cy)
        w = _smooth01((crotch + 0.10 - vz) / 0.13)
        newQ[m, 0] += dx * w
        newQ[m, 1] += dy * w
        newQ[m, 2] = vz2
        sh = np.hypot(dx, dy)[vz < crotch - 0.05]
        rep[side + "_hem_z"] = [round(float(vz.min()), 3), round(float(vz2.min()), 3)]
        rep[side] = dict(shift_median_mm=round(float(np.median(sh)) * 1000) if len(sh) else 0,
                         shift_max_mm=round(float(sh.max()) * 1000) if len(sh) else 0)
    _set_world_verts(ob, newQ)
    return rep


def align_torso(ob, body, z0=1.00, z1=1.40, half=0.16, max_deg=25.0):
    """A generated mesh often comes tilted relative to the body (coat leaning back, chest in front of the skin and loose
    back; the skirt hangs crooked). Torso centerline by slices (middle of the box in y and x, only |x| < half: no
    sleeves) on the armor and on the body, straight line by least squares; rotates the WHOLE mesh, rigidly, at the waist (z0)
    until the armor line lies on the body line, and translates the rest. Nothing deforms: the skirt goes along, straight."""
    Q = verts_world(ob)
    BP = verts_world(bpy.data.objects[body])

    def line(P):
        zc, yc, xc = [], [], []
        for lo in np.arange(z0, z1, 0.02):
            k = (P[:, 2] >= lo) & (P[:, 2] < lo + 0.02) & (np.abs(P[:, 0]) < half)
            if k.sum() >= 6:
                zc.append(lo + 0.01)
                yc.append((P[k, 1].min() + P[k, 1].max()) / 2)
                xc.append((P[k, 0].min() + P[k, 0].max()) / 2)
        if len(zc) < 5:
            return None
        return np.polyfit(zc, yc, 1), np.polyfit(zc, xc, 1)
    la, lb = line(Q), line(BP)
    if la is None or lb is None:
        return dict(aligned=False)
    ang_x = math.atan(la[0][0]) - math.atan(lb[0][0])  # front/back tilt (y per z)
    ang_y = math.atan(la[1][0]) - math.atan(lb[1][0])  # side tilt (x per z)
    ang_x = max(-math.radians(max_deg), min(math.radians(max_deg), ang_x))
    ang_y = max(-math.radians(max_deg), min(math.radians(max_deg), ang_y))
    pa = np.array([np.polyval(la[1], z0), np.polyval(la[0], z0), z0])
    pb = np.array([np.polyval(lb[1], z0), np.polyval(lb[0], z0), z0])
    # front/back and side: try both directions of each rotation and keep the one that leaves the armor line parallel to the
    # body line (the sign depends on the axis the body faces)
    best = None
    for sx_ in (1, -1):
        for sy_ in (1, -1):
            c1, s1 = math.cos(sx_ * ang_x), math.sin(sx_ * ang_x)
            c2, s2 = math.cos(sy_ * ang_y), math.sin(sy_ * ang_y)
            Rx = np.array([[1, 0, 0], [0, c1, -s1], [0, s1, c1]])
            Ry = np.array([[c2, 0, s2], [0, 1, 0], [-s2, 0, c2]])
            cand = pb + (Q - pa) @ (Ry @ Rx).T
            lc = line(cand)
            if lc is None:
                continue
            err = abs(math.atan(lc[0][0]) - math.atan(lb[0][0])) + abs(math.atan(lc[1][0]) - math.atan(lb[1][0]))
            if best is None or err < best[0]:
                best = (err, cand)
    newQ = best[1]
    _set_world_verts(ob, newQ)
    lc = line(newQ)
    return dict(aligned=True, pitch_deg=round(math.degrees(ang_x), 1), roll_deg=round(math.degrees(ang_y), 1),
                shift_mm=[round(float(v) * 1000) for v in (pb - pa)],
                residual_deg=[round(math.degrees(math.atan(lc[0][0]) - math.atan(lb[0][0])), 1),
                             round(math.degrees(math.atan(lc[1][0]) - math.atan(lb[1][0])), 1)] if lc else None)


def fit_to_body(ob, arm, body="body_male_a", collide=("body_male_a", "head_male_a"), clearance=0.006, min_gap=0.005,
                hip=(0.80, 0.95), shrink=0.92, grow=1.8, rounds=6, sigma=0.025, field_rounds=5, na=64, dz=0.02,
                sub=3, loose=0.12, deep=0.05):
    """Dresses the mesh onto the body without losing detail. ob must already have its transform applied. Works for male and female bodies.
    0) Sleeves onto the arm bone axes (align_sleeves).
    1) Smooth radial scale field by angle and height, measured with horizontal RAYS from the torso axis: on each ray, the
       largest crossing of the body (torso skin) and of the armor (its outer wall, up to `loose` beyond the skin). This counts
       the armor FACE, not just the vertex: a long face of a generated mesh cuts the chest with its vertices outside.
       The field takes the worst ray of the cell, is dilated before smoothing (the chest peak does not vanish in the average)
       and is reapplied until the skin is covered, with total scale per cell up to `grow`. A ray whose armor only appears more than
       `deep` inside the skin is an opening (inner piece seen through the hole) and does not count. A vertex farther than `loose`
       from the skin (sleeve, trim) is not scaled. Above the torso and in cells without a measurement the scale is 1. It fades out below the hip.
    2) A vertex still inside the body (or the head) is pushed out along the normal, with smooth falloff.
    3) Skin still showing anywhere (sleeve, shoulder, neck, leg) and vertices inside the body: _skin_cover,
       along the skin normal, until both counts reach zero."""
    from mathutils.kdtree import KDTree
    torso = align_torso(ob, body)
    sleeves = align_sleeves(ob, arm, body)
    pants = align_legs(ob, arm, body)
    P, tris = _torso_tris(body, arm)
    bvh_body = BVHTree.FromPolygons([tuple(p) for p in P], [tuple(t) for t in tris])
    used = np.unique(tris)
    TP = P[used]
    z_top = TP[:, 2].max()
    Q0 = verts_world(ob)
    z_edges = np.arange(hip[0], min(Q0[:, 2].max(), z_top) + dz, dz)
    nz = len(z_edges) - 1
    zc = 0.5 * (z_edges[:-1] + z_edges[1:])
    # torso axis per height (middle of the torso skin depth)
    cy = np.full(nz, np.nan)
    for k in range(nz):
        m = (TP[:, 2] >= z_edges[k]) & (TP[:, 2] < z_edges[k + 1])
        if m.any():
            cy[k] = 0.5 * (TP[m, 1].min() + TP[m, 1].max())
    good = ~np.isnan(cy)
    cy = np.interp(zc, zc[good], cy[good])
    # rays: sub x sub per cell
    fa = (np.arange(na)[:, None] + (np.arange(sub) + 0.5)[None, :] / sub).ravel()
    fz = (np.arange(nz)[:, None] + (np.arange(sub) + 0.5)[None, :] / sub).ravel()
    A, Z = np.meshgrid(fa, fz, indexing="ij")
    A, Z = A.ravel(), Z.ravel()
    ang = A / na * 2 * np.pi - np.pi
    zz = z_edges[0] + Z * dz
    D = np.column_stack([np.cos(ang), np.sin(ang), np.zeros_like(ang)])
    O = np.column_stack([np.zeros_like(ang), np.interp(zz, zc, cy), zz])
    ci, cj = A.astype(int) % na, np.minimum(Z.astype(int), nz - 1)
    rb = _ray_radii(bvh_body, O, D, np.full(len(O), 0.6))

    def measure(Q):
        ob.data.calc_loop_triangles()
        bvh = BVHTree.FromPolygons([tuple(p) for p in Q], [t.vertices[:] for t in ob.data.loop_triangles])
        ok = ~np.isnan(rb)
        ra = np.full(len(O), np.nan)
        ra[ok] = _ray_radii(bvh, O[ok], D[ok], rb[ok] + loose)
        ra[ra < rb - deep] = np.nan
        return ra

    def cell_max(v):
        G = np.full((na, nz), np.nan)
        for i, j, x in zip(ci, cj, v):
            if not np.isnan(x) and (np.isnan(G[i, j]) or x > G[i, j]):
                G[i, j] = x
        return G

    def polar(Q):
        c = np.interp(Q[:, 2], zc, cy)
        dx, dy = Q[:, 0], Q[:, 1] - c
        return c, dx, dy, (np.arctan2(dy, dx) + np.pi) / (2 * np.pi) * na

    RB = _smooth_grid(cell_max(rb), 1.0, 1.0)

    def sample(F, Q, a_q, r_q):
        ta0 = a_q - 0.5
        ja = np.floor(ta0).astype(int)
        ta = ta0 - ja
        tz0 = np.clip((Q[:, 2] - zc[0]) / dz, 0, nz - 1.001)
        jz = tz0.astype(int)
        tz = tz0 - jz
        f = ((1 - ta) * (1 - tz) * F[ja % na, jz] + ta * (1 - tz) * F[(ja + 1) % na, jz]
             + (1 - ta) * tz * F[ja % na, jz + 1] + ta * tz * F[(ja + 1) % na, jz + 1])
        fade = np.clip((Q[:, 2] - hip[0]) / (hip[1] - hip[0]), 0, 1)
        fade = fade * fade * (3 - 2 * fade)
        # above the torso (neck) the field goes to 1 within 3 cm
        top = np.clip((z_top + 0.03 - Q[:, 2]) / 0.03, 0, 1)
        rbv = ((1 - ta) * (1 - tz) * RB[ja % na, jz] + ta * (1 - tz) * RB[(ja + 1) % na, jz]
               + (1 - ta) * tz * RB[ja % na, jz + 1] + ta * tz * RB[(ja + 1) % na, jz + 1])
        near = np.clip(1 - (r_q - np.nan_to_num(rbv) - loose) / loose, 0, 1)
        return 1 + (f - 1) * fade * top * near

    hist = []
    f_all = np.ones(len(Q0))
    Gtot = np.ones((na, nz))
    for rnd in range(field_rounds):
        Q = verts_world(ob)
        ra = measure(Q)
        need = (rb + clearance) / ra                       # >1: skin shows or clearance is smaller than requested
        bad = int(np.nansum(ra < rb))
        hist.append(bad)
        if rnd > 0 and np.nanmax(need) <= 1.0005:
            break
        G = cell_max(need)
        if rnd == 0:
            G = np.clip(G, shrink, grow)                   # the first round also tightens loose clothing
        else:
            G = np.clip(G, 1.0, grow)                      # afterwards only opens where still needed
        G = _max_filter(G, 1, 1)
        G = _smooth_grid(G, 1.0, 1.0)
        G = np.where(np.isnan(G), 1.0, G)
        G = np.minimum(G, grow / Gtot)
        Gtot *= G
        c, dx, dy, a_q = polar(Q)
        f = sample(G, Q, a_q, np.hypot(dx, dy))
        f_all *= f
        Q = Q.copy()
        Q[:, 0] = dx * f
        Q[:, 1] = c + dy * f
        _set_world_verts(ob, Q)
    ra = measure(verts_world(ob))
    skin = int(np.nansum(ra < rb))

    _P, _T, tree = _skin_tree(list(collide))

    def push_verts():
        pushed = 0
        for _ in range(rounds):
            Q = verts_world(ob)
            src, disp = [], []
            for i, q in enumerate(Q):
                if q[2] < hip[0]:
                    continue
                loc, nor, _f, dist = tree.find_nearest(Vector(q))
                sd = dist if nor.dot(Vector(q) - loc) >= 0 else -dist
                if sd < min_gap and dist < 0.09:
                    src.append(i)
                    disp.append(np.array(nor) * (min_gap - sd))
            if not src:
                break
            pushed = len(src)
            kd = KDTree(len(Q))
            for i, q in enumerate(Q):
                kd.insert(q, i)
            kd.balance()
            total = np.zeros_like(Q)
            wsum = np.zeros(len(Q))
            wmax = np.zeros(len(Q))
            for i, d in zip(src, disp):
                for _co, j, r in kd.find_range(Q[i], sigma * 3):
                    k = float(np.exp(-0.5 * (r / sigma) ** 2))
                    total[j] += k * d
                    wsum[j] += k
                    wmax[j] = max(wmax[j], k)
            mask = wsum > 0
            Q[mask] += (total[mask] / wsum[mask, None]) * wmax[mask, None]
            _set_world_verts(ob, Q)
        return pushed

    pushed = push_verts()
    cover = _skin_cover(ob, list(collide), arm, clearance=clearance, min_gap=min_gap, hip_z=hip[0])
    # 4) tighten where it ended up wide (the field inflates the chest; generated pants are wide) and cover again what a long face exposes
    feet = next((n for n in collide if n.startswith("feet_")), None)
    head = next((n for n in collide if n.startswith("head_")), None)
    tighten = tighten_to_body(ob, arm, body, feet=feet, head=head, clearance=clearance)
    tighten["skin_after"] = _skin_cover(ob, list(collide), arm, clearance=clearance, min_gap=min_gap, hip_z=hip[0])
    ra = measure(verts_world(ob))
    return dict(torso=torso, sleeves=sleeves, pants=pants, tighten=tighten, scale_min=round(float(f_all.min()), 3), scale_max=round(float(f_all.max()), 3), skin_cover=cover,
                rays_with_skin_per_round=hist, rays_with_skin_after_field=skin,
                rays_with_skin_final=int(np.nansum(ra < rb)), rays_on_torso=int((~np.isnan(rb)).sum()),
                vertices_pushed_last_round=pushed)


def rest_pose(arm):
    """The FBX stores the current pose as the bone rest pose: clears it if there is a real pose, and leaves the noise as in working FBX files."""
    if arm.animation_data:
        arm.animation_data.action = None
    moved = posed_bones(arm)
    if moved:
        for pb in arm.pose.bones:
            pb.matrix_basis = Matrix.Identity(4)
        bpy.context.view_layer.update()
    return moved


def smooth_skirt(ob, W, arm, iterations):
    """Smooths weights only below the hip, along mesh edges: removes the skirt tear between the legs, at the cost of the skirt following each thigh less."""
    Q = verts_world(ob)
    ztop = (arm.matrix_world @ arm.data.bones["pelvis"].head_local).z + 0.035
    mask = Q[:, 2] < ztop
    E = np.empty(len(ob.data.edges) * 2, dtype=np.int32)
    ob.data.edges.foreach_get("vertices", E)
    E = E.reshape(-1, 2)
    deg = np.zeros(len(W))
    np.add.at(deg, E[:, 0], 1)
    np.add.at(deg, E[:, 1], 1)
    deg = np.maximum(deg, 1)[:, None]
    W = W.copy()
    for _ in range(iterations):
        S = np.zeros_like(W)
        np.add.at(S, E[:, 0], W[E[:, 1]])
        np.add.at(S, E[:, 1], W[E[:, 0]])
        W[mask] = (0.5 * W + 0.5 * S / deg)[mask]
    return limit_weights(W)


def bind_to_skeleton(ob, arm):
    """Applies the transform and binds to the skeleton like other armors: parent keeping position + Armature modifier."""
    if ob.data.users > 1:
        ob.data = ob.data.copy()
    ob.data.transform(ob.matrix_world)
    ob.parent = None
    ob.matrix_world = Matrix.Identity(4)
    ob.parent = arm
    ob.matrix_parent_inverse = arm.matrix_world.inverted()
    for m in [m for m in ob.modifiers if m.type == "ARMATURE"]:
        ob.modifiers.remove(m)
    ob.modifiers.new("Armature", "ARMATURE").object = arm
    bpy.context.view_layer.update()


def make_lods(ob, ratios, bones):
    """Meshes <name>.lod1..N via Decimate; weights limited and renormalized again after reduction."""
    done = []
    for i, ratio in enumerate(ratios, 1):
        name = "%s.lod%d" % (ob.name, i)
        old = bpy.data.objects.get(name)
        if old:
            bpy.data.objects.remove(old, do_unlink=True)
        lod = ob.copy()
        lod.data = ob.data.copy()
        lod.name = name
        for col in ob.users_collection:
            col.objects.link(lod)
        lod.modifiers.clear()
        dec = lod.modifiers.new("dec", "DECIMATE")
        dec.ratio = ratio
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        lod.select_set(True)
        bpy.context.view_layer.objects.active = lod
        bpy.ops.object.modifier_apply(modifier="dec")
        write_weights(lod, limit_weights(read_weights(lod, bones)), bones)
        lod.modifiers.new("Armature", "ARMATURE").object = ob.parent
        done.append(lod)
    return done


def export_fbx(path, arm, meshes):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    arm.hide_set(False)
    arm.select_set(True)
    for m in meshes:
        m.hide_set(False)
        m.select_set(True)
    bpy.context.view_layer.objects.active = arm
    os.makedirs(os.path.dirname(path), exist_ok=True)
    bpy.ops.export_scene.fbx(filepath=path, **FBX_ARMOR)


def read_fbx(path):
    """Reads the FBX the way the engine does: Model nodes, geometries and GlobalSettings, without importing anything."""
    root, _ = parse_fbx.parse(path)
    out = {"limb": {}, "null": {}, "mesh": {}, "geom": {}, "glob": {}, "layers": set(), "clusters": 0}
    for e in root.elems:
        if e.id == b"GlobalSettings":
            for p70 in e.elems:
                if p70.id == b"Properties70":
                    for p in p70.elems:
                        out["glob"][p.props[0].decode()] = p.props[4] if len(p.props) > 4 else None
        if e.id != b"Objects":
            continue
        for m in e.elems:
            name = m.props[1].split(b"\x00")[0].decode() if len(m.props) > 1 else ""
            if m.id == b"Geometry":
                for s in m.elems:
                    if s.id == b"Vertices":
                        out["geom"][name] = len(s.props[0]) // 3
                    if s.id.startswith(b"LayerElement"):
                        out["layers"].add(s.id.decode())
            if m.id == b"Deformer" and m.props[2] == b"Cluster":
                out["clusters"] += 1
            if m.id == b"Model":
                vals = {}
                for p70 in m.elems:
                    if p70.id == b"Properties70":
                        for p in p70.elems:
                            k = p.props[0].decode()
                            if k in LIMB_KEYS:
                                vals[k] = [round(float(x), 4) for x in p.props[4:7]]
                out[{b"LimbNode": "limb", b"Mesh": "mesh"}.get(m.props[2], "null")][name] = vals
    return out


def compare_fbx(new, gold, mesh_name=None, gold_mesh=None):
    """List of structural differences against an FBX that already works in game."""
    diffs = []
    for k in ("UpAxis", "UpAxisSign", "FrontAxis", "FrontAxisSign", "CoordAxis", "CoordAxisSign", "UnitScaleFactor", "OriginalUnitScaleFactor"):
        if new["glob"].get(k) != gold["glob"].get(k):
            diffs.append("GlobalSettings %s: %s != %s" % (k, new["glob"].get(k), gold["glob"].get(k)))
    if set(new["limb"]) != set(gold["limb"]):
        diffs.append("different bones: %s" % sorted(set(new["limb"]) ^ set(gold["limb"])))
    # rotation compared by the real angle: near 90 degrees in Y the Euler swaps X and Z (clavicle) and the number misleads.
    # Up to 0.1 degree / 0.1 mm is file noise (see posed_bones).
    import math
    from mathutils import Euler
    worst_rot, worst_other = 0.0, 0.0
    for n, v in gold["limb"].items():
        for k, g in v.items():
            if n in new["limb"] and k in new["limb"][n]:
                h = new["limb"][n][k]
                if k in ("Lcl Rotation", "PreRotation"):
                    qa = Euler([math.radians(x) for x in g], "XYZ").to_quaternion()
                    qb = Euler([math.radians(x) for x in h], "XYZ").to_quaternion()
                    worst_rot = max(worst_rot, math.degrees(qa.rotation_difference(qb).angle))
                else:
                    worst_other = max(worst_other, max(abs(a - b) for a, b in zip(g, h)))
    if worst_rot > 0.1:
        diffs.append("bone rotation differs by up to %.3f degrees" % worst_rot)
    if worst_other > 1e-3:
        diffs.append("bone position/scale differs by up to %.4f" % worst_other)
    if new["null"] != gold["null"]:
        diffs.append("skeleton node: %s != %s" % (new["null"], gold["null"]))
    if mesh_name and new["mesh"].get(mesh_name) != gold["mesh"].get(gold_mesh):
        diffs.append("mesh transform: %s != %s" % (new["mesh"].get(mesh_name), gold["mesh"].get(gold_mesh)))
    # vertex color is optional: only some meshes have it
    layers = (new["layers"] ^ gold["layers"]) - {"LayerElementColor"}
    if layers:
        diffs.append("geometry layers: %s" % sorted(layers))
    return diffs


def check_mesh(ob, arm=None):
    """(level, message): ERROR stops the Kit or engine from accepting it, WARNING deserves a look, INFO is just a count."""
    out = []
    me = ob.data
    base = ob.name.split(".lod")[0]
    tris = sum(len(p.vertices) - 2 for p in me.polygons)
    out.append(("INFO", "%d vertices, %d triangles" % (len(me.vertices), tris)))
    if max(abs(a - b) for ra, rb in zip(ob.matrix_world, Matrix.Identity(4)) for a, b in zip(ra, rb)) > 1e-4:
        out.append(("WARNING", "transform not applied: loc %s rot %s scale %s" % (tuple(round(x, 3) for x in ob.location), tuple(round(x, 3) for x in ob.rotation_euler), tuple(round(x, 3) for x in ob.scale))))
    mods = [m for m in ob.modifiers if m.type == "ARMATURE" and m.object]
    if not mods:
        out.append(("ERROR", "no Armature modifier"))
    if ob.parent is None or ob.parent.type != "ARMATURE":
        out.append(("ERROR", "not parented to the skeleton"))
    if not len(ob.vertex_groups):
        out.append(("ERROR", "no weights (no vertex group)"))
    else:
        names = {g.index: g.name for g in ob.vertex_groups}
        if arm:
            extra = [n for n in names.values() if n not in arm.data.bones]
            if extra:
                out.append(("ERROR", "groups without a bone in the skeleton: %s" % extra[:8]))
        over = zero = bad = 0
        top = 0
        for v in me.vertices:
            ws = [g.weight for g in v.groups if g.weight > 1e-5]
            top = max(top, len(ws))
            over += len(ws) > 4
            zero += not ws
            bad += bool(ws) and abs(sum(ws) - 1) > 0.01
        if over:
            out.append(("ERROR", "%d vertices with more than 4 bones" % over))
        if zero:
            out.append(("ERROR", "%d vertices without weight" % zero))
        if bad:
            out.append(("WARNING", "%d vertices whose weights do not sum to 1" % bad))
        out.append(("INFO", "up to %d bones per vertex" % top))
    if not me.uv_layers:
        out.append(("ERROR", "no UV"))
    elif len(me.uv_layers) > 1:
        out.append(("WARNING", "%d UVs: %s" % (len(me.uv_layers), [u.name for u in me.uv_layers])))
    if not me.materials or not all(me.materials):
        out.append(("ERROR", "empty material slot"))
    for mat in filter(None, me.materials):
        if mat.name != mat.name.lower() or ".00" in mat.name:
            out.append(("WARNING", "material name outside the convention: %s" % mat.name))
        out += check_material(mat)
    lods = [o for o in bpy.data.objects if o.name.startswith(base + ".lod") and o.type == "MESH"]
    if ob.name == base:
        if not lods:
            out.append(("WARNING", "no LODs (.lod1 ...)"))
        same = [o.name for o in lods if len(o.data.vertices) == len(me.vertices)]
        if same:
            out.append(("WARNING", "LODs without reduction, same count as the mesh: %d of %d" % (len(same), len(lods))))
    return out


DATA_SOCKETS = ("Roughness", "Metallic", "Normal", "Specular", "Alpha")


def check_material(mat):
    out = []
    if not mat.use_nodes:
        return [("WARNING", "material %s has no nodes" % mat.name)]
    for n in mat.node_tree.nodes:
        if n.type != "TEX_IMAGE" or not n.image:
            continue
        im = n.image
        w, h = im.size
        if not w:
            out.append(("WARNING", "texture without an accessible file: %s" % im.name))
            continue
        if w % 4 or h % 4 or w & (w - 1) or h & (h - 1):
            out.append(("WARNING", "texture %s: %dx%d is not a power of 2" % (im.name, w, h)))
        if im.name != im.name.lower():
            out.append(("WARNING", "texture name has uppercase: %s" % im.name))
        data_use = False
        for l in n.outputs[0].links:
            to = l.to_node
            if to.type in ("NORMAL_MAP", "BUMP", "SEPARATE_COLOR") or l.to_socket.name in DATA_SOCKETS:
                data_use = True
        if data_use and im.colorspace_settings.name != "Non-Color":
            out.append(("WARNING", "data map %s is not Non-Color (%s)" % (im.name, im.colorspace_settings.name)))
    return out


def check_skeleton(arm):
    out = []
    n = len(arm.data.bones)
    if n > MAX_BONES:
        out.append(("ERROR", "%s has %d bones, maximum %d" % (arm.name, n, MAX_BONES)))
    moved = posed_bones(arm)
    if moved:
        out.append(("WARNING", "skeleton off the rest pose on %d bones (the script resets it before exporting)" % len(moved)))
    return out


def bone_rotation(arm, name, axis, degrees):
    """Rotates the bone around an armature-space axis (X, Y or Z), from the rest pose."""
    import math
    pb = arm.pose.bones[name]
    local = pb.bone.matrix_local.to_3x3().inverted() @ Vector(axis)
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = Quaternion(local.normalized(), math.radians(degrees))


# The armature faces +Y in its own space. Positive X axis moves the thigh forward.
POSES = {
    "walk": [("l_thigh", (1, 0, 0), 40), ("l_calf", (1, 0, 0), -30), ("r_thigh", (1, 0, 0), -30), ("r_calf", (1, 0, 0), -35)],
    "crouch": [("l_thigh", (1, 0, 0), 80), ("r_thigh", (1, 0, 0), 80), ("l_calf", (1, 0, 0), -110), ("r_calf", (1, 0, 0), -110)],
    "arms": [("l_upperarm_twist", (0, 1, 0), 60), ("r_upperarm_twist", (0, 1, 0), -60), ("spine1", (1, 0, 0), -15)],
    "twist": [("spine", (0, 0, 1), 20), ("spine1", (0, 0, 1), 20), ("spine2", (0, 0, 1), 15)],
    "ride": [("l_thigh", (0, 1, 0), 30), ("r_thigh", (0, 1, 0), -30), ("l_calf", (1, 0, 0), -40), ("r_calf", (1, 0, 0), -40)],
}


def set_pose(arm, pose):
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    for name, axis, deg in POSES.get(pose, ()):
        bone_rotation(arm, name, axis, deg)
    bpy.context.view_layer.update()


def stretch_report(ob):
    """How much the edges stretch in the current pose relative to rest: finds weight tears without having to look."""
    me = ob.data
    edges = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", edges)
    edges = edges.reshape(-1, 2)
    rest = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", rest)
    rest = rest.reshape(-1, 3)
    ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    em = ev.to_mesh()
    now = np.empty(len(em.vertices) * 3)
    em.vertices.foreach_get("co", now)
    ev.to_mesh_clear()
    now = now.reshape(-1, 3)
    a = np.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1)
    b = np.linalg.norm(now[edges[:, 0]] - now[edges[:, 1]], axis=1)
    keep = a > 0.002
    r = b[keep] / a[keep]
    return dict(p99=round(float(np.percentile(r, 99)), 2), max=round(float(r.max()), 2), over2x=int((r > 2).sum()), edges=int(keep.sum()))


def render_sheet(path, rows, arm, colors, size=(420, 560), color_type="OBJECT", views=(0, 90), ortho=2.3, cam_z=0.85):
    """Check sheet without a GPU (Workbench): rows = [(pose, [objects])], one row per entry, one column per angle."""
    import math
    sc = bpy.context.scene
    hidden = {o.name: o.hide_render for o in bpy.data.objects}
    for name in {n for _p, objs in rows for n in objs}:
        o = bpy.data.objects[name]
        o.hide_set(False)
        o.color = colors.get(name, (0.6, 0.6, 0.6, 1))
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = color_type
    sc.display.shading.background_type = "WORLD"
    sc.display.shading.background_color = (.04, .04, .05)
    sc.render.resolution_x, sc.render.resolution_y = size
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    cd = bpy.data.cameras.new("bl_cam")
    cd.type = "ORTHO"
    cd.ortho_scale = ortho
    cam = bpy.data.objects.new("bl_cam", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    W, H = size
    sheet = np.zeros((H * len(rows), W * len(views), 4), dtype=np.float32)
    for r, (pose, objs) in enumerate(rows):
        set_pose(arm, pose)
        for o in bpy.data.objects:
            o.hide_render = o.name not in objs
        for c, ang in enumerate(views):
            a = math.radians(ang)
            cam.location = (3 * math.sin(a), -3 * math.cos(a), cam_z)
            cam.rotation_euler = (math.pi / 2, 0, a)
            tmp = path + ".tmp.png"
            sc.render.filepath = tmp
            bpy.ops.render.render(write_still=True)
            im = bpy.data.images.load(tmp)
            px = np.empty(W * H * 4, dtype=np.float32)
            im.pixels.foreach_get(px)
            bpy.data.images.remove(im)
            # Blender pixels come bottom to top; the sheet is assembled that way and saved at once
            sheet[(len(rows) - 1 - r) * H:(len(rows) - r) * H, c * W:(c + 1) * W] = px.reshape(H, W, 4)
            os.remove(tmp)
    set_pose(arm, None)
    out = bpy.data.images.new("bl_sheet", W * len(views), H * len(rows), alpha=True)
    out.pixels.foreach_set(sheet.ravel())
    out.filepath_raw = path
    out.file_format = "PNG"
    out.save()
    bpy.data.images.remove(out)
    bpy.data.objects.remove(cam, do_unlink=True)
    bpy.data.cameras.remove(cd)
    for o in bpy.data.objects:
        if o.name in hidden:
            o.hide_render = hidden[o.name]


def print_checks(title, rows):
    print("CHECK", title)
    for level, msg in rows:
        print("  %-5s %s" % (level, msg))
