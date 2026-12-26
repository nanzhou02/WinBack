#!/usr/bin/env python3
"""Check locally or explicitly register a validated WinBack MCP command in Codex. Python 3.11+."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def read_json(command):
    run = subprocess.run(
        command, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=35
    )
    if run.returncode:
        raise ValueError("check failed; verify Python, arguments, app paths and permissions")
    return json.loads(run.stdout.decode("utf-8-sig"))


def command_for(args):
    env = ROOT / ".venv"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if args.install:
        if env.exists() or env.is_symlink():
            raise ValueError(
                "refusing to modify an existing .venv; use it directly or create a clean project"
            )
        subprocess.run([sys.executable, "-m", "venv", str(env)], cwd=ROOT, check=True)
        subprocess.run(
            [str(python), "-m", "pip", "install", "-r", "requirements-mcp.txt"],
            cwd=ROOT,
            stdout=sys.stderr,
            check=True,
        )
    if not python.is_file():
        python = Path(sys.executable)
    cmd = [str(python), "-B", str(ROOT / "winback_mcp.py")]
    for key in (
        "allow_app",
        "agent_app",
        "visual_app",
        "shortcut_app",
        "export_app",
        "command_target",
    ):
        for opt in getattr(args, key):
            cmd.extend(["--" + key.replace("_", "-"), opt])
    for key in ("policy_file", "approval_dir"):
        path = getattr(args, key)
        if path:
            cmd.extend(["--" + key.replace("_", "-"), str(path.absolute())])
    if args.confirm_all:
        cmd.append("--confirm-all")
    return cmd


def connect(args):
    cli = shutil.which("codex")
    cmd = command_for(args)
    report = {
        "skill_present": (ROOT / ".agents/skills/winback/SKILL.md").is_file(),
        "codex_cli": bool(cli),
        "python": cmd[0],
        "mcp_dependencies": False,
        "native_windows": os.name == "nt" and (ROOT / "windows/bin/WinBack.exe").is_file(),
    }
    probe = subprocess.run(
        [
            cmd[0],
            "-B",
            "-c",
            "import mcp, jsonschema, anyio; assert __import__('sys').version_info>=(3,11)",
        ],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=25,
    )
    report["mcp_dependencies"] = probe.returncode == 0
    if not report["mcp_dependencies"]:
        if args.register or args.test_stdio:
            raise ValueError("install the MCP requirements first or use --install on a fresh copy")
        report["next"] = (
            "Use windows/Connect-Codex.cmd for native Windows or install requirements-mcp.txt for MCP."
        )
        return report
    flags = ["--check-target", args.target] if args.target else ["--check"]
    status = read_json(cmd + flags)
    if (
        status.get("policy") != "strict_background"
        or status.get("foreground_fallback") is not False
    ):
        raise ValueError("missing strict-background policy")
    report.update(
        platform=status["platform"],
        readiness=status["readiness"],
        protections=status["protections"],
    )
    report["registration"] = "cli_unavailable" if not cli else "unverified"
    if args.test_stdio or args.register:
        try:
            check = read_json([cmd[0], "-B", "-m", "bridge.connection", *cmd[3:]])
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise ValueError(
                "local MCP handshake failed; check server dependencies and options"
            ) from exc
        if check["platform"] != status["platform"] or check["protections"] != status["protections"]:
            raise ValueError("local connection does not match the requested configuration")
        report["local_stdio"] = check
    if not cli:
        if args.register:
            raise ValueError(
                "Codex CLI was not found; register this stdio server in the local client"
            )
        return report
    if os.name == "nt" and cli.lower().endswith((".cmd", ".bat")):
        # Windows command shims are processed by cmd.exe even with shell=False.
        if any(re.search(r'[%!&|<>^"\r\n]', s) for s in [cli, *cmd]):
            raise ValueError("unsafe path or argument for Windows Codex shim")
    registered = read_json([cli, "mcp", "list", "--json"])
    matches = [r for r in registered if r["name"] == args.name]
    report["registration"] = "missing"
    if matches:
        trans = matches[0].get("transport", {})
        same = trans.get("command") == cmd[0] and trans.get("args") == cmd[1:]
        report["registration"] = (
            "matching" if same and matches[0].get("enabled") else "different_or_disabled"
        )
        if args.register and report["registration"] != "matching":
            raise ValueError("existing Codex MCP configuration differs; not overwritten")
    elif args.register:
        if not report["skill_present"] or status["readiness"]["state"] in (
            "not_built",
            "missing_dependencies",
            "missing_app",
            "unavailable",
        ):
            raise ValueError("resolve local readiness problems before registration")
        subprocess.run(
            [cli, "mcp", "add", args.name, "--", *cmd], cwd=ROOT, check=True, stdout=subprocess.PIPE
        )
        saved = read_json([cli, "mcp", "get", args.name, "--json"])
        if (
            not saved.get("enabled")
            or saved["transport"].get("command") != cmd[0]
            or saved["transport"].get("args") != cmd[1:]
        ):
            raise ValueError("could not verify the registration")
        report["registration"] = "added"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--install",
        action="store_true",
        help="create a NEW .venv and install requirements-mcp.txt",
    )
    parser.add_argument(
        "--register",
        action="store_true",
        help="add a new persistent Codex MCP registration without overwriting",
    )
    parser.add_argument(
        "--test-stdio",
        action="store_true",
        help="verify local initialization, tools and status without launching apps (automatic with --register)",
    )
    parser.add_argument("--name", default="winback")
    parser.add_argument("--target", help="diagnose this slot or app, without launching it")
    for key in (
        "allow-app",
        "agent-app",
        "visual-app",
        "shortcut-app",
        "export-app",
        "command-target",
    ):
        parser.add_argument("--" + key, action="append", default=[])
    parser.add_argument("--policy-file", type=Path)
    parser.add_argument("--approval-dir", type=Path)
    parser.add_argument("--confirm-all", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", args.name):
        parser.error("invalid Codex server name")
    try:
        print(json.dumps(connect(args), indent=2, ensure_ascii=True))
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, TypeError) as exc:
        parser.exit(
            1,
            "WinBack: "
            + (
                str(exc)
                if type(exc) is ValueError
                else "local setup failed; inspect dependencies and client configuration"
            )
            + "\n",
        )


if __name__ == "__main__":
    main()
