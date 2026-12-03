#!/usr/bin/env python3
"""Tests for the fake Codex used by the quota-switch tests (AJA-6547).

The fake never reaches a real provider. PAPERCLIP_CODEX_PARSE_JS must point at
parse.js of @paperclipai/adapter-codex-local, so the real parser judges the output.
Run: python3 -I -B -m unittest discover -s paperclip/kota_gecisi/tests
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SAHTE = os.path.join(os.path.dirname(HERE), "sahte_codex.py")

AYRISTIR = """
const parseJs = process.argv.at(-1);
const { parseCodexJsonl, isCodexProviderQuotaError } = await import(parseJs);
let girdi = "";
for await (const parca of process.stdin) girdi += parca;
const { stdout, stderr } = JSON.parse(girdi);
const sonuc = parseCodexJsonl(stdout);
console.log(JSON.stringify({
  oturum: sonuc.sessionId ?? null,
  hata: sonuc.errorMessage ?? null,
  kota: isCodexProviderQuotaError({ stdout, stderr, errorMessage: sonuc.errorMessage }),
}));
"""


def calistir(tmp, kota, ek=None, girdi="Bir is yap."):
    env = {"PATH": os.environ["PATH"], "SAHTE_DURUM": tmp, "SAHTE_KAYIT": os.path.join(tmp, "kayit.jsonl")}
    env.update(ek or {})
    if kota:
        open(os.path.join(tmp, "kota-dolu"), "w").close()
    return subprocess.run([sys.executable, "-I", "-B", SAHTE, "exec", "--json", "-"], input=girdi,
                          capture_output=True, text=True, env=env, timeout=30)


def ayristir(sonuc):
    parse_js = os.environ["PAPERCLIP_CODEX_PARSE_JS"]
    cikti = subprocess.run(["node", "--input-type=module", "-e", AYRISTIR, "--", parse_js],
                           input=json.dumps({"stdout": sonuc.stdout, "stderr": sonuc.stderr}),
                           capture_output=True, text=True, timeout=60)
    if cikti.returncode != 0:
        raise AssertionError(cikti.stderr)
    return json.loads(cikti.stdout)


class SahteCodex(unittest.TestCase):
    def test_surum_sorusuna_cevap_verir(self):
        sonuc = subprocess.run([sys.executable, "-I", "-B", SAHTE, "--version"], capture_output=True, text=True)
        self.assertEqual(sonuc.returncode, 0)
        self.assertIn("codex-cli", sonuc.stdout)

    def test_kota_yokken_basariyla_biter(self):
        with tempfile.TemporaryDirectory() as tmp:
            sonuc = calistir(tmp, kota=False)
            self.assertEqual(sonuc.returncode, 0, sonuc.stderr)
            turler = [json.loads(s)["type"] for s in sonuc.stdout.splitlines()]
            self.assertEqual(turler[0], "thread.started")
            self.assertEqual(turler[-1], "turn.completed")

    def test_kota_doluyken_codex_kota_hatasiyla_cikar(self):
        with tempfile.TemporaryDirectory() as tmp:
            sonuc = calistir(tmp, kota=True)
            self.assertEqual(sonuc.returncode, 1)
            self.assertIn("You've hit your usage limit", sonuc.stderr)

    def test_gercek_ayristirici_kota_hatasini_provider_quota_sayar(self):
        # AJA-6539 plan, section 3, test step 2.
        with tempfile.TemporaryDirectory() as tmp:
            okunan = ayristir(calistir(tmp, kota=True))
            self.assertTrue(okunan["kota"], okunan)
            self.assertEqual(okunan["oturum"], "sahte-codex-oturum-1")

    def test_gercek_ayristirici_basarili_ciktiyi_kota_saymaz(self):
        with tempfile.TemporaryDirectory() as tmp:
            okunan = ayristir(calistir(tmp, kota=False))
            self.assertFalse(okunan["kota"], okunan)

    def test_her_cagriyi_kayit_dosyasina_yazar_ve_anahtari_gizler(self):
        with tempfile.TemporaryDirectory() as tmp:
            calistir(tmp, kota=True, ek={"OPENAI_API_KEY": "sahte-deger", "PAPERCLIP_RUN_ID": "r1"})
            with open(os.path.join(tmp, "kayit.jsonl"), encoding="utf-8") as fh:
                satir = json.loads(fh.readline())
            self.assertEqual(satir["env"]["PAPERCLIP_RUN_ID"], "r1")
            self.assertNotIn("sahte-deger", json.dumps(satir))

    def test_commit_modu_ayni_commiti_ikinci_kez_atmaz(self):
        # AJA-6539 plan, section 5, rule 7: the new session checks the branch first.
        with tempfile.TemporaryDirectory() as tmp:
            depo = os.path.join(tmp, "depo")
            os.mkdir(depo)
            git = ["git", "-C", depo]
            subprocess.run(git + ["init", "-q"], check=True)
            kimlik = {"GIT_AUTHOR_NAME": "karacaismail", "GIT_COMMITTER_NAME": "karacaismail"}
            kimlik["GIT_AUTHOR_EMAIL"] = kimlik["GIT_COMMITTER_EMAIL"] = "35493655+karacaismail@users.noreply.github.com"
            ek = dict(kimlik, SAHTE_COMMIT="1", SAHTE_DEPO=depo, SAHTE_TEKRAR_ANAHTARI="r1:7")
            if os.environ.get("HOME"):
                ek["HOME"] = os.environ["HOME"]
            calistir(tmp, kota=True, ek=ek)
            calistir(tmp, kota=True, ek=ek)
            konular = subprocess.run(git + ["log", "--format=%s"], capture_output=True, text=True).stdout.split("\n")
            self.assertEqual([k for k in konular if k].count("sahte-commit [tekrar-anahtari: r1:7]"), 1)


if __name__ == "__main__":
    unittest.main()
