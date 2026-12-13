import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from scripts import sources


class Sources(unittest.TestCase):
    def setUp(self):
        sources.configure("live")

    def test_retries_timeouts_and_retry_after(self):
        seen, waits = [], []
        def request(url, limit, timeout):
            seen.append((url, timeout))
            return [(503, {"retry-after": "4"}, b""), (200, {}, b"ok")][len(seen)-1]
        with patch.object(sources, "_read_request", request), patch.object(sources.time, "sleep", waits.append):
            self.assertEqual(sources.get("https://huggingface.co/a"), (200, {}, b"ok"))
        self.assertEqual([n[1] for n in seen], [30, 30])
        self.assertEqual(waits, [4.0])

    def test_transport_exhaustion_and_arxiv_spacing(self):
        waits = []
        with patch.object(sources.time, "sleep", waits.append), \
             patch.object(sources, "_read_request", side_effect=TimeoutError):
            self.assertEqual(sources.get("https://huggingface.co/api"), (0, {}, b""))
        self.assertEqual(waits, [2, 8])

    def test_commits_pagination_cutoff_and_constraints(self):
        base = datetime(2026, 12, 10, tzinfo=timezone.utc)
        sha1, sha2 = "a" * 40, "b" * 40
        pages = [
            (200, {"link": '< ?cursor=next>; rel="next"'}, json.dumps([
                {"id": sha1, "date": "2026-12-11T00:00:00-07:00", "title": "data.json"},
                {"id": sha2, "date": "2026-12-13T00:00:00Z", "title": "data.json"},
            ]).encode()),
            (200, {}, json.dumps([{"id": sha2, "date": "2026-12-10T00:00:00Z", "title": "data.json"}]).encode()),
        ]
        urls = []
        def get(url): urls.append(url); return pages.pop(0)
        rows = sources.commits(get, base + timedelta(days=2), base)
        self.assertEqual(rows, [(datetime(2026, 12, 11, 7, tzinfo=timezone.utc), sha1), (base, sha2)])
        self.assertEqual(len(urls), 2)
        def bad(url): return 200, {"link": '<https://evil.test/commits?x>; rel="next"'}, b"[]"
        with self.assertRaises(ValueError): sources.commits(bad, base, base-timedelta(days=1))

    def test_counter_normalization_and_duplicates(self):
        body = json.dumps([
            {"arxiv_id": "arXiv:2612.00001v2", "upvotes": 3},
            {"arxiv_id": "https://arxiv.org/abs/2612.00001", "upvotes": 3},
        ]).encode()
        self.assertEqual(sources.counters(body), {"2612.00001": 3})
        with self.assertRaises(ValueError):
            sources.counters(json.dumps([{"arxiv_id": "2612.00001", "upvotes": 3}, {"arxiv_id": "2612.00001", "upvotes": 4}]).encode())

    def test_code_url_allowlist(self):
        for value in ("https://github.com/owner/repo", "https://github.com/owner/repo/"):
            self.assertEqual(sources.safe_code(value), value.rstrip("/"))
        for value in (
            "http://github.com/a/b", "https://github.com.evil/a/b", "https://user@github.com/a/b",
            "https://github.com:443/a/b", "https://github.com/a/b?q=x", "https://github.com/a/b#x",
            "https://github.com/a/%2e%2e", "https://github.com/a%2fb/c", "https://github.com/a/../b",
        ):
            self.assertIsNone(sources.safe_code(value), value)

    def test_code_and_daily_providers(self):
        def get(url):
            if "daily_papers" in url:
                return 200, {}, json.dumps([{"paper": {"id": "2612.00001v1", "upvotes": 0}}]).encode()
            return 200, {}, json.dumps([{"arxiv_id": "2612.00001", "github": "https://github.com/a/b/"}]).encode()
        self.assertEqual(sources.fetch_codes(get), {"2612.00001": "https://github.com/a/b"})
        self.assertEqual(sources.daily(get, "2026-12-11"), {"2612.00001": 0})

    def test_strict_json(self):
        for body in (b'{"x":1,"x":2}', b'{"n":NaN}', b'\xff'):
            with self.assertRaises(ValueError): sources._json(body)



class OptionalSourceTests(unittest.TestCase):
    def test_openreview_is_not_retried_but_other_hosts_are(self):
        from unittest.mock import patch
        from scripts import sources
        calls = []
        def fake(url, limit, timeout):
            calls.append(url)
            return 429, {"retry-after": "60"}, b""
        with patch.object(sources, "_read_request", fake), patch.object(sources.time, "sleep", lambda _s: None):
            sources.configure("live")
            self.assertEqual(sources.get("https://api2.openreview.net/notes/search?term=x")[0], 429)
            self.assertEqual(len(calls), 1)
            calls.clear()
            sources.get("https://hn.algolia.com/api/v1/search_by_date?x=1")
            self.assertEqual(len(calls), 3)

    def test_s2_key_is_sent_only_when_set_and_keyless_retries_more(self):
        from unittest.mock import patch
        from scripts import sources
        seen = []
        def fake(url, limit, timeout, data=None, extra=None):
            seen.append(dict(extra or {}))
            return 429, {}, b""
        with patch.object(sources, "_read_request", fake), patch.object(sources.time, "sleep", lambda _s: None):
            with patch.dict("os.environ", {"S2_API_KEY": ""}):
                sources.post(sources.S2_BATCH_URL, {"ids": ["ARXIV:2612.00001"]})
            self.assertEqual(len(seen), 6)
            self.assertNotIn("x-api-key", seen[0])
            seen.clear()
            with patch.dict("os.environ", {"S2_API_KEY": "test-key"}):
                sources.post(sources.S2_BATCH_URL, {"ids": ["ARXIV:2612.00001"]})
            self.assertEqual(len(seen), 3)
            self.assertEqual(seen[0]["x-api-key"], "test-key")
        with self.assertRaises(OSError):
            sources.post("https://example.com/x", {})

    def test_arxiv_links_are_recognized_in_every_form(self):
        from scripts.sources import _arxiv_url_key
        for url in ("https://arxiv.org/abs/2612.00001v2", "http://www.arxiv.org/pdf/2612.00001.pdf",
                    "https://arxiv.org/html/2612.00001v1", "https://export.arxiv.org/abs/2612.00001"):
            self.assertEqual(_arxiv_url_key(url), "2612.00001", url)
        for url in ("https://example.com/abs/2612.00001", "https://arxiv.org/list/cs/new", None, "arxiv.org/abs/2612.00001"):
            self.assertIsNone(_arxiv_url_key(url), url)


if __name__ == "__main__":
    unittest.main()
