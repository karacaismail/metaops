#!/usr/bin/env python3
"""Add two rule sections to every Paperclip agent file (AJA-6888).

Sections: "## Kesin kural: iş sırası" (AJA-6860) and
"## Kesin kural: talepler SAFe takımı üzerinden akar" (AJA-6845).
The text comes only from the two files in kurallar/ next to this script.
Targets come only from the Paperclip agent list API. Dry run is the default;
pass --yaz to write. A section whose heading is already in the file is not
added again. New sections go to the end of the file, in the order above.

Path checks, backup and the safe atomic write are reused unchanged from
bekleme_kurali_ekle.py (SecOps conditions of AJA-3474, AJA-3710).
Only the standard library is used.

Run: python3 -I paperclip/kesin_kurallar_ekle.py [--fark] [--yaz]
"""
import argparse
import datetime
import difflib
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = [
    (os.path.join(HERE, "kurallar", "is-sirasi-kurali.md"), "## Kesin kural: iş sırası"),
    (os.path.join(HERE, "kurallar", "talep-yolu-kurali.md"),
     "## Kesin kural: talepler SAFe takımı üzerinden akar"),
]


def _load_shared():
    # -I does not put this folder on sys.path, so load the sibling file by its path.
    path = os.path.join(HERE, "bekleme_kurali_ekle.py")
    spec = importlib.util.spec_from_file_location("bekleme_kurali_ekle", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_shared = _load_shared()
Stop = _shared.Stop
read_agents = _shared.read_agents
resolve_targets = _shared.resolve_targets
sections = _shared.sections
check_backup_dir = _shared.check_backup_dir
write_file = _shared.write_file


def read_rules():
    rules = []
    for path, heading in RULES:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().rstrip("\n").split("\n")
        if lines[0] != heading:
            raise Stop(f"Kural dosyası beklenen başlıkla başlamıyor: {path}")
        if sum(1 for line in lines if line.startswith("## ")) != 1:
            raise Stop(f"Kural dosyasında tek bir ## başlığı olmalı: {path}")
        if any(line.startswith("```") or line.startswith("~~~") for line in lines):
            raise Stop(f"Kural dosyasında kod bloğu olmamalı: {path}")
        rules.append(lines)
    return rules


def transform(text, rules):
    """Return (status, new_text, added_headings).

    Status is zaten-var when every heading is already a section, else eklenecek.
    Lines are compared without their line end, so LF and CRLF files match alike.
    Inserted lines use CRLF when the file already has CRLF, otherwise LF.
    Trailing blank lines of the file stay after the new sections.
    """
    raw = text.split("\n")
    lines = [part[:-1] if part.endswith("\r") else part for part in raw]
    cr = "\r" if "\r\n" in text else ""
    found = sections(lines)
    missing = [rule for rule in rules if rule[0] not in found]
    if not missing:
        return "zaten-var", text, []
    k = len(lines)
    while k > 0 and lines[k - 1] == "":
        k -= 1
    block = []
    for rule in missing:
        block += [cr] + [line + cr for line in rule]
    if k == len(lines):
        # File has no trailing newline: keep the block separated and end with one.
        new = raw[:k - 1] + [raw[k - 1] + cr] + block + [""]
    else:
        new = raw[:k] + block + raw[k:]
    return "eklenecek", "\n".join(new), [rule[0] for rule in missing]


def main(argv=None):
    home = os.path.expanduser("~")
    parser = argparse.ArgumentParser(description="İki kesin kural bölümünü ajan dosyalarına ekler.")
    parser.add_argument("--url", default=os.environ.get("PAPERCLIP_API_URL", "http://127.0.0.1:3100"))
    parser.add_argument("--sirket", default=os.environ.get("PAPERCLIP_COMPANY_ID"))
    parser.add_argument("--ajan-koku", help="Ajan klasörlerinin kökü. Hedefler yine API listesinden gelir.")
    parser.add_argument("--yedek-klasoru", help="Yedeklerin yazılacağı klasör. Git deposunun dışında olmalı.")
    parser.add_argument("--fark", action="store_true", help="Her dosyanın farkını göster.")
    parser.add_argument("--yaz", action="store_true", help="Dosyaları gerçekten değiştir.")
    args = parser.parse_args(argv)
    if not args.sirket:
        parser.error("--sirket ya da PAPERCLIP_COMPANY_ID gerekli.")
    instance = os.path.join(home, ".paperclip", "instances", "default")
    root = args.ajan_koku or os.path.join(instance, "companies", args.sirket, "agents")
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_dir = args.yedek_klasoru or os.path.join(instance, "yedekler", "kesin-kurallar", stamp)

    try:
        rules = read_rules()
        agents = read_agents(args.url, args.sirket, os.environ.get("PAPERCLIP_API_KEY"))
        targets = resolve_targets(agents, root, args.sirket)
        real_root = os.path.realpath(root)
        if args.yaz:
            check_backup_dir(backup_dir)
        plans = []
        for agent, path in targets:
            with open(path, encoding="utf-8", newline="") as fh:
                text = fh.read()
            status, new_text, added = transform(text, rules)
            plans.append((agent, path, status, text, new_text, added))
    except Stop as exc:
        print(f"DURDU: {exc}", file=sys.stderr)
        print("Hiçbir dosya değişmedi.", file=sys.stderr)
        return 1

    print("YAZMA KİPİ" if args.yaz else "DENEME KİPİ: hiçbir dosya değişmez. Yazmak için --yaz verin.")
    print(f"Hedef sayısı: {len(plans)}")
    counts = {}
    for agent, path, status, text, new_text, added in plans:
        shown = status
        if status == "eklenecek" and args.yaz:
            try:
                write_file(path, agent["id"], new_text, backup_dir, real_root)
            except Stop as exc:
                print(f"DURDU: {exc}", file=sys.stderr)
                print(f"Bu dosya yazılmadı. Önce yazılan dosya sayısı: {counts.get('eklendi', 0)}",
                      file=sys.stderr)
                if counts.get("eklendi"):
                    print(f"Yedek klasörü: {backup_dir}", file=sys.stderr)
                return 1
            shown = "eklendi"
        counts[shown] = counts.get(shown, 0) + 1
        names = " | ".join(h[3:] for h in added)
        print(f"{shown}\t{agent.get('name', '')}\t{agent['id']}\t{path}" + (f"\t{names}" if names else ""))
        if args.fark and status == "eklenecek":
            sys.stdout.writelines(difflib.unified_diff(
                text.splitlines(keepends=True), new_text.splitlines(keepends=True),
                fromfile=f"{agent['id']}/eski", tofile=f"{agent['id']}/yeni"))
    print("Özet: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if args.yaz and counts.get("eklendi"):
        print(f"Yedek klasörü: {backup_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
