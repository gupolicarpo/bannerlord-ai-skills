# -*- coding: utf-8 -*-
# Human morphs -> head/hands of a new race. Set the mesh names in PAIRS (and BASE_SPACE / the weight targets below) for your own race.
#   head_male_a  (100 morphs) -> myrace_head
#   hands_male_a ( 25 morphs) -> myrace_hands
# The new race's meshes have their own topology (a different vertex count), so copying by index does not work.
# Method: a Surface Deform modifier bound to the Basis of the human mesh; each source morph is turned on alone (value 1)
# and the resulting deformation of the target mesh becomes a shape key with the SAME name and SAME order (Morph_<float>),
# same slider range. The target's Basis stays the mesh as it is.
# Safe to re-run after editing the target meshes: shape keys with the same name are rebuilt.
# Use in an open session: Text Editor > Open > this file > Run Script (in Object Mode).
# Vertices far from the human skin (e.g. the tip of a pointed ear, ~3 cm out) do not use plain Surface Deform: it rotates the
# displacement by the lever arm and creates a spike at the tip. There the delta comes from the nearest point of the human skin
# (barycentric), with a linear transition between NEAR and FAR.
# Mouth: the inside is rebuilt (REBUILD_MOUTH) and bound like a hinge to the human mouth pocket: the upper half stays with the
# upper lip, the lower half moves down with the chin.
# Eyes: the target eyeball becomes a sphere cap behind the eyelid (REBUILD_EYES) and ROTATES like the human eyeball (looking
# left/right/up/down); the eyelid rim follows the human rim by position along it, at the target eye's scale.
# Ears: a pointed ear follows the human ear as a piece (scale + rotation + translation), not point by point.
# Weights: human vertex groups (head, hands, body+feet) with at most MAX_INFLUENCES bones per vertex, with an
# Armature modifier and parent on the same skeleton as the human meshes.
import math
import bpy
import bmesh
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

PAIRS = [
    # (source, target, is_head: mouth, eyes and ears get the treatment below)
    ("head_male_a", "myrace_head", True),
    ("hands_male_a", "myrace_hands", False),
]
FALLOFF = 4.0   # Surface Deform default
NEAR = 0.006    # m (world): up to here, plain Surface Deform
FAR = 0.016     # m (world): from here on, plain nearest point
# Parts that do not exist on the human (tip of a pointed ear, >FREE_FROM from the human skin): the displacement is the smooth
# (harmonic) continuation of what surrounds it, so the tip follows the base of the ear without crumpling.
FREE_FROM = 0.016
POCKET_RAYS_BLOCKED = 6  # of 9 rays forward, how many hit the mesh itself for the vertex to count as "inside the mouth"
# The original inner mouth pocket of the target (2.5 cm, few triangles, glued behind the lips) turns into a curtain when the
# mouth opens. REBUILD_MOUTH rebuilds only the INSIDE of the mouth (invisible with the mouth closed), once: the inner edge of the lips
# is pulled back in rings that touch the walls of the human pocket and the back is closed.
REBUILD_MOUTH = True
MOUTH_DEPTHS = (0.004, 0.012, 0.024, 0.036)  # m behind the lip slit, per ring
MOUTH_CURL = (0.35, 0.8, 1.0, 1.0)           # how much each ring already touches the upper/lower wall of the human pocket
MOUTH_ATTR = "bl_mouth_side"                 # 1 = upper half, 2 = lower half, 3 = corner/back
# Lips: where they touch, Surface Deform tied the edge of the lower lip to the human upper lip (the lower lip
# stretched without moving down). Near the slit each lip only sees the human lip on the same side (the lower one = the one that moves with
# the chin). The side of each vertex is found by walking along the target skin to the edge of each lip (without crossing the mouth).
LIP_REACH = 0.05     # m from the mouth center: human skin considered
LIP_CORE = 0.008     # m (along the skin) from the lip edge: up to here only the lip on the same side
LIP_ZONE = 0.016     # m: from here on the normal transfer resumes
# Eyes: the target eyeball was a flat fan glued to the eyelid rim; REBUILD_EYES (once) replaces it with a real eyeball
# (sphere cap) behind the eyelid.
REBUILD_EYES = True
EYE_TUCK = 0.0008   # m: minimum setback of the eyeball behind the eyelid rim
EYE_RADIUS = 0.012  # m: minimum eyeball radius (human ~12 mm); grows if the target's opening needs it
EYE_MARGIN = 0.004  # m: how far the cap extends past the opening (stays hidden under the eyelid when rotating)
EYE_RINGS = 5
EYE_SEGS = 24
EYE_ATTR = "bl_eye_part"                     # 1 = eyeball, 2 = skin next to the rim, 3 = eyelid rim
EYE_FALLOFF = 0.006  # m: how far the skin around the rim follows the rim's movement
EYE_ZONE = 0.034     # m from the human eyeball center: there the target skin is bound only to the human skin (never to the eyeball)
# Frame 51 = deform key "hide_ears" of the native skins.xml (group -1, key_max 1.5, auto_activate_when_ears_are_hidden):
# not a slider; the game turns it on when a helmet covers the ears. A pointed ear has to disappear into the skull.
EAR_HIDE_FRAME = 51
EAR_HIDE_KEY = "Morph_%d" % __import__("struct").unpack("I", __import__("struct").pack("f", float(EAR_HIDE_FRAME)))[0]
EAR_TUCK = 0.002     # m inward from the skull skin
# Same hierarchy as the human: an object with an identity transform under the skeleton (a raw mesh may come with scale,
# a 180 degree rotation and an offset not applied). Applied to the vertices and to all shape keys.
BASE_SPACE = [
    ("myrace_head", "head_male_a"),
    ("myrace_hands", "hands_male_a"),
    ("myrace_body", "body_male_a"),
]


def _co(data, n):
    a = np.empty(n * 3, dtype=np.float64)
    data.foreach_get("co", a)
    return a.reshape(n, 3)


def _eval_co(ob, dg):
    ob_eval = ob.evaluated_get(dg)
    me = ob_eval.to_mesh()
    try:
        return _co(me.vertices, len(me.vertices))
    finally:
        ob_eval.to_mesh_clear()


def _world(ob, local):
    M = np.array(ob.matrix_world)
    return local @ M[:3, :3].T + M[:3, 3]


def _nearest_map(src, tgt):
    """For each target vertex: nearest source triangle (world), barycentric coordinates and distance."""
    ns, nt = len(src.data.vertices), len(tgt.data.vertices)
    sw = _world(src, _co(src.data.shape_keys.key_blocks[0].data, ns))
    tw = _world(tgt, _co(tgt.data.vertices, nt))
    tris = []
    for p in src.data.polygons:
        v = p.vertices
        for j in range(1, len(v) - 1):
            tris.append((v[0], v[j], v[j + 1]))
    bvh = BVHTree.FromPolygons([tuple(p) for p in sw], tris)
    idx = np.zeros((nt, 3), dtype=np.int64)
    bary = np.zeros((nt, 3))
    dist = np.zeros(nt)
    for i, p in enumerate(tw):
        loc, _nor, fi, d = bvh.find_nearest(p)
        a, b, c = tris[fi]
        v0, v1, v2 = sw[b] - sw[a], sw[c] - sw[a], np.array(loc) - sw[a]
        d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
        den = d00 * d11 - d01 * d01
        w1 = (d11 * d20 - d01 * d21) / den if den > 1e-20 else 0.0
        w2 = (d00 * d21 - d01 * d20) / den if den > 1e-20 else 0.0
        idx[i] = (a, b, c)
        bary[i] = (1.0 - w1 - w2, w1, w2)
        dist[i] = d
    return idx, bary, dist


def _tris(ob):
    tris = []
    for p in ob.data.polygons:
        v = p.vertices
        for j in range(1, len(v) - 1):
            tris.append((v[0], v[j], v[j + 1]))
    return tris


def _inside_mouth(ob, pts, center, fwd, side, half_w):
    """Vertices inside the mouth: within the mouth box and with the forward view blocked by the mesh itself (lips)."""
    n = len(pts)
    nl = np.empty(n * 3)
    ob.data.vertices.foreach_get("normal", nl)
    nw = nl.reshape(n, 3) @ np.linalg.inv(np.array(ob.matrix_world)[:3, :3])
    nw /= np.maximum(np.linalg.norm(nw, axis=1, keepdims=True), 1e-12)
    bvh = BVHTree.FromPolygons([tuple(p) for p in pts], _tris(ob))
    dirs = []
    for a_up in (-35.0, 0.0, 35.0):
        for a_side in (-35.0, 0.0, 35.0):
            d = Matrix.Rotation(np.radians(a_up), 3, side) @ (Matrix.Rotation(np.radians(a_side), 3, 'Z') @ fwd)
            dirs.append(d.normalized())
    inside = np.zeros(n, dtype=bool)
    for i, p in enumerate(pts):
        rel = p - center
        depth = -(rel @ np.array(fwd))  # m behind the lip junction
        if abs(rel @ np.array(side)) > half_w or abs(rel[2]) > 0.025 or depth > 0.06 or depth < -0.03:
            continue
        o = Vector(p) + Vector(nw[i]) * 0.0003
        blocked = sum(1 for d in dirs if bvh.ray_cast(o, d, 0.06)[0] is not None)
        inside[i] = blocked >= POCKET_RAYS_BLOCKED
    return inside


def _human_mouth(src):
    """Human mouth: the edges of the lip junction (they stretch a lot in the mouth-open morphs) give center, width and front;
    the inner pocket (vertices whose forward view is blocked by the lips) is split by what it DOES: the half that
    moves down with the chin in the morph that lowers the chin the most is the lower one."""
    ns = len(src.data.vertices)
    sk = src.data.shape_keys.key_blocks
    e = np.empty(len(src.data.edges) * 2, dtype=np.int64)
    src.data.edges.foreach_get("vertices", e)
    e = e.reshape(-1, 2)
    s0 = _world(src, _co(sk[0].data, ns))
    L0 = np.maximum(np.linalg.norm(s0[e[:, 0]] - s0[e[:, 1]], axis=1), 1e-9)
    ratios = []
    for kb in sk[1:]:
        s = _world(src, _co(kb.data, ns))
        ratios.append((np.linalg.norm(s[e[:, 0]] - s[e[:, 1]], axis=1) / L0, s))
    ratios.sort(key=lambda r: r[0].max(), reverse=True)
    if not ratios or ratios[0][0].max() < 4.0:
        return None
    stretched = np.zeros(len(e), dtype=bool)
    for r, _s in ratios[:5]:
        stretched |= r > 3.0
    lips = e[stretched]
    mid = (s0[lips[:, 0]] + s0[lips[:, 1]]) / 2
    lo, hi = mid.min(axis=0), mid.max(axis=0)
    center = (lo + hi) / 2
    half_w = (hi[0] - lo[0]) / 2 + 0.008
    head_c = (s0.min(axis=0) + s0.max(axis=0)) / 2
    fwd = Vector((center[0] - head_c[0], center[1] - head_c[1], 0.0)).normalized()
    side = fwd.cross(Vector((0, 0, 1))).normalized()
    src_in = _inside_mouth(src, s0, center, fwd, side, half_w)
    if not src_in.any():
        return None
    dz = min((s[:, 2] - s0[:, 2] for _r, s in ratios), key=lambda d: d[src_in].min())
    lower_h = dz < 0.5 * dz[src_in].min()
    parts = {"upper": [], "lower": [], "all": []}
    for t in _tris(src):
        t_l = list(t)
        if src_in[t_l].all():
            parts["all"].append(t)
            if lower_h[t_l].all():
                parts["lower"].append(t)
            elif not lower_h[t_l].any():
                parts["upper"].append(t)
    if not parts["upper"] or not parts["lower"]:
        return None
    lips = {"lip_up": [], "lip_lo": []}
    for t in _tris(src):
        t_l = list(t)
        if np.linalg.norm(s0[t_l].mean(axis=0) - center) > LIP_REACH:
            continue
        if lower_h[t_l].all():
            lips["lip_lo"].append(t)
        elif not lower_h[t_l].any():
            lips["lip_up"].append(t)
    parts.update(lips)
    pts = [tuple(p) for p in s0]
    hm = {"center": center, "fwd": fwd, "side": side, "half_w": half_w, "s0": s0}
    for k, tris in parts.items():
        hm[k] = (BVHTree.FromPolygons(pts, tris), tris)
    print("[morphs] human mouth: center (%.3f, %.3f, %.3f), width %.3f m, pocket %d/%d triangles (upper/lower)" % (
        center[0], center[1], center[2], 2 * half_w, len(parts["upper"]), len(parts["lower"])))
    return hm


def _rebuild_mouth(tgt, hm):
    """Rebuilds the inner mouth pocket of the target (once; marks the mesh): deletes the original pocket, pulls the inner edge of the
    lips back in rings that touch the walls of the human pocket and closes the back. Each new vertex stores in the
    MOUTH_ATTR attribute which side of the hinge it is on (1 = upper, 2 = lower, 3 = corner/back)."""
    me = tgt.data
    if me.get("bl_mouth_rebuilt"):
        return
    n = len(me.vertices)
    tw = _world(tgt, _co(me.vertices, n))
    pocket = _inside_mouth(tgt, tw, hm["center"], hm["fwd"], hm["side"], hm["half_w"])
    if not pocket.any():
        print("[morphs] %s: mouth pocket not found; mesh untouched" % tgt.name)
        return
    M = tgt.matrix_world
    Mi = M.inverted()
    if me.shape_keys:
        tgt.shape_key_clear()  # the Morph_ keys are rebuilt right after; the mesh stays at the Basis
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    n_faces_before = len(bm.faces)
    layer = bm.verts.layers.int.get(MOUTH_ATTR) or bm.verts.layers.int.new(MOUTH_ATTR)
    for v in bm.verts:
        v[layer] = 0
    bmesh.ops.delete(bm, geom=[bm.verts[i] for i in np.flatnonzero(pocket)], context='VERTS')
    center = Vector(hm["center"])
    side, fwd = hm["side"], hm["fwd"]
    # edge opened by the removal (only the mouth's; the neck is left out)
    nbr = {}
    for e in bm.edges:
        if e.is_boundary:
            a, b = e.verts
            pa, pb = M @ a.co, M @ b.co
            if max(abs((pa - center).dot(side)), abs((pb - center).dot(side))) < hm["half_w"] + 0.01 and abs(pa.z - center.z) < 0.03:
                nbr.setdefault(a, []).append(b)
                nbr.setdefault(b, []).append(a)
    loops, seen = [], set()
    for v0 in nbr:
        if v0 in seen or len(nbr[v0]) != 2:
            continue
        loop, prev, cur = [v0], None, v0
        seen.add(v0)
        while True:
            nxt = [x for x in nbr[cur] if x is not prev]
            if not nxt or len(nbr[cur]) != 2:
                loop = None
                break
            prev, cur = cur, nxt[0]
            if cur is v0:
                break
            loop.append(cur)
            seen.add(cur)
        if loop:
            loops.append(loop)
    if len(loops) != 1:
        bm.free()
        print("[morphs] %s: inner lip edge is not a single ring (%d); mesh untouched" % (tgt.name, len(loops)))
        return
    ring0 = loops[0]
    P = [M @ v.co for v in ring0]
    s_of = [(p - center).dot(side) for p in P]
    i_a, i_b = int(np.argmin(s_of)), int(np.argmax(s_of))
    m = len(ring0)
    arc1 = [(i_a + k) % m for k in range((i_b - i_a) % m + 1)]
    arc2 = [(i_b + k) % m for k in range((i_a - i_b) % m + 1)]
    up_arc = arc1 if np.mean([P[i].z for i in arc1]) > np.mean([P[i].z for i in arc2]) else arc2
    label = [2] * m
    for i in up_arc:
        label[i] = 1
    label[i_a] = label[i_b] = 3
    back = -fwd
    rings = [ring0]
    for d, curl in zip(MOUTH_DEPTHS, MOUTH_CURL):
        ring = []
        for i, p in enumerate(P):
            q = p + back * d
            target_z = center.z
            if label[i] != 3:
                bvh = hm["upper"][0] if label[i] == 1 else hm["lower"][0]
                hit = bvh.ray_cast(Vector((q.x, q.y, center.z)), Vector((0, 0, 1 if label[i] == 1 else -1)), 0.05)
                target_z = hit[0].z if hit[0] is not None else center.z + (0.01 if label[i] == 1 else -0.01)
            q.z = p.z + (target_z - p.z) * curl
            v = bm.verts.new(Mi @ q)
            v[layer] = label[i]
            ring.append(v)
        rings.append(ring)
    for r0, r1 in zip(rings[:-1], rings[1:]):
        for i in range(m):
            j = (i + 1) % m
            bm.faces.new((r0[i], r0[j], r1[j], r1[i])).smooth = True
    last = rings[-1]
    c = bm.verts.new(Mi @ (sum((M @ v.co for v in last), Vector()) / m))
    c[layer] = 3
    for i in range(m):
        bm.faces.new((last[i], last[(i + 1) % m], c)).smooth = True
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    # the outer skin must keep facing out of the head (otherwise the recalc flipped everything)
    head_c = sum((M @ v.co for v in bm.verts), Vector()) / len(bm.verts)
    out = [((M.to_3x3() @ f.normal).dot(M @ f.calc_center_median() - head_c) > 0) for f in bm.faces
           if ((M @ f.calc_center_median()) - center).length > 0.06]
    if out and sum(out) < len(out) / 2:
        bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    bm.to_mesh(me)
    bm.free()
    me.update()
    me["bl_mouth_rebuilt"] = True
    print("[morphs] %s: mouth pocket rebuilt: %d old vertices deleted, lip ring with %d vertices, %d rings + back; faces %d -> %d" % (
        tgt.name, int(pocket.sum()), m, len(MOUTH_DEPTHS), n_faces_before, len(me.polygons)))


def _lip_binding(tgt, hm):
    """Lip skin near the slit bound only to the human lip on the same side (see LIP_*). Returns None or a dict with
    idx/bary/weight per vertex."""
    import heapq
    me = tgt.data
    attr = me.attributes.get(MOUTH_ATTR)
    if attr is None or "lip_up" not in hm:
        return None
    n = len(me.vertices)
    lab = np.empty(n, dtype=np.int32)
    attr.data.foreach_get("value", lab)
    pocket = lab > 0
    e = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", e)
    e = e.reshape(-1, 2)
    tw = _world(tgt, _co(me.vertices, n))
    adj = [[] for _ in range(n)]
    side0 = np.zeros(n, dtype=np.int64)  # lip edge: 1 = upper, 2 = lower, 3 = corner
    for a, b in e:
        adj[a].append(b)
        adj[b].append(a)
        for x, y in ((a, b), (b, a)):
            if not pocket[x] and pocket[y] and lab[y] in (1, 2):
                side0[x] = lab[y] if side0[x] in (0, lab[y]) else 3

    def walk(seed):
        dist = np.full(n, np.inf)
        heap = [(0.0, int(v)) for v in np.flatnonzero(seed)]
        for _d, v in heap:
            dist[v] = 0.0
        heapq.heapify(heap)
        while heap:
            d, v = heapq.heappop(heap)
            if d > dist[v] or d > LIP_ZONE:
                continue
            for u in adj[v]:
                if pocket[u]:
                    continue
                nd = d + float(np.linalg.norm(tw[u] - tw[v]))
                if nd < dist[u]:
                    dist[u] = nd
                    heapq.heappush(heap, (nd, u))
        return dist

    du, dl = walk(side0 == 1), walk(side0 == 2)
    dmin = np.minimum(du, dl)
    w = np.clip(1.0 - (dmin - LIP_CORE) / (LIP_ZONE - LIP_CORE), 0.0, 1.0)
    w *= np.clip(np.abs(np.nan_to_num(du - dl, nan=0.0, posinf=1.0, neginf=1.0)) / 0.004, 0.0, 1.0)  # corner: both sides near
    w[~np.isfinite(dmin) | pocket] = 0.0
    # first ring inside the mouth (right behind the lip edge): follows its own lip, otherwise it shows between
    # the lips like "teeth" when the lip thins (smile, pressed lips)
    ring1 = np.zeros(n, dtype=bool)
    for a, b in e:
        for x, y in ((a, b), (b, a)):
            if pocket[x] and lab[x] in (1, 2) and side0[y] == lab[x]:
                ring1[x] = True
    w[ring1] = 1.0
    du[ring1 & (lab == 1)], dl[ring1 & (lab == 1)] = 0.0, 1.0
    du[ring1 & (lab == 2)], dl[ring1 & (lab == 2)] = 1.0, 0.0
    s0 = hm["s0"]
    idx = np.zeros((n, 3), dtype=np.int64)
    bary = np.zeros((n, 3))
    for i in np.flatnonzero(w > 0):
        bvh, tris = hm["lip_up"] if du[i] < dl[i] else hm["lip_lo"]
        loc, _nor, fi, _d = bvh.find_nearest(Vector(tw[i]))
        if loc is None:
            w[i] = 0.0
            continue
        a, b, c = tris[fi]
        v0, v1, v2 = s0[b] - s0[a], s0[c] - s0[a], np.array(loc) - s0[a]
        d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
        den = d00 * d11 - d01 * d01
        w1 = (d11 * d20 - d01 * d21) / den if den > 1e-20 else 0.0
        w2 = (d00 * d21 - d01 * d20) / den if den > 1e-20 else 0.0
        idx[i] = (a, b, c)
        bary[i] = (1.0 - w1 - w2, w1, w2)
    mask = w > 0
    print("[morphs] lips: %d vertices bound to the lip on the same side (%d upper, %d lower)" % (
        int(mask.sum()), int((mask & (du < dl)).sum()), int((mask & (du >= dl)).sum())))
    return {"mask": mask, "idx": idx, "bary": bary, "w": w}


def _mouth_binding(tgt, hm):
    """Vertices of the rebuilt pocket bound to the correct half of the human pocket (hinge)."""
    n = len(tgt.data.vertices)
    mask = np.zeros(n, dtype=bool)
    attr = tgt.data.attributes.get(MOUTH_ATTR)
    if attr is None:
        return mask, None, None
    lab = np.empty(n, dtype=np.int32)
    attr.data.foreach_get("value", lab)
    s0 = hm["s0"]
    tw = _world(tgt, _co(tgt.data.vertices, n))
    idx = np.zeros((n, 3), dtype=np.int64)
    bary = np.zeros((n, 3))
    for i in np.flatnonzero(lab > 0):
        bvh, tris = hm[{1: "upper", 2: "lower"}.get(int(lab[i]), "all")]
        loc, _nor, fi, _d = bvh.find_nearest(Vector(tw[i]))
        if loc is None:
            continue
        a, b, c = tris[fi]
        v0, v1, v2 = s0[b] - s0[a], s0[c] - s0[a], np.array(loc) - s0[a]
        d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
        den = d00 * d11 - d01 * d01
        w1 = (d11 * d20 - d01 * d21) / den if den > 1e-20 else 0.0
        w2 = (d00 * d21 - d01 * d20) / den if den > 1e-20 else 0.0
        idx[i] = (a, b, c)
        bary[i] = (1.0 - w1 - w2, w1, w2)
        mask[i] = True
    return mask, idx, bary


def _real_border_loops(ob, pts):
    """REAL border rings (without the UV seam pair: vertices duplicated in the same place do not count)."""
    from mathutils.kdtree import KDTree
    kd = KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    nbr = {}
    for e in bm.edges:
        if e.is_boundary:
            a, b = e.verts[0].index, e.verts[1].index
            if len(kd.find_range(pts[a], 1e-5)) == 1 and len(kd.find_range(pts[b], 1e-5)) == 1:
                nbr.setdefault(a, []).append(b)
                nbr.setdefault(b, []).append(a)
    bm.free()
    loops, seen = [], set()
    for v0 in nbr:
        if v0 in seen:
            continue
        comp, stack = [], [v0]
        seen.add(v0)
        while stack:
            x = stack.pop()
            comp.append(x)
            for y in nbr[x]:
                if y not in seen:
                    seen.add(y)
                    stack.append(y)
        loops.append(comp)
    return loops, nbr


def _human_eyes(src):
    """Human eyes: eyeballs = small pieces of the mesh inside the eyelid openings (small real borders in
    front, above the middle of the head). Returns the BVH of the eyeballs and the BVH of the rest (eyelids and skin)."""
    ns = len(src.data.vertices)
    s0 = _world(src, _co(src.data.shape_keys.key_blocks[0].data, ns))
    head_c = (s0.min(axis=0) + s0.max(axis=0)) / 2
    loops, nbr = _real_border_loops(src, s0)
    eyes = []
    for comp in loops:
        P = s0[comp]
        per = sum(np.linalg.norm(s0[a] - s0[b]) for a in comp for b in nbr[a]) / 2
        if per < 0.15 and P[:, 1].mean() < head_c[1] and P[:, 2].mean() > head_c[2]:
            eyes.append(comp)
    if not eyes:
        return None
    eye_c = [s0[c].mean(axis=0) for c in eyes]
    bm = bmesh.new()
    bm.from_mesh(src.data)
    bm.verts.ensure_lookup_table()
    comp_of = -np.ones(ns, dtype=np.int64)
    cid = 0
    for v in bm.verts:
        if comp_of[v.index] >= 0:
            continue
        stack = [v]
        comp_of[v.index] = cid
        while stack:
            x = stack.pop()
            for e in x.link_edges:
                y = e.other_vert(x)
                if comp_of[y.index] < 0:
                    comp_of[y.index] = cid
                    stack.append(y)
        cid += 1
    bm.free()
    balls = set()
    for c in range(cid):
        members = np.flatnonzero(comp_of == c)
        if len(members) < 200 and min(np.linalg.norm(s0[members].mean(axis=0) - ec) for ec in eye_c) < 0.015:
            balls.add(c)
    if not balls:
        return None
    tris = _tris(src)
    ball_t = [t for t in tris if comp_of[t[0]] in balls]
    skin_t = [t for t in tris if comp_of[t[0]] not in balls]
    ball_v = np.isin(comp_of, list(balls))
    centers = [s0[comp_of == c].mean(axis=0) for c in balls]
    pts = [tuple(p) for p in s0]
    print("[morphs] human eyes: %d eyeballs (%d vertices), %d eyelid/eyeball borders" % (len(balls), int(ball_v.sum()), len(eyes)))
    return {"s0": s0, "centers": centers, "ball_v": ball_v, "ball": (BVHTree.FromPolygons(pts, ball_t), ball_t),
            "skin": (BVHTree.FromPolygons(pts, skin_t), skin_t)}


def _sphere_fit(P):
    """Least-squares sphere: returns (center, radius)."""
    A = np.c_[2.0 * P, np.ones(len(P))]
    b = (P ** 2).sum(axis=1)
    x = np.linalg.lstsq(A, b, rcond=None)[0]
    c = x[:3]
    return c, float(np.sqrt(max(x[3] + c @ c, 0.0)))


def _rebuild_eyes(tgt, he, fwd):
    """Replaces the target's eyeball with a real one (once; marks the mesh). The target eyeball was an almost flat fan the size of
    the opening, glued to the eyelid rim: it did not close under the eyelid and could not look sideways
    without opening a hole. Now the fan goes away, the eyelid keeps a free rim (like the human one) and a sphere
    cap larger than the opening goes in behind it, rotating around its own center.
    EYE_ATTR attribute: 1 = eyeball, 3 = eyelid rim, 2 = skin around the rim."""
    me = tgt.data
    if me.get("bl_eyes_rebuilt"):
        return
    M = tgt.matrix_world
    Mi = M.inverted()
    if me.shape_keys:
        tgt.shape_key_clear()  # the Morph_ keys are rebuilt right after; the mesh stays at the Basis
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    layer = bm.verts.layers.int.get(EYE_ATTR) or bm.verts.layers.int.new(EYE_ATTR)
    for v in bm.verts:
        v[layer] = 0
    back = -fwd
    side = fwd.cross(Vector((0, 0, 1))).normalized()
    up = side.cross(fwd).normalized()
    bvh_ball = he["ball"][0]
    done = 0
    for ec in he["centers"]:
        ecv = Vector(ec)
        cand = [v for v in bm.verts if ((M @ v.co) - ecv).length < 0.02]
        if not cand:
            continue
        center = max(cand, key=lambda v: len(v.link_edges))
        if len(center.link_edges) < 10:
            print("[morphs] %s: eye near (%.3f, %.3f, %.3f) without an eyeball fan; untouched" % (tgt.name, ec[0], ec[1], ec[2]))
            continue
        rim = list({v.index: v for f in center.link_faces for v in f.verts if v.index != center.index}.values())
        apex = M @ center.co
        rim_w = [M @ v.co for v in rim]
        # the target eyeball stays at least 0.6 mm behind the human eyeball (the human eyelid passes in front of it)
        ahead = 0.0
        for p in [apex] + rim_w:
            loc, nor, _fi, d = bvh_ball.find_nearest(p)
            if loc is not None and (p - loc).dot(nor) > 0:
                ahead = max(ahead, d)
        apex = apex + back * max(EYE_TUCK, ahead + 0.0006)
        flat = [(p - apex) - (p - apex).dot(back) * back for p in rim_w]
        r_open = max(f.length for f in flat)
        r = max(EYE_RADIUS, (r_open + EYE_MARGIN) / math.sin(math.radians(70.0)))
        rim_depth = sum((p - apex).dot(back) for p in rim_w) / len(rim_w)  # how far the rim is behind the apex
        sag = r - math.sqrt(max(r * r - r_open * r_open, 0.0))           # how far the sphere is behind the apex at the rim
        if sag < rim_depth + 0.0005:
            apex = apex + back * (rim_depth + 0.0005 - sag)
        C = apex + back * r
        theta_max = math.asin(min(0.97, (r_open + EYE_MARGIN) / r))
        # eyelid rim (3) and the skin around it up to EYE_FALLOFF (2), before deleting the fan
        for rv in rim:
            rv[layer] = 3
        for v in bm.verts:
            if v[layer] == 0 and v is not center and min(((M @ v.co) - q).length for q in rim_w) < EYE_FALLOFF:
                v[layer] = 2
        bmesh.ops.delete(bm, geom=[center], context='VERTS')  # the fan goes away; the eyelid keeps a free rim
        v_apex = bm.verts.new(Mi @ apex)
        v_apex[layer] = 1
        rings = []
        for i in range(1, EYE_RINGS + 1):
            th = theta_max * i / EYE_RINGS
            ring = []
            for j in range(EYE_SEGS):
                ph = 2.0 * math.pi * j / EYE_SEGS
                d = fwd * math.cos(th) + (side * math.cos(ph) + up * math.sin(ph)) * math.sin(th)
                v = bm.verts.new(Mi @ (C + d * r))
                v[layer] = 1
                ring.append(v)
            rings.append(ring)
        new_faces = [bm.faces.new((v_apex, rings[0][j], rings[0][(j + 1) % EYE_SEGS])) for j in range(EYE_SEGS)]
        for a, b in zip(rings[:-1], rings[1:]):
            for j in range(EYE_SEGS):
                k = (j + 1) % EYE_SEGS
                new_faces.append(bm.faces.new((a[j], a[k], b[k], b[j])))
        for f in new_faces:
            f.smooth = True
            f.normal_update()
            if (M.to_3x3() @ f.normal).dot((M @ f.calc_center_median()) - C) < 0:
                f.normal_flip()
        done += 1
        print("[morphs] %s: new eyeball (sphere r=%.1f mm, opening %.1f mm, cap %.0f degrees, %d vertices) behind the eyelid" % (
            tgt.name, 1000 * r, 1000 * r_open, math.degrees(theta_max), 1 + EYE_RINGS * EYE_SEGS))
    if done:
        bm.normal_update()
        bm.to_mesh(me)
        me.update()
        me["bl_eyes_rebuilt"] = True
    bm.free()


def _eye_binding(tgt, he):
    """Target eyeball bound to the human eyeball; eyelid next to the rim bound only to human skin/eyelid (never to the eyeball)."""
    n = len(tgt.data.vertices)
    mask = np.zeros(n, dtype=bool)
    attr = tgt.data.attributes.get(EYE_ATTR)
    if attr is None:
        return mask, None, None
    lab = np.empty(n, dtype=np.int32)
    attr.data.foreach_get("value", lab)
    s0 = he["s0"]
    tw = _world(tgt, _co(tgt.data.vertices, n))
    idx = np.zeros((n, 3), dtype=np.int64)
    bary = np.zeros((n, 3))
    # skin around the eye (the target eye is larger: part of the eyelid sits over the human eyeball) only sees skin
    near_eye = np.zeros(n, dtype=bool)
    for ec in he["centers"]:
        near_eye |= np.linalg.norm(tw - ec, axis=1) < EYE_ZONE
    for i in np.flatnonzero((lab == 1) | (near_eye & (lab != 1))):
        bvh, tris = he["ball"] if lab[i] == 1 else he["skin"]
        loc, _nor, fi, _d = bvh.find_nearest(Vector(tw[i]))
        if loc is None:
            continue
        a, b, c = tris[fi]
        v0, v1, v2 = s0[b] - s0[a], s0[c] - s0[a], np.array(loc) - s0[a]
        d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
        den = d00 * d11 - d01 * d01
        w1 = (d11 * d20 - d01 * d21) / den if den > 1e-20 else 0.0
        w2 = (d00 * d21 - d01 * d20) / den if den > 1e-20 else 0.0
        idx[i] = (a, b, c)
        bary[i] = (1.0 - w1 - w2, w1, w2)
        mask[i] = True
    return mask, idx, bary


def _order_loop(nbr, comp):
    start = comp[0]
    order, prev, cur = [start], None, start
    while True:
        nxt = [x for x in nbr[cur] if x != prev]
        if not nxt:
            break
        prev, cur = cur, nxt[0]
        if cur == start:
            break
        order.append(cur)
    return order


def _lid_arcs(pts, order, cx):
    """Upper and lower arcs of an eyelid rim, each from the inner corner (near the nose) to the outer one."""
    m = len(order)
    off = np.abs(pts[order, 0] - cx)
    inner, outer = int(np.argmin(off)), int(np.argmax(off))
    a1 = [order[(inner + k) % m] for k in range((outer - inner) % m + 1)]
    a2 = [order[(inner - k) % m] for k in range((inner - outer) % m + 1)]
    return (a1, a2) if pts[a1, 2].mean() > pts[a2, 2].mean() else (a2, a1)


def _arc_param(pts, arc):
    L = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pts[arc], axis=0), axis=1))])
    return L / max(L[-1], 1e-9)


def _arc_at(vals, par, t):
    j = int(np.clip(np.searchsorted(par, t), 1, len(par) - 1))
    u = (t - par[j - 1]) / max(par[j] - par[j - 1], 1e-9)
    return vals[j - 1] * (1.0 - u) + vals[j] * u


def _eye_rims(src, tgt, he):
    """Target eyelid rim bound to the human eyelid rim by POSITION along it (inner corner -> outer),
    with the movement scaled by the target eye's height at that point: the target eye (larger, another shape) closes in the
    same proportion as the human. Eyelid skin near the rim blends this with the normal transfer up to EYE_FALLOFF."""
    attr = tgt.data.attributes.get(EYE_ATTR)
    if attr is None:
        return None
    nt = len(tgt.data.vertices)
    lab = np.empty(nt, dtype=np.int32)
    attr.data.foreach_get("value", lab)
    s0 = he["s0"]
    cx = (s0[:, 0].min() + s0[:, 0].max()) / 2
    tw = _world(tgt, _co(tgt.data.vertices, nt))
    h_loops, h_nbr = _real_border_loops(src, s0)
    h_lids = [c for c in h_loops if not he["ball_v"][c].any() and len(c) >= 8
              and min(np.linalg.norm(s0[c].mean(axis=0) - ec) for ec in he["centers"]) < 0.02]
    e_loops, e_nbr = _real_border_loops(tgt, tw)
    e_lids = [c for c in e_loops if (lab[c] == 3).all()]
    rims, near = [], []
    for ce in e_lids:
        sgn = np.sign(tw[ce, 0].mean() - cx)
        ch = [c for c in h_lids if np.sign(s0[c, 0].mean() - cx) == sgn]
        if not ch:
            continue
        hup, hlo = _lid_arcs(s0, _order_loop(h_nbr, ch[0]), cx)
        eup, elo = _lid_arcs(tw, _order_loop(e_nbr, ce), cx)
        hp = {"up": _arc_param(s0, hup), "lo": _arc_param(s0, hlo)}
        ep = {"up": _arc_param(tw, eup), "lo": _arc_param(tw, elo)}
        harc, earc = {"up": hup, "lo": hlo}, {"up": eup, "lo": elo}
        seen = set()
        for side, other in (("up", "lo"), ("lo", "up")):
            for vi, t in zip(earc[side], ep[side]):
                if vi in seen:
                    continue
                seen.add(vi)
                h_h = np.linalg.norm(_arc_at(s0[harc[side]], hp[side], t) - _arc_at(s0[harc[other]], hp[other], t))
                h_e = np.linalg.norm(_arc_at(tw[earc[side]], ep[side], t) - _arc_at(tw[earc[other]], ep[other], t))
                sc = float(np.clip(h_e / h_h, 0.5, 2.0)) if h_h > 0.001 else 1.0
                u = _arc_at(s0[harc[side]], hp[side], t) - _arc_at(s0[harc[other]], hp[other], t)
                u = u / h_h if h_h > 0.001 else np.zeros(3)
                rims.append((int(vi), np.array(harc[side]), hp[side], float(t), sc, u, np.array(harc[other]), hp[other]))
    if not rims:
        return None
    rim_idx = np.array([r[0] for r in rims])
    for vi in np.flatnonzero(lab == 2):
        d = np.linalg.norm(tw[rim_idx] - tw[vi], axis=1)
        j = int(np.argmin(d))
        f = float(np.clip(1.0 - d[j] / EYE_FALLOFF, 0.0, 1.0))
        if f > 0:
            near.append((int(vi), j, f))
    mask = np.zeros(nt, dtype=bool)
    mask[rim_idx] = True
    for vi, _j, _f in near:
        mask[vi] = True
    print("[morphs] eyelid rims: %d loops, %d vertices bound to the human rim, %d in the surrounding skin" % (
        len(e_lids), len(rims), len(near)))
    return {"rim": rims, "near": near, "mask": mask}


def _umeyama(X, Y, with_scale=True):
    """Similarity (scale, rotation, translation) taking X to Y in the least-squares sense (scale 1 if with_scale=False)."""
    mx, my = X.mean(axis=0), Y.mean(axis=0)
    Xc, Yc = X - mx, Y - my
    S = Yc.T @ Xc / len(X)
    U, D, Vt = np.linalg.svd(S)
    F = np.eye(3)
    if np.linalg.det(U @ Vt) < 0:
        F[2, 2] = -1.0
    R = U @ F @ Vt
    var = (Xc ** 2).sum() / len(X)
    c = float(np.trace(np.diag(D) @ F) / var) if (var > 1e-12 and with_scale) else 1.0
    return c, R, my - c * R @ mx


def _ear_rig(src, tgt):
    """Ear: the target's ear follows the human ear as a PIECE (scale + rotation + translation), not point by point, so a
    pointed (much larger) ear does not crumple when the human one shrinks. Human ear = vertices moved by the ear morphs
    (morphs with the displacement concentrated on the sides of the head). Weight on the target: 0 on the skull (normal
    transfer) up to 1 where the ear has already left the skull."""
    ns, nt = len(src.data.vertices), len(tgt.data.vertices)
    sk = src.data.shape_keys.key_blocks
    s0 = _world(src, _co(sk[0].data, ns))
    cx = (s0[:, 0].min() + s0[:, 0].max()) / 2
    half = (s0[:, 0].max() - s0[:, 0].min()) / 2
    # behind the temples (the head faces -y): removes cheek/temple from the face-width morphs
    y_back = s0[:, 1].min() + 0.35 * (s0[:, 1].max() - s0[:, 1].min())
    lateral = (np.abs(s0[:, 0] - cx) > 0.65 * half) & (s0[:, 1] > y_back)
    S = [_world(src, _co(kb.data, ns)) for kb in sk[1:]]
    ear = np.zeros(ns, dtype=bool)
    for s in S:
        m = np.linalg.norm(s - s0, axis=1)
        tot = (m ** 2).sum()
        j = int(np.argmax(m))
        # ear morph: the largest displacement is at the outer edge of the head, behind the temples
        if tot > 0 and m.max() > 0.002 and abs(s0[j, 0] - cx) > 0.8 * half and s0[j, 1] > y_back \
                and (m[lateral] ** 2).sum() / tot > 0.6:
            ear |= lateral & (m > 0.15 * m.max())
    n_w = np.zeros(nt)
    side = np.zeros(nt, dtype=np.int64)
    if ear.sum() < 10:
        return None
    tris = _tris(src)
    skull = [t for t in tris if not ear[list(t)].any()]
    bvh_skull = BVHTree.FromPolygons([tuple(p) for p in s0], skull)
    zlo, zhi = s0[ear, 2].min() - 0.01, s0[ear, 2].max() + 0.06
    tw = _world(tgt, _co(tgt.data.vertices, nt))
    for i, p in enumerate(tw):
        if abs(p[0] - cx) < 0.6 * half or not (zlo < p[2] < zhi) or p[1] < y_back - 0.01:
            continue
        d = bvh_skull.find_nearest(Vector(p))[3]
        n_w[i] = np.clip((d - 0.003) / 0.008, 0.0, 1.0)
        side[i] = 1 if p[0] > cx else -1
    print("[morphs] human ear: %d vertices; target ear (weight>0): %d vertices (%d whole piece)" % (
        int(ear.sum()), int((n_w > 0).sum()), int((n_w >= 1).sum())))
    return {"w": n_w, "side": side, "ear": ear, "S": S, "s0": s0, "cx": cx, "skull": bvh_skull}


def _ear_delta(tgt_world, n_w, side, ear, s0, s_k, cx):
    """Displacement (world) of the target ear in a morph: similarity of the human ear on the same side."""
    out = np.zeros_like(tgt_world)
    for sgn in (1, -1):
        hs = ear & ((s0[:, 0] > cx) if sgn > 0 else (s0[:, 0] < cx))
        ts = (n_w > 0) & (side == sgn)
        if hs.sum() < 4 or not ts.any():
            continue
        c, R, t = _umeyama(s0[hs], s_k[hs])
        P = tgt_world[ts]
        out[ts] = (c * P @ R.T + t) - P
    return out


# ---------------------------------------------------------------- weights
WEIGHTS = [
    # (sources, target)
    (("head_male_a",), "myrace_head"),
    (("hands_male_a",), "myrace_hands"),
    (("body_male_a", "feet_male_a"), "myrace_body"),
]
MAX_INFLUENCES = 3  # bones per vertex: same as the base human meshes


def transfer_weights(src_names, tgt):
    """Weights (vertex groups) from the human to the target by the nearest point of the human skin (barycentric), at most
    MAX_INFLUENCES bones per vertex, sum 1. Binds the target to the same skeleton (Armature modifier + parent keeping the
    position), like the human meshes."""
    srcs = [bpy.data.objects[n] for n in src_names if bpy.data.objects.get(n)]
    if not srcs:
        return 0
    names = []
    for s in srcs:
        for g in s.vertex_groups:
            if g.name not in names:
                names.append(g.name)
    col = {nm: j for j, nm in enumerate(names)}
    pts, tris, Wrows = [], [], []
    off = 0
    for s in srcs:
        n_s = len(s.data.vertices)
        base = s.data.shape_keys.key_blocks[0].data if s.data.shape_keys else s.data.vertices
        pts.append(_world(s, _co(base, n_s)))
        Ws = np.zeros((n_s, len(names)))
        gname = {g.index: g.name for g in s.vertex_groups}
        for v in s.data.vertices:
            for g in v.groups:
                Ws[v.index, col[gname[g.group]]] = g.weight
        Wrows.append(Ws)
        tris += [(a + off, b + off, c + off) for a, b, c in _tris(s)]
        off += n_s
    P = np.concatenate(pts)
    W = np.concatenate(Wrows)
    bvh = BVHTree.FromPolygons([tuple(p) for p in P], tris)
    nt = len(tgt.data.vertices)
    tw = _world(tgt, _co(tgt.data.vertices, nt))
    Wt = np.zeros((nt, len(names)))
    far = 0.0
    for i, p in enumerate(tw):
        loc, _nor, fi, d = bvh.find_nearest(Vector(p))
        far = max(far, d)
        a, b, c = tris[fi]
        v0, v1, v2 = P[b] - P[a], P[c] - P[a], np.array(loc) - P[a]
        d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
        den = d00 * d11 - d01 * d01
        w1 = (d11 * d20 - d01 * d21) / den if den > 1e-20 else 0.0
        w2 = (d00 * d21 - d01 * d20) / den if den > 1e-20 else 0.0
        Wt[i] = (1.0 - w1 - w2) * W[a] + w1 * W[b] + w2 * W[c]
    Wt = np.clip(Wt, 0.0, None)
    if len(names) > MAX_INFLUENCES:
        cut = np.sort(Wt, axis=1)[:, -MAX_INFLUENCES][:, None]
        Wt = np.where(Wt >= cut, Wt, 0.0)
    Wt /= np.maximum(Wt.sum(axis=1, keepdims=True), 1e-12)
    for nm in names:
        g = tgt.vertex_groups.get(nm)
        if g is not None:
            tgt.vertex_groups.remove(g)
    for j, nm in enumerate(names):
        g = tgt.vertex_groups.new(name=nm)
        for i in np.flatnonzero(Wt[:, j] > 1e-4):
            g.add([int(i)], float(Wt[i, j]), 'REPLACE')
    arm = None
    for s in srcs:
        for m in s.modifiers:
            if m.type == 'ARMATURE' and m.object is not None:
                arm = m.object
    if arm is not None:
        if not any(m.type == 'ARMATURE' and m.object == arm for m in tgt.modifiers):
            m = tgt.modifiers.new("Armature", 'ARMATURE')
            m.object = arm
            m.use_vertex_groups = True
            with bpy.context.temp_override(object=tgt, active_object=tgt):
                bpy.ops.object.modifier_move_to_index(modifier=m.name, index=0)
        if tgt.parent != arm:
            mw = tgt.matrix_world.copy()
            tgt.parent = arm
            tgt.parent_type = 'OBJECT'
            tgt.matrix_parent_inverse = arm.matrix_world.inverted()
            tgt.matrix_world = mw
    infl = (Wt > 0).sum(axis=1)
    print("[morphs] weights %s <- %s: %d groups, bones per vertex max %d mean %.2f, vertex farthest from the human skin %.1f mm, skeleton %s" % (
        tgt.name, "+".join(src_names), len(names), int(infl.max()), float(infl.mean()), 1000 * far, arm.name if arm else None))
    return len(names)


def _harmonic_solver(me, free_mask):
    """Solves uniform Laplacian = 0 on the free vertices, with the others fixed. Returns f(delta) -> delta."""
    n = len(me.vertices)
    free = np.flatnonzero(free_mask)
    if free.size == 0:
        return lambda d: d
    e = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", e)
    e = e.reshape(-1, 2)
    pos = -np.ones(n, dtype=np.int64)
    pos[free] = np.arange(free.size)
    A = np.zeros((free.size, free.size))
    fixed_nb = [[] for _ in range(free.size)]
    for a, b in e:
        for i, j in ((a, b), (b, a)):
            if pos[i] >= 0:
                A[pos[i], pos[i]] += 1.0
                if pos[j] >= 0:
                    A[pos[i], pos[j]] -= 1.0
                else:
                    fixed_nb[pos[i]].append(j)
    eps = 1e-6  # an island with no fixed neighbor keeps its own value (non-singular)
    A += eps * np.eye(free.size)
    A_inv = np.linalg.inv(A)

    def solve(d):
        b = eps * d[free]
        for r, nbs in enumerate(fixed_nb):
            if nbs:
                b[r] += d[nbs].sum(axis=0)
        out = d.copy()
        out[free] = A_inv @ b
        return out
    return solve


def transfer(src, tgt, has_mouth):
    ctx = bpy.context
    skeys = src.data.shape_keys.key_blocks
    ns = len(src.data.vertices)
    hm = _human_mouth(src) if has_mouth else None
    if hm is not None and REBUILD_MOUTH:
        _rebuild_mouth(tgt, hm)
    he = _human_eyes(src) if has_mouth else None
    if he is not None and REBUILD_EYES and hm is not None:
        _rebuild_eyes(tgt, he, hm["fwd"])
    n = len(tgt.data.vertices)
    pocket = np.zeros(n, dtype=bool)
    if hm is not None:
        pocket, p_idx, p_bary = _mouth_binding(tgt, hm)

    # blend by distance to the human skin: 0 = Surface Deform, 1 = nearest point
    idx, bary, dist = _nearest_map(src, tgt)
    w = np.clip((dist - NEAR) / (FAR - NEAR), 0.0, 1.0)[:, None]
    Rs = np.array(src.matrix_world)[:3, :3]
    Rt_inv = np.linalg.inv(np.array(tgt.matrix_world)[:3, :3])
    src_basis = _co(skeys[0].data, ns)
    if pocket.any():
        idx[pocket], bary[pocket] = p_idx[pocket], p_bary[pocket]
        w[pocket] = 1.0  # mouth pocket: only the point on the correct half of the human pocket (hinge)
    eye_in = np.zeros(n, dtype=bool)
    if he is not None:
        eye_in, e_idx, e_bary = _eye_binding(tgt, he)
        if eye_in.any():
            idx[eye_in], bary[eye_in] = e_idx[eye_in], e_bary[eye_in]
            w[eye_in] = 1.0  # eyeball on the human eyeball
    rims = _eye_rims(src, tgt, he) if he is not None else None
    if rims is not None:
        eye_in = eye_in | rims["mask"]
    tw_basis = _world(tgt, _co(tgt.data.vertices, n))
    balls = []
    if he is not None and tgt.data.attributes.get(EYE_ATTR) is not None:
        lab_e = np.empty(n, dtype=np.int32)
        tgt.data.attributes[EYE_ATTR].data.foreach_get("value", lab_e)
        cxh = (he["s0"][:, 0].min() + he["s0"][:, 0].max()) / 2
        for sgn in (1, -1):
            e_mask = (lab_e == 1) & (np.sign(tw_basis[:, 0] - cxh) == sgn)
            h_mask = he["ball_v"] & (np.sign(he["s0"][:, 0] - cxh) == sgn)
            if e_mask.any() and h_mask.sum() >= 4:
                c_e, _r_e = _sphere_fit(tw_basis[e_mask])
                c_h, r_h = _sphere_fit(he["s0"][h_mask])
                if not (0.006 < r_h < 0.03):
                    c_h = he["s0"][h_mask].mean(axis=0) - np.array(hm["fwd"]) * EYE_RADIUS if hm is not None else c_e
                balls.append((e_mask, h_mask, c_e, c_h))
    ear = _ear_rig(src, tgt) if has_mouth else None
    ear_w = ear["w"] if ear is not None else np.zeros(n)
    hide = None
    if has_mouth and skeys.get(EAR_HIDE_KEY) is not None:
        # target surface of hide_ears: the human head at frame 51 itself (ears already retracted, no hole)
        s_hide = _world(src, _co(skeys[EAR_HIDE_KEY].data, ns))
        bvh_hide = BVHTree.FromPolygons([tuple(p) for p in s_hide], _tris(src))
        s_basis_w = _world(src, src_basis)
        cxh = (s_basis_w[:, 0].min() + s_basis_w[:, 0].max()) / 2
        halfh = (s_basis_w[:, 0].max() - s_basis_w[:, 0].min()) / 2
        hw = np.zeros(n)
        proj = np.zeros((n, 3))
        region = (ear_w > 0) if ear is not None else (np.abs(tw_basis[:, 0] - cxh) > 0.5 * halfh)  # ear only (behind the temples)
        for i in np.flatnonzero(region):
            loc, nor, _fi, dd = bvh_hide.find_nearest(Vector(tw_basis[i]))
            if loc is None:
                continue
            outside = (Vector(tw_basis[i]) - loc).dot(nor) > 0
            hw[i] = np.clip((dd - 0.003) / 0.008, 0.0, 1.0) if outside else 0.0
            proj[i] = (np.array(loc) - np.array(nor) * EAR_TUCK) - tw_basis[i]
        hide = {"w": hw, "proj": proj}
        print("[morphs] hide_ears (frame %d): %d ear vertices lie down on the head" % (EAR_HIDE_FRAME, int((hw > 0).sum())))
    lips = _lip_binding(tgt, hm) if hm is not None else None
    lip_m = lips["mask"] if lips is not None else np.zeros(n, dtype=bool)
    harmonic = _harmonic_solver(tgt.data, (dist > FREE_FROM) & (ear_w <= 0.0) & ~pocket & ~eye_in & ~lip_m)

    # source: only the shape keys (no skeleton), all at 0
    src_state = ([kb.value for kb in skeys], [(m, m.show_viewport) for m in src.modifiers], src.show_only_shape_key)
    for m in src.modifiers:
        m.show_viewport = False
    src.show_only_shape_key = False
    for kb in skeys:
        kb.value = 0.0

    # target: no other modifiers and with the shape key mix = Basis
    tgt_state = ([(m, m.show_viewport) for m in tgt.modifiers], tgt.show_only_shape_key,
                 [kb.value for kb in tgt.data.shape_keys.key_blocks] if tgt.data.shape_keys else [])
    for m in tgt.modifiers:
        m.show_viewport = False
    tgt.show_only_shape_key = False
    if tgt.data.shape_keys:
        for kb in tgt.data.shape_keys.key_blocks:
            kb.value = 0.0

    mod = tgt.modifiers.new("BL_morph_transfer", 'SURFACE_DEFORM')
    mod.target = src
    mod.falloff = FALLOFF
    deltas = []
    try:
        with ctx.temp_override(object=tgt, active_object=tgt, selected_objects=[tgt], selected_editable_objects=[tgt]):
            bpy.ops.object.surfacedeform_bind(modifier=mod.name)
        dg = ctx.evaluated_depsgraph_get()
        dg.update()
        base_eval = _eval_co(tgt, dg)
        if not mod.is_bound:
            raise RuntimeError("Surface Deform did not bind %s -> %s" % (src.name, tgt.name))
        for k, kb in enumerate(skeys[1:]):
            kb.value = 1.0
            dg.update()
            d_sdef = _eval_co(tgt, dg) - base_eval
            kb.value = 0.0
            ds_world = (_co(kb.data, ns) - src_basis) @ Rs.T
            d_near = (ds_world[idx] * bary[:, :, None]).sum(axis=1) @ Rt_inv.T
            d = (1.0 - w) * d_sdef + w * d_near
            if lips is not None and lip_m.any():
                d_lip = (ds_world[lips["idx"][lip_m]] * lips["bary"][lip_m][:, :, None]).sum(axis=1) @ Rt_inv.T
                wl = lips["w"][lip_m][:, None]
                d[lip_m] = (1.0 - wl) * d[lip_m] + wl * d_lip
            if hide is not None and kb.name == EAR_HIDE_KEY:
                # hide_ears (the game turns it on by itself when a helmet covers the ears, up to 1.5): what is left outside the
                # human head WITHOUT an ear (the human head itself at this frame) lies down on it, EAR_TUCK inward
                d = (1.0 - hide["w"][:, None]) * d + hide["w"][:, None] * (hide["proj"] @ Rt_inv.T)
            elif ear is not None:
                d_ear = _ear_delta(tw_basis, ear_w, ear["side"], ear["ear"], ear["s0"], ear["S"][k], ear["cx"]) @ Rt_inv.T
                d = (1.0 - ear_w[:, None]) * d + ear_w[:, None] * d_ear
            if rims is not None:
                rim_d = []
                for _vi, arc, par, t, sc, u, arc_o, par_o in rims["rim"]:
                    D = _arc_at(ds_world[arc], par, t)
                    Do = _arc_at(ds_world[arc_o], par_o, t)
                    common, diff = (D + Do) / 2.0, (D - Do) / 2.0
                    along = (diff @ u) * u  # only the open/close motion (one eyelid against the other) scales with the eye height
                    rim_d.append((common + (diff - along) + along * sc) @ Rt_inv.T)
                for (vi, *_rest), dv in zip(rims["rim"], rim_d):
                    d[vi] = dv
                for vi, j, f in rims["near"]:
                    d[vi] = (1.0 - f) * d[vi] + f * rim_d[j]
            for e_mask, h_mask, c_e, c_h in balls:  # the target eyeball rotates like the human one, around its own center
                s0h = he["s0"]
                _c, Rb, tb = _umeyama(s0h[h_mask], s0h[h_mask] + ds_world[h_mask], with_scale=False)
                t_res = tb - (c_h - Rb @ c_h)  # what is left beyond the rotation (e.g. a deeper eyeball)
                Pb = tw_basis[e_mask]
                d[e_mask] = ((c_e + (Pb - c_e) @ Rb.T + t_res) - Pb) @ Rt_inv.T
            deltas.append(harmonic(d))
    finally:
        tgt.modifiers.remove(mod)
        vals, mods, show_only = src_state
        for kb, v in zip(skeys, vals):
            kb.value = v
        for m, vis in mods:
            m.show_viewport = vis
        src.show_only_shape_key = show_only

    # write the shape keys on the target (same name, same order, same slider)
    if tgt.data.shape_keys is None:
        tgt.shape_key_add(name="Basis", from_mix=False)
    tkeys = tgt.data.shape_keys.key_blocks
    for kb in skeys[1:]:
        old = tkeys.get(kb.name)
        if old is not None:
            tgt.shape_key_remove(old)
    tkeys = tgt.data.shape_keys.key_blocks
    basis = tkeys[0]
    if not tgt_state[2]:
        basis.value = skeys[0].value  # a new Basis is born at 1.0; same as the human
    base = _co(basis.data, n)
    for kb, d in zip(skeys[1:], deltas):
        nk = tgt.shape_key_add(name=kb.name, from_mix=False)
        nk.data.foreach_set("co", (base + d).ravel())
        nk.relative_key = basis
        nk.slider_min = kb.slider_min
        nk.slider_max = kb.slider_max
        nk.interpolation = kb.interpolation
        nk.value = 0.0
    tgt.data.update()

    mods, show_only, vals = tgt_state
    for m, vis in mods:
        m.show_viewport = vis
    tgt.show_only_shape_key = show_only
    for kb, v in zip(tgt.data.shape_keys.key_blocks, vals):
        kb.value = v

    mags = [float(np.sqrt((d * d).sum(axis=1)).max()) for d in deltas]
    print("[morphs] %s -> %s: %d morphs (largest local displacement %.4f; %d vertices far from the human skin, %d only on the target, %d in the mouth pocket, %d in the eyes, %d in the ear)" % (
        src.name, tgt.name, len(deltas), max(mags) if mags else 0.0, int((dist > NEAR).sum()), int((dist > FREE_FROM).sum()), int(pocket.sum()),
        int(eye_in.sum()), int((ear_w > 0).sum())))
    return len(deltas)


def main():
    if bpy.context.object is not None and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    done = []
    for src_name, tgt_name, has_mouth in PAIRS:
        src = bpy.data.objects.get(src_name)
        tgt = bpy.data.objects.get(tgt_name)
        if src is None or tgt is None or src.data.shape_keys is None:
            print("[morphs] skipped: %s -> %s (object or shape keys missing)" % (src_name, tgt_name))
            continue
        done.append((tgt_name, transfer(src, tgt, has_mouth)))
    for src_names, tgt_name in WEIGHTS:
        tgt = bpy.data.objects.get(tgt_name)
        if tgt is None:
            print("[morphs] weights skipped: %s does not exist" % tgt_name)
            continue
        done.append((tgt_name + " weights", transfer_weights(src_names, tgt)))
    for tgt_name, ref_name in BASE_SPACE:
        tgt, ref = bpy.data.objects.get(tgt_name), bpy.data.objects.get(ref_name)
        if tgt is not None and ref is not None:
            _match_base_space(tgt, ref)
    print("[morphs] done:", done)
    return done


def _match_base_space(tgt, ref):
    """Puts the target in the same space/hierarchy as the reference human mesh: same parent, same object matrix and the
    vertices (and all shape keys) rewritten in that space. Nothing moves in the world."""
    me = tgt.data
    n = len(me.vertices)
    M = np.array(ref.matrix_world.inverted() @ tgt.matrix_world)
    if np.abs(M - np.eye(4)).max() < 1e-6 and tgt.parent == ref.parent:
        return
    R, t = M[:3, :3], M[:3, 3]
    me.vertices.foreach_set("co", (_co(me.vertices, n) @ R.T + t).ravel())
    if me.shape_keys:
        for kb in me.shape_keys.key_blocks:
            kb.data.foreach_set("co", (_co(kb.data, n) @ R.T + t).ravel())
    me.update()
    tgt.parent = ref.parent
    tgt.parent_type = ref.parent_type
    tgt.matrix_parent_inverse = ref.matrix_parent_inverse.copy()
    tgt.matrix_basis = ref.matrix_basis.copy()
    print("[morphs] %s: transform applied (scale %.4f) -> same space and parent as %s" % (
        tgt.name, float(np.cbrt(abs(np.linalg.det(R)))), ref.name))


if __name__ == "__main__":
    main()
