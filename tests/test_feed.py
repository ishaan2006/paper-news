"""Tests for RSS 2.0 feed generation in scripts/feed.py."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import unittest
from xml.etree import ElementTree as ET

from scripts.feed import render_rss
from scripts.update import split_artifact

EXPECTED = json.loads(Path(__file__).with_name("expected.json").read_text())
ATOM_NS = "{http://www.w3.org/2005/Atom}"


class FeedTests(unittest.TestCase):
    def test_render_rss_expected_internal_and_public(self):
        internal_xml = render_rss(EXPECTED)
        public_doc, _ = split_artifact(copy.deepcopy(EXPECTED))
        public_xml = render_rss(public_doc)

        self.assertEqual(internal_xml, public_xml)
        text = internal_xml.decode("utf-8")
        self.assertTrue(
            text.startswith(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">'
            )
        )

        root = ET.fromstring(internal_xml)
        channel = root.find("channel")
        self.assertIsNotNone(channel)
        self.assertEqual(channel.findtext("title"), "Paper News · Hot & New")
        self.assertEqual(channel.findtext("link"), "https://ishaan2006.github.io/paper-news/")
        atom_link = channel.find(f"{ATOM_NS}link")
        self.assertIsNotNone(atom_link)
        self.assertEqual(atom_link.attrib["href"], "https://ishaan2006.github.io/paper-news/feed.xml")
        self.assertEqual(atom_link.attrib["rel"], "self")
        self.assertEqual(atom_link.attrib["type"], "application/rss+xml")
        self.assertEqual(
            channel.findtext("description"),
            "Research papers gaining attention right now and latest preprint announcements "
            "across arXiv, bioRxiv, medRxiv, OSF, PubMed, SSRN, and Europe PMC.",
        )
        self.assertEqual(channel.findtext("language"), "en")
        self.assertEqual(
            parsedate_to_datetime(channel.findtext("lastBuildDate")),
            datetime(2026, 12, 11, 16, 17, 0, tzinfo=timezone.utc),
        )

        items = channel.findall("item")
        guids = [item.findtext("guid") for item in items]
        self.assertEqual(
            guids,
            [
                "paper-news:2612.00001",
                "paper-news:2612.00008",
                "paper-news:2612.00003",
                "paper-news:2612.00005",
                "paper-news:2612.00002",
                "paper-news:2612.00006",
            ],
        )

        first = items[0]
        self.assertEqual(first.findtext("title"), "Index & Search")
        self.assertEqual(first.findtext("link"), "https://arxiv.org/abs/2612.00001")
        self.assertEqual(first.find("guid").attrib["isPermaLink"], "false")
        self.assertEqual(
            parsedate_to_datetime(first.findtext("pubDate")),
            datetime(2026, 12, 11, 0, 0, 0, tzinfo=timezone.utc),
        )
        first_cats = [c.text for c in first.findall("category")]
        self.assertEqual(first_cats, ["Hot", "New", "Computing", "Math & statistics", "arXiv"])
        first_desc = first.findtext("description")
        self.assertIn("Ada Reed, Sam Xu", first_desc)
        self.assertIn("+18 HF votes, +42 HN pts", first_desc)
        self.assertIn("Announced 2026-12-11", first_desc)
        self.assertIn("A fast index for search.", first_desc)
        self.assertIn("https://arxiv.org/pdf/2612.00001.pdf", first_desc)
        self.assertIn("https://github.com/example/index", first_desc)
        self.assertIn("https://news.ycombinator.com/item?id=9001", first_desc)
        self.assertIn("https://openreview.net/forum?id=abcDEF123", first_desc)

        # 2612.00002 uses submitted_at for pubDate, has Bluesky link, and omits null OpenReview forum.
        fifth = items[4]
        self.assertEqual(
            parsedate_to_datetime(fifth.findtext("pubDate")),
            datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc),
        )
        fifth_desc = fifth.findtext("description")
        self.assertIn(
            "https://bsky.app/profile/did:plc:aaaaaaaaaaaaaaaaaaaaaaaa/post/3aaaaaaaaaab2",
            fifth_desc,
        )
        self.assertNotIn("openreview.net", fifth_desc)

        # 2612.00005 has '<paper>' in title and is in both Hot and New.
        fourth = items[3]
        self.assertEqual(fourth.findtext("title"), "Untallied <paper>")
        self.assertEqual([c.text for c in fourth.findall("category")], ["Hot", "New", "Computing", "arXiv"])

        # 2612.00006 is New-only.
        sixth = items[5]
        self.assertEqual([c.text for c in sixth.findall("category")], ["New", "Math & statistics", "arXiv"])

    def test_hot_hours_24_and_empty_hot_fallback_and_limits(self):
        doc24 = copy.deepcopy(EXPECTED)
        doc24["hot_hours"] = 24
        # 24h order in EXPECTED swaps 2612.00002 and 2612.00003 compared to hot, and omits 2612.00005.
        root = ET.fromstring(render_rss(doc24, base_url="https://example.org/pn", hot_limit=3, new_limit=1))
        channel = root.find("channel")
        self.assertEqual(channel.findtext("link"), "https://example.org/pn")
        self.assertEqual(channel.find(f"{ATOM_NS}link").attrib["href"], "https://example.org/pn/feed.xml")
        guids = [item.findtext("guid") for item in channel.findall("item")]
        self.assertEqual(
            guids,
            [
                "paper-news:2612.00001",
                "paper-news:2612.00008",
                "paper-news:2612.00002",
                "paper-news:2612.00006",
            ],
        )

        # When hot_hours == 6 but views.hot.rows is empty, fall back to views["24h"].rows.
        empty_hot = copy.deepcopy(EXPECTED)
        empty_hot["views"]["hot"]["rows"] = []
        root_fb = ET.fromstring(render_rss(empty_hot, hot_limit=2, new_limit=0))
        self.assertEqual(
            [item.findtext("guid") for item in root_fb.findall("channel/item")],
            ["paper-news:2612.00001", "paper-news:2612.00008"],
        )

    def test_quiet_empty_views(self):
        doc = copy.deepcopy(EXPECTED)
        doc["views"]["hot"]["rows"] = []
        doc["views"]["24h"]["rows"] = []
        doc["views"]["new"]["rows"] = []
        root = ET.fromstring(render_rss(doc))
        self.assertEqual(root.findall("channel/item"), [])

    def test_control_chars_html_escaping_abstract_lobsters_and_unsafe_links(self):
        doc = {
            "schema": 8,
            "generated_at": "2026-12-11T16:17:00Z",
            "source": "archive",
            "hot_hours": 6,
            "aliases": {},
            "papers": {
                "doi:10.1101/2026.12.10.000001": {
                    "title": "Bad\x00 360{\\deg} <Title> & $O(n^2) < \\epsilon$\x7f",
                    "authors": "Alice <A>\x07 & Bob\x1f",
                    "subjects": ["biorxiv:bioinformatics"],
                    "version": 1,
                    "submitted_at": None,
                    "code": "http://github.com/unsafe/http",
                    "hn": None,
                    "lobsters": {"id": "ab12", "points": 9, "comments": 2},
                    "bsky": None,
                    "openreview": None,
                    "s2": None,
                    "abstract": "Abstract\x08---with <script>alert(1)</script> & TeX $a < b$.",
                    "source": "biorxiv",
                    "page": "https://www.biorxiv.org/content/10.1101/2026.12.10.000001v1",
                    "pdf": "javascript:alert(1)",
                    "fields": ["biology"],
                    "venue": "bioRxiv\x0c Preprint",
                    "retracted": False,
                }
            },
            "views": {
                "hot": {
                    "status": "ok",
                    "as_of": "2026-12-11T16:10:00Z",
                    "baseline": "2026-12-11T10:10:00Z",
                    "missing": 0,
                    "rows": [
                        {
                            "id": "doi:10.1101/2026.12.10.000001",
                            "score": 0.6,
                            "gains": {"lobsters": 1},
                            "hf": None,
                        }
                    ],
                    "scales": {"lobsters": 10},
                },
                "24h": {"status": "unavailable", "as_of": None, "baseline": None, "missing": 0, "rows": [], "scales": {}},
                "new": {"feeds": {}, "rows": []},
            },
        }
        raw = render_rss(doc)
        root = ET.fromstring(raw)
        item = root.find("channel/item")
        self.assertIsNotNone(item)
        self.assertEqual(item.findtext("title"), "Bad 360° <Title> & $O(n^2) < \\epsilon$")
        self.assertEqual(
            parsedate_to_datetime(item.findtext("pubDate")),
            datetime(2026, 12, 11, 16, 17, 0, tzinfo=timezone.utc),
        )
        self.assertEqual([c.text for c in item.findall("category")], ["Hot", "Biology", "bioRxiv"])
        desc = item.findtext("description")
        self.assertIn("Alice &lt;A&gt; &amp; Bob", desc)
        self.assertIn("bioRxiv · bioRxiv Preprint", desc)
        self.assertIn("+1 Lobste.rs pt", desc)
        self.assertIn("Abstract—with &lt;script&gt;alert(1)&lt;/script&gt; &amp; TeX $a &lt; b$.", desc)
        self.assertIn("https://lobste.rs/s/ab12", desc)
        self.assertNotIn("javascript:", desc)
        self.assertNotIn("http://github.com", desc)
        for ctrl in ("\x00", "\x07", "\x08", "\x0c", "\x1f", "\x7f"):
            self.assertNotIn(ctrl, raw.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
