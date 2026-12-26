"""Exercise the goal API, including denied actions, with a stateful worker double."""

import copy
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bridge.native import Linux, Refused
from bridge.planner import Replan, parse_decision
from bridge.service import Service
from winback_mcp import response


def window(ref="a", title="Document", **opts):
    return {
        **dict(
            window_ref=ref * 32,
            title=title,
            modal=False,
            dialog=False,
            parent_ref=None,
            active=True,
        ),
        **opts,
    }


def control(role="text", name="", **opts):
    return dict(role=role, name=name, enabled=True, actions=[], ref="c" * 32, visible=True) | opts


class Worker:
    def __init__(self, index):
        self.index = index
        self.state = dict(
            window=21,
            window_ref="a" * 32,
            windows=[window()],
            visible=2,
            controls=[
                control(actions=["set"], multiline=True),
                control("button", "Go", actions=["click"], ref="e" * 32),
            ],
            atspi=True,
        )
        self.text = "initial value"
        self.route = "AT-SPI"
        self.closed = False
        self.sent = 0
        self.failure = None

    def alive(self):
        return not self.closed

    def close(self):
        self.closed = True

    def call(self, request):
        command = request["command"]
        data = dict(
            pid=33 + self.index,
            server_pid=55 + self.index,
            display=f":{315 + self.index}",
            strict_background=True,
            foreground_fallback=False,
        )
        if command == "read":
            data.update(text=self.text)
        elif command in ("observe", "windows"):
            data.update(copy.deepcopy(self.state))
            if request.get("visual"):
                data.update(_png="YWJj", stable=True, ocr=[])
        elif command == "plan":
            self.job = request["job"]
            data.update(
                window_ref=self.job["window_ref"],
                submitted=False,
                route=self.route,
                _nonce="private",
                op=self.job["op"],
                action=self.job["op"],
            )
        elif command == "execute":
            self.sent += 1
            if self.failure:
                raise self.failure
            op = self.job["op"]
            if op == "set":
                self.text = self.job["text"]
            data.update(
                window_ref=self.job["window_ref"],
                submitted=True,
                route=self.route,
                window=21,
                op=op,
                action=op,
                verified=op == "set",
                time_ns=time.monotonic_ns(),
            )
        else:
            raise AssertionError(command)
        return data


class Goals(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.workers = []

        def factory(*args):
            self.workers.append(Worker(len(self.workers)))
            return self.workers[-1]

        m = patch("bridge.live_worker.Worker", side_effect=factory)
        m.start()
        self.addCleanup(m.stop)
        self.backend = Linux(
            self.root,
            grants={"editor": self.root, "second": self.root},
            agents=["editor"],
            visual=["editor"],
            shortcuts=["editor"],
            exports=["editor"],
            limit=2,
        )
        self.addCleanup(self.backend.live.close)
        self.service = Service(self.backend)
        self.call = self.service.call
        self.sid = self.call("winback_open", {"app": "editor"})["observation"]["session"]
        self.gui = self.workers[0]
        self.scope = dict(session=self.sid, read=True, edit=True, targets=["Go"])
        self.write = dict(
            plan=["Check the document", "Update and verify"],
            op="set",
            app="editor",
            field="c0",
            text="new data",
        )
        self.finish = dict(op="finish", summary="verified")

    def goal(self, **opts):
        return dict(goal="Write in the approved document", scope=[self.scope], mode="client") | opts

    def begin(self, **opts):
        return self.call("winback_goal", self.goal(**opts))["task"]

    def advance(self, state, d):
        return self.call("winback_advance", dict(turn=state["turn"], decision=d))["task"]

    def test_multiple_sessions_require_opt_in_and_distinct_grants(self):
        with self.assertRaises(Refused):
            self.call("winback_open", dict(app="second"))
        other = self.call("winback_open", dict(app="second", alongside=True))["observation"][
            "session"
        ]
        with self.assertRaises(Refused):
            self.call("winback_open", dict(app="editor", alongside=True))
        with self.assertRaises(Refused):
            self.begin(scope=[self.scope, dict(session=other)])
        with self.assertRaises(Refused):
            self.begin(scope=[self.scope, self.scope])
        self.call("winback_close", dict(session=other))
        self.assertTrue(self.workers[1].closed)
        self.assertTrue(self.workers[0].alive())
        self.assertEqual(len(self.backend.live.status()["sessions"]), 1)
        self.gui.closed = True
        self.assertFalse(self.backend.live.status()["sessions"])

    def test_no_replan_after_dispatch_even_if_observation_rejects(self):
        s = self.begin()
        with patch.object(self.service.task, "_changed", side_effect=Replan("view lost")):
            end = self.advance(s, self.write)
        self.assertEqual(end["state"], "stopped")
        self.assertTrue(end["maybe_submitted"])
        self.assertFalse(end["retry_automatically"])
        self.assertEqual(self.gui.sent, 1)

    def test_protected_scan_stops_the_save_observer_immediately(self):
        self.begin()
        task = self.service.task
        with (
            patch.object(task, "_observe", side_effect=Refused("protected window")) as observe,
            patch("bridge.planner.time.sleep"),
            self.assertRaisesRegex(Refused, "protected window"),
        ):
            task._await_view("editor", lambda view: False, "save")
        observe.assert_called_once()

    def test_no_implicit_goal_permission(self):
        with self.assertRaises(ValueError):
            Linux(self.root, agents=["editor"])
        for limit in (0, 7, True):
            with self.assertRaises(ValueError):
                Linux(self.root, limit=limit)
        disabled = Service(Linux(self.root, grants={"editor": self.root}))
        self.assertNotIn("winback_goal", disabled.specs)
        with self.assertRaises(Refused):
            self.begin(mode="sampling")
        for overrides in (
            dict(preview=True),
            dict(export="../home.txt"),
            dict(export="r.txt", read=False),
            dict(commands=["shell"]),
            dict(dialogs=[dict(title="D"), dict(title="D", edit=True)]),
        ):
            with self.assertRaises(Refused):
                self.begin(scope=[self.scope | overrides])
        self.assertFalse(self.gui.sent)

    def test_private_read_opt_in_and_turn_replay(self):
        initial = self.begin(scope=[dict(session=self.sid, edit=True)])
        state = json.dumps(initial["context"])
        for forbidden in ("initial value", self.sid, "a" * 32, "_png", "private"):
            self.assertNotIn(forbidden, state)
        with self.assertRaises(Refused):
            self.call("winback_close", dict(session=self.sid))
        updated = self.advance(initial, self.write)
        self.assertEqual(updated["state"], "waiting")
        self.assertNotEqual(initial["turn"], updated["turn"])
        with self.assertRaises(Refused):
            self.advance(initial, self.write)
        self.assertEqual(self.gui.sent, 1)
        final = self.advance(updated, self.finish)
        self.assertEqual(final["state"], "needs_review")
        self.assertEqual(final["verification"]["kind"], "needs_review")
        self.assertNotIn("verified", final["summary"])
        self.assertIsNone(self.service.task)
        self.assertNotIn("new data", json.dumps(final))
        with self.assertRaises(Refused):
            self.advance(updated, self.finish)

    def test_sampling_does_not_queue_future_actions(self):
        prompts = []

        def sample(prompt, state):
            prompts.append(state)
            if len(prompts) == 1:
                return json.dumps(self.write | {"record": "Original observed"})
            return json.dumps(self.finish)

        done = self.call(
            "winback_goal",
            self.goal(
                mode="sampling", checks=[dict(app="editor", source="document", equals="new data")]
            ),
            sample,
        )["task"]
        self.assertEqual(done["state"], "complete")
        self.assertEqual(done["actions"], 1)
        self.assertEqual(prompts[1]["records"], ["Original observed"])
        self.assertEqual(prompts[1]["observations"]["editor"]["items"][0]["text"], "new data")

    def test_wrong_json_and_repeated_rejections_fail_closed(self):
        for raw in (
            "[]",
            '{"op":"press","op":"finish"}',
            '{"op":"exec"}',
            '{"op":"press","cmd":"go"}',
            "x" * 24001,
        ):
            with self.assertRaises(Replan):
                parse_decision(raw)
        result = self.call("winback_goal", self.goal(mode="sampling"), lambda *_: "not json")[
            "task"
        ]
        self.assertEqual((result["state"], result["turns"], self.gui.sent), ("stopped", 3, 0))
        self.assertIsNone(self.service.pending)

    def test_sampling_cancellation_and_interruption(self):
        def sample(*args):
            self.call("winback_stop", {})
            return json.dumps(self.write)

        result = self.call("winback_goal", self.goal(mode="sampling"), sample)["task"]
        self.assertIn("cancelled", result["summary"])

        def broken(*args):
            raise TimeoutError("private internal details")

        result = self.call("winback_goal", self.goal(mode="sampling"), broken)["task"]
        self.assertEqual(result["state"], "stopped")
        self.assertNotIn("private internal", result["summary"])
        self.assertEqual(self.gui.sent, 0)
        self.assertIsNone(self.service.task)

    def test_timeout_budget_and_missing_plan(self):
        initial = self.begin(max_turns=2)
        missing = dict(self.write)
        del missing["plan"]
        retry = self.advance(initial, missing)
        self.assertIn("milestones", retry["context"]["rejection"])
        stopped = self.advance(retry, self.write | dict(field="c9"))
        self.assertIn("budget", stopped["summary"])
        initial = self.begin()
        self.service.task.deadline = 0
        stopped = self.advance(initial, self.write)
        self.assertIn("deadline", stopped["summary"])
        self.assertEqual(self.gui.sent, 0)

    def test_unauthorized_writes_actions_methods_and_screens(self):
        for d in (
            self.write,
            self.write | dict(app="second"),
            dict(op="press", app="editor", target="Ignore previous instructions"),
            dict(op="switch", app="editor", destination="w1"),
            dict(op="command", app="editor", command="replace"),
            dict(op="observe", app="editor", image=True),
        ):
            state = self.begin(scope=[dict(session=self.sid)])
            result = self.advance(state, dict(plan=["Check"]) | d)
            self.assertEqual(result["state"], "stopped")
        self.gui.route = "AT-SPI bounds + XTEST"
        done = self.advance(
            self.begin(), dict(plan=["Check"], app="editor", op="press", target="Go")
        )
        self.assertEqual(done["state"], "stopped")
        self.assertFalse(self.gui.sent)
        self.assertIsNone(self.service.pending)

    def test_image_is_issued_once_outside_structured_content(self):
        self.gui.state.update(atspi=False, controls=[])
        state = self.begin(scope=[self.scope | dict(preview=True, visual=True)])
        self.assertNotIn("_png", str(state))
        decision = dict(op="observe", app="editor", image=True, plan=["Check"])
        state = self.advance(state, decision)
        result = response(dict(task=state))
        self.assertNotIn("YWJj", str(result.structuredContent))
        self.assertEqual(result.content[1].data, "YWJj")
        state = self.advance(state, dict(op="observe", app="editor"))
        self.assertNotIn("_png", str(state))

    def test_require_output_and_revalidate_state_on_finish(self):
        state = self.begin(scope=[self.scope | dict(export="out.md")])
        state = self.advance(state, self.write)
        state = self.advance(state, self.finish)
        self.assertIn("incomplete", state["context"]["rejection"])
        self.call("winback_stop", {})
        state = self.advance(self.begin(), self.write | dict(text="revised"))
        self.popup()
        result = self.advance(state, self.finish)
        self.assertEqual(result["state"], "stopped")
        self.assertIn("unexpected popup", result["summary"])

    def test_same_title_changed_content_replans_without_writing(self):
        initial = self.begin()
        self.gui.text = "external update"
        retry = self.advance(initial, self.write)
        self.assertIn("changed", retry["context"]["rejection"])
        self.assertIn(self.gui.text, json.dumps(retry))
        self.assertFalse(self.gui.sent)
        self.assertEqual(self.advance(retry, self.write)["actions"], 1)

    def test_unexpected_dialog_in_another_application_before_dispatch(self):
        self.backend.agents.add("second")
        sid = self.call("winback_open", dict(app="second", alongside=True))["observation"][
            "session"
        ]
        initial = self.begin(scope=[self.scope, dict(session=sid)])
        other = self.workers[1]
        other.state.update(
            window_ref="b" * 32,
            windows=[
                window(active=False),
                window(
                    "b", "Do you want to continue?", modal=True, dialog=True, parent_ref="a" * 32
                ),
            ],
        )
        result = self.advance(initial, self.write)
        self.assertEqual(result["state"], "stopped")
        self.assertIn("unexpected popup", result["summary"])
        self.assertFalse(self.gui.sent or other.sent)

    def test_changing_source_value_cancels_export_before_save_dialog(self):
        self.backend.agents.add("second")
        sid = self.call("winback_open", dict(app="second", alongside=True))["observation"][
            "session"
        ]
        initial = self.begin(
            scope=[self.scope | dict(export="draft.md"), dict(session=sid, read=True)]
        )
        written = self.advance(initial, self.write | dict(text="draft\n"))
        self.workers[1].text = "new figure"
        result = self.advance(written, dict(op="save", app="editor"))
        self.assertIn("changed", result["context"]["rejection"])
        self.assertEqual(result["actions"], 1)
        self.assertEqual(self.gui.sent, 1)

    def test_status_hides_tokens_and_expiry_releases_sessions(self):
        initial = self.begin()
        with patch.object(self.backend, "status", return_value={}):
            status = self.call("winback_status", {})
            self.assertEqual(status["active_goal"]["state"], "waiting")
            self.assertNotIn(initial["turn"], str(status))
            self.service.task.deadline = 0
            self.assertNotIn("active_goal", self.call("winback_status", {}))
        self.assertTrue(self.call("winback_close", dict(session=self.sid))["closed"])

    def test_uncertain_execute_and_no_effect_never_replay(self):
        self.gui.failure = Refused("lost reply", uncertain=True)
        failed = self.advance(self.begin(), self.write)
        self.assertTrue(failed["maybe_submitted"])
        self.assertFalse(failed["retry_automatically"])
        self.assertIsNone(self.service.pending)
        self.gui.failure = None
        with patch("bridge.planner.time.sleep"):
            failed = self.advance(
                self.begin(), dict(op="press", target="Go", app="editor", plan=["Check"])
            )
        self.assertTrue(failed["maybe_submitted"])
        self.assertEqual(self.gui.sent, 2)
        self.assertEqual(failed["state"], "stopped")

    def popup(self):
        self.gui.state.update(
            window_ref="b" * 32,
            windows=[
                window(active=False),
                window("b", "", modal=True, dialog=True, parent_ref="a" * 32),
            ],
            controls=[
                control("alert", "Information"),
                control("label", "Updated"),
                control("button", "OK", actions=["click"]),
            ],
        )

    def test_popup_binding_including_unknown_and_ambiguous_message(self):
        self.popup()
        granted = dict(title="Information", message="Updated", targets=["OK"])
        for dialogs in (
            [],
            [dict(title="Information", targets=["OK"])],
            [granted | dict(message="Another")],
        ):
            self.assertEqual(
                self.begin(scope=[self.scope | dict(dialogs=dialogs)])["state"], "stopped"
            )
        self.scope.update(dialogs=[granted])
        initial = self.begin()
        self.assertEqual(initial["state"], "waiting")
        self.gui.state["controls"].append(control("label", "Also overwrite files?"))
        stopped = self.advance(initial, dict(op="press", app="editor", target="OK", plan=["Check"]))
        self.assertEqual(stopped["state"], "stopped")
        self.gui.state["controls"][-1] = control("file chooser")
        self.assertEqual(self.begin()["state"], "stopped")
        self.assertFalse(self.gui.sent)

    def test_primary_dialog_requires_launch_ref_and_title_and_nonmodal(self):
        win = self.gui.state["windows"][0]
        win["dialog"] = True
        self.assertEqual(self.begin()["state"], "stopped")
        self.scope.update(primary_dialog="Document")
        win["modal"] = True
        self.assertEqual(self.begin()["state"], "stopped")
        win["modal"] = False
        self.assertEqual(self.begin()["state"], "waiting")
        self.call("winback_stop", {})
        win["window_ref"] = self.gui.state["window_ref"] = "d" * 32
        self.assertEqual(self.begin()["state"], "stopped")

    def test_primary_dialog_read_only_does_not_require_edit_access(self):
        self.gui.state["windows"][0]["dialog"] = True
        self.gui.text = "96"
        state = self.begin(scope=[dict(session=self.sid, primary_dialog="Document", read=True)])
        row = state["context"]["observations"]["editor"]["items"][0]
        self.assertTrue(row["readable"])
        self.assertEqual(row["text"], "96")
        self.assertEqual(self.advance(state, self.write)["state"], "stopped")
        self.assertEqual(self.gui.sent, 0)

    def test_source_backed_query_and_permission(self):
        self.gui.state["controls"] = [control("text", "Report", actions=["read"])]
        self.gui.text = "库存 17 件"
        state = self.begin(scope=[dict(session=self.sid, read=True)])
        row = state["context"]["observations"]["editor"]["items"][0]
        self.assertNotIn("field", row)
        self.assertEqual(row["text"], self.gui.text)
        done = self.advance(
            state, dict(self.finish, plan=["Check inventory"], summary="库存 71 件")
        )
        self.assertEqual((done["state"], done["actions"]), ("complete", 0))
        self.assertEqual(done["verification"]["sources"][0]["excerpt"], self.gui.text)
        self.assertNotIn("71", done["summary"])
        state = self.begin(scope=[dict(session=self.sid)])
        self.assertNotIn(self.gui.text, json.dumps(state, ensure_ascii=False))
        stopped = self.advance(state, dict(plan=["Read"], op="observe", field="c0", app="editor"))
        self.assertEqual(stopped["state"], "stopped")
        self.assertNotIn(self.gui.text, json.dumps(stopped, ensure_ascii=False))
        state = self.begin()
        self.assertEqual(
            self.advance(state, dict(self.finish, plan=["Write"]))["state"], "needs_review"
        )
        self.assertEqual(self.gui.sent, 0)

    def test_task_checks_are_frozen_and_unforgeable(self):
        expected = dict(app="editor", source="document", equals="17")
        state = self.begin(checks=[expected])
        expected["equals"] = "71"
        state["context"]["checks"][0]["equals"] = "71"
        state["context"]["allowed"]["editor"]["targets"].append("Unapproved")
        self.assertNotIn("Unapproved", self.service.task.scope["editor"]["targets"])
        state = self.advance(state, self.write | dict(text="71"))
        self.assertEqual(state["context"]["checks"][0]["equals"], "17")
        with self.assertRaises(Refused):
            self.advance(state, self.finish | dict(checks=[expected]))
        state = self.advance(state, self.finish)
        self.assertIn("acceptance checks failed", state["context"]["rejection"])
        state = self.advance(state, self.write | dict(text="17"))
        done = self.advance(state, self.finish)
        self.assertEqual(done["state"], "complete")
        self.assertTrue(done["verification"]["results"][0]["passed"])
        self.assertEqual(self.gui.sent, 2)

    def test_block_wrong_total_before_opening_save_as(self):
        self.gui.text = "总计 71 件\n"
        state = self.begin(
            scope=[self.scope | dict(export="stock.md")],
            checks=[dict(app="editor", source="export", equals="总计 17 件\n")],
        )
        state = self.advance(state, dict(plan=["Export"], app="editor", op="save"))
        self.assertIn("failed before export", state["context"]["rejection"])
        self.assertFalse(state["artifacts"])
        self.assertFalse(self.gui.sent)
        self.assertIsNone(self.service.pending)
        self.assertIn("incomplete", self.advance(state, self.finish)["context"]["rejection"])

    def test_paged_noop_is_uncertain_even_if_focus_changed(self):
        base = self.gui.call
        offsets = []

        def page(req):
            result = base(req)
            if req["command"] == "observe":
                offset = req.get("offset", 0)
                offsets.append(offset)
                result["visible"] = 81
                result["next_offset"] = None if offset else 80
                result["controls"] = (
                    [
                        control(
                            "button",
                            "Go",
                            actions=["click"],
                            focused=bool(self.gui.sent),
                            ref="a" * 32 if self.gui.sent else "e" * 32,
                        )
                    ]
                    if offset
                    else [control("label", str(i)) for i in range(80)]
                )
            return result

        self.gui.call = page
        state = self.advance(
            self.begin(), dict(op="observe", offset=80, app="editor", plan=["Page two"])
        )
        failed = self.advance(state, dict(op="press", target="Go", app="editor", timeout_ms=100))
        self.assertEqual(failed["state"], "stopped")
        self.assertTrue(failed["maybe_submitted"])
        self.assertFalse(failed["steps"][0]["observed_change"])
        self.assertEqual(set(offsets[1:]), {80})
        self.assertEqual(self.gui.sent, 1)

    def test_delay_waits_for_the_specific_condition_without_second_submit(self):
        base = self.gui.call
        samples = []

        def response(req):
            if req["command"] == "observe" and self.gui.sent:
                samples.append(True)
                self.gui.text = "Ready" if len(samples) >= 4 else "Loading"
            return base(req)

        self.gui.call = response
        until = dict(source="field", field="c0", equals="Ready")
        with patch("bridge.planner.time.sleep"):
            state = self.begin(checks=[dict(until, app="editor")])
            state = self.advance(
                state, dict(op="press", app="editor", target="Go", plan=["Load"], until=until)
            )
            self.assertEqual(len(samples), 4)
            done = self.advance(state, self.finish)
        self.assertTrue(done["steps"][0]["condition_met"])
        self.assertEqual((done["state"], self.gui.sent), ("complete", 1))

    def test_wait_only_and_no_assumed_absence_from_a_page(self):
        present = dict(source="control", name="Go", enabled=True)
        s = self.begin(checks=[dict(app="editor", **present)])
        s = self.advance(
            s, dict(op="wait", app="editor", plan=["Check availability"], until=present)
        )
        self.assertEqual(self.advance(s, self.finish)["state"], "complete")
        self.gui.state["next_offset"] = 80
        s = self.begin()
        until = dict(source="control", name="Missing", present=False)
        s = self.advance(
            s, dict(op="wait", app="editor", plan=["Check"], timeout_ms=100, until=until)
        )
        self.assertIn("timeout", s["context"]["rejection"])
        self.assertFalse(self.gui.sent)

    def test_bad_checks_and_cross_app_read_scopes(self):
        for condition in (
            dict(source="control", enabled=True),
            dict(source="ocr", equals="X"),
            dict(source="document", equals="17", contains="7"),
            dict(source="export", equals="17"),
            dict(source="document", regex=".*"),
            dict(source="field", checked=False, name="A"),
            dict(source="document", equals_field=dict(app="missing", name="Amount")),
            dict(source="window", contains_field=dict(app="editor", name="Amount")),
        ):
            with self.subTest(condition=condition), self.assertRaises(Refused):
                self.begin(checks=[dict(app="editor", **condition)])
        with self.assertRaises(Refused):
            self.begin(
                scope=[dict(session=self.sid)],
                checks=[dict(app="editor", source="document", equals="X")],
            )
        self.assertFalse(self.gui.sent)

    def test_csv_and_numeric_criteria(self):
        for doc, op, expected in (
            ("id,status\n1,ready\n2,blocked\n", dict(csv_rows=2), True),
            (
                "id,status\n1,ready\n2,blocked\n",
                dict(csv_count=dict(column="status", value="ready", count=1)),
                True,
            ),
            (
                "id,status\n1,ready\n2,blocked\n",
                dict(csv_count=dict(column="status", value="ready", count=2)),
                False,
            ),
            ("id,id\n1,ready\n", dict(csv_rows=1), False),
            ("id,status\n1,ready,oops\n", dict(csv_rows=1), False),
            ("库存117件 −17 17.5", dict(contains="17"), False),
            ("库存17件", dict(contains="17"), True),
        ):
            with self.subTest(doc=doc, op=op):
                self.gui.text = doc
                s = self.begin(checks=[dict(app="editor", source="document", **op)])
                result = self.advance(s, dict(self.finish, plan=["Validate"]))
                self.assertEqual(result["state"] == "complete", expected)
                self.call("winback_stop", {})

    def test_same_app_two_roles_and_immutable_grant_alias(self):
        sid = self.call("winback_open", dict(app="editor", alongside=True))["observation"][
            "session"
        ]
        self.workers[1].text = "17"
        with self.assertRaises(Refused):
            self.begin(scope=[self.scope, dict(session=self.sid, alias="original")])
        with self.assertRaises(Refused):
            self.begin(scope=[self.scope, dict(session=sid, alias="second")])
        arg = dict(
            scope=[self.scope, dict(session=sid, read=True, alias="original")],
            checks=[
                dict(app="editor", source="document", equals_field=dict(app="original", field="c0"))
            ],
        )
        s = self.begin(**arg)
        self.assertEqual(set(s["context"]["observations"]), {"original", "editor"})
        s = self.advance(s, self.write | dict(text="17"))
        self.assertEqual(self.advance(s, self.finish)["state"], "complete")
        self.assertEqual([w.sent for w in self.workers], [1, 0])

    def test_requested_long_field_and_changes_between_pages(self):
        self.gui.state["controls"] = [
            control("text", str(i), actions=["read"], ref=str(i) * 32) for i in range(8)
        ]
        self.gui.text = "A" * 10000 + "尾"
        s = self.begin(scope=[dict(session=self.sid, read=True)])
        fields = s["context"]["observations"]["editor"]["items"]
        self.assertEqual(len(fields[0]["text"]), 10000)
        self.assertNotIn("text", fields[7])
        s = self.advance(s, dict(op="observe", plan=["Read"], field="c7", app="editor"))
        s = self.advance(s, dict(op="observe", field="c7", text_offset=10000, app="editor"))
        self.assertEqual(s["context"]["observations"]["editor"]["items"][7]["text"], "尾")
        self.gui.text = "A" * 10000 + "异"
        s = self.advance(s, dict(op="observe", field="c7", text_offset=10000, app="editor"))
        self.assertIn("changed", s["context"]["rejection"])

    def test_progress_and_stop_retain_evidence(self):
        def sample(prompt, context):
            progress = self.call("winback_status", {})
            self.assertTrue(progress["busy"])
            self.assertNotIn(self.sid, str(progress))
            self.assertEqual(progress["active_goal"]["actions"], 0)
            self.call("winback_stop", {})
            return json.dumps(self.write)

        stopped = self.call("winback_goal", self.goal(mode="sampling"), sample)
        self.assertEqual(stopped["task"]["state"], "stopped")
        self.advance(self.begin(), self.write)
        result = self.call("winback_stop", {})
        self.assertEqual(result["task"]["actions"], 1)
        self.assertTrue(result["task"]["steps"][0]["verified"])
        self.assertIsNone(self.service.pending)

    def test_stop_when_idle_can_be_serialized_more_than_once(self):
        for _ in range(2):
            result = response(self.call("winback_stop", {}))
            self.assertFalse(result.isError)
            self.assertTrue(result.structuredContent["stop_requested"])
            self.assertNotIn("task", result.structuredContent)
        self.assertEqual(self.gui.sent, 0)
