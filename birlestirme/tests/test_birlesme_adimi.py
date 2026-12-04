#!/usr/bin/env python3
"""The merge is one step for the Committer (AJA-6318, AJA-6303 T-3, T-4, T-7).

Run: python3 -I -m unittest discover -s birlestirme/tests
"""
import contextlib
import io
import json
import os
import unittest
from unittest.mock import patch

from test_pr_karar import pr_karar, pull, settings

RULES_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MERGE_RULES = ("K-13", "K-14", "K-15")

# Each step must name the work it does, in this order.
STEP_MARKERS = (
    "git merge origin/",
    "gh pr checks",
    "birleştirir",
    "CI sonucunu denetler",
    "sürüm notu",
)


def merge_decisions():
    """One decision for each merge rule."""
    return {
        "K-13": pr_karar.decide(pull(), settings(propr_merge_access="ready")),
        "K-14": pr_karar.decide(pull(repo="metafrappe/safeboard", propr_verdict=None), settings()),
        "K-15": pr_karar.decide(pull(), settings(propr_merge_access="pending")),
    }


class OneMergeStep(unittest.TestCase):
    def test_every_merge_rule_is_one_step_owned_by_the_committer(self):
        for rule, result in merge_decisions().items():
            with self.subTest(rule=rule):
                self.assertEqual(result["rule"], rule)
                self.assertEqual(result["owner"], "Committer")
                self.assertIsInstance(result.get("steps"), list)

    def test_step_has_the_five_tasks_in_order(self):
        for rule, result in merge_decisions().items():
            with self.subTest(rule=rule):
                steps = result["steps"]
                self.assertEqual(len(steps), 5)
                for step, marker in zip(steps, STEP_MARKERS):
                    self.assertIn(marker, step)
                    self.assertTrue(step.startswith("Committer "), step)

    def test_steps_name_the_target_branch_and_pull_request(self):
        result = pr_karar.decide(pull(base="backend"), settings(propr_merge_access="pending"))
        self.assertEqual(result["rule"], "K-15")
        self.assertIn("git merge origin/backend", result["steps"][0])
        self.assertIn("gh pr checks 7 --repo atonota/corecore --watch --fail-fast", result["steps"][1])
        self.assertIn("backend", result["steps"][3])

    def test_gh_merge_step_uses_the_merge_command(self):
        result = merge_decisions()["K-14"]
        self.assertIn("gh pr merge 7 -R metafrappe/safeboard --merge --match-head-commit", result["steps"][2])
        # The existing command field stays for the tools that read it (PR #71).
        self.assertEqual(result["command"], "gh pr merge 7 -R metafrappe/safeboard --merge --match-head-commit abc123")

    def test_propr_merge_step_names_propr(self):
        self.assertIn("ProPR", merge_decisions()["K-13"]["steps"][2])

    def test_old_action_text_is_kept(self):
        decisions = merge_decisions()
        self.assertTrue(decisions["K-13"]["action"].startswith("Committer birleştirmeyi ProPR'a yaptırır."))
        self.assertTrue(decisions["K-14"]["action"].startswith("Committer PR'ı gh ile birleştirir."))
        self.assertTrue(decisions["K-15"]["action"].startswith("Committer PR'ı gh ile birleştirir."))

    def test_report_prints_the_steps_in_order(self):
        result = merge_decisions()["K-15"]
        result.update({"repo": "atonota/corecore", "number": 7, "title": "Bir iş"})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            pr_karar.report([result], as_json=False)
        text = out.getvalue()
        positions = [text.index("    %d. Committer" % n) for n in range(1, 6)]
        self.assertEqual(positions, sorted(positions))


class NoSeparateStepAfterMerge(unittest.TestCase):
    def test_merged_pull_request_has_no_work(self):
        result = pr_karar.decide({"number": 7, "title": "Bir iş", "state": "MERGED",
                                  "merge_commit": "c" * 40}, settings())
        self.assertEqual(result["rule"], "K-19")
        self.assertEqual(result["owner"], "Kimse")
        self.assertNotIn("steps", result)
        for word in ("sürüm notu", "CI"):
            self.assertNotIn(word, result["action"])

    def test_no_decision_names_release_note_or_main_ci_outside_the_merge_step(self):
        source = open(os.path.join(RULES_DIR, "pr_karar.py"), encoding="utf-8").read()
        self.assertEqual(source.count("sürüm notu"), 1)

    def test_only_merge_rules_carry_steps(self):
        others = [
            pull(is_draft=True),
            pull(mergeable="CONFLICTING", merge_state="DIRTY"),
            pull(labels=[], approval_labelled_at=None, propr_verdict=None),
        ]
        for pr in others:
            result = pr_karar.decide(pr, settings())
            with self.subTest(rule=result["rule"]):
                self.assertNotIn(result["rule"], MERGE_RULES)
                self.assertNotIn("steps", result)


class AuthorCannotAcceptOwnPullRequest(unittest.TestCase):
    """The author's own PR-KABUL is not acceptance. test_v110 also covers the same team."""

    def test_author_vote_does_not_reach_the_merge_step(self):
        import test_v110
        helper = test_v110.CommitterAcceptance("test_ac01_other_team_approves_current_head")
        result = helper.decide([test_v110.comment("a1", "PR-YAZAR"), test_v110.comment("a1", "PR-KABUL")])
        self.assertEqual(result["rule"], "K-10")
        self.assertNotIn("steps", result)


class RuleFiles(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(RULES_DIR, name), encoding="utf-8") as fh:
            return fh.read()

    def test_markdown_describes_the_merge_step_in_order(self):
        text = self.read("kurallar.md")
        self.assertIn("### Birleşme adımı", text)
        section = text.split("### Birleşme adımı", 1)[1].split("\n### ", 1)[0]
        positions = [section.index(marker) for marker in STEP_MARKERS]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("ayrı iş açılmaz", section)

    def test_json_lists_the_same_merge_step(self):
        rules = json.loads(self.read("kurallar.json"))
        steps = rules["merge_step"]["steps"]
        self.assertEqual(len(steps), 5)
        for step, marker in zip(steps, STEP_MARKERS):
            self.assertIn(marker, step)
        self.assertEqual(rules["merge_step"]["rules"], list(MERGE_RULES))

    def test_version_history_names_the_change(self):
        for name in ("kurallar.md", "kurallar.json"):
            with self.subTest(name=name):
                self.assertIn("1.2.7 (AJA-6318)", self.read(name))


SHA_MERGED = "d" * 40
TOOL = "/Users/w6x/Documents/metaops/birlestirme/pr_karar.py"


def product_decision(repo="atonota/corecore", body="Özet\nGereksinim: G-178"):
    return pr_karar.decide(pull(repo=repo, body=body), settings(propr_merge_access="pending"))


class BoardRecordInMergeStep(unittest.TestCase):
    """P-1: the merge step writes the board record of a product PR (AJA-6303 D, AJA-6306)."""

    def test_product_pull_request_writes_the_board_record_in_the_fifth_task(self):
        for repo in ("atonota/corecore", "atonota/corecore-web", "metafrappe/backend"):
            with self.subTest(repo=repo):
                steps = product_decision(repo)["steps"]
                self.assertEqual(len(steps), 5)
                self.assertIn("sürüm notu", steps[4])
                self.assertIn("pano kaydını", steps[4])
                self.assertIn("src/data/task-board.json", steps[4])
                self.assertIn("G-178", steps[4])
                self.assertIn("ayrı iş açılmaz", steps[4])

    def test_done_needs_commit_and_test_file(self):
        step = product_decision()["steps"][4]
        self.assertIn("birleşme commit", step)
        self.assertIn("test dosyası", step)

    def test_every_requirement_line_is_read(self):
        step = product_decision(body="Gereksinim: G-178\nGereksinim: G-12\n")["steps"][4]
        self.assertIn("G-178, G-12", step)

    def test_no_requirement_writes_no_record_and_keeps_the_reason(self):
        step = product_decision(body="Gereksinim: yok, bağımlılık güncellemesi")["steps"][4]
        self.assertIn("Pano kaydı yazılmaz", step)
        self.assertIn("bağımlılık güncellemesi", step)
        self.assertNotIn("task-board.json", step)

    def test_missing_line_is_named_and_counted(self):
        for body in ("", None, "Örnek: Gereksinim: G-178", "Gereksinim: G-178 ek", "Gereksinim: yok"):
            with self.subTest(body=body):
                step = product_decision(body=body)["steps"][4]
                self.assertIn("geçerli \"Gereksinim:\" satırı yok", step)
                self.assertNotIn("task-board.json", step)

    def test_other_repositories_have_no_board_record(self):
        result = pr_karar.decide(pull(repo="metafrappe/safeboard", propr_verdict=None, body="Gereksinim: G-178"), settings())
        self.assertEqual(result["rule"], "K-14")
        self.assertNotIn("pano", result["steps"][4])

    def test_line_format_matches_the_product_check(self):
        read = pr_karar.requirement_line
        self.assertEqual(read("Özet\r\nGereksinim: G-178\r\n"), (["G-178"], None))
        self.assertEqual(read("Gereksinim: yok, bağımlılık güncellemesi"), ([], "bağımlılık güncellemesi"))
        self.assertEqual(read("Gereksinim: G-178 ek"), ([], None))
        self.assertEqual(read("Gereksinim: yok,   "), ([], None))
        self.assertEqual(read(None), ([], None))

    def test_settings_list_the_product_repositories(self):
        rules = json.loads(open(os.path.join(RULES_DIR, "kurallar.json"), encoding="utf-8").read())
        self.assertEqual(rules["settings"]["board_repositories"], ["atonota/corecore", "atonota/corecore-web"])

    def test_github_fields_carry_the_description(self):
        self.assertIn("body", pr_karar.PR_FIELDS.split(","))

    def test_markdown_names_the_board_record(self):
        text = open(os.path.join(RULES_DIR, "kurallar.md"), encoding="utf-8").read()
        section = text.split("### Birleşme adımı", 1)[1].split("\n### ", 1)[0]
        for marker in ("pano kaydını", "atonota/corecore-web", "Gereksinim:", "task-board.json", "ana-ci"):
            self.assertIn(marker, section)
        self.assertIn("1.2.8 (AJA-6318)", text)


def run(conclusion, status="completed"):
    return {"name": "build-and-test", "status": status, "conclusion": conclusion}


class MainCiAfterMerge(unittest.TestCase):
    """The fourth task waits for every check of the merge commit (QA finding, PR #77)."""

    def wait(self, check_rounds, view=None, clock=None):
        view = view or {"state": "MERGED", "mergeCommit": {"oid": SHA_MERGED}, "baseRefName": "main"}
        rounds = iter(check_rounds)
        seen = []

        def checks(repo, sha):
            seen.append(sha)
            return next(rounds)

        ticks = iter(clock or range(0, 10000, 15))
        out = io.StringIO()
        with patch.object(pr_karar, "gh", return_value=view) as github, \
                patch.object(pr_karar, "workflow_runs_pending", return_value=False), \
                patch.object(pr_karar, "commit_checks", side_effect=checks), \
                patch.object(pr_karar.time, "sleep"), \
                patch.object(pr_karar.time, "monotonic", side_effect=lambda: next(ticks)), \
                contextlib.redirect_stdout(out):
            code = pr_karar.main_ci_after_merge("atonota/corecore", 7)
        return code, seen, github, out.getvalue()

    def test_step_runs_the_waiting_command_for_this_pull_request(self):
        step = product_decision()["steps"][3]
        self.assertIn("python3 -I %s ana-ci atonota/corecore --pr 7" % TOOL, step)
        self.assertNotIn("gh run list", step)
        self.assertIn("birleşme commit", step)

    def test_waits_until_every_check_of_the_merge_commit_ends(self):
        code, seen, github, out = self.wait([[], [run(None, "in_progress")], [run("success"), run("skipped")]])
        self.assertEqual(code, 0)
        self.assertEqual(seen, [SHA_MERGED] * 3)
        github.assert_called_once_with("pr", "view", "7", "-R", "atonota/corecore", "--json", "state,mergeCommit,baseRefName")
        self.assertIn(SHA_MERGED[:8], out)

    def test_waits_for_workflow_run_without_a_check(self):
        repo = "atonota/corecore"
        checks = [{"head_sha": SHA_MERGED, **run("success")}]
        view = {"state": "MERGED", "mergeCommit": {"oid": SHA_MERGED}, "baseRefName": "main"}
        for status in ("queued", "pending", "waiting", "requested", "in_progress"):
            with self.subTest(status=status):
                workflows = iter((status, "completed"))

                def github(*args):
                    if args[0] == "pr":
                        return view
                    if args[1] == f"repos/{repo}/actions/runs?head_sha={SHA_MERGED}&per_page=100":
                        return {"total_count": 1, "workflow_runs": [
                            {"head_sha": SHA_MERGED, "status": next(workflows)},
                        ]}
                    if args[1] == f"repos/{repo}/commits/{SHA_MERGED}/check-runs?filter=latest&per_page=100":
                        return {"total_count": 1, "check_runs": checks}
                    if args[1] == f"repos/{repo}/commits/{SHA_MERGED}/status?per_page=100":
                        return {"sha": SHA_MERGED, "total_count": 0, "statuses": []}
                    self.fail(f"Unexpected GitHub call: {args}")

                with patch.object(pr_karar, "gh", side_effect=github), \
                        patch.object(pr_karar.time, "sleep") as sleep, \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(pr_karar.main(["ana-ci", repo, "--pr", "7"]), 0)
                sleep.assert_called_once_with(15)

    def test_red_merge_commit_fails(self):
        code, _, _, out = self.wait([[run(None, "in_progress"), run("failure")]])
        self.assertEqual(code, 1)
        self.assertIn("K-16", out)

    def test_not_merged_is_unknown(self):
        code, seen, _, _ = self.wait([], view={"state": "OPEN", "mergeCommit": None, "baseRefName": "main"})
        self.assertEqual((code, seen), (2, []))

    def test_time_limit_is_unknown(self):
        code, _, _, out = self.wait([[]] * 3, clock=[0, 300, 9999])
        self.assertEqual(code, 2)
        self.assertIn("bitmedi", out)

    def test_command_line_reads_the_pull_request(self):
        with patch.object(pr_karar, "main_ci_after_merge", return_value=0) as waiter:
            self.assertEqual(pr_karar.main(["ana-ci", "atonota/corecore", "--pr", "7"]), 0)
        waiter.assert_called_once_with("atonota/corecore", 7)

    def test_target_branch_reader_keeps_its_name_and_answers(self):
        with patch.object(pr_karar, "gh", return_value={"commit": {"sha": SHA_MERGED}}), \
                patch.object(pr_karar, "commit_checks", return_value=[run("success")]):
            self.assertIs(pr_karar.base_is_red("atonota/corecore"), False)
        with patch.object(pr_karar, "gh", return_value={"commit": {"sha": SHA_MERGED}}), \
                patch.object(pr_karar, "commit_checks", return_value=[run(None, "queued")]):
            self.assertIsNone(pr_karar.base_is_red("atonota/corecore"))


if __name__ == "__main__":
    unittest.main()
