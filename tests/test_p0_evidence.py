"""Recompute the new P0 results and check that forged success is rejected."""

import json
import tempfile
import unittest
from pathlib import Path

import verify_agent
import verify_p0
from verify_live import load


class ReleaseEvidence(unittest.TestCase):
    root = Path(__file__).parent / "evidence"

    def test_stationary_and_moving(self):
        for name in ("stationary", "moving"):
            with self.subTest(name=name):
                run = verify_p0.verify(self.root / ("p0-" + name))
                self.assertEqual(run["moving"], name == "moving")
                self.assertEqual(run["switches"], 20)
                self.assertGreater(run["task_keys"], 0)
                self.assertEqual(run["actions"], 34)

    def test_live_quote_separate_from_replayed_scenarios(self):
        live = verify_agent.verify(self.root / "p0-quote")
        self.assertEqual(live["mode"], "sampling")
        self.assertEqual(live["outcomes"]["due"], 1071)
        self.assertEqual(live["turns"], 7)
        for name in ("dispatch", "guide", "quote", "quote-small"):
            with self.subTest(name=name):
                replay = verify_agent.verify(self.root / ("p0-replay-" + name))
                self.assertIn(replay["mode"], ("replay", "replay-client"))
                self.assertGreater(replay["task_keys"], 0)

    def test_no_false_success_if_evidence_is_altered(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "copy"
            verify_p0.verify(self.root / "p0-moving", run)
            path = run / "findings.json"
            original = path.read_bytes()
            for name, mutate in (
                ("noop", lambda t: t["steps"][0].update(observed_change=True)),
                ("delayed", lambda t: t["read"].update(text="Loaded 17 / 2")),
                ("read_only", lambda t: t.update(read="库存 71 件\n")),
                ("switch", lambda t: t["trace"][4].update(value="")),
                ("checked_export", lambda t: t.update(blocked_text="总计 17 件\n")),
                ("unchecked_export", lambda t: t.update(state="complete")),
                ("long_text", lambda t: t.update(chunks=[10000])),
            ):
                with self.subTest(name=name):
                    evidence = load(path)
                    mutate(evidence["cases"][name])
                    path.write_text(json.dumps(evidence), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        verify_p0.verify(run)
                    path.write_bytes(original)
            (run / "stock.md").write_bytes("总计 71 件\n".encode())
            with self.assertRaisesRegex(ValueError, "wrong inventory"):
                verify_p0.verify(run)

    def test_checks_stop_tampered_claim(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "copy"
            verify_agent.verify(self.root / "p0-quote", run)
            path = run / "jobs/client.json"
            client = load(path)
            client["task"]["verification"]["results"][0]["passed"] = False
            path.write_text(json.dumps(client), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "declared checks"):
                verify_agent.verify(run)

    def test_switched_editor_and_clipboard_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / "copy"
            result = verify_agent.verify(self.root / "p0-switching", run)
            self.assertEqual(result["mode"], "replay-client")
            self.assertEqual(result["pastes"], result["switches"])
            self.assertGreaterEqual(result["concurrent_switches"], 2)
            records = run / "front/switches.csv"
            original = records.read_bytes()
            rows = original.decode().splitlines()
            first = rows[1].split(",")
            first[4] = "77"
            rows[1] = ",".join(first)
            records.write_bytes("\n".join(rows).encode())
            with self.assertRaisesRegex(ValueError, "clipboard owner"):
                verify_agent.verify(run)
            records.write_bytes(original)
            path = run / "front/peer.txt"
            path.write_bytes(path.read_bytes().replace("甲方".encode(), "乙方".encode()))
            with self.assertRaisesRegex(ValueError, "Chinese paste"):
                verify_agent.verify(run)
