import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

SPEC = importlib.util.spec_from_file_location(
    "kapanis_temizligi", Path(__file__).resolve().parents[1] / "kapanis_temizligi.py"
)
cleanup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cleanup)


class CleanupTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.repo = self.root / "repo"
        self.remote = self.root / "remote"
        self.job = self.root / "aja-5280"
        self.job.mkdir()
        self.worktree = self.job / "worktree"
        self.trash = Mock(side_effect=lambda path: path.rename(self.root / "trash"))
        self.git("init", "-q", "-b", "main", str(self.repo))
        # Synthetic history belongs to the user's configured identity too.
        (self.repo / "tracked").write_text("ilk", encoding="utf-8")
        (self.repo / "tracked-dir").mkdir()
        (self.repo / "tracked-dir" / "file").write_text("ilk", encoding="utf-8")
        (self.repo / ".gitignore").write_text("ignored\n", encoding="utf-8")
        self.git("-C", str(self.repo), "add", ".")
        self.git("-C", str(self.repo), "commit", "-qm", "Başlangıç")
        self.git("clone", "-q", "--bare", str(self.repo), str(self.remote))
        self.git("-C", str(self.repo), "remote", "add", "origin", str(self.remote))
        self.git("-C", str(self.repo), "fetch", "-q", "origin")
        self.git("-C", str(self.repo), "worktree", "add", "-q", "-b", "job",
                 str(self.worktree), "origin/main")

    def git(self, *args):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        identity = "35493655+karacaismail@users.noreply.github.com"
        return subprocess.check_output(
            ["git", "-c", "user.name=karacaismail", "-c", f"user.email={identity}", *args],
            env=env, text=True,
        )

    def clean(self):
        cleanup.clean_job(self.job, self.trash)

    def test_untracked_file_blocks_cleanup(self):
        scratch = self.worktree / "draft"
        scratch.write_text("koru", encoding="utf-8")
        with self.assertRaisesRegex(cleanup.CleanupError, "kayıtsız"):
            self.clean()
        self.assertEqual(scratch.read_text(encoding="utf-8"), "koru")
        self.trash.assert_not_called()

    def test_unpushed_commit_blocks_cleanup(self):
        self.git("-C", str(self.worktree), "commit", "-qm", "Yerel deneme", "--allow-empty")
        with self.assertRaisesRegex(cleanup.CleanupError, "gönderilmemiş"):
            self.clean()
        self.assertTrue(self.worktree.is_dir())
        self.trash.assert_not_called()

    def test_unpushed_commit_only_in_worktree_history_blocks_cleanup(self):
        self.git("-C", str(self.worktree), "commit", "-qm", "Yerel deneme", "--allow-empty")
        self.git("-C", str(self.worktree), "reset", "-q", "--hard", "origin/main")
        with self.assertRaisesRegex(cleanup.CleanupError, "gönderilmemiş"):
            self.clean()
        self.assertTrue(self.worktree.is_dir())
        self.trash.assert_not_called()

    def test_clean_linked_worktree_removed_and_scratch_sent_to_trash(self):
        (self.job / "note.txt").write_text("not", encoding="utf-8")
        self.clean()
        self.assertNotIn(str(self.worktree), self.git("-C", str(self.repo), "worktree", "list"))
        self.assertFalse(self.job.exists())
        self.trash.assert_called_once_with(self.job)
        self.assertEqual((self.root / "trash" / "note.txt").read_text(encoding="utf-8"), "not")

    def test_ignored_file_blocks_cleanup(self):
        (self.worktree / "ignored").write_text("koru", encoding="utf-8")
        with self.assertRaisesRegex(cleanup.CleanupError, "izlemediği"):
            self.clean()
        self.trash.assert_not_called()

    def test_assume_unchanged_file_blocks_cleanup(self):
        self.git("-C", str(self.worktree), "update-index", "--assume-unchanged", "tracked")
        (self.worktree / "tracked").write_text("koru", encoding="utf-8")
        with self.assertRaisesRegex(cleanup.CleanupError, "atladığı"):
            self.clean()
        self.trash.assert_not_called()

    def test_stale_tracking_ref_does_not_count_as_published(self):
        self.git("-C", str(self.worktree), "push", "-q", "-u", "origin", "job")
        self.git("-C", str(self.remote), "update-ref", "-d", "refs/heads/job")
        with self.assertRaises(subprocess.CalledProcessError):
            self.clean()
        self.assertTrue(self.worktree.is_dir())
        self.trash.assert_not_called()

    def test_nested_repository_in_tracked_directory_blocks_cleanup(self):
        nested = self.worktree / "tracked-dir"
        self.git("init", "-q", str(nested))
        with self.assertRaisesRegex(cleanup.CleanupError, "iç içe"):
            self.clean()
        self.assertTrue((nested / ".git").is_dir())
        self.trash.assert_not_called()

    def test_git_repository_nested_below_a_plain_folder_blocks_cleanup(self):
        self.git("init", "-q", str(self.job / "nested" / "repo"))
        with self.assertRaisesRegex(cleanup.CleanupError, "Git"):
            self.clean()
        self.assertTrue(self.worktree.is_dir())
        self.trash.assert_not_called()


if __name__ == "__main__":
    unittest.main()
