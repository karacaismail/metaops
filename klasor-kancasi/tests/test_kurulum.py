"""Kurulum betiklerinin testleri.

Testler yalnız geçici klasör kullanır. Gerçek ayar dosyalarına dokunmaz.
Codex app-server isteyen hooks_list.py burada denenmez. Onu canlı kurulum dener.
"""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(KOK, "kurulum"))

import guven  # noqa: E402
import hooks_list  # noqa: E402
import kur  # noqa: E402

DIGER = {"matcher": "Bash", "hooks": [{"type": "command", "command": "baska-kanca"}]}


class AyarTesti(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.mkdtemp(prefix="klasor-kancasi-kurulum-")
        self.yedek = os.path.join(self.klasor, "yedek")

    def tearDown(self):
        shutil.rmtree(self.klasor, ignore_errors=True)

    def dosya(self, ad, veri):
        yol = os.path.join(self.klasor, ad)
        with open(yol, "w", encoding="utf-8") as f:
            json.dump(veri, f)
        return yol

    def oku(self, yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)

    def test_kayit_eklenir_ve_oteki_kancalar_kalir(self):
        claude = self.dosya("claude.json", {"model": "x", "hooks": {"PreToolUse": [DIGER]}})
        codex = self.dosya("codex.json", {})
        sonuc = kur.ayar([("claude", claude), ("codex", codex)], self.yedek)
        self.assertEqual([d for d, _ in sonuc], ["kuruldu", "kuruldu"])
        veri = self.oku(claude)
        self.assertEqual(veri["model"], "x")
        self.assertEqual(veri["hooks"]["PreToolUse"], [DIGER, kur.ornek_kaydi("claude")])
        self.assertEqual(self.oku(codex)["hooks"]["PreToolUse"], [kur.ornek_kaydi("codex")])
        yedek = os.path.join(self.yedek, claude.strip("/").replace("/", "__"))
        self.assertEqual(self.oku(yedek)["hooks"]["PreToolUse"], [DIGER])

    def test_ikinci_kurulum_bir_sey_degistirmez(self):
        claude = self.dosya("claude.json", {"hooks": {"PreToolUse": [DIGER]}})
        kur.ayar([("claude", claude)], self.yedek)
        once = open(claude, encoding="utf-8").read()
        shutil.rmtree(self.yedek)
        self.assertEqual(kur.ayar([("claude", claude)], self.yedek), [("zaten var", claude)])
        self.assertEqual(open(claude, encoding="utf-8").read(), once)
        self.assertFalse(os.path.exists(self.yedek))

    def test_eski_kayit_yenisiyle_degisir(self):
        eski = {"matcher": "Bash", "hooks": [{"type": "command",
                                              "command": "python3 /eski/klasor-kancasi/kanca.py"}]}
        claude = self.dosya("claude.json", {"hooks": {"PreToolUse": [eski, DIGER]}})
        self.assertEqual(kur.ayar([("claude", claude)], self.yedek), [("güncellendi", claude)])
        self.assertEqual(self.oku(claude)["hooks"]["PreToolUse"],
                         [DIGER, kur.ornek_kaydi("claude")])

    def test_baglanti_korunur(self):
        gercek = self.dosya("gercek.json", {})
        baglanti = os.path.join(self.klasor, "baglanti.json")
        os.symlink(gercek, baglanti)
        kur.ayar([("codex", baglanti)], self.yedek)
        self.assertTrue(os.path.islink(baglanti))
        self.assertEqual(self.oku(gercek)["hooks"]["PreToolUse"], [kur.ornek_kaydi("codex")])

    def test_yanlis_tur_reddedilir(self):
        yol = self.dosya("a.json", {})
        with self.assertRaises(ValueError):
            kur.ayar([("gemini", yol)], self.yedek)

    def test_ornek_komutlari_kurulum_klasorunu_kullanir(self):
        for tur in ("claude", "codex"):
            komut = kur.ornek_kaydi(tur)["hooks"][0]["command"]
            self.assertIn(os.path.join(kur.KURULUM, "kanca.py"), komut)
            self.assertIn(kur.IZ, komut)


class KopyaTesti(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.mkdtemp(prefix="klasor-kancasi-kopya-")
        self.depo = subprocess.run(["git", "-C", KOK, "rev-parse", "--show-toplevel"],
                                   capture_output=True, text=True, check=True).stdout.strip()

    def tearDown(self):
        for kok, _, dosyalar in os.walk(self.klasor):
            for ad in dosyalar:
                os.chmod(os.path.join(kok, ad), 0o600)
        shutil.rmtree(self.klasor, ignore_errors=True)

    def test_committeki_dosya_salt_okunur_kurulur(self):
        hedef = os.path.join(self.klasor, "kurulum")
        yedek = os.path.join(self.klasor, "yedek")
        tam, ozet = kur.kopya(self.depo, "HEAD", hedef, yedek, ana="HEAD")
        icerik = subprocess.run(["git", "-C", self.depo, "show", "HEAD:" + kur.KAYNAK_YOL],
                                capture_output=True, check=True).stdout
        kanca = os.path.join(hedef, "kanca.py")
        with open(kanca, "rb") as f:
            self.assertEqual(f.read(), icerik)
        self.assertEqual(ozet, hashlib.sha256(icerik).hexdigest())
        self.assertEqual(stat.S_IMODE(os.stat(kanca).st_mode), 0o444)
        with open(os.path.join(hedef, "KAYNAK"), encoding="utf-8") as f:
            kaynak = f.read()
        self.assertIn("commit=" + tam, kaynak)
        self.assertIn("sha256=" + ozet, kaynak)
        # İkinci kurulum eski dosyaları yedekler.
        kur.kopya(self.depo, "HEAD", hedef, yedek, ana="HEAD")
        self.assertEqual(len(os.listdir(yedek)), 2)

    def test_olmayan_commit_kurulmaz(self):
        hedef = os.path.join(self.klasor, "kurulum")
        with self.assertRaises(subprocess.CalledProcessError):
            kur.kopya(self.depo, "0" * 40, hedef, self.klasor, ana="HEAD")
        self.assertFalse(os.path.exists(hedef))


# AJA-5356, SecOps B-2: yerel "origin/main" dalı ana dal sayılmaz.
class AnaDalTesti(unittest.TestCase):
    KIMLIK = ["-c", "user.name=karacaismail",
              "-c", "user.email=35493655+karacaismail@users.noreply.github.com"]

    def setUp(self):
        self.klasor = tempfile.mkdtemp(prefix="klasor-kancasi-ana-")
        self.depo = os.path.join(self.klasor, "depo")
        os.makedirs(os.path.join(self.depo, "klasor-kancasi"))
        with open(os.path.join(self.depo, kur.KAYNAK_YOL), "w", encoding="utf-8") as f:
            f.write("print('kanca')\n")
        self.git("init", "-q")
        self.git("add", ".")
        self.git(*self.KIMLIK, "commit", "-q", "-m", "deneme")
        self.commit = self.git("rev-parse", "HEAD").strip()

    def tearDown(self):
        for kok, _, dosyalar in os.walk(self.klasor):
            for ad in dosyalar:
                os.chmod(os.path.join(kok, ad), 0o600)
        shutil.rmtree(self.klasor, ignore_errors=True)

    def git(self, *argumanlar):
        return subprocess.run(["git", "-C", self.depo] + list(argumanlar), check=True,
                              capture_output=True, text=True).stdout

    def test_yerel_origin_main_dali_reddedilir(self):
        self.git("branch", "origin/main", self.commit)
        hedef = os.path.join(self.klasor, "kurulum")
        with self.assertRaises(subprocess.CalledProcessError):
            kur.kopya(self.depo, self.commit, hedef, os.path.join(self.klasor, "yedek"))
        self.assertFalse(os.path.exists(os.path.join(hedef, "kanca.py")))

    def test_uzak_origin_main_kabul_edilir(self):
        self.git("update-ref", "refs/remotes/origin/main", self.commit)
        hedef = os.path.join(self.klasor, "kurulum")
        tam, _ = kur.kopya(self.depo, self.commit, hedef, os.path.join(self.klasor, "yedek"))
        self.assertEqual(tam, self.commit)

    def test_ana_dal_tam_adla_yazilir(self):
        self.assertEqual(kur.ANA, "refs/remotes/origin/main")


# AJA-5356, SecOps B-3: yedek klasörü 0700, yedek dosyası 0600 olur.
class YedekIzniTesti(unittest.TestCase):
    def setUp(self):
        self.klasor = tempfile.mkdtemp(prefix="klasor-kancasi-yedek-")
        self.eski_umask = os.umask(0o022)

    def tearDown(self):
        os.umask(self.eski_umask)
        shutil.rmtree(self.klasor, ignore_errors=True)

    def izin(self, yol):
        return stat.S_IMODE(os.stat(yol).st_mode)

    def test_kur_ayar_yedegi_kapali_yazilir(self):
        yol = os.path.join(self.klasor, "claude.json")
        with open(yol, "w", encoding="utf-8") as f:
            json.dump({}, f)
        os.chmod(yol, 0o644)
        yedek = os.path.join(self.klasor, "yedek")
        kur.ayar([("claude", yol)], yedek)
        self.assertEqual(self.izin(yedek), 0o700)
        dosyalar = os.listdir(yedek)
        self.assertEqual(len(dosyalar), 1)
        self.assertEqual(self.izin(os.path.join(yedek, dosyalar[0])), 0o600)

    def test_guven_yedegi_kapali_yazilir(self):
        home = os.path.join(self.klasor, "codex")
        os.makedirs(home)
        yol = os.path.join(home, "config.toml")
        with open(yol, "w", encoding="utf-8") as f:
            f.write("a = 1\n")
        os.chmod(yol, 0o644)
        yanit = {"result": {"data": [{"hooks": [{
            "command": "python3 /x/%s" % kur.IZ, "key": "k",
            "trustStatus": "untrusted", "currentHash": "sha256:x"}]}]}}
        eski = guven.hooks_list
        guven.hooks_list = lambda home: yanit
        try:
            yedek = os.path.join(self.klasor, "yedek")
            guven.yenile(home, yedek)
        finally:
            guven.hooks_list = eski
        self.assertEqual(self.izin(yedek), 0o700)
        for ad in os.listdir(yedek):
            self.assertEqual(self.izin(os.path.join(yedek, ad)), 0o600)


# AJA-5356, SecOps B-4: Codex programı yalnız test kipinde ortamdan seçilir.
class CodexYoluTesti(unittest.TestCase):
    def setUp(self):
        self.eski = os.environ.get("KLASOR_KANCASI_CODEX")
        os.environ["KLASOR_KANCASI_CODEX"] = "/tmp/sahte-codex"

    def tearDown(self):
        if self.eski is None:
            os.environ.pop("KLASOR_KANCASI_CODEX", None)
        else:
            os.environ["KLASOR_KANCASI_CODEX"] = self.eski

    def test_gercek_ortamda_degisken_yok_sayilir(self):
        self.assertEqual(hooks_list.codex_yolu(), hooks_list.CODEX)
        self.assertEqual(hooks_list.CODEX, "/Users/w6x/.local/bin/codex")

    def test_test_kipinde_degisken_okunur(self):
        self.assertEqual(hooks_list.codex_yolu(test=True), "/tmp/sahte-codex")


class GuvenTesti(unittest.TestCase):
    ANAHTAR = "/x/hooks.json:pre_tool_use:2:0"

    def test_kayit_yoksa_sona_eklenir(self):
        metin = guven.guven_yaz('HOOKS = true\n', self.ANAHTAR, "sha256:yeni")
        self.assertEqual(metin, 'HOOKS = true\n\n[hooks.state."%s"]\ntrusted_hash = "sha256:yeni"\n'
                         % self.ANAHTAR)

    def test_kayit_varsa_yerinde_guncellenir(self):
        metin = ('[hooks.state."%s"]\ntrusted_hash = "sha256:eski"\n\n'
                 '[hooks.state."baska"]\ntrusted_hash = "sha256:b"\n' % self.ANAHTAR)
        yeni = guven.guven_yaz(metin, self.ANAHTAR, "sha256:yeni")
        self.assertEqual(yeni.count('[hooks.state."%s"]' % self.ANAHTAR), 1)
        self.assertIn('trusted_hash = "sha256:yeni"', yeni)
        self.assertNotIn("sha256:eski", yeni)
        self.assertIn('trusted_hash = "sha256:b"', yeni)

    def test_ozetsiz_kayda_ozet_eklenir(self):
        metin = '[hooks.state."%s"]\n\n[sonraki]\na = 1\n' % self.ANAHTAR
        yeni = guven.guven_yaz(metin, self.ANAHTAR, "sha256:yeni")
        self.assertTrue(yeni.startswith('[hooks.state."%s"]\ntrusted_hash = "sha256:yeni"\n'
                                        % self.ANAHTAR))
        self.assertIn("[sonraki]\na = 1", yeni)


if __name__ == "__main__":
    unittest.main()
