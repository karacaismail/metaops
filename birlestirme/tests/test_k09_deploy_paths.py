"""Deploy folders and the outbox reader require SecOps review (AJA-6801, SB-40).

A scoped entry has three forms:
- `dir/` covers every file under that folder,
- `**/name` covers a file with that name in any folder,
- any other entry is one exact path.

Run: python3 -I -m unittest discover -s birlestirme/tests
"""
import unittest

from test_k09_son_commit import pr_karar, pull, settings

CORECORE = "atonota/corecore"
METAOPS = "karacaismail/metaops"
NEUTRAL = "docs/notes.md"


class DeployPaths(unittest.TestCase):
    def decide(self, repo, path, **override):
        override.setdefault("paths", [path])
        return pr_karar.decide(pull(repo=repo, **override), settings())

    def test_deploy_folders_require_secops(self):
        for repo, path in (
            (CORECORE, "deploy/jenkins/Jenkinsfile"),
            (CORECORE, "deploy/jenkins/jobs/promote/config.xml"),
            (CORECORE, "deploy/opsbot/bot.py"),
            (CORECORE, "deploy/opsbot/tests/test_bot.py"),
            ("Atonota/CoreCore", "deploy/opsbot/bot.py"),
            ("MetaFrappe/Backend", "deploy/jenkins/Jenkinsfile"),
        ):
            with self.subTest(repo=repo, path=path):
                result = self.decide(repo, path)
                self.assertEqual(result["rule"], "K-09")
                self.assertEqual(result["paths"], [path])

    def test_outbox_reader_requires_secops_in_any_folder(self):
        for path in ("outbox_pull.py", "nobet/outbox_pull.py", "deploy/outbox/outbox_pull.py"):
            with self.subTest(path=path):
                result = self.decide(METAOPS, path)
                self.assertEqual(result["rule"], "K-09")
                self.assertEqual(result["paths"], [path])

    def test_approval_on_the_head_commit_passes_k09(self):
        for repo, path in (
            (CORECORE, "deploy/jenkins/Jenkinsfile"),
            (CORECORE, "deploy/opsbot/bot.py"),
            (METAOPS, "nobet/outbox_pull.py"),
        ):
            with self.subTest(repo=repo, path=path):
                result = self.decide(repo, path, secops_at_head=True)
                self.assertNotEqual(result["rule"], "K-09")
                # The pull request goes on exactly like one that touches no risky path.
                self.assertEqual(result, self.decide(repo, NEUTRAL, secops_at_head=True))

    def test_label_without_head_approval_stays_k09(self):
        result = self.decide(CORECORE, "deploy/opsbot/bot.py", secops_at_head=False)
        self.assertEqual(result["rule"], "K-09")

    def test_other_paths_keep_their_decision(self):
        for repo, path in (
            (CORECORE, "deploy/README.md"),
            (CORECORE, "deploy/jenkinsfile-old/x"),
            (CORECORE, "deploy/jenkins"),
            (CORECORE, "deploy/jenkins.md"),
            (CORECORE, "deploy/opsbot-notes/x.md"),
            (CORECORE, "docs/deploy/jenkins/x"),
            (CORECORE, "outbox_pull.py"),
            (METAOPS, "deploy/jenkins/Jenkinsfile"),
            (METAOPS, "deploy/opsbot/bot.py"),
            (METAOPS, "nobet/outbox_pull.py.bak"),
            (METAOPS, "nobet/old_outbox_pull.py"),
            (METAOPS, "nobet/outbox_pull.py/x"),
            (METAOPS, "nobet/outbox_pull_test.py"),
        ):
            with self.subTest(repo=repo, path=path):
                result = self.decide(repo, path)
                self.assertNotEqual(result["rule"], "K-09")
                self.assertEqual(result, self.decide(repo, NEUTRAL))
                self.assertEqual(pr_karar.risky_changed_paths([path], repo, settings()), set())

    def test_ultrafix_cannot_run_on_deploy_paths(self):
        # Ultrafix runs only in ProPR repositories. metaops is not one of them.
        for repo, path in (
            (CORECORE, "deploy/jenkins/Jenkinsfile"),
            (CORECORE, "deploy/opsbot/bot.py"),
        ):
            with self.subTest(repo=repo, path=path):
                result = self.decide(repo, path, labels=["ultrafix"])
                self.assertEqual(result["rule"], "K-21")
                self.assertEqual(result.get("paths"), [path])

    def test_a_renamed_file_is_caught_by_its_old_path(self):
        # The caller passes both the old and the new path of a renamed file.
        result = self.decide(CORECORE, "docs/bot.py", paths=["deploy/opsbot/bot.py", "docs/bot.py"])
        self.assertEqual(result["rule"], "K-09")
        self.assertEqual(result["paths"], ["deploy/opsbot/bot.py"])

    def test_scoped_lists_hold_the_new_entries(self):
        scoped = settings()["risky_paths_by_repository"]
        self.assertIn("deploy/jenkins/", scoped[CORECORE])
        self.assertIn("deploy/opsbot/", scoped[CORECORE])
        self.assertEqual(scoped[METAOPS], ["**/outbox_pull.py"])


if __name__ == "__main__":
    unittest.main()
