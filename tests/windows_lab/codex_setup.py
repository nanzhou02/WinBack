"""Install one pinned Windows CLI in the hosted runner's temporary folder only."""

import base64
import hashlib
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

VERSION = "0.172.0-alpha.2"
DIGEST = "afD4MW+FKYPw/cqmM4DdEZgsxelUfuBnz8kjg3aRCrRyuO2fpqgepmws4D8f9HxNRR+VeUG7FNk/wZ3aWFl+5g=="
BINARY = "package/vendor/x86_64-pc-windows-msvc/bin/codex.exe"


def install():
    if (
        os.name != "nt"
        or os.getenv("WB_LAB") != "github-hosted"
        or os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch"
    ):
        raise RuntimeError("disposable Windows Actions runner only")
    root = Path(os.environ["RUNNER_TEMP"]) / "wb-codex"
    root.mkdir()
    archive = root / "codex.tgz"
    url = f"https://registry.npmjs.org/@openai/codex/-/codex-{VERSION}-win32-x64.tgz"
    subprocess.run(
        [
            "curl.exe",
            "-fsSL",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--retry",
            "1",
            "--max-time",
            "120",
            "-o",
            str(archive),
            url,
        ],
        check=True,
    )
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha512").digest() != base64.b64decode(DIGEST):
            raise RuntimeError("unexpected CLI package")
    with tarfile.open(archive, "r:gz") as package:
        member = package.getmember(BINARY)
        if not member.isfile():
            raise RuntimeError("invalid CLI file")
        with package.extractfile(member) as src, (root / "codex.exe").open("xb") as dest:
            shutil.copyfileobj(src, dest)
    print("LAB-Codex verified npm SHA512", VERSION)


if __name__ == "__main__":
    install()
