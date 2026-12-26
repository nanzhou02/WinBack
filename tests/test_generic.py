"""Authorization and session-bound ticket behavior without GUI programs."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bridge.live_worker import WorkerError
from bridge.native import Linux, Refused
from bridge.service import Service


class InteractionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.binary = Path("/example/approved")
        self.backend = Linux(self.root, {"diagnostics": self.binary}, grants={"gui": self.binary})
        self.service = Service(self.backend)
        worker = patch("bridge.live_worker.Worker")
        self.worker = worker.start()
        self.addCleanup(worker.stop)
        self.addCleanup(self.backend.live.close)
        self.process = self.worker.return_value
        self.process.alive.return_value = True
        self.process.call.side_effect = self.reply

    @staticmethod
    def reply(request):
        data = dict(
            display=":315", pid=21, server_pid=20, strict_background=True, foreground_fallback=False
        )
        if request["command"] == "plan":
            data.update(_nonce="private", route="AT-SPI")
        if request["command"] == "execute":
            data.update(route="AT-SPI", submitted=True, verified=False)
        return data

    def open(self):
        data = self.service.call("winback_open", dict(app="gui"))
        return data["observation"]["session"]

    def test_approve_needs_separate_local_confirmation(self):
        sid = self.open()
        with self.assertRaisesRegex(Refused, "sensitive action"):
            self.service.call("winback_plan", dict(session=sid, op="click", target="Approve"))
        self.assertIsNone(self.service.pending)
        self.assertFalse(
            any(c.args[0]["command"] == "execute" for c in self.process.call.call_args_list)
        )

    def plan(self, sid):
        result = self.service.call("winback_plan", dict(session=sid, op="click", target="View"))
        self.assertNotIn("_nonce", result["plan"])
        return {"ticket": result["ticket"]}

    def test_grants_do_not_expand_from_probe_or_visual(self):
        self.assertNotIn("winback_open", Service(Linux(self.root, {"read": self.binary})).specs)
        with self.assertRaises(ValueError):
            Linux(self.root, visual=["read"])
        with self.assertRaises(ValueError):
            Linux(self.root, {"read": self.binary}, grants={"read": self.binary})
        for params in (
            dict(app="diagnostics"),
            dict(app="gui", args=["--flags"]),
            dict(app="gui", display=":0"),
            dict(app="gui", pid=1),
        ):
            with self.assertRaises(Refused):
                self.service.call("winback_open", params)
        self.worker.assert_not_called()

    def test_close_invalidates_old_ticket_and_references(self):
        sid = self.open()
        with self.assertRaises(Refused):
            self.open()
        ticket = self.plan(sid)
        self.service.call("winback_close", dict(session=sid))
        self.assertNotEqual(sid, self.open())
        with self.assertRaises(Refused):
            self.service.call("winback_execute", ticket)
        with self.assertRaises(Refused):
            self.service.call("winback_observe", dict(session=sid))
        self.process.close.assert_called_once()

    def test_cancel_and_disallow_client_chosen_method(self):
        sid = self.open()
        for extra in ({"visual_allowed": True}, {"route": "XTEST"}, {"display": ":0"}):
            with self.assertRaises(Refused):
                self.service.call(
                    "winback_plan", dict(session=sid, op="click", target="Go", **extra)
                )
        ticket = self.plan(sid)
        self.service.call("winback_cancel", ticket)
        with self.assertRaises(Refused):
            self.service.call("winback_execute", ticket)

    def test_no_implicit_success_on_dispatch(self):
        ticket = self.plan(self.open())
        data = self.service.call("winback_execute", ticket)
        self.assertFalse(data["verified"])
        self.process.call.assert_called_with(
            dict(command="execute", visual_allowed=False, nonce="private")
        )
        with self.assertRaises(Refused):
            self.service.call("winback_execute", ticket)

    def test_transport_failure_and_unsafe_response_consume_ticket(self):
        for failure in (WorkerError("lost reply", uncertain=True), {"foreground_fallback": True}):
            sid = self.open()
            ticket = self.plan(sid)
            self.process.call.side_effect = [failure]
            with self.assertRaises(Refused) as failure_context:
                self.service.call("winback_execute", ticket)
            self.assertTrue(failure_context.exception.uncertain)
            with self.assertRaises(Refused):
                self.service.call("winback_execute", ticket)
            self.backend.live.close()
            self.process.call.side_effect = self.reply

    def test_dead_worker_does_not_attach_or_reopen(self):
        ticket = self.plan(self.open())
        self.process.alive.return_value = False
        with self.assertRaises(Refused):
            self.service.call("winback_execute", ticket)
        self.worker.assert_called_once()
        self.process.close.assert_called_once()
        self.assertFalse(list(self.root.iterdir()))


if __name__ == "__main__":
    unittest.main()
