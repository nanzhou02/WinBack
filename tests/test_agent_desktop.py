"""Opt-in GTK tests with an offline, synthetic form on a fresh X server."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from bridge.native import Linux, Refused
from bridge.service import Service

FIXTURE = Path(__file__).resolve().parent / "fixtures/order_form.py"
ORDER = dict(role="text", name="Order")
STATUS = dict(role="text", name="Status")


@unittest.skipUnless(
    sys.platform.startswith("linux") and os.environ.get("WB_TEST_XVFB") == "1",
    "requires the private Linux worker, GTK 3 and Xvfb",
)
class FieldBoundary(unittest.TestCase):
    def start(self, rules):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        backend = Linux(Path(tmp.name), grants={"orders": FIXTURE}, agents=["orders"])
        self.addCleanup(backend.live.close)
        self.broker = Service(backend, policies={"orders": rules})
        self.addCleanup(self.broker.discard)
        self.snap = self.call("open", app="orders")["observation"]
        self.sid = self.snap["session"]
        self.assertTrue(self.snap["field_limited"])
        self.assertNotEqual(self.snap["display"], os.getenv("DISPLAY"))

    def call(self, name, **args):
        reply = self.broker.call("winback_" + name, args)
        self.assertFalse(reply["foreground_fallback"])
        for marker in ("555-0199", "Phone", "Hidden note", "Internal contact"):
            self.assertNotIn(marker, json.dumps(reply))
        return reply

    def test_only_order_is_visible_to_model(self):
        self.start(dict(read_fields=[ORDER]))
        self.assertEqual([c["name"] for c in self.snap["controls"]], ["Order"])
        self.call("windows", session=self.sid)
        self.call("status")
        field = self.call("observe", session=self.sid, ref=self.snap["controls"][0]["ref"])
        order = field["observation"]["text"]
        self.assertRegex(order, r"^R\d{3}$")
        with self.assertRaises(Refused):
            self.call(
                "plan",
                op="click",
                target="Send",
                session=self.sid,
                window_ref=self.snap["window_ref"],
            )
        task = self.call(
            "goal",
            mode="client",
            goal="Read the order number",
            scope=[dict(session=self.sid, read=True)],
        )["task"]
        items = task["context"]["observations"]["orders"]["items"]
        self.assertEqual([(x["name"], x["text"]) for x in items], [("Order", order)])
        done = self.call(
            "advance",
            turn=task["turn"],
            decision=dict(op="finish", plan=["Check the order number"], summary="read"),
        )["task"]
        self.assertEqual((done["state"], done["actions"]), ("complete", 0))
        self.assertEqual(done["verification"]["kind"], "readback")

    def test_late_receipt_after_timeout_does_not_revive_ticket(self):
        self.start(dict(read_fields=[STATUS], targets=["Lookup"]))
        job = dict(
            session=self.sid,
            window_ref=self.snap["window_ref"],
            op="click",
            target="Lookup",
            expect=dict(source="field", **STATUS, equals="Ready"),
            timeout_ms=100,
        )
        plan = self.call("plan", **job)
        with self.assertRaises(Refused) as error:
            self.call("execute", ticket=plan["ticket"])
        self.assertTrue(error.exception.uncertain)
        self.assertIsNone(self.broker.pending)
        # Only read after timeout. The synthetic process may finish later.
        limit = time.monotonic() + 5
        while True:
            snap = self.call("observe", session=self.sid)["observation"]
            ref = next(c["ref"] for c in snap["controls"] if c["name"] == "Status")
            state = self.call("observe", session=self.sid, ref=ref)["observation"]["text"]
            if state == "Ready":
                break
            self.assertLess(time.monotonic(), limit)
            time.sleep(0.1)
        self.assertIsNone(self.broker.pending)
