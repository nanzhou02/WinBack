"""Local test transport for a live Codex operator. No recorded decisions or task logic.

Run under linux/mcp_sentinel.py with synthetic data only. The owner chooses all
executable aliases at startup. One request file contains {"tool": "...", "args":
{...}}. Only the actual operator decides what to do with the next observation.
Private request/reply files contain test data and tokens; never publish them.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from verify_live import check

ROOT = Path(__file__).resolve().parents[1]


def write(path, obj):
    temporary = path.with_suffix(".tmp")
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)
    temporary.replace(path)


def start(args, output):
    # This is a tool connection only. The enclosing Codex agent supplies
    # decisions. Do not inherit a user's CLI profile, sign-in or model key.
    home = output / "client"
    home.mkdir()
    env = dict(
        HOME=str(home),
        CODEX_HOME=str(home / ".codex"),
        PATH=os.environ["PATH"],
        LANG="C.UTF-8",
        OPENAI_BASE_URL="http://127.0.0.1:1/v1",
        RUST_LOG="error",
    )
    (home / ".codex").mkdir()
    cmd = ["codex", "mcp", "add", "winback"]
    for name in (
        "PATH",
        "LD_LIBRARY_PATH",
        "GI_TYPELIB_PATH",
        "XDG_DATA_DIRS",
        "GSETTINGS_SCHEMA_DIR",
        "PYTHONPATH",
        "LANG",
    ):
        if os.environ.get(name):
            cmd.extend(["--env", name + "=" + os.environ[name]])
    cmd.extend(
        [
            "--",
            sys.executable,
            "-B",
            str(ROOT / "winback_mcp.py"),
            "--output-root",
            str(output / "private"),
        ]
    )
    for spec in args.app:
        alias, name = spec.split("=", 1)
        binary = shutil.which(name)
        check(binary, "missing approved application")
        cmd.extend(["--allow-app", alias + "=" + binary, "--agent-app", alias])
    for name in args.export:
        cmd.extend(["--export-app", name, "--shortcut-app", name])
    for name in args.visual:
        cmd.extend(["--visual-app", name])
    if args.policy:
        cmd.extend(["--policy-file", str(args.policy.resolve())])
    subprocess.run(cmd, cwd=ROOT, env=env, check=True, stdout=subprocess.DEVNULL)
    return subprocess.Popen(
        ["codex", "app-server", "--listen", "stdio://"],
        cwd=ROOT,
        env=env,
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )


class Client:
    def __init__(self, proc, *, windows=False):
        self.windows = windows
        self.proc = proc
        self.seq = 0
        data = self.rpc(
            "initialize",
            dict(
                capabilities=dict(experimentalApi=True),
                clientInfo=dict(name="winback-lab", title="WinBack live test", version="1.0.0"),
            ),
        )
        self.rpc("initialized", {}, notify=True)
        listing = self.rpc("skills/list", dict(cwds=[str(ROOT)], forceReload=True))
        skills = [s for item in listing["data"] for s in item["skills"] if s["name"] == "winback"]
        skill = ROOT / ".agents/skills/winback/SKILL.md"
        check(
            len(skills) == 1
            and skills[0]["enabled"]
            and skills[0]["scope"] == "repo"
            and Path(skills[0]["path"]).resolve() == skill
            and "$winback" in skills[0]["interface"]["defaultPrompt"],
            "project Skill not available",
        )
        self.thread = self.rpc("thread/start", dict(cwd=str(ROOT), ephemeral=True))["thread"]["id"]
        (server,) = self.rpc(
            "mcpServerStatus/list", dict(threadId=self.thread, serverName="winback")
        )["data"]
        self.tools = set(server["tools"])
        check(
            server["runtimeStatus"] == "connected"
            and not server["toolsError"]
            and "winback_goal" in self.tools,
            "WinBack not connected",
        )
        self.report = dict(
            cli=data["userAgent"].split()[0],
            client_display=None if windows else os.environ["DISPLAY"],
            skill=dict(
                name=skills[0]["name"],
                scope=skills[0]["scope"],
                enabled=True,
                sha256=hashlib.sha256(skill.read_bytes()).hexdigest(),
            ),
            version=server["serverInfo"]["version"],
            apps={},
            events=[],
        )

    def rpc(self, method, params, notify=False):
        self.seq += 1
        message = dict(method=method, params=params, jsonrpc="2.0")
        if not notify:
            message["id"] = self.seq
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()
        if notify:
            return
        while True:
            line = self.proc.stdout.readline()
            check(line, "Codex CLI disconnected")
            frame = json.loads(line)
            if frame.get("id") == self.seq and ("result" in frame or "error" in frame):
                check("result" in frame, "Codex tool request failed")
                return frame["result"]

    def call(self, tool, args):
        check(tool in self.tools and tool.startswith("winback_"), "unknown WinBack tool")
        event = dict(tool=tool, start_ns=time.monotonic_ns())
        response = self.rpc(
            "mcpServer/tool/call",
            dict(threadId=self.thread, server="winback", tool=tool, arguments=args),
        )
        data = response.get("structuredContent") or json.loads(response["content"][0]["text"])
        event.update(end_ns=time.monotonic_ns(), ok=data["ok"])
        check(
            data["foreground_fallback"] is False
            and (not data["ok"] or data["policy"] == "strict_background"),
            "unsafe MCP response",
        )
        if tool == "winback_open" and data["ok"]:
            obs = data["observation"]
            if self.windows:
                check(
                    obs["strict_background"] and obs["desktop"] == "main", "wrong Windows session"
                )
                keys = ("desktop", "pid")
            else:
                check(
                    obs["strict_background"] and obs["display"] != self.report["client_display"],
                    "shared display",
                )
                keys = ("display", "pid", "server_pid")
            self.report["apps"][obs["app"]] = {k: obs[k] for k in keys}
        if tool == "winback_status" and data["ok"]:
            event["sessions"] = len(data["interactive"]["sessions"])
        for key in ("verified", "submitted", "outcome", "maybe_submitted", "verification"):
            if key in data:
                event[key] = data[key]
        if "result" in data:
            event["result"] = {
                k: data["result"][k]
                for k in ("route", "time_ns", "op", "app", "pid", "server_pid", "display")
                if k in data["result"]
            }
        if "task" in data:
            task = data["task"]
            event.update(state=task["state"], actions=task["actions"], turns=task["turns"])
            if "decision" in args:
                event["decision"] = {
                    k: v
                    for k, v in args["decision"].items()
                    if k in ("op", "app", "target", "field", "command")
                }
            if task["state"] != "waiting":
                event["verification"] = task["verification"]
                event["steps"] = task["steps"]
                event["maybe_submitted"] = task["maybe_submitted"]
                event["artifacts"] = [
                    {**f, "file": Path(f["file"]).name} for f in task["artifacts"].values()
                ]
        self.report["events"].append(event)
        return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--app", action="append", required=True)
    parser.add_argument("--export", action="append", default=[])
    parser.add_argument("--visual", action="append", default=[])
    parser.add_argument("--policy", type=Path)
    args = parser.parse_args()
    check(
        os.environ.get("WB_VIRTUAL") == "1" and sys.platform == "linux",
        "private test display required",
    )
    os.umask(0o077)
    output = args.out.resolve()
    output.mkdir(mode=0o700)
    proc = start(args, output)
    try:
        client = Client(proc)
        write(output / "ready.json", client.report)
        for seq in range(1, 201):
            src = output / f"{seq}.request"
            while not src.exists():
                check(proc.poll() is None, "Codex CLI exited")
                time.sleep(0.05)
            req = json.loads(src.read_text())
            if req == {"end": True}:
                write(output / "client.json", client.report)
                return
            data = client.call(req["tool"], req["args"])
            write(output / f"{seq}.response", data)
        raise RuntimeError("test request limit reached")
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=3)


if __name__ == "__main__":
    main()
