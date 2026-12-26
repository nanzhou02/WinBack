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
        self.assertEqual(final["state"], "complete")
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

        done = self.call("winback_goal", self.goal(mode="sampling"), sample)["task"]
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
