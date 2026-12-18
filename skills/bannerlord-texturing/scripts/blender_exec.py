"""Send Python code to a Blender running the official Blender Lab "MCP" add-on (socket bridge).

No MCP client registration needed: speaks the add-on's own protocol directly
(null-byte-delimited JSON {"type": "execute", "code": ...}; the code fills the dict `result`).

Usage:
  python blender_exec.py --port 9876 --code "result['objs'] = [o.name for o in bpy.data.objects]"
  python blender_exec.py --port 9876 --file my_snippet.py
Prints the JSON response (status, result, stdout, stderr). Exit 1 on error status.
"""
import argparse
import json
import socket
import sys


def execute(code, host="localhost", port=9876, timeout=300.0):
    # strict_json is required by the add-on (True = `result` must be plain JSON).
    payload = json.dumps({"type": "execute", "code": code, "strict_json": True}).encode("utf-8") + b"\0"
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.sendall(payload)
        buf = bytearray()
        while b"\0" not in buf:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf.extend(chunk)
    raw = bytes(buf.split(b"\0", 1)[0])
    return json.loads(raw.decode("utf-8"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=9876)
    ap.add_argument("--timeout", type=float, default=300.0)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--code")
    g.add_argument("--file")
    a = ap.parse_args()
    code = a.code if a.code is not None else open(a.file, encoding="utf-8").read()
    if "import bpy" not in code:
        code = "import bpy\n" + code
    resp = execute(code, a.host, a.port, a.timeout)
    print(json.dumps(resp, indent=1, ensure_ascii=False, default=str))
    sys.exit(0 if resp.get("status") == "ok" else 1)


if __name__ == "__main__":
    main()
