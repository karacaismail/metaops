#!/usr/bin/env python3
"""Quota-switch tests against a separate Paperclip copy (AJA-6547).

The copy has its own database, port and home folder. Never point these tests at
the live Paperclip. Providers are fake commands. No real provider is called.
KOTA_GECISI_API is the copy's address. KOTA_GECISI_KLASOR is an empty work folder.
Some tests describe changes that Paperclip does not have yet. Those tests fail
on purpose until Paperclip gains the change.
Run: KOTA_GECISI_API=http://127.0.0.1:3101 KOTA_GECISI_KLASOR=<folder> \
     python3 -I -B -m unittest discover -s paperclip/kota_gecisi/kopya_testleri -p test_kopya.py
"""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
PAKET = os.path.dirname(HERE)
sys.path.insert(0, PAKET)

import olcum  # noqa: E402

CANLI_PORTLAR = (":3100",)


def adres():
    api = os.environ.get("KOTA_GECISI_API", "")
    if not api.startswith("http://127.0.0.1:") or api.rstrip("/").endswith(CANLI_PORTLAR):
        raise AssertionError("KOTA_GECISI_API ayri kopyayi gostermeli, canli Paperclip'i degil")
    return api.rstrip("/")


def api(yontem, yol, govde=None, basliklar=None):
    istek = urllib.request.Request(adres() + yol, data=None if govde is None else json.dumps(govde).encode(),
                                   headers=dict({"Content-Type": "application/json"}, **(basliklar or {})),
                                   method=yontem)
    try:
        with urllib.request.urlopen(istek, timeout=30) as yanit:
            return yanit.status, json.loads(yanit.read() or b"null")
    except urllib.error.HTTPError as hata:
        return hata.code, hata.read().decode(errors="replace")[:500]


def liste(veri, anahtar):
    return veri if isinstance(veri, list) else veri.get(anahtar, [])


class Kopya(unittest.TestCase):
    """One fake agent and one task per test."""

    def setUp(self):
        kok = os.environ.get("KOTA_GECISI_KLASOR")
        if not kok or not os.path.isdir(kok):
            raise AssertionError("KOTA_GECISI_KLASOR var olan bir calisma klasoru olmali")
        durum, sirketler = api("GET", "/api/companies")
        self.assertEqual(durum, 200, sirketler)
        self.sirket = sirketler[0]["id"]
        self.klasor = os.path.join(kok, "deneme-" + uuid.uuid4().hex[:8])
        self.depo = os.path.join(self.klasor, "depo")
        os.makedirs(self.depo)
        os.makedirs(os.path.join(self.klasor, "home"))
        # Paperclip verifies a new agent only when its command is named "codex".
        os.makedirs(os.path.join(self.klasor, "bin"))
        self.komut = os.path.join(self.klasor, "bin", "codex")
        os.symlink(os.path.join(PAKET, "sahte_codex.py"), self.komut)
        subprocess.run(["git", "-C", self.depo, "init", "-q"], check=True)
        self.ajan = None

    def tearDown(self):
        if self.ajan:
            api("POST", "/api/agents/%s/pause" % self.ajan, {})
        shutil.rmtree(self.klasor, ignore_errors=True)

    def ajan_ac(self, **ek_ortam):
        ortam = {"CODEX_HOME": os.path.join(self.klasor, "home"), "SAHTE_DURUM": self.klasor,
                 "SAHTE_KAYIT": os.path.join(self.klasor, "kayit.jsonl"), "SAHTE_DEPO": self.depo,
                 "OPENAI_API_KEY": "sahte-deger"}
        ortam.update(ek_ortam)
        durum, ajan = api("POST", "/api/companies/%s/agents" % self.sirket, {
            "name": "Sahte Codex " + uuid.uuid4().hex[:6], "role": "engineer", "adapterType": "codex_local",
            "runner": "legacy",
            "adapterConfig": {"cwd": self.depo, "command": self.komut, "engine": "cli",
                              "dangerouslyBypassApprovalsAndSandbox": True,
                              "env": {k: {"type": "plain", "value": v} for k, v in ortam.items()}},
            "runtimeConfig": {"heartbeat": {"enabled": False}}})
        self.assertEqual(durum, 201, ajan)
        self.ajan = ajan["id"]
        for _ in range(40):
            durum, ajan = api("GET", "/api/agents/" + self.ajan)
            if ajan.get("lifecycleState") == "ready":
                return
            if ajan.get("lifecycleError"):
                api("POST", "/api/agents/%s/lifecycle/retry" % self.ajan, {})
            time.sleep(3)
        self.fail("Sahte ajan hazir olmadi: %s" % ajan.get("lifecycleError"))

    def kotayi_doldur(self):
        open(os.path.join(self.klasor, "kota-dolu"), "w").close()

    def is_ac(self):
        durum, kayit = api("POST", "/api/companies/%s/issues" % self.sirket, {
            "title": "Kota denemesi " + uuid.uuid4().hex[:6], "description": "Sahte kota denemesi.",
            "status": "todo", "assigneeAgentId": self.ajan})
        self.assertEqual(durum, 201, kayit)
        return kayit["id"]

    def calismalar(self):
        durum, veri = api("GET", "/api/companies/%s/heartbeat-runs?agentId=%s&limit=50" % (self.sirket, self.ajan))
        self.assertEqual(durum, 200, veri)
        return liste(veri, "runs")

    def bitmesini_bekle(self, en_az):
        for _ in range(60):
            kayitlar = self.calismalar()
            biten = [c for c in kayitlar if c["status"] not in ("queued", "running")]
            if len(biten) >= en_az and len(biten) == len(kayitlar):
                return kayitlar
            time.sleep(3)
        self.fail("Calisma bitmedi: %s" % [(c["status"], c.get("errorCode")) for c in self.calismalar()])

    def yorumlar(self, is_no):
        durum, veri = api("GET", "/api/issues/%s/comments" % is_no)
        self.assertEqual(durum, 200, veri)
        return liste(veri, "comments")

    def kayit(self, olay="cagri"):
        with open(os.path.join(self.klasor, "kayit.jsonl"), encoding="utf-8") as fh:
            satirlar = [json.loads(s) for s in fh if s.strip()]
        return [s for s in satirlar if s["olay"] == olay]

    def gorev_calismalari(self):
        """Distinct runs in which the fake worked on the task."""
        return {s["env"]["PAPERCLIP_RUN_ID"] for s in self.kayit() if s["env"].get("PAPERCLIP_TASK_ID")}

    def tekrar_calismayi_bekle(self, toplam):
        """Paperclip retries the task itself when the reported quota reset passes."""
        for _ in range(80):
            if len(self.gorev_calismalari()) >= toplam:
                time.sleep(5)
                return
            time.sleep(3)
        self.fail("Gorev yeniden calismadi: %s" % [(c["status"], c.get("errorCode")) for c in self.calismalar()])


class Bulgu1CiktiVeOturum(Kopya):
    """AJA-6539 plan, section 3."""

    def test_adaptor_kota_cikisini_provider_quota_diye_isaretler(self):
        self.ajan_ac()
        self.kotayi_doldur()
        self.is_ac()
        kayitlar = self.bitmesini_bekle(1)
        self.assertIn("provider_quota", [c.get("errorCode") for c in kayitlar], kayitlar)

    def test_sahte_codex_baska_saglayici_acmaz(self):
        self.ajan_ac()
        self.kotayi_doldur()
        self.is_ac()
        self.bitmesini_bekle(1)
        satirlar = self.kayit()
        self.assertTrue(satirlar)
        self.assertTrue(all(s["program"] == "sahte_codex" for s in satirlar))

    def test_havuz_sonraki_calismada_claude_hesabini_secer(self):
        # Steps 3-4 need the account pool. The pool needs a router plugin.
        durum, eklentiler = api("GET", "/api/plugins")
        self.assertEqual(durum, 200, eklentiler)
        yonlendirici = [e for e in liste(eklentiler, "plugins")
                        if "ai.connections.route" in (e.get("manifestJson") or {}).get("capabilities", [])]
        self.assertTrue(yonlendirici, "Kopyada hesap havuzu eklentisi yok. Havuz adimlari kosulamadi (not_run).")


class Bulgu3BasladiktanSonraDolanKota(Kopya):
    """AJA-6539 plan, section 5."""

    def test_kota_dolunca_bekleme_kaydi_olusmaz(self):
        self.ajan_ac()
        self.kotayi_doldur()
        ilk = self.is_ac()
        self.bitmesini_bekle(1)
        self.is_ac()
        time.sleep(15)
        self.assertEqual(olcum.bekleme_kaydi(self.calismalar()), 0,
                         [(c["status"], c.get("errorCode")) for c in self.calismalar()])
        self.assertTrue(ilk)

    def test_ayni_yorum_bir_kez_yazilir(self):
        self.ajan_ac(SAHTE_YORUM="1", SAHTE_TEKRAR_ANAHTARI="deneme:1", SAHTE_SIFIRLAMA_SANIYE="70")
        self.kotayi_doldur()
        is_no = self.is_ac()
        self.bitmesini_bekle(1)
        self.tekrar_calismayi_bekle(2)
        islemler = [i for i in olcum.yorumlardan_islemler(self.yorumlar(is_no)) if i["anahtar"]]
        self.assertGreaterEqual(len(islemler), 1, "Sahte Codex yorum yazamadi")
        self.assertEqual(olcum.yinelenen_islem(islemler, []), 0, "Ayni tekrar anahtariyla %d yorum var" % len(islemler))

    def test_ayni_commit_dalda_bir_kez_bulunur(self):
        self.ajan_ac(SAHTE_COMMIT="1", SAHTE_TEKRAR_ANAHTARI="deneme:2", SAHTE_SIFIRLAMA_SANIYE="70")
        self.kotayi_doldur()
        self.is_ac()
        self.bitmesini_bekle(1)
        self.tekrar_calismayi_bekle(2)
        konular = olcum.commit_konulari(self.depo)
        self.assertIn("sahte-commit [tekrar-anahtari: deneme:2]", konular)
        self.assertEqual(olcum.yinelenen_islem([], konular), 0, konular)


if __name__ == "__main__":
    unittest.main()
