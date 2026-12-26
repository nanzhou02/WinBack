"""Negative controls for the desktop measurements. These never start a GUI."""

import copy
import json
import unittest

from verify_windows import EVIDENCE, PACKAGES, check_takeover, verify, verify_job
from windows_lab.checks import CLASSIC, CORE, COUNTERS, WEIXIN_CLICK, check, check_foreground


class WindowsEvidence(unittest.TestCase):
    def setUp(self):
        self.job = json.loads((EVIDENCE / "core-switching.json").read_text(encoding="utf-8"))

    def test_real_jobs(self):
        groups = verify()
        facts = groups["baseline"]
        self.assertEqual(facts["jobs"], 6)
        self.assertEqual(facts["cases"], 18)
        self.assertEqual(facts["separate_takeover_checks"], 4)
        self.assertEqual(facts["submissions"], 28)
        self.assertGreater(facts["task_keys"], 0)
        navigation = groups["weixin42"]
        self.assertEqual(navigation["jobs"], 2)
        self.assertEqual(navigation["submissions"], 12)
        self.assertGreater(navigation["task_clicks"], 0)
        self.assertEqual(navigation["click_up"], navigation["click_attempts"])
        self.assertEqual(groups["core_regression"]["cases"], 4)
        self.assertEqual(groups["core_regression"]["submissions"], 11)

    def test_weixin_negative_controls_and_mouse_delivery_are_mandatory(self):
        rec = json.loads((EVIDENCE / "weixin42-switching.json").read_text(encoding="utf-8"))
        row = rec["results"][0]
        for field in row["user_control"]:
            guards = row["user_control"] | {field: False}
            with self.subTest(field=field), self.assertRaises(ValueError):
                check(row | dict(user_control=guards), True)
        for update in (
            dict(wrong_clicks=1),
            dict(task_clicks=0),
            dict(click_down=0),
            dict(click_up=0),
            dict(click_attempts=0),
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                check(row | dict(foreground=row["foreground"] | update), True)
        for update in (
            dict(route="uia"),
            dict(pages=["proxy", "login"] * 2),
            dict(pages=["login"] * 6),
            dict(denied=[]),
            dict(replay_blocked=False),
            dict(goal_verified=False),
            dict(providers=["LegacyIAccessible.DoDefaultAction"] * 6),
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                check(row | update, True)
        for token in ("4.2.2.13", "signature=Valid", "Qt51514QWindowIcon"):
            setup = [s.replace(token, "unknown") for s in rec["setup"]]
            with self.subTest(token=token), self.assertRaises(ValueError):
                verify_job(rec | dict(setup=setup), WEIXIN_CLICK, True)

    def test_takeover_requires_real_focus_change_and_denial(self):
        rec = json.loads((EVIDENCE / "takeover.json").read_text(encoding="utf-8"))
        for key in ("execution_blocked", "replay_blocked", "native_blocked", "original_unchanged"):
            bad = copy.deepcopy(rec)
            bad["results"][0][key] = False
            with self.subTest(field=key), self.assertRaises(ValueError):
                check_takeover(bad)
        rec["results"][0]["foreground"] = self.job["results"][0]["foreground"]
        with self.assertRaises(ValueError):
            check_takeover(rec)

    def test_fail_on_one_bad_sample_even_if_summary_claims_success(self):
        f = self.job["results"][0]["foreground"]
        for name in COUNTERS:
            with self.subTest(field=name), self.assertRaises(ValueError):
                check_foreground(dict(f, **{name: 1}), True)

    def test_fail_without_overlap_or_exact_input(self):
        f = self.job["results"][0]["foreground"]
        for update in (
            dict(task_keys=0),
            dict(task_switches=0),
            dict(task_samples=0),
            dict(task_ms=0),
            dict(marker_pastes=0),
            dict(received=f["sent"] - 1),
            dict(key_events=f["key_events"] - 1),
            dict(switching=False),
            dict(exact=False),
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                check_foreground(f | update, True)

    def test_click_and_missing_effect_not_enough(self):
        for update in (
            dict(response=False),
            dict(form_controls=False),
            dict(readback=False),
            dict(submissions=["set", "click"]),
            dict(providers=["UIAutomation"]),
            dict(route="child-image"),
            dict(outcome="observed"),
        ):
            altered = copy.deepcopy(self.job)
            row = next(r for r in altered["results"] if r["app"] == "chrome")
            row.update(update)
            with self.subTest(update=update), self.assertRaises(ValueError):
                verify_job(altered, CORE, True)

    def test_missing_case_or_wrong_desktop(self):
        for update in (dict(results=self.job["results"][:-1]), dict(setup=[])):
            with self.assertRaises(ValueError):
                verify_job(self.job | update, CORE, True)

    def test_classic_denial_requires_attempt_and_both_guards(self):
        record = json.loads((EVIDENCE / "classic-fixed.json").read_text(encoding="utf-8"))
        for marker in ("requested-write=True", "signature=Valid"):
            setup = [s for s in record["setup"] if marker not in s]
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                verify_job(record | dict(setup=setup), CLASSIC, False)
        setup = [s.replace(PACKAGES["WeChatClassic.exe"], "F" * 64) for s in record["setup"]]
        with self.assertRaises(ValueError):
            verify_job(record | dict(setup=setup), CLASSIC, False)
        for update in (dict(can_act=True), dict(write_blocked=False), dict(submissions=["click"])):
            with self.subTest(update=update), self.assertRaises(ValueError):
                check(record["results"][0] | update, False)

    def test_historic_focus_regressions_rejected(self):
        records = json.loads((EVIDENCE / "focus-loss.json").read_text(encoding="utf-8"))
        losses = [row for job in records for row in job["results"]]
        self.assertTrue(
            {"chrome", "demo", "wechat", "wechat-classic"} <= {r["app"] for r in losses}
        )
        for row in losses:
            flags = row["foreground"]
            self.assertFalse(flags["clean"])
            self.assertGreater(flags["lost_focus"], 0)
            with self.subTest(app=row["app"]), self.assertRaises(ValueError):
                # Inject the observed counters even if the summary was incorrectly marked clean.
                f = self.job["results"][0]["foreground"]
                check_foreground(f | flags | dict(clean=True), True)

    def test_no_unverified_writes_or_viewer_changes(self):
        apps = json.loads((EVIDENCE / "apps-fixed.json").read_text(encoding="utf-8"))
        for row in apps["results"]:
            changes = (
                [dict(checks_passed=2), dict(submissions=["click"]), dict(can_act=True)]
                if row["app"] == "wechat"
                else [
                    dict(file_unchanged=False),
                    dict(native_marker="unavailable", ocr_marker=False),
                    dict(view_selected=False),
                    dict(viewer_banner=False),
                ]
            )
            for update in changes:
                with self.subTest(app=row["app"], update=update), self.assertRaises(ValueError):
                    check(row | update, False)
