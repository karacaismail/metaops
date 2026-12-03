#!/usr/bin/env python3
"""Klasör kancasını kurar. İki alt komut vardır.

kopya: Kancayı birleşmiş bir main commit'inden kurulum klasörüne yazar.
ayar:  Kanca kaydını Claude ve Codex ayar dosyalarına ekler.

Betik Git çalışma kopyasındaki dosyayı kopyalamaz. Dosyayı commit'ten okur.
Böylece kurulan kanca, incelenip birleşmiş kodla aynı olur.
Python 3.9 ile çalışır. Yalnız standart kitaplığı kullanır.
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys

BURASI = os.path.dirname(os.path.abspath(__file__))
ORNEK = os.path.join(os.path.dirname(BURASI), "ornek")
KURULUM = "/Users/w6x/.local/share/klasor-kancasi"
KAYNAK_YOL = "klasor-kancasi/kanca.py"
IZ = "klasor-kancasi/kanca.py"
# Tam ad yazılır. Yerel "origin/main" adlı dal ana dal sayılmaz (SecOps B-2).
ANA = "refs/remotes/origin/main"


def ornek_kaydi(tur):
    ad = "claude-settings.json" if tur == "claude" else "codex-hooks.json"
    with open(os.path.join(ORNEK, ad), encoding="utf-8") as f:
        return json.load(f)["hooks"]["PreToolUse"][0]


def yedekle(yol, yedek):
    """Dosyanın içeriğini yedek klasörüne kopyalar. Bağlantının hedefi kopyalanır."""
    """Yedek klasörü 0700, yedek dosyası 0600 izniyle yazılır (SecOps B-3).
    Ayar dosyasında kişisel bilgi olabilir. Yedeği yalnız sahibi okur.
    """
    if not yedek or not os.path.exists(yol):
        return None
    if not os.path.isdir(yedek):
        # Var olan klasörün iznine dokunulmaz. Yeni klasör umask'tan bağımsız 0700 olur.
        os.makedirs(yedek, mode=0o700)
        os.chmod(yedek, 0o700)
    ad = yol.strip("/").replace("/", "__")
    hedef = os.path.join(yedek, ad)
    if os.path.lexists(hedef):
        os.unlink(hedef)
    fd = os.open(hedef, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as hedef_dosya, open(yol, "rb") as kaynak_dosya:
        os.fchmod(hedef_dosya.fileno(), 0o600)
        shutil.copyfileobj(kaynak_dosya, hedef_dosya)
    return hedef


def git(depo, *argumanlar):
    return subprocess.run(["git", "-C", depo] + list(argumanlar), check=True,
                          capture_output=True).stdout


def kopya(depo, commit, hedef_klasor, yedek, ana=ANA):
    tam = git(depo, "rev-parse", "--verify", commit + "^{commit}").decode().strip()
    # Yalnız ana dala girmiş commit kurulur (SecOps B-7).
    subprocess.run(["git", "-C", depo, "merge-base", "--is-ancestor", tam, ana], check=True)
    icerik = git(depo, "show", "%s:%s" % (tam, KAYNAK_YOL))
    compile(icerik, KAYNAK_YOL, "exec")
    os.makedirs(hedef_klasor, exist_ok=True)
    kanca = os.path.join(hedef_klasor, "kanca.py")
    kaynak = os.path.join(hedef_klasor, "KAYNAK")
    for yol in (kanca, kaynak):
        yedekle(yol, yedek)
    gecici = kanca + ".yeni"
    if os.path.exists(gecici):
        os.chmod(gecici, 0o600)
        os.unlink(gecici)
    with open(gecici, "wb") as f:
        f.write(icerik)
    os.chmod(gecici, 0o444)
    os.replace(gecici, kanca)
    if os.path.exists(kaynak):
        os.chmod(kaynak, 0o600)
    with open(kaynak, "w", encoding="utf-8") as f:
        f.write("kaynak=karacaismail/metaops\ncommit=%s\nsha256=%s\ntarih=%s\n" % (
            tam, hashlib.sha256(icerik).hexdigest(), datetime.date.today().isoformat()))
    os.chmod(kaynak, 0o444)
    return tam, hashlib.sha256(icerik).hexdigest()


def ayar(eslesmeler, yedek):
    """eslesmeler: [(tur, yol)]. tur claude ya da codex olur."""
    sonuc = []
    for tur, yol in eslesmeler:
        if tur not in ("claude", "codex"):
            raise ValueError("tur claude ya da codex olmalı: %s" % tur)
        kayit = ornek_kaydi(tur)
        with open(yol, encoding="utf-8") as f:
            veri = json.load(f)
        liste = veri.setdefault("hooks", {}).setdefault("PreToolUse", [])
        eski = [g for g in liste
                if any(IZ in h.get("command", "") for h in g.get("hooks", []))]
        if eski == [kayit]:
            sonuc.append(("zaten var", yol))
            continue
        yedekle(yol, yedek)
        # Eski klasör kancası kaydı çıkar, yenisi listenin sonuna eklenir.
        # Listedeki öteki kancalara dokunulmaz.
        liste[:] = [g for g in liste if g not in eski] + [kayit]
        metin = json.dumps(veri, indent=2, ensure_ascii=False) + "\n"
        json.loads(metin)
        # open(yol, "w") bağlantının hedefine yazar. Bağlantı korunur.
        with open(yol, "w", encoding="utf-8") as f:
            f.write(metin)
        sonuc.append(("güncellendi" if eski else "kuruldu", yol))
    return sonuc


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    alt = p.add_subparsers(dest="komut", required=True)
    k = alt.add_parser("kopya", help="kancayı main commit'inden kurulum klasörüne yazar")
    k.add_argument("--depo", required=True, help="metaops Git kopyası")
    k.add_argument("--commit", required=True, help="origin/main içindeki commit")
    k.add_argument("--hedef", default=KURULUM)
    k.add_argument("--yedek", required=True, help="eski dosyaların kopyalanacağı klasör")
    a = alt.add_parser("ayar", help="kanca kaydını ayar dosyalarına ekler")
    a.add_argument("--yedek", required=True, help="eski dosyaların kopyalanacağı klasör")
    a.add_argument("dosyalar", nargs="+", metavar="claude=YOL|codex=YOL")
    ns = p.parse_args(argv)
    if ns.komut == "kopya":
        tam, ozet = kopya(ns.depo, ns.commit, ns.hedef, ns.yedek)
        print("kanca kuruldu: %s commit=%s sha256=%s" % (ns.hedef, tam, ozet))
    else:
        eslesmeler = [tuple(d.split("=", 1)) for d in ns.dosyalar]
        for durum, yol in ayar(eslesmeler, ns.yedek):
            print(durum, yol)
    return 0


if __name__ == "__main__":
    sys.exit(main())
