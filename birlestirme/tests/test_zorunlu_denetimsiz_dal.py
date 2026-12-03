"""Forward fix on a target branch that has no required check (AJA-3833)."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_pr_karar import pr_karar, pull, settings


HEAD, BASE = "a" * 40, "b" * 40
REPO = "karacaismail/frappesetup"
APP = 15368


def run(name, sha, conclusion="success", status="completed", app=APP):
    return {"name": name, "head_sha": sha, "status": status,
            "conclusion": conclusion, "app": {"id": app}}


def status(context, state):
    """A commit status of the old kind, as the GitHub combined status endpoint returns it."""
    return {"context": context, "state": state}


def github(*, base_runs, head_runs, required=(), head_statuses=()):
    """Answers of the GitHub API for pull request 7 that targets `backend`."""
    root = f"repos/{REPO}"
    return {
        f"{root}/branches/backend": {"commit": {"sha": BASE}, "protection": {
            "enabled": False,
            "required_status_checks": {"checks": [], "contexts": [], "enforcement_level": "off"},
        }},
        f"{root}/compare/{BASE}...{HEAD}": {"behind_by": 0},
        f"{root}/rules/branches/backend": [
            {"type": "required_status_checks", "parameters": {
                "strict_required_status_checks_policy": False,
                "required_status_checks": [{"context": name} for name in required],
            }},
        ] if required else [],
        f"{root}/commits/{BASE}/check-runs?filter=latest&per_page=100": {
            "total_count": len(base_runs), "check_runs": base_runs,
        },
        f"{root}/commits/{HEAD}/check-runs?filter=latest&per_page=100": {
            "total_count": len(head_runs), "check_runs": head_runs,
        },
        f"{root}/commits/{BASE}/status?per_page=100": {"sha": BASE, "total_count": 0, "statuses": []},
        f"{root}/commits/{HEAD}/status?per_page=100": {
            "sha": HEAD, "total_count": len(head_statuses), "statuses": list(head_statuses),
        },
        f"{root}/pulls/7": {"head": {"sha": HEAD}, "base": {"ref": "backend", "sha": BASE},
                            "changed_files": 1},
        f"{root}/pulls/7/files?per_page=100": [
            {"filename": "src/content/docs/index.md", "status": "modified",
             "patch": "@@ -1 +1 @@\n-broken\n+fixed", "additions": 1, "deletions": 1},
        ],
    }


class Evidence:
    """Shared helper: read the forward fix evidence from fake GitHub answers, then decide."""

    def decide(self, *, base_runs, head_runs, aliases=None, required=(), head_statuses=(), **overrides):
        pr = pull(repo=REPO, head=HEAD, base="backend", **overrides)
        endpoints = github(base_runs=base_runs, head_runs=head_runs, required=required,
                           head_statuses=head_statuses)
        with patch.object(pr_karar, "gh", side_effect=lambda _, path, *args: endpoints[path]):
            pr["forward_fix"] = pr_karar.forward_fix_evidence(
                pr, ("scripts/ci/**",), aliases or {})
        return pr_karar.decide(pr, settings(), main_ci_red=True)


class BranchWithoutRequiredCheck(Evidence, unittest.TestCase):
    """The target branch is `backend`. GitHub returns no ruleset and no classic protection."""

    # The failed check carries the same name on the branch and on the pull request.
    SAME_NAME_BASE = [run("comment-language", BASE, "failure"), run("dist", BASE)]
    SAME_NAME_HEAD = [run("comment-language", HEAD), run("build", HEAD)]

    def test_green_forward_fix_gets_a_merge_decision(self):
        result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=self.SAME_NAME_HEAD)
        self.assertEqual(result["rule"], "K-14")
        self.assertIs(result["strict"], False)
        self.assertIn("--match-head-commit " + HEAD, result["command"])

    def test_other_gates_still_apply(self):
        result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=self.SAME_NAME_HEAD, labels=[])
        self.assertEqual(result["rule"], "K-10")

    def test_every_head_check_must_be_green(self):
        for extra in (run("press-ai", HEAD, "failure"),
                      run("press-ai", HEAD, None, status="in_progress"),
                      run("press-ai", HEAD, "cancelled")):
            with self.subTest(extra=extra):
                result = self.decide(base_runs=self.SAME_NAME_BASE,
                                     head_runs=self.SAME_NAME_HEAD + [extra])
                self.assertEqual(result["rule"], "K-16")

    def test_skipped_side_check_does_not_block(self):
        head = self.SAME_NAME_HEAD + [run("visual-baseline", HEAD, "skipped")]
        result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=head)
        self.assertEqual(result["rule"], "K-14")

    def test_failed_check_must_succeed_and_not_be_skipped(self):
        head = [run("comment-language", HEAD, "skipped"), run("build", HEAD)]
        result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=head)
        self.assertEqual(result["rule"], "K-16")

    def test_failed_check_missing_on_head_goes_to_rte(self):
        result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=[run("build", HEAD)])
        self.assertEqual((result["rule"], result["owner"]), ("K-16", "Team SAFe RTE"))

    def test_head_without_checks_is_not_verified(self):
        result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=[], checks=[])
        self.assertEqual(result["rule"], "K-16")

    def test_result_at_another_commit_is_not_verified(self):
        head = [run("comment-language", BASE), run("build", HEAD)]
        result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=head)
        self.assertEqual(result["rule"], "K-16")

    # The real case of 30 November 2026: the branch run names the job "Build and test".
    REAL_BASE = [run("comment-language", BASE, "failure"), run("Build and test", BASE, "failure"),
                 run("Deploy", BASE, "skipped"), run("press-ai", BASE)]
    REAL_HEAD = [run("comment-language", HEAD), run("build-and-test", HEAD), run("press-ai", HEAD)]
    ALIASES = {"Build and test": "build-and-test"}

    def test_different_check_name_without_alias_goes_to_rte(self):
        result = self.decide(base_runs=self.REAL_BASE, head_runs=self.REAL_HEAD)
        self.assertEqual((result["rule"], result["owner"]), ("K-16", "Team SAFe RTE"))

    def test_trusted_alias_matches_the_check_name(self):
        result = self.decide(base_runs=self.REAL_BASE, head_runs=self.REAL_HEAD, aliases=self.ALIASES)
        self.assertEqual(result["rule"], "K-14")

    def test_alias_destination_already_on_base_goes_to_rte(self):
        for competing_check in (run("build-and-test", BASE), run("build-and-test", BASE, app=99)):
            with self.subTest(competing_check=competing_check):
                result = self.decide(base_runs=self.REAL_BASE + [competing_check],
                                     head_runs=self.REAL_HEAD, aliases=self.ALIASES)
                self.assertEqual((result["rule"], result["owner"]), ("K-16", "Team SAFe RTE"))

    def test_aliased_check_must_be_green(self):
        head = [run("comment-language", HEAD), run("build-and-test", HEAD, "failure")]
        result = self.decide(base_runs=self.REAL_BASE, head_runs=head, aliases=self.ALIASES)
        self.assertEqual(result["rule"], "K-16")

    def test_aliased_check_must_come_from_the_same_app(self):
        head = [run("comment-language", HEAD), run("build-and-test", HEAD, app=99)]
        result = self.decide(base_runs=self.REAL_BASE, head_runs=head, aliases=self.ALIASES)
        self.assertEqual((result["rule"], result["owner"]), ("K-16", "Team SAFe RTE"))

    def test_required_check_keeps_the_old_path(self):
        # With a required check the old rule stays: a skipped side check on the head is fine,
        # the required check and the failed check must be green.
        head = self.SAME_NAME_HEAD + [run("build-and-test", HEAD)]
        result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=head, required=("build-and-test",))
        self.assertEqual(result["rule"], "K-14")
        result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=self.SAME_NAME_HEAD,
                             required=("build-and-test",))
        self.assertEqual((result["rule"], result["owner"]), ("K-16", "Team SAFe RTE"))

    def test_neutral_side_check_does_not_block(self):
        # Accepted: GitHub counts `neutral` as passing. The script does the same for side checks.
        head = self.SAME_NAME_HEAD + [run("lint-note", HEAD, "neutral")]
        result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=head)
        self.assertEqual(result["rule"], "K-14")

    def test_failed_check_must_succeed_and_not_be_neutral(self):
        head = [run("comment-language", HEAD, "neutral"), run("build", HEAD)]
        result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=head)
        self.assertEqual(result["rule"], "K-16")

    def test_only_neutral_and_skipped_checks_are_not_enough(self):
        base = [run("lint-note", BASE, "failure")]
        head = [run("lint-note", HEAD, "neutral"), run("build", HEAD, "skipped")]
        self.assertEqual(self.decide(base_runs=base, head_runs=head)["rule"], "K-16")

    def test_old_kind_status_that_waits_or_fails_blocks(self):
        for state in ("pending", "failure", "error"):
            with self.subTest(state=state):
                result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=self.SAME_NAME_HEAD,
                                     head_statuses=[status("ci/external", state)])
                self.assertEqual(result["rule"], "K-16")

    def test_old_kind_green_status_does_not_block(self):
        result = self.decide(base_runs=self.SAME_NAME_BASE, head_runs=self.SAME_NAME_HEAD,
                             head_statuses=[status("ci/external", "success")])
        self.assertEqual(result["rule"], "K-14")

    def test_red_old_name_on_head_blocks_next_to_the_green_alias(self):
        # Here the rule "every head check must be green" already blocks. The alias rule is
        # covered in AliasOnBranchWithRequiredCheck.
        head = self.REAL_HEAD + [run("Build and test", HEAD, "failure")]
        result = self.decide(base_runs=self.REAL_BASE, head_runs=head, aliases=self.ALIASES)
        self.assertEqual(result["rule"], "K-16")


class AliasOnBranchWithRequiredCheck(Evidence, unittest.TestCase):
    """The alias belongs to the repository. So it also works on a branch with a required check."""

    BASE_RUNS = BranchWithoutRequiredCheck.REAL_BASE
    HEAD_RUNS = BranchWithoutRequiredCheck.REAL_HEAD
    ALIASES = BranchWithoutRequiredCheck.ALIASES
    REQUIRED = ("build-and-test",)

    def decide_with(self, *extra, aliases=ALIASES):
        return self.decide(base_runs=self.BASE_RUNS, head_runs=self.HEAD_RUNS + list(extra),
                           aliases=aliases, required=self.REQUIRED)

    def test_alias_matches_the_check_name(self):
        self.assertEqual(self.decide_with()["rule"], "K-14")

    def test_without_alias_the_decision_goes_to_rte(self):
        result = self.decide_with(aliases={})
        self.assertEqual((result["rule"], result["owner"]), ("K-16", "Team SAFe RTE"))

    def test_red_old_name_on_head_is_not_hidden_by_the_alias(self):
        # AJA-3886: `Build and test` is red on the branch and on the head. `build-and-test` is green.
        result = self.decide_with(run("Build and test", HEAD, "failure"))
        self.assertEqual((result["rule"], result["owner"]), self.NOT_VERIFIED)

    # The evidence was read and it is not enough. An unreadable record would go to RTE instead.
    NOT_VERIFIED = ("K-16", "Committer")

    def test_old_name_on_head_that_is_not_green_blocks(self):
        for extra in (run("Build and test", HEAD, None, status="in_progress"),
                      run("Build and test", HEAD, "cancelled"),
                      run("Build and test", HEAD, "timed_out"),
                      run("Build and test", HEAD, "action_required"),
                      run("Build and test", HEAD, "stale"),
                      run("Build and test", HEAD, "startup_failure"),
                      run("Build and test", HEAD, "failure", app=99)):
            with self.subTest(extra=extra):
                result = self.decide_with(extra)
                self.assertEqual((result["rule"], result["owner"]), self.NOT_VERIFIED)

    def test_red_old_name_as_old_kind_status_blocks(self):
        result = self.decide(base_runs=self.BASE_RUNS, head_runs=self.HEAD_RUNS, aliases=self.ALIASES,
                             required=self.REQUIRED, head_statuses=[status("Build and test", "failure")])
        self.assertEqual((result["rule"], result["owner"]), self.NOT_VERIFIED)

    def test_alias_target_that_is_another_failed_check_goes_to_rte(self):
        # `A` and `B` are two failed jobs. The record maps `A` to `B`. One green `B` is not both.
        base = [run("A", BASE, "failure"), run("B", BASE, "failure")]
        result = self.decide(base_runs=base, head_runs=[run("B", HEAD)], aliases={"A": "B"},
                             required=("B",))
        self.assertEqual((result["rule"], result["owner"]), ("K-16", "Team SAFe RTE"))
        result = self.decide(base_runs=base, head_runs=[run("B", HEAD)], aliases={"A": "B"})
        self.assertEqual((result["rule"], result["owner"]), ("K-16", "Team SAFe RTE"))

    def test_alias_chain_with_existing_target_goes_to_rte(self):
        base = [run("A", BASE, "failure"), run("B", BASE, "failure")]
        aliases = {"A": "B", "B": "C"}
        result = self.decide(base_runs=base, head_runs=[run("B", HEAD), run("C", HEAD)],
                             aliases=aliases, required=("C",))
        self.assertEqual((result["rule"], result["owner"]), ("K-16", "Team SAFe RTE"))

    def test_green_or_skipped_old_name_on_head_does_not_block(self):
        # Accepted: `neutral` passes on GitHub too. The aliased check itself must be `success`.
        for conclusion in ("success", "skipped", "neutral"):
            with self.subTest(conclusion=conclusion):
                result = self.decide_with(run("Build and test", HEAD, conclusion))
                self.assertEqual(result["rule"], "K-14")

    def test_skipped_side_check_keeps_the_old_path(self):
        self.assertEqual(self.decide_with(run("visual-baseline", HEAD, "skipped"))["rule"], "K-14")


class TrustedAliases(unittest.TestCase):
    def read(self, content):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "kayit.json")
            with open(path, "w", encoding="utf-8") as target:
                target.write(content)
            with patch.dict(os.environ, {"BIRLESTIRME_PR_KAYITLARI": path}):
                return pr_karar.check_aliases(REPO)

    def test_reads_the_repository_aliases(self):
        content = json.dumps({"check_aliases": {REPO: {"Build and test": "build-and-test"}}})
        self.assertEqual(self.read(content), {"Build and test": "build-and-test"})

    def test_missing_or_broken_record_gives_no_alias(self):
        for content in ("{}", "not json", json.dumps({"check_aliases": {REPO: ["x"]}}),
                        json.dumps({"check_aliases": {REPO: {"Build and test": ""}}}),
                        json.dumps({"check_aliases": {REPO: {"Build and test": 3}}}),
                        json.dumps({"check_aliases": {"other/repo": {"a": "b"}}})):
            with self.subTest(content=content):
                self.assertEqual(self.read(content), {})

    def test_missing_variable_gives_no_alias(self):
        with patch.dict(os.environ, clear=True):
            self.assertEqual(pr_karar.check_aliases(REPO), {})

    def test_two_names_for_one_target_give_no_alias(self):
        # One green check must not stand for two failed checks.
        content = json.dumps({"check_aliases": {REPO: {"A": "x", "C": "x"}}})
        self.assertEqual(self.read(content), {})

    def test_distinct_targets_are_kept(self):
        content = json.dumps({"check_aliases": {REPO: {"A": "x", "C": "y"}}})
        self.assertEqual(self.read(content), {"A": "x", "C": "y"})


class MainPassesTheAliases(unittest.TestCase):
    """`main()` reads the alias from the trusted record and hands it to the evidence reader."""

    BASE_RUNS = BranchWithoutRequiredCheck.REAL_BASE
    HEAD_RUNS = BranchWithoutRequiredCheck.REAL_HEAD

    def run_main(self, record, base_runs=BASE_RUNS, head_runs=HEAD_RUNS):
        pr = pull(repo=REPO, head=HEAD, base="backend", title="Düzeltme")
        raw = {"number": 7, "mergeStateStatus": "CLEAN", "mergeable": "MERGEABLE"}
        endpoints = github(base_runs=base_runs, head_runs=head_runs)
        output = io.StringIO()
        with contextlib.ExitStack() as stack, tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "kayit.json")
            with open(path, "w", encoding="utf-8") as target:
                json.dump(record, target)
            stack.enter_context(patch.dict(os.environ, {"BIRLESTIRME_PR_KAYITLARI": path}))
            stack.enter_context(patch.object(sys, "argv", ["pr_karar.py", REPO, "--pr", "7", "--json"]))
            for name, value in {
                "gh_token": "", "load_settings": settings(propr_repositories=[]), "normalize": pr,
                "paperclip_evidence": "accepted", "qa_at_head": True, "base_is_red": True,
                "last_green_main": (None, None), "restores_green_main": False,
                "copy_status": {"state": "current"},
            }.items():
                stack.enter_context(patch.object(pr_karar, name, return_value=value))
            stack.enter_context(patch.object(
                pr_karar, "gh",
                side_effect=lambda command, target, *args: raw if command == "pr" else endpoints[target]))
            stack.enter_context(contextlib.redirect_stdout(output))
            pr_karar.main()
        return json.loads(output.getvalue())[0]

    def record(self, aliases):
        return {"ci_inputs": {REPO: ["scripts/ci/**"]}, "check_aliases": {REPO: aliases}}

    def test_alias_from_the_record_reaches_the_decision(self):
        result = self.run_main(self.record({"Build and test": "build-and-test"}))
        self.assertEqual(result["rule"], "K-14")

    def test_record_without_alias_keeps_k16(self):
        result = self.run_main(self.record({}))
        self.assertEqual((result["rule"], result["owner"]), ("K-16", "Team SAFe RTE"))

    def test_two_failed_checks_cannot_share_one_green_check(self):
        base = [run("A", BASE, "failure"), run("C", BASE, "failure")]
        result = self.run_main(self.record({"A": "x", "C": "x"}), base_runs=base,
                               head_runs=[run("x", HEAD)])
        self.assertEqual((result["rule"], result["owner"]), ("K-16", "Team SAFe RTE"))


if __name__ == "__main__":
    unittest.main()
