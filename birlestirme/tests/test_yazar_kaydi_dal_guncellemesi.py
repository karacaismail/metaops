"""The author record survives a commit that only takes the target branch (AJA-6639)."""
import io
import json
import unittest
from unittest.mock import patch

from test_pr_karar import ME, pr_karar, pull, settings
from test_v110 import HEAD, MAIN, REPO, comment
import pr_kayit_uret

A = HEAD          # the head in the author record
B = "c" * 40      # the pull request head after the update
M = MAIN          # the target branch commit that B takes
O = "d" * 40      # the common ancestor of A and M
KEY = f"{REPO}#7"
UPDATE = "Merge remote-tracking branch 'origin/main' into pc/aja-1"

OWN = {"filename": "apps/x/y.py", "status": "modified", "sha": "1" * 40}
TAKEN = {"filename": "apps/z/main.py", "status": "modified", "sha": "2" * 40}
PLAIN, EXECUTABLE, SYMLINK = "100644", "100755", "120000"


def tree_path(commit_sha):
    return f"repos/{REPO}/git/trees/{commit_sha}?recursive=1"


def tree(own, taken, own_mode=PLAIN, taken_mode=PLAIN):
    """A GitHub tree answer with the file of the branch and the file of the target branch."""
    return {"sha": "0" * 40, "truncated": False, "tree": [
        {"path": "apps", "mode": "040000", "type": "tree", "sha": own[:20] + taken[:20]},
        {"path": OWN["filename"], "mode": own_mode, "type": "blob", "sha": own},
        {"path": TAKEN["filename"], "mode": taken_mode, "type": "blob", "sha": taken},
    ]}


OLD_OWN, OLD_TAKEN = "7" * 40, "8" * 40  # the two files before either side changed them


def commit(oid, message, parents, at):
    return {"oid": oid, "message": message, "parents": parents, "author_emails": [ME],
            "committer_email": ME, "committed_at": at}


def claim(agent="dev", sha=A):
    return dict(comment(agent, "PR-YAZAR", sha), createdAt="time", updatedAt="time")


class AuthorRecordAfterBaseUpdate(unittest.TestCase):
    def setUp(self):
        self.commits = [
            commit(A, "Bir iş", [O], "2026-11-28T10:00:00Z"),
            commit(B, UPDATE, [A, M], "2026-11-28T13:00:00Z"),
        ]
        self.record = {"issue_id": "issue", "author_agent_id": "dev", "head": A}
        self.comments = [claim()]
        self.github = {
            f"repos/{REPO}/compare/main...{M}": {"ahead_by": 0, "behind_by": 0, "files": []},
            f"repos/{REPO}/compare/{M}...{A}": {
                "ahead_by": 1, "behind_by": 1, "merge_base_commit": {"sha": O}, "files": [OWN]},
            f"repos/{REPO}/compare/{M}...{B}": {
                "ahead_by": 2, "behind_by": 0, "merge_base_commit": {"sha": M}, "files": [OWN]},
            f"repos/{REPO}/compare/{A}...{M}": {
                "ahead_by": 1, "behind_by": 1, "merge_base_commit": {"sha": O}, "files": [TAKEN]},
            tree_path(A): tree(OWN["sha"], OLD_TAKEN),
            tree_path(M): tree(OLD_OWN, TAKEN["sha"]),
            tree_path(B): tree(OWN["sha"], TAKEN["sha"]),
        }
        self.calls = []

    def gh(self, *args):
        self.calls.append(args)
        if args[0] != "api" or args[1] not in self.github:
            raise SystemExit("unexpected read: %r" % (args,))
        return self.github[args[1]]

    def evidence(self, **override):
        pr = pull(head=B, commits=self.commits, **override)
        environment = {"PAPERCLIP_API_URL": "http://paperclip.invalid", "PAPERCLIP_API_KEY": "fixture",
                       "PAPERCLIP_COMPANY_ID": "company"}
        with patch.object(pr_karar, "trusted_registry", return_value={KEY: self.record}), \
                patch.object(pr_karar, "gh", side_effect=self.gh), \
                patch.object(pr_karar, "qa_at_head", return_value=True), \
                patch.dict("os.environ", environment), \
                patch.object(pr_karar.urllib.request, "urlopen",
                             side_effect=lambda *_, **__: io.BytesIO(json.dumps(self.comments).encode())):
            pr_karar.apply_paperclip_evidence(pr, settings(), transition={})
        return pr

    def rule(self, **override):
        return pr_karar.decide(self.evidence(**override), settings())["rule"]

    def assert_record_dropped(self):
        pr = self.evidence()
        self.assertEqual(pr["committer_acceptance"], "unknown")
        self.assertEqual(pr_karar.decide(pr, settings())["rule"], "K-18")

    # Acceptance criterion 1.
    def test_update_that_only_takes_main_keeps_author_record(self):
        pr = self.evidence()
        self.assertEqual(pr["committer_acceptance"], "regular")
        self.assertEqual(pr_karar.decide(pr, settings())["rule"], "K-15")

    def test_two_updates_in_a_row_keep_author_record(self):
        second, later_main = "e" * 40, "f" * 40
        self.commits.append(commit(second, "Merge branch 'main' into pc/aja-1", [B, later_main],
                                   "2026-11-28T14:00:00Z"))
        self.github.update({
            f"repos/{REPO}/compare/main...{later_main}": {"ahead_by": 0, "behind_by": 0, "files": []},
            f"repos/{REPO}/compare/{later_main}...{B}": {
                "ahead_by": 2, "behind_by": 1, "merge_base_commit": {"sha": M}, "files": [OWN]},
            f"repos/{REPO}/compare/{later_main}...{second}": {
                "ahead_by": 3, "behind_by": 0, "merge_base_commit": {"sha": later_main}, "files": [OWN]},
            f"repos/{REPO}/compare/{B}...{later_main}": {
                "ahead_by": 1, "behind_by": 2, "merge_base_commit": {"sha": M}, "files": [TAKEN]},
            tree_path(later_main): tree(OLD_OWN, TAKEN["sha"]),
            tree_path(second): tree(OWN["sha"], TAKEN["sha"]),
        })
        pr = pull(head=second, commits=self.commits)
        with patch.object(pr_karar, "gh", side_effect=self.gh):
            self.assertTrue(pr_karar.author_record_survives(pr, A))

    # Acceptance criterion 2.
    def test_conflict_resolution_drops_author_record(self):
        resolved = dict(TAKEN, sha="3" * 40)
        self.github[f"repos/{REPO}/compare/{M}...{B}"]["files"] = [OWN, resolved]
        self.assert_record_dropped()

    def test_file_changed_on_both_sides_drops_author_record(self):
        # The merge keeps the branch version of a file that the target branch also changed.
        self.github[f"repos/{REPO}/compare/{A}...{M}"]["files"] = [TAKEN, dict(OWN, sha="4" * 40)]
        self.assert_record_dropped()

    def test_extra_change_inside_the_merge_drops_author_record(self):
        self.github[f"repos/{REPO}/compare/{M}...{B}"]["files"] = [dict(OWN, sha="5" * 40)]
        self.assert_record_dropped()

    def test_renamed_file_counts_under_its_old_path(self):
        moved = {"filename": "apps/x/new.py", "previous_filename": TAKEN["filename"],
                 "status": "renamed", "sha": "6" * 40}
        self.github[f"repos/{REPO}/compare/{M}...{A}"]["files"] = [moved]
        self.github[f"repos/{REPO}/compare/{M}...{B}"]["files"] = [moved]
        self.assert_record_dropped()

    # Acceptance criterion 3.
    def test_record_head_that_is_not_an_ancestor_drops_author_record(self):
        self.commits[1]["parents"] = ["9" * 40, M]
        self.assert_record_dropped()
        self.assertEqual(self.calls, [])

    def test_rewritten_branch_without_record_head_drops_author_record(self):
        self.commits = [commit(B, UPDATE, [A, M], "2026-11-28T13:00:00Z")]
        self.record["head"] = "9" * 40
        self.assert_record_dropped()
        self.assertEqual(self.calls, [])

    def test_ordinary_commit_after_record_drops_author_record(self):
        self.commits[1] = commit(B, "Yeni iş", [A], "2026-11-28T13:00:00Z")
        self.assert_record_dropped()
        self.assertEqual(self.calls, [])

    def test_update_message_on_a_single_parent_commit_is_not_enough(self):
        self.commits[1]["parents"] = [A]
        self.assert_record_dropped()

    def test_update_of_another_branch_drops_author_record(self):
        self.commits[1]["message"] = "Merge branch 'backend' into pc/aja-1"
        self.assert_record_dropped()

    def test_taken_commit_outside_the_target_branch_drops_author_record(self):
        self.github[f"repos/{REPO}/compare/main...{M}"]["ahead_by"] = 1
        self.assert_record_dropped()

    def test_incomplete_or_unreadable_comparison_drops_author_record(self):
        path = f"repos/{REPO}/compare/{A}...{M}"
        intact = self.github[path]
        for broken in (dict(intact, files=[TAKEN] * 300), dict(intact, files=None),
                       dict(intact, merge_base_commit={"sha": "9" * 40}), None):
            with self.subTest(broken=broken):
                self.github[path] = broken
                self.assert_record_dropped()
        del self.github[path]
        self.assert_record_dropped()

    def test_merge_that_is_not_based_on_the_taken_commit_drops_author_record(self):
        self.github[f"repos/{REPO}/compare/{M}...{B}"]["merge_base_commit"] = {"sha": O}
        self.assert_record_dropped()

    def test_malformed_record_head_drops_author_record(self):
        for head in (None, A[:7], A.upper()):
            with self.subTest(head=head):
                self.record["head"] = head
                self.assert_record_dropped()

    def test_another_agent_claim_at_record_head_drops_author_record(self):
        self.comments = [claim("someone-else")]
        self.assert_record_dropped()

    def test_committer_author_needs_acceptance_of_the_new_head(self):
        teams = {"team-a": ["dev"], "team-b": ["b1"]}
        self.comments = [claim(), comment("b1", "PR-KABUL", A)]
        pr = pull(head=B, commits=self.commits)
        with patch.object(pr_karar, "trusted_registry", return_value={KEY: self.record}), \
                patch.object(pr_karar, "gh", side_effect=self.gh), \
                patch.dict("os.environ", {"PAPERCLIP_API_URL": "http://paperclip.invalid",
                                          "PAPERCLIP_API_KEY": "fixture", "PAPERCLIP_COMPANY_ID": "company"}), \
                patch.object(pr_karar.urllib.request, "urlopen",
                             side_effect=lambda *_, **__: io.BytesIO(json.dumps(self.comments).encode())):
            self.assertEqual(pr_karar.paperclip_evidence(pr, settings(committer_teams=teams)), "stale")
            self.comments.append(comment("b1", "PR-KABUL", B))
            self.assertEqual(pr_karar.paperclip_evidence(pr, settings(committer_teams=teams)), "accepted")

    # File mode (AJA-6648). A blob sha covers the content only. The comparison answer has no mode.
    def test_merge_that_makes_a_branch_file_executable_drops_author_record(self):
        self.github[tree_path(B)] = tree(OWN["sha"], TAKEN["sha"], own_mode=EXECUTABLE)
        self.assert_record_dropped()

    def test_merge_that_turns_a_branch_file_into_a_symlink_drops_author_record(self):
        self.github[tree_path(B)] = tree(OWN["sha"], TAKEN["sha"], own_mode=SYMLINK)
        self.assert_record_dropped()

    def test_merge_that_changes_the_mode_of_a_target_branch_file_drops_author_record(self):
        # The comparison does not list the file. Only the tree shows the change.
        self.github[tree_path(B)] = tree(OWN["sha"], TAKEN["sha"], taken_mode=EXECUTABLE)
        self.assert_record_dropped()

    def test_merge_that_adds_or_drops_a_file_drops_author_record(self):
        intact = self.github[tree_path(B)]
        extra = {"path": "apps/x/extra.sh", "mode": EXECUTABLE, "type": "blob", "sha": "9" * 40}
        for files in (intact["tree"] + [extra], intact["tree"][:-1]):
            with self.subTest(files=files):
                self.github[tree_path(B)] = dict(intact, tree=files)
                self.assert_record_dropped()

    def test_clean_update_reads_the_three_trees(self):
        self.assertNotEqual(self.rule(), "K-18")
        read = {args[1] for args in self.calls}
        self.assertLessEqual({tree_path(A), tree_path(M), tree_path(B)}, read)

    def test_mode_change_that_came_from_either_side_keeps_author_record(self):
        # The branch made its file executable before the record. The target branch did the same
        # to its own file. The merge keeps both, so nothing changed inside the merge.
        self.github[tree_path(A)] = tree(OWN["sha"], OLD_TAKEN, own_mode=EXECUTABLE)
        self.github[tree_path(M)] = tree(OLD_OWN, TAKEN["sha"], taken_mode=EXECUTABLE)
        self.github[tree_path(B)] = tree(OWN["sha"], TAKEN["sha"], EXECUTABLE, EXECUTABLE)
        self.assertEqual(self.evidence()["committer_acceptance"], "regular")

    def test_truncated_or_unreadable_tree_drops_author_record(self):
        for commit_sha in (A, M, B):
            path = tree_path(commit_sha)
            intact = self.github[path]
            without_flag = {key: value for key, value in intact.items() if key != "truncated"}
            for broken in (dict(intact, truncated=True), without_flag, dict(intact, tree=None),
                           dict(intact, tree=[{"path": "apps/x/y.py"}]), None):
                with self.subTest(commit_sha=commit_sha, broken=broken):
                    self.github[path] = broken
                    self.assert_record_dropped()
            del self.github[path]
            self.assert_record_dropped()
            self.github[path] = intact

    def test_exact_head_reads_nothing_from_github(self):
        self.record["head"] = B
        self.comments = [claim(sha=B)]
        self.assertEqual(self.evidence()["committer_acceptance"], "regular")
        self.assertEqual(self.calls, [])


class SharedDefinition(unittest.TestCase):
    def test_k11_and_author_record_share_one_definition(self):
        pattern = pr_karar.base_update_pattern("main")
        for message, expected in (
            ("Merge branch 'main' into pc/x", True),
            ("Merge remote-tracking branch 'origin/main' into pc/x", True),
            ("Birleştir: origin/main", True),
            ("Merge branch 'mainline' into pc/x", False),
            ("Bir iş", False),
        ):
            with self.subTest(message=message):
                self.assertEqual(bool(pattern.match(message)), expected)
                pr = pull(commits=[{"oid": "2" * 40, "message": message, "author_emails": [ME],
                                    "committed_at": "2026-11-28T13:00:00Z"}])
                kept = pr_karar.decide(pr, settings())["rule"] != "K-11"
                self.assertEqual(kept, expected)

    def test_commit_from_api_carries_parents(self):
        shaped = pr_karar.commit_from_api({"sha": B, "parents": [{"sha": A}, {"sha": M}], "commit": {}})
        self.assertEqual(shaped["parents"], [A, M])
        self.assertEqual(pr_karar.commit_from_api({"sha": B, "commit": {}})["parents"], [])


class GeneratorKeepsRecord(unittest.TestCase):
    """The generator rebuilds the file. It must not delete a record that pr_karar.py still accepts."""

    def build(self, existing, comments):
        pr = {"number": 7, "head": {"sha": B, "ref": "pc/AJA-1"}, "body": ""}
        issue = {"id": "AJA-1", "identifier": "AJA-1", "companyId": "company", "assigneeAgentId": "dev"}

        def read(path):
            _, _, *rest = path.split("/")
            return {"comments": comments, "runs": [], "activity": [], "": issue}[rest[0] if rest else ""]

        return pr_kayit_uret.build_records([(REPO, pr)], existing, "company", {"committer"}, read)

    def test_record_for_an_earlier_head_is_kept_without_a_transition_entry(self):
        record = {"issue_id": "AJA-1", "author_agent_id": "dev", "head": A}
        old_claim = dict(claim(), issueId="AJA-1")
        registry, transition = self.build({KEY: record}, [old_claim])
        self.assertEqual(registry[KEY], record)
        self.assertEqual(transition, {})

    def test_claim_at_the_new_head_replaces_the_record(self):
        record = {"issue_id": "AJA-1", "author_agent_id": "dev", "head": A}
        comments = [dict(claim(), issueId="AJA-1"), dict(claim(sha=B), issueId="AJA-1")]
        registry, _ = self.build({KEY: record}, comments)
        self.assertEqual(registry[KEY]["head"], B)

    def test_earlier_record_is_dropped_without_its_claim_or_with_another_author(self):
        record = {"issue_id": "AJA-1", "author_agent_id": "dev", "head": A}
        other = dict(claim("someone-else"), issueId="AJA-1")
        for existing, comments in (
            ({KEY: record}, []),
            ({KEY: record}, [other]),
            ({KEY: dict(record, issue_id="AJA-2")}, [dict(claim(), issueId="AJA-1")]),
            ({KEY: dict(record, head="short")}, [dict(claim(), issueId="AJA-1")]),
            ({KEY: "broken"}, [dict(claim(), issueId="AJA-1")]),
            ({}, [dict(claim(), issueId="AJA-1")]),
        ):
            with self.subTest(existing=existing, comments=comments):
                registry, transition = self.build(existing, comments)
                self.assertNotIn(KEY, registry)
                self.assertEqual(transition, {})


if __name__ == "__main__":
    unittest.main()
