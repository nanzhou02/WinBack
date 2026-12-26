"""Bounded CI checks for the manual Codex trial, with no network listener.

The operator sees only fixture assertions on this run's GitHub Check. Each
choice is an enum, tied to one prompt. A response commit has the identical
tree as the tested revision. No branch is checked out, evaluated or executed.
"""

import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request


def validate(row, *, tree, prompt, choices):
    if row.get("tree", {}).get("sha") != tree:
        return None
    message = row.get("message", "")
    if not isinstance(message, str) or len(message) > 180:
        return None
    prefix, sep, value = message.strip().partition(" ")
    if sep and prefix == prompt and value in (*choices, "stop"):
        return value
    return None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Review:
    def __init__(self):
        repo = os.environ["GITHUB_REPOSITORY"]
        self.run = os.environ["GITHUB_RUN_ID"]
        self.sha = os.environ["GITHUB_SHA"]
        self.seq = 0
        if (
            not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)
            or not re.fullmatch("[0-9]+", self.run)
            or not re.fullmatch("[0-9a-f]{40}", self.sha)
        ):
            raise ValueError("invalid CI identity")
        self.url = "https://api.github.com/repos/" + repo + "/"
        self.opener = urllib.request.build_opener(NoRedirect())
        self.token = os.environ.pop("WB_REPORT_TOKEN")
        self.tree = self.api("git/commits/" + self.sha)["tree"]["sha"]
        self.name = "WinBack Skill " + self.run
        result = self.api(
            "check-runs", "POST", dict(name=self.name, head_sha=self.sha, status="in_progress")
        )
        self.check = "check-runs/" + str(int(result["id"]))
        print("LAB-Review", result["id"], flush=True)

    def api(self, path, method="GET", body=None):
        request = urllib.request.Request(
            self.url + path,
            method=method,
            headers={
                "Authorization": "Bearer " + self.token,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "Cache-Control": "no-cache",
                "Content-Type": "application/json",
                "User-Agent": "winback-fixture-check",
            },
            data=None if body is None else json.dumps(body).encode(),
        )
        with self.opener.open(request, timeout=10) as response:
            return json.load(response)

    def publish(self, phase, **fields):
        data = dict(run=self.run, seq=self.seq, phase=phase, **fields)
        payload = dict(
            output=dict(title="WinBack " + phase, summary=json.dumps(data, ensure_ascii=True))
        )
        if phase in ("success", "failure"):
            payload.update(status="completed", conclusion=phase)
        self.api(self.check, "PATCH", payload)

    def ask(self, app, observation, choices):
        if not choices or any(not re.fullmatch(r"[a-z-]{1,20}", c) for c in choices):
            raise ValueError("invalid test actions")
        self.seq += 1
        if self.seq > 36:
            raise ValueError("step limit")
        nonce = "WB-" + self.run + "-" + str(self.seq) + "-" + secrets.token_hex(10)
        self.publish("choose", app=app, observation=observation, prompt=nonce, choices=choices)
        until = time.monotonic() + 47
        previous = None
        while time.monotonic() < until:
            try:
                ref = self.api("git/ref/heads/lab/wb-answer-" + self.run)["object"]["sha"]
                if ref != previous and re.fullmatch("[a-f0-9]{40}", ref):
                    row = self.api("git/commits/" + ref)
                    value = validate(row, tree=self.tree, prompt=nonce, choices=choices)
                    if value == "stop":
                        raise RuntimeError("stopped by operator")
                    if value:
                        self.publish("checking", app=app, decision=value)
                        return dict(seq=self.seq, choice=value, response=ref, prompt=nonce)
                    previous = ref
            except urllib.error.HTTPError as exc:
                if exc.code not in (404, 502, 503, 504):
                    raise
            time.sleep(1.4)
        raise RuntimeError("operator absent, no default action")
