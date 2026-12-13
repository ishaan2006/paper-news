import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import replay

UTC = timezone.utc


def sample_windows(breadth6=.8, lead6=1, breadth12=.79, lead12=2, pairs=30):
    windows = {}
    for name in replay.WINDOWS:
        metric = replay._metric_template()
        metric["availability"] = 1.0
        metric["lead_time"] = {"median_hours": None, "pairs": 0, "missed": 0}
        metric["breadth"] = {"weekday": None, "weekend": None, "weekday_ticks": 0, "weekend_ticks": 0}
        windows[name] = metric
    for name, breadth, lead in (("6h", breadth6, lead6), ("12h", breadth12, lead12)):
        windows[name]["breadth"] = {"weekday": breadth, "weekend": None, "weekday_ticks": 30, "weekend_ticks": 0}
        windows[name]["lead_time"] = {"median_hours": lead, "pairs": pairs, "missed": 0}
    return windows


class ReplayTests(unittest.TestCase):
    def test_future_revision_cannot_change_earlier_selection_or_rank(self):
        cutoff = datetime(2026, 1, 2, 12, 17, tzinfo=UTC)
        times = [cutoff - timedelta(hours=h) for h in (24, 6, 1, 0)]
        original = replay._select_at(times, cutoff)
        augmented = replay._select_at(times + [cutoff + timedelta(days=3650)], cutoff)
        self.assertEqual(original, augmented)

        from scripts.ranking import rank
        base, end = cutoff - timedelta(hours=6), cutoff
        rows = rank({base: {"2601.00001": 10}, end: {"2601.00001": 20}}, end, base, [])
        leaked = rank({base: {"2601.00001": 10}, end: {"2601.00001": 20},
                       cutoff + timedelta(days=3650): {"2601.00001": 10**12}}, end, base, [])
        self.assertEqual(rows, leaked)

    def test_thresholds_choose_six_then_twelve_and_zero_lead_does_not_pass(self):
        first = sample_windows()
        self.assertEqual(replay.decide(first, .97)[0], "6h")
        second = sample_windows(breadth6=.79, lead6=1, breadth12=.80, lead12=1)
        self.assertEqual(replay.decide(second, .95)[0], "12h")
        zero = sample_windows(breadth6=.80, lead6=0, breadth12=.79, lead12=1)
        self.assertEqual(replay.decide(zero, .99)[0], "24h")

    def test_insufficient_and_empty_history_report_null_metrics_safely(self):
        start = datetime(2026, 1, 1, tzinfo=UTC)
        end = start + timedelta(days=1)
        windows, coverage, count = replay._evaluate(start, end, [], {}, {})
        self.assertIsNone(coverage)
        self.assertEqual(count, 0)
        for name in replay.WINDOWS:
            self.assertEqual(windows[name]["fresh_ticks"], 0)
            self.assertEqual(windows[name]["availability"], 0)
            self.assertIsNone(windows[name]["breadth"]["weekday"])
            self.assertIsNone(windows[name]["turnover"]["mean"])
            self.assertIsNone(windows[name]["short_readings"]["fraction"])
            self.assertIsNone(windows[name]["lead_time"]["median_hours"])
        self.assertEqual(replay.decide(windows, None)[0], "inconclusive")

    def test_offline_replay_is_deterministic_and_never_calls_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            start = datetime(2026, 1, 1, tzinfo=UTC)
            end = start + timedelta(days=1)
            replay._atomic_json(cache / "metadata.json", {})
            metadata_digest = replay._digest((cache / "metadata.json").read_bytes())
            replay._atomic_json(cache / "manifest.json", {
                "schema": 1, "start": replay._stamp(start), "end": replay._stamp(end),
                "interval": {"warmup_start": replay._stamp(start - timedelta(hours=30)), "tick": "hourly at :17 UTC"},
                "commits": [], "snapshots": {}, "metadata_sha256": metadata_digest,
            })
            with patch("scripts.sources.get", side_effect=AssertionError("offline HTTP call")):
                one = replay.replay(cache=cache, offline=True)
                two = replay.replay(cache=cache, offline=True)
            self.assertEqual(one, two)
            self.assertEqual(one["decision"], "inconclusive")


if __name__ == "__main__":
    unittest.main()
