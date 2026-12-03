#!/usr/bin/env python3
"""K-21 waits while ProPR runs an Ultrafix loop on a pull request (AJA-4018).

ProPR puts the `ultrafix` label on the pull request while the loop runs. During the loop
only ProPR commits to the branch (U-4). So the script must not tell anyone to update the
branch, fix a check or rewrite a commit. No network is used.

Run: python3 -I -m unittest discover -s birlestirme/tests
"""
import copy
import json
import re
import os
import sys
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import pr_karar  # noqa: E402

ME = "35493655+karacaismail@users.noreply.github.com"
GREEN = [{"name": "build-and-test", "conclusion": "SUCCESS", "status": "COMPLETED"}]
RED = [{"name": "build-and-test", "conclusion": "FAILURE", "status": "COMPLETED"}]
IDENTITY_AUDIT_VERSION = "1.2.1"


def rule_file():
    with open(os.path.join(ROOT, "kurallar.json"), encoding="utf-8") as fh:
        return json.load(fh)


def rule_text():
    with open(os.path.join(ROOT, "kurallar.md"), encoding="utf-8") as fh:
        return fh.read()


def settings():
    return copy.deepcopy(rule_file()["settings"])


def pull(**override):
    pr = {
        "repo": "atonota/corecore", "number": 7, "head": "abc123", "base": "main", "is_draft": False,
        "mergeable": "MERGEABLE", "merge_state": "CLEAN", "labels": ["ultrafix"], "checks": GREEN,
        "paths": ["apps/x/y.py"],
        "commits": [{"oid": "1111111122", "message": "Bir iş", "author_emails": [ME],
                     "committed_at": "2026-11-28T10:00:00Z"}],
        "approval_labelled_at": None, "propr_verdict": None,
    }
    pr.update(override)
    return pr


def decide(main_ci_red=False, **override):
    return pr_karar.decide(pull(**override), settings(), main_ci_red=main_ci_red)


class UltrafixWaits(unittest.TestCase):
    def assertWaits(self, result):
        self.assertEqual(result["rule"], "K-21")
        self.assertIn("Ultrafix sürüyor, beklenir.", result["action"])
        self.assertEqual(result["owner"], "Kimse")
        # U-4: nobody updates the branch during the loop.
        self.assertNotIn("git merge", result["action"])
        self.assertNotIn("command", result)

    def test_open_pull_request_with_the_label_waits(self):
        self.assertWaits(decide())

    def test_text_names_who_commits_and_how_the_loop_is_stopped(self):
        action = decide()["action"]
        self.assertIn("Dala yalnız ProPR commit atar.", action)
        self.assertIn("Committer döngüyü durdurmak için `ultrafix` etiketini kaldırır.", action)

    def test_loop_wins_over_every_rule_that_would_touch_the_branch(self):
        ultrafix_commit = {"oid": "2222222233", "message": "Düzeltme\n\nModel: Claude Opus 5.5",
                           "author_emails": [ME], "committed_at": "2026-11-30T10:00:00Z"}
        cases = {
            "K-02 çakışma": dict(mergeable="CONFLICTING", merge_state="DIRTY"),
            "K-03 kırmızı denetim": dict(checks=RED),
            "K-04 süren denetim": dict(checks=[{"name": "build-and-test", "conclusion": None, "status": "IN_PROGRESS"}]),
            "K-05 eski dal": dict(merge_state="BEHIND"),
            "K-05 denetimsiz dal": dict(checks=[]),
            "K-06 bilinmeyen durum": dict(merge_state="UNKNOWN", mergeable="UNKNOWN"),
            "K-07 Model satırı": dict(commits=[ultrafix_commit]),
            "K-18 kayıt yok": dict(committer_acceptance="unknown"),
            "K-10 kabul yok": dict(committer_acceptance="regular"),
        }
        for name, override in cases.items():
            with self.subTest(name):
                self.assertWaits(decide(**override))

    def assertRemoval(self, result, reason):
        self.assertEqual((result["rule"], result["owner"]), ("K-21", "Committer"))
        self.assertIn(reason, result["action"])
        self.assertIn("Committer `ultrafix` etiketini kaldırır.", result["action"])
        self.assertNotIn("command", result)

    def test_risky_path_requires_removal_even_with_secops_approval(self):
        paths = ["birlestirme/pr_karar.py"]
        result = decide(paths=paths, labels=["ultrafix", "secops-onay"], secops_at_head=True)
        self.assertRemoval(result, "U-3")
        self.assertEqual(result["paths"], paths)

    def test_without_ultrafix_the_same_path_requires_secops(self):
        result = decide(paths=["birlestirme/pr_karar.py"], labels=["secops-onay"], secops_at_head=False)
        self.assertEqual((result["rule"], result["owner"]), ("K-09", "SecOps"))

    def test_stale_label_requires_removal_at_the_configured_limit(self):
        config = settings()
        config["ultrafix_max_age_hours"] = 2
        pr = pull(ultrafix_labelled_at="2026-11-30T10:00:00Z")
        with patch.object(pr_karar.time, "time", return_value=1796040000):
            self.assertRemoval(pr_karar.decide(pr, config), "süre sınırına ulaştı")
        with patch.object(pr_karar.time, "time", return_value=1796039999):
            self.assertWaits(pr_karar.decide(pr, config))

    def test_repository_settings_limit_ultrafix_to_six_hours(self):
        pr = pull(ultrafix_labelled_at="2026-11-30T10:00:00Z")
        six_hour_mark = 1796054400  # 2026-11-30 16:00:00 UTC
        config = settings()

        with patch.object(pr_karar.time, "time", return_value=six_hour_mark - 1):
            self.assertWaits(pr_karar.decide(pr, config))
        for now in (six_hour_mark, six_hour_mark + 1):
            with self.subTest(now=now):
                with patch.object(pr_karar.time, "time", return_value=now):
                    self.assertRemoval(pr_karar.decide(pr, config), "süre sınırına ulaştı")
        self.assertIs(type(config["ultrafix_max_age_hours"]), int)
        self.assertEqual(config["ultrafix_max_age_hours"], 6)

    def test_missing_or_invalid_timestamp_keeps_waiting(self):
        config = settings()
        config["ultrafix_max_age_hours"] = 2
        for value in (None, "invalid", "2026-11-30T10:00:00"):
            with self.subTest(value=value):
                self.assertWaits(pr_karar.decide(pull(ultrafix_labelled_at=value), config))

    def test_label_history_uses_latest_application_across_pages(self):
        pages = [[{"event": "labeled", "label": {"name": "ultrafix"}, "created_at": "2026-11-30T08:00:00Z"}],
                 [{"event": "labeled", "label": {"name": "ultrafix"}, "created_at": "2026-11-30T10:00:00Z"}]]
        with patch.object(pr_karar, "gh", return_value=pages):
            self.assertEqual(pr_karar.label_time("atonota/corecore", 7, "ultrafix"), "2026-11-30T10:00:00Z")

    def test_normalize_reads_the_label_time_only_when_the_limit_is_set(self):
        raw = {"number": 7, "title": "Bir iş", "headRefOid": "abc123", "isDraft": False,
               "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", "labels": [{"name": "ultrafix"}]}
        config = settings()
        repo = "atonota/corecore"
        timestamp = "2026-11-30T10:00:00Z"
        with patch.object(pr_karar, "gh", side_effect=lambda command, *args: raw if command == "pr" else []):
            with patch.object(pr_karar, "label_time", return_value=timestamp) as read_label:
                config["ultrafix_max_age_hours"] = None
                pr_karar.normalize(repo, raw, config, None)
                read_label.assert_not_called()
                config["ultrafix_max_age_hours"] = 2
                pr = pr_karar.normalize(repo, raw, config, None)
                read_label.assert_called_once_with(repo, 7, "ultrafix")
                self.assertEqual(pr["ultrafix_labelled_at"], timestamp)
                read_label.side_effect = SystemExit("GitHub erişilemiyor")
                pr = pr_karar.normalize(repo, raw, config, None)
                self.assertIsNone(pr["ultrafix_labelled_at"])

    def test_loop_waits_while_the_target_branch_is_red(self):
        self.assertWaits(decide(main_ci_red=True))
        self.assertWaits(decide(main_ci_red=True, forward_fix={"behind": True, "strict": True}))

    def test_approval_label_does_not_merge_during_the_loop(self):
        self.assertWaits(decide(labels=["auto-merge", "ultrafix"],
                                approval_labelled_at="2026-11-28T12:00:00Z", propr_verdict="ready"))

    def test_merged_closed_and_draft_come_first(self):
        self.assertEqual(decide(state="MERGED", merge_commit="abc")["rule"], "K-19")
        self.assertEqual(decide(state="CLOSED")["rule"], "K-19")
        self.assertEqual(decide(is_draft=True)["rule"], "K-01")

    def test_without_the_label_nothing_changes(self):
        for override in (dict(labels=[]), dict(labels=["auto-merge"]), dict(labels=["Ultrafix"]),
                         dict(labels=["ultrafix-bitti"])):
            with self.subTest(override):
                self.assertNotEqual(decide(**override)["rule"], "K-21")
        self.assertEqual(decide(labels=[], checks=RED)["rule"], "K-03")

    def test_label_means_nothing_in_a_repository_outside_propr(self):
        # Only ProPR runs the loop. Elsewhere the label must not park a pull request forever.
        result = decide(repo="karacaismail/metaops", checks=RED)
        self.assertEqual(result["rule"], "K-03")

    def test_label_name_comes_from_the_rule_file(self):
        self.assertEqual(settings()["ultrafix_label"], "ultrafix")
        changed = settings()
        changed["ultrafix_label"] = "baska-etiket"
        self.assertNotEqual(pr_karar.decide(pull(), changed)["rule"], "K-21")
        self.assertEqual(pr_karar.decide(pull(labels=["baska-etiket"]), changed)["rule"], "K-21")

    def test_decision_never_asks_the_user(self):
        result = decide()
        text = (result["action"] + " " + result["owner"]).lower()
        for word in ("kullanıcı", "müşteri", "sor"):
            self.assertNotIn(word, text)


class UltrafixRuleFiles(unittest.TestCase):
    def test_decision_table_lists_k21_after_k19_and_k01(self):
        rules = rule_file()["decision_table"]["rules"]
        self.assertEqual([rule["id"] for rule in rules[:4]], ["K-20", "K-19", "K-01", "K-21"])
        k21 = rules[3]
        self.assertEqual(k21["owner"], "none")
        self.assertIn("`ultrafix` etiketi", " ".join(k21["conditions"]))
        text = rule_text()
        self.assertLess(text.index("### K-01"), text.index("### K-21"))
        self.assertLess(text.index("### K-21"), text.index("### K-02"))

    def test_both_files_hold_u1_to_u8(self):
        rules = rule_file()["ultrafix_rules"]["items"]
        self.assertEqual([rule["id"] for rule in rules], ["U-%d" % n for n in range(1, 9)])
        text = rule_text()
        for rule in rules:
            with self.subTest(rule["id"]):
                self.assertTrue(rule["title"].strip())
                self.assertIn("### %s. %s" % (rule["id"], rule["title"]), text)
                lines = [line for part in rule["parts"] for line in [part.get("text"), *part.get("items", [])] if line]
                self.assertTrue(lines)
                for line in lines:
                    self.assertIn(line, text)

    def test_only_the_committer_starts_the_loop(self):
        u1 = rule_file()["ultrafix_rules"]["items"][0]
        self.assertIn("`/ultrafix` yorumunu yalnız PR'ın takımındaki Committer yazar.", json.dumps(u1, ensure_ascii=False))

    def test_t11_names_the_u7_exception_in_both_files(self):
        t11 = next(rule for rule in rule_file()["derived_rules"]["items"] if rule["id"] == "T-11")
        self.assertIn("Kimse PR yorumuyla ProPR'dan kod değişikliği istemez.", t11["text"])
        self.assertIn("Tek istisna U-7 kuralıdır.", t11["text"])
        self.assertIn("`/fix` yorumu yazılmaz.", t11["text"])
        self.assertIn(t11["text"], rule_text())

    def test_roles_follow_the_exception(self):
        roles = {role["id"]: role for role in rule_file()["roles"]}
        self.assertTrue(any("/ultrafix" in line for line in roles["committer"]["does"]))
        self.assertTrue(any("Ultrafix" in line for line in roles["propr"]["does"]))
        self.assertTrue(any("Ultrafix" in line for line in roles["propr"]["never"]
                            if "PR yorumuyla" in line))

    def test_version_and_history(self):
        rules, text = rule_file(), rule_text()
        version = rules["meta"]["version"]
        self.assertIn("Belgenin sürümü %s." % version, text)
        changes = rules["meta"]["changes"]
        self.assertRegex(changes[-1], r"^" + re.escape(version) + r"[: ]")
        for release, issue in (
            (IDENTITY_AUDIT_VERSION, "AJA-3259"),
            ("1.2.2", "AJA-4045"),
            ("1.2.3", "AJA-4128"),
            ("1.2.4", "AJA-3794"),
        ):
            self.assertTrue(any(note.startswith(release) and issue in note for note in changes))
        notes = [note for note in changes if "AJA-4018" in note]
        self.assertEqual(len(notes), 1)
        self.assertTrue(notes[0].startswith("1.2.0 (AJA-4018):"))
        history = text.split("## Sürüm geçmişi", 1)[1]
        self.assertIn("- " + notes[0], history)
        start = next(i for i, note in enumerate(changes) if note.startswith(IDENTITY_AUDIT_VERSION + ":"))
        recent_changes = ["- " + note for note in changes[start:]]
        self.assertEqual(history.strip().splitlines()[-len(recent_changes):], recent_changes)


if __name__ == "__main__":
    unittest.main()
