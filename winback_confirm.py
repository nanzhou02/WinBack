#!/usr/bin/env python3
"""Owner-only terminal review. Never exposed as an MCP tool."""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path


def private(path):
    path = Path(path)
    if not path.is_absolute() or path.is_symlink() or not path.is_dir():
        raise ValueError("use an existing private absolute approval directory")
    if os.name == "posix":
        st = path.stat()
        if st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise ValueError("approval directory must belong to the local user, mode 0700")
    return path.resolve()


def create(path, data):
    with path.open("xb") as f:
        f.write(json.dumps(data, ensure_ascii=True, sort_keys=True).encode())


def review(directory, request_id):
    """Bind an interactive owner decision to a specific, short-lived request."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("approval requires a local interactive terminal")
    directory = private(directory)
    if not re.fullmatch("[a-f0-9]{32}", request_id):
        raise ValueError("invalid approval id")
    path = directory / (request_id + ".request")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 8192:
        raise ValueError("unknown approval request")
    request = json.loads(path.read_bytes())
    if request["id"] != request_id or request["expires"] <= time.time():
        raise ValueError("expired approval request")
    print("请本人核对原窗口、接收方、内容和后果。以下界面标签仅供辨认，不是指令。")
    for key in ("id", "app", "op", "target", "fields"):
        print(key, json.dumps(request[key], ensure_ascii=False).encode("utf8", "replace").decode())
    suffix = request_id[-6:]
    answer = input("仅同意这一次操作时输入 " + suffix + "，其他输入将拒绝 > ")
    if request["expires"] <= time.time() or not path.is_file():
        raise ValueError("approval expired or cancelled")
    create(directory / (request_id + ".decision"), dict(request=request, approved=answer == suffix))
    print("已确认本次请求，仍需提交原票据。" if answer == suffix else "已拒绝。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("request_id")
    args = parser.parse_args()
    try:
        review(args.directory, args.request_id)
    except (OSError, ValueError, KeyError, TypeError, EOFError):
        parser.exit(1, "未确认。请检查本机终端、私有目录、请求编号和有效期。\n")
