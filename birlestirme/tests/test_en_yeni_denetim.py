"""AJA-7034: statusCheckRollup must count only the latest result of each check name."""
import copy
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import pr_karar  # noqa: E402

ME = "35493655+karacaismail@users.noreply.github.com"


def settings():
    with open(os.path.join(os.path.dirname(HERE), "kurallar.json"), encoding="utf-8") as fh:
        return copy.deepcopy(json.load(fh)["settings"])


def run(conclusion, started, status="COMPLETED", name="Lint, typecheck ve birim testleri", workflow="CI"):
    return {"__typename": "CheckRun", "name": name, "workflowName": workflow, "status": status,
            "conclusion": conclusion, "startedAt": started, "completedAt": started}


def pull(checks):
    return {
        "repo": "atonota/corecore-web", "number": 33, "head": "3510077", "is_draft": False,
        "mergeable": "MERGEABLE", "merge_state": "CLEAN", "labels": ["auto-merge"], "checks": checks,
        "paths": ["src/app.ts"],
        "commits": [{"oid": "3510077aaa", "message": "Bir iş", "author_emails": [ME],
                     "committed_at": "2026-12-01T10:00:00Z"}],
        "approval_labelled_at": "2026-12-01T12:00:00Z", "propr_verdict": "ready",
    }


OLD_CANCELLED = run("CANCELLED", "2026-12-01T10:01:00Z")
NEW_GREEN = run("SUCCESS", "2026-12-01T10:05:00Z")


class LatestCheckOnly(unittest.TestCase):
    def decide(self, checks):
        return pr_karar.decide(pull(checks), settings())

    def test_cancelled_old_run_with_newer_green_run_is_not_red(self):
        for checks in ([OLD_CANCELLED, NEW_GREEN], [NEW_GREEN, OLD_CANCELLED]):
            self.assertNotEqual(self.decide(checks)["rule"], "K-03")

    def test_single_cancelled_run_stays_red(self):
        result = self.decide([OLD_CANCELLED])
        self.assertEqual(result["rule"], "K-03")
        self.assertEqual(result["checks"], ["Lint, typecheck ve birim testleri"])

    def test_newer_cancelled_run_after_green_stays_red(self):
        newer_cancelled = run("CANCELLED", "2026-12-01T10:09:00Z")
        self.assertEqual(self.decide([NEW_GREEN, newer_cancelled])["rule"], "K-03")

    def test_newer_running_run_waits(self):
        running = run("", "2026-12-01T10:09:00Z", status="IN_PROGRESS")
        self.assertEqual(self.decide([OLD_CANCELLED, running])["rule"], "K-04")

    def test_same_name_in_other_workflow_is_a_different_check(self):
        other = run("CANCELLED", "2026-12-01T10:01:00Z", workflow="Gece")
        self.assertEqual(self.decide([other, NEW_GREEN])["rule"], "K-03")

    def test_missing_start_time_keeps_every_result(self):
        unknown = dict(OLD_CANCELLED, startedAt=None)
        self.assertEqual(self.decide([unknown, NEW_GREEN])["rule"], "K-03")

    def test_latest_checks_keeps_order_and_drops_only_older_runs(self):
        other = run("SUCCESS", "2026-12-01T10:00:00Z", name="kimlik-denetimi")
        self.assertEqual(pr_karar.latest_checks([OLD_CANCELLED, other, NEW_GREEN]), [other, NEW_GREEN])


if __name__ == "__main__":
    unittest.main()
