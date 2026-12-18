"""MCP server for the Bannerlord Modding Kit scene editor (talks to the BLEditorBridge TCP bridge).

No tool saves the scene or sends keystrokes. Vectors are [x, y, z] in meters, angles in degrees.
"""
import ctypes
import io
import json
import logging
import os
import re
import socket
import sys
import tempfile
import time
from ctypes import wintypes
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP, Image

try:
    from PIL import Image as PILImage, ImageGrab
except Exception:  # Pillow is optional
    PILImage = None
    ImageGrab = None

logging.basicConfig(stream=sys.stderr, level=logging.INFO)
mcp = FastMCP("bannerlord-editor")
_next_id = 0


def _port() -> int:
    return int(os.environ.get("BL_EDITOR_BRIDGE_PORT", "41917"))


def _call(cmd: str, args: Optional[dict] = None) -> Any:
    global _next_id
    _next_id += 1
    port = _port()
    timeout = float(os.environ.get("BL_EDITOR_BRIDGE_TIMEOUT", "15"))
    req = json.dumps({"id": _next_id, "cmd": cmd, "args": args or {}}) + "\n"
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
            s.settimeout(timeout)
            s.sendall(req.encode("utf-8"))
            buf = b""
            while b"\n" not in buf:
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
    except ConnectionRefusedError:
        raise RuntimeError(f"Bridge not reachable on 127.0.0.1:{port}. Is the Modding Kit open with the "
                           "BLEditorBridge module enabled? Check bridge_log for what the bridge did.")
    except (socket.timeout, TimeoutError):
        raise RuntimeError("Bridge accepted the command but the editor did not process it "
                           "(editor minimized or not ticking?)")
    except OSError as e:
        raise RuntimeError(f"Bridge connection failed on 127.0.0.1:{port}: {e}")
    if not buf.strip():
        raise RuntimeError("Bridge closed the connection without a response.")
    resp = json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
    if not resp.get("ok"):
        raise RuntimeError(f"Bridge error: {resp.get('error')}")
    return resp.get("result")


def _vec(v, name: str):
    if not isinstance(v, (list, tuple)) or len(v) != 3 or not all(isinstance(x, (int, float)) for x in v):
        raise ValueError(f"{name} must be a list of 3 numbers [x, y, z]")
    return [float(x) for x in v]


def _to_image(data: bytes) -> Image:
    """Downscale to max 1600 px wide JPEG q85 when Pillow is present, else return the bytes as PNG."""
    if PILImage is None:
        return Image(data=data, format="png")
    im = PILImage.open(io.BytesIO(data)).convert("RGB")
    if im.width > 1600:
        im = im.resize((1600, max(1, round(im.height * 1600 / im.width))), PILImage.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return Image(data=out.getvalue(), format="jpeg")


@mcp.tool()
def ping() -> Any:
    """Check the editor bridge. Returns {version (loader), handler_version (hot-reloaded commands DLL), scene, ticks}. No tool here ever saves the scene."""
    return _call("ping")


@mcp.tool()
def list_entities(name_contains: Optional[str] = None, tag: Optional[str] = None, limit: int = 100) -> Any:
    """List scene entities, optionally filtered by name substring and/or tag. Returns [{id, name, tags,
    position [x,y,z] in meters, prefab}]. Use the returned `id` in the other tools."""
    if limit < 1:
        raise ValueError("limit must be >= 1")
    return _call("list_entities", {"name_contains": name_contains, "tag": tag, "limit": limit})


@mcp.tool()
def spawn_prefab(prefab: str, position: list[float], yaw_deg: float = 0.0, name: Optional[str] = None) -> Any:
    """Spawn a prefab in the open scene at world `position` [x,y,z] (meters) with yaw in degrees. Returns the
    entity (its `id` is used by set_transform/delete_entities/select_entities). The scene is NOT saved."""
    if not prefab:
        raise ValueError("prefab must not be empty")
    return _call("spawn_prefab", {"prefab": prefab, "position": _vec(position, "position"),
                                  "yaw_deg": yaw_deg, "name": name})


@mcp.tool()
def set_transform(id: str, position: Optional[list[float]] = None, rotation_deg: Optional[list[float]] = None,
                  scale: Optional[float] = None) -> Any:
    """Change an entity (id from list_entities/spawn_prefab). position [x,y,z] meters, rotation_deg
    [pitch, roll, yaw] degrees, scale uniform factor. Omitted/null parts stay unchanged. Scene NOT saved."""
    if position is None and rotation_deg is None and scale is None:
        raise ValueError("Give at least one of position, rotation_deg, scale")
    if scale is not None and scale <= 0:
        raise ValueError("scale must be > 0")
    return _call("set_transform", {
        "id": id,
        "position": None if position is None else _vec(position, "position"),
        "rotation_deg": None if rotation_deg is None else _vec(rotation_deg, "rotation_deg"),
        "scale": scale})


@mcp.tool()
def delete_entities(ids: list[str]) -> Any:
    """Delete entities by id (from list_entities/spawn_prefab). Returns {deleted}. Scene is NOT saved."""
    if not ids:
        raise ValueError("ids must not be empty")
    return _call("delete_entities", {"ids": ids})


@mcp.tool()
def select_entities(ids: list[str]) -> Any:
    """Select entities in the editor by id (from list_entities/spawn_prefab). Returns {selected}."""
    return _call("select_entities", {"ids": ids})


@mcp.tool()
def get_selection() -> Any:
    """Entities currently selected in the editor. Returns a list of entity objects (id, name, tags, position...)."""
    return _call("get_selection")


@mcp.tool()
def get_camera() -> Any:
    """Current editor camera frame: {position [x,y,z] meters, s, f, u} (raw axes; for a camera the view
    direction is usually -u)."""
    return _call("get_camera")


@mcp.tool()
def bridge_log(lines: int = 60) -> str:
    """Tail of the bridge log file (%TEMP%\\bl_editor_bridge\\bridge.log). Does not use the bridge, so it
    works even when the bridge is down."""
    p = os.path.join(tempfile.gettempdir(), "bl_editor_bridge", "bridge.log")
    if not os.path.exists(p):
        return f"No bridge log at {p}. The bridge DLL has probably never loaded in the editor."
    with open(p, "r", encoding="utf-8", errors="replace") as f:
        return "".join(f.readlines()[-max(1, lines):])


@mcp.tool()
def terrain_height(x: float, y: float) -> Any:
    """Terrain height (meters) and surface normal at world position x, y. Returns {height, normal}."""
    return _call("terrain_height", {"x": x, "y": y})


@mcp.tool()
def raycast(start: list[float], end: list[float]) -> Any:
    """Ray from start to end ([x,y,z] meters). Returns {hit, distance, point, entity}."""
    return _call("raycast", {"start": _vec(start, "start"), "end": _vec(end, "end")})


@mcp.tool()
def focus_camera(position: list[float]) -> Any:
    """Move the editor camera to look at world position [x,y,z] (meters)."""
    return _call("focus_camera", {"position": _vec(position, "position")})


@mcp.tool()
def screenshot() -> list:
    """Take an engine screenshot of the editor viewport. Returns the image (JPEG, max 1600 px wide) plus
    the file path. If it fails, try window_screenshot."""
    return _shot("screenshot", "shot", {})


@mcp.tool()
def render_view(position: list[float], target: list[float], fov_deg: float = 45.0,
                width: int = 1280, height: int = 720) -> list:
    """Render the scene offscreen from any camera (position and target are [x,y,z] meters, vertical fov in
    degrees) WITHOUT moving the editor camera. Use it to preview the final shot. Returns the image plus path."""
    if not (1 <= width <= 4096 and 1 <= height <= 4096):
        raise ValueError("width and height must be 1..4096")
    return _shot("render_view", "render", {"position": _vec(position, "position"), "target": _vec(target, "target"),
                                           "fov_deg": fov_deg, "width": width, "height": height})


@mcp.tool()
def scene_env(atmosphere: Optional[str] = None, winter: Optional[float] = None,
              forced_snow: Optional[bool] = None, snow_density: Optional[float] = None,
              rain_density: Optional[float] = None, fog: Optional[dict] = None,
              fog_advanced: Optional[dict] = None, fog_ambient: Optional[list[float]] = None,
              sky_brightness: Optional[float] = None, color_grade: Optional[str] = None) -> Any:
    """Change the live editor scene environment for previewing; all args optional, with none it just returns
    current values. winter/snow_density/rain_density are 0..1; fog = {density, color [r,g,b], falloff};
    fog_advanced = {falloff_offset, min_fog, start_dist}; fog_ambient = [r,g,b]; atmosphere/color_grade are names.
    Whether the editor keeps these values on save is unknown, so set the final atmosphere in the editor's
    Scene Options too. Nothing here saves. Returns {applied, winter, fog_density, rain_density, ...}."""
    args = {k: v for k, v in dict(atmosphere=atmosphere, winter=winter, forced_snow=forced_snow,
                                  snow_density=snow_density, rain_density=rain_density, fog=fog,
                                  fog_advanced=fog_advanced, fog_ambient=fog_ambient,
                                  sky_brightness=sky_brightness, color_grade=color_grade).items() if v is not None}
    return _call("scene_env", args)


@mcp.tool()
def terrain_generate(spec: dict) -> Any:
    """REPLACES the terrain (heights + layers) of the scene open in the live editor; the author must save with
    Ctrl+S to keep it (no tool here saves). Spec keys, all optional: node_dim [nx, ny] (1..16, default [4,4]);
    node_size meters (10..500, default 100); detail 4..8 (default 7); min_height/max_height meters (default -5/60);
    base_layer name (default "desert_a"); height {base, noise_amp, noise_freq, hills: [{center [x,y], radius,
    height}]} (gaussian bumps, clamped to min/max); layers: [{material, textures {diffuse, normal, specular,
    displacement}, physics, uv_scale, parallax, max_slope, weight}] where weight is {mode "all", value} |
    {mode "slope", from, to} | {mode "noise", scale, from, to, seed}. Returns {nodes, size_m, verts_per_node,
    layers [{material, index}], ms}."""
    if not isinstance(spec, dict):
        raise ValueError("spec must be an object")
    return _call("terrain_generate", spec)


@mcp.tool()
def camera_move(delta: list[float]) -> Any:
    """Move the editor camera by delta [x,y,z] meters (relative). The editor camera cannot be rotated by API."""
    return _call("camera_move", {"delta": _vec(delta, "delta")})


def _shot(cmd: str, prefix: str, extra: dict) -> list:
    folder = os.path.join(tempfile.gettempdir(), "bl_editor_bridge", "shots")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, time.strftime(prefix + "_%Y%m%d_%H%M%S") + f"_{int(time.time() * 1000) % 1000:03d}.png")
    started = time.time()
    _call(cmd, dict(extra, path=path))
    deadline = time.time() + 10
    last = -1
    found = None
    while time.time() < deadline and found is None:
        if os.path.exists(path):
            size = os.path.getsize(path)
            if size > 0 and size == last:
                found = path
            last = size
        time.sleep(0.3)
    if found is None:  # the engine may have changed the name/extension: take the newest new file
        fresh = [os.path.join(folder, n) for n in os.listdir(folder)
                 if os.path.getmtime(os.path.join(folder, n)) >= started - 1]
        if not fresh:
            raise RuntimeError(f"Screenshot file did not appear in {folder}. Try window_screenshot instead.")
        path = max(fresh, key=os.path.getmtime)
        time.sleep(0.5)
    with open(path, "rb") as f:
        data = f.read()
    return [f"Image saved at {path}", _to_image(data)]


@mcp.tool()
def console(command: str) -> Any:
    """Run an editor console command. Returns {output} (may be null)."""
    if not command.strip():
        raise ValueError("command must not be empty")
    return _call("console", {"command": command})


@mcp.tool()
def bridge_raw(cmd: str, args: Optional[dict] = None) -> Any:
    """Send any bridge command by name with a JSON args object (for commands added to the bridge later)."""
    return _call(cmd, args or {})


GAME_MODULES = os.environ.get("BL_MODULES_DIR") or os.path.join(os.environ.get(
    "BANNERLORD_DIR", r"C:\Program Files (x86)\Steam\steamapps\common\Mount & Blade II Bannerlord"), "Modules")
# Top-level prefabs sit one indent deep in Prefabs/*.xml; children are nested deeper.
_PREFAB_RE = re.compile(r'^(?:\t| {1,4})<game_entity\s+name="([^"]+)"')
_prefab_index: Optional[list] = None


def _load_prefab_index() -> list:
    global _prefab_index
    if _prefab_index is not None:
        return _prefab_index
    idx = []
    for mod in sorted(os.listdir(GAME_MODULES)):
        d = os.path.join(GAME_MODULES, mod, "Prefabs")
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.lower().endswith(".xml"):
                continue
            try:
                with open(os.path.join(d, fn), encoding="utf-8", errors="replace") as f:
                    for line in f:
                        m = _PREFAB_RE.match(line)
                        if m:
                            idx.append((m.group(1), mod, fn))
            except OSError:
                pass
    _prefab_index = idx
    return idx


@mcp.tool()
def find_prefabs(query: str, module: Optional[str] = None, limit: int = 100) -> Any:
    """Search prefab names in every module's Prefabs/*.xml on disk (no bridge needed).
    `query`: space-separated substrings that must ALL appear in the name (case-insensitive), e.g. "castle tower".
    `module`: optional module folder filter, e.g. "Native". Returns {"total", "results": [{name, module, file}]}.
    Only prefabs of modules loaded in the Kit can be spawned with spawn_prefab."""
    terms = [t.lower() for t in query.split() if t]
    hits = [{"name": n, "module": m, "file": f} for n, m, f in _load_prefab_index()
            if all(t in n.lower() for t in terms) and (module is None or m.lower() == module.lower())]
    return {"total": len(hits), "results": hits[:max(1, limit)]}


def _find_editor_window():
    """Return (hwnd, pid, rect) of the largest visible top-level window of the Kit process, or None."""
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                               ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    best = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if not u32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return True
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = wintypes.DWORD(1024)
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) and "Win64_Shipping_wEditor" in buf.value:
                r = wintypes.RECT()
                u32.GetWindowRect(hwnd, ctypes.byref(r))
                area = (r.right - r.left) * (r.bottom - r.top)
                best.append((area, hwnd, pid.value, (r.left, r.top, r.right, r.bottom)))
        finally:
            k32.CloseHandle(h)
        return True

    u32.EnumWindows(cb, 0)
    if not best:
        return None
    _, hwnd, pid, rect = max(best, key=lambda t: t[0])
    return hwnd, pid, rect


class _BMIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def _print_window(hwnd, w: int, h: int):
    """Render the window's OWN content with PrintWindow(PW_RENDERFULLCONTENT); other windows on top do not leak in.
    Returns a PIL image, or None when the window could not be rendered (failure or all black)."""
    u32, g32 = ctypes.windll.user32, ctypes.windll.gdi32
    vp = ctypes.c_void_p
    u32.GetWindowDC.restype, u32.GetWindowDC.argtypes = vp, [wintypes.HWND]
    u32.ReleaseDC.argtypes = [wintypes.HWND, vp]
    u32.PrintWindow.argtypes = [wintypes.HWND, vp, wintypes.UINT]
    g32.CreateCompatibleDC.restype, g32.CreateCompatibleDC.argtypes = vp, [vp]
    g32.CreateCompatibleBitmap.restype, g32.CreateCompatibleBitmap.argtypes = vp, [vp, ctypes.c_int, ctypes.c_int]
    g32.SelectObject.restype, g32.SelectObject.argtypes = vp, [vp, vp]
    g32.GetDIBits.argtypes = [vp, vp, wintypes.UINT, wintypes.UINT, vp, vp, wintypes.UINT]
    g32.DeleteObject.argtypes = [vp]
    g32.DeleteDC.argtypes = [vp]
    hdc_win = u32.GetWindowDC(hwnd)
    hdc_mem = g32.CreateCompatibleDC(hdc_win)
    hbmp = g32.CreateCompatibleBitmap(hdc_win, w, h)
    old = g32.SelectObject(hdc_mem, hbmp)
    try:
        ok = u32.PrintWindow(hwnd, hdc_mem, 2)  # PW_RENDERFULLCONTENT
        bmi = _BMIH(biSize=ctypes.sizeof(_BMIH), biWidth=w, biHeight=-h, biPlanes=1, biBitCount=32, biCompression=0)
        data = ctypes.create_string_buffer(w * h * 4)
        got = g32.GetDIBits(hdc_mem, hbmp, 0, h, data, ctypes.byref(bmi), 0)
    finally:
        g32.SelectObject(hdc_mem, old)
        g32.DeleteObject(hbmp)
        g32.DeleteDC(hdc_mem)
        u32.ReleaseDC(hwnd, hdc_win)
    if not ok or got != h:
        return None
    img = PILImage.frombuffer("RGB", (w, h), data.raw, "raw", "BGRX", 0, 1)
    if img.convert("L").getextrema()[1] < 8:  # all black: DirectX content not rendered
        return None
    return img


@mcp.tool()
def window_screenshot() -> Image:
    """Capture the Modding Kit window itself, including the editor UI (does not use the bridge, does not focus it).
    Fallback when screenshot fails. Renders the window's own content, so windows on top of it do not leak in;
    if that fails it only grabs the screen when the Kit is the foreground window, otherwise it refuses."""
    if PILImage is None or ImageGrab is None:
        raise RuntimeError("Pillow is not installed (pip install pillow); window_screenshot needs it.")
    if sys.platform != "win32":
        raise RuntimeError("window_screenshot only works on Windows.")
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        ctypes.windll.user32.SetProcessDPIAware()
    found = _find_editor_window()
    if found is None:
        raise RuntimeError("No visible Modding Kit window found (process Win64_Shipping_wEditor).")
    hwnd, pid, rect = found
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    if w < 50 or h < 50 or rect[0] <= -30000:
        raise RuntimeError("Editor window is minimized or has no usable size.")
    img = _print_window(hwnd, w, h)
    if img is None:
        u32 = ctypes.windll.user32
        u32.GetForegroundWindow.restype = wintypes.HWND
        fg_pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), ctypes.byref(fg_pid))
        if fg_pid.value != pid:
            raise RuntimeError("Could not render the Kit window and it is not the foreground window; grabbing the "
                               "screen would capture whatever is on top of it. Use screenshot (engine) instead.")
        img = ImageGrab.grab(bbox=rect, all_screens=True)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return _to_image(buf.getvalue())


if __name__ == "__main__":
    mcp.run()
