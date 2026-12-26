"""Offline controls for the human/agent test relay and evidence reader."""

import copy
import json
import unittest

import verify_windows_agent as lab
from windows_lab.review import validate


class ReviewSafety(unittest.TestCase):
    def test_only_one_current_non_executable_choice(self):
        nonce = "WB-432-1-" + "3" * 20
        tree = "f" * 40

        def decision(value, commit_tree=tree):
            commit = {"tree": {"sha": commit_tree}, "message": value}
            return validate(commit, tree=tree, prompt=nonce, choices=["fill", "apply"])

        self.assertEqual(decision(nonce + " fill\n"), "fill")
        self.assertEqual(decision(nonce + " stop"), "stop")
        self.assertIsNone(decision(nonce + " fill", "a" * 40))
        for value in ("", "execute", "approve", "apply;run", "fill\napply", "fill arbitrary"):
            self.assertIsNone(decision(nonce + " " + value))
        self.assertIsNone(decision(nonce.replace("-1-", "-2-") + " apply"))

    def test_archived_decisions_and_rechecks(self):
        for suite, expected in lab.SUITES.items():
            with self.subTest(suite=suite):
                report = json.loads((lab.ARCHIVE / f"{suite}.json").read_text(encoding="utf-8"))
                rows = lab.verify(report, expected)
                self.assertEqual(len(rows), len(expected))

    def test_bad_evidence_refused(self):
        cases = json.loads((lab.ARCHIVE / "forms.json").read_text(encoding="utf-8"))
        for test in (
            "foreground",
            "replay",
            "no-overlap",
            "field",
            "probe",
            "receipt",
            "cancel",
            "decision",
            "wrong-app",
            "result",
            "click",
            "choice",
        ):
            with self.subTest(test=test):
                data = copy.deepcopy(cases)
                chrome, demo = data["results"]
                if test == "foreground":
                    chrome["foreground"]["lost_focus"] = 1
                elif test == "replay":
                    chrome["events"].insert(10, chrome["events"][9])
                elif test == "no-overlap":
                    event = chrome["events"][9]
                    event["after"] = event["before"]
                elif test == "field":
                    chrome["views"][0].append({"name": "other", "role": "text", "enabled": True})
                elif test == "probe":
                    chrome["events"][2]["ok"] = False
                elif test == "receipt":
                    chrome["views"][-1][-1]["text"] = "Confirmed WB-17-中文 #2"
                elif test == "cancel":
                    demo["cancelled"] = False
                elif test == "decision":
                    demo["decisions"][0]["response"] = chrome["decisions"][0]["response"]
                elif test == "wrong-app":
                    data["results"][1] = copy.deepcopy(chrome)
                elif test == "result":
                    chrome["actions"][0]["proof"]["passed"] = False
                elif test == "click":
                    demo["foreground"]["click_down"] += 1
                elif test == "choice":
                    chrome["decisions"][0]["choice"] = "apply"
                with self.assertRaises(ValueError):
                    lab.verify(data, {"demo", "chrome"})
