"""The offline verifier must reject false success or corrupted evidence."""

import json
import tempfile
import unittest
from pathlib import Path

from verify_agent import load, verify


class Evidence(unittest.TestCase):
    root = Path(__file__).parent / "evidence"

    def test_all_live_runs(self):
        for name in ("quote", "quote-small", "dispatch", "guide"):
            with self.subTest(name=name):
                result = verify(self.root / ("agent-" + name))
                self.assertEqual(result["mode"], "client" if name == "quote-small" else "sampling")
                self.assertGreater(result["task_keys"], 0)

    def test_tampering_cannot_pass(self):
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder) / "case"
            verify(self.root / "agent-dispatch", run)
            cases = [
                ("front/report.json", lambda r: r["foreground"].update(focus_out=1)),
                ("jobs/client.json", lambda r: r["task"].update(maybe_submitted=True)),
                (
                    "jobs/client.json",
                    lambda r: r["task"]["steps"][0].update(display=r["client_display"]),
                ),
                ("jobs/client.json", lambda r: r["task"]["steps"][0].update(execution_ns=0)),
                ("jobs/decisions.json", lambda r: r[0]["decision"].update(command="find")),
                ("jobs/scenario.json", lambda r: r.update(seed="altered")),
            ]
            for name, mutate in cases:
                with self.subTest(name=name):
                    path = run / name
                    original = path.read_bytes()
                    data = load(path)
                    mutate(data)
                    path.write_text(json.dumps(data))
                    with self.assertRaises(ValueError):
                        verify(run)
                    path.write_bytes(original)
            for name in (
                "front/foreground.txt",
                "jobs/notes.png",
                "jobs/corrected.csv",
                "jobs/dispatch.md",
            ):
                with self.subTest(name=name):
                    path = run / name
                    original = path.read_bytes()
                    path.write_bytes(original + b"!")
                    with self.assertRaises(ValueError):
                        verify(run)
                    path.write_bytes(original)
