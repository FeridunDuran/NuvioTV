import importlib.util
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


anomaly = load("anomaly_report")
speed = load("speed_report")


def log(second, message, tag="TurboPerf"):
    return f"01-01 10:00:{second:06.3f}  123  456 D {tag}: {message}"


def window(second, frames, drawn=150):
    return log(second, f"frames={frames} late=3 worstMs=80 heapMb=1 nativeMb=1 availMb=1 lowMem=false "
                       f"sinceMs=3000 drawn={drawn} screen=home")


class AnomalyReportTest(unittest.TestCase):
    def test_groups_repeats_and_ranks_by_weight(self):
        groups, crashes = anomaly.read([
            "01-01 10:00:00.000 anomaly kind=slow_frame value=60ms limit=50 place=home detail=draw:40,gpu:5",
            "01-01 10:00:20.000 anomaly kind=slow_frame value=55ms limit=50 place=home detail=anim:30 repeat=4 worst=90",
            "01-01 10:00:30.000 anomaly kind=rebuffer value=2000ms limit=1500 place=a.com",
            "01-01 10:00:31.000 crash thread=main java.lang.IllegalStateException: x",
        ])
        self.assertEqual(["rebuffer", "slow_frame"], [g["kind"] for g in groups])
        self.assertEqual((6, 90), (groups[1]["count"], groups[1]["worst"]))
        self.assertEqual({"draw": 1, "anim": 1}, dict(groups[1]["causes"]))
        self.assertEqual(1, len(crashes))

    def test_same_line_from_two_files_counts_once_and_low_memory_keeps_the_smallest(self):
        line = "01-01 10:00:00.000 anomaly kind=low_memory value=120mb limit=150 place=home"
        groups, _ = anomaly.read([line, line, line.replace("10:00:00", "10:05:00").replace("120", "90")])
        self.assertEqual((2, 90), (groups[0]["count"], groups[0]["worst"]))

    def test_since_leaves_out_older_lines(self):
        groups, _ = anomaly.read(["01-01 10:00:00.000 anomaly kind=rebuffer value=2000ms limit=1500 place=a.com"],
                                 since="01-02 00:00:00")
        self.assertEqual([], groups)


class SpeedReportTest(unittest.TestCase):
    def lines(self):
        return [
            window(1, 180),
            log(2, "horizontal", "SPEEDTEST"),
            window(2.5, 180),  # Mostly the time before the scenario: left out.
            log(3, "event=frame ms=87 screen=home stages=anim:60,draw:12"),
            log(4, "event=frame ms=30 screen=home stages=gpu:20"),
            window(5, 120, drawn=20),
            log(6, "detail", "SPEEDTEST"),
            log(7, "event=screen_change from=home to=detail ms=420"),
            window(9, 177),
            log(10, "end", "SPEEDTEST"),
            window(11, 10),
        ]

    def test_sections_and_measures(self):
        report = speed.build(self.lines())
        self.assertEqual(["horizontal", "detail"], list(report["scenarios"]))
        first = report["scenarios"]["horizontal"]
        self.assertEqual((40.0, 87, 1, 30), (first["fps"], first["worst_ms"], first["over_50"], first["p95_ms"]))
        self.assertEqual("anim", first["causes"][0]["cause"])
        self.assertEqual(["fps", "screen_ms"], [f["measure"] for f in report["findings"]])
        self.assertIn("film sayfası", speed.render(report))

    def test_unknown_percentile_is_not_zero(self):
        report = speed.build([log(0, "idle", "SPEEDTEST"), window(3, 180)])
        self.assertIsNone(report["scenarios"]["idle"]["p95_ms"])
        self.assertIn("<25", speed.render(report))

    def test_compare_needs_a_real_difference(self):
        old = {"scenarios": {"idle": {"fps": 60.0, "worst_ms": 100}}}
        new = {"scenarios": {"idle": {"fps": 59.0, "worst_ms": 160}}}
        self.assertEqual(["worst_ms"], [w["measure"] for w in speed.compare(new, old)])

    def test_log_without_measures(self):
        self.assertEqual({}, speed.build(["noise"])["scenarios"])


if __name__ == "__main__":
    unittest.main()
