"""Exercise the real Windows Python -> C# JSON contract with mock OS APIs on Linux."""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bridge.native import Windows
from bridge.service import Service
from winback_mcp import serve


def exercise_single(adapter):
    """Real CLI parser and ticket handling, with the synthetic UIA query control."""
    ui = Windows()
    ui.exe = adapter
    policy = dict(
        read_fields=[{"automation_id": "Query"}], edit_fields=[{"automation_id": "Query"}]
    )
    service = Service(ui, policies={"main": policy})
    call = service.call
    health = call("winback_status", {"target": "main"})
    assert health["readiness"]["state"] == "authorized", health
    view = call("winback_observe", {"view": "scan"})["observation"]
    assert [c["id"] for c in view["controls"]] == ["Query"]
    sample = '订单 WB-005 & "保留"'
    job = dict(
        op="set",
        target="#Query",
        text=sample,
        expect={"source": "field", "automation_id": "Query", "equals": sample},
    )
    proposal = call("winback_plan", job)
    assert sample not in str(proposal) and not proposal["submitted"]
    result = call("winback_execute", {"ticket": proposal["ticket"]})
    assert result["outcome"] == "verified" and result["submitted"]
    assert call("winback_plan", job)["outcome"] == "already_satisfied"
    print(
        "PASS Windows MCP single panel -> C# stdin -> restricted field -> verified without replay"
    )


def server(adapter, output):
    platform = Windows(output, grants={"notes": "fixture"}, agents=["notes"], exports=["notes"])
    platform.exe = adapter
    return Service(platform)


async def exercise(client):
    async def call(name, args):
        result = await client.call_tool("winback_" + name, args)
        data = result.structuredContent
        assert not result.isError and data["ok"] and data["foreground_fallback"] is False, data
        return data

    assert len((await client.list_tools()).tools) == 12
    assert (await call("status", {}))["platform"] == "windows"
    opened = (await call("open", dict(app="notes")))["observation"]
    assert len(opened["windows"]) == 2 and opened["desktop"] == "main"
    content = "库存 17 件\n第二行\n"
    state = (
        await call(
            "goal",
            dict(
                mode="client",
                goal="Check a multiline document",
                scope=[
                    dict(
                        session=opened["session"],
                        read=True,
                        edit=True,
                        switch=True,
                        export="stock.md",
                    )
                ],
                checks=[dict(app="notes", source="export", equals=content)],
            ),
        )
    )["task"]
    for decision in [
        dict(
            plan=["Select and verify", "Write report"], op="switch", app="notes", destination="w1"
        ),
        dict(op="set", app="notes", field="c0", text=content),
        dict(op="save", app="notes"),
        dict(op="finish", summary="done"),
    ]:
        assert state["state"] == "waiting" and not state["context"]["rejection"], state
        state = (await call("advance", dict(turn=state["turn"], decision=decision)))["task"]
    assert state["state"] == "complete" and not state["maybe_submitted"], state
    assert [s["route"] for s in state["steps"]] == ["logical window", "uia", "verified UIA copy"]
    assert Path(state["artifacts"]["notes"]["file"]).read_bytes() == content.encode()
    assert not (await call("close", dict(session=opened["session"])))["application_closed"]
    for _ in range(2):
        assert (await call("stop", {}))["stop_requested"]
    print(
        "PASS Windows MCP stdio -> broker -> C# scope -> UIA simulation -> UTF-8 readback and export"
    )


async def run(adapter, output):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", str(Path(__file__).resolve()), str(adapter), "--serve", output],
        env={k: os.environ[k] for k in ("WB_DOTNET", "WB_RUNNER", "PATH") if k in os.environ},
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        await exercise(client)


if __name__ == "__main__":
    adapter = Path(sys.argv[1]).resolve()
    if sys.argv[2:3] == ["--serve"]:
        asyncio.run(serve(server(adapter, Path(sys.argv[3]))))
    else:
        with tempfile.TemporaryDirectory() as root:
            asyncio.run(run(adapter, root))
            exercise_single(adapter)
