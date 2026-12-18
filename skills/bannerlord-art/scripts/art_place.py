"""Places raw pieces (generated meshes etc.) on the reference body before art_armor.py.

Runs headless, reads a .blend and writes ANOTHER .blend (never the source):
    blender -b --factory-startup <source.blend> --python ${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-art/scripts/art_place.py -- --config <pieces.json> --out <prep.blend> [--sheets <folder>]

pieces.json:
    {"skin": "male" | "female",
     "pieces": [{"src": "<object>", "name": "<final name>", "kind": "body|helmet|hat|boots|bracers|shoulders|keep"}]}

- skin female: strips the transform of the female meshes, puts them at the origin (same place as the male) and copies the
  male weights part by part (body<-body, feet<-feet...), binding to the skeleton. "keep" pieces move along with the female body.
- body: only centers in x/y on the torso (art_armor does the fine fit). Arms must already be at the skeleton's angle.
- helmet/hat/boots/bracers/shoulders: searches uniform scale + position so the piece covers the skin region (skull, foot,
  forearm, shoulder) with the least clearance. Pairs (boots, bracers, shoulder pads) are split in half by x and each half
  goes to one side: the lower-x half -> the character's right side (negative x in world).
- keep: only applies the transform (and the female body offset).
Output: <prep.blend> with only the skeleton, the chosen skin and the pieces; place_report.json and place_<piece>.png next to it.
"""
import bpy
import bmesh
import json
import math
import os
import sys

import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bl_art  # noqa: E402

import argparse  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--config", required=True)
ap.add_argument("--out", required=True, help="output .blend path (must not be the source file or inside the game folder)")
ap.add_argument("--sheets")
args = ap.parse_args(bl_art.script_args())
if "mount & blade ii bannerlord" in os.path.abspath(args.out).replace("\\", "/").lower():
    sys.exit("REFUSED: --out points into the game folder")
if os.path.abspath(args.out) == os.path.abspath(bpy.data.filepath):
    sys.exit("REFUSED: --out is the source file itself")
cfg = json.load(open(args.config, encoding="utf8"))
SKIN = bl_art.SKIN_SETS[cfg["skin"]]
arm = bpy.data.objects[bl_art.SKELETON]
bones = [b.name for b in arm.data.bones]
bl_art.rest_pose(arm)
report = dict(source=bpy.data.filepath, skin=cfg["skin"], pieces={})


def bake_transform(ob, shift=(0.0, 0.0, 0.0)):
    if ob.data.users > 1:
        ob.data = ob.data.copy()
    M = Matrix.Translation(Vector(shift)) @ ob.matrix_world
    ob.data.transform(M)
    ob.parent = None
    ob.matrix_world = Matrix.Identity(4)
    for m in [m for m in ob.modifiers if m.type == "ARMATURE"]:
        ob.modifiers.remove(m)
    ob.data.update()


def set_world(ob, P):
    ob.data.vertices.foreach_set("co", P.astype(np.float64).ravel())
    ob.data.update()


def wb(name, end="head"):
    b = arm.data.bones[name]
    return np.array(arm.matrix_world @ (b.head_local if end == "head" else b.tail_local))


# ---------- female skin at the origin, with weights ----------
female_shift = 0.0
if cfg["skin"] == "female":
    female_shift = -bpy.data.objects[SKIN[0]].matrix_world.translation.x
    for fem, male in zip(SKIN, bl_art.SKIN):
        f = bpy.data.objects[fem]
        bake_transform(f, (female_shift, 0, 0))
        bpy.context.view_layer.update()
        W, far = bl_art.transfer_from_skin(f, bones, [male])
        bl_art.write_weights(f, W, bones)
        bl_art.bind_to_skeleton(f, arm)
        report.setdefault("female_skin", {})[fem] = dict(weights_from=male, max_distance_m=round(far, 4))
report["female_shift_x"] = round(female_shift, 4)
bpy.context.view_layer.update()
skin_P = {n: bl_art.verts_world(bpy.data.objects[n]) for n in SKIN}
skin_W = {n: bl_art.read_weights(bpy.data.objects[n], bones) for n in SKIN}


def torso_center(P):
    med = np.median(P[:, 0])
    s = P[(P[:, 2] > 1.0) & (P[:, 2] < 1.3) & (np.abs(P[:, 0] - med) < 0.2)]
    return np.array([(s[:, 0].min() + s[:, 0].max()) / 2, (s[:, 1].min() + s[:, 1].max()) / 2])


def islands(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    lab = np.full(len(bm.verts), -1)
    k = 0
    for v in bm.verts:
        if lab[v.index] >= 0:
            continue
        stack = [v]
        lab[v.index] = k
        while stack:
            u = stack.pop()
            for e in u.link_edges:
                w = e.other_vert(u)
                if lab[w.index] < 0:
                    lab[w.index] = k
                    stack.append(w)
        k += 1
    bm.free()
    return lab


def seg_project(Q, a, b):
    d = b - a
    u = np.clip(((Q - a) @ d) / (d @ d), 0, 1)
    return a + u[:, None] * d, ((Q - a) @ d) / (d @ d)


def polyline_project(Q, pts):
    best, bd = None, None
    for a, b in zip(pts[:-1], pts[1:]):
        o, _u = seg_project(Q, a, b)
        d = np.linalg.norm(Q - o, axis=1)
        if best is None:
            best, bd = o, d
        else:
            m = d < bd
            best[m], bd[m] = o[m], d[m]
    return best


def region(kind, side):
    """Skin vertices the piece has to cover and, for each, the ray origin (bone axis)."""
    head = skin_P[SKIN[3]]
    sgn = "l_" if side > 0 else "r_"
    if kind in ("helmet", "hat"):
        top = head[:, 2].max()
        if kind == "helmet":
            Q = head[head[:, 2] > top - 0.08]
            o = np.array([head[:, 0].mean(), Q[:, 1].mean(), top - 0.10])
            return Q, np.repeat(o[None], len(Q), 0)
        # headband/tiara: ring around the forehead and temple, horizontal rays from the head's vertical axis
        Q = head[(head[:, 2] > top - 0.10) & (head[:, 2] < top - 0.04)]
        O = np.column_stack([np.full(len(Q), head[:, 0].mean()), np.full(len(Q), Q[:, 1].mean()), Q[:, 2]])
        return Q, O
    if kind == "boots":
        F = skin_P[SKIN[1]]
        ankle = wb(sgn + "foot")[2]
        Q = F[(F[:, 0] * side > 0) & (F[:, 2] < ankle + 0.02)]  # foot only: the shaft height is the boot's, not the shin's
        pts = [wb(sgn + "foot"), wb(sgn + "toe0"), wb(sgn + "toe0", "tail")]
        return Q, polyline_project(Q, pts)
    if kind == "bracers":
        Q = np.concatenate([skin_P[SKIN[0]], skin_P[SKIN[2]]])
        a, b = wb(sgn + "foretwist"), wb(sgn + "hand")
        o, u = seg_project(Q, a, b)
        r = np.linalg.norm(Q - o, axis=1)
        m = (u > 0.25) & (u < 0.95) & (r < 0.07) & (Q[:, 0] * side > 0)
        return Q[m], o[m]
    if kind == "shoulders":
        B = skin_P[SKIN[0]]
        j = wb(sgn + "upperarm_twist")
        d = np.linalg.norm(B - j, axis=1)
        m = (d < 0.08) & (B[:, 2] > j[2] - 0.01) & (np.abs(B[:, 0]) > abs(j[0]) - 0.02) & (B[:, 0] * side > 0)
        return B[m], np.repeat(j[None], m.sum(), 0)
    raise ValueError(kind)


def piece_rotation(kind, L, side):
    """L = vertices of the half, centered. Returns the 3x3 matrix that puts the piece in the bone orientation."""
    h = L[:, 2].max() - L[:, 2].min()
    if kind == "boots":
        z0 = L[:, 2].min()
        low, high = L[L[:, 2] < z0 + 0.2 * h], L[L[:, 2] > z0 + 0.6 * h]
        cy = high[:, 1].mean()
        toe_neg = (cy - low[:, 1].min()) > (low[:, 1].max() - cy)
        return np.eye(3) if toe_neg else np.array(Matrix.Rotation(math.pi, 3, "Z"))
    if kind == "bracers":
        z0 = L[:, 2].min()
        cxy = L[:, :2].mean(0)
        rad = lambda S: np.linalg.norm(S[:, :2] - cxy, axis=1).mean()  # noqa: E731
        top_wider = rad(L[L[:, 2] > z0 + 0.8 * h]) > rad(L[L[:, 2] < z0 + 0.2 * h])
        sgn = "l_" if side > 0 else "r_"
        elbow, wrist = wb(sgn + "foretwist"), wb(sgn + "hand")
        target = Vector(elbow - wrist).normalized()
        axis = Vector((0, 0, 1 if top_wider else -1))
        return np.array(axis.rotation_difference(target).to_matrix())
    return np.eye(3)


def make_bvh(L, tris):
    return BVHTree.FromPolygons([tuple(p) for p in L], tris)


def probe(bvh, Q, O, s, t, clr=0.004):
    """Per skin vertex: does the ray leaving the bone axis and passing through the vertex hit the piece ahead (covered)?
    And at what distance (clearance). Does not use the normal: generated meshes have inner faces and mixed normals."""
    ql, ol = (Q - t) / s, (O - t) / s
    enc = np.zeros(len(Q), bool)
    gap = np.full(len(Q), np.nan)
    for i, (q, o) in enumerate(zip(ql, ol)):
        d = Vector(q - o)
        if d.length < 1e-9:
            enc[i] = True
            continue
        d.normalize()
        hit = bvh.ray_cast(Vector(q) + d * (clr / s), d, 2.0 / s)
        if hit[0] is not None:
            enc[i] = True
            gap[i] = hit[3] * s + clr
    return enc, gap


def score(enc, gap):
    miss = 1.0 - float(enc.mean())
    g = gap[np.isfinite(gap)]
    snug = float(np.median(g)) if len(g) else 0.1
    return miss + 0.5 * snug, miss, snug


TOL = 0.06  # uncovered fraction accepted above the minimum possible


def fit_half(kind, L, tris, Q, O, free_x):
    """Uniform scale s + center t. Picks the SMALLEST scale that leaves at most TOL of the region uncovered (above the
    minimum possible) and, at that scale, the position with the least uncovered area and the smallest clearance."""
    bvh = make_bvh(L, tris)
    ext_piece = (L.max(0) - L.min(0)).max()
    ext_reg = (Q.max(0) - Q.min(0)).max()
    s0 = 1.3 * ext_reg / ext_piece
    t0 = (Q.min(0) + Q.max(0)) / 2
    hz = (L[:, 2].max() - L[:, 2].min())
    Qs, Os = (Q[::2], O[::2]) if len(Q) > 150 else (Q, O)

    def best_t(s, t_center, span, QQ=Qs, OO=Os):
        best = None
        for dz in np.linspace(-1, 1, 9) * span[2]:
            for dy in np.linspace(-1, 1, 5) * span[1]:
                for dx in (np.linspace(-1, 1, 3) * span[0] if free_x else (0.0,)):
                    t = t_center + np.array([dx, dy, dz])
                    f = score(*probe(bvh, QQ, OO, s, t))
                    if best is None or f[0] < best[0][0]:
                        best = (f, t)
        return best

    curve = []
    for s in s0 * np.geomspace(0.4, 3.0, 22):
        f, t = best_t(s, t0, (0.03, 0.04, 0.5 * hz * s))
        curve.append((s, f, t))
    floor = min(c[1][1] for c in curve)
    s, f, t = next(c for c in curve if c[1][1] <= floor + TOL)
    i = [c[0] for c in curve].index(s)
    lo = curve[i - 1][0] if i > 0 else s * 0.9
    for _ in range(5):
        mid = 0.5 * (lo + s)
        fm, tm = best_t(mid, t, (0.01, 0.01, 0.02))
        if fm[1] <= floor + TOL:
            s, f, t = mid, fm, tm
        else:
            lo = mid
    span = np.array([0.01, 0.01, 0.01])
    for _ in range(4):
        f, t = best_t(s, t, span, Q, O)
        span *= 0.5
    enc, gap = probe(bvh, Q, O, s, t)
    _sc, miss, snug = score(enc, gap)
    return s, t, dict(scale=round(float(s), 4), center=[round(float(v), 4) for v in t],
                      uncovered_pct=round(100 * miss, 1), uncovered_min_pct=round(100 * floor, 1),
                      clearance_p50_mm=round(snug * 1000, 1), region_vertices=len(Q),
                      curve=[(round(float(c[0]), 3), round(100 * c[1][1], 1)) for c in curve])


def place(piece):
    ob = bpy.data.objects[piece["src"]]
    ob.name = piece["name"]
    ob.data.name = piece["name"]
    kind = piece["kind"]
    on_female = cfg["skin"] == "female"
    shift = (female_shift, 0, 0) if (kind == "keep" and on_female and piece.get("with_female", True)) else (0, 0, 0)
    bake_transform(ob, shift)
    bpy.context.view_layer.update()
    P = bl_art.verts_world(ob)
    rep = dict(src=piece["src"], kind=kind)
    if kind == "body":
        d = torso_center(skin_P[SKIN[0]]) - torso_center(P)
        P[:, :2] += d
        rep["shift_xy_m"] = [round(float(v), 4) for v in d]
    elif kind != "keep":
        ob.data.calc_loop_triangles()
        tris_all = np.array([t.vertices[:] for t in ob.data.loop_triangles])
        if kind in ("boots", "bracers", "shoulders"):
            lab = islands(ob)
            cx = (P[:, 0].min() + P[:, 0].max()) / 2
            cent = np.array([P[lab == k, 0].mean() for k in range(lab.max() + 1)])
            right = (cent[lab] < cx)
            halves = [(-1, right), (1, ~right)]
        else:
            halves = [(0, np.ones(len(P), bool))]
        newP = P.copy()
        fits = []
        for side, mask in halves:
            idx = np.nonzero(mask)[0]
            remap = -np.ones(len(P), int)
            remap[idx] = np.arange(len(idx))
            tris = [tuple(int(i) for i in remap[t]) for t in tris_all if mask[t].all()]
            c0 = (P[idx].min(0) + P[idx].max(0)) / 2
            L0 = P[idx] - c0
            R = piece_rotation(kind, L0, side)
            L = L0 @ R.T
            Q, O = region(kind, side if side else 1)
            s, t, info = fit_half(kind, L, tris, Q, O, free_x=side != 0)
            fits.append([side, idx, L, s, np.array(t)])
            info["rotation"] = [[round(float(v), 3) for v in row] for row in R]
            rep["right" if side < 0 else "left" if side > 0 else "whole"] = info
        if len(fits) == 2:
            # symmetric pair: same scale (the larger, so both cover) and mirrored positions
            s = max(f[3] for f in fits)
            tr, tl = fits[0][4], fits[1][4]
            x = 0.5 * (abs(tr[0]) + abs(tl[0]))
            yz = 0.5 * (tr[1:] + tl[1:])
            for f in fits:
                f[3], f[4] = s, np.array([x * f[0], *yz])
            rep["pair"] = dict(scale=round(float(s), 4), x=round(float(x), 4), yz=[round(float(v), 4) for v in yz])
        for _side, idx, L, s, t in fits:
            newP[idx] = s * L + t
        P = newP
    set_world(ob, P)
    report["pieces"][piece["name"]] = rep
    print("PLACED", piece["name"], json.dumps(rep, default=str))
    return ob


placed = [place(p) for p in cfg["pieces"]]
keep = {arm.name, *SKIN, *[o.name for o in placed]}
for o in list(bpy.data.objects):
    if o.name not in keep:
        bpy.data.objects.remove(o, do_unlink=True)
bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_render = False
bpy.context.view_layer.update()

out_dir = os.path.dirname(os.path.abspath(args.out))
os.makedirs(out_dir, exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(args.out), copy=True)
with open(os.path.join(out_dir, "place_report.json"), "w", encoding="utf8") as f:
    json.dump(report, f, indent=1, ensure_ascii=False, default=str)

if args.sheets:
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light, sh.color_type, sh.show_xray, sh.xray_alpha = "STUDIO", "OBJECT", True, 0.6
    cd = bpy.data.cameras.new("place_cam")
    cd.type = "ORTHO"
    cam = bpy.data.objects.new("place_cam", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    sc.render.resolution_x = sc.render.resolution_y = 420
    os.makedirs(args.sheets, exist_ok=True)
    for ob in placed:
        P = bl_art.verts_world(ob)
        lo, hi = P.min(0), P.max(0)
        ctr = (lo + hi) / 2
        cd.ortho_scale = max((hi - lo).max() * 1.35, 0.25)
        for o in bpy.data.objects:
            if o.type == "MESH":
                o.hide_render = o.name not in SKIN and o != ob
                o.color = (0.95, 0.5, 0.15, 1) if o == ob else (0.4, 0.55, 0.9, 1)
        for tag, rot, off in (("f", (math.pi / 2, 0, 0), (0, -4, 0)), ("s", (math.pi / 2, 0, math.pi / 2), (4, 0, 0)),
                              ("t", (0, 0, 0), (0, 0, 4))):
            cam.rotation_euler = rot
            cam.location = Vector(ctr) + Vector(off)
            sc.render.filepath = os.path.join(args.sheets, "place_%s_%s.png" % (ob.name, tag))
            bpy.ops.render.render(write_still=True)
print("PLACE_OK", args.out)
