"""devir.py testleri (AJA-6285, kurallar AJA-6250).

Testler betiği ayrı bir süreçte çalıştırır.
Betik yalnız sahte Paperclip sunucusuna istek gönderir.
"""
import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sahte_paperclip import FakePaperclip  # noqa: E402

KLASOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BETIK = os.path.join(KLASOR, "devir.py")
ESIKLER = os.path.join(KLASOR, "esikler.json")
SIRKET = "sirket-1"
ISSUE_ID = "issue-uuid-1"
ISIM = {
    "a": "Team B Dev",
    "b": "Team B QA",
    "c": "Team B Committer",
    "d": "Team B PO",
    "e": "Team A PO",
    "f": "Team A QA",
    "g": "RTE",
    "h": "Scrum Master",
}
ISARET = "devir-araci: v1"


def zaman(saat_once):
    an = datetime.now(timezone.utc) - timedelta(hours=saat_once)
    return an.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (an.microsecond // 1000)


def devir_olayi(kimden, kime, saat_once, issue=ISSUE_ID, run="run-x", actor_type="agent"):
    return {
        "id": "olay-%s-%s-%s" % (kimden, kime, saat_once),
        "actorType": actor_type,
        "actorId": kimden,
        "action": "issue.updated",
        "entityType": "issue",
        "entityId": issue,
        "agentId": kimden if actor_type == "agent" else None,
        "runId": run,
        "details": {
            "source": "comment",
            "changes": {"assigneeAgentId": {"from": kimden, "to": kime}},
        },
        "createdAt": zaman(saat_once),
    }


def baska_olay(saat_once):
    return {
        "id": "olay-yorum-%s" % saat_once,
        "actorType": "agent",
        "actorId": "a",
        "action": "issue.updated",
        "entityType": "issue",
        "entityId": ISSUE_ID,
        "runId": "run-y",
        "details": {"changes": {"status": {"from": "todo", "to": "in_progress"}}},
        "createdAt": zaman(saat_once),
    }


class DevirTestBase(unittest.TestCase):
    def setUp(self):
        self.fake = FakePaperclip().start()
        self.addCleanup(self.fake.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fake.get_responses["/api/companies/%s/agents" % SIRKET] = (
            200,
            [{"id": k, "name": v} for k, v in ISIM.items()],
        )
        self.yorum = os.path.join(self.tmp.name, "yorum.md")
        with open(self.yorum, "w", encoding="utf-8") as f:
            f.write("## Devir\n\nGeliştirme bitti. QA deneyebilir.\n")

    def is_kaydi(self, sahip, olaylar, identifier="AJA-1234", issue=ISSUE_ID):
        self.fake.get_responses["/api/issues/%s" % identifier] = (
            200,
            {"id": issue, "identifier": identifier, "companyId": SIRKET, "assigneeAgentId": sahip},
        )
        self.fake.get_responses["/api/issues/%s/activity" % issue] = (200, olaylar)
        self.fake.get_responses["/api/issues/%s/comments" % issue] = (
            200, [{
                "authorAgentId": sahip,
                "body": "### Devir notu\n\nDevir bilgileri kayıtlı.",
                "createdAt": zaman(0),
            }],
        )

    def calistir(self, *args, esikler=None):
        env = dict(os.environ)
        env["PAPERCLIP_API_URL"] = self.fake.url
        env["PAPERCLIP_API_KEY"] = "sahte-anahtar"
        env["PAPERCLIP_COMPANY_ID"] = SIRKET
        env.pop("PAPERCLIP_RUN_ID", None)
        komut = [sys.executable, "-I", BETIK]
        if esikler is not None:
            yol = os.path.join(self.tmp.name, "esikler.json")
            with open(yol, "w", encoding="utf-8") as f:
                json.dump(esikler, f)
            komut += ["--esikler", yol]
        return subprocess.run(
            komut + list(args), env=env, capture_output=True, text=True, timeout=60
        )

    def devret(self, kime, esikler=None):
        return self.calistir("AJA-1234", "--kime", kime, "--yorum", self.yorum, esikler=esikler)

    def cikti(self, sonuc):
        return sonuc.stdout + sonuc.stderr


class K3Testleri(DevirTestBase):
    def test_ayni_iki_ajan_arasinda_ikinci_donus_reddedilir(self):
        self.is_kaydi("a", [devir_olayi("a", "b", 3), devir_olayi("b", "a", 1)])
        sonuc = self.devret("b")
        metin = self.cikti(sonuc)
        self.assertEqual(sonuc.returncode, 1, metin)
        self.assertIn("K-3", metin)
        self.assertIn("Team B Dev", metin)
        self.assertIn("Team B QA", metin)
        self.assertIn("Scrum Master", metin)
        self.assertEqual(self.fake.writes(), [])

    def test_ilk_donus_serbesttir(self):
        self.is_kaydi("b", [devir_olayi("a", "b", 2)])
        sonuc = self.devret("a")
        self.assertEqual(sonuc.returncode, 0, self.cikti(sonuc))
        self.assertEqual(len(self.fake.writes()), 1)

    def test_pencere_disindaki_donus_sayilmaz(self):
        self.is_kaydi("a", [devir_olayi("a", "b", 30), devir_olayi("b", "a", 26)])
        sonuc = self.devret("b")
        self.assertEqual(sonuc.returncode, 0, self.cikti(sonuc))
        self.assertEqual(len(self.fake.writes()), 1)


class K4Testleri(DevirTestBase):
    def bes_devir(self):
        return [
            devir_olayi("a", "b", 10),
            devir_olayi("b", "c", 8),
            devir_olayi("c", "d", 6),
            devir_olayi("d", "e", 4),
            devir_olayi("e", "f", 2),
        ]

    def test_bes_devirden_sonra_devir_reddedilir(self):
        self.is_kaydi("f", self.bes_devir())
        sonuc = self.devret("g")
        metin = self.cikti(sonuc)
        self.assertEqual(sonuc.returncode, 1, metin)
        self.assertIn("K-4", metin)
        self.assertIn("5", metin)
        self.assertIn("Scrum Master", metin)
        self.assertEqual(self.fake.writes(), [])

    def test_dort_devirde_devir_yapilir(self):
        self.is_kaydi("e", self.bes_devir()[:4])
        sonuc = self.devret("g")
        self.assertEqual(sonuc.returncode, 0, self.cikti(sonuc))

    def test_esik_ayar_dosyasindan_okunur(self):
        self.is_kaydi("c", self.bes_devir()[:2])
        sonuc = self.devret("g", esikler={"pencere_saat": 24, "devir_tavani": 2, "geri_donus_siniri": 2})
        self.assertEqual(sonuc.returncode, 1, self.cikti(sonuc))
        self.assertIn("K-4", self.cikti(sonuc))

    def test_pencere_ayar_dosyasindan_okunur(self):
        self.is_kaydi("f", self.bes_devir())
        sonuc = self.devret("g", esikler={"pencere_saat": 3, "devir_tavani": 5, "geri_donus_siniri": 2})
        self.assertEqual(sonuc.returncode, 0, self.cikti(sonuc))


class RetMesajiTestleri(DevirTestBase):
    def test_ret_mesajinda_kural_neden_ve_sonraki_adim_var(self):
        self.is_kaydi("a", [devir_olayi("a", "b", 3), devir_olayi("b", "a", 1)])
        metin = self.cikti(self.devret("b"))
        self.assertIn("K-3:", metin)
        self.assertIn("Neden:", metin)
        self.assertIn("Sonraki adım:", metin)

    def test_k4_ret_mesajinda_kural_neden_ve_sonraki_adim_var(self):
        self.is_kaydi("f", K4Testleri.bes_devir(None))
        metin = self.cikti(self.devret("g"))
        self.assertIn("K-4:", metin)
        self.assertIn("Neden:", metin)
        self.assertIn("Sonraki adım:", metin)


class DevirTestleri(DevirTestBase):
    def test_kural_cignenmiyorsa_tek_patch_ile_devreder(self):
        self.is_kaydi("b", [devir_olayi("a", "b", 2), baska_olay(1)])
        sonuc = self.devret("c")
        self.assertEqual(sonuc.returncode, 0, self.cikti(sonuc))
        yazmalar = self.fake.writes()
        self.assertEqual(len(yazmalar), 1)
        istek = yazmalar[0]
        self.assertEqual(istek["method"], "PATCH")
        self.assertEqual(istek["path"], "/api/issues/%s" % ISSUE_ID)
        self.assertEqual(istek["body"]["assigneeAgentId"], "c")
        yorum = istek["body"]["comment"]
        self.assertIn("Geliştirme bitti. QA deneyebilir.", yorum)
        self.assertEqual(yorum.rstrip().splitlines()[-1], ISARET)

    def test_isaret_iki_kez_eklenmez(self):
        with open(self.yorum, "w", encoding="utf-8") as f:
            f.write("Bitti.\n\n%s\n" % ISARET)
        self.is_kaydi("a", [])
        self.assertEqual(self.devret("b").returncode, 0)
        yorum = self.fake.writes()[0]["body"]["comment"]
        self.assertEqual(yorum.count(ISARET), 1)

    def test_activity_log_yalniz_okunur(self):
        self.is_kaydi("b", [devir_olayi("a", "b", 2)])
        self.devret("c")
        for istek in self.fake.requests:
            if "/activity" in istek["path"]:
                self.assertEqual(istek["method"], "GET")
        okumalar = [r for r in self.fake.requests if r["method"] == "GET"]
        self.assertEqual(len(self.fake.requests), len(okumalar) + 1)

    def test_kendi_sahibine_devir_hata_verir(self):
        self.is_kaydi("a", [])
        sonuc = self.devret("a")
        self.assertEqual(sonuc.returncode, 2, self.cikti(sonuc))
        self.assertEqual(self.fake.writes(), [])

    def test_yorum_dosyasi_yoksa_hata_verir(self):
        self.is_kaydi("a", [])
        sonuc = self.calistir("AJA-1234", "--kime", "b", "--yorum", "/yok/yorum.md")
        self.assertEqual(sonuc.returncode, 2, self.cikti(sonuc))
        self.assertEqual(self.fake.writes(), [])

    def test_bos_yorum_reddedilir(self):
        with open(self.yorum, "w", encoding="utf-8") as f:
            f.write("  \n")
        self.is_kaydi("a", [])
        sonuc = self.devret("b")
        self.assertEqual(sonuc.returncode, 2, self.cikti(sonuc))
        self.assertEqual(self.fake.writes(), [])

    def test_patch_basarisizsa_hata_verir(self):
        self.is_kaydi("a", [])
        self.fake.write_responses["/api/issues/%s" % ISSUE_ID] = (409, {"error": "çakışma"})
        sonuc = self.devret("b")
        self.assertEqual(sonuc.returncode, 2, self.cikti(sonuc))


class OlcTestleri(DevirTestBase):
    def setUp(self):
        super().setUp()
        self.fake.get_responses["/api/companies/%s/issues" % SIRKET] = (
            200,
            [
                {"id": "i1", "identifier": "AJA-1", "updatedAt": zaman(1)},
                {"id": "i2", "identifier": "AJA-2", "updatedAt": zaman(1)},
            ],
        )
        self.fake.get_responses["/api/issues/i1/activity"] = (
            200,
            [devir_olayi("a", "b", 2, issue="i1", run="r1")],
        )
        self.fake.get_responses["/api/issues/i2/activity"] = (
            200,
            [
                devir_olayi("c", "d", 3, issue="i2", run="r2"),
                devir_olayi("e", "f", 30, issue="i2", run="r3"),
                devir_olayi("u", "a", 1, issue="i2", run=None, actor_type="user"),
            ],
        )
        self.fake.get_responses["/api/issues/i1/comments"] = (
            200,
            [{"id": "y1", "createdByRunId": "r1", "body": "Bitti.\n\n%s\n" % ISARET}],
        )
        self.fake.get_responses["/api/issues/i2/comments"] = (
            200,
            [{"id": "y2", "createdByRunId": "r2", "body": "Bitti, işaret yok."}],
        )

    def test_olc_aracsiz_devri_ajan_adiyla_bulur(self):
        sonuc = self.calistir("olc")
        metin = self.cikti(sonuc)
        self.assertEqual(sonuc.returncode, 0, metin)
        aracsiz = [s for s in metin.splitlines() if "araçsız" in s and "AJA-" in s]
        self.assertEqual(len(aracsiz), 1, metin)
        self.assertIn("AJA-2", aracsiz[0])
        self.assertIn("Team B Committer", aracsiz[0])
        self.assertIn("Team B PO", aracsiz[0])
        self.assertNotIn("AJA-1 ", "\n".join(aracsiz))

    def test_olc_json_ozeti_verir(self):
        sonuc = self.calistir("olc", "--json")
        self.assertEqual(sonuc.returncode, 0, self.cikti(sonuc))
        ozet = json.loads(sonuc.stdout)
        self.assertEqual(ozet["devir_sayisi"], 2)
        self.assertEqual(ozet["aracli"], 1)
        self.assertEqual(len(ozet["aracsiz"]), 1)
        self.assertEqual(ozet["aracsiz"][0]["is"], "AJA-2")
        self.assertEqual(ozet["aracsiz"][0]["devreden"], "Team B Committer")

    def test_olc_hic_yazma_istegi_gondermez(self):
        self.calistir("olc")
        self.assertEqual(self.fake.writes(), [])


class AyarTestleri(unittest.TestCase):
    def test_esikler_dosyasi_baslangic_degerlerini_tasir(self):
        with open(ESIKLER, encoding="utf-8") as f:
            esik = json.load(f)
        self.assertEqual(esik["devir_tavani"], 5)
        self.assertEqual(esik["pencere_saat"], 24)
        self.assertEqual(esik["geri_donus_siniri"], 2)

    def test_kodda_sabit_esik_yok(self):
        with open(BETIK, encoding="utf-8") as f:
            agac = ast.parse(f.read())
        # İş açma mesajındaki ad sınırı, devir eşiği değildir.
        dugumler = [n for n in agac.body if not (
            isinstance(n, ast.Assign) and any(
                isinstance(hedef, ast.Name) and hedef.id == "CI_AD_SINIRI"
                for hedef in n.targets
            )
        )]
        sayilar = {
            n.value
            for dugum in dugumler
            for n in ast.walk(dugum)
            if isinstance(n, ast.Constant) and type(n.value) is int
        }
        self.assertFalse(sayilar & {5, 24}, sayilar)

    def test_readme_kullanim_komutunu_yazar(self):
        with open(os.path.join(KLASOR, "README.md"), encoding="utf-8") as f:
            metin = f.read()
        self.assertIn(
            "python3 -I /Users/w6x/Documents/metaops/devir/devir.py AJA-1234 --kime <ajan-id> --yorum dosya.md",
            metin,
        )
        self.assertIn("devir.py olc", metin)


if __name__ == "__main__":
    unittest.main()
