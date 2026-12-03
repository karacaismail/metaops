#!/usr/bin/env python3
"""Tests for the live-address guard of the quota-switch tests (AJA-6605).

The copy tests and olcum.py must never reach the live Paperclip. The live address
is http://127.0.0.1:3100. The guard parses the address. It does not compare text.
No test here opens a network connection.
Run: python3 -I -B -m unittest discover -s paperclip/kota_gecisi/tests -p test_kopya_adresi.py
"""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PAKET = os.path.dirname(HERE)
sys.path.insert(0, PAKET)
sys.path.insert(0, os.path.join(PAKET, "kopya_testleri"))

import kopya_adresi  # noqa: E402
import olcum  # noqa: E402
import test_kopya  # noqa: E402

CANLI_YAZIMLAR = (
    "http://127.0.0.1:3100",
    "http://127.0.0.1:3100/",
    "http://127.0.0.1:03100",
    "http://127.0.0.1:003100/",
    "http://127.0.0.1:3100/api",
    "http://127.0.0.1:3100//",
    "http://127.0.0.1:3100?x=1",
    "http://127.0.0.1:3100/?",
    "http://127.0.0.1:3100#p",
    "http://127.0.0.1:3100/;a",
    "http://127.0.0.1:3100 ",
    " http://127.0.0.1:3100",
    "http://127.0.0.1:3100\t",
    "http://127.0.0.1:３１００",
    "HTTP://127.0.0.1:3100",
    "http://kullanici@127.0.0.1:3100",
)
BASKA_SUNUCULAR = (
    "",
    "127.0.0.1:3101",
    "https://127.0.0.1:3101",
    "http://localhost:3101",
    "http://127.0.0.1",
    "http://127.0.0.1:",
    "http://127.0.0.1:0",
    "http://127.0.0.1:99999",
    "http://127.0.0.1:abc",
    "http://127.0.0.1:3101@example.com",
    "http://127.0.0.1:3101@example.com:3101",
    "http://127.1:3101",
    "http://127.0.0.1.example.com:3101",
    "http://[::1]:3101",
    "http://0.0.0.0:3101",
)
EKLI_KOPYA_YAZIMLARI = (
    "http://127.0.0.1:3101/api",
    "http://127.0.0.1:3101?x=1",
    "http://127.0.0.1:3101?",
    "http://127.0.0.1:3101#p",
    "http://127.0.0.1:3101#",
    "http://127.0.0.1:3101/;a",
    "http://127.0.0.1:3101\\",
)


class KopyaAdresi(unittest.TestCase):
    def reddedilir(self, adres):
        with self.assertRaises(ValueError, msg=repr(adres)):
            kopya_adresi.kopya_adresi(adres)

    def test_kopya_adresi_kabul_edilir(self):
        self.assertEqual(kopya_adresi.kopya_adresi("http://127.0.0.1:3101"), "http://127.0.0.1:3101")

    def test_sondaki_tek_egik_cizgi_atilir(self):
        self.assertEqual(kopya_adresi.kopya_adresi("http://127.0.0.1:3101/"), "http://127.0.0.1:3101")

    def test_port_sayi_olarak_yeniden_yazilir(self):
        self.assertEqual(kopya_adresi.kopya_adresi("http://127.0.0.1:03101"), "http://127.0.0.1:3101")

    def test_canli_adresin_her_yazimi_reddedilir(self):
        for adres in CANLI_YAZIMLAR:
            with self.subTest(adres=adres):
                self.reddedilir(adres)

    def test_port_basina_sifir_yazilan_canli_adres_reddedilir(self):
        self.reddedilir("http://127.0.0.1:03100")

    def test_yol_sorgu_ya_da_parca_tasiyan_adres_reddedilir(self):
        for adres in EKLI_KOPYA_YAZIMLARI:
            with self.subTest(adres=adres):
                self.reddedilir(adres)

    def test_baska_sunucu_ve_bozuk_adres_reddedilir(self):
        for adres in BASKA_SUNUCULAR:
            with self.subTest(adres=adres):
                self.reddedilir(adres)

    def test_yazi_olmayan_deger_reddedilir(self):
        for adres in (None, 3101, b"http://127.0.0.1:3101"):
            with self.subTest(adres=adres):
                self.reddedilir(adres)


class IkiDosyaAyniKorumayiKullanir(unittest.TestCase):
    ATLATAN = CANLI_YAZIMLAR + EKLI_KOPYA_YAZIMLARI + BASKA_SUNUCULAR

    def test_iki_dosya_ayni_islevi_tasir(self):
        self.assertIs(olcum.kopya_adresi, kopya_adresi.kopya_adresi)
        self.assertIs(test_kopya.kopya_adresi, kopya_adresi.kopya_adresi)

    def test_kopya_testi_atlatan_adresi_reddeder(self):
        for adres in self.ATLATAN:
            with self.subTest(adres=adres), mock.patch.dict(os.environ, {"KOTA_GECISI_API": adres}):
                with self.assertRaises(AssertionError):
                    test_kopya.adres()

    def test_kopya_testi_adres_yokken_reddeder(self):
        ortam = {k: v for k, v in os.environ.items() if k != "KOTA_GECISI_API"}
        with mock.patch.dict(os.environ, ortam, clear=True):
            with self.assertRaises(AssertionError):
                test_kopya.adres()

    def test_kopya_testi_kopya_adresini_kabul_eder(self):
        with mock.patch.dict(os.environ, {"KOTA_GECISI_API": "http://127.0.0.1:3101/"}):
            self.assertEqual(test_kopya.adres(), "http://127.0.0.1:3101")

    def test_olcum_atlatan_adrese_hic_istek_atmaz(self):
        for adres in self.ATLATAN:
            with self.subTest(adres=adres), mock.patch.object(olcum, "_getir") as getir:
                with self.assertRaises(SystemExit):
                    olcum.kopyadan_oku(adres, "sirket", None)
                getir.assert_not_called()

    def test_olcum_istegi_yeniden_yazilan_adrese_atar(self):
        with mock.patch.object(olcum, "_getir", return_value=[]) as getir:
            olcum.kopyadan_oku("http://127.0.0.1:03101/", "sirket", None)
        self.assertTrue(getir.call_args_list)
        for cagri in getir.call_args_list:
            self.assertEqual(cagri.args[0], "http://127.0.0.1:3101")


class ApiKipindeIzinOlculmez(unittest.TestCase):
    """The API gives no real permission of a run. The script must not print 0 for it (AJA-6605)."""

    def test_api_kipinde_izin_ihlali_olculmedi_yazar(self):
        with mock.patch.object(olcum, "_getir", return_value=[]):
            veri = olcum.kopyadan_oku("http://127.0.0.1:3101", "sirket", None)
        self.assertEqual(olcum.olc(veri),
                         {"bekleme_kaydi": 0, "izin_ihlali": "olculmedi", "yinelenen_islem": 0})

    def test_api_kipinde_cikis_kodu_sifir_olmaz(self):
        with mock.patch.object(olcum, "_getir", return_value=[]), mock.patch("builtins.print"):
            self.assertEqual(olcum.main(["--api", "http://127.0.0.1:3101", "--sirket", "sirket"]), 1)


if __name__ == "__main__":
    unittest.main()
