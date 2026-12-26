"""Portable negative controls for the 0.6 MCP boundary. No real user desktop."""

import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_planner import Worker, control

import winback_confirm
from bridge.access import load_policy
from bridge.approvals import critical
from bridge.native import Linux, Refused
from bridge.service import Service

ORDER = {"role": "text", "name": "Order"}
PHONE = {"role": "text", "name": "Phone"}
FORM = dict(read_fields=[ORDER], edit_fields=[ORDER], targets=["Lookup"])
SECRET = "555-0199"
A = "a" * 32
B = "b" * 32
C = "c" * 32
D = "d" * 32


class Form(Worker):
    def __init__(self):
        super().__init__(0)
        self.state["title"] = self.state["windows"][0]["title"] = SECRET
        self.state["active_ref"] = A
        self.state["controls"] = [
            control(**ORDER, actions=["read", "set"], multiline=True, ref=B),
            control(**PHONE, actions=["read", "set"], ref=C),
            control("button", "Lookup", actions=["click"], ref=D),
            control("label", SECRET, ref="e" * 32),
            control("button", "Send", actions=["click"], ref="f" * 32),
        ]
        self.values = {B: "WB-001", C: SECRET}
        self.reads = []
        self.on_submit = lambda: None
        self.delay = 0

    def call(self, req):
        command = req["command"]
        if command == "observe" and self.delay and self.sent:
            self.delay -= 1
            if self.delay == 0:
                self.result()
        data = super().call(req)
        if command == "plan":
            row = next(
                r
                for r in self.state["controls"]
                if r["ref"] == req["job"].get("ref") or r["name"] == req["job"].get("target")
            )
            data.update(control=row, action=self.job["op"])
        if command == "read":
            self.reads.append(req["ref"])
            data.update(window_ref=self.state["window_ref"], text=self.values[req["ref"]])
            data.update(title=SECRET, debug=SECRET, _png="private-pixels-" + SECRET)
        if command == "execute":
            if self.job["op"] == "set":
                self.values[self.job["ref"]] = self.job["text"]
            self.on_submit()
        return copy.deepcopy(data)

    def result(self):
        self.state["controls"].append(control("label", "Done", ref="8" * 32))


class Safety(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.gui = Form()
        factory = patch("bridge.live_worker.Worker", return_value=self.gui)
        self.addCleanup(factory.stop)
        factory.start()
        self.backend = Linux(
            self.root,
            grants={"form": Path("/bin/true")},
            visual=["form"],
            exports=["form"],
            shortcuts=["form"],
            agents=["form"],
        )
        self.addCleanup(self.backend.live.close)
        self.connect()

    def connect(self, **kw):
        if hasattr(self, "broker"):
            self.broker.discard()
            self.backend.live.instances.clear()
        self.broker = Service(self.backend, **kw)
        self.addCleanup(self.broker.discard)
        self.call = self.broker.call
        self.opened = self.call("winback_open", {"app": "form"})["observation"]
        self.sid = self.opened["session"]

    def plan(self, **job):
        return self.call("winback_plan", dict(session=self.sid, window_ref=A, **job))

    def click(self, **more):
        return self.plan(
            op="click",
            ref=D,
            expect=dict(source="control", name="Done", present=True),
            timeout_ms=more.pop("timeout_ms", 200),
            **more,
        )

    def execute(self, plan):
        return self.call("winback_execute", dict(ticket=plan["ticket"]))

    def advance(self, state, op, **params):
        return self.call(
            "winback_advance", dict(turn=state["turn"], decision=dict(op=op, **params))
        )["task"]

    def test_status_does_not_observe_or_launch(self):
        with (
            patch.object(self.backend.live, "observe", side_effect=AssertionError),
            patch.object(self.backend.live, "open", side_effect=AssertionError),
        ):
            report = self.call("winback_status", dict(target="form"))
        self.assertNotIn(SECRET, str(report))
        self.assertIn(report["readiness"]["state"], ("inspect_session", "missing_dependencies"))
        with self.assertRaises(Refused):
            self.call("winback_status", dict(target="other"))

    def test_already_satisfied_skips_plan(self):
        self.gui.result()
        result = self.click()
        self.assertEqual(result["outcome"], "already_satisfied")
        self.assertFalse(result["submitted"])
        self.assertNotIn("ticket", result)
        self.assertIsNone(self.broker.pending)
        self.assertEqual(self.gui.sent, 0)

    def test_delayed_effect_exactly_once(self):
        self.gui.delay = 2
        plan = self.click(timeout_ms=1000)
        response = self.execute(plan)
        self.assertEqual(response["outcome"], "verified")
        self.assertTrue(response["verification"]["passed"])
        self.assertFalse(response["result"]["verified"])
        with self.assertRaises(Refused):
            self.execute(plan)
        self.assertEqual(self.gui.sent, 1)

    def test_lost_window_and_non_effect_never_replay(self):
        for changes in ("noop", "switch", "lost", "ambiguous", "wrong", "partial"):
            with self.subTest(changes):
                self.gui.state["window_ref"] = A
                self.gui.state["controls"] = self.gui.state["controls"][:5]
                self.gui.state.pop("next_offset", None)
                self.gui.failure = None
                previous = self.gui.sent

                def mutate():
                    if changes == "switch":
                        self.gui.state["window_ref"] = C
                        self.gui.result()
                    elif changes == "ambiguous":
                        self.gui.result()
                        self.gui.result()
                    elif changes == "wrong":
                        self.gui.state["controls"].append(
                            control("label", "Not Done", ref="1" * 32)
                        )
                    elif changes == "partial":
                        self.gui.result()
                        self.gui.state["next_offset"] = 80

                self.gui.on_submit = mutate
                p = self.click(timeout_ms=100)
                if changes == "lost":
                    self.gui.failure = Refused("transport disconnected", uncertain=True)
                with self.assertRaises(Refused) as caught:
                    self.execute(p)
                self.assertTrue(caught.exception.uncertain)
                with self.assertRaises(Refused):
                    self.execute(p)
                self.assertEqual(self.gui.sent, previous + 1)

    def test_field_expected_and_before_image(self):
        job = dict(
            op="set", ref=B, text="WB-002", expect=dict(source="field", **ORDER, equals="WB-002")
        )
        p = self.plan(**job)
        self.gui.values[B] = "another operator"
        with self.assertRaises(Refused) as err:
            self.execute(p)
        self.assertFalse(err.exception.uncertain)
        self.assertEqual(self.gui.sent, 0)
        self.assertTrue(self.execute(self.plan(**job))["verified"])
        self.assertEqual(set(self.gui.reads), {B})
        self.assertEqual(self.plan(**job)["outcome"], "already_satisfied")

    def test_expect_invalid_predicates(self):
        for e in (
            dict(source="field", field="c2", equals="x"),
            dict(source="control", name="X", equals="X"),
            dict(source="ocr", equals="X"),
            dict(source="window", equals="X", contains="Y"),
            dict(source="document", equals="x", arbitrary=True),
        ):
            with self.assertRaises(Refused):
                self.plan(op="click", ref=D, expect=e)
        with self.assertRaises(Refused):
            self.plan(op="click", ref=D, timeout_ms=100)
        self.assertEqual(self.gui.sent, 0)

    def test_only_explicit_fields_reach_observe_plan_result_or_model(self):
        self.connect(policies={"form": FORM})
        windows = self.call("winback_windows", dict(session=self.sid))
        observed = self.call("winback_observe", dict(session=self.sid))
        self.assertEqual([c["name"] for c in self.opened["controls"]], ["Order", "Lookup"])
        value = self.call("winback_observe", dict(session=self.sid, ref=B))
        self.assertEqual(value["observation"]["text"], "WB-001")
        plan = self.plan(
            op="set", ref=B, text="WB-003", expect=dict(source="document", equals="WB-003")
        )
        result = self.execute(plan)
        args = dict(
            mode="client", goal="Read only the order", scope=[dict(session=self.sid, read=True)]
        )
        state = self.call("winback_goal", args)["task"]
        finish = self.advance(state, "finish", summary="read", plan=["Read the order"])
        self.assertEqual(finish["state"], "complete")
        for item in (self.opened, windows, observed, value, plan, result, state, finish):
            self.assertNotIn(SECRET, str(item))
            self.assertNotIn("Phone", str(item))
        self.assertEqual(set(self.gui.reads), {B})

    def test_leaks_and_policy_bypasses_refused(self):
        self.connect(policies={"form": FORM})
        for kwargs in [dict(visual=True), dict(ref=C), dict(offset=80)]:
            with self.assertRaises(Refused):
                self.call("winback_observe", dict(session=self.sid, **kwargs))
        for job in (
            dict(op="set", ref=C, text="x"),
            dict(op="click", target="Send"),
            dict(op="click", ref="f" * 32),
            dict(op="command", command="find"),
            dict(op="click", ref=D, expect=dict(source="field", name="Phone", equals="3")),
            dict(op="collect", filename="x.txt", sha256="1" * 64),
        ):
            with self.assertRaises(Refused):
                self.plan(**job)
        with self.assertRaises(Refused):
            self.call("winback_plan", dict(op="write", text="x"))
        with self.assertRaises(Refused):
            self.call("winback_probe", dict(app="mousepad"))
        for extension in ({"visual": True}, {"export": "x.md"}, {"commands": ["find"]}):
            with self.assertRaises(Refused):
                self.call(
                    "winback_goal",
                    dict(
                        mode="client",
                        goal="g",
                        scope=[dict(session=self.sid, read=True, **extension)],
                    ),
                )
        self.assertNotIn(C, self.gui.reads)
        self.assertEqual(self.gui.sent, 0)

    def test_per_goal_narrowing_and_write_only(self):
        entry = dict(
            session=self.sid, read=True, edit=True, read_fields=[ORDER], edit_fields=[PHONE]
        )
        task = self.call("winback_goal", dict(mode="client", goal="g", scope=[entry]))["task"]
        rows = task["context"]["observations"]["form"]["items"]
        self.assertEqual(len(rows), 2)
        self.assertNotIn("text", rows[1])
        self.assertFalse(rows[0].get("field"))
        self.assertNotIn(SECRET, str(task))
        self.assertEqual(self.gui.reads, [B])
        self.call("winback_stop", {})
        self.connect(policies={"form": FORM})
        entry["session"] = self.sid
        entry["read_fields"] = [PHONE]
        task = self.call("winback_goal", dict(mode="client", goal="g", scope=[entry]))["task"]
        self.assertEqual(task["context"]["observations"]["form"]["items"], [])
        self.assertNotIn(C, self.gui.reads)

    def test_session_and_policy_drift(self):
        self.connect(policies={"form": FORM})
        p = self.plan(op="set", ref=B, text="x")
        self.gui.state["controls"][0]["name"] = "Other"
        with self.assertRaises(Refused):
            self.execute(p)
        self.gui.state["controls"][0]["name"] = "Order"
        self.gui.state["controls"][1]["name"] = "Order"
        with self.assertRaises(Refused):
            self.call("winback_observe", dict(session=self.sid))
        self.assertEqual(self.gui.sent, 0)

    def test_policy_parser_rejects_loose_or_duplicate_rules(self):
        path = self.root / "policy.json"
        for value in (
            "{}",
            '{"form":{"read_fields":[{"role":"text"}]}}',
            '{"form":{},"form":{}}',
            '{"form":{"enabled":false}}',
            '{"form":{"edit_fields":[{}]}}',
        ):
            path.write_text(value)
            with self.assertRaises(ValueError):
                load_policy(path, self.backend)
        path.write_text(json.dumps({"form": FORM}))
        self.assertEqual(load_policy(path, self.backend), {"form": FORM})

    def test_sensitive_detection_and_no_self_approval(self):
        for label in (
            "Send",
            "删 除",
            "UploadFile",
            "SENDButton",
            "submit42",
            "btnDelete",
            "Send\u200bMessage",
            "立即付款",
            "Submit",
            "send_message",
            "Confirm transfer",
            "ＵＰＬＯＡＤ",
            "覆盖原件",
        ):
            self.assertTrue(critical(dict(op="click"), dict(control=dict(name=label))), label)
        for kwargs in (dict(ref="f" * 32), dict(target="Send"), dict(target="Send", approved=True)):
            with self.assertRaises(Refused):
                self.plan(op="click", **kwargs)
        self.assertIsNone(self.broker.pending)
        self.assertEqual(self.gui.sent, 0)

    def request(self):
        return self.plan(op="click", ref="f" * 32)

    def review(self, plan, approve):
        rid = plan["approval"]["id"]
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout.isatty", return_value=True),
            patch("builtins.input", return_value=rid[-6:] if approve else "no"),
            patch("builtins.print"),
        ):
            winback_confirm.review(self.root, rid)

    def test_restricted_confirmation_does_not_read_or_ignore_hidden_recipients(self):
        rules = {"form": {**FORM, "targets": ["Send"]}}
        self.connect(approval_dir=self.root, policies=rules)
        with self.assertRaisesRegex(Refused, "field limits"):
            self.request()
        self.assertNotIn(C, self.gui.reads)
        self.assertFalse(list(self.root.glob("*.request")))
        self.gui.state["controls"].pop(1)
        p = self.request()
        self.assertNotIn(SECRET, str(p))
        self.review(p, True)
        self.gui.state["title"] = "another conversation"
        with self.assertRaisesRegex(Refused, "content changed"):
            self.execute(p)
        self.assertFalse(self.gui.sent)
        self.assertNotIn(C, self.gui.reads)

    def test_local_confirmation_binding_and_consumption(self):
        self.connect(approval_dir=self.root)
        p = self.request()
        self.assertEqual(p["approval"]["state"], "pending")
        self.assertNotIn(SECRET, next(self.root.glob("*.request")).read_text())
        with self.assertRaises(Refused):
            self.execute(p)
        p = self.request()
        self.review(p, False)
        self.assertEqual(self.call("winback_status", {})["approval"]["state"], "denied")
        with self.assertRaises(Refused):
            self.execute(p)
        p = self.request()
        self.review(p, True)
        self.gui.values[B] = "different recipient"
        with self.assertRaises(Refused):
            self.execute(p)
        self.assertEqual(self.gui.sent, 0)
        p = self.request()
        self.review(p, True)
        self.assertTrue(self.execute(p)["submitted"])
        with self.assertRaises(Refused):
            self.execute(p)
        self.assertEqual(self.gui.sent, 1)
        self.assertFalse(list(self.root.glob("*.request")))
        self.assertFalse(list(self.root.glob("*.decision")))

    def test_sensitivity_never_auto_confirms_in_goal(self):
        self.connect(approval_dir=self.root)
        scope = [dict(session=self.sid, targets=["Send"])]
        s = self.call("winback_goal", dict(mode="client", scope=scope, goal="review"))["task"]
        outcome = self.advance(s, "press", plan=["Check"], target="Send", app="form")
        self.assertEqual(outcome["state"], "stopped")
        self.assertFalse(outcome["maybe_submitted"])
        self.assertEqual(self.gui.sent, 0)
        self.assertIsNone(self.broker.pending)

    def test_cancel_expire_and_substitution(self):
        self.connect(approval_dir=self.root, confirm_all=True)
        plan = self.plan(op="click", ref=D)
        self.review(plan, True)
        self.call("winback_cancel", dict(ticket=plan["ticket"]))
        plan = self.plan(op="click", ref=D)
        self.broker.clock = lambda: time.monotonic() + 70
        with self.assertRaises(Refused):
            self.execute(plan)
        self.assertFalse(list(self.root.glob("*.request")))
        self.assertFalse(list(self.root.glob("*.decision")))
        self.assertEqual(self.gui.sent, 0)
