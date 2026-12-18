"""Bannerlord-style cloth simulation (PhysX: COLOR_0 alpha = max distance) on a rigged armor during a walk cycle.

Runs in headless Blender. Solves the cloth with its own PBD solver (numpy), measures clipping against the body and writes a report + images.
Usage:
  blender -b --factory-startup file.blend --python ${CLAUDE_PLUGIN_ROOT}/skills/bannerlord-art/scripts/art_clothsim.py -- --mesh <armor> --body female --out <folder>
        [--frames 72] [--maxdist 1.0] [--extra <rigid meshes...>] [--no-render]
Never saves the .blend. Writes only to --out.
"""
import os
import sys
import json
import math
import time
import shutil
import argparse
from collections import Counter

import numpy as np
import bpy
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

try:
    _HERE = os.path.dirname(os.path.abspath(__file__))
except NameError:
    _HERE = os.path.dirname(os.path.abspath(sys.argv[sys.argv.index("--python") + 1]))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import bl_art  # noqa: E402

FPS = 30
REST_FRAMES = 10
ARM_DOWN = 45.0       # degrees: lowers the arms from the rest pose (A-pose) to the side of the body
THIGH_DEG = 30.0
CALF_DEG = 40.0
ARM_SWING = 17.0
ELBOW_DEG = 125.0     # final phase: bent elbow (sleeve vs skin)
ELBOW_FRAMES = 24
LAYER_REACH = 0.08    # layer: ray from outside (8 cm) inward to the skin
SPEED = 1.2           # m/s
INSIDE_TOL = 0.002    # armor inside the body: signed distance < -2 mm
COVER_REACH = 0.04    # skin counts as "covered" if the armor is within 4 cm outward
STRETCH_LIMIT = 1.5
DRIFT_LIMIT = 0.03
COL_SKIN = (0.78, 0.60, 0.48)
COL_ARMOR = (0.20, 0.40, 0.70)
COL_EXTRA = (0.45, 0.30, 0.15)
RED = (1.0, 0.0, 0.0, 1.0)
ORANGE = (1.0, 0.6, 0.0, 1.0)


# ----------------------------------------------------------------- mesh utilities

def eval_mesh(ob, dg, normals=False):
    """Positions (and normals) of the evaluated mesh (armature applied) in world space."""
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    n = len(me.vertices)
    co = np.empty(n * 3)
    me.vertices.foreach_get("co", co)
    M = np.array(ev.matrix_world)
    R = M[:3, :3]
    P = co.reshape(-1, 3) @ R.T + M[:3, 3]
    N = None
    if normals:
        nv = np.empty(n * 3)
        me.vertex_normals.foreach_get("vector", nv)
        N = nv.reshape(-1, 3) @ R.T
        N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
    ev.to_mesh_clear()
    return P, N


def tris_of(ob):
    me = ob.data
    me.calc_loop_triangles()
    t = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", t)
    return t.reshape(-1, 3)


def edges_of(ob):
    e = np.empty(len(ob.data.edges) * 2, dtype=np.int64)
    ob.data.edges.foreach_get("vertices", e)
    return e.reshape(-1, 2)


def dominant_bones(ob):
    names = [g.name for g in ob.vertex_groups]
    n = len(ob.data.vertices)
    best = np.full(n, -1)
    bw = np.zeros(n)
    for v in ob.data.vertices:
        for g in v.groups:
            if g.weight > bw[v.index]:
                bw[v.index] = g.weight
                best[v.index] = g.group
    return np.array([names[i] if i >= 0 else "none" for i in best], dtype=object), bw


def read_alpha(ob):
    me = ob.data
    if bl_art.CLOTH_LAYER not in me.color_attributes:
        return None
    ca = me.color_attributes[bl_art.CLOTH_LAYER]
    a4 = np.empty(len(ca.data) * 4, dtype=np.float32)
    ca.data.foreach_get("color", a4)
    a = a4[3::4].astype(np.float64)
    if ca.domain == "CORNER":
        acc = np.zeros(len(me.vertices))
        cnt = np.zeros(len(me.vertices))
        vi = np.empty(len(me.loops), dtype=np.int64)
        me.loops.foreach_get("vertex_index", vi)
        np.add.at(acc, vi, a)
        np.add.at(cnt, vi, 1)
        a = acc / np.maximum(cnt, 1)
    return a


def make_bvh(P, tris):
    return BVHTree.FromPolygons([tuple(p) for p in P.tolist()], [tuple(t) for t in tris.tolist()], epsilon=0.0)


def signed_query(bvh, pts, maxd):
    """Signed distance (face normal) to the surface; NaN if beyond maxd. Returns (s, d, face)."""
    n = len(pts)
    s = np.full(n, np.nan)
    d = np.full(n, np.nan)
    fi = np.full(n, -1, dtype=np.int64)
    fn = bvh.find_nearest
    for i, p in enumerate(pts.tolist()):
        loc, nor, idx, dist = fn(p, maxd)
        if loc is None:
            continue
        sg = (Vector(p) - loc).dot(nor)
        s[i] = sg if sg < 0 else dist
        d[i] = dist
        fi[i] = idx
    return s, d, fi


def dilate(mask, edges):
    out = mask.copy()
    m = mask[edges[:, 0]] | mask[edges[:, 1]]
    out[edges[m, 0]] = True
    out[edges[m, 1]] = True
    return out


def color_pairs(pairs, n):
    """Greedy coloring: no class repeats a vertex, so a whole class can be applied in numpy (Gauss-Seidel)."""
    used = [0] * n
    col = np.empty(len(pairs), dtype=np.int64)
    for k, (a, b) in enumerate(pairs.tolist()):
        m = used[a] | used[b]
        c = ((m + 1) & ~m).bit_length() - 1
        used[a] |= 1 << c
        used[b] |= 1 << c
        col[k] = c
    return [np.nonzero(col == c)[0] for c in range(int(col.max()) + 1)] if len(pairs) else []


# ----------------------------------------------------------------- PBD solver

class ClothSim:
    def __init__(self, rest, tris, edges, alpha, maxdist, floor, args):
        self.n = len(rest)
        self.alpha = alpha
        self.free = alpha > 0
        self.w = self.free.astype(np.float64)
        self.rad = alpha * maxdist
        self.floor = floor
        self.thick = args.thickness
        self.S = args.substeps
        self.iters = args.iters
        self.g = args.gravity
        self.damp = args.damping
        self.free_idx = np.nonzero(self.free)[0]
        self.x = rest.copy()
        self.xp = rest.copy()
        self.cons = []
        self.edge_rest = np.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1)
        self._add(edges, self.edge_rest, 0.90, 1.02)
        # bending/shear: pairs of opposite vertices of triangles that share an edge
        opp = {}
        for a, b, c in tris.tolist():
            for (u, v, o) in ((a, b, c), (b, c, a), (c, a, b)):
                opp.setdefault((u, v) if u < v else (v, u), []).append(o)
        bp = np.array([(o[0], o[1]) for o in opp.values() if len(o) == 2 and o[0] != o[1]], dtype=np.int64).reshape(-1, 2)
        self._add(bp, np.linalg.norm(rest[bp[:, 0]] - rest[bp[:, 1]], axis=1), 0.85, 1.15, k=0.3)
        self.bvh = None

    def _add(self, pairs, rl, lo, hi, k=1.0):
        keep = (self.w[pairs[:, 0]] + self.w[pairs[:, 1]]) > 0
        pairs, rl = pairs[keep], rl[keep]
        for idx in color_pairs(pairs, self.n):
            a, b, r = pairs[idx, 0], pairs[idx, 1], rl[idx]
            wa, wb = self.w[a], self.w[b]
            ws = wa + wb
            self.cons.append((a, b, r * hi, r * lo, wa / ws, wb / ws, k))

    def _project(self):
        x = self.x
        for a, b, up, lo, fa, fb, k in self.cons:
            d = x[a] - x[b]
            l = np.sqrt((d * d).sum(1))
            tgt = np.where(l > up, up, np.where(l < lo, lo, l))
            c = (l - tgt) / np.maximum(l, 1e-9) * k
            x[a] -= (fa * c)[:, None] * d
            x[b] += (fb * c)[:, None] * d

    def _maxdist(self, T):
        fi = self.free_idx
        d = self.x[fi] - T[fi]
        l = np.sqrt((d * d).sum(1))
        over = l > self.rad[fi]
        if over.any():
            k = (self.rad[fi][over] / l[over])[:, None]
            self.x[fi[over]] = T[fi[over]] + d[over] * k

    def _collide(self, Bp, btris):
        bvh = make_bvh(Bp, btris)
        fn = bvh.find_nearest
        x = self.x
        th = self.thick
        pts = x[self.free_idx].tolist()
        for j, p in enumerate(pts):
            loc, nor, _i, dist = fn(p, 0.15)
            if loc is None:
                continue
            dp = Vector(p) - loc
            if dp.dot(nor) < 0:
                x[self.free_idx[j]] = loc + nor * th
            elif dist < th:
                x[self.free_idx[j]] = loc + (dp / dist if dist > 1e-7 else nor) * th

    def step(self, T0, T1, B0, B1, btris):
        S = self.S
        dt = 1.0 / (FPS * S)
        fr = self.free
        for s in range(S):
            f = (s + 1) / S
            Tt = T0 + (T1 - T0) * f
            Bt = B0 + (B1 - B0) * f
            v = (self.x - self.xp) * self.damp
            self.xp = self.x.copy()
            self.x = self.x + v
            self.x[fr, 2] -= self.g * dt * dt
            for _ in range(self.iters):
                self._project()
                self._maxdist(Tt)
            self._collide(Bt, btris)
            if self.floor is not None:
                low = fr & (self.x[:, 2] < self.floor)
                self.x[low, 2] = self.floor
            pin = ~fr
            self.x[pin] = Tt[pin]
            self.xp[pin] = Tt[pin]
        return self.x


# ----------------------------------------------------------------- animation

def bone_world_head(arm, name):
    return arm.matrix_world @ arm.pose.bones[name].head


def apply_pose(arm, spec, loc):
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = Quaternion((1, 0, 0, 0))
        pb.location = (0, 0, 0)
    for name, ops in spec.items():
        pb = arm.pose.bones[name]
        inv = pb.bone.matrix_local.to_3x3().inverted()
        q = Quaternion((1, 0, 0, 0))
        for axis, deg in ops:
            q = Quaternion((inv @ Vector(axis)).normalized(), math.radians(deg)) @ q
        pb.rotation_quaternion = q
    arm.location = loc
    bpy.context.view_layer.update()


def detect_signs(arm, base_loc, fwd):
    """Finds the sign of each axis by measuring the bone: thigh/arm forward, calf bending, arm lowering."""
    X, Y = (1, 0, 0), (0, 1, 0)
    S = {}

    def tip(name):
        return bone_world_head(arm, name).copy()

    apply_pose(arm, {}, base_loc)
    for side in ("l", "r"):
        t0 = tip(f"{side}_calf")
        apply_pose(arm, {f"{side}_thigh": [(X, 30)]}, base_loc)
        S[f"thigh_{side}"] = 1 if (tip(f"{side}_calf") - t0).dot(fwd) > 0 else -1
        apply_pose(arm, {}, base_loc)
        f0 = tip(f"{side}_foot")
        apply_pose(arm, {f"{side}_calf": [(X, 40)]}, base_loc)
        S[f"calf_{side}"] = 1 if (tip(f"{side}_foot") - f0).dot(fwd) < 0 else -1
        apply_pose(arm, {}, base_loc)
        h0 = tip(f"{side}_hand")
        apply_pose(arm, {f"{side}_upperarm_twist": [(Y, 45)]}, base_loc)
        S[f"low_{side}"] = 1 if tip(f"{side}_hand").z < h0.z else -1
        sl = S[f"low_{side}"]
        apply_pose(arm, {f"{side}_upperarm_twist": [(Y, sl * ARM_DOWN)]}, base_loc)
        h1 = tip(f"{side}_hand")
        apply_pose(arm, {f"{side}_upperarm_twist": [(Y, sl * ARM_DOWN), (X, 20)]}, base_loc)
        S[f"swing_{side}"] = 1 if (tip(f"{side}_hand") - h1).dot(fwd) > 0 else -1
        apply_pose(arm, {}, base_loc)
        best = None
        for ax in (X, Y, (0, 0, 1)):
            for sg in (1, -1):
                apply_pose(arm, {f"{side}_upperarm_twist": [(Y, sl * ARM_DOWN)], f"{side}_foretwist": [(ax, sg * 90)]}, base_loc)
                g = (tip(f"{side}_hand") - h1).dot(fwd)
                if best is None or g > best[0]:
                    best = (g, ax, sg)
        S[f"elbow_{side}"] = (best[1], best[2])
        apply_pose(arm, {}, base_loc)
    return S


def walk_spec(w, amp, S):
    """w = walk frame (<0 = rest). Returns {bone: [(axis, degrees)]}."""
    X, Y, Z = (1, 0, 0), (0, 1, 0), (0, 0, 1)
    spec = {}
    s = math.sin(2 * math.pi * w / CYCLE) if w >= 0 else 0.0
    for side, sg in (("l", 1), ("r", -1)):
        spec[f"{side}_thigh"] = [(X, S[f"thigh_{side}"] * THIGH_DEG * amp * sg * s)]
        spec[f"{side}_calf"] = [(X, S[f"calf_{side}"] * CALF_DEG * amp * max(0.0, -sg * s))]
        spec[f"{side}_upperarm_twist"] = [(Y, S[f"low_{side}"] * ARM_DOWN),
                                          (X, S[f"swing_{side}"] * ARM_SWING * amp * (-sg * s))]
    if w >= 10000:  # elbow phase
        e = min(1.0, (w - 10000) / 12.0)
        for side in ("l", "r"):
            ax, sg = S[f"elbow_{side}"]
            spec[f"{side}_upperarm_twist"] = [(Y, S[f"low_{side}"] * ARM_DOWN), (X, S[f"swing_{side}"] * 15 * e)]
            spec[f"{side}_foretwist"] = [(ax, sg * ELBOW_DEG * e)]
        return spec
    spec["pelvis"] = [(Z, 4.0 * amp * s)]
    spec["spine1"] = [(Z, -3.0 * amp * s)]
    return spec


# ----------------------------------------------------------------- measurement

def region_counts(names, mask, top=6):
    c = Counter(names[mask].tolist())
    return dict(c.most_common(top))


class Ctx:
    pass


def measure(C, A, E, SK, SN, base=None):
    """Measures one pose. A = simulated armor (n,3), E = list of extras (positions), SK/SN = positions/normals of each skin."""
    r = {}
    allA = np.concatenate([A] + E) if E else A
    bvh_a = make_bvh(allA, C.a_tris)
    skin_all = np.concatenate(SK)
    # 1) armor inside the body (body+feet+head)
    bvh_b = make_bvh(skin_all, C.body_tris)
    s, d, fi = signed_query(bvh_b, allA, 0.10)
    inside = s < -INSIDE_TOL
    depth = -np.nanmin(s) * 1000 if np.isfinite(s).any() else 0.0
    # 3b) armor inside the hands
    hv = SK[C.hands_i]
    bvh_h = make_bvh(hv, C.hand_tris)
    s2, d2, _ = signed_query(bvh_h, allA, 0.05)
    in_hand = s2 < -INSIDE_TOL
    # 3a) hand vertices inside the armor
    s3, d3, _ = signed_query(bvh_a, hv, 0.05)
    hand_in = s3 < -INSIDE_TOL
    r["_inside"], r["_in_hand"], r["_hand_in"] = inside, in_hand, hand_in
    r["_fi_body"] = fi
    # 2) skin covered at rest that became exposed
    n = np.zeros(len(skin_all), bool)
    covered, nrm = C.covered, np.concatenate(SN)
    poke = np.zeros(len(skin_all), bool)
    exposed = np.zeros(len(skin_all), bool)
    if covered is None:
        r["_covered"] = None
        r["_skin_nrm"] = nrm
    else:
        rc = bvh_a.ray_cast
        for i in np.nonzero(covered)[0].tolist():
            o = Vector(skin_all[i].tolist())
            nv = Vector(nrm[i].tolist())
            if rc(o, nv, COVER_REACH)[0] is not None:
                continue
            if rc(o, -nv, 0.03)[0] is not None:
                poke[i] = True
            else:
                exposed[i] = True
    r["_poke"], r["_exposed"] = poke, exposed
    # 4) edge stretch (simulated armor only)
    ed = C.edges
    l = np.linalg.norm(A[ed[:, 0]] - A[ed[:, 1]], axis=1)
    ratio = l[C.e_ok] / C.edge_rest[C.e_ok]
    stretched = np.zeros(len(ed), bool)
    stretched[C.e_ok] = ratio > STRETCH_LIMIT
    ls = np.linalg.norm(C.T_cur[ed[:, 0]] - C.T_cur[ed[:, 1]], axis=1)
    skin_str = np.zeros(len(ed), bool)
    skin_str[C.e_ok] = ls[C.e_ok] / C.edge_rest[C.e_ok] > STRETCH_LIMIT
    r["_stretched"] = stretched
    r["_stretched_skin"] = skin_str
    r["max_stretch_ratio"] = round(float(ratio.max()), 3) if len(ratio) else 1.0
    # 5) small islands
    dr = np.linalg.norm(A - C.T_cur, axis=1)
    idr = np.zeros(len(C.isl_list))
    drifting = np.zeros(len(A), bool)
    for k, idx in enumerate(C.isl_list):
        idr[k] = dr[idx].max()
        if idr[k] > DRIFT_LIMIT:
            drifting[idx] = True
    r["_drift"] = drifting
    r["_isl_drift"] = idr
    # 6) inner layer showing through: from outside in, the first armor surface changed island
    if C.covered is not None:
        bvh_o = make_bvh(A, C.a_tris_own)
        top = np.full(len(skin_all), -1, np.int64)
        for i in np.nonzero(C.covered)[0].tolist():
            nv = Vector(nrm[i].tolist())
            o = Vector(skin_all[i].tolist()) + nv * LAYER_REACH
            hit = bvh_o.ray_cast(o, -nv, LAYER_REACH)
            if hit[0] is not None:
                top[i] = C.tri_isl[hit[2]]
        r["_top"] = top
        if base is not None and "_top" in base:
            b = base["_top"]
            sw = (top >= 0) & (b >= 0) & (top != b) & C.isl_inner[np.maximum(top, 0)]
            r["_layer"] = sw
            back = (nrm @ C.fwd_np) < -0.2
            pr = Counter()
            for i in np.nonzero(sw)[0].tolist():
                pr[f"{'back' if back[i] else 'front'} {C.isl_cnt[b[i]]}->{C.isl_cnt[top[i]]}"] += 1
            r["layer_pairs"] = dict(pr.most_common(6))
        else:
            r["_layer"] = np.zeros(len(skin_all), bool)
    else:
        r["_layer"] = np.zeros(len(skin_all), bool)
    r["depth_mm"] = round(float(depth), 2)
    r["_s_body"] = s
    return r


def summarize(C, r, base):
    nA = C.nA
    inside = r["_inside"]
    in_new = inside & ~base["_inside"] if base else inside
    hand_in = r["_hand_in"]
    hand_new = hand_in & ~base["_hand_in"] if base else hand_in
    in_hand = r["_in_hand"]
    inh_new = in_hand & ~base["_in_hand"] if base else in_hand
    stretched = r["_stretched"]
    st_new = stretched & ~r["_stretched_skin"]
    out = dict(
        inside=int(inside.sum()), inside_new=int(in_new.sum()), inside_depth_mm=r["depth_mm"],
        inside_regions=region_counts(C.tri_region_body[np.maximum(r["_fi_body"], 0)], in_new),
        poke=int(r["_poke"].sum()), poke_regions=region_counts(C.skin_bone, r["_poke"]),
        exposed=int(r["_exposed"].sum()), exposed_regions=region_counts(C.skin_bone, r["_exposed"], 4),
        hand_verts_in_armor=int(hand_in.sum()), hand_verts_in_armor_new=int(hand_new.sum()),
        armor_in_hands=int(in_hand.sum()), armor_in_hands_new=int(inh_new.sum()),
        stretch_edges=int(stretched.sum()), stretch_edges_new=int(st_new.sum()), stretch_edges_skin_only=int(r["_stretched_skin"].sum()), max_stretch_ratio=r["max_stretch_ratio"],
        layer_through=int(r["_layer"].sum()), layer_pairs=r.get("layer_pairs", {}), layer_regions=region_counts(C.skin_bone, r["_layer"], 4),
        islands_drifting=int((r["_isl_drift"] > DRIFT_LIMIT).sum()),
        island_max_drift_mm=round(float(r["_isl_drift"].max() * 1000), 1) if len(r["_isl_drift"]) else 0.0,
    )
    out["score"] = out["inside_new"] + out["poke"] + out["hand_verts_in_armor_new"] + out["armor_in_hands_new"] + out["stretch_edges_new"] + out["layer_through"]
    ina = in_new | inh_new
    out["_armor_red"] = ina
    out["_skin_red"] = r["_poke"] | r["_layer"] | np.pad(hand_new, (C.hand_off, len(r["_poke"]) - C.hand_off - len(hand_new)))
    out["_armor_orange"] = np.zeros(nA, bool)
    out["_stretch_new"] = st_new
    out["_drift"] = r["_drift"]
    return out


# ----------------------------------------------------------------- render

def setup_render(C, args):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "VERTEX"
    sc.display.shading.background_type = "WORLD"
    sc.display.shading.background_color = (.04, .04, .05)
    sc.display.shading.show_backface_culling = False
    try:
        sc.view_settings.view_transform = "Standard"
    except Exception:
        pass
    sc.render.image_settings.file_format = "PNG"
    sc.render.resolution_percentage = 100
    cd = bpy.data.cameras.new("cs_cam")
    cd.type = "ORTHO"
    cd.ortho_scale = 2.3
    cam = bpy.data.objects.new("cs_cam", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    C.cam = cam
    # display copy of the armor (no modifiers): receives the simulated positions
    disp = C.armor.copy()
    disp.data = C.armor.data.copy()
    disp.name = "cs_armor_disp"
    disp.modifiers.clear()
    disp.vertex_groups.clear()
    disp.parent = None
    disp.matrix_world = Matrix.Identity(4)
    sc.collection.objects.link(disp)
    C.disp = disp
    for o in bpy.data.objects:
        o.hide_render = True
    vis = [disp] + C.skin_obs + C.extra_obs
    for o in vis:
        o.hide_render = False
        o.hide_set(False)
        me = o.data
        if "viz" in me.color_attributes:
            me.color_attributes.remove(me.color_attributes["viz"])
        me.color_attributes.new("viz", "FLOAT_COLOR", "POINT")
        me.color_attributes.active_color_name = "viz"
        me.color_attributes.render_color_index = me.color_attributes.find("viz")


def paint(ob, base, red=None, orange=None):
    me = ob.data
    n = len(me.vertices)
    rgba = np.empty((n, 4), np.float32)
    rgba[:] = (*base, 1.0)
    if orange is not None:
        rgba[orange] = ORANGE
    if red is not None:
        rgba[red] = RED
    me.color_attributes["viz"].data.foreach_set("color", rgba.ravel())
    me.update()


def show_frame(C, f):
    """Puts the character at frame f and paints the simulated armor and the penetrations."""
    R = C.rec[f]
    apply_pose(C.arm, C.specs[f], C.locs[f])
    me = C.disp.data
    me.vertices.foreach_set("co", R["A"].astype(np.float32).ravel())
    me.update()
    m = R["m"]
    paint(C.disp, COL_ARMOR, dilate(m["_armor_red"][:C.nA], C.edges), dilate(m["_stretch_edges_v"] | m["_drift"], C.edges))
    off = 0
    for o, e in zip(C.skin_obs, C.skin_edges):
        k = len(o.data.vertices)
        paint(o, COL_SKIN, dilate(m["_skin_red"][off:off + k], e))
        off += k
    off = C.nA
    for o, e in zip(C.extra_obs, C.extra_edges):
        k = len(o.data.vertices)
        paint(o, COL_EXTRA, dilate(m["_armor_red"][off:off + k], e))
        off += k


def render_view(C, ang_deg, size, center):
    sc = bpy.context.scene
    W, H = size
    sc.render.resolution_x, sc.render.resolution_y = W, H
    a = math.radians(ang_deg)
    cx, cy = center[0], center[1]
    C.cam.location = (cx + 3 * math.sin(a), cy - 3 * math.cos(a), 0.85)
    C.cam.rotation_euler = (math.pi / 2, 0, a)
    tmp = os.path.join(C.out, "_tmp_render.png")
    sc.render.filepath = tmp
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(tmp)
    px = np.empty(W * H * 4, dtype=np.float32)
    im.pixels.foreach_get(px)
    bpy.data.images.remove(im)
    os.remove(tmp)
    return px.reshape(H, W, 4)


def save_png(path, arr):
    H, W = arr.shape[:2]
    im = bpy.data.images.new("cs_img", W, H, alpha=True)
    im.pixels.foreach_set(np.ascontiguousarray(arr, dtype=np.float32).ravel())
    im.filepath_raw = path
    im.file_format = "PNG"
    im.save()
    bpy.data.images.remove(im)


# ----------------------------------------------------------------- main

def main():
    t_start = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--mesh", required=True)
    ap.add_argument("--body", default="female", choices=list(bl_art.SKIN_SETS))
    ap.add_argument("--out", required=True)
    ap.add_argument("--frames", type=int, default=72)
    ap.add_argument("--maxdist", type=float, default=1.0)
    ap.add_argument("--extra", nargs="*", default=[])
    ap.add_argument("--substeps", type=int, default=4)
    ap.add_argument("--iters", type=int, default=10)
    ap.add_argument("--gravity", type=float, default=9.81)
    ap.add_argument("--damping", type=float, default=0.98)
    ap.add_argument("--thickness", type=float, default=0.004)
    ap.add_argument("--small-island", type=int, default=400)
    ap.add_argument("--settle", type=int, default=60, help="settling frames of pose 0 before frame 0 (not recorded)")
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--collide-legs-only", action="store_true", help="like the Kit legs* collision body: thigh/calf/foot only")
    args = ap.parse_args(bl_art.script_args())
    os.makedirs(args.out, exist_ok=True)
    global CYCLE
    CYCLE = max(1.0, (args.frames - REST_FRAMES) / 2.0)

    C = Ctx()
    C.out = args.out
    report = dict(command=" ".join(sys.argv[sys.argv.index("--") + 1:]) if "--" in sys.argv else "", args=vars(args))
    arm = bpy.data.objects[bl_art.SKELETON]
    C.arm = arm
    C.armor = bpy.data.objects[args.mesh]
    extras = []
    for n in args.extra:
        if n in bpy.data.objects:
            extras.append(bpy.data.objects[n])
        else:
            print("EXTRA does not exist, ignored:", n)
            report.setdefault("warnings", []).append(f"extra {n} does not exist")
    C.extra_obs = extras
    # skin: does it exist and have weights?
    skin_names = bl_art.SKIN_SETS[args.body]
    skin_check = {}
    skin_obs = []
    for n in skin_names:
        ob = bpy.data.objects.get(n)
        if ob is None or ob.type != "MESH":
            skin_check[n] = "MISSING"
            continue
        _, bw = dominant_bones(ob)
        skin_check[n] = dict(verts=len(ob.data.vertices), groups=len(ob.vertex_groups), verts_with_weight=int((bw > 0).sum()))
        skin_obs.append(ob)
    report["skin_check"] = skin_check
    if len(skin_obs) < len(skin_names) or any(isinstance(v, dict) and v["verts_with_weight"] == 0 for v in skin_check.values()):
        report["error"] = "skin meshes missing or without weights"
        json.dump(report, open(os.path.join(args.out, "report.json"), "w"), indent=1)
        print("ERROR:", report["error"], skin_check)
        sys.exit(2)
    C.skin_obs = skin_obs
    C.hands_i = skin_names.index("hands_female_a") if "hands_female_a" in skin_names else 2
    hands_name = skin_obs[C.hands_i].name
    alpha = read_alpha(C.armor)
    if alpha is None:
        report["error"] = "armor without COLOR_0"
        json.dump(report, open(os.path.join(args.out, "report.json"), "w"), indent=1)
        print("ERROR: no COLOR_0")
        sys.exit(2)
    report["alpha"] = dict(verts=len(alpha), pinned=int((alpha == 0).sum()), free=int((alpha > 0).sum()), max=float(alpha.max()))

    sc = bpy.context.scene
    sc.render.fps = FPS
    base_loc = arm.location.copy()
    fwd = (arm.matrix_world.to_3x3() @ Vector((0, 1, 0))).normalized()
    S = detect_signs(arm, base_loc, fwd)
    report["signs"] = S
    report["forward_world"] = [round(x, 3) for x in fwd]

    # static geometry
    C.a_tris_own = tris_of(C.armor)
    C.edges = edges_of(C.armor)
    C.nA = len(C.armor.data.vertices)
    tris_all, off = [C.a_tris_own], C.nA
    C.extra_edges = []
    for o in extras:
        tris_all.append(tris_of(o) + off)
        off += len(o.data.vertices)
        C.extra_edges.append(edges_of(o))
    C.a_tris = np.concatenate(tris_all)
    C.skin_edges = [edges_of(o) for o in skin_obs]
    sk_tris, body_mask, toff = [], [], 0
    sk_bone = []
    tri_region = []
    for i, o in enumerate(skin_obs):
        t = tris_of(o)
        bn, _ = dominant_bones(o)
        sk_bone.append(bn)
        sk_tris.append(t + toff)
        body_mask.append(np.full(len(t), o.name != hands_name))
        tri_region.append(bn[t[:, 0]])
        if o.name == hands_name:
            C.hand_off = toff
            C.hand_tris = t
        toff += len(o.data.vertices)
    C.all_tris = np.concatenate(sk_tris)
    bm = np.concatenate(body_mask)
    C.body_tris = C.all_tris[bm]
    C.tri_region_body = np.concatenate(tri_region)[bm]
    C.skin_bone = np.concatenate(sk_bone)
    # edges / islands
    isl = bl_art._islands(C.armor)
    labs, inv, cnt = np.unique(isl, return_inverse=True, return_counts=True)
    small = [np.nonzero(inv == k)[0] for k in range(len(labs)) if cnt[k] <= args.small_island]
    C.isl_list = small
    C.isl_inv = inv
    C.tri_isl = inv[C.a_tris_own[:, 0]]
    C.isl_cnt = cnt
    C.fwd_np = np.array(fwd)
    C.armor_bone = dominant_bones(C.armor)[0]
    report["islands"] = dict(total=int(len(labs)), small=len(small), largest=sorted(cnt.tolist())[::-1][:6])

    # ---- bind pose (reference / baseline)
    apply_pose(arm, {}, base_loc)
    dg = bpy.context.evaluated_depsgraph_get()
    A0, _ = eval_mesh(C.armor, dg)
    E0 = [eval_mesh(o, dg)[0] for o in extras]
    SK0, SN0 = zip(*[eval_mesh(o, dg, True) for o in skin_obs])
    SK0, SN0 = list(SK0), list(SN0)
    C.edge_rest = np.linalg.norm(A0[C.edges[:, 0]] - A0[C.edges[:, 1]], axis=1)
    C.e_ok = C.edge_rest > 0.002
    C.T_cur = A0
    C.covered = None
    t0 = time.time()
    base = measure(C, A0, E0, SK0, SN0)
    # skin covered at rest: an outward ray up to 4 cm hits the armor
    allA = np.concatenate([A0] + E0) if E0 else A0
    bvh_a = make_bvh(allA, C.a_tris)
    skin_all = np.concatenate(SK0)
    nrm = np.concatenate(SN0)
    cov = np.zeros(len(skin_all), bool)
    for i in range(len(skin_all)):
        if bvh_a.ray_cast(Vector(skin_all[i].tolist()), Vector(nrm[i].tolist()), COVER_REACH)[0] is not None:
            cov[i] = True
    C.covered = cov
    base = measure(C, A0, E0, SK0, SN0)
    C.isl_inner = np.ones(len(labs), bool)  # any island swap counts; the report says which
    base_sum = summarize(C, base, None)
    base_sum["covered_skin_verts"] = int(cov.sum())
    report["bind_baseline"] = {k: v for k, v in base_sum.items() if not k.startswith("_")}
    floor = float(SK0[skin_names.index("feet_female_a")][:, 2].min()) if "feet_female_a" in skin_names else None
    report["floor_z"] = floor
    C.col_tris = C.all_tris
    if args.collide_legs_only:
        reg = np.concatenate(tri_region)
        legs = np.array([str(b).split("_", 1)[-1].startswith(("thigh", "calf", "foot", "toe")) for b in reg])
        C.col_tris = C.all_tris[legs]
        report["collide_legs_only_tris"] = int(legs.sum())
    sim = ClothSim(A0, C.a_tris_own, C.edges, alpha, args.maxdist, floor, args)

    # ---- animation + simulation
    C.rec, C.specs, C.locs = [], [], []
    frames = []
    pos = Vector((0, 0, 0))
    prev = None
    T_sim = 0.0
    n_total = args.frames + ELBOW_FRAMES
    for f in range(n_total):
        w = f - REST_FRAMES
        if f >= args.frames:
            w = 10000 + (f - args.frames)
        ramp = 1.0 if w < 0 else min(1.0, w / 8.0)
        spec = walk_spec(w if w >= 0 else -1, ramp if w >= 0 else 0.0, S)
        if 0 <= w < 10000:
            pos = pos + fwd * (SPEED * ramp / FPS)
        loc = base_loc + pos
        apply_pose(arm, spec, loc)
        dg = bpy.context.evaluated_depsgraph_get()
        T, _ = eval_mesh(C.armor, dg)
        E = [eval_mesh(o, dg)[0] for o in extras]
        SK, SN = zip(*[eval_mesh(o, dg, True) for o in skin_obs])
        SK, SN = list(SK), list(SN)
        Bc = np.concatenate(SK)
        ts = time.time()
        if prev is None:
            sim.x[:] = T
            sim.xp[:] = T
            for _ in range(args.settle):
                sim.step(T, T, Bc, Bc, C.col_tris)
            A = sim.x.copy()
            Bp = Bc
            Tp = T
        else:
            A = sim.step(prev[0], T, prev[1], Bc, C.col_tris).copy()
        T_sim += time.time() - ts
        prev = (T, Bc)
        C.T_cur = T
        r = measure(C, A, E, SK, SN, base)
        m = summarize(C, r, base)
        m["_stretch_edges_v"] = np.zeros(C.nA, bool)
        se = r["_stretched"] & ~r["_stretched_skin"]
        m["_stretch_edges_v"][C.edges[se].ravel()] = True
        mv = np.linalg.norm(A - C.prevA, axis=1) if getattr(C, "prevA", None) is not None else np.zeros(len(A))
        C.prevA = A
        jm = int(np.argmax(mv * (alpha > 0)))
        m["sim_move_vertex"] = dict(index=jm, alpha=round(float(alpha[jm]), 2), bone=str(C.armor_bone[jm]), island_size=int(cnt[inv[jm]]))
        m["sim_move_mm"] = round(float(mv[alpha > 0].max() * 1000), 1) if (alpha > 0).any() else 0.0
        rec = dict(frame=f, phase="rest" if w < 0 else ("elbow" if w >= 10000 else "walk"), **{k: v for k, v in m.items() if not k.startswith("_")})
        frames.append(rec)
        C.rec.append(dict(A=A, m=m))
        C.specs.append(spec)
        C.locs.append(loc.copy())
        if f % 10 == 0:
            print(f"frame {f}: layer={m['layer_through']} {m['layer_pairs']} inside_new={m['inside_new']} poke={m['poke']} hand_in_new={m['hand_verts_in_armor_new']} armor_in_hands_new={m['armor_in_hands_new']} stretch={m['stretch_edges_new']} drift={m['islands_drifting']}  t={time.time() - t_start:.0f}s")
    t_sim_total = time.time() - t_start

    # ---- aggregates
    keys = ["layer_through", "inside", "inside_new", "poke", "exposed", "hand_verts_in_armor_new", "armor_in_hands_new", "stretch_edges_new", "islands_drifting", "score"]
    walk = [fr for fr in frames if fr["phase"] != "rest"]
    rest = [fr for fr in frames if fr["phase"] == "rest"]
    totals = {k: dict(max=max(fr[k] for fr in frames), mean=round(float(np.mean([fr[k] for fr in walk or frames])), 2),
                      sum=int(sum(fr[k] for fr in walk or frames))) for k in keys}
    rest_check = {k: dict(min=min(fr[k] for fr in rest), max=max(fr[k] for fr in rest)) for k in keys} if rest else {}
    order = sorted(frames, key=lambda fr: -fr["score"])
    worst = []
    for fr in order:
        if all(abs(fr["frame"] - w2["frame"]) >= 4 for w2 in worst):
            worst.append(fr)
        if len(worst) == 4:
            break
    report["frames"] = frames
    report["totals_walk"] = totals
    report["rest_period"] = rest_check
    report["worst_frames"] = worst
    report["timing"] = dict(total_s=None, sim_s=round(T_sim, 1), sim_plus_metrics_s=round(t_sim_total, 1))

    # ---- images
    images = {}
    if not args.no_render:
        setup_render(C, args)
        wf = [fr["frame"] for fr in worst][:4]
        views = (0, 90, 180)
        size = (420, 560)
        sheet = np.zeros((size[1] * len(wf), size[0] * len(views), 4), np.float32)
        for r_i, f in enumerate(wf):
            show_frame(C, f)
            ctr = C.locs[f]
            for c_i, ang in enumerate(views):
                px = render_view(C, ang, size, ctr)
                R0 = (len(wf) - 1 - r_i) * size[1]
                sheet[R0:R0 + size[1], c_i * size[0]:(c_i + 1) * size[0]] = px
        p = os.path.join(args.out, "sheet_worst_frames.png")
        save_png(p, sheet)
        images["sheet_worst_frames"] = dict(path=p, rows_frames_top_to_bottom=wf, columns="front, side, back")
        # animation: front + side
        adir = os.path.join(args.out, "anim")
        os.makedirs(adir, exist_ok=True)
        asz = (320, 440)
        strip = {}
        for f in range(n_total):
            show_frame(C, f)
            ctr = C.locs[f]
            a = render_view(C, 0, asz, ctr)
            b = render_view(C, 90, asz, ctr)
            save_png(os.path.join(adir, f"frame_{f:04d}.png"), np.concatenate([a, b], axis=1))
            strip[f] = b
        pick = [int(round(i)) for i in np.linspace(5, n_total - 1, 12)]
        rows = [np.concatenate([strip[k] for k in pick[:6]], axis=1), np.concatenate([strip[k] for k in pick[6:]], axis=1)]
        save_png(os.path.join(args.out, "walk_strip.png"), np.concatenate(rows[::-1], axis=0))
        images["walk_strip"] = dict(path=os.path.join(args.out, "walk_strip.png"), frames_row_top_to_bottom=[pick[:6], pick[6:]], view="side")
        images["anim_frames"] = adir
        ff = shutil.which("ffmpeg")
        if ff:
            import subprocess
            mp4 = os.path.join(args.out, "walk.mp4")
            subprocess.run([ff, "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", os.path.join(adir, "frame_%04d.png"),
                            "-pix_fmt", "yuv420p", mp4], check=False)
            if os.path.exists(mp4):
                images["mp4"] = mp4
    report["images"] = images
    report["timing"]["total_s"] = round(time.time() - t_start, 1)
    with open(os.path.join(args.out, "report.json"), "w") as fh:
        json.dump(report, fh, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o))
    print("REPORT:", os.path.join(args.out, "report.json"), "time", report["timing"])
    print("TOTALS", json.dumps(totals))
    print("WORST", [(w["frame"], w["score"], w["inside_regions"], w["poke_regions"]) for w in worst])


CYCLE = 31.0
if __name__ == "__main__" or "--python" in sys.argv:
    main()
