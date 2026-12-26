"""Supervise a persistent application on a new authenticated Linux display."""

import contextlib
import os
import select
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import weakref
from pathlib import Path

from linux.winback import runner
from linux.winback.live_worker import peer_pid, receive, send

LINUX = Path(__file__).resolve().parents[1] / "linux"
START_TIMEOUT = 45
CALL_TIMEOUT = 30


class WorkerError(RuntimeError):
    def __init__(self, reason, uncertain=False, *, inspection_interrupted=False):
        self.reason = reason
        self.uncertain = bool(uncertain)
        self.inspection_interrupted = inspection_interrupted
        super().__init__(reason)


def _shutdown(channel, process, private):
    if channel is not None:
        with contextlib.suppress(OSError):
            channel.shutdown(socket.SHUT_RDWR)
        channel.close()
    if process is not None:
        # Let desktop.session() stop the application and WM, then let the
        # private supervisor reap the server and D-Bus helpers.
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=2)
    private.cleanup()


def _launch(binary, out, root):
    env = runner.environment(root)
    env.update(QT_LINUX_ACCESSIBILITY_ALWAYS_ON="1", QT_QPA_PLATFORM="xcb")
    command = [
        "/usr/bin/python3",
        "-m",
        "winback.live_worker",
        "--supervise",
        str(root / "rpc"),
        str(os.getpid()),
        str(binary),
        str(out),
    ]
    return subprocess.Popen(
        command,
        env=env,
        cwd=LINUX,
        start_new_session=True,
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


class Worker:
    def __init__(self, binary: Path, out: Path):
        self._lock = threading.Lock()
        self._cleanup = None
        try:
            if sys.platform != "linux":
                raise WorkerError("live sessions require Linux")
            if not binary.is_absolute() or not binary.is_file() or not os.access(binary, os.X_OK):
                raise WorkerError("expected an approved absolute executable path")
            if (
                out.is_symlink()
                or not out.is_dir()
                or out.stat().st_uid != os.getuid()
                or out.stat().st_mode & 0o077
                or any(out.iterdir())
            ):
                raise WorkerError("expected an empty private output directory")
            self._start(binary, out.resolve(strict=True))
        except WorkerError:
            raise
        except TimeoutError as exc:
            raise WorkerError("live session startup timed out") from exc
        except Exception as exc:
            raise WorkerError("live session startup failed: " + type(exc).__name__) from exc

    def _start(self, binary, out):
        private = tempfile.TemporaryDirectory(prefix="wb-live-", dir="/tmp")
        root = Path(private.name)
        endpoint = root / "rpc"
        process = channel = None
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
                listener.bind(str(endpoint))
                endpoint.chmod(0o600)
                listener.listen(1)
                listener.settimeout(0.2)
                deadline = time.monotonic() + START_TIMEOUT
                process = _launch(binary, out, root)
                while channel is None:
                    if process.poll() is not None:
                        raise WorkerError("live session launcher exited before connecting")
                    if time.monotonic() >= deadline:
                        raise TimeoutError
                    try:
                        channel, _ = listener.accept()
                    except TimeoutError:
                        continue
                endpoint.unlink()
                if os.getsid(peer_pid(channel)) != process.pid:
                    raise WorkerError("unexpected live session process")
            ready = receive(channel, deadline - time.monotonic())
            if ready.get("kind") != "ready":
                raise WorkerError(ready.get("reason") or "live session failed to initialize")
            self._identity = {
                "display": ready["display"],
                "server_pid": ready["server_pid"],
                "pid": ready["pid"],
                "strict_background": True,
                "foreground_fallback": False,
            }
            self._channel, self._process = channel, process
            self._cleanup = weakref.finalize(self, _shutdown, channel, process, private)
        except BaseException:
            _shutdown(channel, process, private)
            raise

    def alive(self) -> bool:
        if self._cleanup is None or not self._cleanup.alive or self._process.poll() is not None:
            return False
        try:
            poll = select.poll()
            poll.register(self._channel, select.POLLRDHUP | select.POLLHUP | select.POLLERR)
            return not poll.poll(0)
        except (OSError, ValueError):
            return False

    def close(self):
        if self._cleanup is not None:
            self._cleanup()

    def call(self, request: dict) -> dict:
        if not isinstance(request, dict):
            raise WorkerError("expected a live session request object")
        uncertain = request.get("command") == "execute"
        with self._lock:
            if not self.alive():
                self.close()
                raise WorkerError("live session is closed", uncertain)
            try:
                deadline = time.monotonic() + CALL_TIMEOUT
                send(self._channel, request, CALL_TIMEOUT)
                reply = receive(self._channel, deadline - time.monotonic())
            except TimeoutError as exc:
                self.close()
                raise WorkerError("live session request timed out", uncertain) from exc
            except Exception as exc:
                self.close()
                raise WorkerError("live session transport failed", uncertain) from exc
            kind = reply.get("kind")
            if kind == "result" and isinstance(reply.get("result"), dict):
                return {**reply["result"], **self._identity}
            if kind != "stop":
                self.close()
            raise WorkerError(
                reply.get("reason") or "invalid live session response",
                uncertain,
                inspection_interrupted=kind == "stop"
                and request.get("command") == "read"
                and reply.get("inspection_interrupted") is True,
            )
