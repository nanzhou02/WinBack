"""Probe a fresh local WinBack stdio server, without opening any application."""

import json
import os
import sys
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def verify(options):
    # Use only the current project's own server in the requested interpreter.
    # Never start a different program obtained from an existing registration.
    server = Path(__file__).resolve().parents[1] / "winback_mcp.py"
    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", str(server), *options],
        env={
            k: os.environ[k]
            for k in (
                "PATH",
                "HOME",
                "USERPROFILE",
                "SystemRoot",
                "TEMP",
                "TMP",
                "LOCALAPPDATA",
                "LD_LIBRARY_PATH",
                "GI_TYPELIB_PATH",
                "XDG_DATA_DIRS",
                "GSETTINGS_SCHEMA_DIR",
                "PYTHONPATH",
                "LANG",
            )
            if k in os.environ
        },
    )
    with anyio.fail_after(25):
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            info = await session.initialize()
            tools = {t.name for t in (await session.list_tools()).tools}
            if (
                info.serverInfo.name != "winback"
                or not {"winback_status", "winback_plan", "winback_execute", "winback_cancel"}
                <= tools
            ):
                raise ValueError("missing WinBack capabilities")
            reply = await session.call_tool("winback_status", {})
            status = reply.structuredContent or {}
            if (
                reply.isError
                or not status.get("ok")
                or status.get("foreground_fallback") is not False
                or status.get("policy") != "strict_background"
                or status.get("active_goal")
                or status.get("interactive", {}).get("sessions")
            ):
                raise ValueError("unsafe or busy WinBack connection")
            return dict(
                version=info.serverInfo.version,
                platform=status["platform"],
                tools=len(tools),
                readiness=status["readiness"]["state"],
                protections=status["protections"],
            )


if __name__ == "__main__":
    print(json.dumps(anyio.run(verify, sys.argv[1:])))
