#!/usr/bin/env python3
"""Ev ve Belgeler klasörünün köküne yeni öğe açmayı durduran PreToolUse kancası.

Claude Code ve Codex aynı betiği kullanır. Olay JSON olarak standart girdiden gelir.
Kanca yalnız okur. Hiçbir dosya açmaz, silmez ya da taşımaz.

Engel yalnız iki kökte geçerlidir: ev klasörü ve onun Documents klasörü.
Alt klasöre yazma ve var olan dosyayı düzenleme serbesttir.

Kanca girdiyi anlayamazsa aracı durdurmaz. Bozuk bir kanca bütün ajanları durdurmasın.
Python 3.9 ile çalışır. Yalnız standart kitaplığı kullanır.
"""
import argparse
import json
import os
import pwd
import re
import shlex
import sys

PUNCT = "();<>|&\n"
HEREDOC_AD = re.compile(r"-?[ \t]*(['\"]?)\\?([A-Za-z_][A-Za-z0-9_]*)\1")
PATCH_LINE = re.compile(r"^\*\*\* (?:Add File|Move to): (.+?)\s*$", re.M)
UZAK = re.compile(r"^[^/]*:")  # host:/yol biçimi uzak makinedir.
APPLY_PATCH = re.compile(r"(?:^|[\s;&|(\"'])(?:apply_patch|applypatch)(?:$|[\s<;&|)\"'])")
ATAMA = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# Kabuk sözcükleri komut değildir. Arkalarındaki komut denetlenir.
ANAHTAR = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until",
           "!", "{", "}", "time", "esac"}
ONEKLER = {"sudo", "command", "exec", "nohup", "nice", "builtin", "stdbuf"}
# Bu seçenekler bir değer alır. Değer yol sayılmaz.
DEGERLI = {
    "env": {"-u", "-C", "-S"},
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-U", "-r", "-t", "-D", "-R", "-T",
             "--user", "--group", "--host", "--prompt", "--close-from",
             "--other-user", "--role", "--type", "--chdir", "--chroot",
             "--command-timeout"},
    "nice": {"-n", "--adjustment"},
    "stdbuf": {"-i", "-o", "-e"},
    "rsync": {"-e", "--rsh"},
    "xargs": {"-I", "-n", "-L", "-P", "-s", "-E", "-d", "-a"},
    "mkdir": {"-m"},
    "touch": {"-t", "-d", "-r", "-A"},
}
KABUKLAR = {"bash", "sh", "zsh", "dash", "ksh"}
EN_DERIN = 3


def ev_klasoru(test=False):
    """Gerçek ev klasörünü verir. Sahte ev yalnız --test kipinde okunur."""
    deger = os.environ.get("KLASOR_KANCASI_EV") if test else None
    if deger:
        return os.path.realpath(deger)
    return os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)


class Denetim:
    def __init__(self, ev):
        self.ev = ev
        self.kokler = [ev, os.path.join(ev, "Documents")]

    def yol(self, ham, cwd):
        """Kabuktaki ~ ve $HOME açılır. Göreli yol cwd'ye bağlanır."""
        if ham == "~" or ham.startswith("~/"):
            ham = self.ev + ham[1:]
        for ad in ("${HOME}", "$HOME"):
            if ham == ad or ham.startswith(ad + "/"):
                ham = self.ev + ham[len(ad):]
        if "$" in ham or "`" in ham or not ham:
            return None
        if not os.path.isabs(ham):
            ham = os.path.join(cwd, ham)
        return os.path.normpath(ham)

    def yeni_kok_ogesi(self, hedef):
        """Hedef bir kökte yeni öğe açıyorsa o öğenin yolunu verir.

        macOS diski büyük ve küçük harfi aynı sayar. Kök bu yüzden harf
        büyüklüğüne bakılmadan karşılaştırılır.
        """
        if hedef is None:
            return None
        ust = os.path.realpath(os.path.dirname(hedef))
        tam = os.path.join(ust, os.path.basename(hedef))
        for kok in self.kokler:
            onek = kok + os.sep
            if tam[:len(onek)].lower() != onek.lower():
                continue
            ilk = tam[len(onek):].split(os.sep, 1)[0]
            if not ilk:
                continue
            oge = os.path.join(kok, ilk)
            if not os.path.lexists(oge):
                return oge
        return None


def heredoc_govdesini_at(metin):
    """Heredoc gövdesi komut değildir. Gövdedeki > işareti yanlış alarm verir.

    Tırnak içindeki << ve <<< işareti heredoc başlatmaz.
    """
    cikti, bekle, tirnak = [], [], None
    for satir in metin.split("\n"):
        if bekle and tirnak is None:
            if satir.strip() == bekle[0]:
                bekle.pop(0)
            continue
        cikti.append(satir)
        i = 0
        while i < len(satir):
            c = satir[i]
            if tirnak == "'":
                if c == "'":
                    tirnak = None
            elif c == "\\":
                i += 1
            elif tirnak == '"':
                if c == '"':
                    tirnak = None
            elif c in "'\"":
                tirnak = c
            elif c == "#" and (i == 0 or satir[i - 1] in " \t;&|("):
                break
            elif satir.startswith("<<<", i):
                i += 2
            elif satir.startswith("<<", i):
                m = HEREDOC_AD.match(satir, i + 2)
                if m:
                    bekle.append(m.group(2))
                    i = m.end() - 1
                else:
                    i += 1
            i += 1
    return "\n".join(cikti)


class Parca(str):
    """Kabuk sözcüğü. isaret alanı tırnaksız işlem işaretini gösterir.

    Tırnak içindeki ">" bir sözcüktür. Tırnaksız ">" bir yönlendirmedir.
    altlar alanı sözcükteki komut yerine koymaların metnidir.
    """
    isaret = False
    altlar = ()


def _parca(metin, isaret, altlar=()):
    p = Parca(metin)
    p.isaret = isaret
    p.altlar = tuple(altlar)
    return p


def yerine_koyma(komut, i):
    """i konumundaki $(, <(, >( ya da ` ile başlayan yerine koymayı okur.

    İçteki komutu ve bitiş konumunu verir. $(( aritmetiktir, None verir.
    Kapanış yoksa metnin sonu alınır. Kanca kuşkuda durdurmayı seçer.
    Örnek: "$(touch ~/a)", "`touch ~/a`" ve "<(touch ~/a)" (SecOps B-5).
    """
    n = len(komut)
    if komut[i:i + 2] in ("$(", "<(", ">("):
        if komut.startswith("$((", i):
            return None
        j, derinlik = i + 2, 0
        while j < n:
            c = komut[j]
            if c == "\\":
                j += 2
                continue
            if c == "'":
                k = komut.find("'", j + 1)
                j = n if k < 0 else k + 1
                continue
            if c == '"':
                j += 1
                while j < n and komut[j] != '"':
                    j += 2 if komut[j] == "\\" else 1
                j += 1
                continue
            if c == "`":
                ic = yerine_koyma(komut, j)
                j = ic[1] if ic else j + 1
                continue
            if c == "(":
                derinlik += 1
            elif c == ")":
                if not derinlik:
                    return komut[i + 2:j], j + 1
                derinlik -= 1
            j += 1
        return komut[i + 2:], n
    if komut.startswith("`", i):
        ic, j = [], i + 1
        while j < n and komut[j] != "`":
            # Ters tırnak içinde ters bölü, kendinden önce \\, ` ve $ işaretini kaçırır.
            if komut[j] == "\\" and j + 1 < n and komut[j + 1] in "\\`$":
                j += 1
            ic.append(komut[j])
            j += 1
        return "".join(ic), min(j + 1, n)
    return None


def parcala(komut):
    """Komutu sözcüklere ve işaretlere ayırır.

    Tırnak, ters bölü ve # yorumu kabuktaki gibi okunur. [[ ]] ve (( ))
    içindeki < ve > karşılaştırmadır, yönlendirme değildir.

    [[ yalnız komutun başında koşul açar. Koşul her komut ayırıcıda kapanır.
    (( yalnız gerçek bir )) ile kapanırsa aritmetik sayılır (SecOps B-1).
    """
    cikti = []
    kelime, var, tirnakli = [], False, False
    altlar = []  # Bu sözcükteki komut yerine koymalar.
    kosul = 0  # [[ ]] içindeyiz.
    aritmetik_son = 0  # Bu konuma kadar (( )) içindeyiz.
    bas = True  # Sıradaki sözcük komutun ilk sözcüğüdür.

    def bitir_kelime():
        nonlocal kelime, var, tirnakli, kosul, bas, altlar
        if var:
            metin = "".join(kelime)
            if not tirnakli and metin == "[[" and bas:
                kosul += 1
            elif not tirnakli and metin == "]]" and kosul:
                kosul -= 1
            bas = bas and not tirnakli and metin in ANAHTAR
            cikti.append(_parca(metin, False, altlar))
        kelime, var, tirnakli, altlar = [], False, False, []

    def koyma_ekle(j):
        """j konumunda yerine koyma varsa sözcüğe ekler. Sonraki konumu verir."""
        nonlocal var
        sonuc = yerine_koyma(komut, j)
        if sonuc is None:
            return None
        ic, son = sonuc
        altlar.append(ic)
        kelime.append(komut[j:son])
        var = True
        return son

    i, n = 0, len(komut)
    while i < n:
        c = komut[i]
        if c == "'":
            j = komut.find("'", i + 1)
            j = n if j < 0 else j
            kelime.append(komut[i + 1:j])
            var = tirnakli = True
            i = j + 1
        elif c == '"':
            i += 1
            while i < n and komut[i] != '"':
                if komut[i] in "$`":
                    son = koyma_ekle(i)
                    if son is not None:
                        i = son
                        continue
                if komut[i] == "\\" and i + 1 < n and komut[i + 1] in '"\\$`\n':
                    i += 1
                kelime.append(komut[i])
                i += 1
            var = tirnakli = True
            i += 1
        elif (c in "$`" or (c in "<>" and not kosul and i >= aritmetik_son)) \
                and yerine_koyma(komut, i) is not None:
            # <( ve >( süreç yerine koymadır, yönlendirme değildir.
            i = koyma_ekle(i)
        elif c == "\\":
            if i + 1 < n and komut[i + 1] != "\n":
                kelime.append(komut[i + 1])
                var = tirnakli = True
            i += 2
        elif c in " \t\r":
            bitir_kelime()
            i += 1
        elif c == "#" and not var:
            while i < n and komut[i] != "\n":
                i += 1
        elif (kosul or i < aritmetik_son) and c in "<>":
            kelime.append(c)
            var = True
            i += 1
        elif c in PUNCT:
            # Yönlendirmeden hemen önceki sayı dosya numarasıdır. Örnek: 2>.
            if c in "<>" and var and not tirnakli and "".join(kelime).isdigit():
                kelime, var = [], False
            onceki_dolar = var and not tirnakli and "".join(kelime).endswith("$")
            bitir_kelime()
            j = i
            while j < n and komut[j] in PUNCT:
                j += 1
            isaret = komut[i:j]
            k = isaret.find("((")
            on = isaret[:k] if k > 0 else ""
            if k >= 0 and i + k >= aritmetik_son and (
                    (k == 0 and (bas or onceki_dolar))
                    or (on and not any(a in on for a in "<>()"))):
                # Örnek: "true;((3>2))" işaretinde (( ayırıcıdan sonra gelir.
                aritmetik_son = aritmetik_sonu(komut, i + k + 2)
            if any(a in isaret for a in (";", "|", "&", "\n")):
                kosul = 0
            bas = not any(a in isaret for a in "<>")
            cikti.append(_parca(isaret, True))
            i = j
        else:
            kelime.append(c)
            var = True
            i += 1
    bitir_kelime()
    return cikti


def aritmetik_sonu(komut, i):
    """(( sonrasındaki eş )) işaretinin bittiği konumu verir. Eş yoksa 0 verir.

    Örnek: "((3>2))" aritmetiktir. "((echo hi) )" iç içe alt kabuktur.
    Tırnak ve ters bölü kabuktaki gibi atlanır.
    """
    n, derinlik = len(komut), 0
    while i < n:
        c = komut[i]
        if c == "\\":
            i += 2
            continue
        if c == "'":
            j = komut.find("'", i + 1)
            if j < 0:
                return 0
            i = j + 1
            continue
        if c == '"':
            i += 1
            while i < n and komut[i] != '"':
                i += 2 if komut[i] == "\\" else 1
            if i >= n:
                return 0
            i += 1
            continue
        if c == "(":
            derinlik += 1
        elif c == ")":
            if derinlik:
                derinlik -= 1
            elif komut.startswith("))", i):
                return i + 2
            else:
                return 0
        i += 1
    return 0


def isaret_mi(tok):
    return getattr(tok, "isaret", False)


def secenekleri_at(ad, sozcukler):
    """Seçenekleri ve seçeneğin aldığı değeri atar. Kalanlar yoldur."""
    degerli = DEGERLI.get(ad, set())
    kalan, atla = [], False
    for s in sozcukler:
        if atla:
            atla = False
            continue
        if s.startswith("-") and s != "-":
            atla = s in degerli
            continue
        kalan.append(s)
    return kalan


class KabukOkuyucu:
    """Komutları sırayla okur. Her komutun yazma hedefi o anki klasöre bağlanır."""

    def __init__(self, cwd, denetim, derinlik):
        self.cwd = cwd
        self.denetim = denetim
        self.derinlik = derinlik
        self.dizinler = []
        self.altkabuk = []
        self.hedefler = []
        self.onceki = None
        self.koymalar = []  # Komuttan önce çalışan yerine koymalar.

    def oku(self, komut):
        tokenler = parcala(heredoc_govdesini_at(komut))
        sozcukler, yonler = [], []
        i = 0
        while i < len(tokenler):
            tok = tokenler[i]
            if not isaret_mi(tok):
                self.koymalar.extend(tok.altlar)
                sozcukler.append(tok)
                i += 1
                continue
            # Birleşik işaretler ayrılır. Örnek: ");" ya da ")>".
            while tok and tok[0] in "()" or (tok and tok[0] in ";&|\n" and ">" not in tok and "<" not in tok):
                if tok[0] == "(":
                    self.bitir(sozcukler, yonler, "(")
                    self.altkabuk.append((self.cwd, list(self.dizinler)))
                    tok = tok[1:]
                elif tok[0] == ")":
                    self.bitir(sozcukler, yonler, ")")
                    if self.altkabuk:
                        self.cwd, self.dizinler = self.altkabuk.pop()
                    tok = tok[1:]
                else:
                    ayirici = tok.split("(")[0].split(")")[0]
                    self.bitir(sozcukler, yonler, ayirici)
                    tok = tok[len(ayirici):]
                sozcukler, yonler = [], []
            if not tok:
                i += 1
                continue
            hedef = tokenler[i + 1] if i + 1 < len(tokenler) else ""
            self.koymalar.extend(getattr(hedef, "altlar", ()))
            i += 2
            if ">" in tok:
                if tok.endswith("&") and (hedef.isdigit() or hedef == "-"):
                    continue
                yonler.append(hedef)
        self.bitir(sozcukler, yonler, "")
        return self.hedefler

    def bitir(self, sozcukler, yonler, ayirici):
        # Yerine koyma komuttan önce, o anki klasörde ayrı bir alt kabukta çalışır.
        koymalar, self.koymalar = self.koymalar, []
        for ic in koymalar:
            if self.derinlik < EN_DERIN:
                alt = KabukOkuyucu(self.cwd, self.denetim, self.derinlik + 1)
                self.hedefler.extend(alt.oku(ic))
        # Yönlendirme komut çalışmadan önce, o anki klasörde açılır.
        for hedef in yonler:
            self.hedefler.append(self.denetim.yol(hedef, self.cwd))
        onceki, self.onceki = self.onceki, None
        parca = list(sozcukler)
        del sozcukler[:]
        del yonler[:]
        xargs = False
        while parca:
            ilk = parca[0]
            ad = os.path.basename(ilk)
            if ATAMA.match(ilk) or ilk in ANAHTAR:
                parca = parca[1:]
                while ilk == "time" and parca and parca[0].startswith("-"):
                    parca = parca[1:]
            elif ad in ONEKLER or ad in ("env", "xargs"):
                parca = self.onekten_sonra(ad, parca[1:])
                xargs = xargs or ad == "xargs"
            else:
                break
        if ayirici in ("|", "|&"):
            self.onceki = parca
        if not parca:
            return
        ad = os.path.basename(parca[0])
        if xargs and onceki and os.path.basename(onceki[0]) in ("echo", "printf"):
            parca = parca + secenekleri_at("echo", onceki[1:])
        argumanlar = secenekleri_at(ad, parca[1:])
        if ad == "cd":
            if "-" not in argumanlar:
                yeni = self.denetim.yol(argumanlar[0] if argumanlar else "~", self.cwd)
                if yeni:
                    self.cwd = yeni
        elif ad == "pushd" and argumanlar:
            yeni = self.denetim.yol(argumanlar[0], self.cwd)
            if yeni:
                self.dizinler.append(self.cwd)
                self.cwd = yeni
        elif ad == "popd":
            if self.dizinler:
                self.cwd = self.dizinler.pop()
        elif ad in ("mkdir", "touch", "tee"):
            self.hedefler.extend(self.denetim.yol(a, self.cwd) for a in argumanlar)
        elif ad == "git":
            self.hedefler.extend(git_hedefleri(parca[1:], self.cwd, self.denetim))
        elif ad == "unzip":
            klasor = unzip_klasoru(parca[1:])
            if klasor:
                self.hedefler.append(self.denetim.yol(klasor, self.cwd))
        elif ad in ("cp", "mv", "ln", "install", "rsync", "scp") and len(argumanlar) >= 2:
            if ad in ("rsync", "scp") and UZAK.match(argumanlar[-1]):
                return  # Hedef başka bir makinededir.
            hedef = self.denetim.yol(argumanlar[-1], self.cwd)
            if hedef and os.path.isdir(hedef):
                for kaynak in argumanlar[:-1]:
                    self.hedefler.append(
                        os.path.join(hedef, os.path.basename(kaynak.rstrip("/"))))
            else:
                self.hedefler.append(hedef)
        elif ad in KABUKLAR and self.derinlik < EN_DERIN:
            betik = kabuk_betigi(parca[1:])
            if betik is not None:
                ic = KabukOkuyucu(self.cwd, self.denetim, self.derinlik + 1)
                self.hedefler.extend(ic.oku(betik))

    @staticmethod
    def onekten_sonra(ad, parca):
        """Önek komutun seçeneklerini ve atamalarını atar. Kalan, çalışacak komuttur.

        Örnek: "sudo -u root touch a" komutunda root değerdir, komut touch'tır.
        """
        degerli = DEGERLI.get(ad, set())
        while parca:
            s = parca[0]
            if s.startswith("-") and s != "-":
                parca = parca[2:] if s in degerli else parca[1:]
            elif ad in ("env", "sudo") and ATAMA.match(s):
                parca = parca[1:]
            else:
                break
        return parca


GIT_DEGERLI = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}
GIT_ALT_DEGERLI = {
    "init": {"--template", "--separate-git-dir", "-b", "--initial-branch",
             "--object-format", "--ref-format"},
    "clone": {"-o", "--origin", "-b", "--branch", "-u", "--upload-pack",
              "--template", "-c", "--config", "--depth", "--shallow-since",
              "--shallow-exclude", "--reference", "--reference-if-able",
              "--separate-git-dir", "-j", "--jobs", "--filter",
              "--server-option", "--bundle-uri", "--ref-format"},
}


def git_hedefleri(argumanlar, cwd, denetim):
    """git init ve git clone komutunun açacağı klasörü verir."""
    i = 0
    while i < len(argumanlar) and argumanlar[i].startswith("-"):
        if argumanlar[i] == "-C" and i + 1 < len(argumanlar):
            cwd = denetim.yol(argumanlar[i + 1], cwd)
            if cwd is None:
                return []
        i += 2 if argumanlar[i] in GIT_DEGERLI else 1
    if i >= len(argumanlar) or argumanlar[i] not in GIT_ALT_DEGERLI:
        return []
    alt = argumanlar[i]
    degerli = GIT_ALT_DEGERLI[alt]
    konum, bare, atla = [], False, False
    for a in argumanlar[i + 1:]:
        if atla:
            atla = False
        elif a == "--":
            continue
        elif a.startswith("-") and a != "-":
            atla = a in degerli
            bare = bare or a in ("--bare", "--mirror")
        else:
            konum.append(a)
    if alt == "init":
        if konum:
            return [denetim.yol(konum[0], cwd)]
        return [os.path.join(cwd, "HEAD" if bare else ".git")]
    if len(konum) >= 2:
        return [denetim.yol(konum[1], cwd)]
    if konum:
        ad = re.split(r"[/:]", konum[0].rstrip("/"))[-1]
        if ad.endswith(".git"):
            ad = ad[:-4]
        if ad:
            return [os.path.join(cwd, ad + (".git" if bare else ""))]
    return []


def unzip_klasoru(argumanlar):
    """unzip -d seçeneğinin klasörünü verir. Seçenek yoksa None verir."""
    for i, a in enumerate(argumanlar):
        if a == "-d":
            return argumanlar[i + 1] if i + 1 < len(argumanlar) else None
        if a.startswith("-d") and len(a) > 2:
            return a[2:]
    return None


def kabuk_betigi(argumanlar):
    """bash -c 'betik' biçiminde betiği verir. Biçim başkaysa None verir."""
    for i, a in enumerate(argumanlar):
        if not a.startswith("-"):
            return None
        if "c" in a[1:] and not a.startswith("--"):
            return argumanlar[i + 1] if i + 1 < len(argumanlar) else None
    return None


def bash_hedefleri(komut, cwd, denetim):
    """Komutun yazacağı yolları verir: yönlendirme, mkdir, touch, tee, cp, mv, ln."""
    return KabukOkuyucu(cwd, denetim, 0).oku(komut)


def metinler(deger):
    if isinstance(deger, str):
        yield deger
    elif isinstance(deger, dict):
        for v in deger.values():
            yield from metinler(v)
    elif isinstance(deger, list):
        for v in deger:
            yield from metinler(v)


def komut_metni(girdi):
    komut = None
    if isinstance(girdi, dict):
        komut = girdi.get("command")
        if komut is None:
            komut = girdi.get("cmd")
    if isinstance(komut, list):
        if len(komut) >= 3 and komut[-2] in ("-c", "-lc"):
            return komut[-1]
        return shlex.join(str(k) for k in komut)
    return komut if isinstance(komut, str) else ""


def hedefleri_bul(olay, denetim):
    arac = olay.get("tool_name") or ""
    girdi = olay.get("tool_input") or {}
    cwd = olay.get("cwd") or os.getcwd()
    if arac in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        yol = girdi.get("file_path") or girdi.get("notebook_path") or ""
        return [denetim.yol(yol, cwd)]
    if arac in ("Bash", "shell", "local_shell", "exec_command"):
        # Codex exec_command komutu cmd alanında, klasörü workdir alanında verir.
        workdir = girdi.get("workdir")
        if isinstance(workdir, str) and workdir:
            cwd = denetim.yol(workdir, cwd) or cwd
        komut = komut_metni(girdi)
        hedefler = bash_hedefleri(komut, cwd, denetim)
        # Codex apply_patch komutunu kabuktan da çağırır. Yama heredoc ya da argümandır.
        # Heredoc gövdesindeki apply_patch sözcüğü komut değildir (AJA-5547).
        if APPLY_PATCH.search(heredoc_govdesini_at(komut)):
            for metin in metinler(girdi):
                hedefler.extend(denetim.yol(m, cwd) for m in PATCH_LINE.findall(metin))
        return hedefler
    if arac == "apply_patch":
        hedefler = []
        for metin in metinler(girdi):
            hedefler.extend(denetim.yol(m, cwd) for m in PATCH_LINE.findall(metin))
        return hedefler
    return []


def neden_yaz(ev, oge):
    dogru = os.path.join(ev, "Developer", "ajan-calisma", "<iş-numarası>")
    return (
        "Bu işlem durduruldu. "
        "Ajanlar ev klasörünün ve Belgeler klasörünün köküne yeni öğe açamaz. "
        "Açılmak istenen öğe şudur: %s. "
        "Dosyayı işin kendi klasörüne yazın: %s. "
        "Klasör adına kendi iş numaranızı yazın. "
        "Var olan dosyayı düzenlemek serbesttir."
        % (oge, dogru)
    )


def main(argv=None):
    test = False
    try:
        # Yanlış argüman da ajanı durdurmaz. argparse hata verince SystemExit atar.
        parser = argparse.ArgumentParser(add_help=False)
        parser.add_argument("--ajan", default="claude")
        parser.add_argument("--test", action="store_true")
        test = parser.parse_known_args(argv)[0].test
    except (Exception, SystemExit):  # noqa: BLE001
        pass
    try:
        olay = json.loads(sys.stdin.read() or "{}")
        if not isinstance(olay, dict):
            return 0
        denetim = Denetim(ev_klasoru(test))
        for hedef in hedefleri_bul(olay, denetim):
            oge = denetim.yeni_kok_ogesi(hedef)
            if oge:
                cikti = {"hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": neden_yaz(denetim.ev, oge),
                }}
                sys.stdout.write(json.dumps(cikti, ensure_ascii=False) + "\n")
                return 0
    except Exception:  # noqa: BLE001 - bozuk girdi ajanı durdurmasın
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
