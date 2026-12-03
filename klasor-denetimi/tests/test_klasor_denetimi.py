"""Klasör denetimi betiğinin testleri (AJA-5271).

Testler gerçek ev klasörüne yazmaz. Her test geçici bir klasör açar.
Kök klasörler ve izin listesi betiğe parametre ile verilir.
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BETIK = Path(__file__).resolve().parents[1] / "klasor_denetimi.py"
ORNEK = Path(__file__).resolve().parents[1] / "klasor-izin.ornek.txt"

sys.path.insert(0, str(BETIK.parent))
import klasor_denetimi as kd  # noqa: E402


def anlik_goruntu(kok):
    """Ağaçtaki her öğenin yolunu, inode değerini, boyutunu ve zamanını döndürür."""
    sonuc = {}
    for dizin, klasorler, dosyalar in os.walk(kok):
        for ad in klasorler + dosyalar:
            yol = os.path.join(dizin, ad)
            st = os.lstat(yol)
            sonuc[os.path.relpath(yol, kok)] = (st.st_ino, st.st_size, st.st_mtime_ns)
    return sonuc


class DenetimTestleri(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="klasor-denetimi-")
        self.tmp = Path(self._tmp.name)
        self.ev = self.tmp / "ev"
        self.belgeler = self.ev / "Documents"
        self.belgeler.mkdir(parents=True)
        (self.ev / "Developer").mkdir()
        (self.ev / ".zshrc").write_text("x")
        (self.ev / ".claude.json.backup.1788").write_text("x")
        (self.ev / "Virtual Machines.localized").mkdir()
        (self.belgeler / "metaops").mkdir()
        (self.belgeler / "aja5181-kopya").mkdir()
        (self.belgeler / "metaops" / "alt-dosya.log").write_text("alt klasör denetlenmez")
        self.liste = self.tmp / "izin.txt"
        self.liste.write_text(
            "# deneme izin listesi\n"
            "\n"
            "ev/Developer\n"
            "ev/Documents\n"
            "ev/.zshrc\n"
            "ev/.claude.json.backup.*\n"
            "ev/Virtual Machines.localized   # kullanıcı dokunulmasını istemedi\n"
            "belgeler/metaops\n"
            "belgeler/aja5181-kopya  # AJA-5181 işi kapanınca izin biter.\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self._tmp.cleanup()

    def calistir(self, *ek):
        cikti, hata = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(cikti), contextlib.redirect_stderr(hata):
            kod = kd.main([
                "--ev", str(self.ev), "--belgeler", str(self.belgeler),
                "--liste", str(self.liste), *ek,
            ])
        return kod, cikti.getvalue(), hata.getvalue()

    # Kabul ölçütü 1
    def test_temiz_durumda_sifir_doner(self):
        kod, cikti, _ = self.calistir()
        self.assertEqual(kod, 0, cikti)
        self.assertIn("İhlal yok", cikti)

    # Kabul ölçütü 2
    def test_ev_kokune_konan_dosya_ihlaldir(self):
        (self.ev / "deneme.log").write_text("x")
        kod, cikti, _ = self.calistir()
        self.assertEqual(kod, 1)
        self.assertIn(str(self.ev / "deneme.log"), cikti)

    def test_belgeler_kokune_konan_klasor_ihlaldir(self):
        (self.belgeler / "deneme-klasor").mkdir()
        kod, cikti, _ = self.calistir()
        self.assertEqual(kod, 1)
        self.assertIn(str(self.belgeler / "deneme-klasor"), cikti)

    def test_gizli_dosya_da_denetlenir(self):
        (self.ev / ".aja3826").write_text("x")
        kod, cikti, _ = self.calistir()
        self.assertEqual(kod, 1)
        self.assertIn(".aja3826", cikti)

    def test_desen_izni_calisir(self):
        (self.ev / ".claude.json.backup.99999").write_text("x")
        kod, _, _ = self.calistir()
        self.assertEqual(kod, 0)

    def test_izin_kokler_arasinda_karismaz(self):
        # "metaops" yalnız Belgeler kökünde izinlidir, ev kökünde değil.
        (self.ev / "metaops").mkdir()
        kod, cikti, _ = self.calistir()
        self.assertEqual(kod, 1)
        self.assertIn(str(self.ev / "metaops"), cikti)

    def test_alt_klasorlere_inmez(self):
        (self.ev / "Developer" / "yeni.log").write_text("x")
        (self.belgeler / "metaops" / "yeni-klasor").mkdir()
        kod, _, _ = self.calistir()
        self.assertEqual(kod, 0)

    def test_bozuk_sembolik_bag_ihlal_olarak_yazilir(self):
        os.symlink(self.tmp / "yok", self.ev / "kirik-bag")
        kod, cikti, _ = self.calistir()
        self.assertEqual(kod, 1)
        self.assertIn("kirik-bag", cikti)

    # Kabul ölçütü 3
    def test_betik_hicbir_seyi_silmez_ve_tasimaz(self):
        (self.ev / "deneme.log").write_text("x")
        (self.belgeler / "deneme-klasor").mkdir()
        (self.belgeler / "deneme-klasor" / "ic.txt").write_text("y")
        once = anlik_goruntu(self.tmp)
        kod, _, _ = self.calistir()
        sonra = anlik_goruntu(self.tmp)
        self.assertEqual(kod, 1)
        self.assertEqual(once, sonra)

    def test_betik_kaynaginda_silme_ya_da_tasima_cagrisi_yok(self):
        kaynak = BETIK.read_text(encoding="utf-8")
        for yasak in ("remove(", "unlink(", "rmdir(", "rmtree(", "rename(",
                      "replace(", "shutil.move", "os.system", "subprocess",
                      "open(", "write_text", "write_bytes", "mkdir("):
            if yasak == "open(":
                # Yalnız izin listesi okunur; yazma kipi yasaktır.
                self.assertNotRegex(kaynak, r"open\([^)]*['\"][wax+]")
                continue
            self.assertNotIn(yasak, kaynak, yasak)

    def test_listede_olup_yerinde_olmayan_oge_ihlal_degildir(self):
        (self.belgeler / "aja5181-kopya").rmdir()
        kod, cikti, _ = self.calistir()
        self.assertEqual(kod, 0)
        self.assertIn("aja5181-kopya", cikti)

    def test_bitis_kosulu_raporda_gorunur(self):
        kod, cikti, _ = self.calistir()
        self.assertEqual(kod, 0)
        self.assertIn("AJA-5181 işi kapanınca izin biter.", cikti)

    def test_liste_yoksa_iki_doner(self):
        self.liste.unlink()
        kod, _, hata = self.calistir()
        self.assertEqual(kod, 2)
        self.assertIn("İzin listesi", hata)

    def test_bilinmeyen_kok_adi_hata_verir(self):
        self.liste.write_text("masaustu/deneme\n", encoding="utf-8")
        kod, _, hata = self.calistir()
        self.assertEqual(kod, 2)
        self.assertIn("1. satır", hata)

    def test_kok_yoksa_iki_doner(self):
        hata = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(hata):
            kod = kd.main(["--ev", str(self.tmp / "yok"), "--belgeler", str(self.belgeler),
                           "--liste", str(self.liste)])
        self.assertEqual(kod, 2)
        self.assertIn("Kök klasör okunamadı", hata.getvalue())

    def test_komut_satirindan_calisir(self):
        (self.ev / "deneme.log").write_text("x")
        sonuc = subprocess.run(
            [sys.executable, "-I", str(BETIK), "--ev", str(self.ev),
             "--belgeler", str(self.belgeler), "--liste", str(self.liste)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(sonuc.returncode, 1, sonuc.stderr)
        self.assertIn("deneme.log", sonuc.stdout)

    def test_ornek_liste_gecerlidir(self):
        izinler = kd.listeyi_oku(ORNEK)
        self.assertTrue(izinler["ev"])
        self.assertTrue(izinler["belgeler"])


if __name__ == "__main__":
    unittest.main()
