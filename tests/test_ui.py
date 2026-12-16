"""Offline UI regression tests for site/index.html."""
from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import tempfile
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
from scripts import ranking
from scripts.validation import validate_public

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "site" / "index.html"
LOGO_SVG = ROOT / "site" / "logo.svg"
EXPECTED_JSON = ROOT / "tests" / "expected.json"


def _extract_script(html: str) -> str:
    match = re.search(r"<script>([\s\S]*?)</script>", html)
    if not match:
        raise AssertionError("No <script> block found in site/index.html")
    return match.group(1)


def _schema8_public_fixture() -> dict:
    """Build a minimal valid schema-8 public fixture from expected.json."""
    base = json.loads(EXPECTED_JSON.read_text())
    papers = {}
    for pid, p in base["papers"].items():
        papers[pid] = {
            "title": p["title"],
            "authors": p["authors"],
            "subjects": p["subjects"],
            "version": p["version"],
            "submitted_at": p["submitted_at"],
            "code": p["code"],
            "hn": p["hn"],
            "lobsters": p["lobsters"],
            "bsky": p["bsky"],
            "openreview": {"forum": p["openreview"]["forum"], "venue": p["openreview"]["venue"]} if p["openreview"] else None,
            "s2": {k: v for k, v in p["s2"].items() if k != "checked"} if p["s2"] else None,
            "source": "arxiv",
            "page": f"https://arxiv.org/abs/{pid}",
            "pdf": f"https://arxiv.org/pdf/{pid}.pdf",
            "fields": ["computing"],
            "venue": None,
            "retracted": p["retracted"],
        }
    long_doi = "doi:10.1101/2026.12.13.very.long.doi.suffix.with.punctuation.v2"
    journal_doi = "doi:10.1234/journal.not-classified.2026.12.13"
    med_doi = "doi:10.1101/2026.12.13.medrxiv.trial"
    obsolete_doi = "doi:10.5555/obsolete.preprint"
    aliases = {"2612.00002": journal_doi, obsolete_doi: journal_doi}
    papers[long_doi] = {
        "title": "A long DOI biology paper",
        "authors": "Ada Reed",
        "subjects": ["biorxiv:Plant Biology"],
        "version": None,
        "submitted_at": "2026-12-11T10:00:00Z",
        "code": None, "hn": None, "lobsters": None, "bsky": None, "openreview": None, "s2": None,
        "source": "biorxiv",
        "page": f"https://doi.org/{long_doi[4:]}",
        "pdf": None,
        "fields": ["biology"],
        "venue": None,
        "retracted": False,
    }
    papers[journal_doi] = {
        "title": "An unclassified journal article",
        "authors": "Sam Xu",
        "subjects": [],
        "version": None,
        "submitted_at": "2026-12-11T09:00:00Z",
        "code": None, "hn": None, "lobsters": None, "bsky": None, "openreview": None, "s2": None,
        "source": "crossref",
        "page": f"https://doi.org/{journal_doi[4:]}",
        "pdf": "https://publisher.example/article.pdf",
        "fields": [],
        "venue": "Example Journal",
        "retracted": False,
    }
    papers[med_doi] = {
        "title": "A medRxiv clinical study",
        "authors": "Lin Chen",
        "subjects": ["crossref:Clinical Medicine", "europepmc:Infectious Diseases", "medrxiv:Public and Global Health"],
        "version": None,
        "submitted_at": "2026-12-11T08:00:00Z",
        "code": None, "hn": None, "lobsters": None, "bsky": None, "openreview": None, "s2": None,
        "source": "medrxiv",
        "page": f"https://doi.org/{med_doi[4:]}",
        "pdf": None,
        "fields": ["medicine"],
        "venue": None,
        "retracted": False,
    }
    new_view = copy.deepcopy(base["views"]["new"])
    new_view["feeds"]["biorxiv"] = {
        "status": "ok",
        "date": "2026-12-11",
        "checked_at": "2026-12-11T16:12:00Z",
        "items": {long_doi: "new", med_doi: "new", obsolete_doi: "new"},
        "dates": {long_doi: "2026-12-11", med_doi: "2026-12-11", obsolete_doi: "2026-12-10"},
    }
    new_view["feeds"]["medrxiv"] = {
        "status": "unavailable",
        "date": None,
        "checked_at": None,
        "items": {},
        "dates": {},
    }
    new_view["rows"] = ranking.new_rows(new_view["feeds"], aliases)
    return {
        "schema": 8,
        "generation": "0" * 32,
        "generated_at": base["generated_at"],
        "source": base["source"],
        "hot_hours": base["hot_hours"],
        "weights": base["weights"],
        "aliases": aliases,
        "papers": papers,
        "views": {
            "hot": copy.deepcopy(base["views"]["hot"]),
            "24h": copy.deepcopy(base["views"]["24h"]),
            "new": new_view,
        },
    }


class UiRegressionTests(unittest.TestCase):
    def test_schema8_fixture_satisfies_public_contract(self):
        validate_public(_schema8_public_fixture())
    def test_no_inner_html_or_remote_scripts_fonts_styles(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(forbidden, html, f"Forbidden DOM sink {forbidden} found")
        srcs = re.findall(r"<script\b[^>]*\bsrc\s*=\s*['\"]([^'\"]+)", html, re.IGNORECASE)
        self.assertEqual(srcs, ["vendor/katex/katex.min.js"])  # same-origin vendored KaTeX only
        self.assertTrue((INDEX_HTML.parent / srcs[0]).is_file())
        self.assertIsNone(re.search(r"<link\b[^>]*\brel\s*=\s*['\"]?stylesheet", html, re.IGNORECASE))
        self.assertIsNone(re.search(r"<link\b[^>]*fonts\.", html, re.IGNORECASE))
        style_match = re.search(r"<style>([\s\S]*?)</style>", html)
        self.assertIsNotNone(style_match)
        style = style_match.group(1)
        self.assertNotIn("@import", style.lower())
        self.assertIsNone(re.search(r"url\(\s*['\"]?https?://", style, re.IGNORECASE))

    def test_js_syntax_with_node_if_available(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        script = _extract_script(html)
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as tmp:
            tmp.write(script)
            tmp.flush()
            proc = subprocess.run([node, "--check", tmp.name], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_schema8_ui_validation_hashes_and_aliases(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        html = INDEX_HTML.read_text(encoding="utf-8")
        script = _extract_script(html)
        hook = (
            "globalThis.__ui = { validPaper, validDoc, parseHash, validId, safeHttps, "
            "savedValid, hydrateSaved, sourceName, pageUrl, pdfUrl, inSubject, readSaved, "
            "toggleSave, activeViews, active, "
            "setDoc: d => { doc = d; }, getSaved: () => saved, setSaved: s => { saved = s; } };"
        )
        idx = script.rfind("})();")
        self.assertGreater(idx, 0)
        instrumented = script[:idx] + hook + "\n})();"
        fixture = _schema8_public_fixture()
        runner = r"""
const assert = require('assert');
const fs = require('fs');
const fixture = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const store = new Map();
const noopEl = () => ({
  classList: { add() {}, toggle() {} },
  setAttribute() {},
  getAttribute() { return 'false'; },
  addEventListener() {},
  append() {},
  replaceChildren() {},
  focus() {},
});
globalThis.window = {
  scrollY: 0,
  innerHeight: 800,
  addEventListener() {},
};
globalThis.document = {
  title: '',
  visibilityState: 'hidden',
  querySelector: () => noopEl(),
  createElement: () => noopEl(),
  createTextNode: text => ({ text }),
  addEventListener() {},
};
globalThis.location = { hash: '' };
globalThis.history = { replaceState(_a, _b, url) { globalThis.location.hash = url; } };
globalThis.localStorage = {
  getItem: k => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
};
globalThis.fetch = async () => ({ ok: false, status: 503 });
globalThis.setInterval = () => 0;

eval(fs.readFileSync(process.argv[3], 'utf8'));
const ui = globalThis.__ui;

assert.strictEqual(ui.validDoc(fixture), true, 'Valid schema-8 fixture should pass validDoc');

// Crossref, Europe PMC, general bioRxiv/medRxiv subjects, and [] for unclassified journal
const basePaper = fixture.papers['doi:10.1234/journal.not-classified.2026.12.13'];
assert.strictEqual(ui.validPaper(basePaper), true);
assert.strictEqual(ui.validPaper({ ...basePaper, source: 'crossref', subjects: ['crossref:Computer Science'] }), true);
assert.strictEqual(ui.validPaper({ ...basePaper, source: 'europepmc', subjects: ['europepmc:Clinical Medicine'] }), true);
assert.strictEqual(ui.validPaper({ ...basePaper, source: 'biorxiv', subjects: ['biorxiv:Plant Biology'] }), true);
assert.strictEqual(ui.validPaper({ ...basePaper, source: 'medrxiv', subjects: ['medrxiv:Public and Global Health'] }), true);
assert.strictEqual(ui.validPaper({ ...basePaper, source: 'osf', subjects: ['osf:Psychology'] }), true);
assert.strictEqual(ui.validPaper({ ...basePaper, source: 'pubmed', subjects: ['pubmed:Nature'] }), true);

// Reject empty arXiv subjects, malformed non-arXiv subjects, unsafe URLs, cycles, invalid IDs
assert.strictEqual(ui.validPaper({ ...fixture.papers['2612.00001'], subjects: [] }), false);
assert.strictEqual(ui.validPaper({ ...basePaper, subjects: ['crossref:'] }), false);
assert.strictEqual(ui.validPaper({ ...basePaper, subjects: ['crossref: leading'] }), false);
assert.strictEqual(ui.validPaper({ ...basePaper, page: 'javascript:alert(1)' }), false);
assert.strictEqual(ui.validPaper({ ...basePaper, pdf: 'http://insecure.example/a.pdf' }), false);
assert.strictEqual(ui.validPaper({ ...basePaper, retracted: 'no' }), false);
assert.strictEqual(ui.validPaper({ ...basePaper, lobsters: { id: 'ABC', points: 1, comments: 0 } }), false);

assert.strictEqual(ui.validId('2612.00001'), true);
assert.strictEqual(ui.validId('doi:10.1101/2026.12.13.very.long.doi.v2'), true);
assert.strictEqual(ui.validId('2613.00001'), false);
assert.strictEqual(ui.validId('doi:10.1234/UPPER'), false);

const badUrlDoc = JSON.parse(JSON.stringify(fixture));
badUrlDoc.papers['doi:10.1234/journal.not-classified.2026.12.13'].page = 'javascript:alert(1)';
assert.strictEqual(ui.validDoc(badUrlDoc), false);

const cyclicDoc = JSON.parse(JSON.stringify(fixture));
cyclicDoc.aliases = { '2612.00001': '2612.00002', '2612.00002': '2612.00001' };
assert.strictEqual(ui.validDoc(cyclicDoc), false);

// parseHash checks
for (const hash of ['', '#', '#home']) {
  globalThis.location.hash = hash;
  assert.deepStrictEqual(ui.parseHash(), { view: 'home', subject: '', page: 1 });
}
globalThis.location.hash = '#24h+crossref:Computer%20Science+p2';
assert.deepStrictEqual(ui.parseHash(), { view: '24h', subject: 'crossref:Computer Science', page: 2 });
globalThis.location.hash = '#new+europepmc:Clinical%20Medicine';
assert.deepStrictEqual(ui.parseHash(), { view: 'new', subject: 'europepmc:Clinical Medicine', page: 1 });
globalThis.location.hash = '#hot+biorxiv:Plant%20Biology';
assert.deepStrictEqual(ui.parseHash(), { view: 'hot', subject: 'biorxiv:Plant Biology', page: 1 });
globalThis.location.hash = '#saved+medrxiv:Public%20and%20Global%20Health';
assert.deepStrictEqual(ui.parseHash(), { view: 'saved', subject: 'medrxiv:Public and Global Health', page: 1 });
globalThis.location.hash = '#hot+field:biology';
assert.deepStrictEqual(ui.parseHash(), { view: 'hot', subject: 'field:biology', page: 1 });
globalThis.location.hash = '#hot+javascript:alert(1)';
assert.deepStrictEqual(ui.parseHash(), { view: 'hot', subject: '', page: 1 });

// Legacy Saved snapshot offline + alias rewrite/dedup + Crossref/EuropePMC saved retention
const legacy = {
  id: '2612.00009',
  saved_at: '2026-12-09T10:00:00Z',
  title: 'Legacy Schema 6 Snapshot',
  authors: 'Old Author',
  subjects: ['cs.AI'],
  submitted_at: null,
  code: null,
  discussion: true,
};
assert.strictEqual(ui.savedValid(legacy), true);
assert.strictEqual(ui.sourceName(legacy, legacy.id), 'arXiv');
assert.strictEqual(ui.pageUrl(legacy, legacy.id), 'https://arxiv.org/abs/2612.00009');
assert.strictEqual(ui.pdfUrl(legacy, legacy.id), 'https://arxiv.org/pdf/2612.00009');

const crossrefSaved = {
  id: 'doi:10.1234/journal.not-classified.2026.12.13',
  saved_at: '2026-12-12T10:00:00Z',
  title: 'Journal Article',
  authors: 'Sam Xu',
  subjects: ['crossref:Computer Science', 'europepmc:Clinical Medicine'],
  fields: ['computing', 'medicine'],
  source: 'crossref',
  page: 'https://doi.org/10.1234/journal.not-classified.2026.12.13',
  pdf: null,
  venue: 'Example Journal',
  submitted_at: '2026-12-13T09:00:00Z',
  code: null,
  discussion: false,
};
assert.strictEqual(ui.savedValid(crossrefSaved), true);

ui.setDoc(fixture);
ui.setSaved([
  { ...legacy, id: '2612.00002', saved_at: '2026-12-10T10:00:00Z' },
  crossrefSaved,
  legacy,
]);
ui.hydrateSaved();
const hydrated = ui.getSaved();
assert.deepStrictEqual(hydrated.map(x => x.id), [
  'doi:10.1234/journal.not-classified.2026.12.13',
  '2612.00009',
]);
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            fixture_file = tmp_path / "fixture.json"
            script_file = tmp_path / "ui.js"
            runner_file = tmp_path / "run.js"
            fixture_file.write_text(json.dumps(fixture), encoding="utf-8")
            script_file.write_text(instrumented, encoding="utf-8")
            runner_file.write_text(runner, encoding="utf-8")
            proc = subprocess.run(
                [node, str(runner_file), str(fixture_file), str(script_file)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_author_pages_people_and_following(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        html = INDEX_HTML.read_text(encoding="utf-8")
        script = _extract_script(html)
        hook = (
            "globalThis.__ui = { validPaper, parseHash, hashFor, authorTokens, normName, papersBy, "
            "readFollowing, toggleFollow, isFollowing, getFollowing: () => following, "
            "setDoc: d => { doc = d; }, setFollowing: f => { following = f; }, load };"
        )
        idx = script.rfind("})();")
        self.assertGreater(idx, 0)
        instrumented = script[:idx] + hook + "\n})();"
        fixture = _schema8_public_fixture()
        runner = r"""
const assert = require('assert');
const fs = require('fs');
const fixture = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const store = new Map();
const noopEl = () => ({
  classList: { add() {}, toggle() {} },
  setAttribute() {},
  getAttribute() { return 'false'; },
  addEventListener() {},
  append() {},
  replaceChildren() {},
  focus() {},
});
globalThis.window = {
  scrollY: 0,
  innerHeight: 800,
  addEventListener() {},
};
globalThis.document = {
  title: '',
  visibilityState: 'hidden',
  querySelector: () => noopEl(),
  createElement: () => noopEl(),
  createTextNode: text => ({ text }),
  addEventListener() {},
};
globalThis.location = { hash: '' };
globalThis.history = { replaceState(_a, _b, url) { globalThis.location.hash = url; } };
globalThis.localStorage = {
  getItem: k => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
};
globalThis.fetch = async () => ({ ok: false, status: 503 });
globalThis.setInterval = () => 0;

eval(fs.readFileSync(process.argv[3], 'utf8'));
const ui = globalThis.__ui;
const FOLLOW_KEY = 'paper-news:following:v1';

// people validation: optional key, strict shape
const P = fixture.papers['2612.00001'];
assert.strictEqual(ui.validPaper({ ...P }), true);
assert.strictEqual(ui.validPaper({ ...P, authors: 'A B, C D', people: { ids: ['A5000000001', null], orcid: { A5000000001: '0000-0002-1825-0097' }, institutions: ['MIT'] } }), true);
// 140 code points but 151 UTF-16 units: Python accepts it, so the site must too
assert.strictEqual(ui.validPaper({ ...P, authors: 'A B', people: { ids: [null], orcid: {}, institutions: ['\u{20000}'.repeat(11) + 'a'.repeat(129)] } }), true);
assert.strictEqual(ui.validPaper({ ...P, authors: 'A B', people: { ids: [null], orcid: {}, institutions: ['a'.repeat(151)] } }), false);
assert.strictEqual(ui.validPaper({ ...P, authors: 'A B, C D', people: { ids: ['A5000000001'], orcid: {}, institutions: [] } }), false);
assert.strictEqual(ui.validPaper({ ...P, authors: 'A B, C D', people: { ids: ['B123', null], orcid: {}, institutions: [] } }), false);
assert.strictEqual(ui.validPaper({ ...P, authors: 'A B, C D', people: { ids: ['A5000000001', null], orcid: { A5000000002: '0000-0002-1825-0097' }, institutions: [] } }), false);
assert.strictEqual(ui.validPaper({ ...P, authors: 'A B, C D', people: { ids: ['A5000000001', null], orcid: { A5000000001: 'bad' }, institutions: [] } }), false);
assert.strictEqual(ui.validPaper({ ...P, authors: 'A B, C D', people: { ids: ['A5000000001', null], orcid: {}, institutions: ['a', 'b', 'c', 'd', 'e', 'f'] } }), false);
assert.strictEqual(ui.validPaper({ ...P, authors: 'A B, C D', people: null }), false);

// author token and name normalization
assert.deepStrictEqual(ui.authorTokens('A, :, B'), ['A', ':', 'B']);
assert.deepStrictEqual(ui.authorTokens(''), []);
assert.strictEqual(ui.normName(':'), '');
assert.strictEqual(ui.normName('José Núñez'), 'jose nunez');

// hashes round-trip through parseHash and hashFor
for (const h of ['#author+a:Jane%20Doe+aid:A5012345678', '#author+a:Jane%20Doe', '#inst+i:Google%20DeepMind', '#following']) {
  globalThis.location.hash = h;
  assert.strictEqual(ui.hashFor(ui.parseHash()), h);
}
globalThis.location.hash = '#author+a:Jane%20Doe+aid:X1';
assert.strictEqual(ui.parseHash().aid, undefined);
globalThis.location.hash = '#author';
assert.strictEqual(ui.parseHash().view, 'hot');
globalThis.location.hash = '#author+a:Jane%20Doe+aid:A5012345678';
assert.strictEqual(ui.parseHash().a, 'Jane Doe');
assert.strictEqual(ui.parseHash().aid, 'A5012345678');

// papersBy: OpenAlex ID plus unresolved same-name papers, or exact normalized name
ui.setDoc({ papers: {
  '2612.00001': { authors: 'Jane Doe, Bob Roe', submitted_at: '2026-12-01T00:00:00Z', people: { ids: ['A5000000001', 'A5000000003'], orcid: {}, institutions: [] } },
  '2612.00002': { authors: 'Jane Doe', submitted_at: '2026-12-03T00:00:00Z', people: { ids: ['A5000000002'], orcid: {}, institutions: [] } },
  '2612.00003': { authors: 'Jané Doe, Al Poe', submitted_at: '2026-12-02T00:00:00Z' },
  '2612.00004': { authors: 'Jane Doer', submitted_at: '2026-12-04T00:00:00Z' } } });
assert.deepStrictEqual(ui.papersBy('Jane Doe', 'A5000000001'), ['2612.00003', '2612.00001']);
assert.deepStrictEqual(ui.papersBy('Jane Doe'), ['2612.00002', '2612.00003', '2612.00001']);
assert.deepStrictEqual(ui.papersBy('Jane Do'), []);
// a null slot in a resolved paper still counts as an unresolved same-name author
ui.setDoc({ papers: {
  '2612.00001': { authors: 'Jane Doe', submitted_at: '2026-12-01T00:00:00Z', people: { ids: ['A5000000001'], orcid: {}, institutions: [] } },
  '2612.00005': { authors: 'Jane Doe, Al Poe', submitted_at: '2026-12-05T00:00:00Z', people: { ids: [null, 'A5000000009'], orcid: {}, institutions: [] } } } });
assert.deepStrictEqual(ui.papersBy('Jane Doe', 'A5000000001'), ['2612.00005', '2612.00001']);
ui.setDoc(null); // async load() fails later and renders; keep it on the doc-less path

// following storage: toggle, persist, drop malformed entries on read
ui.readFollowing();
assert.deepStrictEqual(ui.getFollowing(), []);
ui.toggleFollow('Jane Doe', 'A5000000001');
assert.strictEqual(ui.isFollowing('Jane Doe', 'A5000000001'), true);
assert.strictEqual(JSON.parse(store.get(FOLLOW_KEY)).length, 1);
ui.toggleFollow('Jane Doe', 'A5000000001');
assert.strictEqual(ui.isFollowing('Jane Doe', 'A5000000001'), false);
assert.deepStrictEqual(JSON.parse(store.get(FOLLOW_KEY)), []);
store.set(FOLLOW_KEY, JSON.stringify([
  { name: 'X', aid: 'bad', at: '2026-12-01T00:00:00Z' },
  { name: 'Y', aid: null, at: '2026-12-01T00:00:00Z' },
]));
ui.setFollowing([]);
ui.readFollowing();
assert.deepStrictEqual(ui.getFollowing().map(f => f.name), ['Y']);

// refresh revalidates instead of re-downloading, and skips re-parsing an unchanged file
(async () => {
  await new Promise(r => setTimeout(r, 0)); // let the startup load finish
  let parses = 0;
  globalThis.fetch = async (_url, opts) => {
    assert.strictEqual(opts.cache, 'no-cache');
    return { ok: true, status: 200, headers: { get: k => k === 'etag' ? '"v1"' : null }, json: async () => { parses++; return JSON.parse(JSON.stringify(fixture)); } };
  };
  await ui.load();
  await ui.load();
  assert.strictEqual(parses, 1);
})().catch(e => { console.error(e); process.exit(1); });
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            fixture_file = tmp_path / "fixture.json"
            script_file = tmp_path / "ui.js"
            runner_file = tmp_path / "run.js"
            fixture_file.write_text(json.dumps(fixture), encoding="utf-8")
            script_file.write_text(instrumented, encoding="utf-8")
            runner_file.write_text(runner, encoding="utf-8")
            proc = subprocess.run(
                [node, str(runner_file), str(fixture_file), str(script_file)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_logo_svg_and_header_mark(self):
        self.assertTrue(LOGO_SVG.is_file(), "Expected site/logo.svg to exist")
        logo_svg = LOGO_SVG.read_text(encoding="utf-8")
        self.assertIn("<svg", logo_svg)
        self.assertIn('viewBox="0 0 128 128"', logo_svg)
        root = ET.fromstring(logo_svg)
        self.assertTrue(root.tag.endswith("svg"))
        self.assertEqual(root.attrib.get("viewBox"), "0 0 128 128")
        self.assertNotIn("<script", logo_svg.lower())
        self.assertNotIn("javascript:", logo_svg.lower())
        urls = re.findall(r"https?://[^\s\"'<>)]+", logo_svg, re.IGNORECASE)
        self.assertEqual(urls, ["http://www.w3.org/2000/svg"])
        self.assertIn('<clipPath id="pn-disc"><circle', logo_svg)
        self.assertNotIn("<path", logo_svg)

        html = INDEX_HTML.read_text(encoding="utf-8")
        brand_match = re.search(r'<a\b[^>]*\bid=["\']brand["\'][^>]*>([\s\S]*?)</a>', html, re.IGNORECASE)
        self.assertIsNotNone(brand_match, "Expected #brand link in site/index.html")
        brand_inner = brand_match.group(1)
        self.assertIn('<svg class="mark"', brand_inner)
        self.assertIn('<clipPath id="pn-disc"><circle', brand_inner)
        self.assertNotIn("<path", brand_inner)
        for def_id in ("pn-disc", "pn-bg", "pn-accent"):
            self.assertIn(f'id="{def_id}"', brand_inner)
            self.assertIn(f"url(#{def_id})", brand_inner)

    def test_inline_svg_favicon_and_immediate_saved_nav_update(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        head_match = re.search(r"<head>([\s\S]*?)</head>", html, re.IGNORECASE)
        self.assertIsNotNone(head_match)
        head = head_match.group(1)
        icon_match = re.search(
            r'<link\b[^>]*rel=["\']icon["\'][^>]*href=["\'](data:image/svg\+xml,[^"\']+)["\']',
            head,
            re.IGNORECASE,
        )
        self.assertIsNotNone(icon_match, "Expected inline data:image/svg+xml favicon link in <head>")
        icon_uri = icon_match.group(1)
        self.assertIn("%23ff6600", icon_uri.lower())
        icon_svg = urllib.parse.unquote(icon_uri.split(",", 1)[1])
        icon_root = ET.fromstring(icon_svg)
        self.assertTrue(icon_root.tag.endswith("svg"))
        self.assertEqual(icon_root.attrib.get("viewBox"), "0 0 32 32")
        self.assertIn("<polyline", icon_svg)
        self.assertIn("<circle", icon_svg)
        self.assertIn("#ff6600", icon_svg.lower())
        self.assertNotIn("<path", icon_svg)
        self.assertNotIn("<script", icon_svg.lower())

        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        script = _extract_script(html)
        hook = (
            "globalThis.__ui = { toggleSave, activeViews, active, "
            "setDoc: d => { doc = d; }, getSaved: () => saved, setSaved: s => { saved = s; } };"
        )
        idx = script.rfind("})();")
        self.assertGreater(idx, 0)
        instrumented = script[:idx] + hook + "\n})();"
        fixture = _schema8_public_fixture()
        runner = r"""
const assert = require('assert');
const fs = require('fs');
const fixture = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const store = new Map();
const makeEl = tag => {
  const attrs = {};
  const node = {
    tagName: tag,
    textContent: '',
    href: '',
    children: [],
    classList: { add() {}, toggle() {} },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] ?? 'false'; },
    addEventListener() {},
    append(...items) { node.children.push(...items); },
    replaceChildren(...items) { node.children = [...items]; },
    focus() {},
  };
  return node;
};
const elements = new Map([
  ['#views', makeEl('nav')],
  ['#subjects', makeEl('nav')],
  ['#results', makeEl('ol')],
  ['#controls', makeEl('div')],
  ['#notice', makeEl('div')],
  ['#intro', makeEl('p')],
  ['#stamp', makeEl('span')],
  ['#results-heading', makeEl('h1')],
  ['#brand', makeEl('a')],
]);
globalThis.window = { scrollY: 0, innerHeight: 800, addEventListener() {} };
globalThis.document = {
  title: '',
  visibilityState: 'hidden',
  querySelector: sel => elements.get(sel) || makeEl('div'),
  createElement: tag => makeEl(tag),
  createTextNode: text => ({ textContent: String(text) }),
  addEventListener() {},
};
globalThis.location = { hash: '#hot' };
globalThis.history = { replaceState(_a, _b, url) { globalThis.location.hash = url; } };
globalThis.localStorage = {
  getItem: k => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
};
globalThis.fetch = async () => ({ ok: false, status: 503 });
globalThis.setInterval = () => 0;

eval(fs.readFileSync(process.argv[3], 'utf8'));
const ui = globalThis.__ui;
ui.setDoc(fixture);
ui.setSaved([]);
const viewsNav = elements.get('#views');
const paperId = '2612.00001';
const paper = fixture.papers[paperId];

for (const viewHash of ['#hot', '#24h', '#new']) {
  globalThis.location.hash = viewHash;
  ui.activeViews(ui.active());
  assert.ok(viewsNav.children.some(a => a.textContent === 'Saved (0)'), `${viewHash} initial Saved (0)`);
  const btn = makeEl('button');
  ui.toggleSave(paperId, paper, btn);
  assert.strictEqual(btn.textContent, 'Saved');
  assert.strictEqual(btn.getAttribute('aria-pressed'), 'true');
  assert.ok(viewsNav.children.some(a => a.textContent === 'Saved (1)'), `${viewHash} immediate Saved (1)`);
  ui.toggleSave(paperId, paper, btn);
  assert.strictEqual(btn.textContent, 'Save');
  assert.strictEqual(btn.getAttribute('aria-pressed'), 'false');
  assert.ok(viewsNav.children.some(a => a.textContent === 'Saved (0)'), `${viewHash} immediate Saved (0)`);
}
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            fixture_file = tmp_path / "fixture.json"
            script_file = tmp_path / "ui.js"
            runner_file = tmp_path / "run.js"
            fixture_file.write_text(json.dumps(fixture), encoding="utf-8")
            script_file.write_text(instrumented, encoding="utf-8")
            runner_file.write_text(runner, encoding="utf-8")
            proc = subprocess.run(
                [node, str(runner_file), str(fixture_file), str(script_file)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_cs_and_tech_filter_row_and_subject_matching(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn(".category-trigger{min-height:44px", html)

        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        script = _extract_script(html)
        hook = (
            "globalThis.__ui = { CS_TOPICS, FOCUS_TOPICS, SUBJECTS, FIELDS, inSubject, matchFocus, parseHash, "
            "renderSubjects, active, setDoc: d => { doc = d; } };"
        )
        idx = script.rfind("})();")
        self.assertGreater(idx, 0)
        instrumented = script[:idx] + hook + "\n})();"
        fixture = _schema8_public_fixture()
        runner = r"""
const assert = require('assert');
const fs = require('fs');
const fixture = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const store = new Map();
const makeEl = tag => {
  const attrs = {};
  const classes = new Set();
  const node = {
    tagName: tag,
    className: '',
    textContent: '',
    href: '',
    value: '',
    selected: false,
    children: [],
    classList: {
      add(c) { classes.add(c); },
      contains(c) { return classes.has(c); },
      toggle(c, force) {
        if (force === undefined) {
          if (classes.has(c)) classes.delete(c); else classes.add(c);
        } else if (force) {
          classes.add(c);
        } else {
          classes.delete(c);
        }
      },
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] ?? null; },
    addEventListener() {},
    append(...items) { node.children.push(...items); },
    replaceChildren(...items) { node.children = [...items]; },
    focus() {},
  };
  return node;
};
const elements = new Map([
  ['#views', makeEl('nav')],
  ['#subjects', makeEl('nav')],
  ['#results', makeEl('ol')],
  ['#controls', makeEl('div')],
  ['#notice', makeEl('div')],
  ['#intro', makeEl('p')],
  ['#stamp', makeEl('span')],
  ['#results-heading', makeEl('h1')],
  ['#brand', makeEl('a')],
]);
globalThis.window = { scrollY: 0, innerHeight: 800, addEventListener() {} };
globalThis.document = {
  title: '',
  visibilityState: 'hidden',
  querySelector: sel => elements.get(sel) || makeEl('div'),
  createElement: tag => makeEl(tag),
  createTextNode: text => ({ textContent: String(text) }),
  addEventListener() {},
};
globalThis.location = { hash: '#hot' };
globalThis.history = { replaceState(_a, _b, url) { globalThis.location.hash = url; } };
globalThis.localStorage = {
  getItem: k => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
};
globalThis.fetch = async () => ({ ok: false, status: 503 });
globalThis.setInterval = () => 0;

eval(fs.readFileSync(process.argv[3], 'utf8'));
const ui = globalThis.__ui;
ui.setDoc(fixture);

assert.deepStrictEqual(ui.CS_TOPICS, [
  ['CS', 'cs'],
  ['AI', 'cs.AI'],
  ['ML', 'cs.LG'],
  ['Cyber', 'cs.CR'],
  ['NLP', 'cs.CL'],
  ['Vision', 'cs.CV'],
  ['Robotics', 'cs.RO'],
  ['Software', 'cs.SE'],
  ['Systems', 'cs.DC'],
  ['Agents', 'cs.MA'],
  ['Graphics', 'cs.GR'],
]);
assert.deepStrictEqual(ui.FOCUS_TOPICS, [
  ['ML Interp', 'interp'],
  ['Neurobio', 'neuro'],
]);
assert.deepStrictEqual(ui.SUBJECTS, [
  ['Math', 'math'],
  ['Stats', 'stat'],
  ['Quantum', 'quant-ph'],
  ['Astro', 'astro-ph'],
  ['Bio', 'q-bio'],
]);

// inSubject matching for cs (any cs.*) and cs.CR (Cyber)
assert.strictEqual(ui.inSubject({ subjects: ['cs'] }, 'cs'), true);
assert.strictEqual(ui.inSubject({ subjects: ['cs.AI'] }, 'cs'), true);
assert.strictEqual(ui.inSubject({ subjects: ['cs.LG'] }, 'cs'), true);
assert.strictEqual(ui.inSubject({ subjects: ['cs.CR'] }, 'cs'), true);
assert.strictEqual(ui.inSubject({ subjects: ['math.OC', 'cs.RO'] }, 'cs'), true);
assert.strictEqual(ui.inSubject({ subjects: ['math.ST'] }, 'cs'), false);
assert.strictEqual(ui.inSubject({ subjects: ['stat.ML'] }, 'cs'), false);

assert.strictEqual(ui.inSubject({ subjects: ['cs.CR'] }, 'cs.CR'), true);
assert.strictEqual(ui.inSubject({ subjects: ['cs.AI', 'cs.CR'] }, 'cs.CR'), true);
assert.strictEqual(ui.inSubject({ subjects: ['cs.AI'] }, 'cs.CR'), false);
assert.strictEqual(ui.inSubject({ subjects: ['cs'] }, 'cs.CR'), false);
assert.strictEqual(ui.inSubject({ subjects: ['cs.LG'] }, 'cs.LG'), true);
assert.strictEqual(ui.inSubject({ subjects: ['stat.ML'] }, 'cs.LG'), false);

// parseHash for CS, ML, Cyber
globalThis.location.hash = '#hot+cs';
assert.deepStrictEqual(ui.parseHash(), { view: 'hot', subject: 'cs', page: 1 });
globalThis.location.hash = '#hot+cs.LG';
assert.deepStrictEqual(ui.parseHash(), { view: 'hot', subject: 'cs.LG', page: 1 });
globalThis.location.hash = '#hot+cs.CR';
assert.deepStrictEqual(ui.parseHash(), { view: 'hot', subject: 'cs.CR', page: 1 });

// Category groups retain existing filter codes and select the current hash.
const subjectsNav = elements.get('#subjects');
for (const [hash, expectedActiveLabel] of [
  ['#hot', 'All categories'],
  ['#hot+field%3Aphysics', 'Physics'],
  ['#hot+q-fin.TR', 'q-fin.TR'],
  ['#hot+cs', 'CS'],
  ['#hot+cs.LG', 'ML'],
  ['#hot+cs.CR', 'Cyber'],
  ['#hot+focus%3Ainterp', 'ML Interp'],
  ['#hot+focus%3Aneuro', 'Neurobio'],
  ['#hot+focus%3Aqml', 'Quantum ML'],
  ['#hot+focus%3Aqsecurity', 'Quantum Cybersecurity'],
]) {
  globalThis.location.hash = hash;
  ui.renderSubjects(ui.active());
  const picker = subjectsNav.children[0];
  assert.strictEqual(picker.tagName, 'details');
  const [trigger,panel] = picker.children;
  assert.strictEqual(trigger.textContent,expectedActiveLabel);
  const groups = panel.children[1].children;
  assert.deepStrictEqual(groups.slice(1,5).map(g => g.children[0].textContent), ['Specialties', 'Fields', 'CS & Tech', 'Subjects']);
  const options = groups.flatMap(g => g.children).filter(o=>o.tagName==='button');
  assert.strictEqual(new Set(options.map(o => o.value)).size, options.length);
  assert.deepStrictEqual(options.filter(o => o.getAttribute('aria-pressed')==='true').map(o => o.textContent), [expectedActiveLabel]);
}
assert.ok(ui.inSubject({title:'Quantum machine learning'},'focus:qml'));
assert.ok(ui.inSubject({subjects:['quant-ph','cs.LG']},'focus:qml'));
assert.ok(ui.inSubject({title:'Post-quantum signatures'},'focus:qsecurity'));
assert.ok(ui.inSubject({title:'QKD protocols'},'focus:qsecurity'));
assert.ok(!ui.inSubject({title:'Parameterized quantum circuits (PQC)'},'focus:qsecurity'));
assert.ok(!ui.inSubject({title:'Quantum gravity'},'focus:qml'));
assert.ok(!ui.inSubject({title:'Quantum gravity'},'focus:qsecurity'));
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            fixture_file = tmp_path / "fixture.json"
            script_file = tmp_path / "ui.js"
            runner_file = tmp_path / "run.js"
            fixture_file.write_text(json.dumps(fixture), encoding="utf-8")
            script_file.write_text(instrumented, encoding="utf-8")
            runner_file.write_text(runner, encoding="utf-8")
            proc = subprocess.run(
                [node, str(runner_file), str(fixture_file), str(script_file)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_append_paper_links_separator(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        html = INDEX_HTML.read_text(encoding="utf-8")
        script = _extract_script(html)
        hook = (
            "globalThis.__ui = { appendPaperLinks, paperRow, mathText, feedStamp, "
            "setDoc: d => { doc = d; }, setSaved: s => { saved = s; } };"
        )
        idx = script.rfind("})();")
        self.assertGreater(idx, 0)
        instrumented = script[:idx] + hook + "\n})();"
        fixture = _schema8_public_fixture()
        runner = r"""
const assert = require('assert');
const fs = require('fs');
const fixture = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const store = new Map();
const makeEl = tag => {
  const attrs = {};
  const classes = new Set();
  const node = {
    tagName: tag,
    className: '',
    textContent: '',
    href: '',
    children: [],
    get childNodes() { return node.children; },
    get firstChild() { return node.children[0] || null; },
    classList: {
      add(c) { classes.add(c); },
      contains(c) { return classes.has(c); },
      toggle(c, force) {
        if (force === undefined) {
          if (classes.has(c)) classes.delete(c); else classes.add(c);
        } else if (force) {
          classes.add(c);
        } else {
          classes.delete(c);
        }
      },
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] ?? null; },
    addEventListener() {},
    append(...items) {
      for (const item of items) {
        node.children.push(typeof item === 'string' ? { textContent: item } : item);
      }
    },
    replaceChildren(...items) { node.children = [...items]; },
    focus() {},
  };
  return node;
};
const elements = new Map([
  ['#views', makeEl('nav')],
  ['#subjects', makeEl('nav')],
  ['#results', makeEl('ol')],
  ['#controls', makeEl('div')],
  ['#notice', makeEl('div')],
  ['#intro', makeEl('p')],
  ['#stamp', makeEl('span')],
  ['#results-heading', makeEl('h1')],
  ['#brand', makeEl('a')],
]);
globalThis.window = { scrollY: 0, innerHeight: 800, addEventListener() {} };
globalThis.document = {
  title: '',
  visibilityState: 'hidden',
  querySelector: sel => elements.get(sel) || makeEl('div'),
  createElement: tag => makeEl(tag),
  createTextNode: text => ({ nodeType: 3, textContent: String(text) }),
  addEventListener() {},
};
globalThis.location = { hash: '#hot' };
globalThis.history = { replaceState(_a, _b, url) { globalThis.location.hash = url; } };
globalThis.localStorage = {
  getItem: k => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
};
globalThis.fetch = async () => ({ ok: false, status: 503 });
globalThis.setInterval = () => 0;

eval(fs.readFileSync(process.argv[3], 'utf8'));
const ui = globalThis.__ui;
ui.setDoc(fixture);
ui.setSaved([]);

const textOf = node => {
  if (!node) return '';
  if (node.children && node.children.length) return node.children.map(textOf).join('');
  return node.textContent || '';
};

const arxivId = '2612.00001';
const arxivPaper = fixture.papers[arxivId];

// Prior stats node + PDF + source link
const withPrior = makeEl('p');
withPrior.append(document.createTextNode('78 total'));
ui.appendPaperLinks(withPrior, arxivPaper, arxivId);
assert.strictEqual(textOf(withPrior), '78 total · PDF · arXiv');

// Prior stats node + page only (no PDF)
const bioId = 'doi:10.1101/2026.12.13.very.long.doi.suffix.with.punctuation.v2';
const withPriorPageOnly = makeEl('p');
withPriorPageOnly.append(document.createTextNode('Announced 11 Dec 2026'));
ui.appendPaperLinks(withPriorPageOnly, fixture.papers[bioId], bioId);
assert.strictEqual(textOf(withPriorPageOnly), 'Announced 11 Dec 2026 · bioRxiv');

// Prior stats node + PDF only (no page)
const withPriorPdfOnly = makeEl('p');
withPriorPdfOnly.append(document.createTextNode('78 total'));
ui.appendPaperLinks(withPriorPdfOnly, { source: 'crossref', pdf: 'https://example.com/a.pdf', page: null }, 'doi:10.1234/x');
assert.strictEqual(textOf(withPriorPdfOnly), '78 total · PDF');

// Empty container should not start with a separator
const emptyStats = makeEl('p');
ui.appendPaperLinks(emptyStats, arxivPaper, arxivId);
assert.strictEqual(textOf(emptyStats), 'PDF · arXiv');

// End-to-end paperRow stats line in hot and new views
const hotRow = fixture.views.hot.rows.find(r => r.id === arxivId);
const hotLi = ui.paperRow(arxivId, hotRow, 'rank', 1, { view: 'hot', subject: '', page: 1 });
const hotStats = hotLi.children[1].children.find(c => c.className === 'paper-stats');
assert.ok(textOf(hotStats).includes('in 6h · 41 total · +42 HN pts · PDF · arXiv'), `Unexpected hot stats: ${textOf(hotStats)}`);

// Inline TeX titles render as text plus sup/sub elements, never raw markup
const tex = t => ui.mathText(t).map(n => typeof n === 'string' ? n : `<${n.tagName}>${n.textContent}</${n.tagName}>`).join('');
assert.strictEqual(tex('$\\G^2 + \\Prob(X)$'), 'G<sup>2</sup> + Prob(X)');
assert.strictEqual(tex('\\textbf{\\textsc{Model}} and F{\\i}rat'), 'Model and Fırat');
assert.strictEqual(tex('See \\cite[Section~7]{MN} for {\\pounds}5.'), 'See [MN, Section 7] for £5.');
assert.strictEqual(tex('\\texorpdfstring{$E_{x}$}{Energy}'), 'Energy');
assert.strictEqual(tex('\\textsc{Max-$d$-Clique}'), 'Max-d-Clique');
assert.strictEqual(tex('Probability $\\Pr(Q…'), 'Probability Pr(Q…');
const katex = require(process.argv[4]);
globalThis.katex = { render: (m, n, opts) => { n.textContent = katex.renderToString(m, opts); } };
const rendered = tex('$\\G^2 + \\Prob(X)$');
assert.ok(rendered.includes('<msup>') && rendered.includes('>G<') && rendered.includes('>P<'), rendered);
assert.ok(tex('\\begin{equation*}x^2\\end{equation*}').includes('<msup>'));
delete globalThis.katex;
assert.strictEqual(tex('360{\\deg}-JEPA'), '360°-JEPA');
assert.strictEqual(tex('90^{\\circ} and 45\\degree'), '90° and 45°');
assert.strictEqual(tex('Schr\\"odinger---Erd\\H{o}s \\& {\\alpha}'), 'Schrödinger—Erdős & α');
assert.strictEqual(tex('\\emph{Test} \\(x^2\\) \\[y_1\\] $$\\beta$$'), 'Test x<sup>2</sup> y<sub>1</sub> β');
assert.strictEqual(tex('C++ --help {α} \\unknown'), 'C++ --help {α} \\unknown');
assert.strictEqual(tex('$A^2$-R1: Aesthetics'), 'A<sup>2</sup>-R1: Aesthetics');
assert.strictEqual(tex('X$^{2}$-Gaussian'), 'X<sup>2</sup>-Gaussian');
assert.strictEqual(tex('Ly$α$ of the $z=4.7$ quasar'), 'Lyα of the z=4.7 quasar');
assert.strictEqual(tex('$\\mathcal{O}(n_{\\rm eff}\\log n)$ and $\\alpha$'), 'O(n<sub>eff</sub>log n) and α');
assert.strictEqual(tex('A $5 million model'), 'A $5 million model');
assert.strictEqual(tex('<b>plain</b>'), '<b>plain</b>');

const newLi = ui.paperRow(arxivId, { id: arxivId, date: '2026-12-11', kind: 'new' }, 'new', 1, { view: 'new', subject: '', page: 1 });
const newStats = newLi.children[1].children.find(c => c.className === 'paper-stats');
assert.ok(textOf(newStats).includes('Announced 11 Dec 2026 · PDF · arXiv'), `Unexpected new stats: ${textOf(newStats)}`);

const savedS2 = fixture.papers[arxivId].s2;
fixture.papers[arxivId].s2 = null;
fixture.papers[arxivId].openalex_citations = 0;
const oaLi = ui.paperRow(arxivId, hotRow, 'rank', 1, { view: 'hot', subject: '', page: 1 });
assert.ok(textOf(oaLi).includes('OpenAlex · 0 citations'));
fixture.papers[arxivId].s2 = savedS2;
delete fixture.papers[arxivId].openalex_citations;

// New-view header: concise dates, problems flagged, details in the tooltip
const [stampShort, stampFull] = ui.feedStamp({
  cs: { status: 'ok', date: '2026-12-12' },
  biorxiv: { status: 'ok', date: '2026-12-13', checked_at: '2026-12-13T23:44:00Z' },
  europepmc: { status: 'quiet', date: null },
  osf: { status: 'carried', date: '2026-12-11' },
  pubmed: { status: 'unavailable', date: null },
});
assert.strictEqual(stampShort.replace(/\u00a0/g, '~'), 'Latest: arXiv~12~Dec · bioRxiv~13~Dec · OSF~11~Dec (carried) · PubMed (unavailable)');
assert.ok(stampFull.includes('bioRxiv ok · 13 Dec 2026 · checked 13 Dec 2026, 23:44 UTC'), stampFull);
assert.ok(stampFull.includes('Europe PMC quiet · no edition'), stampFull);
assert.strictEqual(ui.feedStamp({ cs: { status: 'quiet', date: null } })[0], 'No announcement yet');

// Author math renders, and truncation never splits a $...$ span into raw TeX
const prefix = 'X'.repeat(110) + ', The ';
fixture.papers[arxivId].authors = prefix + '$A^2$ Collaboration, B. Person';
const authLi = ui.paperRow(arxivId, hotRow, 'rank', 1, { view: 'hot', subject: '', page: 1 });
const find = (n, pred) => !n ? null : pred(n) ? n : (n.children || []).map(c => find(c, pred)).find(Boolean) || null;
const shortSpan = find(authLi, n => n.className === 'authors');
const fullSpan = find(authLi, n => n.className === 'authors hidden');
// Short view cuts on whole author names (authorNodes), so the 3rd name that would overflow 117 chars is dropped.
assert.strictEqual(textOf(shortSpan), 'X'.repeat(110) + '…');
assert.ok(find(fullSpan, n => n.tagName === 'sup'), 'full author list should render $A^2$');
assert.ok(!textOf(fullSpan).includes('$'), textOf(fullSpan));
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            fixture_file = tmp_path / "fixture.json"
            script_file = tmp_path / "ui.js"
            runner_file = tmp_path / "run.js"
            fixture_file.write_text(json.dumps(fixture), encoding="utf-8")
            script_file.write_text(instrumented, encoding="utf-8")
            runner_file.write_text(runner, encoding="utf-8")
            proc = subprocess.run(
                [node, str(runner_file), str(fixture_file), str(script_file), str(ROOT / "site/vendor/katex/katex.min.js")],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_og_image_head_metadata_rss_and_dark_mode(self):
        og_image = ROOT / "site" / "og-image.png"
        self.assertTrue(og_image.is_file(), "Expected site/og-image.png to exist")
        data = og_image.read_bytes()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"), "Expected valid PNG signature")
        self.assertEqual(data[12:16], b"IHDR")
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        self.assertEqual((width, height), (1200, 630))

        html = INDEX_HTML.read_text(encoding="utf-8")
        head_match = re.search(r"<head>([\s\S]*?)</head>", html, re.IGNORECASE)
        self.assertIsNotNone(head_match)
        head = head_match.group(1)

        for snippet in (
            'rel="alternate" type="application/rss+xml" title="Paper News RSS" href="./feed.xml"',
            'name="description"',
            'name="theme-color" content="#ff6600"',
            'property="og:type" content="website"',
            'property="og:site_name" content="Paper News"',
            'property="og:title" content="Paper News"',
            'property="og:description"',
            'property="og:url" content="https://ishaan2006.github.io/paper-news/"',
            'property="og:image" content="https://ishaan2006.github.io/paper-news/og-image.png"',
            'property="og:image:width" content="1200"',
            'property="og:image:height" content="630"',
            'property="og:image:alt"',
            'name="twitter:card" content="summary_large_image"',
            'name="twitter:title" content="Paper News"',
            'name="twitter:description"',
            'name="twitter:image" content="https://ishaan2006.github.io/paper-news/og-image.png"',
        ):
            self.assertIn(snippet, head)

        self.assertIn('<a href="./feed.xml">RSS feed</a>', html)

        style_match = re.search(r"<style>([\s\S]*?)</style>", html)
        self.assertIsNotNone(style_match)
        style = style_match.group(1)
        self.assertIn("color-scheme:light dark", style)
        self.assertIn("@media(prefers-color-scheme:dark)", style)
        for token in ("--outer:#11110f", "--page:#181816", "--ink:#ecece6", "--vote:#ff944d", "--focus:#7ab8ff", "--card:#22221f"):
            self.assertIn(token, style)

    def test_search_abstract_week_export_and_shortcuts(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        html = INDEX_HTML.read_text(encoding="utf-8")
        script = _extract_script(html)
        hook = (
            "globalThis.__ui = { VIEWS, validPaper, validDoc, savedValid, parseHash, hashFor, "
            "matchesQuery, paperRow, render, toggleSave, toBibtex, toLinksList, handleKeydown, active, "
            "setDoc: d => { doc = d; }, getSaved: () => saved, setSaved: s => { saved = s; } };"
        )
        idx = script.rfind("})();")
        self.assertGreater(idx, 0)
        instrumented = script[:idx] + hook + "\n})();"
        fixture = _schema8_public_fixture()
        runner = r"""
const assert = require('assert');
const fs = require('fs');
const fixture = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const store = new Map();

const makeEl = tag => {
  const attrs = {};
  const classes = new Set();
  const listeners = new Map();
  const node = {
    tagName: tag,
    id: '',
    get className() { return [...classes].join(' '); },
    set className(v) {
      classes.clear();
      String(v || '').split(/\s+/).filter(Boolean).forEach(c => classes.add(c));
    },
    textContent: '',
    href: '',
    value: '',
    type: '',
    selected: false,
    children: [],
    parentNode: null,
    scrolled: null,
    focused: false,
    blurred: false,
    clicked: 0,
    get childNodes() { return node.children; },
    get firstChild() { return node.children[0] || null; },
    classList: {
      add(...cs) { cs.forEach(c => classes.add(c)); },
      contains(c) { return classes.has(c); },
      toggle(c, force) {
        if (force === undefined) {
          if (classes.has(c)) classes.delete(c); else classes.add(c);
        } else if (force) {
          classes.add(c);
        } else {
          classes.delete(c);
        }
      },
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] ?? null; },
    addEventListener(ev, fn) {
      if (!listeners.has(ev)) listeners.set(ev, []);
      listeners.get(ev).push(fn);
    },
    dispatchEvent(ev) {
      for (const fn of (listeners.get(ev.type) || [])) fn(ev);
    },
    click() {
      node.clicked += 1;
      node.dispatchEvent({ type: 'click', target: node, preventDefault() {} });
    },
    append(...items) {
      for (const item of items) {
        const child = typeof item === 'string' ? { textContent: item } : item;
        if (child && typeof child === 'object') child.parentNode = node;
        node.children.push(child);
      }
    },
    appendChild(item) { node.append(item); return item; },
    remove() {},
    replaceChildren(...items) {
      node.children = [];
      node.append(...items);
    },
    focus() { node.focused = true; globalThis.document.activeElement = node; },
    blur() { node.blurred = true; if (globalThis.document.activeElement === node) globalThis.document.activeElement = null; },
    scrollIntoView(opts) { node.scrolled = opts; },
    querySelector(sel) {
      const cls = sel.startsWith('.') ? sel.slice(1) : null;
      const find = n => {
        if (!n || typeof n !== 'object') return null;
        if (sel === '.paper-title a' && n.tagName === 'a' && n.parentNode && n.parentNode.className === 'paper-title') return n;
        if (cls && ((n.className || '').split(/\s+/).includes(cls) || n.classList?.contains?.(cls))) return n;
        for (const c of (n.children || [])) {
          const hit = find(c);
          if (hit) return hit;
        }
        return null;
      };
      return find(node);
    },
  };
  return node;
};

const shortcutHelp = makeEl('div');
shortcutHelp.classList.add('hidden');
const searchInput = makeEl('input');
searchInput.id = 'search';
const searchClear = makeEl('button');
searchClear.classList.add('hidden');
const savedActions = makeEl('div');
savedActions.classList.add('hidden');

const elements = new Map([
  ['#views', makeEl('nav')],
  ['#subjects', makeEl('nav')],
  ['#results', makeEl('ol')],
  ['#controls', makeEl('div')],
  ['#notice', makeEl('div')],
  ['#intro', makeEl('p')],
  ['#stamp', makeEl('span')],
  ['#results-heading', makeEl('h1')],
  ['#brand', makeEl('a')],
  ['#search', searchInput],
  ['#search-clear', searchClear],
  ['#saved-actions', savedActions],
  ['#shortcut-help', shortcutHelp],
  ['#shortcut-close', makeEl('button')],
]);

const docListeners = new Map();
globalThis.window = { scrollY: 0, innerHeight: 800, addEventListener() {} };
globalThis.document = {
  title: '',
  visibilityState: 'hidden',
  activeElement: null,
  body: makeEl('body'),
  querySelector: sel => elements.get(sel) || makeEl('div'),
  querySelectorAll: sel => sel === '#results .paper' ? elements.get('#results').children : [],
  createElement: tag => makeEl(tag),
  createTextNode: text => ({ nodeType: 3, textContent: String(text) }),
  addEventListener(ev, fn) {
    if (!docListeners.has(ev)) docListeners.set(ev, []);
    docListeners.get(ev).push(fn);
  },
};
globalThis.location = { hash: '#hot' };
globalThis.history = { replaceState(_a, _b, url) { globalThis.location.hash = url; } };
globalThis.localStorage = {
  getItem: k => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
};
globalThis.fetch = async () => ({ ok: false, status: 503 });
globalThis.setInterval = () => 0;

eval(fs.readFileSync(process.argv[3], 'utf8'));
const ui = globalThis.__ui;

const textOf = node => {
  if (!node) return '';
  if (node.children && node.children.length) return node.children.map(textOf).join('');
  return node.textContent || '';
};
const find = (n, pred) => !n ? null : pred(n) ? n : (n.children || []).map(c => find(c, pred)).find(Boolean) || null;

// 1. Abstract validation and More/Less toggle
const p1Id = '2612.00001';
const p2Id = 'doi:10.1101/2026.12.13.very.long.doi.suffix.with.punctuation.v2';
const docCopy = JSON.parse(JSON.stringify(fixture));
docCopy.papers[p1Id].s2 = null;
docCopy.papers[p1Id].abstract = 'We study $A^2$ retrieval over large corpora.';
docCopy.papers[p2Id].s2 = { url: null, citations: 10, influential: 2, tldr: 'Short TLDR summary' };
docCopy.papers[p2Id].abstract = 'Should stay hidden when TLDR exists.';

assert.strictEqual(ui.validPaper(docCopy.papers[p1Id]), true);
assert.strictEqual(ui.validPaper({ ...docCopy.papers[p1Id], abstract: 'x'.repeat(401) }), false);
assert.strictEqual(ui.savedValid({
  id: p1Id, saved_at: '2026-12-13T10:00:00Z', title: 'T', authors: null,
  abstract: 'Snippet', subjects: ['cs.IR'], submitted_at: null, code: null, discussion: false,
}), true);
assert.strictEqual(ui.savedValid({
  id: p1Id, saved_at: '2026-12-13T10:00:00Z', title: 'T', authors: null,
  abstract: 'x'.repeat(401), subjects: ['cs.IR'], submitted_at: null, code: null, discussion: false,
}), false);

ui.setDoc(docCopy);
ui.setSaved([]);

const rowNoTldr = ui.paperRow(p1Id, docCopy.views.hot.rows.find(r => r.id === p1Id), 'rank', 1, { view: 'hot', subject: '', page: 1 });
const moreBtn = find(rowNoTldr, n => n.className === 'more-btn');
const absP = find(rowNoTldr, n => n.classList?.contains('paper-abstract'));
assert.ok(moreBtn, 'Expected .more-btn when paper has abstract and no TLDR');
assert.strictEqual(moreBtn.textContent, 'More');
assert.strictEqual(moreBtn.getAttribute('aria-expanded'), 'false');
assert.strictEqual(moreBtn.getAttribute('aria-controls'), `abstract-${p1Id}`);
assert.ok(absP && absP.id === `abstract-${p1Id}` && absP.classList.contains('hidden'));
assert.ok(find(absP, n => n.tagName === 'sup'), 'Expected mathText inside abstract');
moreBtn.click();
assert.strictEqual(moreBtn.getAttribute('aria-expanded'), 'true');
assert.strictEqual(moreBtn.textContent, 'Less');
assert.strictEqual(absP.classList.contains('hidden'), false);
moreBtn.click();
assert.strictEqual(moreBtn.getAttribute('aria-expanded'), 'false');
assert.strictEqual(moreBtn.textContent, 'More');
assert.strictEqual(absP.classList.contains('hidden'), true);

const rowWithTldr = ui.paperRow(p2Id, { id: p2Id, date: '2026-12-11', kind: 'new' }, 'new', 1, { view: 'new', subject: '', page: 1 });
assert.strictEqual(find(rowWithTldr, n => n.className === 'more-btn'), null, 'Should not render .more-btn when TLDR exists');

// 2. Search filtering and hash state
globalThis.location.hash = '#hot';
assert.deepStrictEqual(ui.parseHash(), { view: 'hot', subject: '', page: 1 });
globalThis.location.hash = '#hot+cs.IR+q:retrieval%20ada+p3';
assert.deepStrictEqual(ui.parseHash(), { view: 'hot', subject: 'cs.IR', page: 3, q: 'retrieval ada' });
assert.strictEqual(ui.hashFor({ view: 'hot', subject: 'cs.IR', page: 2, q: 'c++ graph' }), '#hot+cs.IR+q:c%2B%2B%20graph+p2');
assert.ok(ui.matchesQuery({ title: '360{\\deg}-JEPA' }, '', '360°'));
assert.strictEqual(ui.matchesQuery(docCopy.papers[p1Id], p1Id, 'ada retrieval'), true);
assert.strictEqual(ui.matchesQuery(docCopy.papers[p1Id], p1Id, '2612.00001 index'), true);
assert.strictEqual(ui.matchesQuery(docCopy.papers[p1Id], p1Id, 'ada nonexistent'), false);

// Typing in #search updates hash via replaceState and resets page to 1
globalThis.location.hash = '#hot+p2';
ui.render();
searchInput.value = 'ada retrieval';
searchInput.dispatchEvent({ type: 'input', target: searchInput });
assert.strictEqual(globalThis.location.hash, '#hot+q:ada%20retrieval');
assert.strictEqual(elements.get('#results').children.length, 1);
assert.strictEqual(searchClear.classList.contains('hidden'), false);

// Zero results notice + clear button
searchInput.value = 'no_such_paper_xyz';
searchInput.dispatchEvent({ type: 'input', target: searchInput });
assert.strictEqual(elements.get('#results').children.length, 0);
assert.ok(textOf(elements.get('#notice')).includes('No papers match this search'));
searchClear.click();
assert.strictEqual(globalThis.location.hash, '#hot');
assert.strictEqual(searchInput.value, '');

// 3. Week view validation and rendering
assert.ok(ui.VIEWS.includes('week'));
globalThis.location.hash = '#week';
ui.render();
assert.strictEqual(elements.get('#results-heading').textContent, 'Top this week');
assert.ok(textOf(elements.get('#notice')).includes('Weekly ranking is not available in this build yet.'));
assert.ok(textOf(elements.get('#notice')).includes('Hot') && textOf(elements.get('#notice')).includes('24h'));

const weekDoc = JSON.parse(JSON.stringify(docCopy));
weekDoc.views.week = JSON.parse(JSON.stringify(weekDoc.views.hot));
weekDoc.views.week.baseline = '2026-12-04T16:17:00Z';
assert.strictEqual(ui.validDoc(weekDoc), true);

const badWeekDoc = JSON.parse(JSON.stringify(weekDoc));
badWeekDoc.views.week.missing = -1;
assert.strictEqual(ui.validDoc(badWeekDoc), false);

ui.setDoc(weekDoc);
ui.render();
assert.strictEqual(elements.get('#results').children.length, weekDoc.views.week.rows.length);

// 4. Saved export (toBibtex, toLinksList, .saved-actions)
const saveBtn = find(elements.get('#results').children[0], n => n.className === 'save');
ui.toggleSave(p1Id, docCopy.papers[p1Id], saveBtn);
assert.strictEqual(ui.getSaved()[0].abstract, docCopy.papers[p1Id].abstract);

const bib = ui.toBibtex([
  { ...docCopy.papers[p1Id], id: p1Id, saved_at: '2026-12-13T10:00:00Z' },
  { ...docCopy.papers['doi:10.1234/journal.not-classified.2026.12.13'], id: 'doi:10.1234/journal.not-classified.2026.12.13', saved_at: '2026-12-13T10:00:00Z' },
]);
assert.ok(bib.includes('@misc{reed2026_2612_00001,'), bib);
assert.ok(bib.includes('title = {{Index \\& Search}}'), bib);
assert.ok(bib.includes('author = {Ada Reed and Sam Xu}'), bib);
assert.ok(bib.includes('eprint = {2612.00001}'), bib);
assert.ok(bib.includes('archivePrefix = {arXiv}'), bib);
assert.ok(bib.includes('@article{xu2026_10_1234_journal_not_clas,'), bib);
assert.ok(bib.includes('doi = {10.1234/journal.not-classified.2026.12.13}'), bib);
assert.ok(bib.includes('journal = {Example Journal}'), bib);

const links = ui.toLinksList([{ ...docCopy.papers[p1Id], id: p1Id }]);
assert.strictEqual(links, '- [Index & Search](https://arxiv.org/abs/2612.00001)');

globalThis.location.hash = '#saved';
ui.render();
assert.strictEqual(savedActions.classList.contains('hidden'), false);
assert.deepStrictEqual(
  savedActions.children.filter(c => c.tagName === 'button').map(b => b.textContent),
  ['Download BibTeX', 'Copy BibTeX', 'Download links', 'Copy links']
);

// 5. Keyboard shortcuts (j, k, s, m, o, Enter, /, Escape, ?)
globalThis.location.hash = '#hot';
ui.setSaved([]);
ui.render();
const papersList = elements.get('#results').children;
assert.ok(papersList.length >= 2);

// ? toggles help
ui.handleKeydown({ key: '?' });
assert.strictEqual(shortcutHelp.classList.contains('hidden'), false);
ui.handleKeydown({ key: '?' });
assert.strictEqual(shortcutHelp.classList.contains('hidden'), true);

// j/k move selection
ui.handleKeydown({ key: 'j' });
assert.strictEqual(papersList[0].classList.contains('is-selected'), true);
assert.deepStrictEqual(papersList[0].scrolled, { block: 'nearest' });
ui.handleKeydown({ key: 'j' });
assert.strictEqual(papersList[0].classList.contains('is-selected'), false);
assert.strictEqual(papersList[1].classList.contains('is-selected'), true);
ui.handleKeydown({ key: 'k' });
assert.strictEqual(papersList[0].classList.contains('is-selected'), true);

// s saves selected, m toggles More abstract, o opens link
const prevSaved = ui.getSaved().length;
ui.handleKeydown({ key: 's' });
assert.strictEqual(ui.getSaved().length, prevSaved + 1);
ui.handleKeydown({ key: 'm' });
const abs0 = find(papersList[0], n => n.classList?.contains('paper-abstract'));
assert.ok(abs0, 'Expected .paper-abstract on first paper');
assert.strictEqual(abs0.classList.contains('hidden'), false);

const titleLink0 = find(papersList[0], n => n.tagName === 'a' && n.parentNode?.className === 'paper-title');
const beforeClicks = titleLink0.clicked;
ui.handleKeydown({ key: 'o' });
assert.strictEqual(titleLink0.clicked, beforeClicks + 1);
ui.handleKeydown({ key: 'Enter', target: globalThis.document.body });
assert.strictEqual(titleLink0.clicked, beforeClicks + 2);
// Enter on a link/button does not trigger shortcut open
ui.handleKeydown({ key: 'Enter', target: titleLink0 });
assert.strictEqual(titleLink0.clicked, beforeClicks + 2);

// Ignore shortcuts when typing in input or with modifiers
ui.handleKeydown({ key: 'j', ctrlKey: true });
ui.handleKeydown({ key: 'j', target: searchInput });
assert.strictEqual(papersList[0].classList.contains('is-selected'), true);

// / focuses search, Escape clears & blurs search
let prevented = false;
ui.handleKeydown({ key: '/', preventDefault() { prevented = true; } });
assert.strictEqual(prevented, true);
assert.strictEqual(searchInput.focused, true);
searchInput.value = 'test';
ui.handleKeydown({ key: 'Escape', target: searchInput });
assert.strictEqual(searchInput.value, '');
assert.strictEqual(searchInput.blurred, true);
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            fixture_file = tmp_path / "fixture.json"
            script_file = tmp_path / "ui.js"
            runner_file = tmp_path / "run.js"
            fixture_file.write_text(json.dumps(fixture), encoding="utf-8")
            script_file.write_text(instrumented, encoding="utf-8")
            runner_file.write_text(runner, encoding="utf-8")
            proc = subprocess.run(
                [node, str(runner_file), str(fixture_file), str(script_file)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_interp_and_neuro_view_and_focus_filters(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        html = INDEX_HTML.read_text(encoding="utf-8")
        script = _extract_script(html)
        hook = (
            "globalThis.__ui = { publicationStatus, publicationLabel, VIEWS, homeList, diversify, trackMatch, FOCUS_TOPICS, matchFocus, inSubject, parseHash, hashFor, "
            "activeViews, render, active, setDoc: d => { doc = d; }, setSaved: s => { saved = s; } };"
        )
        idx = script.rfind("})();")
        self.assertGreater(idx, 0)
        instrumented = script[:idx] + hook + "\n})();"
        fixture = _schema8_public_fixture()
        runner = r"""
const assert = require('assert');
const fs = require('fs');
const fixture = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const store = new Map();

const makeEl = tag => {
  const attrs = {};
  const classes = new Set();
  const node = {
    tagName: tag,
    id: '',
    get className() { return [...classes].join(' '); },
    set className(v) {
      classes.clear();
      String(v || '').split(/\s+/).filter(Boolean).forEach(c => classes.add(c));
    },
    textContent: '',
    href: '',
    value: '',
    type: '',
    selected: false,
    children: [],
    parentNode: null,
    classList: {
      add(...cs) { cs.forEach(c => classes.add(c)); },
      contains(c) { return classes.has(c); },
      toggle(c, force) {
        if (force === undefined) {
          if (classes.has(c)) classes.delete(c); else classes.add(c);
        } else if (force) {
          classes.add(c);
        } else {
          classes.delete(c);
        }
      },
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] ?? null; },
    addEventListener() {},
    append(...items) {
      for (const item of items) {
        const child = typeof item === 'string' ? { textContent: item } : item;
        if (child && typeof child === 'object') child.parentNode = node;
        node.children.push(child);
      }
    },
    replaceChildren(...items) {
      node.children = [];
      node.append(...items);
    },
    focus() {},
  };
  return node;
};

const elements = new Map([
  ['#views', makeEl('nav')],
  ['#subjects', makeEl('nav')],
  ['#results', makeEl('ol')],
  ['#controls', makeEl('div')],
  ['#notice', makeEl('div')],
  ['#intro', makeEl('p')],
  ['#stamp', makeEl('span')],
  ['#results-heading', makeEl('h1')],
  ['#brand', makeEl('a')],
  ['#search', makeEl('input')],
  ['#search-clear', makeEl('button')],
  ['#saved-actions', makeEl('div')],
]);

globalThis.window = { scrollY: 0, innerHeight: 800, addEventListener() {} };
globalThis.document = {
  title: '',
  visibilityState: 'hidden',
  activeElement: null,
  querySelector: sel => elements.get(sel) || makeEl('div'),
  createElement: tag => makeEl(tag),
  createTextNode: text => ({ nodeType: 3, textContent: String(text) }),
  addEventListener() {},
};
globalThis.location = { hash: '#interp' };
globalThis.history = { replaceState(_a, _b, url) { globalThis.location.hash = url; } };
globalThis.localStorage = {
  getItem: k => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
};
globalThis.fetch = async () => ({ ok: false, status: 503 });
globalThis.setInterval = () => 0;

eval(fs.readFileSync(process.argv[3], 'utf8'));
const ui = globalThis.__ui;

const findAll = (n, pred, out = []) => {
  if (!n) return out;
  if (pred(n)) out.push(n);
  for (const c of (n.children || [])) findAll(c, pred, out);
  return out;
};
const textOf = node => !node ? '' : (node.children && node.children.length) ? node.children.map(textOf).join('') : (node.textContent || '');

assert.strictEqual(ui.publicationStatus({source:'pubmed'}),'unknown');
assert.strictEqual(ui.publicationLabel({source:'arxiv',publication:'2026-12-10'}),'Published · 10 Dec 2026');
assert.strictEqual(ui.publicationStatus({source:'ssrn'}),'preprint');
assert.strictEqual(ui.publicationLabel({source:'arxiv'}),'Preprint');
// 1. VIEWS, nav tab (including hot_hours === 24), and hash parsing
assert.deepStrictEqual(ui.VIEWS, ['home', 'discover', 'hot', '24h', 'week', 'month', '3month', '6month', 'year', 'new', 'quant', 'interp', 'saved', 'following']);
globalThis.location.hash = '#discover+track:methods+month+p2';
assert.deepStrictEqual(ui.parseHash(), {view:'discover',subject:'',page:2,track:'methods',period:'month'});
assert.strictEqual(ui.hashFor(ui.parseHash()),location.hash);
assert.ok(ui.trackMatch({title:'Order book dynamics'},'systems'));
assert.ok(!ui.trackMatch({title:'Quantum computers'},'finance'));
const mix = Array.from({length:21},(_,i)=>({id:String(i),row:{field:i<15?'econ':'bio',final:1-i/22,low:i===19}}));
const choices=ui.diversify(mix);
assert.strictEqual(choices[4].id,'19');
assert.strictEqual(new Set(choices.map(x=>x.id)).size,21);
assert.ok(choices.slice(0,10).filter(x=>x.row.field==='econ').length<=6);
globalThis.location.hash = '#interp+focus%3Aneuro+q:sae+p2';
assert.deepStrictEqual(ui.parseHash(), { view: 'interp', subject: 'focus:neuro', page: 2, q: 'sae' });
assert.strictEqual(ui.hashFor({ view: 'interp', subject: 'focus:interp', page: 1 }), '#interp+focus%3Ainterp');

// 2. matchFocus & inSubject checks (including false-positive resistance on biological circuits)
assert.deepStrictEqual(ui.matchFocus({ title: 'Sparse Autoencoders for Mechanistic Interpretability', subjects: ['cs.LG'], fields: ['computing'] }), { interp: true, neuro: false });
assert.deepStrictEqual(ui.matchFocus({ title: 'Activation Patching and Logit Lens on Induction Heads', subjects: ['cs.CL'], fields: ['computing'] }), { interp: true, neuro: false });
assert.deepStrictEqual(ui.matchFocus({ title: 'Steering Vectors and Transcoders in Dictionary Learning', subjects: ['cs.AI'], fields: ['computing'] }), { interp: true, neuro: false });
assert.deepStrictEqual(ui.matchFocus({ title: 'Monosemantic Features via Concept Bottleneck Saliency Maps', subjects: ['cs.CV'], fields: ['computing'] }), { interp: true, neuro: false });
assert.deepStrictEqual(ui.matchFocus({ title: 'Feature Attribution and XAI Explainability', subjects: ['stat.ML'], fields: [] }), { interp: true, neuro: false });
assert.deepStrictEqual(ui.matchFocus({ title: 'Probing Large Language Models', subjects: ['cs.CL'], fields: ['computing'] }), { interp: true, neuro: false });
assert.deepStrictEqual(ui.matchFocus({ title: 'Automated Circuit Discovery in Transformers', subjects: ['stat.ML'], fields: [] }), { interp: true, neuro: false });
assert.deepStrictEqual(ui.matchFocus({ title: 'Representation Analysis of Vision Transformers', subjects: [], fields: ['computing'] }), { interp: true, neuro: false });

// Non-computing/ML papers with probing/representation analysis should not trigger interp
assert.deepStrictEqual(ui.matchFocus({ title: 'Probing Stellar Atmospheres', subjects: ['astro-ph.SR'], fields: ['physics'] }), { interp: false, neuro: false });
// Biological motor circuits must not trigger interp (even with computing/robotics subject)
assert.deepStrictEqual(ui.matchFocus({ title: 'Biological motor circuits in zebrafish', subjects: ['q-bio.NC'], fields: ['biology'] }), { interp: false, neuro: true });
assert.deepStrictEqual(ui.matchFocus({ title: 'Robotic locomotion modeled on biological motor circuits', subjects: ['cs.RO'], fields: ['computing'] }), { interp: false, neuro: false });
// Generic neural networks must not trigger neuro or interp
assert.deepStrictEqual(ui.matchFocus({ title: 'Neural Networks for Image Classification', subjects: ['cs.CV'], fields: ['computing'] }), { interp: false, neuro: false });

// Neuro subjects & keywords
assert.deepStrictEqual(ui.matchFocus({ title: 'Dynamics of Spike Trains', subjects: ['q-bio.NC'], fields: ['biology'] }), { interp: false, neuro: true });
assert.deepStrictEqual(ui.matchFocus({ title: 'Preprint Study', subjects: ['biorxiv:neuroscience'], fields: ['biology'] }), { interp: false, neuro: true });
assert.deepStrictEqual(ui.matchFocus({ title: 'Clinical Study', subjects: ['medrxiv:neurology'], fields: ['medicine'] }), { interp: false, neuro: true });
assert.deepStrictEqual(ui.matchFocus({ title: 'Synaptic Plasticity in Hippocampal Cortex and Amygdala', subjects: [], fields: ['biology'] }), { interp: false, neuro: true });
assert.deepStrictEqual(ui.matchFocus({ title: 'Optogenetics and fMRI of Dopaminergic Striatal Circuits', subjects: [], fields: ['biology'] }), { interp: false, neuro: true });
assert.deepStrictEqual(ui.matchFocus({ title: 'Interpretable Sparse Autoencoders for Cortical Neuron Connectomics', subjects: ['cs.LG', 'q-bio.NC'], fields: ['computing', 'biology'] }), { interp: true, neuro: true });

assert.strictEqual(ui.inSubject({ title: 'Steering Vectors in LLMs', subjects: ['cs.LG'], fields: ['computing'] }, 'focus:interp'), true);
assert.strictEqual(ui.inSubject({ title: 'Biological motor circuits', subjects: ['q-bio.NC'], fields: ['biology'] }, 'focus:interp'), false);
assert.strictEqual(ui.inSubject({ title: 'Biological motor circuits', subjects: ['q-bio.NC'], fields: ['biology'] }, 'focus:neuro'), true);

// 3. #interp view aggregation, priority dedup (hot -> 24h -> week -> new), pills, and empty state
const doc = JSON.parse(JSON.stringify(fixture));
const baseArxiv = doc.papers['2612.00001'];
doc.papers['2612.10001'] = { ...baseArxiv, title: 'Hot Interp Paper with Sparse Autoencoders', subjects: ['cs.LG'], fields: ['computing'], page: 'https://arxiv.org/abs/2612.10001', pdf: 'https://arxiv.org/pdf/2612.10001.pdf' };
doc.papers['2612.10002'] = { ...baseArxiv, title: '24h Neuro Paper on Hippocampal Cortex', subjects: ['q-bio.NC'], fields: ['biology'], page: 'https://arxiv.org/abs/2612.10002', pdf: 'https://arxiv.org/pdf/2612.10002.pdf' };
doc.papers['2612.10003'] = { ...baseArxiv, title: 'Week Both Interp and Neuro: Explainable AI for EEG', subjects: ['cs.LG', 'q-bio.NC'], fields: ['computing', 'biology'], page: 'https://arxiv.org/abs/2612.10003', pdf: 'https://arxiv.org/pdf/2612.10003.pdf' };
doc.papers['2612.10004'] = { ...baseArxiv, title: 'New Only Neuro Paper on Dopaminergic Synapses', subjects: ['q-bio.NC'], fields: ['biology'], submitted_at: '2026-12-11T09:00:00Z', page: 'https://arxiv.org/abs/2612.10004', pdf: 'https://arxiv.org/pdf/2612.10004.pdf' };
doc.papers['2612.10005'] = { ...baseArxiv, title: 'Unrelated Sorting Algorithms Paper', subjects: ['cs.DS'], fields: ['computing'], page: 'https://arxiv.org/abs/2612.10005', pdf: 'https://arxiv.org/pdf/2612.10005.pdf' };
doc.aliases['2612.10099'] = '2612.10001';

const mkRankRow = (id, delta) => ({ id, score: delta, gains: { hf: delta }, hf: { from: '2026-12-11T10:17:00Z', before: 5, total: 5 + delta } });
doc.views.hot.rows = [mkRankRow('2612.10001', 12), mkRankRow('2612.10005', 3)];
doc.views['24h'].rows = [mkRankRow('2612.10099', 99), mkRankRow('2612.10002', 20)];
doc.views.week = {
  status: 'ok',
  as_of: '2026-12-11T16:17:00Z',
  baseline: '2026-12-04T16:17:00Z',
  missing: 0,
  rows: [mkRankRow('2612.10002', 55), mkRankRow('2612.10003', 30)],
};
doc.views.new.rows = [
  { id: '2612.10001', date: '2026-12-11', kind: 'new' },
  { id: '2612.10004', date: '2026-12-11', kind: 'new' },
  { id: '2612.10005', date: '2026-12-11', kind: 'new' },
];

ui.setDoc(doc);
ui.setSaved([]);
globalThis.location.hash = '#interp';
ui.render();

assert.strictEqual(elements.get('#results-heading').textContent, 'Interp & Neuro');
assert.strictEqual(elements.get('#intro').textContent, 'ML interpretability and neurobiology papers across Hot, 24h, Week, and New.');
const viewsNav = elements.get('#views');
assert.ok(viewsNav.children.some(a => a.textContent === 'Interp & Neuro' && a.classList.contains('active')));

// Check hot_hours === 24 keeps Interp & Neuro tab
const doc24 = JSON.parse(JSON.stringify(doc));
doc24.hot_hours = 24;
ui.setDoc(doc24);
ui.activeViews({ view: 'interp', subject: '', page: 1 });
assert.deepStrictEqual(viewsNav.children.map(a => a.textContent), ['Home', 'Discover', '24h', '', 'New', 'Quant', 'Interp & Neuro', 'Saved (0)', 'Following (0)']);
assert.deepStrictEqual(viewsNav.children[3].children.slice(1).map(o => o.value), ['week', 'month', '3month', '6month', 'year']);
globalThis.location.hash = '#month';
assert.strictEqual(ui.parseHash().view, 'month');
ui.setDoc(doc);

globalThis.location.hash = '#home+rising+p2';
assert.deepStrictEqual(ui.parseHash(), {view:'home',subject:'',feed:'rising',page:2});
assert.strictEqual(ui.hashFor(ui.parseHash()),location.hash);
const picks = Object.keys(doc.papers).map((id,i)=>({id,row:{score:i,attention:1,low:i===0,relevance:i===0?1:0,why:'Followed topic',followed:i===0}}));
const homeRows = ui.homeList(picks);
assert.strictEqual(homeRows[0].id,picks[0].id);
assert.strictEqual(new Set(homeRows.map(x=>x.id)).size,picks.length);
assert.strictEqual(ui.homeList(picks,'low').length,1);
assert.strictEqual(ui.homeList(picks,'follow').length,1);
assert.strictEqual(ui.homeList(picks,'random').length,picks.length);

// Check deduplication & priority order (2612.10001 from hot, 2612.10002 from 24h, 2612.10003 from week, 2612.10004 from new)
globalThis.location.hash = '#interp';
ui.render();
const items = elements.get('#results').children;
assert.strictEqual(items.length, 4);
assert.strictEqual(textOf(items[0]).includes('Hot Interp Paper'), true);
assert.strictEqual(textOf(items[0]).includes('+12 HF votes'), true, 'Should preserve hot row over 24h alias');
assert.strictEqual(textOf(items[1]).includes('24h Neuro Paper'), true);
assert.strictEqual(textOf(items[1]).includes('+20 HF votes'), true, 'Should preserve 24h row over week row');
assert.strictEqual(textOf(items[2]).includes('Week Both Interp and Neuro'), true);
assert.strictEqual(textOf(items[2]).includes('+30 HF votes'), true);
assert.strictEqual(textOf(items[3]).includes('New Only Neuro Paper'), true);
assert.strictEqual(textOf(items[3]).includes('Announced 11 Dec 2026'), true);
assert.strictEqual(textOf(items[3]).includes('HF vote'), false);

// Check focus-tag pills
assert.deepStrictEqual(findAll(items[0], n => n.classList?.contains('focus-tag')).map(n => n.textContent), ['ML Interp']);
assert.deepStrictEqual(findAll(items[1], n => n.classList?.contains('focus-tag')).map(n => n.textContent), ['Neurobio']);
assert.deepStrictEqual(findAll(items[2], n => n.classList?.contains('focus-tag')).map(n => n.textContent), ['ML Interp', 'Neurobio']);

// Check focus:interp and focus:neuro sub-filtering inside #interp
globalThis.location.hash = '#interp+focus%3Ainterp';
ui.render();
assert.strictEqual(elements.get('#results').children.length, 2);
globalThis.location.hash = '#interp+focus%3Aneuro';
ui.render();
assert.strictEqual(elements.get('#results').children.length, 3);

doc.papers['2612.10001'].title = 'Time-series forecasting';
doc.papers['2612.10004'].subjects = ['q-fin.TR'];
doc.papers['2612.10002'].title = 'Option pricing with jumps';
doc.papers['2612.10005'].title = 'Quantization of neural networks';
globalThis.location.hash = '#quant';
ui.render();
const quant = elements.get('#results').children;
assert.strictEqual(quant.length, 3);
assert.ok(textOf(quant[0]).includes('Option pricing'));
assert.ok(textOf(quant[1]).includes('q-fin.TR'));
assert.ok(textOf(quant[2]).includes('Time-series forecasting'));

// Empty state notice with links to New / Hot
globalThis.location.hash = '#interp+q:nonexistent_xyz';
ui.render();
assert.strictEqual(elements.get('#results').children.length, 0);
const noticeLinks = findAll(elements.get('#notice'), n => n.tagName === 'a').map(a => a.textContent);
assert.ok(noticeLinks.includes('New') && noticeLinks.includes('Hot'), `Expected New and Hot links in notice, got ${noticeLinks}`);
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            fixture_file = tmp_path / "fixture.json"
            script_file = tmp_path / "ui.js"
            runner_file = tmp_path / "run.js"
            fixture_file.write_text(json.dumps(fixture), encoding="utf-8")
            script_file.write_text(instrumented, encoding="utf-8")
            runner_file.write_text(runner, encoding="utf-8")
            proc = subprocess.run(
                [node, str(runner_file), str(fixture_file), str(script_file)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_views_nav_compact_responsive_layout(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        style_match = re.search(r"<style>([\s\S]*?)</style>", html)
        self.assertIsNotNone(style_match)
        style = style_match.group(1)

        mobile_marker = "@media(max-width:720px){"
        mobile_idx = style.find(mobile_marker)
        self.assertGreater(mobile_idx, 0, "Expected @media(max-width:720px) block")
        base_css = style[:mobile_idx]
        mobile_css = style[mobile_idx:]

        def rule_body(css: str, selector: str) -> str:
            m = re.search(re.escape(selector) + r"\{([^}]*)\}", css)
            self.assertIsNotNone(m, f"Missing CSS rule for {selector}")
            return m.group(1)

        def padding_bottom_px(decl: str) -> float:
            m = re.search(r"(?:^|;)padding:([^;]+)", decl)
            self.assertIsNotNone(m, f"Expected explicit padding in {decl!r}")
            parts = m.group(1).strip().split()
            self.assertIn(len(parts), (1, 2, 3, 4), f"Unexpected padding shorthand: {parts}")
            val = parts[0] if len(parts) in (1, 2) else parts[2]
            self.assertTrue(val.endswith("px"), f"Expected px padding, got {val}")
            return float(val[:-2])

        def bottom_px(decl: str) -> float:
            m = re.search(r"(?:^|;)bottom:([0-9.]+)px", decl)
            self.assertIsNotNone(m, f"Expected px bottom in {decl!r}")
            return float(m.group(1))

        views_base = rule_body(base_css, ".views")
        self.assertIn("flex-wrap:nowrap", views_base)
        self.assertIn("gap:3px", views_base)

        views_link_base = rule_body(base_css, ".views a")
        self.assertIn("border-radius:6px", views_link_base)
        base_active = rule_body(base_css, ".views a.active")
        self.assertIn("background:#2a1d14", base_active)
        self.assertIn("color:#fff", base_active)

        views_mobile = rule_body(mobile_css, ".views")
        self.assertIn("display:contents", views_mobile)
        self.assertIn("flex-basis:100%", rule_body(mobile_css, ".headrow::after"))

        subjects_mobile = rule_body(mobile_css, ".subjects")
