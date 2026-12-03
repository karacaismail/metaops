#!/usr/bin/env python3
"""Fast tests for paperclip/devir_kapisi/devir_kapisi.py (AJA-7139).

The script adds a handoff gate to Paperclip's PATCH /api/issues/:id route.
These tests use a small fake package. They never touch the installed Paperclip.
The gate's JavaScript is run with node against a stub request.
Run: python3 -I -B -m unittest discover -s paperclip/devir_kapisi/tests
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PAKET = os.path.dirname(HERE)
BETIK = os.path.join(PAKET, "devir_kapisi.py")
sys.path.insert(0, PAKET)

import devir_kapisi  # noqa: E402

ORNEK = """import { badRequest, unprocessable, } from "../errors.js";
export function issueRoutes(router) {
    router.patch("/issues/:id", async (req, res) => {
        const isBlocked = existing.status === "blocked";
%s        const titleOrDescriptionChanged = req.body.title !== undefined || req.body.description !== undefined;
    });
}
"""


def ornek_paket(kok, surum=None, capa_sayisi=1):
    yol = os.path.join(kok, "server", "dist", "routes")
    os.makedirs(yol)
    with open(os.path.join(kok, "server", "package.json"), "w", encoding="utf-8") as f:
        json.dump({"name": "@paperclipai/server", "version": surum or devir_kapisi.BEKLENEN_SURUM}, f)
    with open(os.path.join(yol, "issues.js"), "w", encoding="utf-8") as f:
        f.write(ORNEK % (devir_kapisi.CAPA * capa_sayisi))
    return os.path.join(yol, "issues.js")


def calistir(*arguman):
    return subprocess.run([sys.executable, "-I", "-B", BETIK] + list(arguman),
                          capture_output=True, text=True, timeout=60)


def oku(yol):
    with open(yol, encoding="utf-8") as f:
        return f.read()


class Betik(unittest.TestCase):
    def setUp(self):
        self.kok = tempfile.mkdtemp(prefix="devir-kapisi-")
        self.addCleanup(shutil.rmtree, self.kok, ignore_errors=True)

    def test_yama_uygulanir_ve_isaret_bir_kez_yazilir(self):
        hedef = ornek_paket(self.kok)
        sonuc = calistir("uygula", "--paket", self.kok)
        self.assertEqual(sonuc.returncode, 0, sonuc.stdout + sonuc.stderr)
        metin = oku(hedef)
        self.assertEqual(metin.count(devir_kapisi.BASLA), 1)
        self.assertIn(devir_kapisi.CAPA + devir_kapisi.BLOK, metin)

    def test_yama_iki_kez_uygulanmaz(self):
        hedef = ornek_paket(self.kok)
        calistir("uygula", "--paket", self.kok)
        once = oku(hedef)
        sonuc = calistir("uygula", "--paket", self.kok)
        self.assertEqual(sonuc.returncode, 0, sonuc.stdout + sonuc.stderr)
        self.assertIn("zaten", sonuc.stdout)
        self.assertEqual(oku(hedef), once)

    def test_farkli_surumde_durur_ve_dosyaya_dokunmaz(self):
        hedef = ornek_paket(self.kok, surum="2026.1201.0")
        once = oku(hedef)
        for komut in ("uygula", "geri-al"):
            sonuc = calistir(komut, "--paket", self.kok)
            self.assertEqual(sonuc.returncode, 1, sonuc.stdout + sonuc.stderr)
            self.assertIn("2026.1201.0", sonuc.stdout + sonuc.stderr)
            self.assertEqual(oku(hedef), once)

    def test_geri_alma_dosyayi_bayt_bayt_geri_getirir(self):
        hedef = ornek_paket(self.kok)
        once = oku(hedef)
        calistir("uygula", "--paket", self.kok)
        sonuc = calistir("geri-al", "--paket", self.kok)
        self.assertEqual(sonuc.returncode, 0, sonuc.stdout + sonuc.stderr)
        self.assertEqual(oku(hedef), once)

    def test_yama_yokken_geri_alma_dosyaya_dokunmaz(self):
        hedef = ornek_paket(self.kok)
        once = oku(hedef)
        sonuc = calistir("geri-al", "--paket", self.kok)
        self.assertEqual(sonuc.returncode, 0, sonuc.stdout + sonuc.stderr)
        self.assertEqual(oku(hedef), once)

    def test_capa_yoksa_ya_da_birden_coksa_durur(self):
        for sayi in (0, 2):
            kok = os.path.join(self.kok, str(sayi))
            hedef = ornek_paket(kok, capa_sayisi=sayi)
            once = oku(hedef)
            sonuc = calistir("uygula", "--paket", kok)
            self.assertEqual(sonuc.returncode, 1, sonuc.stdout + sonuc.stderr)
            self.assertEqual(oku(hedef), once)

    def test_elle_degisen_blok_geri_alinmaz(self):
        hedef = ornek_paket(self.kok)
        calistir("uygula", "--paket", self.kok)
        degisen = oku(hedef).replace("devir-araci: v1", "devir-araci: v2")
        with open(hedef, "w", encoding="utf-8") as f:
            f.write(degisen)
        once = oku(hedef)
        sonuc = calistir("geri-al", "--paket", self.kok)
        self.assertEqual(sonuc.returncode, 1, sonuc.stdout + sonuc.stderr)
        self.assertEqual(oku(hedef), once)

    def test_durum_yamanin_varligini_soyler(self):
        ornek_paket(self.kok)
        self.assertIn("uygulanmadı", calistir("durum", "--paket", self.kok).stdout)
        calistir("uygula", "--paket", self.kok)
        self.assertIn("uygulandı", calistir("durum", "--paket", self.kok).stdout)


# The gate block runs inside a stub of the route handler.
DENEME = r"""
class HttpError extends Error { constructor(status, message, details) { super(message); this.status = status; this.details = details; } }
const unprocessable = (message, details) => new HttpError(422, message, details);
async function denetle(req, existing, normalizedAssigneeAgentId) {
%s
    return { sonuc: "gecti" };
}
const durumlar = JSON.parse(process.argv[2]);
const sonuclar = [];
for (const d of durumlar) {
    try { sonuclar.push(await denetle(d.req, d.existing, d.yeni)); }
    catch (e) { sonuclar.push({ sonuc: "ret", status: e.status, code: e.details?.code, mesaj: e.message }); }
}
console.log(JSON.stringify(sonuclar));
"""

AJAN_A = "aaaaaaaa-0000-0000-0000-000000000001"
AJAN_B = "bbbbbbbb-0000-0000-0000-000000000002"


def durum(actor, yeni, yorum=None, sahip=AJAN_A):
    govde = {"assigneeAgentId": yeni}
    if yorum is not None:
        govde["comment"] = yorum
    return {"req": {"actor": actor, "body": govde}, "existing": {"assigneeAgentId": sahip}, "yeni": yeni}


AJAN = {"type": "agent", "agentId": AJAN_A}
KULLANICI = {"type": "board", "userId": "kullanici-1"}


class Kapi(unittest.TestCase):
    def denetle(self, *durumlar):
        node = shutil.which("node")
        self.assertIsNotNone(node, "Kapı testleri node ister")
        betik = DENEME % devir_kapisi.BLOK
        with tempfile.TemporaryDirectory() as klasor:
            yol = os.path.join(klasor, "deneme.mjs")
            with open(yol, "w", encoding="utf-8") as f:
                f.write(betik)
            sonuc = subprocess.run([node, yol, json.dumps(list(durumlar))],
                                   capture_output=True, text=True, timeout=60)
        self.assertEqual(sonuc.returncode, 0, sonuc.stderr)
        return json.loads(sonuc.stdout)

    def test_isaretsiz_ajan_devri_422_ile_reddedilir(self):
        for yorum in (None, "", "Devrediyorum.", "devir-araci: v1\nSonra bir satır daha."):
            [sonuc] = self.denetle(durum(AJAN, AJAN_B, yorum))
            self.assertEqual(sonuc["sonuc"], "ret", yorum)
            self.assertEqual(sonuc["status"], 422)
            self.assertEqual(sonuc["code"], "handoff_tool_required")
            self.assertIn("devir.py", sonuc["mesaj"])

    def test_son_satiri_isaretli_devir_gecer(self):
        for yorum in ("### Devir notu\nBitti.\n\ndevir-araci: v1\n", "devir-araci: v1", "Not\r\ndevir-araci: v1  \r\n"):
            [sonuc] = self.denetle(durum(AJAN, AJAN_B, yorum))
            self.assertEqual(sonuc["sonuc"], "gecti", yorum)

    def test_denetim_disindaki_istekler_gecer(self):
        sonuclar = self.denetle(
            durum(AJAN, AJAN_A, sahip=None),        # agent takes the task itself
            durum(AJAN, None),                      # agent releases the task
            durum(AJAN, AJAN_B, sahip=AJAN_B),      # owner does not change
            durum(KULLANICI, AJAN_B, "Al."),        # a user hands the task over
            durum({"type": "system"}, AJAN_B),      # the system hands the task over
            # No owner field: the missing key is undefined in JavaScript.
            {"req": {"actor": AJAN, "body": {"status": "done"}}, "existing": {"assigneeAgentId": AJAN_A}},
        )
        self.assertEqual([s["sonuc"] for s in sonuclar], ["gecti"] * 6)


if __name__ == "__main__":
    unittest.main()
