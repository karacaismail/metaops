#!/usr/bin/env python3
"""Reads the installed Paperclip code and tests the quota-switch rules (AJA-6547).

These tests only read the installed package. They never change it.
PAPERCLIP_PAKET_KOKU must point at the node_modules/@paperclipai folder.
Some tests describe changes that Paperclip does not have yet. Those tests fail
on purpose until Paperclip gains the change. Each one names its feedback item.
Run: PAPERCLIP_PAKET_KOKU=<folder> python3 -I -B -m unittest discover -s paperclip/kota_gecisi/kopya_testleri -p test_kurulu_kod.py
"""
import json
import os
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
YARDIMCI = os.path.join(os.path.dirname(HERE), "kurulu_kod.mjs")

_SONUC = None


def kurulu():
    """Runs the helper once and returns its findings."""
    global _SONUC
    if _SONUC is None:
        kok = os.environ.get("PAPERCLIP_PAKET_KOKU")
        if not kok or not os.path.isdir(os.path.join(kok, "server", "dist")):
            raise AssertionError("PAPERCLIP_PAKET_KOKU kurulu @paperclipai klasorunu gostermeli")
        cikti = subprocess.run(["node", YARDIMCI, kok], capture_output=True, text=True, timeout=180)
        if cikti.returncode != 0:
            raise AssertionError(cikti.stderr[-2000:])
        _SONUC = json.loads(cikti.stdout.strip().splitlines()[-1])
    return _SONUC


class IzinCevirisi(unittest.TestCase):
    """AJA-6539 plan, section 4."""

    def test_ceviri_tablosu_uc_saglayiciyi_kapsar(self):
        tablo = kurulu()["izin_tablosu"]
        self.assertEqual(tablo["codex"]["configKey"], "codexPermissionMode")
        self.assertEqual(tablo["acpx"]["configKey"], "acpxPermissionMode")
        self.assertEqual(tablo["opencode"]["configKey"], "opencodePermissionMode")

    def test_tam_izinli_ajan_uc_saglayicida_tam_izinle_baslar(self):
        # Steps 1-4: the same agent setting, three providers, real values compared.
        ceviri = kurulu()["tam_izin"]
        self.assertEqual(ceviri["codex"]["adapterConfig"]["codexPermissionMode"], "never")
        self.assertEqual(ceviri["claude"]["adapterConfig"]["acpxPermissionMode"], "approve-all")
        self.assertEqual(ceviri["opencode"]["adapterConfig"]["opencodePermissionMode"], "allow")
        for ad in ("codex", "claude", "opencode"):
            self.assertEqual(ceviri[ad]["adapterType"], "paperclip_runner")

    def test_karsilanamayan_izinde_calisma_baslamaz(self):
        # Step 5: a setting the runner cannot honor is refused, not widened.
        for ad, alan in (("codex_onay_kapali", "dangerouslyBypassApprovalsAndSandbox"),
                         ("claude_onay_kapali", "dangerouslySkipPermissions"),
                         ("codex_dosya_siniri", "filesystemScope"),
                         ("codex_ag_siniri", "networkScope"),
                         ("claude_dosya_siniri", "filesystemScope")):
            sonuc = kurulu()["karsilanamayan"][ad]
            self.assertEqual(sonuc.get("kod"), "agent_runner_config_incompatible", (ad, sonuc))
            self.assertIn(alan, sonuc["hata"])

    def test_codex_dar_izinle_baslamaz(self):
        sonuc = kurulu()["karsilanamayan"]["codex_dar_mod"]
        self.assertEqual(sonuc.get("kod"), "paperclip_runner_codex_permission_mode_unqualified", sonuc)

    def test_havuz_yalniz_saglayici_ve_modeli_degistirir(self):
        once, sonra = kurulu()["havuz_ayari"]["once"], kurulu()["havuz_ayari"]["sonra"]
        degisen = {k for k in set(once) | set(sonra) if once.get(k) != sonra.get(k)}
        self.assertLessEqual(degisen, {"provider", "acpxAgent", "model", "modelReasoningEffort"})
        for alan in ("codexPermissionMode", "acpxPermissionMode", "env", "cwd"):
            self.assertEqual(once[alan], sonra[alan])

    def test_dar_izinli_ajan_baska_saglayicida_genislemez(self):
        # Feedback item 4 (found by this task): the permission keys are per provider.
        # An agent limited to "approve-reads" on Claude starts on Codex with "never".
        # Expected: the run does not start, or the limit carries over.
        sonuc = kurulu()["dar_izin_gecisi"]
        self.assertTrue(sonuc.get("baslamadi") or sonuc.get("codexApprovalPolicy") != "never",
                        "Claude icin dar izin, Codex uyesinde tam izne genisledi: %s" % sonuc)


class HesapBagi(unittest.TestCase):
    """AJA-6539 plan, section 5, solution step 2. Feedback item 1."""

    def test_kota_hatasinda_gorevin_hesap_bagi_kaldirilir(self):
        self.assertGreater(kurulu()["hesap_bagi_silen_satir"], 0,
                           "Kurulu kodda ai_connection_task_pins kaydini silen satir yok")


class GeminiYolu(unittest.TestCase):
    """AJA-6539 plan, section 6. Feedback item 3."""

    def test_google_hesabi_agy_yoluyla_havuza_girer(self):
        sonuc = kurulu()["google_agy_uyesi"]
        self.assertNotIn("hata", sonuc, "Havuz, Google hesabini agy (antigravity) yoluna baglamiyor")


if __name__ == "__main__":
    unittest.main()
