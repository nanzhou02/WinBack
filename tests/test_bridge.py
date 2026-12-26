"""Portable MCP policy and platform contract tests. Never requires a desktop."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from bridge.native import WEIXIN_PROVIDER, Linux, Refused, Windows, aliases
from bridge.service import Service
from linux.winback import runner


class WindowsContract(unittest.TestCase):
    def setUp(self):
        self.adapter = Windows()
        self.service = Service(self.adapter)
        self.probe = dict(
            session="main",
            strictBackground=True,
            canAct=True,
            canClick=False,
            foreground=dict(allowed=True),
        )
        self.plan = dict(
            session="main",
            route="uia",
            provider="LegacyIAccessible.DoDefaultAction",
            ticket="native-ticket",
        )
        self.call = Mock()
        self.adapter._native = self.call

    def prepare(self, **extra):
        return self.service.call("winback_plan", dict(op="click", target="Save") | extra)

    def test_native_ticket_does_not_escape(self):
        self.call.side_effect = [
            self.probe,
            self.plan,
            self.probe,
            dict(
                session="main",
                route="uia",
                provider="LegacyIAccessible.DoDefaultAction",
                submitted=True,
            ),
        ]
        p = self.prepare()
        self.assertNotIn("native-ticket", str(p))
        result = self.service.call("winback_execute", dict(ticket=p["ticket"]))
        self.call.assert_called_with("run", "click", "Save", "native-ticket")
        self.assertFalse(result["verified"])
        self.assertTrue(result["submitted"])

    def test_wrong_adapter_fails_closed(self):
        self.call.return_value = {"session": "main"}
        with self.assertRaises(Refused):
            self.prepare()
        self.assertEqual(self.call.call_count, 1)

    def test_old_main_adapter_cannot_run_an_activating_action(self):
        for provider in (None, "UIAutomation", "LegacyIAccessible.SetValue", "EM_REPLACESEL"):
            self.call.side_effect = [self.probe, dict(self.plan, provider=provider)]
            with self.assertRaisesRegex(Refused, "rebuild"):
                self.prepare()
        self.assertFalse(any(c.args[0] == "run" for c in self.call.call_args_list))

    def test_foreground_or_session_changed(self):
        for changes in (
            dict(foreground=dict(allowed=False)),
            dict(session="child"),
            dict(canAct=False),
        ):
            self.call.reset_mock()
            self.call.side_effect = [self.probe, dict(self.plan), dict(self.probe, **changes)]
            ticket = self.prepare()["ticket"]
            with self.assertRaises(Refused):
                self.service.call("winback_execute", dict(ticket=ticket))
            self.assertFalse(any(c.args[0] == "run" for c in self.call.call_args_list))

    def test_main_desktop_rejects_coordinate_route(self):
        self.call.side_effect = [self.probe, dict(self.plan, route="child-ocr")]
        with self.assertRaises(Refused):
            self.prepare()

    def test_child_requires_click_grant(self):
        for permitted in (False, True):
            self.call.side_effect = [
                dict(self.probe, session="child", canClick=permitted),
                dict(self.plan, session="child", route="child-image"),
            ]
            if permitted:
                self.assertIn("ticket", self.prepare())
            else:
                with self.assertRaises(Refused):
                    self.prepare()

    def weixin(self):
        name = "Network proxy settings"
        return dict(
            route="weixin-button",
            ticket="test",
            provider=WEIXIN_PROVIDER,
            app="Weixin",
            operation="click",
            target=name,
            session="main",
            control=dict(
                type="Button",
                weixinPage="login",
                name=name,
                actions=["invoke"],
                enabled=True,
                offscreen=False,
            ),
        )

    def test_weixin_is_not_a_general_click_route(self):
        plan = self.weixin()
        for override in (
            dict(app="Fake"),
            dict(operation="toggle"),
            dict(target="Close"),
            dict(session="child"),
            dict(provider="LegacyIAccessible.DoDefaultAction"),
            dict(route="uia", provider="LegacyIAccessible.DoDefaultAction"),
            *(
                dict(control=plan["control"] | item)
                for item in (
                    dict(type="Edit"),
                    dict(enabled=False),
                    dict(offscreen=True),
                    dict(name="Close"),
                    dict(weixinPage="proxy"),
                    dict(weixinPage=None),
                    dict(actions=["toggle"]),
                )
            ),
        ):
            self.call.side_effect = [self.probe, plan | override]
            with self.subTest(override=override), self.assertRaises(Refused):
                self.prepare(target=plan["target"])
        self.assertFalse(any(c.args[0] == "run" for c in self.call.call_args_list))

    def test_weixin_requires_result_evidence_and_spends_ticket(self):
        for mismatch in (dict(verified=False), dict(page="login"), dict(provider=None), {}):
            plan = self.weixin()
            reply = dict(plan, submitted=True, verified=True, page="proxy")
            self.call.side_effect = [self.probe, plan, self.probe, reply | mismatch]
            ticket = self.prepare(target=plan["target"])["ticket"]
            if mismatch:
                with self.assertRaises(Refused) as exc:
                    self.service.call("winback_execute", dict(ticket=ticket))
                self.assertTrue(exc.exception.uncertain)
            else:
                self.assertTrue(
                    self.service.call("winback_execute", dict(ticket=ticket))["verified"]
                )
            with self.assertRaises(Refused):
                self.service.call("winback_execute", dict(ticket=ticket))

    def test_unicode_field_value_passed_as_one_arg_and_not_echoed(self):
        self.call.side_effect = [
            self.probe,
            dict(self.plan, provider="LegacyIAccessible.SetValue"),
            self.probe,
            dict(
                session="main", route="uia", provider="LegacyIAccessible.SetValue", submitted=True
            ),
        ]
        text = '测试 & "query"'
        p = self.service.call("winback_plan", dict(op="set", target="#Query", text=text))
        self.assertNotIn(text, str(p))
        self.service.call("winback_execute", dict(ticket=p["ticket"]))
        self.call.assert_called_with("run", "set", "#Query", "native-ticket", text)

    def test_only_read_accepts_key(self):
        self.call.return_value = self.probe
        with self.assertRaises(Refused):
            self.service.call("winback_observe", {"view": "read"})
        with self.assertRaises(Refused):
            self.service.call("winback_observe", {"view": "scan", "key": "a" * 20})

    def test_no_shell_and_no_retry_on_timeout(self):
        backend = Windows()
        backend.exe = Path(sys.executable)
        with patch(
            "bridge.native.subprocess.run", side_effect=subprocess.TimeoutExpired("stub", 38)
        ) as call:
            with self.assertRaises(Refused) as raised:
                backend._native("run", "click", "Save", "secret")
        self.assertTrue(raised.exception.uncertain)
        self.assertNotIn("secret", str(raised.exception))
        self.assertEqual(call.call_count, 1)
        self.assertFalse(call.call_args.kwargs.get("shell", False))


class TicketPolicy(unittest.TestCase):
    def setUp(self):
        self.driver = Linux(Path("/unused"))
        self.driver.probe = Mock(return_value={"recommendation": {"route": "AT-SPI"}})
        self.driver.execute = Mock(return_value={"verified": True})
        self.now = 100
        self.service = Service(self.driver, lambda: self.now)

    def plan(self):
        return self.service.call("winback_plan", {"op": "multiply", "a": 9, "b": 5})["ticket"]

    def execute(self, ticket):
        return self.service.call("winback_execute", dict(ticket=ticket))

    def test_bound_to_one_process(self):
        with self.assertRaises(Refused):
            Service(self.driver).call("winback_execute", {"ticket": self.plan()})

    def test_invalid_user_arguments(self):
        for data in [
            dict(op="folder", name="../another"),
            dict(op="write", text="x", foreground=True),
            dict(op="rectangle", end=[0.5, 0.9]),
            dict(op="multiply", a=0, b=5),
            dict(op="write", text="a", path="target"),
            dict(op="click", target="hidden"),
            dict(op="multiply", a=True, b=2),
            dict(op="write", text="a\x00b"),
        ]:
            with self.assertRaises((Refused, ValueError)):
                self.service.call("winback_plan", data)
        self.driver.probe.assert_not_called()

    def test_preflight_stops(self):
        self.driver.probe.return_value = dict(
            recommendation=dict(route="STOP", reason="not available")
        )
        with self.assertRaises(Refused):
            self.plan()
        self.assertIsNone(self.service.pending)

    def test_single_use_and_superseded(self):
        old, new = self.plan(), self.plan()
        with self.assertRaises(Refused):
            self.execute(old)
        self.execute(new)
        with self.assertRaises(Refused):
            self.execute(new)
        self.driver.execute.assert_called_once_with((dict(op="multiply", a=9, b=5), "AT-SPI"))

    def test_expiry_and_cancel(self):
        key = self.plan()
        self.now += 60
        with self.assertRaises(Refused):
            self.execute(key)
        key = self.plan()
        self.service.call("winback_cancel", dict(ticket=key))
        with self.assertRaises(Refused):
            self.execute(key)

    def test_busy_refusal_no_queueing(self):
        with self.service.lock, self.assertRaises(Refused):
            self.plan()
        self.driver.probe.assert_not_called()

    def test_no_retry_on_error(self):
        self.driver.execute.side_effect = Refused("unknown", uncertain=True)
        ticket = self.plan()
        for _ in range(2):
            with self.assertRaises(Refused):
                self.execute(ticket)
        self.driver.execute.assert_called_once()

    def test_no_arguments_can_replace_authorized_action(self):
        with self.assertRaises(Refused):
            self.service.call("winback_execute", dict(ticket=self.plan(), op="folder"))
        self.driver.execute.assert_not_called()

    def test_no_public_probe_path(self):
        with self.assertRaises(ValueError):
            runner.probe_request("/bin/sh")
        for name in ("mousepad", "../../file", "bad name"):
            with self.assertRaises(ValueError):
                aliases([name + "=" + sys.executable])
        with self.assertRaises(Refused):
            self.service.call("winback_probe", dict(app="mousepad", binary="foo"))

    def test_no_automatic_fallback_on_dead_worker(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(runner, "run", side_effect=RuntimeError) as run,
        ):
            with self.assertRaises(Refused) as exc:
                Linux(Path(d)).execute(({"op": "write", "text": "hello"}, "AT-SPI"))
            self.assertTrue(exc.exception.uncertain)
            run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
