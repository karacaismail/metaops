"""Repository-specific scheduler paths require SecOps review (AJA-4971)."""
import ast
import json
import os
import re
import unittest
from pathlib import Path

from test_k09_son_commit import pr_karar, pull, settings

RULES_DIR = Path(__file__).resolve().parents[1]
CORECORE = "atonota/corecore"
CORECORE_COPY = os.environ.get("CORECORE_KOPYA")
ALLOW_LIST = "dev/ai_readiness/scheduler_allow_list.py"
POLICY = "apps/platform_core/platform_core/ai/policy.py"


class SchedulerPaths(unittest.TestCase):
    def decide(self, repo, path, labels=()):
        return pr_karar.decide(pull(repo=repo, paths=[path], labels=labels), settings())

    def test_scheduler_paths_require_secops(self):
        for repo, path in (
            ("atonota/corecore", ALLOW_LIST),
            ("atonota/corecore", POLICY),
            ("MetaFrappe/Backend", ALLOW_LIST),
            ("Atonota/CoreCore", ALLOW_LIST),
        ):
            with self.subTest(repo=repo, path=path):
                result = self.decide(repo, path)
                self.assertEqual(result["rule"], "K-09")
                self.assertEqual(result["paths"], [path])

    def test_other_path_and_repository_keep_their_decision(self):
        for repo, path in (
            ("atonota/corecore", "dev/ai_readiness/source.py.bak"),
            ("atonota/corecore", ALLOW_LIST + ".bak"),
            ("karacaismail/metaops", ALLOW_LIST),
        ):
            with self.subTest(repo=repo, path=path):
                self.assertEqual(self.decide(repo, path)["rule"], "K-10")

    def test_common_risk_still_applies(self):
        self.assertEqual(self.decide("atonota/corecore", ".github/ci.yml")["rule"], "K-09")

    def test_ultrafix_cannot_run_on_scheduler_path(self):
        for repo in (CORECORE, "Atonota/CoreCore", "MetaFrappe/Backend"):
            with self.subTest(repo=repo):
                result = self.decide(repo, ALLOW_LIST, ["ultrafix"])
                self.assertEqual(result["rule"], "K-21")
                self.assertEqual(result.get("paths"), [ALLOW_LIST])


class SchedulerPathLists(unittest.TestCase):
    def test_k09_lists_match_markdown_and_settings(self):
        rules = json.loads((RULES_DIR / "kurallar.json").read_text(encoding="utf-8"))
        markdown = (RULES_DIR / "kurallar.md").read_text(encoding="utf-8")
        section = markdown.split("### K-09\n", 1)[1].split("### K-10\n", 1)[0]
        # Every repository has its own heading. The text before the first one is the common list.
        common, *scoped = re.split(r"^#### Yalnız `([^`]+)` deposunda riskli yollar$", section, flags=re.MULTILINE)
        documented_common = re.findall(r"^- `([^`]+)`$", common, re.MULTILINE)
        documented_scoped = {
            repo: re.findall(r"^- `([^`]+)`$", text, re.MULTILINE)
            for repo, text in zip(scoped[::2], scoped[1::2])
        }
        self.assertIn(CORECORE, documented_scoped)
        k09 = next(rule for rule in rules["decision_table"]["rules"] if rule["id"] == "K-09")
        for config in (k09, rules["settings"]):
            self.assertEqual(config["risky_paths"], documented_common)
            self.assertEqual(config["risky_paths_by_repository"], documented_scoped)

    @unittest.skipUnless(CORECORE_COPY, "CORECORE_KOPYA belirtilmedi.")
    def test_corecore_allow_list_matches_scoped_paths(self):
        source = Path(CORECORE_COPY) / ALLOW_LIST
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        assignments = {
            node.targets[0].id: node.value
            for node in tree.body
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
        }
        platform = ast.literal_eval(assignments["PLATFORM"])
        paths = set()
        for name in ("ALLOWED_NAMES", "ALLOWED_HOOK_WRITES"):
            for key in assignments[name].keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    paths.add(key.value)
                    continue
                # Read the literal PLATFORM prefix without importing the other repository.
                self.assertIsInstance(key, ast.JoinedStr)
                prefix, suffix = key.values
                self.assertIsInstance(prefix, ast.FormattedValue)
                self.assertEqual(prefix.value.id, "PLATFORM")
                self.assertEqual(prefix.conversion, -1)
                self.assertIsNone(prefix.format_spec)
                paths.add(platform + ast.literal_eval(suffix))
        paths.update((
            ALLOW_LIST,
            "dev/ai_readiness/gate.py",
            "dev/ai_readiness/hook_validation.py",
            "dev/ai_readiness/source.py",
        ))
        # Folder entries end with "/". They are not part of the scheduler allow list (AJA-6801).
        scoped = settings()["risky_paths_by_repository"][CORECORE]
        self.assertEqual(paths, {path for path in scoped if not path.endswith("/")})
