#!/usr/bin/env python3
"""Test zayıflatma denetimi (AJA-3271).

Bir PR'ın farkını okur. Farkta test silme ya da test atlatma arar.
Denetim yalnız dosya listesine ve farka bakar. Testleri çalıştırmaz.
Sonuç yalnız rapordur. Karar betiği bu sonucu sonra okuyabilir.

Üç tür bulgu vardır:

- silinen-test-dosyasi: Test dosyası silindi ya da test olmayan bir ada taşındı.
- atlatma: Test dosyasına skip, only, xfail gibi bir işaret eklendi.
- silinen-test: Bir test fonksiyonu silindi ve farkın başka yerinde geri eklenmedi.

Kullanım:

    git -c core.quotePath=false diff -M --no-color <taban>...<uc> > fark.diff
    python3 -I zayiflatma_denetimi.py --fark fark.diff [--json]

Çıktının ilk satırı "test-zayiflatma: VAR" ya da "test-zayiflatma: YOK" olur.
GITHUB_OUTPUT tanımlıysa sonuc, dosyalar ve rapor çıktıları yazılır.
GITHUB_STEP_SUMMARY tanımlıysa adım özeti yazılır.
Çıkış kodu sonuçtan bağımsız olarak 0'dır. Fark okunamazsa 2'dir.
"""
import argparse
import collections
import json
import os
import re
import sys

KOD_UZANTILARI = (".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".go", ".rb")
TEST_KLASORLERI = {"tests", "test", "__tests__", "spec", "specs", "e2e"}
TEST_ADI = re.compile(
    r"^(?:test_.+\.py|.+_test\.py|.+\.(?:test|spec)\.(?:js|jsx|ts|tsx|mjs|cjs|mts|cts)"
    r"|.+_test\.go|.+_(?:spec|test)\.rb)$"
)

ATLATMA_ISARETLERI = [re.compile(p) for p in (
    r"\b(?:it|test|describe|context|suite|specify)\.(?:skip|only|fixme|todo)\b",
    r"(?<![\w.])(?:xit|xtest|xdescribe|xcontext|fit|fdescribe)\s*\(",
    r"\bunittest\.skip",
    r"^\s*@skip(?:If|Unless)?\b",
    r"\bpytest\.mark\.(?:skip|skipif|xfail)\b",
    r"\bpytest\.(?:skip|xfail)\s*\(",
    r"\.skipTest\s*\(",
    r"\bSkipTest\b",
    r"\bt\.Skip(?:Now|f)?\s*\(",
)]

TEST_FONKSIYONU = [re.compile(p) for p in (
    r"^\s*(?:async\s+)?def\s+(test\w*)\s*\(",
    r"^func\s+(Test\w+)\s*\(",
    r"^\s*(?:it|test|describe)(?:\.\w+)*\s*\(\s*(['\"`])(?P<ad>.*?)\1",
)]

AYRINTI_SINIRI = 200


def test_dosyasi_mi(yol):
    """Yol bir test kodu dosyasıysa True döner. Örnek veri dosyaları test sayılmaz."""
    if not yol or not yol.endswith(KOD_UZANTILARI):
        return False
    parcalar = yol.split("/")
    return bool(TEST_ADI.match(parcalar[-1])) or any(p in TEST_KLASORLERI for p in parcalar[:-1])


def _baslik_yollari(satir):
    govde = satir[len("diff --git "):]
    orta = (len(govde) - 1) // 2
    if len(govde) % 2 == 1 and govde[orta] == " " and govde[:2] == "a/" and govde[orta + 1:orta + 3] == "b/":
        if govde[2:orta] == govde[orta + 3:]:
            return govde[2:orta], govde[orta + 3:]
    m = re.match(r"^a/(.*?) b/(.*)$", govde)
    return (m.group(1), m.group(2)) if m else (None, None)


def _yol(deger, onek):
    deger = deger.split("\t", 1)[0]
    if deger == "/dev/null":
        return None
    return deger[len(onek):] if deger.startswith(onek) else deger


def dosyalari_ayir(fark):
    """Birleşik git farkını dosya kayıtlarına ayırır."""
    dosyalar = []
    kayit = None
    eski_kalan = yeni_kalan = 0
    for satir in fark.splitlines():
        if eski_kalan > 0 or yeni_kalan > 0:
            if satir.startswith("\\"):
                continue
            isaret, icerik = satir[:1], satir[1:]
            if isaret == "-":
                kayit["silinen"].append(icerik)
                eski_kalan -= 1
                continue
            if isaret == "+":
                kayit["eklenen"].append(icerik)
                yeni_kalan -= 1
                continue
            if isaret in (" ", ""):
                eski_kalan -= 1
                yeni_kalan -= 1
                continue
            eski_kalan = yeni_kalan = 0
        if satir.startswith("diff --git "):
            eski, yeni = _baslik_yollari(satir)
            kayit = {"eski": eski, "yeni": yeni, "silindi": False, "silinen": [], "eklenen": []}
            dosyalar.append(kayit)
        elif kayit is None:
            continue
        elif satir.startswith("deleted file mode"):
            kayit["silindi"] = True
        elif satir.startswith("rename from "):
            kayit["eski"] = satir[len("rename from "):]
        elif satir.startswith("rename to "):
            kayit["yeni"] = satir[len("rename to "):]
        elif satir.startswith("--- "):
            kayit["eski"] = _yol(satir[4:], "a/") or kayit["eski"]
        elif satir.startswith("+++ "):
            yeni = _yol(satir[4:], "b/")
            if yeni is None:
                kayit["silindi"] = True
            else:
                kayit["yeni"] = yeni
        elif satir.startswith("@@"):
            m = re.match(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@", satir)
            if m:
                eski_kalan = int(m.group(1)) if m.group(1) is not None else 1
                yeni_kalan = int(m.group(2)) if m.group(2) is not None else 1
    return dosyalar


def _test_adi(satir):
    for desen in TEST_FONKSIYONU:
        m = desen.match(satir)
        if m:
            return m.group("ad") if "ad" in desen.groupindex else m.group(1)
    return None


def _kisalt(metin):
    metin = metin.strip()
    return metin if len(metin) <= AYRINTI_SINIRI else metin[:AYRINTI_SINIRI] + "…"


def denetle(fark):
    """Farkı denetler. {"sonuc", "dosyalar", "bulgular"} sözlüğü döner."""
    bulgular = []
    silinen_adlar = []
    eklenen_adlar = collections.Counter()
    silinen_satirlar = collections.Counter()
    kayitlar = dosyalari_ayir(fark)

    for k in kayitlar:
        eski_test = test_dosyasi_mi(k["eski"])
        yeni_test = test_dosyasi_mi(k["yeni"])
        if eski_test and k["silindi"]:
            bulgular.append({"tur": "silinen-test-dosyasi", "dosya": k["eski"], "ayrinti": "dosya silindi"})
            continue
        if eski_test and not yeni_test and k["eski"] != k["yeni"]:
            bulgular.append({"tur": "silinen-test-dosyasi", "dosya": k["eski"],
                             "ayrinti": "test olmayan ada taşındı: " + str(k["yeni"])})
            continue
        if eski_test:
            silinen_satirlar.update(s.strip() for s in k["silinen"])
            for s in k["silinen"]:
                ad = _test_adi(s)
                if ad:
                    silinen_adlar.append((k["eski"], ad))
        if yeni_test:
            for s in k["eklenen"]:
                ad = _test_adi(s)
                if ad:
                    eklenen_adlar[ad] += 1

    for dosya, ad in silinen_adlar:
        if eklenen_adlar[ad] > 0:
            eklenen_adlar[ad] -= 1
        else:
            bulgular.append({"tur": "silinen-test", "dosya": dosya, "ayrinti": ad})

    for k in kayitlar:
        if k["silindi"] or not test_dosyasi_mi(k["yeni"]):
            continue
        for s in k["eklenen"]:
            if not any(d.search(s) for d in ATLATMA_ISARETLERI):
                continue
            if silinen_satirlar[s.strip()] > 0:
                silinen_satirlar[s.strip()] -= 1
                continue
            bulgular.append({"tur": "atlatma", "dosya": k["yeni"], "ayrinti": _kisalt(s)})

    bulgular.sort(key=lambda b: (b["dosya"], b["tur"], b["ayrinti"]))
    dosyalar = sorted({b["dosya"] for b in bulgular})
    return {"sonuc": "VAR" if bulgular else "YOK", "dosyalar": dosyalar, "bulgular": bulgular}


def metin(sonuc):
    satirlar = ["test-zayiflatma: " + sonuc["sonuc"]]
    if not sonuc["bulgular"]:
        satirlar.append("Test silme ya da test atlatma bulunmadı.")
    for b in sonuc["bulgular"]:
        satirlar.append("- {}: {} ({})".format(b["tur"], b["dosya"], b["ayrinti"]))
    return "\n".join(satirlar) + "\n"


def _tek_satir(deger):
    return deger.replace("\r", "?").replace("\n", "?")


def github_yaz(sonuc, metni):
    cikti = os.environ.get("GITHUB_OUTPUT")
    if cikti:
        with open(cikti, "a", encoding="utf-8") as fh:
            fh.write("sonuc=" + sonuc["sonuc"] + "\n")
            fh.write("dosyalar=" + ",".join(_tek_satir(d) for d in sonuc["dosyalar"]) + "\n")
            fh.write("rapor=" + json.dumps(sonuc, ensure_ascii=False) + "\n")
    ozet = os.environ.get("GITHUB_STEP_SUMMARY")
    if ozet:
        with open(ozet, "a", encoding="utf-8") as fh:
            fh.write("## Test zayıflatma denetimi\n\n~~~~text\n" + metni + "~~~~\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="PR farkında test silme ya da atlatma arar.")
    ap.add_argument("--fark", required=True, help="Birleşik git farkı dosyası. '-' standart girdidir.")
    ap.add_argument("--json", action="store_true", help="Sonucu JSON olarak yazar.")
    args = ap.parse_args(argv)
    try:
        if args.fark == "-":
            fark = sys.stdin.read()
        else:
            with open(args.fark, encoding="utf-8", errors="replace") as fh:
                fark = fh.read()
    except OSError as hata:
        print("Fark okunamadı: {}".format(hata), file=sys.stderr)
        return 2
    sonuc = denetle(fark)
    metni = metin(sonuc)
    sys.stdout.write(json.dumps(sonuc, ensure_ascii=False, indent=2) + "\n" if args.json else metni)
    github_yaz(sonuc, metni)
    return 0


if __name__ == "__main__":
    sys.exit(main())
