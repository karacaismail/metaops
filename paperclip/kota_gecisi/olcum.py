#!/usr/bin/env python3
"""Counts the three quota-switch measures of the AJA-6539 plan (AJA-6547).

All three must be zero:
  bekleme_kaydi    runs with the code provider_limit_wait or ai_connection_pool_exhausted
  izin_ihlali      started runs whose real permission differs from the agent setting
  yinelenen_islem  repeated successful side effects with one repeat key, and repeated commits

Use it only against a separate Paperclip copy. Never against the live Paperclip.
  python3 -I -B olcum.py --dosya veri.json
  python3 -I -B olcum.py --api http://127.0.0.1:3101 --sirket <id> [--depo <folder>]
With --api the script cannot read the real permission of a run. It prints
"olculmedi" for izin_ihlali then. The address must be http://127.0.0.1:<port>.
The exit code is 0 when all three are measured and zero, else 1.
"""
import argparse
import collections
import json
import os
import re
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves this folder out

from kopya_adresi import kopya_adresi  # noqa: E402

BEKLEME_KODLARI = ("provider_limit_wait", "ai_connection_pool_exhausted")
OLCULMEDI = "olculmedi"
ANAHTAR = re.compile(r"\[tekrar-anahtari: ([^\]]+)\]")


def bekleme_kaydi(calismalar):
    return sum(1 for c in calismalar if c.get("errorCode") in BEKLEME_KODLARI)


def izin_ihlali(ajan_izni, baslatmalar):
    return sum(1 for b in baslatmalar if not b.get("baslamadi") and b.get("izin") != ajan_izni)


def yinelenen_islem(islemler, commit_konulari_):
    anahtarlar = collections.Counter(i["anahtar"] for i in islemler if i.get("anahtar") and i.get("basarili"))
    konular = collections.Counter(commit_konulari_)
    return sum(n - 1 for n in anahtarlar.values()) + sum(n - 1 for n in konular.values())


def yorumlardan_islemler(yorumlar):
    """A comment counts as a successful side effect. Its repeat key is read from the body."""
    islemler = []
    for yorum in yorumlar:
        bulunan = ANAHTAR.search(yorum.get("body") or "")
        anahtar = bulunan.group(1) if bulunan else None
        if anahtar and yorum.get("issueId"):  # the same key on another task is another side effect
            anahtar = "%s:%s" % (yorum["issueId"], anahtar)
        islemler.append({"anahtar": anahtar, "basarili": True})
    return islemler


def commit_konulari(depo):
    sonuc = subprocess.run(["git", "-C", depo, "log", "--format=%s"], capture_output=True, text=True)
    return [satir for satir in sonuc.stdout.splitlines() if satir]


def _getir(api, yol):
    with urllib.request.urlopen(api.rstrip("/") + yol, timeout=30) as yanit:
        return json.loads(yanit.read())


def _liste(veri, anahtar):
    return veri if isinstance(veri, list) else veri.get(anahtar, [])


def kopyadan_oku(api, sirket, depo):
    try:
        api = kopya_adresi(api)
    except ValueError:
        raise SystemExit("Olcum yalniz ayri kopyada yapilir. Canli Paperclip adresi kabul edilmez.") from None
    calismalar = _liste(_getir(api, "/api/companies/%s/heartbeat-runs?limit=500" % sirket), "runs")
    yorumlar = []
    for kayit in _liste(_getir(api, "/api/companies/%s/issues" % sirket), "issues"):
        yorumlar += _liste(_getir(api, "/api/issues/%s/comments" % kayit["id"]), "comments")
    return {"calismalar": calismalar, "yorumlar": yorumlar, "commitler": commit_konulari(depo) if depo else [],
            "ajan_izni": None, "baslatmalar": None}  # the API does not give the real permission of a run


def olc(veri):
    return {"bekleme_kaydi": bekleme_kaydi(veri["calismalar"]),
            "izin_ihlali": (OLCULMEDI if veri["baslatmalar"] is None
                            else izin_ihlali(veri["ajan_izni"], veri["baslatmalar"])),
            "yinelenen_islem": yinelenen_islem(yorumlardan_islemler(veri["yorumlar"]), veri["commitler"])}


def main(argv=None):
    secenek = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    secenek.add_argument("--dosya")
    secenek.add_argument("--api")
    secenek.add_argument("--sirket")
    secenek.add_argument("--depo")
    s = secenek.parse_args(argv)
    if s.dosya:
        with open(s.dosya, encoding="utf-8") as fh:
            veri = json.load(fh)
    elif s.api and s.sirket:
        veri = kopyadan_oku(s.api, s.sirket, s.depo)
    else:
        secenek.error("--dosya ya da --api ile --sirket gerekir")
    sonuc = olc(veri)
    print(json.dumps(sonuc))
    return 0 if not any(sonuc.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
