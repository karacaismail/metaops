#!/usr/bin/env python3
"""Fake Codex for the quota-switch tests (AJA-6547). It never calls a provider.

Behaviour comes from the environment:
  SAHTE_DURUM            folder; the quota is full while the file "kota-dolu" exists there
  SAHTE_KAYIT            file; every call is appended as one JSON line
  SAHTE_YORUM=1          write one task comment before the quota error
  SAHTE_COMMIT=1         make one commit in SAHTE_DEPO before the quota error
  SAHTE_TEKRAR_ANAHTARI  the repeat key of that side effect
  SAHTE_SIFIRLAMA_SANIYE seconds until the reported quota reset (default 1800)
"""
import datetime
import json
import os
import subprocess
import sys
import urllib.request

GIZLI = ("KEY", "TOKEN", "SECRET", "PASSWORD")
KAYITLI = ("PAPERCLIP_TASK", "PAPERCLIP_RUN", "PAPERCLIP_AGENT_ID", "CODEX_", "SAHTE_")


def yaz(olay):
    sys.stdout.write(json.dumps(olay) + "\n")
    sys.stdout.flush()


def kaydet(olay="cagri", **ek):
    yol = os.environ.get("SAHTE_KAYIT")
    if not yol:
        return
    ortam = {k: ("***" if any(g in k for g in GIZLI) else v)
             for k, v in os.environ.items() if k.startswith(KAYITLI)}
    satir = dict({"program": "sahte_codex", "olay": olay, "argv": sys.argv[1:], "env": ortam}, **ek)
    with open(yol, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(satir) + "\n")


def yorum_yaz(anahtar):
    api, jeton, gorev = (os.environ.get(k) for k in ("PAPERCLIP_API_URL", "PAPERCLIP_API_KEY", "PAPERCLIP_TASK_ID"))
    if not (api and jeton and gorev):
        return
    govde = {"body": "sahte-yan-etki-yorumu [tekrar-anahtari: %s]" % anahtar, "idempotencyKey": anahtar}
    istek = urllib.request.Request("%s/api/issues/%s/comments" % (api.rstrip("/"), gorev),
                                   data=json.dumps(govde).encode(), method="POST",
                                   headers={"Authorization": "Bearer " + jeton, "Content-Type": "application/json",
                                            "Idempotency-Key": anahtar,
                                            "X-Paperclip-Run-Id": os.environ.get("PAPERCLIP_RUN_ID", "")})
    try:
        with urllib.request.urlopen(istek, timeout=10) as yanit:
            kaydet("yorum", durum=yanit.status)
    except Exception as hata:  # the fake reports the failure and goes on to the quota error
        kaydet("yorum", durum=str(hata))
        yaz({"type": "item.completed", "item": {"type": "error", "message": "yorum yazilamadi: %s" % hata}})


def commit_at(anahtar):
    depo = os.environ.get("SAHTE_DEPO")
    if not depo:
        return
    konu = "sahte-commit [tekrar-anahtari: %s]" % anahtar
    git = ["git", "-C", depo]
    var = subprocess.run(git + ["log", "--format=%s"], capture_output=True, text=True).stdout.splitlines()
    if konu in var:  # plan section 5, rule 7: look at the branch before repeating a commit
        kaydet("commit", durum="dalda var, yeniden atilmadi")
        return
    with open(os.path.join(depo, "sahte.txt"), "a", encoding="utf-8") as fh:
        fh.write(anahtar + "\n")
    subprocess.run(git + ["add", "sahte.txt"], check=True, capture_output=True)
    sonuc = subprocess.run(git + ["commit", "-q", "-m", konu], capture_output=True, text=True)
    kaydet("commit", durum=sonuc.returncode)
    if sonuc.returncode != 0:
        yaz({"type": "item.completed", "item": {"type": "error", "message": "commit atilamadi: " + sonuc.stderr[-300:]}})


def main():
    kaydet()
    if "--version" in sys.argv:
        print("codex-cli 0.200.0")
        return 0
    if not sys.stdin.isatty():
        sys.stdin.read()
    yaz({"type": "thread.started", "thread_id": "sahte-codex-oturum-1"})
    yaz({"type": "turn.started"})
    durum = os.environ.get("SAHTE_DURUM")
    dolu = bool(durum) and os.path.exists(os.path.join(durum, "kota-dolu"))
    if not dolu:
        yaz({"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": "hello"}})
        yaz({"type": "turn.completed", "usage": {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1}})
        return 0
    anahtar = os.environ.get("SAHTE_TEKRAR_ANAHTARI", "sahte:1")
    if os.environ.get("SAHTE_YORUM") == "1":
        yorum_yaz(anahtar)
    if os.environ.get("SAHTE_COMMIT") == "1":
        commit_at(anahtar)
    bekleme = int(os.environ.get("SAHTE_SIFIRLAMA_SANIYE", "1800"))
    saat = (datetime.datetime.now() + datetime.timedelta(seconds=bekleme)).strftime("%I:%M %p")
    ileti = "You've hit your usage limit for GPT-6. Switch to another model now, or try again at %s." % saat
    yaz({"type": "error", "message": ileti})
    yaz({"type": "turn.failed", "error": {"message": ileti}})
    print(ileti, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
