"""Speed report of the app per scenario, with the cause of every slow place (output in Turkish).

  python scripts/speed_report.py --tv 192.168.1.10:5555   drive the scenarios on the TV (about 1 minute)
  python scripts/speed_report.py --log saved.log          analyse a saved "logcat -v threadtime -s TurboPerf"
  ... --scenario horizontal,detail                        only these
  ... --previous report.json                              compare with this one (default: the newest in --out)

Open the app on Home first. On the TV it refuses to start while something plays or another app is in front, sends OK only
on a card the app itself reported as a catalogue title, changes no setting, and restores the log property at the end.
Needs the lines of core/perf/TurboPerf.kt and core/perf/Anomaly.kt. No title or address is in them.
Exit: 0 = within the limits, 1 = slow places found, 2 = nothing to analyse, 3 = TV in use, 4 = no TV or app.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

PACKAGE = "com.nuvio.tv.turbo"
MARK = "SPEEDTEST"
SCENARIOS = ["idle", "horizontal", "vertical", "held", "detail", "sidebar"]
NAMES = {"idle": "bekleme", "horizontal": "sağa-sola", "vertical": "yukarı-aşağı", "held": "tuşa basılı",
         "detail": "film sayfası", "sidebar": "yan menü", "log": "kayıt"}
LIMITS = {"fps": 45.0, "p95_ms": 50, "worst_ms": 150, "screen_ms": 300}  # fps: from here down, the rest: from here up
WORSE = {"fps": 2.0, "slow_per_min": 5.0, "worst_ms": 20.0, "screen_ms": 50.0}  # and at least 15% worse
CAUSES = {
    "wait": "ana iş parçacığı kare başlamadan doluydu (veri işleme, GC)",
    "input": "tuş işleme",
    "anim": "Compose yeniden çizim hesabı (recomposition) ve animasyon",
    "layout": "ölçme ve yerleştirme",
    "draw": "çizim komutlarının kaydı",
    "sync": "resimlerin GPU'ya yüklenmesi",
    "gpu": "GPU'ya komut gönderimi",
    "swap": "GPU önceki kareyi bitirmemiş",
}
LOGCAT = re.compile(r"^(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d)\.(\d{3})\s+\d+\s+\d+ \w (\S+?)\s*: (.*)$")
WINDOW = re.compile(r"^frames=(\d+) late=(\d+) worstMs=(\d+).* sinceMs=(\d+) drawn=(\d+) screen=(\S+)")
FRAME = re.compile(r"^event=frame ms=(\d+) screen=(\S+) stages=(\S*)")
SCREEN = re.compile(r"^event=screen_change from=(\S+) to=(\S+) ms=(\d+)")


def split(lines):
    """Sections between the markers this tool writes; without markers one section, "log"."""
    sections = [{"name": "log", "start": None, "end": None, "windows": [], "frames": [], "screens": []}]
    for line in lines:
        match = LOGCAT.match(line.rstrip("\r\n"))
        if not match:
            continue
        month, day, hour, minute, second, milli, tag, message = match.groups()
        now = (((int(month) * 31 + int(day)) * 24 + int(hour)) * 60 + int(minute)) * 60_000 + int(second) * 1000 + int(milli)
        if tag == MARK:
            sections.append({"name": message.strip(), "start": now, "end": now, "windows": [], "frames": [], "screens": []})
            continue
        if tag != "TurboPerf":
            continue
        section = sections[-1]
        section["start"] = now if section["start"] is None else section["start"]
        section["end"] = now
        if match := WINDOW.match(message):
            frames, late, worst, since, drawn, _ = match.groups()
            section["windows"].append({"t": now, "frames": int(frames), "since": int(since), "drawn": int(drawn)})
        elif match := FRAME.match(message):
            stages = {name: int(ms) for name, ms in (part.split(":") for part in match[3].split(",") if part)}
            section["frames"].append({"ms": int(match[1]), "screen": match[2], "stages": stages})
        elif match := SCREEN.match(message):
            section["screens"].append({"to": match[2], "ms": int(match[3])})
    marked = len(sections) > 1
    return [s for s in sections if s["name"] != "end" and not (marked and s["name"] == "log")
            and (s["windows"] or s["frames"] or s["screens"])]


def measure(section):
    seconds = (section["end"] - section["start"]) / 1000
    # A window describes the 3 s before it: one that ends early in the section speaks of the previous one.
    windows = [w for w in section["windows"] if section["name"] == "log" or w["t"] - section["start"] >= 1500] \
        or section["windows"]
    spent = sum(w["since"] for w in windows) / 1000
    drawn = sum(w["drawn"] for w in windows)
    slow = sorted(f["ms"] for f in section["frames"])
    cost, count = Counter(), Counter()
    for frame in section["frames"]:
        if frame["stages"]:
            cause = max(frame["stages"], key=frame["stages"].get)
            cost[cause] += frame["ms"] - 20
            count[cause] += 1
    # Only frames from 25 ms up are in the log; a percentile among the others is unknown, not zero.
    total = max(drawn, len(slow))
    rank = math.ceil(0.95 * total) - (total - len(slow)) if total else 0
    return {
        "seconds": round(seconds, 1),
        "fps": round(sum(w["frames"] for w in windows) / spent, 1) if spent else None,
        "drawn": drawn,
        "p95_ms": slow[rank - 1] if rank >= 1 else None,
        "worst_ms": slow[-1] if slow else None,
        "over_50": sum(ms >= 50 for ms in slow),
        "slow_per_min": round(sum(ms >= 50 for ms in slow) * 60 / seconds, 1) if seconds >= 1 else None,
        "screen_ms": max((s["ms"] for s in section["screens"]), default=None),
        "causes": [{"cause": c, "frames": count[c], "lost_ms": ms} for c, ms in cost.most_common(3)],
        "worst_frames": sorted(section["frames"], key=lambda f: -f["ms"])[:3],
    }


def findings(name, result):
    found = []
    for key, text in (("fps", "akıcılık {} FPS"), ("p95_ms", "karelerin %5'i {} ms ve üstü"),
                      ("worst_ms", "en uzun donma {} ms"), ("screen_ms", "ekran {} ms'de açıldı")):
        value = result[key]
        if value is not None and (value < LIMITS[key] if key == "fps" else value >= LIMITS[key]):
            found.append({"scenario": name, "measure": key, "value": value, "text": text.format(value)})
    return found


def compare(new, old):
    worse = []
    for name, result in new["scenarios"].items():
        before = old.get("scenarios", {}).get(name)
        for key, least in WORSE.items():
            a, b = (before or {}).get(key), result.get(key)
            if a is None or b is None:
                continue
            lost = a - b if key == "fps" else b - a
            if lost >= least and lost >= 0.15 * a:
                worse.append({"scenario": name, "measure": key, "before": a, "now": b})
    return worse


def build(lines):
    scenarios = {section["name"]: measure(section) for section in split(lines)}
    return {"version": 1, "time": datetime.now().isoformat(timespec="seconds"), "limits": LIMITS, "scenarios": scenarios,
            "findings": [f for name, result in scenarios.items() for f in findings(name, result)]}


def render(report):
    def cell(value):
        return "-" if value is None else str(value)
    out = [f"{'senaryo':<14}{'süre sn':>8}{'FPS':>7}{'p95 ms':>8}{'en kötü':>9}{'>50 ms':>8}{'ekran ms':>10}"]
    for name, r in report["scenarios"].items():
        p95 = "<25" if r["p95_ms"] is None else str(r["p95_ms"])
        out.append(f"{NAMES.get(name, name):<14}{r['seconds']:>8}{cell(r['fps']):>7}{p95:>8}{cell(r['worst_ms']):>9}"
                   f"{r['over_50']:>8}{cell(r['screen_ms']):>10}")
    out.append("")
    for name, r in report["scenarios"].items():
        hits = [f["text"] for f in report["findings"] if f["scenario"] == name]
        if hits:
            out.append(f"{NAMES.get(name, name)}: " + ", ".join(hits))
            out += [f"   neden: {CAUSES.get(c['cause'], c['cause'])}: {c['frames']} kare, {c['lost_ms']} ms kayıp"
                    for c in r["causes"]]
    if not report["findings"]:
        out.append("Sınırı aşan bir şey yok.")
    if "worse" in report:
        out += ["", f"Önceki rapora göre ({report['previous']}):"]
        out += [f"   KÖTÜLEŞTİ {NAMES.get(w['scenario'], w['scenario'])} {w['measure']}: {w['before']} -> {w['now']}"
                for w in report["worse"]] or ["   kötüleşen ölçü yok"]
    return "\n".join(out)


class Stop(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


class Tv:
    UP, DOWN, LEFT, RIGHT, OK, BACK = 19, 20, 21, 22, 23, 4

    def __init__(self, adb, serial):
        self.base = [adb, "-s", serial]
        self.lines, self.focus, self.screen, self.reader = [], None, None, None

    def shell(self, command):
        try:
            return subprocess.run([*self.base, "shell", command], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=40, stdin=subprocess.DEVNULL).stdout.replace("\r", "")
        except FileNotFoundError:
            raise Stop(4, "adb bulunamadı; --adb ile yolunu verin")
        except subprocess.TimeoutExpired:
            raise Stop(4, "TV yanıt vermiyor")

    def check(self):
        state = self.shell("dumpsys activity activities | grep -m1 ResumedActivity; echo ==; dumpsys media_session; "
                           "dumpsys audio | grep state:started")
        front, _, media = state.partition("==")
        if not front.strip() and not media.strip():
            raise Stop(4, "TV'ye ulaşılamadı")
        # The app's own player has no media session on some TVs; its audio track is still listed.
        if re.search(r"state=PlaybackState\s*\{state=(3|4|5|6),|state:started", media):
            raise Stop(3, "TV'de bir şey oynuyor, tuş gönderilmedi")
        if PACKAGE + "/" not in front:
            raise Stop(4, "Nuvio önde değil; ana ekranını açık bırakın")

    def listen(self):
        now = self.shell("date '+%m-%d %H:%M:%S.000'").strip()
        self.reader = subprocess.Popen([*self.base, "logcat", "-v", "threadtime", "-T", now, "-s", "TurboPerf", MARK],
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                       text=True, encoding="utf-8", errors="replace")
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.reader.stdout:
            self.lines.append(line)
            if match := re.search(r"event=home_focus kind=(\w+)", line):
                self.focus = match[1]
            if match := re.search(r"event=screen_change from=\S+ to=(\S+)", line):
                self.screen = match[1]
            if match := re.search(r" drawn=\d+ screen=(\S+)", line):
                self.screen = match[1]

    def keys(self, *codes, gap=None):
        """gap None: one call, the keys follow each other as when held down."""
        self.check()
        if gap is None:
            self.shell("input keyevent " + " ".join(map(str, codes)))
        else:
            self.shell("; ".join(f"input keyevent {code}; sleep {gap}" for code in codes))

    def run(self, scenarios, say):
        U, D, L, R = self.UP, self.DOWN, self.LEFT, self.RIGHT
        self.check()
        before = self.shell("getprop log.tag.TurboPerf").strip()
        self.listen()
        try:
            self.shell("setprop log.tag.TurboPerf DEBUG")
            self.keys(D)  # The app reads the property on a key press.
            time.sleep(3.5)
            if self.screen != "home":
                raise Stop(4, f"ana ekran açık değil (açık olan: {self.screen or 'ölçüm satırı gelmedi, sürüm eski olabilir'})")
            for name in scenarios:
                say(f"senaryo: {NAMES[name]}")
                self.check()
                self.shell(f"log -t {MARK} {name}")
                if name == "idle":
                    time.sleep(5)
                elif name == "horizontal":
                    self.keys(R, R, R, R, L, L, L, gap=0.15)
                elif name == "vertical":
                    self.keys(D, D, D, U, U, U, gap=0.15)
                elif name == "held":
                    self.keys(*[R] * 15)
                    self.keys(*[L] * 14)
                    self.keys(*[D] * 5)
                    self.keys(*[U] * 5)
                elif name == "detail":
                    self.keys(D, D, gap=0.6)
                    if self.focus != "catalog":
                        say("  atlandı: odaktaki kartın katalog filmi olduğu doğrulanamadı")
                    else:
                        self.keys(self.OK)
                        time.sleep(3.5)
                        if self.screen != "home":
                            self.keys(self.BACK)
                            time.sleep(1.5)
                    self.keys(U, U, gap=0.3)
                elif name == "sidebar":
                    self.keys(*[L] * 2, gap=0.5)  # Opens from the first card; BACK or right closes it again.
                    self.keys(D, U, gap=0.3)
                    self.keys(R)
                time.sleep(1)
            self.shell(f"log -t {MARK} end")
            time.sleep(3.2)
        finally:
            self.shell(f'setprop log.tag.TurboPerf "{before}"')
            self.reader.kill()
        return list(self.lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--tv", metavar="SERIAL")
    source.add_argument("--log")
    parser.add_argument("--adb", default=os.environ.get("ADB", "adb"))
    parser.add_argument("--scenario", default=",".join(SCENARIOS))
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "build" / "speed"))
    parser.add_argument("--previous")
    args = parser.parse_args()
    chosen = args.scenario.split(",")
    if set(chosen) - set(SCENARIOS):
        parser.error("scenarios: " + ", ".join(SCENARIOS))
    if args.log:
        lines = Path(args.log).read_text(encoding="utf-8", errors="replace").splitlines()
    else:
        try:
            lines = Tv(args.adb, args.tv).run(chosen, print)
        except Stop as stop:
            print("DURDU:", stop, file=sys.stderr)
            return stop.code
    report = build(lines)
    if not report["scenarios"]:
        print("Kayıtta ölçüm satırı yok.", file=sys.stderr)
        return 2
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    kind = "log" if args.log else "tv"
    previous = args.previous or max((str(p) for p in out.glob(f"*-{kind}.json")), default=None)
    if previous:
        report["worse"] = compare(report, json.loads(Path(previous).read_text(encoding="utf-8")))
        report["previous"] = Path(previous).name
    stem = out / f"{datetime.now():%Y%m%d-%H%M%S}-{kind}"
    Path(f"{stem}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    Path(f"{stem}.txt").write_text(render(report) + "\n", encoding="utf-8")
    print(render(report) + f"\n\nRapor: {stem}.txt")
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
