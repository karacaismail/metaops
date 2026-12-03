#!/usr/bin/env python3
"""Handoff gate tests against a separate Paperclip copy (AJA-7139).

The copy has its own database, port and home folder. Never point these tests at
the live Paperclip. The agents run the fake Codex of paperclip/kota_gecisi.
DEVIR_KAPISI_API is the copy's address. DEVIR_KAPISI_KLASOR is an empty work folder.
Without the patch the reject test fails. With the patch every test passes.
Run: DEVIR_KAPISI_API=http://127.0.0.1:3101 DEVIR_KAPISI_KLASOR=<folder> \
     python3 -I -B -m unittest discover -s paperclip/devir_kapisi/kopya_testleri -p test_kopya.py
"""
import json
import os
import shutil
import subprocess
import time
import unittest
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
METAOPS = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SAHTE_CODEX = os.path.join(METAOPS, "paperclip", "kota_gecisi", "sahte_codex.py")
CANLI_PORTLAR = (":3100",)
ISARET = "devir-araci: v1"


def adres():
    api = os.environ.get("DEVIR_KAPISI_API", "")
    if not api.startswith("http://127.0.0.1:") or api.rstrip("/").endswith(CANLI_PORTLAR):
        raise AssertionError("DEVIR_KAPISI_API ayri kopyayi gostermeli, canli Paperclip'i degil")
    return api.rstrip("/")


def api(yontem, yol, govde=None, anahtar=None, calisma=None):
    basliklar = {"Content-Type": "application/json"}
    if anahtar:
        basliklar["Authorization"] = "Bearer " + anahtar
    if calisma:
        # Paperclip attributes every agent write to one of the agent's runs.
        basliklar["X-Paperclip-Run-Id"] = calisma
    istek = urllib.request.Request(adres() + yol, data=None if govde is None else json.dumps(govde).encode(),
                                   headers=basliklar, method=yontem)
    try:
        with urllib.request.urlopen(istek, timeout=30) as yanit:
            return yanit.status, json.loads(yanit.read() or b"null")
    except urllib.error.HTTPError as hata:
        metin = hata.read().decode(errors="replace")
        try:
            return hata.code, json.loads(metin)
        except ValueError:
            return hata.code, metin[:500]


def hata_kodu(govde):
    if not isinstance(govde, dict):
        return None
    return govde.get("code") or (govde.get("details") or {}).get("code")


class AdresDenetimi(unittest.TestCase):
    def test_canli_adres_reddedilir(self):
        eski = os.environ.get("DEVIR_KAPISI_API")
        try:
            for yanlis in ("http://127.0.0.1:3100", "http://127.0.0.1:3100/", "http://localhost:3101", ""):
                os.environ["DEVIR_KAPISI_API"] = yanlis
                with self.assertRaises(AssertionError):
                    adres()
        finally:
            if eski is None:
                os.environ.pop("DEVIR_KAPISI_API", None)
            else:
                os.environ["DEVIR_KAPISI_API"] = eski


class Kopya(unittest.TestCase):
    """Two fake agents. A owns each new task. B is the other agent."""

    @classmethod
    def setUpClass(cls):
        kok = os.environ.get("DEVIR_KAPISI_KLASOR")
        if not kok or not os.path.isdir(kok):
            raise AssertionError("DEVIR_KAPISI_KLASOR var olan bir calisma klasoru olmali")
        durum, sirketler = api("GET", "/api/companies")
        if durum != 200:
            raise AssertionError(sirketler)
        cls.sirket = sirketler[0]["id"]
        cls.kullanici = sirketler[0].get("defaultResponsibleUserId") or "local-board"
        cls.klasor = os.path.join(kok, "devir-" + uuid.uuid4().hex[:8])
        cls.ajanlar = []
        cls.a, cls.a_anahtar = cls.ajan_ac("A")
        cls.b, _ = cls.ajan_ac("B")
        cls.calisma_id = cls.kaynak_calisma()

    @classmethod
    def tearDownClass(cls):
        for ajan in getattr(cls, "ajanlar", []):
            api("POST", "/api/agents/%s/pause" % ajan, {})
        shutil.rmtree(getattr(cls, "klasor", ""), ignore_errors=True)

    @classmethod
    def ajan_ac(cls, harf):
        # Paperclip verifies a new agent only when its command is named "codex".
        yer = os.path.join(cls.klasor, harf)
        for alt in ("bin", "home", "depo"):
            os.makedirs(os.path.join(yer, alt))
        komut = os.path.join(yer, "bin", "codex")
        os.symlink(SAHTE_CODEX, komut)
        subprocess.run(["git", "-C", os.path.join(yer, "depo"), "init", "-q"], check=True)
        ortam = {"CODEX_HOME": os.path.join(yer, "home"), "SAHTE_DURUM": yer,
                 "SAHTE_KAYIT": os.path.join(yer, "kayit.jsonl"), "OPENAI_API_KEY": "sahte-deger"}
        durum, ajan = api("POST", "/api/companies/%s/agents" % cls.sirket, {
            "name": "Devir %s %s" % (harf, uuid.uuid4().hex[:6]), "role": "engineer", "adapterType": "codex_local",
            "runner": "legacy",
            "adapterConfig": {"cwd": os.path.join(yer, "depo"), "command": komut, "engine": "cli",
                              "env": {k: {"type": "plain", "value": v} for k, v in ortam.items()}},
            "runtimeConfig": {"heartbeat": {"enabled": False}}})
        if durum != 201:
            raise AssertionError(ajan)
        cls.ajanlar.append(ajan["id"])
        for _ in range(40):
            _, kayit = api("GET", "/api/agents/" + ajan["id"])
            if kayit.get("lifecycleState") == "ready":
                break
            time.sleep(3)
        else:
            raise AssertionError("Sahte ajan hazir olmadi: %s" % kayit.get("lifecycleError"))
        durum, anahtar = api("POST", "/api/agents/%s/keys" % ajan["id"], {"name": "devir-kapisi-deneme"})
        if durum != 201:
            raise AssertionError(anahtar)
        return ajan["id"], anahtar["token"]

    @classmethod
    def kaynak_calisma(cls):
        """One run of A. Paperclip attributes every agent write to one of the agent's runs.

        A task given to A wakes A once. The test tasks stay in backlog, so no run
        touches them while a test changes their owner.
        """
        durum, kayit = api("POST", "/api/companies/%s/issues" % cls.sirket, {
            "title": "Devir kaynak calismasi " + uuid.uuid4().hex[:6], "status": "todo", "assigneeAgentId": cls.a})
        if durum not in (200, 201):
            raise AssertionError(kayit)
        for _ in range(30):
            durum, veri = api("GET", "/api/companies/%s/heartbeat-runs?agentId=%s&limit=50" % (cls.sirket, cls.a))
            kayitlar = veri if isinstance(veri, list) else veri.get("runs", [])
            for calisma in kayitlar:
                if (calisma.get("contextSnapshot") or {}).get("issueId") == kayit["id"]:
                    return calisma["id"]
            time.sleep(2)
        raise AssertionError("A icin calisma bulunamadi")

    def is_ac(self, sahip="a"):
        govde = {"title": "Devir denemesi " + uuid.uuid4().hex[:6], "status": "backlog"}
        if sahip == "a":
            govde["assigneeAgentId"] = self.a
        durum, kayit = api("POST", "/api/companies/%s/issues" % self.sirket, govde)
        self.assertEqual(durum, 201, kayit)
        return kayit["id"]

    def sahip(self, is_id):
        durum, kayit = api("GET", "/api/issues/" + is_id)
        self.assertEqual(durum, 200, kayit)
        return kayit.get("assigneeAgentId")

    def ajan_patch(self, is_id, govde):
        return api("PATCH", "/api/issues/" + is_id, govde, anahtar=self.a_anahtar, calisma=self.calisma_id)

    def test_isaretsiz_ajan_devri_422_ile_reddedilir(self):
        is_id = self.is_ac()
        durum, govde = self.ajan_patch(is_id, {"assigneeAgentId": self.b, "comment": "Isi B'ye veriyorum."})
        self.assertEqual(durum, 422, govde)
        self.assertEqual(hata_kodu(govde), "handoff_tool_required", govde)
        self.assertIn("devir.py", json.dumps(govde))
        self.assertEqual(self.sahip(is_id), self.a)

    def test_yorumsuz_ajan_devri_de_reddedilir(self):
        is_id = self.is_ac()
        durum, govde = self.ajan_patch(is_id, {"assigneeAgentId": self.b})
        self.assertEqual(durum, 422, govde)
        self.assertEqual(self.sahip(is_id), self.a)

    def test_son_satiri_isaretli_devir_yapilir(self):
        is_id = self.is_ac()
        durum, govde = self.ajan_patch(is_id, {"assigneeAgentId": self.b,
                                               "comment": "### Devir notu\nBitti.\n\n%s\n" % ISARET})
        self.assertEqual(durum, 200, govde)
        self.assertEqual(self.sahip(is_id), self.b)

    def test_ajan_isi_kendine_alir(self):
        is_id = self.is_ac(sahip=None)
        durum, govde = self.ajan_patch(is_id, {"assigneeAgentId": self.a})
        self.assertEqual(durum, 200, govde)
        self.assertEqual(self.sahip(is_id), self.a)

    def test_ajan_isi_birakir(self):
        is_id = self.is_ac()
        durum, govde = self.ajan_patch(is_id, {"assigneeAgentId": None, "comment": "Isi birakiyorum."})
        self.assertEqual(durum, 200, govde)
        self.assertIsNone(self.sahip(is_id))

    def test_ajan_isi_kullaniciya_geri_verir(self):
        is_id = self.is_ac()
        durum, govde = self.ajan_patch(is_id, {"assigneeAgentId": None, "assigneeUserId": self.kullanici,
                                               "comment": "Karar sizde."})
        self.assertEqual(durum, 200, govde)
        self.assertIsNone(self.sahip(is_id))

    def test_kullanici_devri_isaretsiz_yapilir(self):
        is_id = self.is_ac()
        durum, govde = api("PATCH", "/api/issues/" + is_id, {"assigneeAgentId": self.b, "comment": "B alsin."})
        self.assertEqual(durum, 200, govde)
        self.assertEqual(self.sahip(is_id), self.b)


if __name__ == "__main__":
    unittest.main()
