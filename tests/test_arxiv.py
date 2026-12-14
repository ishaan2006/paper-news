import datetime as dt
import unittest
from urllib.parse import parse_qs, urlsplit

from scripts.arxiv import fetch_atom, fetch_rss, identity, parse_atom, parse_rss
from test_contract import A, B, C, D, E, F, H, CS, ML, NOW, atom


class ArxivTests(unittest.TestCase):
    def test_identity_wrappers_and_numeric_versions(self):
        self.assertEqual(identity("oai:arXiv.org:2612.00001v10"), ("2612.00001", 10))
        self.assertEqual(identity("arXiv:2612.00001v2"), ("2612.00001", 2))
        self.assertEqual(identity("https://arxiv.org/abs/2601.00123v3"), ("2601.00123", 3))
        self.assertEqual(identity("2612.00001"), ("2612.00001", None))
        for bad in ("0704/0001", "2613.00001", "2612.00001V2",
                    "https://arxiv.org/abs/2612.00001?x=1",
                    "https://arxiv.org:443/abs/2612.00001",
                    "https://evil.example/abs/2612.00001"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                identity(bad)

    def test_supplied_rss_fixture_cross_listing_and_replacement(self):
        cs, cs_papers = parse_rss(CS, "cs", NOW)
        ml, ml_papers = parse_rss(ML, "stat", NOW)
        self.assertEqual(cs["date"], "2026-12-11")
        self.assertEqual(cs["items"], {A: "new", E: "new"})
        self.assertEqual(ml["items"], {A: "cross", F: "cross"})
        self.assertEqual(cs_papers[A]["title"], "Index & Search")
        self.assertEqual(cs_papers[A]["authors"], "Ada Reed, Sam Xu")
        self.assertEqual(cs_papers[D]["version"], 2)  # replacements refresh metadata only
        self.assertNotIn(D, cs["items"])
        self.assertEqual(ml_papers[A]["subjects"], ["stat.ML"])

    def test_subjects_cover_every_archive_shape(self):
        from scripts.arxiv import SUBJECT
        for good in ("cs.LG", "quant-ph", "hep-th", "cond-mat.mes-hall", "physics.optics",
                     "astro-ph.GA", "q-bio.NC", "math-ph", "econ.EM", "eess.SP"):
            self.assertTrue(SUBJECT.fullmatch(good), good)
        for bad in ("I.2.6", "68T05", "cmp-lg", "cs.LG<script>", "biology"):
            self.assertFalse(SUBJECT.fullmatch(bad), bad)

    def test_rss_announcement_types_and_duplicate_membership(self):
        def item(key, kind):
            return f"""<item><title>Paper {key}</title><guid>arXiv:{key}v2</guid>
            <link>https://arxiv.org/abs/{key}</link><category>cs.AI</category>
            <arxiv:announce_type>{kind}</arxiv:announce_type></item>"""
        body = f"""<rss xmlns:arxiv="http://arxiv.org/schemas/atom"><channel>
        <pubDate>Fri, 11 Dec 2026 00:00:00 -0500</pubDate>
        {item(A, "cross")}{item(A, "new")}{item(B, "replace")}
        {item(C, "replace-cross")}{item(D, "absonly")}</channel></rss>"""
        edition, papers = parse_rss(body, "cs", NOW)
        self.assertEqual(edition["items"], {A: "new"})
        self.assertEqual(set(papers), {A, B, C, D})

    def test_rss_rejects_conflicts_dates_types_and_unsafe_xml(self):
        cases = [
            CS.replace("2612.00001</link>", "2612.00002</link>"),
            CS.replace("Fri, 11 Dec 2026 00:00:00 -0500", "Fri, 13 Dec 2026 00:00:00 -0500", 1),
            CS.replace("<arxiv:announce_type>new", "<arxiv:announce_type>NEW"),
            "<rss><channel><item>",
            '<!DOCTYPE rss [<!ENTITY x "x">]><rss><channel/></rss>',
        ]
        for body in cases:
            with self.subTest(body=body[:60]), self.assertRaises(ValueError):
                parse_rss(body, "cs", NOW)

    def test_rss_skips_legacy_item_only(self):
        legacy = """<item><title>Old paper</title><guid>oai:arXiv.org:0704/0001</guid>
        <link>https://arxiv.org/abs/0704/0001</link><category>cs.AI</category>
        <arxiv:announce_type>new</arxiv:announce_type></item>"""
        body = CS.replace("</channel>", legacy + "</channel>")
        edition, papers = parse_rss(body, "cs", NOW)
        self.assertEqual(edition["items"], {A: "new", E: "new"})
        self.assertNotIn("0704/0001", papers)

    def test_atom_matches_reverse_order_and_keeps_every_archive(self):
        papers = parse_atom(atom([B, C, H]), [B, C, H], NOW)
        self.assertEqual(set(papers), {B, C, H})
        self.assertEqual(papers[B]["title"], "Earlier Peak")
        self.assertEqual(papers[B]["version"], 2)
        self.assertEqual(papers[H]["subjects"], ["math.NT"])
        acm_only = parse_atom(atom([H]).replace("math.NT", "I.2.6"), [H], NOW)
        self.assertEqual(acm_only, {})  # no arXiv category: unresolved, never guessed
        self.assertEqual(papers[B]["submitted_at"], "2026-12-03T12:00:00Z")
        partial = parse_atom(atom([B, C]), [B, C, H], NOW)
        self.assertEqual(set(partial), {B, C})

    def test_atom_rejects_unrequested_and_invalid_xml(self):
        with self.assertRaisesRegex(ValueError, "unexpected Atom ID"):
            parse_atom(atom([B, C]), [B], NOW)
        with self.assertRaises(ValueError):
            parse_atom("<feed>", [B], NOW)

    def test_fetches_make_one_encoded_request(self):
        calls = []
        def get(url):
            calls.append(url)
            if url.endswith("/cs"):
                return 200, {}, CS.encode()
            return 200, {}, atom([B, C, H]).encode()
        fetch_rss(get, "cs", NOW)
        parsed = fetch_atom(get, [C, B, H], NOW)
        self.assertEqual(set(parsed), {B, C, H})
        self.assertEqual(len(calls), 2)
        query = parse_qs(urlsplit(calls[1]).query)
        self.assertEqual(query, {"id_list": [",".join(sorted([B, C, H]))], "max_results": ["3"]})
        self.assertIn("%2C", calls[1])

    def test_rss_and_atom_extract_abstract_only_when_present(self):
        rss_body = f"""<rss version="2.0" xmlns:arxiv="http://arxiv.org/schemas/atom"
          xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>
          <pubDate>Fri, 11 Dec 2026 00:00:00 -0500</pubDate>
          <item><title>With Abstract</title><dc:creator>Ada</dc:creator>
            <guid>oai:arXiv.org:{A}v1</guid><link>https://arxiv.org/abs/{A}</link>
            <category>cs.AI</category><arxiv:announce_type>new</arxiv:announce_type>
            <description>arXiv:{A}v1 Announce Type: new
Abstract: First sentence (e.g. Fig. 1). Second sentence! Third sentence.</description></item>
          <item><title>Empty Abstract</title><dc:creator>Bo</dc:creator>
            <guid>oai:arXiv.org:{B}v1</guid><link>https://arxiv.org/abs/{B}</link>
            <category>cs.AI</category><arxiv:announce_type>new</arxiv:announce_type>
            <description>arXiv:{B}v1 Announce Type: new Abstract:   </description></item>
          <item><title>No Description</title><dc:creator>Cal</dc:creator>
            <guid>oai:arXiv.org:{C}v1</guid><link>https://arxiv.org/abs/{C}</link>
            <category>cs.AI</category><arxiv:announce_type>new</arxiv:announce_type></item>
        </channel></rss>"""
        _, rss_papers = parse_rss(rss_body, "cs", NOW)
        self.assertEqual(rss_papers[A]["abstract"], "First sentence (e.g. Fig. 1). Second sentence!")
        self.assertNotIn("abstract", rss_papers[B])
        self.assertNotIn("abstract", rss_papers[C])

        atom_body = f"""<feed xmlns="http://www.w3.org/2005/Atom">
          <entry><id>http://arxiv.org/abs/{A}v1</id><published>2026-12-11T00:00:00Z</published>
            <title>Atom With Summary</title><author><name>Ada</name></author>
            <category term="cs.AI"/>
            <summary>  First &amp; second. Another sentence. End. </summary></entry>
          <entry><id>http://arxiv.org/abs/{B}v1</id><published>2026-12-11T00:00:00Z</published>
            <title>Atom Empty Summary</title><author><name>Bo</name></author>
            <category term="cs.AI"/><summary>   </summary></entry>
        </feed>"""
        atom_papers = parse_atom(atom_body, [A, B], NOW)
        self.assertEqual(atom_papers[A]["abstract"], "First & second. Another sentence.")
        self.assertNotIn("abstract", atom_papers[B])


if __name__ == "__main__":
    unittest.main()
