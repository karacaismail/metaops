#!/usr/bin/env python3
"""Handoff gate patch for Paperclip's PATCH /api/issues/:id route (AJA-7139).

An agent may hand a task to another agent only through the handoff tool
(metaops/devir/devir.py). The tool ends its comment with "devir-araci: v1".
The patch rejects any other agent-to-agent handoff with 422 handoff_tool_required.

Usage:
  python3 -I devir_kapisi.py durum   --paket <node_modules/@paperclipai>
  python3 -I devir_kapisi.py uygula  --paket <node_modules/@paperclipai>
  python3 -I devir_kapisi.py geri-al --paket <node_modules/@paperclipai>

Exit codes: 0 done (or nothing to do), 1 stopped, nothing changed.
The script never restarts Paperclip. A running server keeps the old code until restart.
"""
import argparse
import json
import os
import sys
import tempfile

BEKLENEN_SURUM = "2026.1117.0"
HEDEF = os.path.join("server", "dist", "routes", "issues.js")
SURUM_DOSYASI = os.path.join("server", "package.json")
ISARET = "devir-araci: v1"
KOMUT = "python3 -I /Users/w6x/Documents/metaops/devir/devir.py <AJA-numara> --kime <ajan-id> --yorum <dosya.md>"

# The block goes right after this line. The owner reference is resolved here.
CAPA = ("        const normalizedAssigneeAgentId = await normalizeIssueAssigneeAgentReference("
        "existing.companyId, req.body.assigneeAgentId, { actorType: req.actor.type });\n")
BASLA = "        // devir-kapisi v1 basla (metaops/paperclip/devir_kapisi, AJA-7139)\n"
BITIS = "        // devir-kapisi v1 bitis\n"
BLOK = BASLA + (
    "        if (req.actor.type === \"agent\" && typeof normalizedAssigneeAgentId === \"string\" &&\n"
    "            normalizedAssigneeAgentId.length > 0 &&\n"
    "            normalizedAssigneeAgentId !== existing.assigneeAgentId &&\n"
    "            normalizedAssigneeAgentId !== req.actor.agentId) {\n"
    "            const devirSatirlari = typeof req.body.comment === \"string\" ? req.body.comment.trimEnd().split(/\\r?\\n/) : [];\n"
    "            if (devirSatirlari.length === 0 || devirSatirlari[devirSatirlari.length - 1].trim() !== %s) {\n"
    "                throw unprocessable(%s, { code: \"handoff_tool_required\", command: %s });\n"
    "            }\n"
    "        }\n"
) % (json.dumps(ISARET),
     json.dumps("Isi baska ajana yalniz devir araci verir. Su komutu kullanin: " + KOMUT),
     json.dumps(KOMUT)) + BITIS


class Durdu(Exception):
    """The script stopped without changing anything."""


def yollar(paket):
    return os.path.join(paket, HEDEF), os.path.join(paket, SURUM_DOSYASI)


def oku(yol):
    try:
        with open(yol, encoding="utf-8") as f:
            return f.read()
    except OSError as hata:
        raise Durdu("Dosya okunamadı: %s (%s)" % (yol, hata))


def surumu_denetle(paket):
    _, surum_yolu = yollar(paket)
    try:
        surum = json.loads(oku(surum_yolu)).get("version")
    except ValueError:
        raise Durdu("Sürüm dosyası okunamadı: %s" % surum_yolu)
    if surum != BEKLENEN_SURUM:
        raise Durdu("Paperclip sürümü farklı: %s. Beklenen sürüm %s. Yama değişmedi." % (surum, BEKLENEN_SURUM))


def yaz(yol, metin):
    # Write a sibling file first, then rename it. A crash never leaves half a file.
    klasor = os.path.dirname(yol)
    kip = os.stat(yol).st_mode & 0o777
    fd, gecici = tempfile.mkstemp(prefix=".devir-kapisi-", dir=klasor)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(metin)
        os.chmod(gecici, kip)
        os.replace(gecici, yol)
    except BaseException:
        if os.path.exists(gecici):
            os.unlink(gecici)
        raise


def durum(paket):
    surumu_denetle(paket)
    metin = oku(yollar(paket)[0])
    if BLOK in metin:
        return "uygulandı"
    if BASLA in metin or BITIS in metin:
        raise Durdu("Yama bloğu elle değişmiş. Dosyayı elle denetleyin.")
    if metin.count(CAPA) != 1:
        raise Durdu("Yamanın yeri bulunamadı. Çapa satırı %d kez geçiyor, 1 olmalı." % metin.count(CAPA))
    return "uygulanmadı"


def uygula(paket):
    if durum(paket) == "uygulandı":
        return "Yama zaten uygulanmış. Dosya değişmedi."
    hedef = yollar(paket)[0]
    yaz(hedef, oku(hedef).replace(CAPA, CAPA + BLOK, 1))
    return "Yama uygulandı. Sunucu yeniden başlayınca geçerli olur."


def geri_al(paket):
    surumu_denetle(paket)
    hedef = yollar(paket)[0]
    metin = oku(hedef)
    if BLOK not in metin:
        if BASLA in metin or BITIS in metin:
            raise Durdu("Yama bloğu elle değişmiş. Geri alma yapılmadı.")
        return "Yama uygulanmamış. Dosya değişmedi."
    if metin.count(BLOK) != 1:
        raise Durdu("Yama bloğu birden çok kez geçiyor. Geri alma yapılmadı.")
    yaz(hedef, metin.replace(BLOK, "", 1))
    return "Yama geri alındı. Sunucu yeniden başlayınca geçerli olur."


def main(argv=None):
    ayrac = argparse.ArgumentParser(description="Paperclip devir kapısı yaması (AJA-7139).")
    ayrac.add_argument("komut", choices=("durum", "uygula", "geri-al"))
    ayrac.add_argument("--paket", required=True, help="Kurulu node_modules/@paperclipai klasörü")
    args = ayrac.parse_args(argv)
    paket = os.path.abspath(args.paket)
    try:
        if args.komut == "durum":
            print("Yama %s: %s" % (durum(paket), os.path.join(paket, HEDEF)))
        elif args.komut == "uygula":
            print(uygula(paket))
        else:
            print(geri_al(paket))
    except Durdu as hata:
        print("Durdu: %s" % hata)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
