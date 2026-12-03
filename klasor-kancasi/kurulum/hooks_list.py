#!/usr/bin/env python3
"""Codex'in hooks/list yanıtını verir. Codex hesabının klasörü argümandır.

Betik codex app-server sürecini açar, kanca listesini ister ve süreci kapatır.
Hesabın giriş bilgisini Codex kendisi okur. Betik gizli bilgi yazmaz.
Kullanım: hooks_list.py <CODEX_HOME>
"""
import json
import os
import select
import subprocess
import sys
import tempfile
import time

CODEX = "/Users/w6x/.local/bin/codex"


def codex_yolu(test=False):
    """Codex programının yolunu verir. Ortam değişkeni yalnız test kipinde okunur.

    Gerçek ortamda değişken yok sayılır. Böylece ortam başka bir program seçemez (SecOps B-4).
    """
    deger = os.environ.get("KLASOR_KANCASI_CODEX") if test else None
    return deger or CODEX


def hooks_list(home, bekleme=30, test=False):
    env = dict(os.environ, CODEX_HOME=home)
    for ad in ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN"):
        env.pop(ad, None)
    calisma = tempfile.mkdtemp(prefix="klasor-kancasi-hooks-")
    p = subprocess.Popen([codex_yolu(test), "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, env=env, text=True, cwd=calisma)

    def gonder(nesne):
        p.stdin.write(json.dumps(nesne) + "\n")
        p.stdin.flush()

    def bekle(kimlik):
        son = time.time() + bekleme
        while time.time() < son:
            hazir, _, _ = select.select([p.stdout], [], [], 1)
            if hazir:
                satir = p.stdout.readline()
                if not satir:
                    break
                mesaj = json.loads(satir)
                if mesaj.get("id") == kimlik:
                    return mesaj
        raise TimeoutError("Codex %s yanıtı gelmedi" % kimlik)

    try:
        gonder({"id": 1, "method": "initialize",
                "params": {"clientInfo": {"name": "klasor-kancasi", "version": "1"}}})
        bekle(1)
        gonder({"method": "initialized"})
        gonder({"id": 2, "method": "hooks/list", "params": {}})
        return bekle(2)
    finally:
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
        os.rmdir(calisma)


if __name__ == "__main__":
    print(json.dumps(hooks_list(sys.argv[1]), ensure_ascii=False))
