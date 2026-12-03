#!/usr/bin/env python3
"""Ev ve Belgeler klasörünün kökünü denetler (AJA-5271).

Betik iki klasörün yalnız kökünü okur. Alt klasörlere inmez.
İzin listesinde olmayan her öğe bir ihlaldir.
Betik hiçbir dosyayı silmez, taşımaz ve yazmaz.

Çıkış kodları:
  0  ihlal yok
  1  en az bir ihlal var
  2  izin listesi ya da kök klasör okunamadı

İzin listesinin biçimi:
  - Her satırda bir izin vardır: "<kök>/<ad>".
  - Kök "ev" ya da "belgeler" olur.
  - Ad bir desen olabilir. Örneğin "ev/.claude.json.backup.*".
  - " # " işaretinden sonrası nottur. Bitiş koşulu buraya yazılır.
  - "#" ile başlayan satır ve boş satır atlanır.
"""
import argparse
import fnmatch
import os
import sys

VARSAYILAN_EV = "/Users/w6x"
VARSAYILAN_BELGELER = "/Users/w6x/Documents"
VARSAYILAN_LISTE = "/Users/w6x/.config/claude-denetim/klasor-izin.txt"
KOKLER = ("ev", "belgeler")


class ListeHatasi(Exception):
    pass


def listeyi_oku(yol):
    """İzin listesini okur. Her kök için (desen, not) çiftlerini döndürür."""
    izinler = {kok: [] for kok in KOKLER}
    try:
        with open(yol, encoding="utf-8") as dosya:
            satirlar = dosya.read().splitlines()
    except OSError as hata:
        raise ListeHatasi(f"İzin listesi okunamadı: {yol} ({hata.strerror})") from None
    for sira, satir in enumerate(satirlar, start=1):
        if not satir.strip() or satir.lstrip().startswith("#"):
            continue
        desen, _, notu = satir.partition(" # ")
        desen = desen.strip()
        kok, ayrac, ad = desen.partition("/")
        if not ayrac or kok not in KOKLER or not ad or "/" in ad:
            raise ListeHatasi(
                f"İzin listesi hatalı, {sira}. satır: {satir!r}. "
                "Biçim \"ev/<ad>\" ya da \"belgeler/<ad>\" olmalıdır."
            )
        izinler[kok].append((ad, notu.strip()))
    return izinler


def koku_oku(yol):
    """Kökteki öğelerin adlarını okur. Sembolik bağları izlemez."""
    try:
        with os.scandir(yol) as ogeler:
            return sorted(oge.name for oge in ogeler)
    except OSError as hata:
        raise ListeHatasi(f"Kök klasör okunamadı: {yol} ({hata.strerror})") from None


def izinli_mi(ad, desenler):
    return any(fnmatch.fnmatchcase(ad, desen) for desen, _ in desenler)


def denetle(kok_yollari, izinler):
    """İhlalleri, yerinde olmayan izinleri ve koşullu izinleri döndürür."""
    ihlaller, eksikler, kosullular = [], [], []
    for kok in KOKLER:
        yol = kok_yollari[kok]
        adlar = koku_oku(yol)
        for ad in adlar:
            if not izinli_mi(ad, izinler[kok]):
                ihlaller.append(os.path.join(yol, ad))
        for desen, notu in izinler[kok]:
            eslesen = [ad for ad in adlar if fnmatch.fnmatchcase(ad, desen)]
            if not eslesen:
                eksikler.append(f"{kok}/{desen}")
            elif notu:
                kosullular.append(f"{kok}/{desen}: {notu}")
    return ihlaller, eksikler, kosullular


def main(argv=None):
    ayr = argparse.ArgumentParser(description="Ev ve Belgeler kökünü izin listesine göre denetler.")
    ayr.add_argument("--ev", default=VARSAYILAN_EV, help="Ev klasörü")
    ayr.add_argument("--belgeler", default=VARSAYILAN_BELGELER, help="Belgeler klasörü")
    ayr.add_argument("--liste", default=VARSAYILAN_LISTE, help="İzin listesi dosyası")
    ayr.add_argument("--sessiz", action="store_true", help="Yalnız ihlalleri yaz")
    secenek = ayr.parse_args(argv)

    try:
        izinler = listeyi_oku(secenek.liste)
        ihlaller, eksikler, kosullular = denetle(
            {"ev": secenek.ev, "belgeler": secenek.belgeler}, izinler
        )
    except ListeHatasi as hata:
        print(hata, file=sys.stderr)
        return 2

    if not secenek.sessiz:
        if kosullular:
            print(f"Koşullu izin: {len(kosullular)} öğe.")
            for satir in kosullular:
                print(f"  {satir}")
        if eksikler:
            print(f"Listede var ama yerinde yok: {len(eksikler)} öğe. Bu izinler listeden çıkarılabilir.")
            for satir in eksikler:
                print(f"  {satir}")
    if ihlaller:
        print(f"İhlal: {len(ihlaller)} öğe izin listesinde yok.")
        for yol in ihlaller:
            print(f"  {yol}")
        return 1
    print("İhlal yok.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
