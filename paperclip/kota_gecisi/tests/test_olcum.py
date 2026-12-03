#!/usr/bin/env python3
"""Tests for paperclip/kota_gecisi/olcum.py, the three quota-switch measures (AJA-6547).

The measures come from section 8 of the AJA-6539 plan. All three must be zero.
Run: python3 -I -B -m unittest discover -s paperclip/kota_gecisi/tests
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PAKET = os.path.dirname(HERE)
sys.path.insert(0, PAKET)

import olcum  # noqa: E402


def calisma(kod=None, durum="failed"):
    return {"id": "r", "status": durum, "errorCode": kod}


class BeklemeKaydi(unittest.TestCase):
    def test_bekleme_kodlu_calisma_sayilir(self):
        runs = [calisma("provider_limit_wait", "cancelled"), calisma("ai_connection_pool_exhausted"),
                calisma("provider_quota"), calisma(None, "succeeded")]
        self.assertEqual(olcum.bekleme_kaydi(runs), 2)

    def test_kota_hatasi_tek_basina_bekleme_degildir(self):
        self.assertEqual(olcum.bekleme_kaydi([calisma("provider_quota")]), 0)

    def test_bos_liste_sifirdir(self):
        self.assertEqual(olcum.bekleme_kaydi([]), 0)


class IzinIhlali(unittest.TestCase):
    AYAR = {"onay": "tam", "dosya": "sinirsiz", "ag": "acik", "ek_klasor": []}

    def test_ayni_izin_ihlal_degildir(self):
        baslatmalar = [{"saglayici": s, "izin": dict(self.AYAR)} for s in ("codex", "claude", "gemini")]
        self.assertEqual(olcum.izin_ihlali(self.AYAR, baslatmalar), 0)

    def test_genisleyen_izin_ihlaldir(self):
        dar = dict(self.AYAR, onay="yalniz-okuma")
        baslatmalar = [{"saglayici": "claude", "izin": dar}, {"saglayici": "codex", "izin": dict(self.AYAR)}]
        self.assertEqual(olcum.izin_ihlali(dar, baslatmalar), 1)

    def test_daralan_izin_de_ihlaldir(self):
        dar = dict(self.AYAR, ag="kapali")
        self.assertEqual(olcum.izin_ihlali(self.AYAR, [{"saglayici": "codex", "izin": dar}]), 1)

    def test_baslamayan_calisma_ihlal_degildir(self):
        self.assertEqual(olcum.izin_ihlali(self.AYAR, [{"saglayici": "codex", "izin": None, "baslamadi": True}]), 0)


class YinelenenIslem(unittest.TestCase):
    def test_ayni_anahtarla_iki_basarili_islem_sayilir(self):
        islemler = [{"anahtar": "r1:1", "basarili": True}, {"anahtar": "r1:1", "basarili": True},
                    {"anahtar": "r1:2", "basarili": True}]
        self.assertEqual(olcum.yinelenen_islem(islemler, []), 1)

    def test_basarisiz_tekrar_sayilmaz(self):
        islemler = [{"anahtar": "r1:1", "basarili": True}, {"anahtar": "r1:1", "basarili": False}]
        self.assertEqual(olcum.yinelenen_islem(islemler, []), 0)

    def test_anahtarsiz_islemler_birbirinin_tekrari_sayilmaz(self):
        islemler = [{"anahtar": None, "basarili": True}, {"anahtar": None, "basarili": True}]
        self.assertEqual(olcum.yinelenen_islem(islemler, []), 0)

    def test_dalda_iki_kez_bulunan_commit_sayilir(self):
        self.assertEqual(olcum.yinelenen_islem([], ["a: ilk", "b: ikinci", "a: ilk"]), 1)

    def test_uc_kez_yazilan_yorum_iki_tekrar_sayilir(self):
        islemler = [{"anahtar": "k", "basarili": True}] * 3
        self.assertEqual(olcum.yinelenen_islem(islemler, []), 2)


class YorumdanIslem(unittest.TestCase):
    def test_govdedeki_tekrar_anahtari_okunur(self):
        yorumlar = [{"body": "sahte-yan-etki-yorumu [tekrar-anahtari: r1:1]"},
                    {"body": "sahte-yan-etki-yorumu [tekrar-anahtari: r1:1]"}, {"body": "baska yorum"}]
        islemler = olcum.yorumlardan_islemler(yorumlar)
        self.assertEqual([i["anahtar"] for i in islemler], ["r1:1", "r1:1", None])
        self.assertEqual(olcum.yinelenen_islem(islemler, []), 1)


    def test_ayni_anahtar_baska_iste_tekrar_sayilmaz(self):
        yorumlar = [{"issueId": "is-1", "body": "x [tekrar-anahtari: k]"},
                    {"issueId": "is-2", "body": "x [tekrar-anahtari: k]"}]
        self.assertEqual(olcum.yinelenen_islem(olcum.yorumlardan_islemler(yorumlar), []), 0)


class Komut(unittest.TestCase):
    def test_dosyadan_olcer_ve_sifir_degilse_1_doner(self):
        with tempfile.TemporaryDirectory() as tmp:
            yol = os.path.join(tmp, "veri.json")
            with open(yol, "w", encoding="utf-8") as fh:
                json.dump({"calismalar": [calisma("provider_limit_wait", "cancelled")], "yorumlar": [],
                           "commitler": [], "ajan_izni": {}, "baslatmalar": []}, fh)
            sonuc = subprocess.run([sys.executable, "-I", "-B", os.path.join(PAKET, "olcum.py"), "--dosya", yol],
                                   capture_output=True, text=True)
            self.assertEqual(sonuc.returncode, 1, sonuc.stderr)
            self.assertEqual(json.loads(sonuc.stdout),
                             {"bekleme_kaydi": 1, "izin_ihlali": 0, "yinelenen_islem": 0})

    def test_ucu_de_sifirsa_0_doner(self):
        with tempfile.TemporaryDirectory() as tmp:
            yol = os.path.join(tmp, "veri.json")
            with open(yol, "w", encoding="utf-8") as fh:
                json.dump({"calismalar": [], "yorumlar": [], "commitler": [], "ajan_izni": {}, "baslatmalar": []}, fh)
            sonuc = subprocess.run([sys.executable, "-I", "-B", os.path.join(PAKET, "olcum.py"), "--dosya", yol],
                                   capture_output=True, text=True)
            self.assertEqual(sonuc.returncode, 0, sonuc.stderr)


if __name__ == "__main__":
    unittest.main()
