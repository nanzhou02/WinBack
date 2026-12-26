"""Windows broker integration with a stateful native contract double.

The offline native suite tests the C# command implementation separately.
"""

import argparse
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from jsonschema import Draft202012Validator

from bridge.native import WEIXIN_PROVIDER, Refused, Windows
from bridge.service import Service
from bridge.windows_live import slots, targets
from winback_mcp import windows_backend


def token(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:32]


def ui(key, name, kind="Button", actions=("invoke",), **kw):
    return dict(
        key=str(key) * 20,
        id=name,
        name=name,
        type=kind,
        enabled=True,
        offscreen=False,
        actions=list(actions),
        **kw,
    )


class Native:
    def __init__(self):
        self.values = {("main", 0): "17", ("docs", 0): "draft\n"}
        self.sent = []
        self.count = 1
        self.popup = False
        self.message = "Query ready"
        self.epoch = "initial"
        self.foreground = False
        self.title = "Stock"
        self.reject_write = False
        self.native_edit = False
        self.force_route = None
        self.calls = []

    def __call__(self, flag, slot, scope, selected, pin, op, *args):
        self.calls.append((slot, op))
        assert flag == "--slot" and slot in ("docs", "main") and scope == "scope"
        docs = slot == "docs"
        windows = [
            dict(
                key=token((slot, i)),
                title=((self.title if docs else "Input") if not i else "New"),
                hwnd=100 + i,
                parent=None,
                modal=False,
                dialog=False,
            )
            for i in range(self.count if docs else 1)
        ]
        if selected == "root":
            selected = windows[0]["key"]
        index = next(i for i, w in enumerate(windows) if w["key"] == selected)
        current = selected
        if self.popup and docs:
            current = token("popup")
            windows.append(
                dict(
                    key=current,
                    title="Information",
                    parent=selected,
                    hwnd=990,
                    modal=True,
                    dialog=True,
                )
            )
            controls = [ui("5", self.message, "Text", ()), ui("6", "OK")]
        else:
            controls = (
                [
                    ui(
                        "1",
                        "Report",
                        "Document",
                        ("read", "set"),
                        multiline=True,
                        nativeEdit=self.native_edit,
                    ),
                    ui("2", "Details"),
                    ui("3", "New window"),
                ]
                if docs
                else [ui("1", "Amount", "Edit", ("read",), multiline=False)]
            )
        stamp = token((self.epoch, slot, selected, windows))
        if op != "windows" and stamp != pin:
            raise Refused("wrong pin")
        result = None
        if op == "scan":
            result = dict(controls=controls)
        if op == "read":
            assert args == ("1" * 20,)
            result = dict(text=self.values[(slot, index)])
        if op in ("run", "auto"):
            assert docs and not self.foreground
            act, target = args[:2]
            (hit,) = [c for c in controls if "@" + c["key"] == target]
            route = self.force_route or (
                "win32-edit" if hit.get("nativeEdit") and act == "set" else "uia"
            )
            provider = (
                "EM_REPLACESEL"
                if route == "win32-edit"
                else "LegacyIAccessible.SetValue"
                if act == "set"
                else "LegacyIAccessible.DoDefaultAction"
            )
            if op == "auto":
                result = dict(
                    operation=act,
                    target=target,
                    ticket="native-only",
                    session="main",
                    route=route,
                    provider=provider,
                    control=hit,
                )
            else:
                assert args[2] == "native-only"
                self.sent.append((act, hit["name"]))
                if act == "set":
                    if not self.reject_write:
                        self.values[(slot, index)] = args[3]
                        self.title = "Stock *"
                if hit["name"] == "Details":
                    self.popup = True
                if hit["name"] == "OK":
                    self.popup = False
                if hit["name"] == "New window":
                    self.count += 1
                    self.values[slot, self.count - 1] = ""
                result = dict(submitted=True, session="main", route=route, provider=provider)
        return dict(
            strictBackground=True,
            session="main",
            version=1,
            pid=81 if docs else 80,
            program="Mock",
            windows=windows,
            current=current,
            selected=selected,
            grant=token((self.epoch, slot)),
            pin=stamp,
            foreground=dict(allowed=not self.foreground),
            canAct=docs,
            canSee=False,
            canClick=False,
            followWindows=docs,
            followDialogs=docs,
            followTitle=docs,
            result=result,
        )


class WeixinNative(Native):
    """Simulate a window with two views and selectable provider failure modes."""

    def __init__(self, mode="ok"):
        super().__init__()
        self.page = "login"
        self.mode = mode

    def __call__(self, flag, slot, scope, selected, pin, op, *args):
        info = super().__call__(flag, slot, scope, selected, "-", "windows")
        info["program"] = "WrongApp" if self.mode == "program" else "Weixin"
        if op != "windows":
            assert info["pin"] == pin
        raw = (
            ui("1", "Network proxy settings", weixinPage="login")
            if self.page == "login"
            else ui("2", "Back", weixinPage="proxy")
        )
        if op == "scan":
            rows = [raw, ui("3", "Close", actions=())]
            if self.page == "proxy" and self.mode == "duplicate":
                rows.append(ui("4", "Back", weixinPage="proxy"))
            info["result"] = dict(controls=rows)
        elif op == "auto":
            control = raw | (dict(name="Close") if self.mode == "label" else {})
            info["result"] = dict(
                app="Weixin",
                operation=args[0],
                target=args[1],
                control=control,
                route="uia" if self.mode == "fallback" else "weixin-button",
                provider=WEIXIN_PROVIDER,
                session="main",
                ticket="one",
            )
        elif op == "run":
            assert args == ("click", "@" + raw["key"], "one")
            self.sent.append(raw["name"])
            page = "proxy" if self.page == "login" else "login"
            if self.mode != "silent":
                self.page = page
            info["result"] = dict(
                route="weixin-button",
                provider=WEIXIN_PROVIDER,
                session="main",
                submitted=True,
                verified=self.mode != "unverified",
                page=page if self.mode != "wrong" else "login",
            )
        return info


class WeixinBroker(unittest.TestCase):
    def start(self, mode="ok"):
        backend = Windows(grants={"wx": "docs"}, agents={"wx"})
        self.native = backend._native = WeixinNative(mode)
        self.call = Service(backend).call
        self.sid = self.call("winback_open", dict(app="wx"))["observation"]["session"]

    def plan(self):
        return self.call(
            "winback_plan", dict(session=self.sid, op="click", target="Network proxy settings")
        )

    def test_navigation_requires_exact_program_label_and_provider(self):
        for mode in ("program", "label", "fallback"):
            self.start(mode)
            with self.subTest(mode=mode), self.assertRaises(Refused):
                self.plan()
            self.assertFalse(self.native.sent)

    def test_old_page_false_confirmation_or_duplicate_spends_ticket(self):
        for mode in ("unverified", "wrong", "silent", "duplicate"):
            self.start(mode)
            ticket = self.plan()["ticket"]
            with self.subTest(mode=mode), self.assertRaises(Refused) as err:
                self.call("winback_execute", dict(ticket=ticket))
            self.assertTrue(err.exception.uncertain)
            with self.assertRaises(Refused):
                self.call("winback_execute", dict(ticket=ticket))
            self.assertEqual(self.native.sent, ["Network proxy settings"])

    def test_only_explicit_agent_targets_without_a_visual_grant(self):
        self.start()
        args = dict(
            mode="client",
            goal="Inspect proxy settings",
            scope=[dict(session=self.sid, targets=["Network proxy settings"])],
        )
        task = self.call("winback_goal", args)["task"]
        for name in ("Network proxy settings", "Back"):
            d = dict(op="press", app="wx", target=name)
            if not self.native.sent:
                d["plan"] = ["Open settings"]
            task = self.call("winback_advance", dict(turn=task["turn"], decision=d))["task"]
        self.assertEqual(task["state"], "stopped")
        self.assertEqual(self.native.sent, ["Network proxy settings"])
        self.assertTrue(task["steps"][0]["verified"])
        self.assertEqual(task["steps"][0]["page"], "proxy")


class WindowsTasks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.backend = windows_backend(
            argparse.ArgumentParser(),
            [
                "--output-root",
                str(self.root),
                "--allow-app",
                "input=main",
                "--allow-app",
                "notes=docs",
                "--agent-app",
                "input",
                "--agent-app",
                "notes",
                "--export-app",
                "notes",
                "--shortcut-app",
                "notes",
                "--command-target",
                "notes:new_window=New window",
            ],
        )
        self.native = self.backend._native = Native()
        self.service = Service(self.backend)
        self.call = self.service.call
        self.source = self.call("winback_open", dict(app="input"))["observation"]
        self.notes = self.call("winback_open", dict(app="notes", alongside=True))["observation"]
        self.sid = self.notes["session"]

    def goal(self, **kwargs):
        return (
            dict(
                mode="client",
                goal="Create a report",
                scope=[dict(session=self.sid, edit=True, read=True)],
            )
            | kwargs
        )

    def advance(self, s, op, **kwargs):
        d = dict(op=op, **kwargs)
        if op not in ("finish", "stop"):
            d["app"] = "notes"
        return self.call("winback_advance", dict(turn=s["turn"], decision=d))["task"]

    def test_windows_schemas_and_local_grants(self):
        for _, schema in self.service.specs.values():
            Draft202012Validator.check_schema(schema)
        self.assertEqual(len(self.service.specs), 12)
        self.assertEqual(len(Service(Windows()).specs), 6)
        for args in (["x=a", "y=a"], ["x=slot;"], ["x=/app"], ["../x"]):
            with self.assertRaises(ValueError):
                slots(args)
        for args in (["x:shell=Go"], ["x:find=@bad"], ["x:new_window="]):
            with self.assertRaises(ValueError):
                targets(args)
        for kwargs in (
            dict(visual={"no"}),
            dict(agents={"no"}),
            dict(shortcuts=["x"]),
            dict(limit=7),
            dict(commands={"x": {"find": "Find"}}),
        ):
            with self.assertRaises(ValueError):
                Windows(grants={"x": "main"}, **kwargs)
        self.assertEqual(
            self.call("winback_probe", {"app": "input", "label": "Amount"})["probe"]["match"][0][
                "actions"
            ],
            ["read"],
        )
        for name, params in [
            ("winback_open", dict(app="notes", alongside=True)),
            ("winback_plan", dict(op="set", target="Report", text="x")),
            (
                "winback_plan",
                dict(op="set", session=self.sid, ref=self.source["controls"][0]["ref"], text="x"),
            ),
            ("winback_plan", dict(session=self.sid, op="command", command="replace")),
            ("winback_plan", dict(session=self.sid, op="point", start=[1, 2], frame="1" * 32)),
            ("winback_plan", dict(session=self.sid, op="click", target="Details", text="ignored")),
            ("winback_plan", dict(session=self.sid, op="click", target="Unknown")),
            (
                "winback_plan",
                dict(session=self.source["session"], op="set", target="Amount", text="x"),
            ),
            ("winback_observe", dict(session=self.sid, visual=True)),
            ("winback_observe", dict(session=self.sid, ref=self.source["controls"][0]["ref"])),
        ]:
            with self.subTest(name=name, params=params), self.assertRaises(Refused):
                self.call(name, params)
        self.assertFalse(self.native.sent)
        self.assertFalse(self.call("winback_close", dict(session=self.sid))["application_closed"])

    def test_multi_app_sampling_uses_readonly_source_and_verified_copy(self):
        scope = [
            dict(session=self.source["session"], read=True),
            dict(session=self.sid, read=True, edit=True, export="stock.md"),
        ]
        checks = [
            dict(app="notes", source="export", contains_field=dict(app="input", name="Amount")),
            dict(app="notes", source="export", equals="库存 17 件\n"),
        ]
        turns = []

        def sample(prompt, context):
            self.assertNotIn(self.sid, json.dumps(context))
            self.assertNotIn("native-only", json.dumps(context))
            turns.append(context)
            if len(turns) == 1:
                source = context["observations"]["input"]["items"][0]
                self.assertFalse(source.get("field"))
                d = dict(
                    plan=["Read", "Write"],
                    op="set",
                    app="notes",
                    field="c0",
                    text=f"库存 {source['text']} 件\n",
                )
            elif len(turns) == 2:
                d = dict(op="save", app="notes")
            else:
                d = dict(op="finish", summary="done")
            return json.dumps(d)

        task = self.call(
            "winback_goal", self.goal(mode="sampling", scope=scope, checks=checks), sample
        )["task"]
        self.assertEqual(task["state"], "complete", str(task))
        self.assertEqual(task["actions"], 2)
        self.assertEqual([step["route"] for step in task["steps"]], ["uia", "verified UIA copy"])
        self.assertTrue(
            all(
                s["verified"] and "display" not in s and s["desktop"] == "main"
                for s in task["steps"]
            )
        )
        self.assertEqual(
            Path(task["artifacts"]["notes"]["file"]).read_bytes(), "库存 17 件\n".encode()
        )
        self.assertEqual(self.native.sent, [("set", "Report")])

    def test_new_window_and_logical_switch_no_input(self):
        arg = self.goal(
            scope=[dict(session=self.sid, read=True, switch=True, commands=["new_window"])],
            checks=[dict(app="notes", source="document", equals="")],
        )
        s = self.call("winback_goal", arg)["task"]
        s = self.advance(s, "command", plan=["Open and compare"], command="new_window")
        for i in range(10):
            s = self.advance(s, "switch", destination=f"w{i % 2}")
            self.assertEqual(
                s["context"]["observations"]["notes"]["items"][0]["text"],
                "" if i % 2 else "draft\n",
            )
        s = self.advance(s, "finish", summary="compared")
        self.assertEqual(s["state"], "complete")
        self.assertEqual(self.native.sent, [("click", "New window")])
        self.assertTrue(all(r["route"] == "logical window" for r in s["steps"][1:]))

    def test_windows_demo_distinguishes_field_and_caption(self):
        def labelled(*args):
            row = self.native(*args)
            if args[5] == "scan":
                row["result"]["controls"].append(ui("4", "Amount", "Text", ()))
            return row

        arg = self.goal(
            scope=[dict(session=self.source["session"], read=True)],
            checks=[dict(app="input", source="field", role="text", name="Amount", equals="17")],
        )
        with patch.object(self.backend, "_native", labelled):
            state = self.call("winback_goal", arg)["task"]
            state = self.advance(state, "finish", plan=["Read"], summary="done")
        self.assertEqual((state["state"], state["actions"]), ("complete", 0))

    def test_exact_dialog_policy_and_parent(self):
        for message in ("Query ready", "A different warning"):
            self.native.message = message
            self.native.popup = False
            scope = [
                dict(
                    session=self.sid,
                    targets=["Details"],
                    dialogs=[dict(title="Information", message="Query ready", targets=["OK"])],
                )
            ]
            s = self.call("winback_goal", self.goal(scope=scope))["task"]
            s = self.advance(s, "press", target="Details", plan=["Check details"])
            if message != "Query ready":
                self.assertEqual(s["state"], "stopped")
                self.assertIn("unrecognized", s["summary"])
                continue
            self.assertEqual(s["context"]["observations"]["notes"]["windows"][-1]["parent"], "w0")
            s = self.advance(s, "press", target="OK")
            self.assertEqual(len(s["context"]["observations"]["notes"]["windows"]), 1)
            self.call("winback_stop", {})
        self.assertEqual(self.native.sent.count(("click", "OK")), 1)

    def test_renamed_or_replaced_or_foreground_before_commit(self):
        for attr, val in (("title", "other"), ("foreground", True), ("epoch", "reauthorized")):
            job = dict(session=self.sid, op="set", target="#Report", text="unrelated\n")
            plan = self.call("winback_plan", job)
            self.assertNotIn("native-only", str(plan))
            old = getattr(self.native, attr)
            setattr(self.native, attr, val)
            for _ in range(2):
                with self.assertRaises(Refused):
                    self.call("winback_execute", dict(ticket=plan["ticket"]))
            setattr(self.native, attr, old)
        self.assertFalse(self.native.sent)

    def test_reject_wrong_chain_unbound_modal_and_overlapping_grants(self):
        self.native.count = 2
        self.native.popup = True
        self.native.values["docs", 1] = "peer"
        for invalid in ("cycle", "orphan", "root", "follow", "peer", "handle", "overlap"):

            def broken(*args):
                row = self.native(*args)
                first, second, popup = row["windows"]
                if invalid == "cycle":
                    popup["parent"] = popup["key"]
                elif invalid == "orphan":
                    popup["parent"] = token("missing")
                elif invalid == "root":
                    row["current"] = first["key"]
                elif invalid == "follow":
                    row["followDialogs"] = False
                elif invalid == "peer":
                    popup["parent"] = second["key"]
                elif invalid == "handle":
                    second["hwnd"] = first["hwnd"]
                else:
                    second["hwnd"] = 100
                    first["hwnd"] = 105
                    row["pid"] = self.source["pid"]
                return row

            with self.subTest(invalid=invalid), patch.object(self.backend, "_native", broken):
                if invalid == "overlap":
                    self.backend.live._check(self.sid).pid = self.source["pid"]
                with self.assertRaises(Refused):
                    self.call("winback_windows", dict(session=self.sid))
        self.assertFalse(self.native.sent)

    def test_export_tamper_never_completes_or_repeats(self):
        arg = self.goal(
            scope=[dict(session=self.sid, read=True, export="stock.md")],
            checks=[dict(app="notes", source="export", equals="draft\n")],
        )
        state = self.call("winback_goal", arg)["task"]
        state = self.advance(state, "save", plan=["Check export"])
        path = Path(state["artifacts"]["notes"]["file"])
        path.write_bytes(b"wrong\n")
        done = self.advance(state, "finish", summary="verified")
        self.assertEqual(done["state"], "stopped")
        self.assertIn("export content changed", done["summary"])
        self.assertEqual(done["actions"], 1)
        self.assertFalse(done["retry_automatically"])
        self.assertEqual(path.read_bytes(), b"wrong\n")
        self.assertFalse(self.native.sent)

    def test_unrelated_check_cannot_certify_export(self):
        arg = self.goal(
            scope=[
                dict(session=self.source["session"], read=True),
                dict(session=self.sid, read=True, export="stock.md"),
            ],
            checks=[dict(app="input", source="field", name="Amount", equals="17")],
        )
        s = self.call("winback_goal", arg)["task"]
        s = self.advance(s, "save", plan=["Verify"])
        s = self.advance(s, "finish", summary="all checked")
        self.assertEqual(s["state"], "needs_review")
        self.assertEqual(s["verification"]["unchecked_exports"], ["notes"])
        self.assertNotIn("all checked", s["summary"])

    def test_multiline_edit_uses_its_own_verified_non_pointer_route(self):
        self.native.native_edit = True
        checks = [dict(app="notes", source="document", equals="文档\n第二行")]
        state = self.call("winback_goal", self.goal(checks=checks))["task"]
        state = self.advance(state, "set", field="c0", text="文档\n第二行", plan=["Write"])
        state = self.advance(state, "finish", summary="verified")
        self.assertEqual(state["state"], "complete")
        self.assertEqual(state["steps"][-1]["route"], "win32-edit")
        self.assertTrue(state["steps"][-1]["verified"])
        self.assertEqual(self.native.values["docs", 0], "文档\n第二行")
        self.assertEqual(self.native.sent, [("set", "Report")])

    def test_silent_accessibility_click_is_not_replayed_or_marked_complete(self):
        def silent(*args):
            reply = self.native(*args)
            self.native.popup = False
            return reply

        scope = [dict(session=self.sid, targets=["Details"])]
        with patch.object(self.backend, "_native", silent):
            task = self.call("winback_goal", self.goal(scope=scope))["task"]
            task = self.advance(
                task, "press", target="Details", plan=["Inspect the next view"], timeout_ms=100
            )
        self.assertEqual(task["state"], "stopped")
        self.assertTrue(task["maybe_submitted"])
        self.assertFalse(task["retry_automatically"])
        self.assertFalse(task["steps"][0]["observed_change"])
        self.assertEqual(self.native.sent, [("click", "Details")])

    def test_changed_dispatch_provider_spends_the_ticket(self):
        def mismatch(*args):
            reply = self.native(*args)
            if args[5] == "run":
                reply["result"]["provider"] = "UIAutomation"
            return reply

        plan = self.call(
            "winback_plan", dict(session=self.sid, op="set", target="Report", text="x")
        )
        with patch.object(self.backend, "_native", mismatch):
            for first in (True, False):
                with self.assertRaises(Refused) as caught:
                    self.call("winback_execute", dict(ticket=plan["ticket"]))
                self.assertEqual(caught.exception.uncertain, first)
        self.assertEqual(self.native.sent, [("set", "Report")])

    def test_edit_route_cannot_be_substituted_for_uia_or_used_for_clicks(self):
        for native, route, intent in (
            (False, "win32-edit", dict(op="set", target="Report", text="x")),
            (True, "uia", dict(op="set", target="Report", text="x")),
            (True, "win32-edit", dict(op="click", target="Details")),
        ):
            self.native.native_edit = native
            self.native.force_route = route
            with self.subTest(intent=intent), self.assertRaises(Refused):
                self.call("winback_plan", dict(session=self.sid, **intent))
        self.assertFalse(self.native.sent)

    def test_incorrect_native_readback_is_uncertain(self):
        self.native.reject_write = True
        p = self.call(
            "winback_plan", dict(session=self.sid, op="set", target="Report", text="unsafe\n")
        )
        with (
            patch("bridge.windows_live.time.monotonic", side_effect=[1, 7]),
            self.assertRaises(Refused) as caught,
        ):
            self.call("winback_execute", dict(ticket=p["ticket"]))
        self.assertTrue(caught.exception.uncertain)
        self.assertEqual(self.native.sent, [("set", "Report")])

    def test_export_does_not_overwrite_and_checks_content(self):
        digest = hashlib.sha256(b"draft\n").hexdigest()
        args = dict(session=self.sid, op="collect", filename="report.txt", sha256=digest)
        for name in ("aux.txt", "NUL.csv", "COM1.md", "../x.txt", "x.exe"):
            with self.assertRaises(Refused):
                self.call("winback_plan", args | dict(filename=name))
        with self.assertRaises(Refused):
            self.call("winback_plan", args | dict(sha256="0" * 64))
        p = self.call("winback_plan", args)
        r = self.call("winback_execute", dict(ticket=p["ticket"]))["result"]
        path = Path(r["file"])
        self.assertEqual(path.read_bytes(), b"draft\n")
        with self.assertRaises(Refused):
            self.call("winback_plan", args)
        p = self.call("winback_plan", args | dict(filename="other.txt"))
        self.native.values["docs", 0] = "different"
        with self.assertRaises(Refused):
            self.call("winback_execute", dict(ticket=p["ticket"]))
        self.assertFalse((path.parent / "other.txt").exists())

    def test_scope_transmits_text_on_stdin(self):
        backend = Windows()
        backend.exe = Path(sys.executable)
        with patch(
            "bridge.native.subprocess.run", return_value=Mock(stdout=b'{"ok":true}', returncode=0)
        ) as call:
            backend._native(
                "--slot", "docs", "scope", "root", "pin", "run", "set", "@ui", "ticket", "库存\n"
            )
        self.assertNotIn("库存", str(call.call_args.args))
        self.assertEqual(call.call_args.kwargs["input"], "库存\n".encode())
