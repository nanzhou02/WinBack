"""Tamper with disposable copies only. Keep the checked-in foreground records intact."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from verify_codex import ROOT, trial, verify


class CodexEvidence(unittest.TestCase):
    def test_archive(self):
        summary = verify(ROOT / "evidence")
        self.assertEqual(sum(row["checks"] for row in summary["trials"].values()), 19)
        self.assertEqual(summary["control_pastes"], 104)

    def test_detect_bad_files_and_timeline(self):
        for scenario, file, source, replacement in [
            ("allocation", "jobs/replenishment.md", "966", "967"),
            ("settings", "front/foreground.txt", "user", "xser"),
            ("order", "front/peer.txt", "editor", "editxr"),
            ("order", "jobs/observed.json", "1683", "1684"),
            ("order", "jobs/observed.json", "未发送", "555-0199"),
        ]:
            with self.subTest(file=file, value=replacement), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp) / "trial"
                shutil.copytree(ROOT / "evidence" / ("codex-" + scenario), base)
                path = base / file
                text = path.read_text(encoding="utf-8")
                self.assertIn(source, text)
                path.write_text(text.replace(source, replacement, 1), encoding="utf-8")
                with self.assertRaises(ValueError):
                    trial(scenario, base)

    def test_reject_mixed_displays_replay_unverified_and_changed_skill(self):
        for case in ("display", "replay", "uncertain", "skill", "timing", "result"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp) / "trial"
                shutil.copytree(ROOT / "evidence/codex-order", base)
                path = base / "jobs/client.json"
                data = json.loads(path.read_bytes())
                execute = next(e for e in data["events"] if e["tool"] == "winback_execute")
                if case == "display":
                    data["apps"]["draft"]["display"] = data["client_display"]
                elif case == "replay":
                    data["events"].append(execute)
                elif case == "uncertain":
                    execute["maybe_submitted"] = True
                elif case == "skill":
                    data["skill"]["sha256"] = "0" * 64
                elif case == "timing":
                    execute["end_ns"] = execute["start_ns"]
                else:
                    task = next(e for e in data["events"] if e.get("state") == "complete")
                    task["verification"]["results"][0]["passed"] = False
                path.write_text(json.dumps(data), encoding="utf-8")
                with self.assertRaises(ValueError):
                    trial("order", base)
