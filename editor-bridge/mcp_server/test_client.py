"""Starts fake_bridge + the MCP server over stdio and exercises every tool."""
import asyncio
import json
import os
import sys
import threading

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import fake_bridge

HERE = os.path.dirname(os.path.abspath(__file__))
fails = 0


def report(name, ok, extra=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name} {extra}")


def text_of(r):
    return "".join(c.text for c in r.content if c.type == "text")


async def main():
    port_box = []
    ev = threading.Event()
    threading.Thread(target=fake_bridge.serve, args=(0, lambda p: (port_box.append(p), ev.set())),
                     daemon=True).start()
    ev.wait(5)
    env = dict(os.environ, BL_EDITOR_BRIDGE_PORT=str(port_box[0]), BL_EDITOR_BRIDGE_TIMEOUT="5")
    params = StdioServerParameters(command=sys.executable, args=[os.path.join(HERE, "bl_editor_mcp.py")], env=env)
    async with stdio_client(params) as (rd, wr):
        async with ClientSession(rd, wr) as s:
            await s.initialize()
            tools = [t.name for t in (await s.list_tools()).tools]
            print("tools:", tools)
            report("list_tools", len(tools) == 21, str(len(tools)))

            async def call(name, args, check):
                try:
                    r = await s.call_tool(name, args)
                    ok = (not r.isError) and check(r)
                    report(name, ok, "" if ok else (text_of(r) or "bad result"))
                    return r
                except Exception as e:
                    report(name, False, repr(e))

            await call("ping", {}, lambda r: "fake-1.0" in text_of(r))
            r = await call("spawn_prefab", {"prefab": "tree_a", "position": [1, 2, 3]},
                           lambda r: "tree_a" in text_of(r))
            eid = json.loads(text_of(r))["id"]
            await call("set_transform", {"id": eid, "position": [4, 5, 6], "scale": 2}, lambda r: "4" in text_of(r))
            await call("list_entities", {"name_contains": "tree"}, lambda r: eid in text_of(r))
            await call("terrain_height", {"x": 1, "y": 2}, lambda r: "12.5" in text_of(r))
            await call("raycast", {"start": [0, 0, 10], "end": [0, 0, 0]}, lambda r: "true" in text_of(r).lower())
            await call("focus_camera", {"position": [1, 2, 3]}, lambda r: True)
            await call("screenshot", {}, lambda r: any(c.type == "image" for c in r.content))
            await call("select_entities", {"ids": [eid]}, lambda r: "1" in text_of(r))
            await call("get_selection", {}, lambda r: eid in text_of(r))
            await call("get_camera", {}, lambda r: "position" in text_of(r))
            await call("render_view", {"position": [0, 0, 10], "target": [0, 10, 0], "width": 320, "height": 180},
                       lambda r: any(c.type == "image" for c in r.content))
            await call("scene_env", {"winter": 0.5, "fog": {"density": 0.1, "color": [1, 1, 1], "falloff": 1}},
                       lambda r: "winter" in text_of(r))
            await call("terrain_generate", {"spec": {"node_dim": [2, 2], "layers": [
                {"material": "soil_b", "weight": {"mode": "all", "value": 1}}]}}, lambda r: "soil_b" in text_of(r))
            await call("camera_move", {"delta": [1, 0, 0]}, lambda r: True)
            await call("bridge_log", {"lines": 5}, lambda r: len(text_of(r)) > 0)
            await call("delete_entities", {"ids": [eid]}, lambda r: "1" in text_of(r))
            await call("console", {"command": "hi"}, lambda r: "ok: hi" in text_of(r))
            await call("bridge_raw", {"cmd": "ping", "args": {}}, lambda r: "fake-1.0" in text_of(r))
            r = await s.call_tool("window_screenshot", {})
            t = text_of(r)
            # Kit closed -> clean error; Kit open -> an image of the Kit window.
            has_img = any(c.type == "image" for c in r.content)
            clean_err = bool(r.isError) and ("window" in t.lower() or "Pillow" in t)
            report("window_screenshot (image or clean failure)", has_img or clean_err, t[:80])
    print("ALL PASS" if not fails else f"{fails} FAILED")
    return fails


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(main()) else 0)
