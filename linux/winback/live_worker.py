"""Private, single-client worker. Keep desktop imports out of the bridge process."""

import json
import os
import select
import signal
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

IDLE_SECONDS = 300
MAX_FRAME = 8 * 1024 * 1024


def peer_pid(channel):
    credentials = channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    pid, uid, _ = struct.unpack("3i", credentials)
    if pid <= 0 or uid != os.getuid():
        raise PermissionError("unexpected live session peer")
    return pid


def send(channel, obj, timeout):
    payload = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if not 0 < len(payload) <= MAX_FRAME:
        raise ValueError("live session frame too large")
    channel.settimeout(timeout)
    channel.sendall(struct.pack("!I", len(payload)) + payload)


def receive(channel, timeout):
    deadline = time.monotonic() + timeout

    def read(size):
        data = bytearray()
        while len(data) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("live session frame timed out")
            channel.settimeout(remaining)
            chunk = channel.recv(size - len(data))
            if not chunk:
                raise EOFError("live session disconnected")
            data.extend(chunk)
        return data

    (size,) = struct.unpack("!I", read(4))
    if not 0 < size <= MAX_FRAME:
        raise ValueError("invalid live session frame length")
    message = json.loads(read(size).decode("utf-8"))
    if not isinstance(message, dict):
        raise TypeError("expected a live session object")
    return message


def serve(channel, binary, out):
    from . import desktop

    try:
        with desktop.session() as desk:
            subprocess.run(
                [
                    "gsettings",
                    "set",
                    "org.gnome.desktop.interface",
                    "toolkit-accessibility",
                    "true",
                ],
                check=True,
                timeout=5,
            )
            os.chdir(Path.home())
            window = desk.launch([str(binary)])
            from .controls import InspectionInterrupted
            from .windows import Windows

            live = Windows(window, out)
            desk.assert_private()
            send(
                channel,
                {
                    "kind": "ready",
                    "display": desk.name,
                    "server_pid": desk.server,
                    "pid": window.proc.pid,
                },
                5,
            )
            while window.proc.poll() is None:
                deadline = time.monotonic() + IDLE_SECONDS
                while not select.select([channel], [], [], 0.5)[0]:
                    if time.monotonic() >= deadline or window.proc.poll() is not None:
                        return
                request = receive(channel, 5)
                desk.assert_private()
                if window.proc.poll() is not None:
                    return
                # Bound a wedged handler even if the controlling process has exited.
                signal.alarm(45)
                try:
                    result = live.handle(request)
                    reply = {"kind": "result", "result": result}
                except desktop.Stop as exc:
                    reply = {"kind": "stop", "reason": str(exc)[:1024]}
                    if request.get("command") == "read" and isinstance(exc, InspectionInterrupted):
                        reply["inspection_interrupted"] = True
                finally:
                    signal.alarm(0)
                desk.assert_private()
                send(channel, reply, 5)
    except desktop.Stop as exc:
        send(channel, {"kind": "fatal", "reason": str(exc)[:1024]}, 5)


def supervise(args):
    return supervise_display([sys.executable, "-m", "winback.live_worker", *args], 315)


def direct_children(proc=Path("/proc")):
    """Some Linux kernels omit the task/children file (CONFIG_PROC_CHILDREN).

    This supervisor is single-threaded and never reaps a child between taking
    the snapshot and signalling it. Do not include siblings or grandchildren.
    """
    me = os.getpid()
    try:
        raw = (proc / "self" / "task" / str(me) / "children").read_text()
        return [int(value) for value in raw.split() if value.isdecimal() and int(value) > 1]
    except OSError:
        children = []
        for path in proc.iterdir():
            if not path.name.isdecimal() or int(path.name) <= 1:
                continue
            try:
                record = (path / "stat").read_bytes()
                parent = int(record.rsplit(b") ", 1)[1].split()[1])
                if parent == me and record.partition(b" ")[0] == path.name.encode():
                    children.append(int(path.name))
            except (OSError, IndexError, ValueError):
                continue
        return children


def supervise_display(command, number):
    """Reap this display's orphaned helpers, even under a non-reaping PID 1."""
    import ctypes

    if os.getsid(0) != os.getpid():
        raise PermissionError("supervisor must lead its own session")
    # Linux PR_SET_CHILD_SUBREAPER applies only to this dedicated process.
    # It never changes how the MCP service waits for unrelated children.
    if ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) != 0:
        raise OSError("could not supervise private display")
    wrapper = subprocess.Popen(
        [
            "xvfb-run",
            "-a",
            "-n",
            str(number),
            "-s",
            "-screen 0 1280x900x24 -nolisten tcp",
            "dbus-run-session",
            "--",
            *command,
        ]
    )
    # Stay alive during a group shutdown to collect exit statuses. Set this
    # only after creating the wrapper so its descendants don't ignore SIGTERM.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    status = wrapper.wait()
    deadline = time.monotonic() + 0.75
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return status
        if pid:
            continue
        if time.monotonic() >= deadline:
            # Only our own unreaped children. No other thread calls waitpid,
            # so these process IDs cannot be recycled while we signal them.
            for child in direct_children():
                try:
                    os.kill(child, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        time.sleep(0.02)


def main():
    if sys.argv[1:2] == ["--supervise"]:
        sys.exit(supervise(sys.argv[2:]))
    endpoint, parent, binary, out = sys.argv[1:]
    if Path(endpoint) != Path.home().parent / "rpc":
        raise PermissionError("unexpected live session directory")
    # Connect after both wrappers have started. No inherited descriptor passes
    # through Xvfb, D-Bus, the target program or any of their helpers.
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
        channel.set_inheritable(False)
        channel.settimeout(5)
        channel.connect(endpoint)
        if peer_pid(channel) != int(parent):
            raise PermissionError("unexpected live session controller")
        try:
            serve(channel, Path(binary), Path(out))
        except (EOFError, BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            send(
                channel, {"kind": "fatal", "reason": "live worker failed: " + type(exc).__name__}, 5
            )
            raise


if __name__ == "__main__":
    main()
