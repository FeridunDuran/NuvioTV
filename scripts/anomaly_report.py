"""Ranks the problems in the app's black box (output in Turkish).

  python scripts/anomaly_report.py blackbox.log           a saved file, or a logcat dump
  python scripts/anomaly_report.py --tv 192.168.1.10:5555  read it from the TV (read only, nothing is opened)
  ... --days 3      only the last days      --json   machine readable

Lines come from core/perf/Anomaly.kt; its Kind table holds the limits.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta

HEAVY, MEDIUM, LIGHT = 3, 2, 1
WEIGHT = {HEAVY: "AĞIR", MEDIUM: "ORTA", LIGHT: "HAFİF"}
KINDS = {
    "playback_start": (HEAVY, "Film geç başladı", "kaynak yavaş ya da başlangıç tamponu büyük"),
    "playback_abandoned": (HEAVY, "Görüntü gelmeden çıkıldı", "kaynak açılmıyor"),
    "player_error": (HEAVY, "Oynatıcı hata verdi", "code: Media3 hata kodu (2004 = HTTP, 4xxx = çözücü)"),
    "rebuffer": (HEAVY, "Oynarken tampon bekledi", "kaynak yavaş ya da tampon küçük"),
    "seek_wait": (MEDIUM, "Sarma sonrası uzun bekleme", "sunucu parça isteğine yavaş yanıt veriyor"),
    "addon_slow": (MEDIUM, "Eklenti yavaş", "eklenti sunucusu"),
    "addon_error": (MEDIUM, "Eklenti yanıt vermedi", "eklenti sunucusu"),
    "server_slow": (MEDIUM, "Sunucu yavaş", "sunucu ya da ağ"),
    "server_error": (MEDIUM, "Sunucu üst üste hata verdi", "sunucu ya da ağ"),
    "server_reject": (LIGHT, "Sunucu hep 4xx dönüyor", "yetki, adres ya da eksik özellik"),
    "p2p_slow": (MEDIUM, "P2P geç açıldı", "eş bulma"),
    "p2p_error": (MEDIUM, "P2P kaynağı açılamadı", "error: hata sınıfı"),
    "slow_frame": (LIGHT, "Yavaş kare", "detail: en pahalı aşama başta"),
    "long_frame": (MEDIUM, "Ekran dondu (tek uzun kare)", "detail: en pahalı aşama başta"),
    "screen_change": (MEDIUM, "Ekran geçişi yavaş", "ekranın ilk çizimi"),
    "key_latency": (MEDIUM, "Tuşa geç tepki", "ana iş parçacığı o sırada doluydu"),
    "low_memory": (HEAVY, "Bellek azaldı", "TV'de boş bellek"),
}
LINE = re.compile(r"(\d\d-\d\d \d\d:\d\d:\d\d)\.\d{3}\b.*?\banomaly kind=(\w+) value=(\d+)(\w*) limit=\d+ place=(\S+)"
                  r"(?: detail=(\S+))?(?: repeat=(\d+) worst=(\d+))?")
CRASH = re.compile(r"(\d\d-\d\d \d\d:\d\d:\d\d)\.\d{3} crash thread=(\S+) (.*)")
LOW_IS_BAD = {"low_memory"}


def read(lines, since=None):
    """(kind, place) -> group. A line that is both in logcat and in the file is counted once."""
    groups, crashes, known = {}, [], set()
    for line in lines:
        if crash := CRASH.search(line):
            if since is None or crash[1] >= since:
                crashes.append((crash[1], crash[3][:160]))
            continue
        match = LINE.search(line)
        if not match or match.groups() in known:
            continue
        known.add(match.groups())
        when, kind, value, unit, place, detail, repeat, worst = match.groups()
        if since and when < since:
            continue
        group = groups.setdefault((kind, place), {"kind": kind, "place": place, "unit": unit, "count": 0,
                                                  "worst": None, "first": when, "last": when, "causes": Counter()})
        # "repeat" tells about the events between the previous line and this one.
        group["count"] += 1 + int(repeat or 0)
        values = [int(value)] + ([int(worst)] if worst else []) + ([group["worst"]] if group["worst"] is not None else [])
        group["worst"] = min(values) if kind in LOW_IS_BAD else max(values)
        group["last"] = when
        if detail:
            first = detail.split(",")[0]
            group["causes"][first.split(":")[0] if kind in ("slow_frame", "long_frame") else first] += 1
    ranked = sorted(groups.values(), key=lambda g: (-KINDS.get(g["kind"], (LIGHT,))[0], -g["count"]))
    return ranked, crashes


def text(groups, crashes):
    out = []
    for when, what in crashes:
        out.append(f"ÇÖKME  {when}  {what}")
    for group in groups:
        weight, title, cause = KINDS.get(group["kind"], (LIGHT, group["kind"], ""))
        out.append(f"{WEIGHT[weight]:<6} {title} | yer: {group['place']} | {group['count']} kez, en kötüsü "
                   f"{group['worst']} {group['unit']} | {group['first']} - {group['last']}")
        causes = ", ".join(f"{name} ({n})" for name, n in group["causes"].most_common(3))
        out.append(f"       bakılacak: {cause}" + (f" | görülen: {causes}" if causes else ""))
    return "\n".join(out) if out else "Sınırı aşan bir şey yok."


def from_tv(adb, serial, package):
    folder = f"/sdcard/Android/data/{package}/files"
    command = f"cat {folder}/blackbox.1.log {folder}/blackbox.log 2>/dev/null"
    result = subprocess.run([adb, "-s", serial, "shell", command], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=60)
    if not result.stdout:
        raise SystemExit("TV'den kayıt okunamadı: bağlantıyı ve uygulamanın kurulu olduğunu kontrol edin.")
    return result.stdout.splitlines()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", nargs="?")
    parser.add_argument("--tv", metavar="SERIAL")
    parser.add_argument("--adb", default=os.environ.get("ADB", "adb"))
    parser.add_argument("--package", default="com.nuvio.tv.turbo")
    parser.add_argument("--days", type=float)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if bool(args.file) == bool(args.tv):
        parser.error("give a file or --tv")
    if args.tv:
        lines = from_tv(args.adb, args.tv, args.package)
    else:
        with open(args.file, encoding="utf-8", errors="replace") as source:
            lines = source.read().splitlines()
    since = (datetime.now() - timedelta(days=args.days)).strftime("%m-%d %H:%M:%S") if args.days else None
    groups, crashes = read(lines, since)
    if args.json:
        print(json.dumps({"crashes": crashes, "groups": [{**g, "causes": dict(g["causes"])} for g in groups]},
                         ensure_ascii=False, indent=1))
    else:
        print(text(groups, crashes))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
