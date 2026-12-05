#!/usr/bin/env python3
"""Devir aracı: işi K-3 ve K-4 kurallarını denetleyerek başka ajana verir.

Kurallar AJA-6250 kaydındadır. Araç AJA-6262 işinde yazıldı.

Kullanım:
  python3 -I devir.py AJA-1234 --kime <ajan-id> --yorum dosya.md
  python3 -I devir.py olc [--json]
  python3 -I devir.py ac --help

Araç Paperclip API'sini ajanın kendi anahtarıyla okur.
Adres ve anahtar şu ortam değişkenlerinden gelir:
  PAPERCLIP_API_URL     Örneğin http://127.0.0.1:3100
  PAPERCLIP_API_KEY     Ajanın anahtarı.
  PAPERCLIP_COMPANY_ID  "olc" ve "ac" komutları kullanır.
  PAPERCLIP_RUN_ID      Varsa devir isteğine eklenir.

Araç devir kayıtlarını yalnız okur. Kural çiğnenmiyorsa tek bir PATCH gönderir.
Eşikler yalnız esikler.json dosyasındadır.

Çıkış kodları: 0 devir yapıldı ya da ölçüm bitti, 1 kural devri reddetti, 2 hata.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone

CI_AD_SINIRI = 5
ADIMLAR = ("gelistirme", "qa", "secops", "committer", "rm")
NEDENLER = ("cakisma", "qa-tekrari", "kayit-eksik", "ci-kirmizi")
KAPALI_DURUMLAR = {"done", "cancelled"}
ISARET = "devir-araci: v1"
VARSAYILAN_ESIKLER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "esikler.json")
ESIK_ALANLARI = ("pencere_saat", "devir_tavani", "geri_donus_siniri")
ISTEK_SURESI = 30
OLC_LISTE_SINIRI = 1000

CIKIS_TAMAM = 0
CIKIS_RET = 1
CIKIS_HATA = 2


class DevirHatasi(Exception):
    pass


# --- Ayar ---------------------------------------------------------------


def esikleri_oku(yol):
    try:
        with open(yol, encoding="utf-8") as f:
            esik = json.load(f)
    except (OSError, ValueError) as hata:
        raise DevirHatasi("Eşik dosyası okunamadı: %s (%s)" % (yol, hata))
    for alan in ESIK_ALANLARI:
        deger = esik.get(alan)
        if type(deger) is not int or deger < 1:
            raise DevirHatasi("Eşik dosyasında '%s' alanı pozitif tam sayı olmalı: %s" % (alan, yol))
    return esik


# --- Paperclip istemcisi --------------------------------------------------


class Paperclip:
    def __init__(self):
        adres = os.environ.get("PAPERCLIP_API_URL")
        anahtar = os.environ.get("PAPERCLIP_API_KEY")
        if not adres or not anahtar:
            raise DevirHatasi("PAPERCLIP_API_URL ve PAPERCLIP_API_KEY tanımlı olmalı.")
        self.adres = adres.rstrip("/")
        if self.adres.endswith("/api"):
            self.adres = self.adres[: -len("/api")]
        self.anahtar = anahtar
        self.run_id = os.environ.get("PAPERCLIP_RUN_ID")

    def istek(self, yontem, yol, govde=None):
        veri = None if govde is None else json.dumps(govde).encode("utf-8")
        istek = urllib.request.Request(self.adres + yol, data=veri, method=yontem)
        istek.add_header("Authorization", "Bearer " + self.anahtar)
        istek.add_header("Accept", "application/json")
        if veri is not None:
            istek.add_header("Content-Type", "application/json")
        if self.run_id and yontem != "GET":
            istek.add_header("X-Paperclip-Run-Id", self.run_id)
        try:
            with urllib.request.urlopen(istek, timeout=ISTEK_SURESI) as yanit:
                ham = yanit.read()
        except urllib.error.HTTPError as hata:
            ayrinti = hata.read()[:300].decode("utf-8", "replace")
            raise DevirHatasi("%s %s isteği %s döndü: %s" % (yontem, yol, hata.code, ayrinti))
        except (urllib.error.URLError, OSError) as hata:
            raise DevirHatasi("%s %s isteği gönderilemedi: %s" % (yontem, yol, hata))
        if not ham:
            return None
        try:
            return json.loads(ham)
        except ValueError:
            raise DevirHatasi("%s %s yanıtı JSON değil." % (yontem, yol))

    def oku(self, yol, **sorgu):
        if sorgu:
            yol += "?" + urllib.parse.urlencode(sorgu)
        return self.istek("GET", yol)


def q(deger):
    return urllib.parse.quote(str(deger), safe="")


def ajan_adlari(api, sirket):
    """Ajan kimliğinden ada eşlem. Liste okunamazsa kimlik kullanılır."""
    try:
        liste = api.oku("/api/companies/%s/agents" % q(sirket))
    except DevirHatasi:
        return {}
    if isinstance(liste, dict):
        liste = liste.get("items") or liste.get("agents") or []
    return {a.get("id"): a.get("name") for a in liste or [] if isinstance(a, dict)}


def ad(adlar, kimlik):
    if kimlik is None:
        return "sahipsiz"
    return adlar.get(kimlik) or kimlik


# --- Devir kayıtları ------------------------------------------------------


def zaman_coz(metin):
    if not isinstance(metin, str) or not metin:
        return None
    metin = metin.strip().replace("Z", "+00:00")
    if "." in metin:
        bas, kalan = metin.split(".", 1)
        kesir = ""
        while kalan and kalan[0].isdigit():
            kesir, kalan = kesir + kalan[0], kalan[1:]
        metin = bas + "." + (kesir + "000000")[:6] + kalan
    try:
        an = datetime.fromisoformat(metin)
    except ValueError:
        return None
    if an.tzinfo is None:
        an = an.replace(tzinfo=timezone.utc)
    return an


def devirler(olaylar, baslangic=None):
    """Sahip değişimlerini sıralar. Başlangıç verilirse eski kayıtları dışarıda bırakır."""
    sonuc = []
    for olay in olaylar or []:
        if not isinstance(olay, dict) or olay.get("action") != "issue.updated":
            continue
        degisim = ((olay.get("details") or {}).get("changes") or {}).get("assigneeAgentId")
        if not isinstance(degisim, dict):
            continue
        kimden, kime = degisim.get("from"), degisim.get("to")
        an = zaman_coz(olay.get("createdAt"))
        if kimden == kime or an is None or (baslangic is not None and an < baslangic):
            continue
        sonuc.append({
            "kimden": kimden,
            "kime": kime,
            "an": an,
            "aktor_turu": olay.get("actorType"),
            "aktor": olay.get("actorId"),
            "run": olay.get("runId"),
        })
    sonuc.sort(key=lambda d: d["an"])
    return sonuc


def is_etkinligi(api, issue_id):
    olaylar = api.oku("/api/issues/%s/activity" % q(issue_id))
    if isinstance(olaylar, dict):
        olaylar = olaylar.get("items") or []
    return olaylar


# --- Devir kuralları -----------------------------------------------------------


def kurallari_denetle(gecmis, kimden, kime, esik, adlar):
    """Çiğnenen her kural için bir ret mesajı döndürür."""
    retler = []
    saat = esik["pencere_saat"]
    cift = {kimden, kime}
    cift_devirleri = [d for d in gecmis if {d["kimden"], d["kime"]} == cift]
    geri_yon_var = any(d["kimden"] == kime and d["kime"] == kimden for d in cift_devirleri)
    if geri_yon_var and len(cift_devirleri) >= esik["geri_donus_siniri"]:
        retler.append(
            "K-3: bu iş son %d saatte %s ile %s arasında zaten döndü.\n"
            "Neden: iki ajan arasında %d devir var. Bu devir %d. dönüş olurdu.\n"
            "Sonraki adım: işi devretmeyin. Scrum Master'ı yorumda anın. "
            "Scrum Master işe tek bir sahip seçer."
            % (saat, ad(adlar, kimden), ad(adlar, kime), len(cift_devirleri), len(cift_devirleri))
        )
    if len(gecmis) >= esik["devir_tavani"]:
        retler.append(
            "K-4: bu iş son %d saatte %d kez el değiştirdi.\n"
            "Neden: devir tavanı %d. İş tavana ulaştı.\n"
            "Sonraki adım: iş sizde kalır. Scrum Master'ı yorumda anın. "
            "Birden çok rol gerekiyorsa Scrum Master işi alt işlere böler."
            % (saat, len(gecmis), esik["devir_tavani"])
        )
    return retler


def is_yorumlari(api, issue_id):
    yorumlar = api.oku("/api/issues/%s/comments" % q(issue_id))
    if isinstance(yorumlar, dict):
        yorumlar = yorumlar.get("items")
    return yorumlar if isinstance(yorumlar, list) else []


def devir_notunu_denetle(yorumlar, kimden, son_devir=None):
    for yorum in yorumlar:
        if not isinstance(yorum, dict) or not kimden or yorum.get("authorAgentId") != kimden:
            continue
        if son_devir is not None:
            yorum_ani = zaman_coz(yorum.get("createdAt"))
            if yorum_ani is None or yorum_ani <= son_devir:
                continue
        metin = yorum.get("body")
        if isinstance(metin, str) and metin.partition("\n")[0].rstrip() == "### Devir notu":
            return []
    return [
        "D-1 uyarısı. İşi bırakan ajanın devir notu eksik.\n"
        "İşi bırakan ajan, yoruma “### Devir notu” başlığıyla başlasın.\n"
        "Notta şu beş bilgi yer alsın.\n"
        "- Biten adımlar\n"
        "- Kalan adımlar\n"
        "- Dal ve commit\n"
        "- Test sonucu\n"
        "- Sıradaki tek adım"
    ]


def yorumu_hazirla(yol):
    try:
        with open(yol, encoding="utf-8") as f:
            metin = f.read()
    except OSError as hata:
        raise DevirHatasi("Yorum dosyası okunamadı: %s (%s)" % (yol, hata))
    metin = metin.rstrip()
    if not metin:
        raise DevirHatasi("Yorum dosyası boş: %s" % yol)
    satirlar = metin.splitlines()
    if satirlar[-1].strip() == ISARET:
        return metin + "\n"
    return metin + "\n\n" + ISARET + "\n"


def devret(args, esik):
    yorum = yorumu_hazirla(args.yorum)
    api = Paperclip()
    is_kaydi = api.oku("/api/issues/%s" % q(args.is_no))
    if not isinstance(is_kaydi, dict) or not is_kaydi.get("id"):
        raise DevirHatasi("İş bulunamadı: %s" % args.is_no)
    kimden = is_kaydi.get("assigneeAgentId")
    if kimden == args.kime:
        raise DevirHatasi("İş zaten bu ajanda: %s" % args.kime)
    adlar = ajan_adlari(api, is_kaydi.get("companyId"))
    baslangic = datetime.now(timezone.utc) - timedelta(hours=esik["pencere_saat"])
    tum_devirler = devirler(is_etkinligi(api, is_kaydi["id"]))
    gecmis = [devir for devir in tum_devirler if devir["an"] >= baslangic]
    son_devir = next(
        (devir["an"] for devir in reversed(tum_devirler) if devir["kime"] == kimden),
        None,
    )
    retler = kurallari_denetle(gecmis, kimden, args.kime, esik, adlar)
    retler.extend(devir_notunu_denetle(is_yorumlari(api, is_kaydi["id"]), kimden, son_devir))
    etiket = is_kaydi.get("identifier") or args.is_no
    if retler:
        print("Devir reddedildi: %s" % etiket)
        for ret in retler:
            print("\n" + ret)
        return CIKIS_RET
    api.istek("PATCH", "/api/issues/%s" % q(is_kaydi["id"]), {
        "assigneeAgentId": args.kime,
        "comment": yorum,
    })
    print("Devir yapıldı: %s, %s -> %s" % (etiket, ad(adlar, kimden), ad(adlar, args.kime)))
    return CIKIS_TAMAM


# --- Ölçüm ----------------------------------------------------------------


def son_satir(metin):
    satirlar = [s.strip() for s in (metin or "").splitlines() if s.strip()]
    return satirlar[-1] if satirlar else ""


def aracli_runlar(api, issue_id):
    runlar = set()
    for yorum in is_yorumlari(api, issue_id):
        if not isinstance(yorum, dict) or son_satir(yorum.get("body")) != ISARET:
            continue
        for alan in ("createdByRunId", "derivedCreatedByRunId"):
            if yorum.get(alan):
                runlar.add(yorum[alan])
    return runlar


def olc(args, esik):
    sirket = args.sirket or os.environ.get("PAPERCLIP_COMPANY_ID")
    if not sirket:
        raise DevirHatasi("Şirket kimliği yok. --sirket verin ya da PAPERCLIP_COMPANY_ID tanımlayın.")
    api = Paperclip()
    adlar = ajan_adlari(api, sirket)
    baslangic = datetime.now(timezone.utc) - timedelta(hours=esik["pencere_saat"])
    isler = api.oku(
        "/api/companies/%s/issues" % q(sirket),
        updatedSince=baslangic.strftime("%Y-%m-%dT%H:%M:%SZ"),
        limit=OLC_LISTE_SINIRI,
    )
    if isinstance(isler, dict):
        isler = isler.get("items") or []
    isler = isler or []
    liste_sinirda = len(isler) >= OLC_LISTE_SINIRI
    ozet = {"pencere_saat": esik["pencere_saat"], "devir_sayisi": 0, "aracli": 0,
            "kullanici_devri": 0, "aracsiz": [], "liste_sinirda": liste_sinirda}
    acik_pr_sayilari = Counter(
        satir.lower() for kayit in isler if kayit.get("status") not in KAPALI_DURUMLAR
        for satir in set((kayit.get("description") or "").splitlines())
        if satir.startswith("pr-isi: ")
    )
    ozet["tekrarlanan_pr_isleri"] = sorted(
        satir[len("pr-isi: "):] for satir, sayi in acik_pr_sayilari.items() if sayi > 1
    )
    for is_kaydi in isler:
        guncel = zaman_coz(is_kaydi.get("updatedAt"))
        if guncel is not None and guncel < baslangic:
            continue
        gecmis = devirler(is_etkinligi(api, is_kaydi["id"]), baslangic)
        ajan_devirleri = [d for d in gecmis if d["aktor_turu"] == "agent"]
        ozet["kullanici_devri"] += len(gecmis) - len(ajan_devirleri)
        if not ajan_devirleri:
            continue
        runlar = aracli_runlar(api, is_kaydi["id"])
        for d in ajan_devirleri:
            ozet["devir_sayisi"] += 1
            if d["run"] and d["run"] in runlar:
                ozet["aracli"] += 1
                continue
            ozet["aracsiz"].append({
                "is": is_kaydi.get("identifier") or is_kaydi["id"],
                "an": d["an"].strftime("%Y-%m-%d %H:%M"),
                "devreden": ad(adlar, d["aktor"]),
                "kimden": ad(adlar, d["kimden"]),
                "kime": ad(adlar, d["kime"]),
            })
    if args.json:
        print(json.dumps(ozet, ensure_ascii=False, indent=2))
        return CIKIS_TAMAM
    print("Son %d saatte ajan devri: %d. Araçlı: %d. Araçsız: %d."
          % (esik["pencere_saat"], ozet["devir_sayisi"], ozet["aracli"], len(ozet["aracsiz"])))
    for pr in ozet["tekrarlanan_pr_isleri"]:
        print(f"Uyarı: {pr} için birden çok açık iş var.")
    if ozet["kullanici_devri"]:
        print("Kullanıcı ya da sistem devri: %d. Bu devirler sayıma girmez." % ozet["kullanici_devri"])
    if liste_sinirda:
        print("Uyarı: iş listesi %d kayıtta kesildi. Sayım eksik olabilir." % OLC_LISTE_SINIRI)
    for d in ozet["aracsiz"]:
        print("araçsız  %s  %s UTC  devreden: %s  (%s -> %s)"
              % (d["is"], d["an"], d["devreden"], d["kimden"], d["kime"]))
    sayac = {}
    for d in ozet["aracsiz"]:
        sayac[d["devreden"]] = sayac.get(d["devreden"], 0) + 1
    if sayac:
        print("\nAraçsız devir yapan ajanlar:")
        for isim, sayi in sorted(sayac.items(), key=lambda x: (-x[1], x[0])):
            print("- %s: %d" % (isim, sayi))
    return CIKIS_TAMAM


def acma_reddi(args, kural, olay, neden, sonraki, mevcut=None):
    mesaj = f"{kural}: {olay}\nNeden: {neden}\nSonraki adım: {sonraki}"
    if args.json:
        print(json.dumps({"sonuc": "ret", "kural": kural, "mevcut_is": mevcut,
                          "mesaj": mesaj}, ensure_ascii=False))
    else:
        print(mesaj, file=sys.stderr)
    return CIKIS_RET


def pr_hazirlik_karari(pr):
    kok = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(kok, "birlestirme"))
    import pr_karar

    depo, numara = pr.split("#")
    try:
        ayarlar = pr_karar.load_settings()
        for deneme in range(2):
            ham = pr_karar.gh("pr", "view", numara, "-R", depo, "--json", pr_karar.PR_FIELDS)
            denetimler = []
            for denetim in ham["statusCheckRollup"] or []:
                if "context" in denetim:
                    durum = denetim["state"]
                    denetim = {
                        "name": denetim["context"],
                        "conclusion": "FAILURE" if durum == "ERROR" else durum,
                        "status": "PENDING" if durum == "EXPECTED" else durum,
                    }
                denetimler.append(denetim)
            pr_durumu = {
                "repo": depo, "number": ham["number"], "head": ham["headRefOid"],
                "base": ham["baseRefName"], "state": ham["state"],
                "is_draft": ham["isDraft"], "mergeable": ham["mergeable"],
                "merge_state": ham["mergeStateStatus"],
                "labels": [etiket["name"] for etiket in ham["labels"]],
                "checks": denetimler,
            }
            if pr_durumu["merge_state"] == "BLOCKED":
                pr_durumu["behind"] = pr_karar.behind_base(
                    depo, pr_durumu["base"], pr_durumu["head"]
                )
            karar = pr_karar.decide(pr_durumu, ayarlar)
            kural = karar["rule"]
            # K-05 can take precedence over K-06 when GitHub has no checks yet.
            belirsiz = "UNKNOWN" in (ham["mergeable"], ham["mergeStateStatus"])
            if kural != "K-06" and not (kural == "K-05" and belirsiz):
                return karar
            if deneme == 0:
                time.sleep(4)
    except (SystemExit, OSError, ValueError, KeyError, TypeError, AttributeError):
        raise DevirHatasi("GitHub PR durumu okunamadı.")
    raise DevirHatasi("GitHub çakışma durumunu henüz belirlemedi.")


def is_listesi(veri):
    if isinstance(veri, dict):
        veri = veri.get("items")
    if not isinstance(veri, list) or any(
        not isinstance(kayit, dict)
        or not isinstance(kayit.get("description") or "", str)
        or not isinstance(kayit.get("status"), str)
        for kayit in veri
    ):
        raise DevirHatasi("Paperclip iş listesi okunamadı.")
    return veri


def is_ac(args):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[1-9][0-9]*", args.pr):
        raise DevirHatasi("PR için sahip/depo#numara biçimini kullanın.")
    args.pr = args.pr.lower()
    sirket = args.sirket or os.environ.get("PAPERCLIP_COMPANY_ID")
    if not sirket:
        raise DevirHatasi("Şirket kimliği yok. --sirket verin.")
    try:
        with open(args.aciklama, encoding="utf-8") as dosya:
            aciklama = dosya.read().rstrip()
    except (OSError, UnicodeError):
        raise DevirHatasi("İş açıklaması okunamadı.")
    if not all(deger.strip() for deger in (args.baslik, args.kime, args.ust, aciklama)):
        raise DevirHatasi("Başlık, sahip, üst iş ve açıklama boş bırakılamaz.")
    if any(satir.startswith(("pr-isi:", "adim:", "devir-araci:", "neden:"))
           for satir in aciklama.splitlines()):
        raise DevirHatasi("İş açıklamasındaki kayıt satırlarını araç ekler.")

    api = Paperclip()
    yol = "/api/companies/%s/issues" % q(sirket)
    pr_satiri = f"pr-isi: {args.pr}"
    adim_satiri = f"adim: {args.adim}"
    eslesen = [kayit for kayit in is_listesi(api.oku(yol, q=args.pr))
               if pr_satiri in (kayit.get("description") or "").lower().splitlines()]
    acik = [kayit for kayit in eslesen if kayit["status"] not in KAPALI_DURUMLAR]
    if acik:
        ayni = next((kayit for kayit in acik if adim_satiri in kayit["description"].splitlines()), None)
        mevcut = (ayni or acik[0]).get("identifier")
        if not mevcut:
            raise DevirHatasi("Paperclip açık işin numarasını vermedi.")
        if ayni:
            return acma_reddi(args, "T-8", f"{args.pr} için {args.adim} adımında açık iş var: {mevcut}.",
                              "Aynı adım için bir iş zaten açık.", f"{mevcut} işinde çalışın.", mevcut)
        return acma_reddi(args, "T-1", f"{args.pr} için açık iş var: {mevcut}.",
                          "Her PR için tek iş kullanılır.", f"Sıradaki adımı {mevcut} işinde sürdürün.", mevcut)
    if eslesen and not args.neden:
        mevcut = eslesen[0].get("identifier")
        if not mevcut:
            raise DevirHatasi("Paperclip önceki işin numarasını vermedi.")
        return acma_reddi(args, "NEDEN", f"{args.pr} için önceki iş: {mevcut}.",
                          "Tekrar işinde neden alanı zorunludur.",
                          "--neden ile şu değerlerden birini yazın: " + ", ".join(NEDENLER) + ".", mevcut)

    if args.adim in {"qa", "secops", "committer"}:
        karar = pr_hazirlik_karari(args.pr)
        nedenler = {
            "K-01": "PR taslak.",
            "K-02": "Dal hedef dalla çakışıyor.",
            "K-03": "CI başarısız: " + ", ".join(karar.get("checks", [])[:CI_AD_SINIRI]),
            "K-04": "Denetim sürüyor.",
            "K-19": "PR kapalı veya birleşmiş.",
            "K-21": "ProPR düzeltme döngüsü sürüyor.",
        }
        if karar["rule"] in nedenler:
            sonraki = karar["action"]
            if karar["rule"] == "K-04":
                sonraki = "Denetim bitince yeniden deneyin."
            if karar["rule"] == "K-21":
                sonraki = "ProPR düzeltmesi bitince yeniden deneyin."
            return acma_reddi(args, "T-6", f"{args.pr} incelemeye hazır değil.",
                              nedenler[karar["rule"]], sonraki)

    ust = api.oku("/api/issues/%s" % q(args.ust))
    if not isinstance(ust, dict) or not ust.get("id") or ust.get("companyId") != sirket:
        raise DevirHatasi("Üst iş bu şirkette bulunamadı.")
    satirlar = [pr_satiri, adim_satiri, ISARET]
    if args.neden:
        satirlar.append(f"neden: {args.neden}")
    kayit = api.istek("POST", yol, {
        "title": args.baslik, "description": aciklama + "\n\n" + "\n".join(satirlar),
        "assigneeAgentId": args.kime, "parentId": ust["id"], "status": "todo",
    })
    if not isinstance(kayit, dict) or not kayit.get("identifier"):
        raise DevirHatasi("Paperclip yeni işin numarasını vermedi. Yeniden denemeden önce iş listesini kontrol edin.")
    numara = kayit["identifier"]
    print(json.dumps({"sonuc": "acildi", "is": numara}) if args.json else f"{numara} işi açıldı.")
    return CIKIS_TAMAM


# --- Giriş ----------------------------------------------------------------


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "ac":
        ayrac = argparse.ArgumentParser(prog="devir.py ac", description="PR işini kurallara göre açar.")
        for alan in ("pr", "kime", "baslik", "aciklama", "ust"):
            ayrac.add_argument("--" + alan, required=True)
        ayrac.add_argument("--adim", required=True, choices=ADIMLAR)
        ayrac.add_argument("--neden", choices=NEDENLER)
        ayrac.add_argument("--sirket", help="Şirket kimliği. Varsayılan PAPERCLIP_COMPANY_ID.")
        ayrac.add_argument("--json", action="store_true", help="Sonucu JSON olarak yaz.")
        try:
            return is_ac(ayrac.parse_args(argv[1:]))
        except DevirHatasi as hata:
            print("Hata: %s" % hata, file=sys.stderr)
            return CIKIS_HATA
    if argv and argv[0] == "olc":
        ayrac = argparse.ArgumentParser(prog="devir.py olc", description="Son devirleri ölçer.")
        ayrac.add_argument("--json", action="store_true", help="Özeti JSON olarak yaz.")
        ayrac.add_argument("--sirket", help="Şirket kimliği. Varsayılan PAPERCLIP_COMPANY_ID.")
        ayrac.add_argument("--esikler", default=VARSAYILAN_ESIKLER)
        args = ayrac.parse_args(argv[1:])
        is_fn = olc
    else:
        ayrac = argparse.ArgumentParser(prog="devir.py", description="İşi kurallara göre devreder.")
        ayrac.add_argument("is_no", metavar="IS", help="İş numarası, örneğin AJA-1234.")
        ayrac.add_argument("--kime", required=True, help="Yeni sahibin ajan kimliği.")
        ayrac.add_argument("--yorum", required=True, help="Devir yorumunun Markdown dosyası.")
        ayrac.add_argument("--esikler", default=VARSAYILAN_ESIKLER)
        args = ayrac.parse_args(argv)
        is_fn = devret
    try:
        return is_fn(args, esikleri_oku(args.esikler))
    except DevirHatasi as hata:
        print("Hata: %s" % hata, file=sys.stderr)
        return CIKIS_HATA


if __name__ == "__main__":
    sys.exit(main())
