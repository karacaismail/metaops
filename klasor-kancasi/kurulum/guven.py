#!/usr/bin/env python3
"""Codex güven kaydını klasör kancasının güncel özetine göre yeniler.

Codex yeni ya da değişmiş kancayı güven kaydı olmadan çalıştırmaz.
Betik özeti Codex'in kendi hooks/list yanıtından alır. Özeti kendisi hesaplamaz.
Kayıt varsa yerinde güncellenir. Yoksa dosyanın sonuna eklenir.
Kullanım: guven.py --yedek <klasör> <CODEX_HOME> [<CODEX_HOME> ...]
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hooks_list import hooks_list  # noqa: E402
from kur import IZ, yedekle  # noqa: E402


def guven_yaz(metin, anahtar, ozet):
    """config.toml metnine anahtarın güven kaydını yazar. Yeni metni verir."""
    baslik = '[hooks.state."%s"]' % anahtar
    satirlar = metin.split("\n")
    for i, satir in enumerate(satirlar):
        if satir.strip() != baslik:
            continue
        j = i + 1
        while j < len(satirlar) and not satirlar[j].lstrip().startswith("["):
            if re.match(r"\s*trusted_hash\s*=", satirlar[j]):
                satirlar[j] = 'trusted_hash = "%s"' % ozet
                return "\n".join(satirlar)
            j += 1
        satirlar.insert(i + 1, 'trusted_hash = "%s"' % ozet)
        return "\n".join(satirlar)
    if metin and not metin.endswith("\n"):
        metin += "\n"
    return metin + '\n%s\ntrusted_hash = "%s"\n' % (baslik, ozet)


def yenile(home, yedek):
    yanit = hooks_list(home)
    kancalar = [h for veri in yanit["result"]["data"] for h in veri["hooks"]
                if IZ in h.get("command", "")]
    if len(kancalar) != 1:
        raise SystemExit("%s: klasör kancası %d kez bulundu, 1 olmalı" % (home, len(kancalar)))
    kanca = kancalar[0]
    if kanca["trustStatus"] == "trusted":
        return kanca["key"], "zaten güvenilir"
    yol = os.path.join(home, "config.toml")
    yedekle(yol, yedek)
    with open(yol, encoding="utf-8") as f:
        metin = f.read()
    with open(yol, "w", encoding="utf-8") as f:
        f.write(guven_yaz(metin, kanca["key"], kanca["currentHash"]))
    return kanca["key"], "güven kaydı yazıldı (önceki durum: %s)" % kanca["trustStatus"]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--yedek", required=True, help="eski config.toml kopyasının klasörü")
    p.add_argument("homes", nargs="+", metavar="CODEX_HOME")
    ns = p.parse_args(argv)
    for home in ns.homes:
        anahtar, durum = yenile(home, ns.yedek)
        print(home, anahtar, durum)
        _, son = yenile(home, None)
        if son != "zaten güvenilir":
            raise SystemExit("%s: güven kaydından sonra kanca hâlâ güvenilir değil" % home)
    return 0


if __name__ == "__main__":
    sys.exit(main())
