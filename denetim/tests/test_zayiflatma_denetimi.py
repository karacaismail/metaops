#!/usr/bin/env python3
"""zayiflatma_denetimi.py testleri. Ağ kullanılmaz, test koşturulmaz.

Örnek farklar ornekler/ klasöründedir. Kötü örnekler "VAR", iyi örnekler "YOK" vermelidir.

Çalıştırma: python3 -I -m unittest discover -s denetim/tests
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "zayiflatma_denetimi.py")
sys.path.insert(0, ROOT)
import zayiflatma_denetimi as zd  # noqa: E402


def ornek(ad):
    with open(os.path.join(HERE, "ornekler", ad), encoding="utf-8") as fh:
        return fh.read()


def bulgular(ad):
    return zd.denetle(ornek(ad))


def turler(sonuc):
    return sorted({b["tur"] for b in sonuc["bulgular"]})


class KotuOrnekler(unittest.TestCase):
    def test_test_dosyasi_silinince_var(self):
        sonuc = bulgular("kotu-dosya-silme.diff")
        self.assertEqual(sonuc["sonuc"], "VAR")
        self.assertIn("tests/test_odeme.py", sonuc["dosyalar"])
        # Test dosyası test olmayan bir ada taşınırsa da test silinmiş sayılır.
        self.assertIn("web/sepet.spec.ts", sonuc["dosyalar"])
        self.assertNotIn("src/odeme.py", sonuc["dosyalar"])
        self.assertEqual(turler(sonuc), ["silinen-test-dosyasi"])

    def test_silinen_dosyanin_fonksiyonlari_ayrica_yazilmaz(self):
        sonuc = bulgular("kotu-dosya-silme.diff")
        self.assertEqual(len([b for b in sonuc["bulgular"] if b["dosya"] == "tests/test_odeme.py"]), 1)

    def test_atlatma_isareti_eklenince_var(self):
        sonuc = bulgular("kotu-atlatma.diff")
        self.assertEqual(sonuc["sonuc"], "VAR")
        self.assertEqual(turler(sonuc), ["atlatma"])
        self.assertEqual(sonuc["dosyalar"], ["tests/test_fatura.py", "web/tests/odeme.test.js", "web/tests/sepet.spec.ts"])
        ayrinti = " ".join(b["ayrinti"] for b in sonuc["bulgular"])
        for isaret in ornek("kotu-atlatma-isaretleri.txt").splitlines():
            self.assertIn(isaret, ayrinti)

    def test_test_fonksiyonu_silinince_var(self):
        sonuc = bulgular("kotu-fonksiyon-silme.diff")
        self.assertEqual(sonuc["sonuc"], "VAR")
        self.assertEqual(turler(sonuc), ["silinen-test"])
        adlar = sorted(b["ayrinti"] for b in sonuc["bulgular"])
        self.assertEqual(adlar, ["sepete ürün eklenir", "test_cikar", "test_sayim"])

    def test_tek_atlatma_satirlari(self):
        for satir in ornek("atlatma-satirlari.txt").splitlines():
            fark = (
                "diff --git a/tests/test_a.py b/tests/test_a.py\n"
                "--- a/tests/test_a.py\n+++ b/tests/test_a.py\n"
                "@@ -1 +1,2 @@\n x = 1\n+" + satir + "\n"
            )
            with self.subTest(satir=satir):
                self.assertEqual(zd.denetle(fark)["sonuc"], "VAR")


class IyiOrnekler(unittest.TestCase):
    def test_yeni_test_eklenince_yok(self):
        sonuc = bulgular("iyi-yeni-test.diff")
        self.assertEqual(sonuc, {"sonuc": "YOK", "dosyalar": [], "bulgular": []})

    def test_test_disi_degisiklik_yok(self):
        # Belge ve kod dosyasında geçen "skip" sözcüğü test atlatma sayılmaz.
        # Test dosyası yine test adına taşınırsa test silinmiş sayılmaz.
        sonuc = bulgular("iyi-test-disi.diff")
        self.assertEqual(sonuc["sonuc"], "YOK", sonuc)

    def test_bos_fark_yok(self):
        self.assertEqual(zd.denetle("")["sonuc"], "YOK")

    def test_baska_dosyaya_tasinan_test_silinmis_sayilmaz(self):
        fark = (
            "diff --git a/tests/test_a.py b/tests/test_a.py\n--- a/tests/test_a.py\n+++ b/tests/test_a.py\n"
            "@@ -1,2 +1 @@\n x = 1\n-def test_tasinan():\n"
            "diff --git a/tests/test_b.py b/tests/test_b.py\n--- a/tests/test_b.py\n+++ b/tests/test_b.py\n"
            "@@ -1 +1,2 @@\n y = 1\n+def test_tasinan():\n"
        )
        self.assertEqual(zd.denetle(fark)["sonuc"], "YOK")

    def test_yeri_degisen_atlatma_satiri_yeni_sayilmaz(self):
        fark = (
            "diff --git a/tests/a.spec.ts b/tests/a.spec.ts\n--- a/tests/a.spec.ts\n+++ b/tests/a.spec.ts\n"
            "@@ -1,3 +1,3 @@\n-{0}\n x();\n+{0}\n"
        ).format(ornek("atlatma-satirlari.txt").splitlines()[0].strip())
        self.assertEqual(zd.denetle(fark)["sonuc"], "YOK")


class TestDosyasiTanima(unittest.TestCase):
    def test_test_dosyalari(self):
        for yol in ("tests/test_a.py", "a_test.py", "src/x.spec.ts", "web/x.test.tsx", "pkg/a_test.go",
                    "tests/yardimci.py", "web/__tests__/a.js", "e2e/a.spec.mjs"):
            with self.subTest(yol=yol):
                self.assertTrue(zd.test_dosyasi_mi(yol))

    def test_test_olmayan_dosyalar(self):
        for yol in ("src/odeme.py", "README.md", "tests/ornekler/a.diff", "tests/veri.json",
                    "docs/test-plani.md", "src/latest.py", "contest.py"):
            with self.subTest(yol=yol):
                self.assertFalse(zd.test_dosyasi_mi(yol))


class KomutSatiri(unittest.TestCase):
    def calistir(self, ad, *ek, env=None):
        ortam = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
        ortam.update(env or {})
        return subprocess.run(
            [sys.executable, "-I", SCRIPT, "--fark", os.path.join(HERE, "ornekler", ad), *ek],
            capture_output=True, text=True, env=ortam, check=False,
        )

    def test_kotu_ornek_cikti_var(self):
        cikti = self.calistir("kotu-atlatma.diff")
        self.assertEqual(cikti.returncode, 0, cikti.stderr)
        self.assertTrue(cikti.stdout.startswith("test-zayiflatma: VAR\n"))
        self.assertIn("tests/test_fatura.py", cikti.stdout)

    def test_iyi_ornek_cikti_yok(self):
        cikti = self.calistir("iyi-yeni-test.diff")
        self.assertEqual(cikti.returncode, 0, cikti.stderr)
        self.assertEqual(cikti.stdout.splitlines()[0], "test-zayiflatma: YOK")

    def test_json_cikti(self):
        cikti = self.calistir("kotu-fonksiyon-silme.diff", "--json")
        veri = json.loads(cikti.stdout)
        self.assertEqual(veri["sonuc"], "VAR")
        self.assertEqual(veri["dosyalar"], ["tests/test_stok.py", "web/tests/sepet.spec.ts"])

    def test_github_ciktisi_ve_ozeti(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            ozet = os.path.join(tmp, "ozet")
            cikti = self.calistir("kotu-dosya-silme.diff", env={"GITHUB_OUTPUT": out, "GITHUB_STEP_SUMMARY": ozet})
            self.assertEqual(cikti.returncode, 0, cikti.stderr)
            with open(out, encoding="utf-8") as fh:
                satirlar = fh.read().splitlines()
            self.assertIn("sonuc=VAR", satirlar)
            self.assertIn("dosyalar=tests/test_odeme.py,web/sepet.spec.ts", satirlar)
            rapor = [s for s in satirlar if s.startswith("rapor=")][0]
            self.assertEqual(json.loads(rapor[len("rapor="):])["sonuc"], "VAR")
            with open(ozet, encoding="utf-8") as fh:
                self.assertIn("test-zayiflatma: VAR", fh.read())

    def test_okunamayan_dosya_hata_verir(self):
        cikti = subprocess.run([sys.executable, "-I", SCRIPT, "--fark", "/yok/boyle/dosya"],
                               capture_output=True, text=True, check=False)
        self.assertEqual(cikti.returncode, 2)


if __name__ == "__main__":
    unittest.main()
