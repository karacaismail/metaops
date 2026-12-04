"""Regression coverage for the 1.1.0 transition."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_pr_karar import pr_karar, pull, settings
from test_v110 import HEAD, MAIN, REPO, comment
import pr_kayit_uret


class Transition(unittest.TestCase):
    def rule(self, path, head=HEAD):
        pr = pull(head=head)
        with patch.dict("os.environ", {"BIRLESTIRME_GECIS_LISTESI": str(path)}):
            with patch.object(pr_karar, "paperclip_evidence", return_value="unknown"):
                pr_karar.apply_paperclip_evidence(pr, settings())
        return pr_karar.decide(pr, settings())["rule"]

    def test_exact_head_uses_old_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "transition.json"
            path.write_text(json.dumps({f"{REPO}#7": HEAD}), encoding="utf-8")
            self.assertEqual(self.rule(path), "K-15")
            self.assertEqual(self.rule(path, MAIN), "K-18")
            self.assertEqual(self.rule(path, HEAD.upper()), "K-18")

    def test_missing_unreadable_or_corrupt_list_uses_current_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing"
            self.assertEqual(self.rule(path), "K-18")
            self.assertEqual(self.rule(directory), "K-18")
            path.write_bytes(b"\xff")
            self.assertEqual(self.rule(path), "K-18")


    def test_duplicate_pr_is_a_corrupt_list(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "transition.json"
            path.write_text(f'{{"{REPO}#7":"{MAIN}","{REPO}#7":"{HEAD}"}}', encoding="utf-8")
            self.assertEqual(self.rule(path), "K-18")

    def test_listed_stale_pr_keeps_red_target_gate(self):
        pr = pull(head=HEAD, merge_state="BEHIND")
        pr_karar.apply_paperclip_evidence(pr, settings(), {f"{REPO}#7": HEAD})
        self.assertEqual(pr_karar.decide(pr, settings(), main_ci_red=True)["rule"], "K-16")

    def test_current_forward_fix_is_unavailable_to_legacy_pr(self):
        pr = pull(head=HEAD, forward_fix={"verified": True})
        listed = {f"{REPO}#7": HEAD}
        pr_karar.apply_paperclip_evidence(pr, settings(), listed)
        self.assertEqual(pr_karar.decide(pr, settings(), main_ci_red=True)["rule"], "K-16")


class DefaultPaths(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name) / ".config/metaops/birlestirme"
        self.base.mkdir(parents=True)
        self.registry_base = Path(directory.name) / ".config/claude-denetim/birlestirme"
        self.registry_base.mkdir(parents=True)
        self.enter(patch("pwd.getpwuid", return_value=SimpleNamespace(pw_dir=directory.name)))
        self.enter(patch.dict("os.environ", {"HOME": "/trusted-path-test/fake-home"}, clear=True))
        self.registry = self.registry_base / "pr-kayitlari.json"
        self.transition = self.base / "gecis-listesi.json"

    def enter(self, patcher):
        self.addCleanup(patcher.stop)
        patcher.start()

    def rule(self):
        pr = pull(head=HEAD)
        pr_karar.apply_paperclip_evidence(pr, settings())
        return pr_karar.decide(pr, settings())["rule"]

    def test_defaults_use_account_home(self):
        self.registry.write_text('{"example": "default"}', encoding="utf-8")
        self.transition.write_text(json.dumps({f"{REPO}#7": HEAD}), encoding="utf-8")
        self.assertEqual(pr_karar.trusted_registry(), {"example": "default"})
        self.assertEqual(self.rule(), "K-15")

    def test_default_registry_is_the_shared_record_file(self):
        # AJA-6474: without the variable the script must read the same file
        # that agents pass in BIRLESTIRME_PR_KAYITLARI, not the old metaops copy.
        stale = self.base / "pr-kayitlari.json"
        stale.write_text('{"example": "stale"}', encoding="utf-8")
        self.registry.write_text('{"example": "shared"}', encoding="utf-8")
        self.assertEqual(
            pr_karar.data_file_path("BIRLESTIRME_PR_KAYITLARI"), str(self.registry))
        self.assertEqual(pr_karar.trusted_registry(), {"example": "shared"})
        self.assertEqual(
            pr_karar.data_file_path("BIRLESTIRME_GECIS_LISTESI"), str(self.transition))

    def test_readme_documents_registry_default(self):
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        self.assertIn("~/.config/claude-denetim/birlestirme/pr-kayitlari.json", readme)
        self.assertNotIn("~/.config/metaops/birlestirme/pr-kayitlari.json", readme)

    def test_environment_paths_take_precedence(self):
        self.registry.write_text('{"example": "default"}', encoding="utf-8")
        self.transition.write_text(json.dumps({f"{REPO}#7": HEAD}), encoding="utf-8")
        registry = self.base / "override-registry.json"
        transition = self.base / "override-transition.json"
        registry.write_text('{"example": "override"}', encoding="utf-8")
        transition.write_text("{}", encoding="utf-8")
        with patch.dict("os.environ", {
            "BIRLESTIRME_PR_KAYITLARI": str(registry),
            "BIRLESTIRME_GECIS_LISTESI": str(transition),
        }):
            self.assertEqual(pr_karar.trusted_registry(), {"example": "override"})
            self.assertEqual(self.rule(), "K-18")

    def test_relative_environment_paths_are_rejected(self):
        self.registry.write_text("{}", encoding="utf-8")
        self.transition.write_text(json.dumps({f"{REPO}#7": HEAD}), encoding="utf-8")
        with patch.dict("os.environ", {
            "BIRLESTIRME_PR_KAYITLARI": os.path.relpath(self.registry),
            "BIRLESTIRME_GECIS_LISTESI": os.path.relpath(self.transition),
        }):
            self.assertEqual(self.rule(), "K-18")
            self.assertEqual(pr_karar.paperclip_evidence(pull(head=HEAD), settings()), "unknown")
            with self.assertRaises(ValueError):
                pr_karar.trusted_registry()

    def test_missing_defaults_use_current_rules(self):
        pr = pull(head=HEAD)
        pr_karar.apply_paperclip_evidence(pr, settings(), transition={})
        self.assertEqual(pr["committer_acceptance"], "unknown")
        self.assertEqual(pr_karar.decide(pr, settings())["rule"], "K-18")
        self.assertEqual(self.rule(), "K-18")
        with self.assertRaises(FileNotFoundError):
            pr_karar.trusted_registry()

    def test_unreadable_defaults_use_current_rules(self):
        self.registry.mkdir()
        self.transition.mkdir()
        pr = pull(head=HEAD)
        pr_karar.apply_paperclip_evidence(pr, settings(), transition={})
        self.assertEqual(pr["committer_acceptance"], "unknown")
        self.assertEqual(pr_karar.decide(pr, settings())["rule"], "K-18")
        self.assertEqual(self.rule(), "K-18")
        with self.assertRaises(IsADirectoryError):
            pr_karar.trusted_registry()

    def test_generator_shares_default_paths(self):
        self.registry.write_text("{}", encoding="utf-8")
        with patch.dict("os.environ", {
            "PAPERCLIP_API_URL": "https://example.invalid",
            "PAPERCLIP_READ_ONLY_API_KEY": "test-key",
            "PAPERCLIP_COMPANY_ID": "test-company",
        }), patch("sys.argv", ["pr_kayit_uret.py", REPO, "--transition"]), patch.object(
            pr_kayit_uret, "build_records", return_value=({}, {f"{REPO}#7": HEAD}),
        ):
            pr_kayit_uret.main()
        self.assertEqual(self.rule(), "K-15")

    def test_readme_documents_transition_default(self):
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        self.assertIn("~/.config/metaops/birlestirme/gecis-listesi.json", readme)
        self.assertIn("Liste değişikliği bir Paperclip işi ister.", readme)



class Registry(unittest.TestCase):
    def setUp(self):
        self.pr = {"number": 7, "head": {"sha": HEAD, "ref": "pc/AJA-1"},
                   "body": "AJA-2"}
        self.issues = {"AJA-1": self.issue("AJA-1", "author"),
                       "AJA-2": self.issue("AJA-2", "other")}
        self.comments = {"AJA-1": [self.claim("author")], "AJA-2": []}
        self.runs = {"AJA-1": [{"agentId": "author"}], "AJA-2": []}
        self.activity = {"AJA-1": [], "AJA-2": []}
        self.ci_inputs = {REPO: ["checks/runner.py"]}

    @staticmethod
    def issue(issue, agent):
        return {"id": issue, "identifier": issue, "companyId": "company",
                "assigneeAgentId": agent}

    @staticmethod
    def claim(agent, sha=HEAD, issue="AJA-1", **overrides):
        return dict(comment(agent, "PR-YAZAR", sha), issueId=issue,
                    createdAt="time", updatedAt="time") | overrides

    def read(self, path):
        _, issue, *rest = path.split("/")
        return {"comments": self.comments, "runs": self.runs, "activity": self.activity,
                "": self.issues}[rest[0] if rest else ""][issue]

    def generate(self):
        return pr_kayit_uret.build_records(
            [(REPO, self.pr)], {"ci_inputs": self.ci_inputs}, "company",
            {"committer"}, self.read,
        )

    def assert_unverified(self):
        registry, transition = self.generate()
        self.assertEqual(registry, {"ci_inputs": self.ci_inputs})
        self.assertEqual(transition, {})
        with patch.object(pr_karar, "trusted_registry", return_value=registry):
            pr = pull(head=HEAD)
            pr["committer_acceptance"] = pr_karar.paperclip_evidence(pr, settings())
        self.assertEqual(pr_karar.decide(pr, settings())["rule"], "K-18")

    def test_preserves_ci_inputs_and_writes_open_head(self):
        registry, transition = self.generate()
        self.assertEqual(registry["ci_inputs"], self.ci_inputs)
        self.assertEqual(registry[f"{REPO}#7"], {
            "issue_id": "AJA-1", "author_agent_id": "author", "head": HEAD,
        })
        self.assertEqual(transition, {f"{REPO}#7": HEAD})

    def test_preserves_check_aliases(self):
        aliases = {REPO: {"branch-check": "pr-check"}}
        registry, _ = pr_kayit_uret.build_records(
            [(REPO, self.pr)], {"check_aliases": aliases}, "company",
            {"committer"}, self.read,
        )
        self.assertEqual(registry["check_aliases"], aliases)

    def test_renamed_repository_accepts_only_known_names(self):
        repo = "atonota/corecore"
        key = f"{repo}#7"
        for comment_repo, accepted in (
            (repo, True),
            ("metafrappe/backend", True),
            ("metafrappe/frontend", False),
        ):
            with self.subTest(comment_repo=comment_repo):
                self.comments["AJA-1"] = [self.claim(
                    "author", body=f"PR-YAZAR {comment_repo}#7 {HEAD}",
                )]
                registry, transition = pr_kayit_uret.build_records(
                    [(repo, self.pr)], {}, "company", {"committer"}, self.read,
                )
                self.assertEqual(key in registry, accepted)
                self.assertEqual(key in transition, accepted)

    def test_local_board_claim_requires_matching_run(self):
        run_id = "11111111-1111-4111-8111-111111111111"
        valid_run = {"id": run_id, "agentId": "author", "companyId": "company"}
        original_read = self.read
        for delegate, user, run, accepted in (
            ("local-board", None, valid_run, True),
            ("local-board", None, None, False),
            ("local-board", None, dict(valid_run, id="other"), False),
            ("local-board", None, dict(valid_run, agentId="other"), False),
            ("local-board", None, dict(valid_run, companyId="other"), False),
            ("local-board", "local-board", valid_run, False),
            ("other", None, valid_run, False),
        ):
            with self.subTest(delegate=delegate, user=user, run=run):
                self.comments["AJA-1"] = [self.claim(
                    "author", onBehalfOfUserId=delegate, authorUserId=user,
                    createdByRunId=run_id,
                )]

                def read(path):
                    if path == f"heartbeat-runs/{run_id}":
                        return run
                    return original_read(path)

                with patch.object(self, "read", side_effect=read):
                    registry, transition = self.generate()
                self.assertEqual(f"{REPO}#7" in registry, accepted)
                self.assertEqual(f"{REPO}#7" in transition, accepted)

    def test_unassigned_author_is_rejected(self):
        self.issues["AJA-1"]["assigneeAgentId"] = "someone-else"
        self.assert_unverified()

    def historical_assignment(self, action="issue.updated", **overrides):
        self.issues["AJA-1"]["assigneeAgentId"] = "someone-else"
        self.comments["AJA-1"] = [self.claim(
            "author", createdAt="2026-12-02T10:00:00Z",
            updatedAt="2026-12-02T10:00:00Z",
        )]
        details = ({"assigneeAgentId": "author"} if action == "issue.created"
                   else {"changes": {"assigneeAgentId": {"to": "author"}}})
        self.activity["AJA-1"] = [dict(
            action=action, details=details, companyId="company",
            actorType="user", actorId="user", createdAt="2026-12-02T10:00:00Z",
        ) | overrides]

    def test_handed_off_author_keeps_record(self):
        for action in ("issue.created", "issue.updated"):
            with self.subTest(action=action):
                assigned_at = ("2026-12-02T09:59:59.123Z" if action == "issue.created"
                               else "2026-12-02T10:00:00Z")
                self.historical_assignment(action, createdAt=assigned_at)
                registry, transition = self.generate()
                self.assertEqual(registry[f"{REPO}#7"]["author_agent_id"], "author")
                self.assertEqual(transition, {f"{REPO}#7": HEAD})

    def test_later_assignment_is_rejected(self):
        self.historical_assignment(createdAt="2026-12-02T10:00:00.001Z")
        self.assert_unverified()

    def test_activity_from_another_company_is_rejected(self):
        self.historical_assignment(companyId="another")
        self.assert_unverified()

    def test_unreadable_assignment_history_is_rejected(self):
        self.historical_assignment()
        for activity in (None, {"error": "unavailable"}):
            with self.subTest(activity=activity):
                self.activity["AJA-1"] = activity
                self.assert_unverified()

    def test_activity_read_error_is_rejected(self):
        self.historical_assignment()
        read = self.read

        def failing_read(path):
            if path == "issues/AJA-1/activity":
                raise OSError("unavailable")
            return read(path)

        with patch.object(self, "read", side_effect=failing_read):
            self.assert_unverified()

    def test_unlinked_claim_is_rejected(self):
        self.pr["head"]["ref"] = "pc/AJA-10"
        self.issues["AJA-10"] = self.issue("AJA-10", "other")
        self.comments["AJA-10"] = []
        self.assert_unverified()

    def test_distinct_authors_block_the_record(self):
        self.comments["AJA-2"] = [self.claim("other", issue="AJA-2")]
        self.assert_unverified()

    def test_short_old_edited_user_and_system_claims_are_rejected(self):
        for claim in (self.claim("author", HEAD[:7]), self.claim("author", MAIN),
                      self.claim("author", updatedAt="later"),
                      self.claim("author", authorType="user"),
                      self.claim("author", authorType="system")):
            with self.subTest(claim=claim):
                self.comments["AJA-1"] = [claim]
                self.assert_unverified()

    def test_committer_involvement_excludes_transition(self):
        self.runs["AJA-2"] = [{"agentId": "committer"}]
        registry, transition = self.generate()
        self.assertIn(f"{REPO}#7", registry)
        self.assertEqual(transition, {})

    def test_committer_author_excludes_transition(self):
        self.issues["AJA-1"]["assigneeAgentId"] = "committer"
        self.comments["AJA-1"] = [self.claim("committer")]
        registry, transition = self.generate()
        self.assertIn(f"{REPO}#7", registry)
        self.assertEqual(transition, {})

    def test_missing_work_history_excludes_transition(self):
        self.runs["AJA-1"] = None
        registry, transition = self.generate()
        self.assertIn(f"{REPO}#7", registry)
        self.assertEqual(transition, {})

    def test_record_for_old_head_is_rejected_before_network_call(self):
        registry, _ = self.generate()
        with patch.object(pr_karar, "trusted_registry", return_value=registry):
            with patch.object(pr_karar, "committer_acceptance") as check:
                self.assertEqual(pr_karar.paperclip_evidence(pull(head=MAIN), settings()), "unknown")
        check.assert_not_called()


class GeneratorIO(unittest.TestCase):
    def test_reads_every_page_and_ignores_closed_pr(self):
        first = {"number": 1, "state": "open"}
        second = {"number": 2, "state": "open"}
        with patch.object(pr_kayit_uret, "gh", return_value=[[first], [
            {"number": 3, "state": "closed"}, second,
        ]]) as gh:
            self.assertEqual(list(pr_kayit_uret.open_pulls([REPO])), [
                (REPO, first), (REPO, second),
            ])
        gh.assert_called_once_with("api", f"repos/{REPO}/pulls?state=open&per_page=100",
                                   "--paginate", "--slurp")

    def test_transition_cannot_be_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "transition.json"
            pr_kayit_uret.write_json(path, {f"{REPO}#7": HEAD}, once=True)
            with self.assertRaises(FileExistsError):
                pr_kayit_uret.write_json(path, {f"{REPO}#7": MAIN}, once=True)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {f"{REPO}#7": HEAD})
            self.assertEqual(list(path.parent.iterdir()), [path])
