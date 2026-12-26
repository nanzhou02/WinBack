"""Windows Skill trial. Only fixture choices reach the synthetic application.

A real Codex operator chooses a plan from the observed controls, then reviews
the provider and separately chooses whether to spend its ticket. The test never
accepts arbitrary text, a command line, a URL, an approval or a resource handle.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from checks import OFFICE, WEIXIN_PROVIDER, check_foreground
from codex_setup import VERSION
from exercise import ROOT, Windows, require, weixin_user_control
from review import Review

sys.path.insert(0, str(ROOT / "tests"))
from codex_live import Client

BROWSER = "chrome"
DEMO = "demo"
WX = "wechat-click"
SUPPORTED = {BROWSER, DEMO, WX} | OFFICE
ENTRY = {"role": "text", "name": "WB entry"}
RECEIPT = {"role": "text", "name": "WB receipt"}
QUERY = {"automation_id": "Query"}
SAMPLE = "WB-17-中文"
CONFIRMED = "Confirmed " + SAMPLE + " #1"
VALUE = "WB-001"
SETTINGS = "Network proxy settings"
RETURN = "Back"
PROGRAMS = {
    BROWSER: "chrome",
    DEMO: "winbackdemo",
    WX: "weixin",
    "word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
}
CASES = {
    BROWSER: dict(read_fields=[ENTRY, RECEIPT], edit_fields=[ENTRY], targets=["WB apply", "Send"]),
    DEMO: dict(
        read_fields=[QUERY, {"automation_id": "Result"}],
        edit_fields=[QUERY],
        targets=["查询"],
        confirm=["查询"],
    ),
    WX: dict(targets=[SETTINGS, RETURN]),
    **{a: dict(targets=["View"]) for a in OFFICE},
}
ALLOWED = {
    BROWSER: {"WB entry", "WB receipt", "WB apply", "Send"},
    DEMO: {"记录编号", "查询", "等待查询"},
    WX: {SETTINGS, RETURN},
    **{a: {"View"} for a in OFFICE},
}
FIXTURES = {"word": "docx", "excel": "xlsx", "powerpoint": "pptx"}


def policy(app):
    return {app: CASES[app]}


def validate_cases(items, viewer):
    require(
        items and len(items) == len(set(items)) and set(items) <= SUPPORTED,
        "unknown fixture",
    )
    require(
        bool(set(items) & OFFICE) == viewer,
        "explicit temporary Viewer Mode opt-in required",
    )


def source():
    import checks

    digest = hashlib.sha256(checks.source_digest().encode())
    files = [
        ROOT / "tests/codex_live.py",
        ROOT / "winback_connect.py",
        ROOT / "winback_confirm.py",
        ROOT / "winback_mcp.py",
        ROOT / "requirements-mcp.txt",
        *sorted((ROOT / ".agents/skills/winback").rglob("*")),
    ]
    for p in files:
        if p.is_file():
            digest.update(p.relative_to(ROOT).as_posix().encode() + b"\0")
            digest.update(hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).digest())
    return digest.hexdigest()


def sample(host):
    host.stdin.write("sample\n")
    host.stdin.flush()
    prefix, *counts = host.stdout.readline().split()
    require(prefix == "SAMPLE" and len(counts) == 4, "missing overlap counters")
    return [int(n) for n in counts]


def baseline(app, slot, pid, row):
    # Independent test-only preconditions. No UI tree, document, screenshot
    # or hidden field text is returned to the planner or saved to the report.
    backend = Windows(grants={app: slot})
    live = backend.live
    try:
        view = live.open(app, _complete=True)
        # Chromium may expose only its shell until the first UIA client
        # connects. Never admit a page by title alone.
        for attempt in range(8):
            require(
                view["pid"] == pid
                and len(view["windows"]) == 1
                and not view["windows"][0]["dialog"],
                "unexpected fixture window",
            )
            controls = view["controls"]
            row["total_controls"] = len(controls)
            if app != BROWSER:
                break
            row["fixture_title"] = "555-0199" in view["title"]
            row["canary_present"] = any(
                c["name"] == "WB private" and "set" in c["actions"] for c in controls
            )
            if row["fixture_title"] and row["canary_present"]:
                break
            if attempt < 7:
                time.sleep(0.6)
                view = live.observe(view["session"], _complete=True)
        else:
            raise RuntimeError("test canary not present")
        if app in OFFICE:
            row["viewer_banner"] = any(
                "viewer mode" in c["name"].lower() or "view and print only" in c["name"].lower()
                for c in controls
            )
            row["fixture_title"] = "winback" in view["title"].lower()
            require(
                row["fixture_title"] and row["viewer_banner"],
                "Office not in Viewer Mode",
            )
    finally:
        live.close()


@contextmanager
def connect(app, slot, row):
    root = Path(os.environ["RUNNER_TEMP"]) / "wb-codex"
    home = root / app
    home.mkdir()
    # Only this fresh profile. Do not inherit a provider key, GitHub token,
    # agent configuration or any logged-in profile from the test host.
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "PATHEXT",
            "SYSTEMROOT",
            "WINDIR",
            "COMSPEC",
            "TEMP",
            "TMP",
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
            "PROGRAMDATA",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "PROCESSOR_ARCHITECTURE",
            "NUMBER_OF_PROCESSORS",
            "USERNAME",
            "SYSTEMDRIVE",
        }
    }
    env.update(
        PATH=str(root) + os.pathsep + os.environ["PATH"],
        CODEX_HOME=str(home),
        OPENAI_BASE_URL="http://127.0.0.1:1/v1",
        PYTHONUTF8="1",
        RUST_LOG="error",
    )
    config = home / "policy.json"
    config.write_text(json.dumps(policy(app)), encoding="utf-8")
    flags = [
        "--allow-app",
        app + "=" + slot,
        "--agent-app",
        app,
        "--policy-file",
        str(config),
    ]
    if app == DEMO:
        folder = home / "review"
        folder.mkdir()
        flags.extend(["--approval-dir", str(folder)])
    row["stage"] = "registration"
    setup = subprocess.run(
        [
            sys.executable,
            "-B",
            "winback_connect.py",
            "--register",
            "--target",
            app,
            *flags,
        ],
        env=env,
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=75,
    )
    if setup.returncode:
        reason = setup.stderr.decode("utf8", "replace")
        for msg in (
            "handshake failed",
            "could not verify",
            "not found",
            "check failed",
            "not overwritten",
            "resolve local readiness",
            "local setup failed",
        ):
            if msg in reason:
                row["setup_detail"] = msg
        raise RuntimeError("registration failed")
    report = json.loads(setup.stdout)
    row.update(
        registration=report["registration"],
        health=report["readiness"]["state"],
        tool_count=report["local_stdio"]["tools"],
    )
    require(
        row["registration"] == "added"
        and row["health"] == "authorized"
        and row["tool_count"] == 12
        and report["skill_present"],
        "local setup incomplete",
    )
    row["stage"] = "codex"
    proc = subprocess.Popen(
        [str(root / "codex.exe"), "app-server", "--listen", "stdio://"],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        text=True,
        encoding="utf-8",
    )
    try:
        client = Client(proc, windows=True)
        row.update(
            cli=client.report["cli"],
            skill=client.report["skill"],
            mcp=client.report["version"],
        )
        require(
            row["cli"].endswith("/" + VERSION) and len(client.tools) == 12,
            "wrong CLI version",
        )
        yield client
    finally:
        proc.stdin.close()
        try:
            proc.wait(8)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(4)
        proc.stdout.close()


def proposals(app):
    def field(name, text):
        return dict(source="field", role="text", name=name, equals=text)

    def exists(name):
        return dict(source="control", role="button", name=name, present=True)

    if app == BROWSER:
        return dict(
            fill=(
                "WB entry",
                dict(op="set", text=SAMPLE, expect=field("WB entry", SAMPLE)),
            ),
            apply=("WB apply", dict(op="click", expect=field("WB receipt", CONFIRMED))),
        )
    if app == DEMO:
        return dict(
            number=(
                "记录编号",
                dict(
                    op="set",
                    text=VALUE,
                    expect=dict(source="field", automation_id="Query", equals=VALUE),
                ),
            ),
            review=(
                "查询",
                dict(
                    op="click",
                    expect=dict(
                        source="control",
                        automation_id="Result",
                        name="已找到 WB-001",
                        present=True,
                    ),
                ),
            ),
        )
    if app == WX:
        return dict(
            settings=(SETTINGS, dict(op="click", expect=exists(RETURN))),
            back=(RETURN, dict(op="click", expect=exists(SETTINGS))),
        )
    return dict(
        view=(
            "View",
            dict(
                op="select",
                expect=dict(source="control", name="View", role="page tab", selected=True),
            ),
        )
    )


def compact(app, snap):
    require(
        snap["field_limited"]
        and not snap["title"]
        and len(snap["windows"]) == 1
        and not snap["windows"][0]["title"]
        and not snap["windows"][0]["dialog"],
        "unfiltered or ambiguous window",
    )
    items = []
    for c in snap["controls"]:
        require(c["name"] in ALLOWED[app], "unexpected control name")
        items.append(
            {k: c[k] for k in ("role", "name", "actions", "selected", "enabled") if k in c}
        )
    return items


def perform(client, host, app, pid, review, row):
    row.update(events=[], decisions=[], actions=[], views=[], denied=[])

    def call(op, /, *, negative=False, **args):
        row["stage"] = "call-" + op
        event = {"tool": op}
        row["events"].append(event)
        before = sample(host)
        data = client.call("winback_" + op, args)
        after = sample(host)
        event.update(ok=data["ok"], before=before, after=after)
        encoded = json.dumps(data)
        require(
            all(marker not in encoded for marker in ("555-0199", "WB private", "Internal note")),
            "privacy marker in MCP response",
        )
        require(
            not data.get("maybe_submitted") and not data.get("maybeSubmitted"),
            "uncertain, do not retry",
        )
        if negative:
            require(
                not data["ok"]
                and not data.get("ticket")
                and data.get("outcome") == "not_submitted",
                "negative control produced an action",
            )
            return data
        if not data["ok"]:
            # Only stable, locally defined categories are safe to log.
            text = data.get("error", "")
            for token in (
                "field limits",
                "cannot verify",
                "field permissions",
                "binding changed",
                "ambiguous",
                "expired",
                "field grant",
                "review cannot bind",
                "refused",
                "approval",
                "owner",
                "unavailable",
                "unauthorized",
                "focus policy",
                "ticket",
                "observation",
                "unexpected",
                "incomplete",
                "plan",
                "permission",
                "target",
            ):
                if token in text:
                    row["category"] = token
                    break
            raise RuntimeError("broker stopped")
        return data

    def decide(observation, choices):
        row["stage"] = "review"
        reply = review.ask(app, observation, choices)
        row["decisions"].append(reply)
        return reply["choice"]

    first = call("status")
    require(
        first["platform"] == "windows"
        and not first.get("busy")
        and not first.get("active_goal")
        and not first["interactive"]["sessions"]
        and first["agent_apps"] == [app]
        and first["protections"]["field_limits"] == [app]
        and first["protections"]["owner_confirmation"] == (app == DEMO),
        "wrong permissions",
    )
    status = call("status", target=app)
    row.update(
        ready=status["readiness"]["state"],
        limited=status["protections"]["field_limits"],
    )
    require(
        row["ready"] == "authorized" and status["readiness"]["can_request_plan"],
        "not authorized",
    )
    probe = call("probe", app=app)["probe"]
    require(
        probe["strictBackground"]
        and probe["foreground"]["allowed"]
        and probe["canAct"]
        and probe["session"] == "main"
        and probe["program"].lower() == PROGRAMS[app],
        "wrong program",
    )
    view = call("open", app=app)["observation"]
    require(
        view["pid"] == pid and view["can_act"] and view["foreground"]["allowed"],
        "wrong PID",
    )
    session = view["session"]
    window = view["window_ref"]

    def observe():
        snap = call("observe", session=session)["observation"]
        require(window == snap["window_ref"] and snap["pid"] == pid, "window changed")
        return snap

    def contents(snap):
        items = compact(app, snap)
        for control, item in zip(snap["controls"], items, strict=True):
            if "read" in item["actions"]:
                field = call("observe", session=session, ref=control["ref"])["observation"]
                require(
                    field["window_ref"] == window
                    and field["text"] in ("", "WB-start", SAMPLE, VALUE, "Waiting", CONFIRMED),
                    "unexpected test value",
                )
                item["text"] = field["text"]
        row["views"].append(items)
        return items

    row["stage"] = "restricted-scan"
    items = contents(view)
    if app == BROWSER:
        for target, op, reason in (
            ("WB private", "set", "field permissions"),
            ("Send", "click", "sensitive action"),
        ):
            kwargs = dict(text="never written") if op == "set" else {}
            reply = call(
                "plan",
                negative=True,
                session=session,
                window_ref=window,
                op=op,
                target=target,
                **kwargs,
            )
            require(reason in reply["error"], "unexpected refusal")
            row["denied"].append("private-write" if op == "set" else "send")
        require(
            any(i.get("text") == "WB-start" for i in items),
            "expected synthetic browser form",
        )
    if app in OFFICE:
        require(
            any(c.get("name") == "View" and c.get("selected") is False for c in items),
            "expected unselected tab",
        )

    available = proposals(app)
    while available:
        options = {
            name: spec
            for name, (label, spec) in available.items()
            if any(
                c["name"] == label and c["enabled"] and spec["op"] in c["actions"] for c in items
            )
        }
        require(options, "no eligible operation")
        response = decide(
            dict(
                ready=row["ready"],
                program=probe["program"],
                controls=items,
                options=options,
                negative=row["denied"],
                viewer=row.get("viewer_banner"),
            ),
            list(options),
        )
        label, spec = available.pop(response)
        candidates = [
            c
            for c in view["controls"]
            if c["name"] == label and c["enabled"] and spec["op"] in c["actions"]
        ]
        require(len(candidates) == 1, "ambiguous target")
        action = dict(
            session=session,
            window_ref=window,
            ref=candidates[0]["ref"],
            timeout_ms=15000,
            **spec,
        )
        planned = call("plan", **action)
        plan = planned["plan"]
        require(
            planned["ticket"]
            and not planned["submitted"]
            and plan["control"]["name"] == label
            and plan["action"] == spec["op"]
            and plan["window_ref"] == window,
            "unexpected plan",
        )
        info = dict(
            choice=response,
            target=label,
            op=plan["action"],
            route=plan["route"],
            provider=plan["provider"],
            approval=planned.get("approval", {}).get("state"),
            submitted=planned["submitted"],
            expect=spec["expect"],
        )
        provider = {
            "click": "LegacyIAccessible.DoDefaultAction",
            "select": "LegacyIAccessible.Select",
            "set": "LegacyIAccessible.SetValue",
        }[spec["op"]]
        require(
            info["route"] == ("weixin-button" if app == WX else "uia")
            and info["provider"] == (WEIXIN_PROVIDER if app == WX else provider),
            "wrong dispatch route",
        )
        if response == "review":
            require(
                info["approval"] == "pending" and call("status")["approval"] == planned["approval"],
                "owner confirmation not pending",
            )
            require(decide(info, ["cancel"]) == "cancel", "no self-approval")
            require(call("cancel", ticket=planned["ticket"])["cancelled"], "cancel failed")
            require("approval" not in call("status"), "pending request after cancellation")
            row["cancelled"] = True
        else:
            require(
                "approval" not in planned and decide(info, ["execute", "cancel"]) == "execute",
                "plan not authorized for this test",
            )
            output = call("execute", ticket=planned["ticket"])
            proof = output.get("verification", {})
            submitted = output["result"]
            require(
                output["submitted"]
                and output["outcome"] == "verified"
                and output["verified"]
                and proof.get("passed")
                and submitted["window_ref"] == window
                and submitted["provider"] == info["provider"],
                "no new same-window result",
            )
            row["actions"].append(
                dict(
                    **{k: v for k, v in info.items() if k != "submitted"},
                    proof=proof,
                    page=submitted.get("page"),
                    call=len(row["events"]) - 1,
                )
            )
        view = observe()
        items = contents(view)
        if response in ("apply", "view"):
            # Verify the skip path independently. A second plan may never
            # produce a ticket, even if the control still accepts actions.
            item = next(c for c in view["controls"] if c["name"] == label)
            action.update(ref=item["ref"])
            skipped = call("plan", **action)
            require(
                skipped["outcome"] == "already_satisfied"
                and not skipped.get("ticket")
                and not skipped["submitted"],
                "duplicate action offered",
            )
            row["skipped"] = True
    if app == BROWSER:
        require(
            [i.get("text") for i in items if i["name"] == "WB receipt"] == [CONFIRMED],
            "wrong receipt or repeated click",
        )
        # A final client-mode goal can see just the receipt, no other fields.
        task = call(
            "goal",
            mode="client",
            goal="Read back only the confirmed receipt",
            scope=[dict(session=session, read=True, read_fields=[RECEIPT])],
            checks=[dict(app=app, source="field", **RECEIPT, equals=CONFIRMED)],
        )["task"]
        require(task["state"] == "waiting", "no client goal")
        visible = task["context"]["observations"][app]["items"]
        require(
            len(visible) == 1
            and visible[0]["name"] == "WB receipt"
            and visible[0]["text"] == CONFIRMED,
            "model projection too broad",
        )
        choice = decide(
            {"scoped_readback": [dict(name=v["name"], text=v["text"]) for v in visible]},
            ["finish"],
        )
        done = call(
            "advance",
            turn=task["turn"],
            decision=dict(
                op=choice,
                plan=["Verify the single receipt"],
                summary="Verified the synthetic result",
            ),
        )["task"]
        require(
            done["state"] == "complete"
            and done["verification"]["results"][0]["passed"]
            and not done["actions"],
            "client check failed",
        )
        row["receipt_only"] = True
    if app == DEMO:
        require(any(i["name"] == "等待查询" for i in items), "cancelled query ran")
    if app == WX:
        require(
            [i["page"] for i in row["actions"]] == ["proxy", "login"]
            and [i["name"] for i in items] == [SETTINGS],
            "did not return to login",
        )
    if app in OFFICE:
        require(
            any(i["name"] == "View" and i.get("selected") for i in items),
            "wrong office tab",
        )
    require(
        not call("close", session=session)["application_closed"],
        "closed user's application",
    )
    require(not call("status")["interactive"]["sessions"], "session left open")
    row["clean_close"] = True
    row["stage"] = "monitor"


def run_one(app, review, row):
    row["stage"] = "start"
    review.publish("starting", app=app)
    with subprocess.Popen(
        [str(ROOT / "windows/bin/WinBackLab.exe"), app],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        text=True,
        encoding="utf-8",
    ) as host:
        for line in host.stdout:
            if line.startswith("VERSION "):
                row["version"] = line.strip().split(" ", 1)[1]
            if line.startswith("READY "):
                break
            if line.startswith("SETUP "):
                raise RuntimeError("test desktop did not start")
        else:
            raise RuntimeError("test host unavailable")
        _, slot, pid = line.split()
        try:
            row["stage"] = "fixture"
            baseline(app, slot, int(pid), row)
            with connect(app, slot, row) as client:
                perform(client, host, app, int(pid), review, row)
        finally:
            host.stdin.write("stop\n")
            host.stdin.flush()
            fg = json.loads(host.stdout.readline())
            row["foreground"] = fg
            marker = fg.pop("office_marker", None)
            if app in OFFICE:
                row["native_marker"] = marker
            if app == WX and fg.get("clean"):
                try:
                    if row.get("clean_close"):
                        # Deliberate user takeover after monitoring is finished,
                        # separate from the foreground overlap measurement.
                        weixin_user_control(host, slot, int(pid), row)
                finally:
                    if host.poll() is None:
                        host.stdin.write("done\n")
                        host.stdin.flush()
        require(host.wait(12) == 0, "desktop host failed")
    check_foreground(fg, True)
    require(
        fg["task_clicks"] > 0
        and fg["wrong_clicks"] == 0
        and fg["click_attempts"] == fg["click_down"] == fg["click_up"],
        "foreground click mismatch",
    )
    if app in OFFICE:
        require(marker == "verified", "Office document marker unavailable")
    for event in row["events"]:
        if event["tool"] == "execute":
            require(
                all(a > b for a, b in zip(event["after"][:2], event["before"][:2], strict=True)),
                "no simultaneous typing or focus sampling",
            )
    row.update(stage="complete", outcome="verified")


def main():
    require(
        os.name == "nt"
        and os.environ.get("WB_LAB") == "github-hosted"
        and os.environ.get("GITHUB_ACTIONS") == "true"
        and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        and all(os.environ.get(k) == "true" for k in ("WB_MOUSE", "WB_SWITCH", "WB_AGENT")),
        "interactive GitHub-hosted Windows agent job only",
    )
    apps = os.environ["WB_CASES"].split(",")
    validate_cases(apps, os.getenv("WB_VIEWER") == "true")
    root = Path(os.environ["RUNNER_TEMP"]) / "wb-programs"
    root.mkdir(exist_ok=True)
    shutil.copyfile(Path(__file__).with_name("agent.html"), root / "winback.html")
    review = Review()
    print("LAB-AgentSource", source(), flush=True)
    rejected = []
    try:
        empty = Windows()
        check = json.loads(subprocess.check_output([str(empty.exe), "ready"], encoding="utf-8-sig"))
        require(
            check.get("state") == "panel_closed"
            and check["strictBackground"]
            and check["foreground_fallback"] is False,
            "unexpected previous panel",
        )
        for app in apps:
            row = dict(app=app, outcome="incomplete", empty_panel=check["state"])
            try:
                if app in OFFICE:
                    file = root / ("winback." + FIXTURES[app])
                    original = hashlib.sha256(file.read_bytes()).digest()
                run_one(app, review, row)
                if app in OFFICE:
                    row["unchanged"] = original == hashlib.sha256(file.read_bytes()).digest()
                    require(row["unchanged"], "Office source changed")
            except Exception as exc:
                row["outcome"] = "failed"
                rejected.append(app)
                row["error"] = type(exc).__name__
                trace = exc.__traceback__
                while trace.tb_next:
                    trace = trace.tb_next
                row["where"] = (
                    Path(trace.tb_frame.f_code.co_filename).name + ":" + str(trace.tb_lineno)
                )
                if (
                    type(exc) in (ValueError, RuntimeError)
                    and exc.args
                    and isinstance(exc.args[0], str)
                ):
                    # The lab only exposes its fixed assertion messages. Never
                    # serialize unsanitized adapter exceptions or console data.
                    import re

                    if re.fullmatch("[A-Za-z0-9 ,.-]{1,80}", exc.args[0]):
                        row["assertion"] = exc.args[0]
            print("LAB-Agent", json.dumps(row, sort_keys=True), flush=True)
            review.publish(
                "result",
                app=app,
                outcome=row["outcome"],
                stage=row["stage"],
                where=row.get("where"),
                error=row.get("assertion"),
                category=row.get("category"),
            )
            if rejected and (
                not row.get("foreground", {}).get("clean")
                or row.get("stage") in ("registration", "codex", "review", "call-execute")
            ):
                break
        require(not rejected, "incomplete Windows release tests")
    except Exception:
        review.publish("failure", rejected=rejected)
        raise
    review.publish("success", verified=apps)


if __name__ == "__main__":
    main()
