"""Windows health and one-step verification with a stateful UIA contract double."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from test_windows_live import Native, ui

from bridge.native import Refused, Windows
from bridge.service import Service


class Window:
    def __init__(self):
        self.result = "Waiting"
        self.clicked = 0
        self.binding = "a" * 32
        self.grant = "authorized"
        self.phone = "555-0199"
        self.foreground = False
        self.reads = []

    def __call__(self, *args):
        if args[0] == "--slot":
            assert args == ("--slot", "main", "ready")
            return dict(
                state=self.grant,
                strictBackground=True,
                foreground_fallback=False,
                remaining_seconds=30,
                canAct=self.grant == "authorized",
            )
        op = args[0]
        query = ui("1", "Order", "Edit", ("read", "set"))
        phone = ui("2", self.phone, "Edit", ("read", "set"))
        search = ui("3", "Lookup")
        if op == "probe":
            return dict(
                session="main",
                canAct=self.grant == "authorized",
                strictBackground=True,
                foreground=dict(allowed=not self.foreground),
                operations=["find", "click", "set"],
            )
        if op == "scan":
            return dict(
                binding=self.binding,
                app="Mock",
                pid=37,
                title=self.phone,
                session="main",
                partial=False,
                skipped=0,
                controls=[
                    query,
                    phone,
                    search,
                    ui("4", self.result, "Text", ()) | {"id": "Result"},
                ],
            )
        if op == "read":
            self.reads.append(args[1])
            return dict(
                value="WB-0001" if args[1] == "1" * 20 else self.phone, binding=self.binding
            )
        if op == "auto":
            return dict(
                provider="LegacyIAccessible.DoDefaultAction",
                session="main",
                binding=self.binding,
                route="uia",
                title=self.phone,
                ticket="native",
                control=search,
            )
        if op == "run":
            self.clicked += 1
            self.result = "Found"
            return dict(
                provider="LegacyIAccessible.DoDefaultAction",
                session="main",
                route="uia",
                submitted=True,
            )
        raise AssertionError(op)


class WindowsAgent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.win = Windows()
        self.win.exe = Path(self.tmp.name) / "WinBack.exe"
        self.ui = Window()
        self.win._native = Mock(side_effect=self.ui)
        self.service = Service(
            self.win,
            policies={
                "main": dict(
                    read_fields=[{"automation_id": "Order"}, {"automation_id": "Result"}],
                    targets=["Lookup"],
                )
            },
        )
        self.call = self.service.call

    def test_default_diagnostic_does_not_access_target(self):
        for args in ({}, {"target": "main"}):
            self.assertEqual(self.call("winback_status", args)["readiness"]["state"], "not_built")
        self.win.exe.touch()
        self.assertEqual(self.call("winback_status", {})["readiness"]["state"], "probe_required")
        self.win._native.assert_not_called()

    def test_health_outcomes_and_stale_adapter(self):
        self.win.exe.touch()
        for state in (
            "authorized",
            "expired",
            "read_only",
            "foreground",
            "not_authorized",
            "wrong_desktop",
            "minimized",
            "popup",
            "panel_closed",
            "window_changed",
            "unknown_foreground",
        ):
            self.ui.grant = state
            result = self.call("winback_status", dict(target="main"))
            self.assertEqual(result["readiness"]["state"], state)
            self.assertNotIn(self.ui.phone, str(result))
        self.ui.grant = "authorized"
        self.ui.foreground = True
        self.assertEqual(
            self.call("winback_status", {"target": "main"})["readiness"]["state"], "foreground"
        )
        self.win._native = Mock(return_value={"ok": True})
        self.assertEqual(
            self.call("winback_status", {"target": "main"})["readiness"]["state"], "unavailable"
        )

    def test_name_presence_on_same_grant_single_slot(self):
        snap = self.call("winback_observe", {"view": "scan"})["observation"]
        self.assertEqual([c["id"] for c in snap["controls"]], ["Order", "Lookup", "Result"])
        self.assertNotIn(self.ui.phone, str(snap))
        self.assertEqual(
            self.call("winback_observe", dict(view="read", key="1" * 20))["observation"]["value"],
            "WB-0001",
        )
        for args in (dict(view="read", key="2" * 20), dict(view="vision"), dict(view="preview")):
            with self.assertRaises(Refused):
                self.call("winback_observe", args)
        self.assertEqual(self.ui.reads, ["1" * 20])
        job = dict(
            op="click",
            target="#Lookup",
            expect=dict(source="control", automation_id="Result", name="Found", present=True),
        )
        plan = self.call("winback_plan", job)
        self.assertNotIn(self.ui.phone, str(plan))
        self.assertNotIn("native", str(plan))
        self.ui.binding = "b" * 32
        with self.assertRaises(Refused):
            self.call("winback_execute", dict(ticket=plan["ticket"]))
        self.assertEqual(self.ui.clicked, 0)
        plan = self.call("winback_plan", job)
        response = self.call("winback_execute", dict(ticket=plan["ticket"]))
        self.assertTrue(response["verified"])
        self.assertEqual(self.call("winback_plan", job)["outcome"], "already_satisfied")
        self.assertEqual(self.ui.clicked, 1)

    def test_named_panel_automation_id_with_title_change(self):
        backend = Windows(grants={"notes": "docs"}, agents=["notes"])
        backend._native = Native()
        select = [{"automation_id": "Report"}]
        server = Service(
            backend, policies={"notes": {"read_fields": select, "edit_fields": select}}
        )
        obs = server.call("winback_open", {"app": "notes"})["observation"]
        self.assertEqual(len(obs["controls"]), 1)
        self.assertEqual(obs["title"], "")
        self.assertEqual(obs["windows"][0]["title"], "")
        self.assertEqual(obs["controls"][0]["automation_id"], "Report")
        plan = server.call(
            "winback_plan",
            dict(
                op="set",
                target="#Report",
                session=obs["session"],
                text="Chinese 中文\n",
                expect=dict(source="field", automation_id="Report", equals="Chinese 中文\n"),
            ),
        )
        executed = server.call("winback_execute", dict(ticket=plan["ticket"]))
        self.assertNotIn("Stock", str(executed))
        self.assertTrue(executed["verified"])
        self.assertEqual(len(backend._native.sent), 1)
