import unittest
from datetime import datetime, timedelta, timezone

from scripts.ranking import new_rows, rank, select, select_range, select_week, usable, weights_for_view


UTC = timezone.utc
T = datetime(2026, 12, 11, 16, 10, tzinfo=UTC)


def stamp(hours):
    return T - timedelta(hours=hours)


class RankingTests(unittest.TestCase):
    def test_R01_target_tolerance_and_earlier_tie(self):
        selected = select([T, stamp(5), stamp(7)], T, 6)
        self.assertEqual(selected["Bhot"], stamp(7))
        self.assertEqual(set(selected), {"T", "P", "Bhot", "Bday"})
        self.assertIsNone(select([T, stamp(4) + timedelta(seconds=59), stamp(7) - timedelta(seconds=1)], T, 6)["Bhot"])
        self.assertEqual(select([T, stamp(5)], T, 6)["Bhot"], stamp(5))

    def test_R02_net_change_first_reading_and_missing_end(self):
        samples = {
            stamp(24): {"down": 100, "flat": 5},
            stamp(6): {"down": 50, "flat": 5},
            T: {"down": 101, "flat": 5, "first": 500},
        }
        self.assertEqual(rank(samples, T, stamp(24), [stamp(6)]), [
            {"id": "down", "from": stamp(24).strftime("%Y-%m-%dT%H:%M:%SZ"), "before": 100, "total": 101}
        ])
        self.assertNotIn("first", [row["id"] for row in rank(samples, T, stamp(24), [stamp(6)])])

    def test_R03_partial_spans_and_tie_order(self):
        samples = {
            stamp(24): {"long": 10, "short": 10},
            stamp(6): {"long": 30, "short": 30, "newer": 80},
            stamp(1): {"newer": 80},
            T: {"long": 20, "short": 40, "newer": 87},
        }
        rows = rank(samples, T, stamp(24), [stamp(6), stamp(1)])
        self.assertEqual([r["id"] for r in rows], ["short", "long", "newer"])
        self.assertEqual(rows[0]["from"], stamp(24).strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(rows[-1]["from"], stamp(6).strftime("%Y-%m-%dT%H:%M:%SZ"))

    def test_R04_short_reading_fills_for_an_id(self):
        samples = {stamp(24): {"a": 1}, stamp(6): {"b": 20}, T: {"a": 4, "b": 25}}
        rows = rank(samples, T, stamp(24), [stamp(6)])
        self.assertEqual([(r["id"], r["before"], r["total"]) for r in rows], [("b", 20, 25), ("a", 1, 4)])
        self.assertIsNone(select([T, stamp(1)], T, 6)["Bday"])

    def test_R05_previous_reading_two_hour_limit_and_target_windows(self):
        self.assertEqual(select([T, stamp(2)], T, 6)["P"], stamp(2))
        self.assertIsNone(select([T, stamp(2) - timedelta(seconds=1)], T, 6)["P"])
        self.assertEqual(select([T, stamp(12)], T, 12)["Bhot"], stamp(12))
        self.assertEqual(select([T, stamp(24)], T, 24)["Bhot"], stamp(24))
        self.assertEqual(select([T, stamp(24)], T, 24)["Bday"], stamp(24))

    def test_R06_new_deduplicates_latest_and_prefers_new(self):
        feeds = {
            "cs": {"date": "2026-12-11", "items": {"2612.00001": "cross", "2612.00005": "new"}},
            "stat.ML": {"date": "2026-12-11", "items": {"2612.00001": "new", "2612.00006": "cross"}},
        }
        rows = new_rows(feeds)
        self.assertEqual([r["id"] for r in rows], ["2612.00006", "2612.00005", "2612.00001"])
        self.assertEqual(rows[-1], {"id": "2612.00001", "date": "2026-12-11", "kind": "new"})
        dated = {"cs": {"date": "2026-12-10", "items": {"2612.00007": "new"}},
                 "stat.ML": {"date": "2026-12-11", "items": {"2612.00007": "cross"}}}
        self.assertEqual(new_rows(dated), [{"id": "2612.00007", "date": "2026-12-11", "kind": "cross"}])

    def test_U03_baseline_retention_boundary(self):
        baseline = {str(i): i for i in range(10)}
        self.assertTrue(usable({"base": baseline, "end": {str(i): i for i in range(9)}}, "end", "base"))
        self.assertFalse(usable({"base": baseline, "end": {str(i): i for i in range(8)}}, "end", "base"))

    def test_sample_raw_gains_before_subject_filtering(self):
        samples = {
            stamp(24): {"1": 20, "2": 100, "4": 40, "8": 10},
            stamp(6): {"1": 23, "2": 170, "4": 45, "8": 40},
            stamp(1): {"1": 36, "2": 171, "3": 80, "4": 37, "8": 55},
            T: {"1": 41, "2": 172, "3": 87, "4": 39, "7": 500, "8": 60},
        }
        hot = rank(samples, T, stamp(6), [stamp(1)])
        daily = rank(samples, T, stamp(24), [stamp(6), stamp(1)])
        self.assertEqual([(r["id"], r["total"] - r["before"]) for r in hot],
                         [("8", 20), ("1", 18), ("3", 7), ("2", 2)])
        self.assertEqual([(r["id"], r["total"] - r["before"]) for r in daily],
                         [("2", 72), ("8", 50), ("1", 21), ("3", 7)])
        self.assertEqual([r["id"] for r in hot if r["id"] != "8"], ["1", "3", "2"])
        self.assertEqual([r["id"] for r in daily if r["id"] != "8"], ["2", "1", "3"])

    def test_T_age_cutoff_and_future_revisions(self):
        self.assertEqual(select([T, T + timedelta(seconds=1)], T, 6)["T"], T)
        self.assertEqual(select([T, T - timedelta(hours=3)], T, 6)["T"], T)
        self.assertIsNone(select([T - timedelta(hours=3, seconds=1)], T, 6)["T"])

    def test_select_week_tolerance_ties_and_cutoff(self):
        week = 7 * 24
        self.assertEqual(select_week([T, stamp(week)], T), {"T": T, "Bweek": stamp(week)})
        self.assertEqual(
            select_week([T, stamp(week + 6), stamp(week - 6)], T),
            {"T": T, "Bweek": stamp(week + 6)},
        )
        self.assertEqual(
            select_week([T, stamp(week + 4), stamp(week - 2)], T),
            {"T": T, "Bweek": stamp(week - 2)},
        )
        self.assertIsNone(select_week([T, stamp(week + 6) - timedelta(seconds=1), stamp(week - 6) + timedelta(seconds=1)], T)["Bweek"])
        self.assertEqual(select_week([T, stamp(week + 2)], T, tolerance_hours=2)["Bweek"], stamp(week + 2))
        self.assertIsNone(select_week([T, stamp(week + 3)], T, tolerance_hours=2)["Bweek"])
        self.assertEqual(select_week([T - timedelta(hours=3, seconds=1), stamp(week)], T), {"T": None, "Bweek": None})
        self.assertEqual(select_week([T, T + timedelta(seconds=1), stamp(week)], T), {"T": T, "Bweek": stamp(week)})

    def test_select_range_windows_and_tolerances(self):
        month = 30 * 24
        three_month = 90 * 24
        self.assertEqual(select_range([T, stamp(month)], T, month, 24), {"T": T, "B": stamp(month)})
        self.assertEqual(
            select_range([T, stamp(month + 23)], T, month, 24),
            {"T": T, "B": stamp(month + 23)},
        )
        self.assertIsNone(select_range([T, stamp(month + 25)], T, month, 24)["B"])
        self.assertEqual(
            select_range([T, stamp(three_month)], T, three_month, 168),
            {"T": T, "B": stamp(three_month)},
        )


class WeightedScoreTests(unittest.TestCase):
    def test_long_range_views_use_only_the_year_long_source(self):
        self.assertEqual(weights_for_view("week"), {"hf": 1.0, "hn": 0.8, "lobsters": 0.6, "bsky": 0.5})
        for name in ("month", "3month", "6month", "year"):
            with self.subTest(view=name):
                self.assertEqual(weights_for_view(name), {"hf": 1.0})

    def test_scale_is_p90_with_floor(self):
        from scripts.ranking import scale
        self.assertEqual(scale(range(1, 11), 1), 9)
        self.assertEqual(scale([2, 7, 18, 20], 5), 20)
        self.assertEqual(scale([1, 2], 20), 20)  # a quiet source cannot inflate a tiny gain
        self.assertEqual(scale([], 5), 5)

    def test_combine_is_unit_free_and_deterministic(self):
        from scripts.ranking import combine
        rows, scales = combine({"hf": {"a": 20, "b": 20}, "hn": {"b": 1, "c": 200}})
        self.assertEqual(scales, {"hf": 20, "hn": 200})
        self.assertEqual([r["id"] for r in rows], ["b", "a", "c"])  # cross-source agreement wins
        self.assertEqual(rows[1]["score"], 1.0)  # top-10% HF mover = 1 unit
        self.assertEqual(rows[2]["score"], 0.8)  # top-10% HN story = its weight
        same = combine({"hf": {"x": 5, "y": 5}})[0]
        self.assertEqual([r["id"] for r in same], ["x", "y"])  # ties fall back to ID


if __name__ == "__main__":
    unittest.main()
