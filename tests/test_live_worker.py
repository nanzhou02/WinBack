"""Exercise the real worker protocol in subprocesses, without a desktop by default."""

import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bridge import live_worker as controller
from bridge.live_worker import Worker, WorkerError
from linux.winback.live_worker import MAX_FRAME, direct_children, receive, send


class Framing(unittest.TestCase):
    def test_missing_proc_children_lists_only_direct_unreaped_helpers(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            me = os.getpid()
            for pid, data in (
                (50, f"50 (helper) S {me} 0"),
                (52, "52 (nested) S 50 0"),
                (54, f"54 (name ) with spaces) S {me} 0"),
                (56, "56 (unrelated) S 1 0"),
                (57, f"58 (mismatch) S {me} 0"),
                (59, "no longer readable"),
            ):
                path = proc / str(pid)
                path.mkdir()
                (path / "stat").write_text(data)
            (proc / "60").mkdir()
            self.assertEqual(sorted(direct_children(proc)), [50, 54])
            child_list = proc / "self" / "task" / str(me) / "children"
            child_list.parent.mkdir(parents=True)
            child_list.write_text("54 0 1 ")
            self.assertEqual(direct_children(proc), [54])

    def test_unicode_and_frame_boundaries(self):
        left, right = socket.socketpair()
        with left, right:
            for i in range(2):
                send(left, {"text": "你好", "n": i}, 1)
            for i in range(2):
                self.assertEqual(receive(right, 1), {"text": "你好", "n": i})

    def test_invalid_or_truncated_frame(self):
        for length, body, error in [
            (MAX_FRAME + 1, b"", ValueError),
            (2, b"[]", TypeError),
            (2, b"{", EOFError),
        ]:
            left, right = socket.socketpair()
            with left, right, self.assertRaises(error):
                left.sendall(struct.pack("!I", length) + body)
                left.shutdown(socket.SHUT_WR)
                receive(right, 1)


# The handler goes through the same serve() loop as the desktop implementation.
# Only the in-process desktop and gsettings call are substituted in this fixture.
FIXTURE = """
from contextlib import contextmanager
import os, sys, time
from types import SimpleNamespace
from unittest.mock import patch
from linux.winback import live_worker as child

class Stop(RuntimeError):
    pass

class InspectionInterrupted(Stop):
    pass

class Live:
    def __init__(self, window, out):
        self.out = out

    def handle(self, request):
        if request.get("interrupted"):
            raise InspectionInterrupted("tree unavailable")
        if request.get("stop"):
            raise Stop("try observing again")
        if request.get("crash"):
            os._exit(1)
        if request.get("delay"):
            time.sleep(0.2)
        return dict(echo=request, pid=0, strict_background=False, foreground_fallback=True)

@contextmanager
def session():
    app = SimpleNamespace(pid=os.getpid(), poll=lambda: None)
    def launch(argv):
        assert len(argv) == 1 and os.path.samefile(argv[0], sys.executable)
        return SimpleNamespace(proc=app)
    yield SimpleNamespace(name=":315", server=os.getpid(), launch=launch, assert_private=lambda: None)

Windows = Live
sys.modules["linux.winback.desktop"] = sys.modules["linux.winback.windows"] = sys.modules[__name__]
sys.modules["linux.winback.controls"] = sys.modules[__name__]
child.IDLE_SECONDS = float(sys.argv.pop())
with patch.object(child.subprocess, "run"):
    child.main()
"""


@unittest.skipUnless(sys.platform == "linux", "Linux process credentials required")
class Lifecycle(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)

    def start(self, idle=300):
        def launch(binary, out, root):
            return subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-c",
                    FIXTURE,
                    str(root / "rpc"),
                    str(os.getpid()),
                    str(binary),
                    str(out),
                    str(idle),
                ],
                cwd=controller.LINUX.parent,
                env=controller.runner.environment(root),
                start_new_session=True,
                stdin=subprocess.DEVNULL,
            )

        with patch.object(controller, "_launch", launch):
            worker = Worker(Path(sys.executable), self.out)
        self.addCleanup(worker.close)
        return worker

    def test_bad_paths_rejected_before_start(self):
        with patch.object(controller, "_launch") as launch:
            with self.assertRaises(WorkerError):
                Worker(Path("relative"), self.out)
            (self.out / "exists").touch()
            with self.assertRaises(WorkerError):
                Worker(Path(sys.executable), self.out)
            launch.assert_not_called()

    def test_recoverable_stop_and_identity(self):
        worker = self.start()
        for command in ("observe", "execute"):
            with self.assertRaisesRegex(WorkerError, "try observing again") as exc:
                worker.call({"command": command, "stop": True})
            self.assertEqual(exc.exception.uncertain, command == "execute")
        request = {"command": "observe", "text": "窗口"}
        info = worker.call(request)
        self.assertEqual(info["echo"], request)
        self.assertEqual(info["pid"], worker._process.pid)
        self.assertEqual(info["server_pid"], worker._process.pid)
        self.assertEqual(info["display"], ":315")
        self.assertIs(info["strict_background"], True)
        self.assertIs(info["foreground_fallback"], False)
        worker.close()
        worker.close()
        self.assertFalse(worker.alive())
        self.assertEqual(worker._process.returncode, 0)
        with self.assertRaises(WorkerError):
            worker.call(request)

    def test_only_an_interrupted_inspection_before_read_gets_the_marker(self):
        worker = self.start()
        for command in ("read", "observe", "plan", "execute"):
            with self.assertRaisesRegex(WorkerError, "tree unavailable") as exc:
                worker.call({"command": command, "interrupted": True})
            self.assertEqual(exc.exception.inspection_interrupted, command == "read")
            self.assertEqual(exc.exception.uncertain, command == "execute")
        with self.assertRaises(WorkerError) as exc:
            worker.call({"command": "read", "stop": True})
        self.assertFalse(exc.exception.inspection_interrupted)

    def test_disconnect_and_idle_exit(self):
        for disconnected in (True, False):
            worker = self.start(idle=300 if disconnected else 0.1)
            if disconnected:
                worker._channel.close()
            self.assertEqual(worker._process.wait(timeout=3), 0)
            self.assertFalse(worker.alive())
            worker.close()

    def test_lost_execute_reply_is_never_retried(self):
        for option in ("crash", "delay"):
            worker = self.start()
            timeout = 0.05 if option == "delay" else 2
            with (
                patch.object(controller, "CALL_TIMEOUT", timeout),
                self.assertRaises(WorkerError) as exc,
            ):
                worker.call({"command": "execute", option: True})
            self.assertTrue(exc.exception.uncertain)
            self.assertFalse(worker.alive())
            self.assertIsNotNone(worker._process.returncode)

    @unittest.skipUnless(os.environ.get("WB_TEST_XVFB") == "1", "requires Xvfb + Mousepad")
    def test_private_xvfb_mousepad(self):
        worker = Worker(Path(shutil.which("mousepad")), self.out)
        self.addCleanup(worker.close)
        info = worker.call({"command": "observe", "visual_allowed": False})
        self.assertNotEqual(info["display"], os.environ.get("DISPLAY"))
        self.assertTrue(info["atspi"])
        self.assertTrue(info["controls"])
        self.assertNotIn("_png", info)

        def sockets(pid):
            result = set()
            for fd in Path("/proc", str(pid), "fd").iterdir():
                try:
                    value = os.readlink(fd)
                except FileNotFoundError:
                    continue
                if value.startswith("socket:"):
                    result.add(value)
            return result

        handler_pid = controller.peer_pid(worker._channel)
        control = sockets(handler_pid)
        self.assertTrue(control)
        for key in ("pid", "server_pid"):
            self.assertTrue(control.isdisjoint(sockets(info[key])))
        worker.close()
        self.assertEqual(worker._process.returncode, 0)
        for pid in (handler_pid, info["pid"], info["server_pid"]):
            self.assertFalse(Path("/proc", str(pid)).exists())


if __name__ == "__main__":
    unittest.main()
