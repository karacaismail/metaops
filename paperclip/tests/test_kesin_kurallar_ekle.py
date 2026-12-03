#!/usr/bin/env python3
"""Tests for paperclip/kesin_kurallar_ekle.py (AJA-6888).

The script adds two rule sections to every Paperclip agent file:
"## Kesin kural: iş sırası" (AJA-6860) and
"## Kesin kural: talepler SAFe takımı üzerinden akar" (AJA-6845).
Each SecOps condition from AJA-3474 has its own test class.
A fake Paperclip API serves the agent list. Agent folders live in a temp dir.
Run: python3 -I -B -m unittest discover -s paperclip/tests -p test_kesin_kurallar_ekle.py
"""
import difflib
import http.server
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PAPERCLIP_DIR = os.path.dirname(HERE)
SCRIPT = os.path.join(PAPERCLIP_DIR, "kesin_kurallar_ekle.py")
SHARED = os.path.join(PAPERCLIP_DIR, "bekleme_kurali_ekle.py")
RULE_FILES = [
    os.path.join(PAPERCLIP_DIR, "kurallar", "is-sirasi-kurali.md"),
    os.path.join(PAPERCLIP_DIR, "kurallar", "talep-yolu-kurali.md"),
]
HEADINGS = [
    "## Kesin kural: iş sırası",
    "## Kesin kural: talepler SAFe takımı üzerinden akar",
]
COMPANY = "7a5ebc45-0000-4000-8000-000000000000"

BASE_TEXT = """# Team A Prompt Engineer

Siz bir ajansınız.

## Herkes için kurallar

1. Yalnız size verilen görevi yapın.
2. Yorumları Türkçe yazın.

## Kesin kural: Co-Authored-By satırı eklenmez

- Commit mesajına hiçbir `Co-Authored-By` satırı eklemeyin.

## Kesin kural: commit, PR ve birleştirme

1. Kimse `main` dalına doğrudan commit atmaz.

```markdown
## Kesin kural: iş sırası
```

## Kesin kural: iş değeri ölmez (çalışma sistemi)

### Rolünüzün görevi: uygulayıcı

- Aynı anda tek işte çalışın.
"""


def rule_lines(n):
    with open(RULE_FILES[n], encoding="utf-8") as fh:
        return fh.read().rstrip("\n").split("\n")


def rule_text(n):
    return "\n".join(rule_lines(n)) + "\n"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeApi:
    """Serves GET /api/companies/<id>/agents with a given payload."""

    def __init__(self, agents):
        payload = json.dumps(agents).encode()
        self.seen_auth = []
        seen = self.seen_auth

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                seen.append(self.headers.get("Authorization"))
                if self.path == f"/api/companies/{COMPANY}/agents":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(payload)
                else:
                    self.send_response(404)
                    self.end_headers()

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "agents")
        self.backup = os.path.join(self.tmp.name, "yedek")
        os.makedirs(self.root)
        self.agents = []

    def add_agent(self, agent_id, name, content, path=None):
        folder = os.path.join(self.root, agent_id, "instructions")
        os.makedirs(folder, exist_ok=True)
        target = path or os.path.join(folder, "AGENTS.md")
        if content is not None:
            with open(target, "w", encoding="utf-8", newline="") as fh:
                fh.write(content)
            os.chmod(target, 0o600)
        self.agents.append({
            "id": agent_id,
            "name": name,
            "companyId": COMPANY,
            "adapterConfig": {"instructionsFilePath": target},
        })
        return target

    def run_script(self, *args, agents=None):
        payload = self.agents if agents is None else agents
        with FakeApi(payload) as api:
            env = {
                "PATH": os.environ.get("PATH", ""),
                "PAPERCLIP_API_KEY": "test-anahtari",
                "PAPERCLIP_COMPANY_ID": COMPANY,
            }
            proc = subprocess.run(
                [sys.executable, "-I", "-B", SCRIPT, "--url", api.url,
                 "--ajan-koku", self.root, "--yedek-klasoru", self.backup, *args],
                capture_output=True, text=True, env=env, timeout=60,
            )
            self.auth = api.seen_auth
        return proc

    def read(self, path):
        with open(path, encoding="utf-8", newline="") as fh:
            return fh.read()

    def count(self, path, heading):
        """Same as `grep -c` with the heading: lines that hold the heading text."""
        return sum(1 for line in self.read(path).split("\n") if heading in line)


AID = [f"00000000-0000-4000-8000-00000000000{i}" for i in range(10)]


class TestKosul1HedefListesi(Base):
    """1. Targets come only from the Paperclip agent list."""

    def test_targets_are_agent_list(self):
        a = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        stray = os.path.join(self.root, AID[2], "instructions")
        os.makedirs(stray)
        with open(os.path.join(stray, "AGENTS.md"), "w", encoding="utf-8") as fh:
            fh.write(BASE_TEXT)
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Hedef sayısı: 1", proc.stdout)
        self.assertIn(HEADINGS[0], self.read(a))
        self.assertEqual(self.read(os.path.join(stray, "AGENTS.md")), BASE_TEXT)
        self.assertEqual(self.auth, ["Bearer test-anahtari"])

    def test_no_path_or_glob_arguments(self):
        proc = self.run_script(os.path.join(self.root, "*"))
        self.assertEqual(proc.returncode, 2)

    def test_bad_agent_id_stops(self):
        self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        bad = [dict(self.agents[0], id="../kaçak")]
        proc = self.run_script("--yaz", agents=bad)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("Geçersiz ajan kimliği", proc.stderr)

    def test_other_company_stops(self):
        a = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        self.agents[0]["companyId"] = "11111111-0000-4000-8000-000000000000"
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.read(a), BASE_TEXT)


class TestKosul2Yol(Base):
    """2. Real path is resolved; outside the agent folder or symlink stops."""

    def test_path_outside_agent_folder_stops_everything(self):
        a = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        outside = os.path.join(self.tmp.name, "dis.md")
        with open(outside, "w", encoding="utf-8") as fh:
            fh.write(BASE_TEXT)
        self.add_agent(AID[2], "Ajan İki", None, path=outside)
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("dışında", proc.stderr)
        self.assertEqual(self.read(a), BASE_TEXT)
        self.assertEqual(self.read(outside), BASE_TEXT)

    def test_symlink_target_refused(self):
        real = os.path.join(self.tmp.name, "gercek.md")
        with open(real, "w", encoding="utf-8") as fh:
            fh.write(BASE_TEXT)
        folder = os.path.join(self.root, AID[1], "instructions")
        os.makedirs(folder)
        link = os.path.join(folder, "AGENTS.md")
        os.symlink(real, link)
        self.add_agent(AID[1], "Ajan Bir", None, path=link)
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("symlink", proc.stderr)
        self.assertEqual(self.read(real), BASE_TEXT)


class TestKosul3KuralDosyasi(Base):
    """3. Text comes only from the two rule files in the repo."""

    def test_rule_files_shape(self):
        for n, heading in enumerate(HEADINGS):
            lines = rule_lines(n)
            self.assertEqual(lines[0], heading)
            self.assertEqual(sum(1 for line in lines if line.startswith("## ")), 1)
            self.assertNotIn("```", "\n".join(lines))

    def test_talep_rule_has_evaluation_rule(self):
        # AJA-7014: owner corrected the chain at 21.00 on 3 December 2026 (AJA-6845).
        lines = rule_lines(1)
        self.assertEqual(lines.count("### Değerlendirme kuralı"), 1)
        self.assertEqual(lines.count("### İş aşağı nasıl iner?"), 1)
        self.assertEqual(lines.count("### Sonuç yukarı nasıl çıkar?"), 1)
        self.assertEqual(lines.count("### Sorular da aynı yoldan gider"), 1)
        self.assertNotIn("### Soru zinciri", lines)
        self.assertNotIn("Proje sahibinin onayına", "\n".join(lines))

    def test_inserted_blocks_equal_rule_files(self):
        a = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.read(a), BASE_TEXT + "\n" + rule_text(0) + "\n" + rule_text(1))

    def test_script_reads_only_these_files(self):
        with open(SCRIPT, encoding="utf-8") as fh:
            source = fh.read()
        self.assertIn('"is-sirasi-kurali.md"', source)
        self.assertIn('"talep-yolu-kurali.md"', source)
        self.assertNotIn("stdin", source)


class TestKosul4DenemeKipi(Base):
    """4. Dry run is the default. --yaz writes."""

    def test_default_changes_nothing(self):
        a = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        before = (self.read(a), os.stat(a).st_mtime_ns)
        proc = self.run_script("--fark")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("DENEME KİPİ", proc.stdout)
        self.assertIn("+" + HEADINGS[0], proc.stdout)
        self.assertIn("+" + HEADINGS[1], proc.stdout)
        self.assertEqual((self.read(a), os.stat(a).st_mtime_ns), before)
        self.assertFalse(os.path.exists(self.backup))
        self.assertEqual(os.listdir(os.path.dirname(a)), ["AGENTS.md"])

    def test_yaz_writes(self):
        a = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("YAZMA KİPİ", proc.stdout)
        self.assertIn("eklendi", proc.stdout)
        for heading in HEADINGS:
            self.assertEqual(sum(1 for line in self.read(a).split("\n") if line == heading),
                             2 if heading == HEADINGS[0] else 1)  # BASE_TEXT has one in a code fence


class TestKosul5Yedek(Base):
    """5. Backup before write, outside Git, mode 0600."""

    def test_backup_copy_and_mode(self):
        a = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        files = [os.path.join(dp, f) for dp, _, fs in os.walk(self.backup) for f in fs]
        self.assertEqual(len(files), 1)
        self.assertEqual(self.read(files[0]), BASE_TEXT)
        self.assertEqual(stat.S_IMODE(os.stat(files[0]).st_mode), 0o600)
        self.assertIn(AID[1], files[0])
        self.assertNotEqual(self.read(a), BASE_TEXT)

    def test_backup_inside_git_refused(self):
        a = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        repo = os.path.join(self.tmp.name, "depo")
        os.makedirs(os.path.join(repo, ".git"))
        self.backup = os.path.join(repo, "alt", "yedek")
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("Git", proc.stderr)
        self.assertEqual(self.read(a), BASE_TEXT)
        self.assertFalse(os.path.exists(self.backup))

    def test_no_backup_for_unchanged_file(self):
        done = BASE_TEXT + "\n" + rule_text(0) + "\n" + rule_text(1)
        self.add_agent(AID[1], "Ajan Bir", done)
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("zaten-var", proc.stdout)
        self.assertFalse(os.path.exists(self.backup))

    def test_default_backup_folder_name(self):
        with open(SCRIPT, encoding="utf-8") as fh:
            source = fh.read()
        self.assertIn('"yedekler", "kesin-kurallar"', source)


class TestKosul6AtomikYazma(Base):
    """6. Write to a temp file then replace; keep mode 0600."""

    def test_mode_kept_and_no_temp_left(self):
        a = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        inode_before = os.stat(a).st_ino
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(stat.S_IMODE(os.stat(a).st_mode), 0o600)
        self.assertEqual(os.listdir(os.path.dirname(a)), ["AGENTS.md"])
        self.assertNotEqual(os.stat(a).st_ino, inode_before)
        self.assertFalse(os.path.islink(a))

    def test_uses_shared_safe_writer(self):
        # The checked writer of the waiting-rule script (AJA-3479, AJA-3710) is reused as is.
        module = load(SCRIPT, "kesin_kurallar_ekle_t6")
        shared_source = open(SHARED, encoding="utf-8").read()
        self.assertIn("os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)", shared_source)
        self.assertEqual(module.write_file.__code__.co_filename, SHARED)
        self.assertEqual(module.resolve_targets.__code__.co_filename, SHARED)

    def test_folder_swapped_for_symlink_before_write(self):
        module = load(SCRIPT, "kesin_kurallar_ekle_t6b")
        target = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        folder = os.path.dirname(target)
        elsewhere = os.path.join(self.tmp.name, "baska")
        os.makedirs(elsewhere)
        decoy = os.path.join(elsewhere, "AGENTS.md")
        with open(decoy, "w", encoding="utf-8") as fh:
            fh.write(BASE_TEXT)
        moved = os.path.join(self.tmp.name, "tasinan")
        real_transform = module.transform

        def swapping_transform(text, rules):
            result = real_transform(text, rules)
            os.rename(folder, moved)
            os.symlink(elsewhere, folder)
            return result

        module.transform = swapping_transform
        with FakeApi(self.agents) as api:
            old_err, old_out = sys.stderr, sys.stdout
            sys.stderr = sys.stdout = open(os.devnull, "w")
            try:
                code = module.main(["--url", api.url, "--sirket", COMPANY,
                                    "--ajan-koku", self.root, "--yedek-klasoru", self.backup,
                                    "--yaz"])
            finally:
                sys.stderr.close()
                sys.stderr, sys.stdout = old_err, old_out
        self.assertEqual(code, 1)
        self.assertEqual(self.read(decoy), BASE_TEXT)
        self.assertEqual(self.read(os.path.join(moved, "AGENTS.md")), BASE_TEXT)


class TestKosul7TahminYok(Base):
    """7. No guessing: a section is added only when its exact heading is missing."""

    def test_existing_section_not_added_again(self):
        half = BASE_TEXT + "\n" + rule_text(1)
        a = self.add_agent(AID[1], "Ajan Bir", half)
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.read(a), half + "\n" + rule_text(0))
        self.assertEqual(self.count(a, HEADINGS[1]), 1)

    def test_heading_inside_code_fence_is_not_a_section(self):
        # BASE_TEXT holds the iş sırası heading only inside a code fence.
        a = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(sum(1 for line in self.read(a).split("\n") if line == HEADINGS[0]), 2)

    def test_idempotent(self):
        a = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        b = self.add_agent(AID[2], "Ajan İki", BASE_TEXT.replace("\n", "\r\n"))
        self.assertEqual(self.run_script("--yaz").returncode, 0)
        after = (self.read(a), self.read(b))
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.count("\nzaten-var\t"), 2)
        self.assertNotIn("eklendi", proc.stdout)
        self.assertEqual((self.read(a), self.read(b)), after)


class TestKosul8YalnizYeniBolumler(Base):
    """8. The diff holds only the new sections. Other sections do not change."""

    def assert_only_added(self, old, new):
        diff = list(difflib.unified_diff(old.split("\n"), new.split("\n"), lineterm="", n=0))
        removed = [d for d in diff[2:] if d.startswith("-")]
        self.assertEqual(removed, [])
        hunks = [d for d in diff if d.startswith("@@")]
        self.assertEqual(len(hunks), 1)
        added = [d[1:] for d in diff[2:] if d.startswith("+")]
        # Blank separator lines may align with either side of the diff; content lines may not.
        self.assertEqual([line for line in added if line],
                         [line for line in rule_lines(0) + rule_lines(1) if line])
        self.assertEqual([line for line in added if line.startswith("## ")], HEADINGS)

    def test_only_two_sections_added(self):
        a = self.add_agent(AID[1], "Ajan Bir", BASE_TEXT)
        self.assertEqual(self.run_script("--yaz").returncode, 0)
        new = self.read(a)
        self.assertTrue(new.startswith(BASE_TEXT))
        self.assert_only_added(BASE_TEXT, new)
        for heading in ("## Kesin kural: Co-Authored-By satırı eklenmez",
                        "## Kesin kural: commit, PR ve birleştirme"):
            self.assertEqual(self.count(a, heading), 1)

    def test_no_trailing_newline(self):
        text = BASE_TEXT.rstrip("\n")
        a = self.add_agent(AID[1], "Ajan Bir", text)
        self.assertEqual(self.run_script("--yaz").returncode, 0)
        self.assertEqual(self.read(a), text + "\n\n" + rule_text(0) + "\n" + rule_text(1))

    def test_trailing_blank_lines_kept(self):
        text = BASE_TEXT + "\n\n"
        a = self.add_agent(AID[1], "Ajan Bir", text)
        self.assertEqual(self.run_script("--yaz").returncode, 0)
        self.assertEqual(self.read(a), BASE_TEXT + "\n" + rule_text(0) + "\n" + rule_text(1) + "\n\n")

    def test_crlf_file_gets_crlf_lines(self):
        text = BASE_TEXT.replace("\n", "\r\n")
        a = self.add_agent(AID[1], "Ajan Bir", text)
        self.assertEqual(self.run_script("--yaz").returncode, 0)
        expected = (BASE_TEXT + "\n" + rule_text(0) + "\n" + rule_text(1)).replace("\n", "\r\n")
        self.assertEqual(self.read(a), expected)

    def test_many_agents_each_once(self):
        paths = [self.add_agent(AID[i], f"Ajan {i}", BASE_TEXT) for i in range(1, 8)]
        proc = self.run_script("--yaz")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("eklendi=7", proc.stdout)
        for p in paths:
            self.assertEqual(sum(1 for line in self.read(p).split("\n") if line == HEADINGS[1]), 1)


if __name__ == "__main__":
    unittest.main()
