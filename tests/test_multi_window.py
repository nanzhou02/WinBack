"""Opt-in, real Xvfb boundary tests with two independent private Mousepad processes."""

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from bridge.native import Linux, Refused
from bridge.service import Service


@unittest.skipUnless(os.environ.get("WB_TEST_XVFB") == "1", "requires Xvfb + Mousepad")
class RealWindows(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.backend = Linux(
            Path(temp.name),
            grants={"editor": Path(shutil.which("mousepad"))},
            agents=["editor"],
            shortcuts=["editor"],
            limit=2,
        )
        self.addCleanup(self.backend.live.close)
        self.service = Service(self.backend)
        self.call = self.service.call
        self.first = self.call("winback_open", dict(app="editor"))["observation"]
        self.sid = self.first["session"]

    def wait(self, count, modal=False, ref=None):
        until = time.monotonic() + 8
        while time.monotonic() < until:
            time.sleep(0.12)
            try:
                snap = self.call("winback_observe", dict(session=self.sid))["observation"]
            except Refused as exc:
                if exc.uncertain:
                    raise
                continue
            active = [w for w in snap["windows"] if w["active"]]
            if (
                len(snap["windows"]) == count
                and len(active) == 1
                and active[0]["modal"] == modal
                and (ref is None or snap["window_ref"] == ref)
            ):
                return snap
        self.fail("window transition not observed")

    @staticmethod
    def field(snap):
        (ref,) = [
            c["ref"] for c in snap["controls"] if "set" in c["actions"] and c.get("multiline")
        ]
        return ref

    def check_document(self, snap, text):
        result = self.call("winback_observe", dict(session=self.sid, ref=self.field(snap)))[
            "observation"
        ]
        self.assertEqual(result["text"], text)

    def perform(self, snap, **job):
        reviewed = self.call(
            "winback_plan", dict(session=self.sid, window_ref=snap["window_ref"], **job)
        )
        self.assertFalse(reviewed["submitted"])
        reply = self.call("winback_execute", dict(ticket=reviewed["ticket"]))
        self.assertTrue(reply["submitted"])
        self.assertEqual(reply["result"]["pid"], self.first["pid"])

    def test_window_binding_and_modal_barrier(self):
        with self.assertRaises(Refused):
            self.call("winback_open", dict(app="editor"))
        other = self.call("winback_open", dict(app="editor", alongside=True))["observation"]
        for key in ("session", "pid", "display", "server_pid", "window_ref"):
            self.assertNotEqual(self.first[key], other[key])
        first = self.first["window_ref"]
        self.perform(self.first, op="set", ref=self.field(self.first), text="original\n")
        one = self.wait(1)
        self.perform(one, op="command", command="new_window")
        two = self.wait(2)
        second = two["window_ref"]
        self.assertNotEqual(first, second)
        self.check_document(two, "")
        for wrong in (
            dict(op="set", ref=self.field(two), text="missing window id"),
            dict(op="set", ref=self.field(one), window_ref=second, text="stale"),
            dict(op="set", ref=self.field(two), window_ref=first, text="hidden"),
            dict(op="switch", window_ref=second, destination=other["window_ref"]),
            dict(op="set", ref=self.field(other), window_ref=second, text="wrong display"),
        ):
            with self.assertRaises(Refused):
                self.call("winback_plan", dict(session=self.sid, **wrong))
        self.check_document(two, "")
        self.perform(two, op="set", ref=self.field(two), text="draft\n")
        self.perform(self.wait(2), op="switch", destination=first)
        one = self.wait(2, ref=first)
        self.check_document(one, "original\n")
        # Simulate an out-of-band window change between planning and execution.
        pending = self.call(
            "winback_plan",
            dict(
                session=self.sid,
                window_ref=first,
                op="set",
                ref=self.field(one),
                text="must not be written",
            ),
        )
        _, binding = self.backend.live.prepare(
            dict(session=self.sid, window_ref=first, op="command", command="save_as")
        )
        self.backend.live.execute(binding)
        dialog = self.wait(3, modal=True)
        inventory = self.call("winback_windows", dict(session=self.sid))["inventory"]
        self.assertEqual(inventory["active_ref"], dialog["window_ref"])
        popup = next(w for w in inventory["windows"] if w["active"])
        self.assertEqual(popup["parent_ref"], first)
        self.assertTrue(popup["modal"])
        for _ in range(2):
            with self.assertRaises(Refused):
                self.call("winback_execute", dict(ticket=pending["ticket"]))
        with self.assertRaises(Refused):
            self.call(
                "winback_plan",
                dict(
                    session=self.sid,
                    window_ref=dialog["window_ref"],
                    op="switch",
                    destination=second,
                ),
            )
        stopped = self.call(
            "winback_goal",
            dict(
                mode="client",
                goal="Check document",
                scope=[dict(session=self.sid, read=True, targets=["Save"])],
            ),
        )["task"]
        self.assertEqual((stopped["state"], stopped["actions"]), ("stopped", 0))
        self.perform(dialog, op="command", command="cancel")
        self.check_document(self.wait(2, ref=first), "original\n")
        self.perform(self.wait(2), op="switch", destination=second)
        self.check_document(self.wait(2, ref=second), "draft\n")
        self.call("winback_close", dict(session=self.sid))
        self.sid = other["session"]
        self.check_document(self.wait(1), "")
        self.call("winback_close", dict(session=self.sid))
        self.assertFalse(self.backend.live.status()["sessions"])
