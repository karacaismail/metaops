#!/usr/bin/env python3
"""A P3 finding of ProPR does not send the work back to the developer (AJA-6505).

Team SAFe RTE made the decision in AJA-6221. The rule text must be the same in
kurallar.md and kurallar.json. No network is used.

Run: python3 -I -m unittest discover -s birlestirme/tests
"""
import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def rule_file():
    with open(os.path.join(ROOT, "kurallar.json"), encoding="utf-8") as fh:
        return json.load(fh)


def rule_text():
    with open(os.path.join(ROOT, "kurallar.md"), encoding="utf-8") as fh:
        return fh.read()


class FindingRules(unittest.TestCase):
    def test_both_files_hold_b1_to_b5(self):
        section = rule_file()["finding_rules"]
        rules = section["items"]
        self.assertEqual([rule["id"] for rule in rules], ["B-%d" % n for n in range(1, 6)])
        text = rule_text()
        self.assertIn("## ProPR bulgu kuralları", text)
        self.assertIn(section["note"], text)
        for rule in rules:
            with self.subTest(rule["id"]):
                self.assertIn("### %s. %s" % (rule["id"], rule["title"]), text)
                self.assertTrue(rule["items"])
                for line in rule["items"]:
                    self.assertIn(line, text)

    def test_only_p3_findings_do_not_return_the_work(self):
        rules = {rule["id"]: " ".join(rule["items"]) for rule in rule_file()["finding_rules"]["items"]}
        self.assertIn("tek yorumda", rules["B-1"])
        self.assertIn("bir kez", rules["B-2"])
        self.assertIn("geliştiriciye dönmez", rules["B-3"])
        self.assertIn("tek bir izleme işi", rules["B-4"])
        self.assertIn("P3", rules["B-5"])

    def test_committer_role_names_the_rules(self):
        committer = next(role for role in rule_file()["roles"] if role["id"] == "committer")
        self.assertTrue(any("B-1" in line for line in committer["does"]))
        self.assertTrue(any("B-3" in line for line in committer["never"]))
        text = rule_text().split("### Committer\n", 1)[1].split("### ProPR\n", 1)[0]
        for line in committer["does"] + committer["never"]:
            self.assertIn("- " + line, text)

    def test_version_note_names_the_issue(self):
        changes = rule_file()["meta"]["changes"]
        self.assertTrue(any(note.startswith("1.2.9") and "AJA-6505" in note for note in changes))


if __name__ == "__main__":
    unittest.main()
