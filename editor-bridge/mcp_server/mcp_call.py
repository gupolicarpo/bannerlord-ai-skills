"""Call ONE tool of the bannerlord-editor MCP server over stdio, the same way a Claude client does.

Usage:  python mcp_call.py <tool> ['{"json": "args"}']
Text results go to stdout; image results are saved to ../shots_out/<tool>_<time>.jpg|png and the path is printed.
Used to test the real bridge from a shell when the MCP server is not registered in the current Claude session.
"""
import asyncio
import base64
import json
import os
import sys
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "shots_out")


async def main(tool: str, args: dict) -> int:
    params = StdioServerParameters(command=sys.executable, args=[os.path.join(HERE, "bl_editor_mcp.py")],
                                   env=dict(os.environ))
    async with stdio_client(params) as (rd, wr):
        async with ClientSession(rd, wr) as s:
            await s.initialize()
            r = await s.call_tool(tool, args)
            for c in r.content:
                if c.type == "text":
                    print(c.text)
                elif c.type == "image":
                    os.makedirs(OUT, exist_ok=True)
                    ext = "jpg" if "jpeg" in c.mimeType else "png"
                    path = os.path.join(OUT, f"{tool}_{time.strftime('%H%M%S')}.{ext}")
                    with open(path, "wb") as f:
                        f.write(base64.b64decode(c.data))
                    print(f"[image saved] {path}")
            return 1 if r.isError else 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(asyncio.run(main(sys.argv[1], json.loads(sys.argv[2]) if len(sys.argv) > 2 else {})))
