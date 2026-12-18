"""Test double of the BLEditorBridge TCP bridge (same protocol, in-memory entities)."""
import json
import socket
import struct
import sys
import threading
import zlib

try:
    from PIL import Image
except Exception:
    Image = None

ENTITIES = {}
_n = 0
TICKS = 0


def _png(path, w=64, h=48):
    if Image is not None:
        Image.new("RGB", (w, h), (30, 120, 200)).save(path, "PNG")
        return
    raw = b"".join(b"\x00" + bytes([30, 120, 200]) * w for _ in range(h))

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def handle(cmd, a):
    global _n, TICKS
    TICKS += 1
    if cmd == "ping":
        return {"version": "fake-1.0", "scene": "fake_scene", "ticks": TICKS}
    if cmd == "list_entities":
        out = [e for e in ENTITIES.values()
               if (not a.get("name_contains") or a["name_contains"].lower() in e["name"].lower())
               and (not a.get("tag") or a["tag"] in e["tags"])]
        return out[: a.get("limit", 100)]
    if cmd == "spawn_prefab":
        _n += 1
        e = {"id": f"e{_n}", "name": a.get("name") or f"{a['prefab']}_{_n}", "tags": [],
             "position": a["position"], "prefab": a["prefab"]}
        ENTITIES[e["id"]] = e
        return e
    if cmd == "set_transform":
        e = ENTITIES.get(a["id"])
        if not e:
            raise KeyError(f"unknown entity {a['id']}")
        if a.get("position"):
            e["position"] = a["position"]
        return e
    if cmd == "delete_entities":
        return {"deleted": sum(1 for i in a["ids"] if ENTITIES.pop(i, None))}
    if cmd == "select_entities":
        return {"selected": sum(1 for i in a["ids"] if i in ENTITIES)}
    if cmd == "get_selection":
        return list(ENTITIES.values())[:1]
    if cmd == "get_camera":
        return {"position": [0, 0, 10], "s": [1, 0, 0], "f": [0, 1, 0], "u": [0, 0, 1]}
    if cmd == "terrain_height":
        return {"height": 12.5, "normal": [0, 0, 1]}
    if cmd == "raycast":
        e = next(iter(ENTITIES.values()), None)
        return {"hit": True, "distance": 5.0, "point": a["end"], "entity": e}
    if cmd == "focus_camera":
        return {}
    if cmd == "scene_env":
        return {"applied": list(a.keys()), "winter": a.get("winter", 0.0), "fog_density": 0.1,
                "rain_density": 0.0, "snow_density": 0.0, "color_grade_index": 0}
    if cmd == "terrain_generate":
        nd = a.get("node_dim", [4, 4])
        size = a.get("node_size", 100)
        return {"nodes": nd, "size_m": [nd[0] * size, nd[1] * size], "verts_per_node": 129,
                "layers": [{"material": l["material"], "index": i + 1} for i, l in enumerate(a.get("layers", []))],
                "ms": 5}
    if cmd == "camera_move":
        return {}
    if cmd == "render_view":
        _png(a["path"], a.get("width", 64), a.get("height", 48))
        return {"path": a["path"], "width": a["width"], "height": a["height"], "frames": 12, "method": "texture"}
    if cmd == "screenshot":
        _png(a["path"])
        return {"path": a["path"]}
    if cmd == "console":
        return {"output": "ok: " + a["command"]}
    raise ValueError(f"unknown command {cmd}")


def serve_conn(c):
    with c:
        buf = b""
        while b"\n" not in buf:
            d = c.recv(65536)
            if not d:
                return
            buf += d
        req = json.loads(buf.split(b"\n", 1)[0])
        try:
            resp = {"id": req["id"], "ok": True, "result": handle(req["cmd"], req.get("args") or {})}
        except Exception as ex:
            resp = {"id": req["id"], "ok": False, "error": str(ex)}
        c.sendall((json.dumps(resp) + "\n").encode("utf-8"))


def serve(port=0, ready=None):
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", port))
    s.listen(8)
    if ready:
        ready(s.getsockname()[1])
    while True:
        c, _ = s.accept()
        threading.Thread(target=serve_conn, args=(c,), daemon=True).start()


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 41917, lambda p: print("fake bridge on", p, flush=True))
