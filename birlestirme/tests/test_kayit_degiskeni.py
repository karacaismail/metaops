#!/usr/bin/env python3
"""K-22: the trusted record variable is missing (AJA-4366).

Without BIRLESTIRME_PR_KAYITLARI the script cannot read the author record.
It must not send the pull request to RTE with K-18. It tells the caller to run again.

Run: python3 -I -m unittest discover -s birlestirme/tests
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import pr_karar  # noqa: E402
from test_pr_karar import pull, settings  # noqa: E402

VARIABLE = "BIRLESTIRME_PR_KAYITLARI"
REPO = "karacaismail/metaops"
HEAD = "a" * 40
PAPERCLIP = {"PAPERCLIP_API_URL": "http://127.0.0.1:3100", "PAPERCLIP_API_KEY": "x",
             "PAPERCLIP_COMPANY_ID": "c"}


def without_variable():
    environment = {k: v for k, v in os.environ.items() if k != VARIABLE}
    return patch.dict(os.environ, {**environment, **PAPERCLIP}, clear=True)


@contextlib.contextmanager
def record_file(record):
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "kayit.json")
        with open(path, "w", encoding="utf-8") as target:
            json.dump(record, target)
        with patch.dict(os.environ, {VARIABLE: path, **PAPERCLIP}):
            yield


RECORD = {f"{REPO}#43": {"author_agent_id": "dev-1", "issue_id": "AJA-4285"}}


class Evidence(unittest.TestCase):
    def evidence(self):
        pr = pull(repo=REPO, number=43, head=HEAD)
        with patch.object(pr_karar, "committer_acceptance", return_value="missing") as read:
            return pr_karar.paperclip_evidence(pr, settings()), read

    def test_missing_variable_is_its_own_state(self):
        with without_variable():
            result, read = self.evidence()
        self.assertEqual(result, "no_registry")
        read.assert_not_called()

    def test_empty_variable_counts_as_missing(self):
        with without_variable(), patch.dict(os.environ, {VARIABLE: "  "}):
            result, _ = self.evidence()
        self.assertEqual(result, "no_registry")

    def test_variable_reads_the_record_as_before(self):
        with record_file(RECORD):
            result, read = self.evidence()
        self.assertEqual(result, "missing")
        read.assert_called_once()

    def test_unreadable_record_file_stays_k18(self):
        with without_variable(), patch.dict(os.environ, {VARIABLE: "/yok/kayit.json"}):
            result, _ = self.evidence()
        self.assertEqual(result, "unknown")


class Decision(unittest.TestCase):
    def test_k22_names_the_variable_and_stays_with_the_caller(self):
        result = pr_karar.decide(pull(committer_acceptance="no_registry", labels=[]), settings())
        self.assertEqual(result["rule"], "K-22")
        self.assertNotIn("RTE", result["owner"])
        self.assertIn(VARIABLE, result["action"])
        self.assertIn("yeniden", result["action"])

    def test_unknown_record_still_goes_to_rte(self):
        result = pr_karar.decide(pull(committer_acceptance="unknown", labels=[]), settings())
        self.assertEqual((result["rule"], result["owner"]), ("K-18", "Team SAFe RTE"))

    def test_rule_file_lists_k22_before_k10(self):
        with open(os.path.join(os.path.dirname(HERE), "kurallar.json"), encoding="utf-8") as fh:
            rules = [r["id"] for r in json.load(fh)["decision_table"]["rules"]]
        self.assertIn("K-22", rules)
        self.assertLess(rules.index("K-22"), rules.index("K-10"))
        with open(os.path.join(os.path.dirname(HERE), "kurallar.md"), encoding="utf-8") as fh:
            self.assertIn("### K-22", fh.read())


class MainWithAndWithoutVariable(unittest.TestCase):
    """PR #43: K-18 without the variable, K-10 with it. After the fix: K-22 and K-10."""

    def run_main(self):
        pr = pull(repo=REPO, number=43, head=HEAD, labels=[], title="Nöbet")
        raw = {"number": 43, "mergeStateStatus": "CLEAN", "mergeable": "MERGEABLE"}
        output = io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.object(sys, "argv", ["pr_karar.py", REPO, "--pr", "43", "--json"]))
            for name, value in {
                "gh_token": "", "load_settings": settings(propr_repositories=[]), "normalize": pr,
                "copy_status": {"state": "current"}, "base_is_red": False, "secops_at_head": False,
                "committer_acceptance": "missing", "gh": raw,
            }.items():
                stack.enter_context(patch.object(pr_karar, name, return_value=value))
            stack.enter_context(contextlib.redirect_stdout(output))
            pr_karar.main()
        return json.loads(output.getvalue())[0]

    def test_without_variable_gives_k22(self):
        with without_variable():
            result = self.run_main()
        self.assertEqual(result["rule"], "K-22")
        self.assertNotEqual(result["owner"], "Team SAFe RTE")

    def test_with_variable_gives_the_old_decision(self):
        with record_file(RECORD):
            result = self.run_main()
        self.assertEqual(result["rule"], "K-10")


if __name__ == "__main__":
    unittest.main()
