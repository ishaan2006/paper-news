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
        self.assertIn(".filter-row{", html)
        self.assertIn(".subjects a{min-height:44px;display:inline-flex;align-items:center}", html)
        self.assertIn(".subjects select{min-height:44px}", html)

        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        script = _extract_script(html)
        hook = (
            "globalThis.__ui = { CS_TOPICS, SUBJECTS, FIELDS, inSubject, parseHash, "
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

// renderSubjects produces 3 .filter-row rows with proper labels, links, select, and active states
const subjectsNav = elements.get('#subjects');
for (const [hash, expectedActiveLabel] of [
  ['#hot', 'All'],
  ['#hot+cs', 'CS'],
  ['#hot+cs.LG', 'ML'],
  ['#hot+cs.CR', 'Cyber'],
]) {
  globalThis.location.hash = hash;
  ui.renderSubjects(ui.active());
  assert.strictEqual(subjectsNav.children.length, 3);
  assert.ok(subjectsNav.children.every(r => r.className === 'filter-row'));

  const [fieldsRow, csRow, moreRow] = subjectsNav.children;
  assert.strictEqual(fieldsRow.children[0].textContent, 'Fields:');
  assert.deepStrictEqual(
    fieldsRow.children.slice(1).map(a => a.textContent),
    ['All', ...ui.FIELDS.map(f => f[0])]
  );

  assert.strictEqual(csRow.children[0].textContent, 'CS & Tech:');
  assert.deepStrictEqual(
    csRow.children.slice(1).map(a => [a.textContent, a.href]),
    [
      ['CS', '#hot+cs'],
      ['AI', '#hot+cs.AI'],
      ['ML', '#hot+cs.LG'],
      ['Cyber', '#hot+cs.CR'],
      ['NLP', '#hot+cs.CL'],
      ['Vision', '#hot+cs.CV'],
      ['Robotics', '#hot+cs.RO'],
      ['Software', '#hot+cs.SE'],
      ['Systems', '#hot+cs.DC'],
      ['Agents', '#hot+cs.MA'],
      ['Graphics', '#hot+cs.GR'],
    ]
  );

  assert.strictEqual(moreRow.children[0].textContent, 'More:');
  assert.deepStrictEqual(
    moreRow.children.slice(1, 6).map(a => a.textContent),
    ['Math', 'Stats', 'Quantum', 'Astro', 'Bio']
  );
  const selectLabel = moreRow.children[6];
  assert.strictEqual(selectLabel.tagName, 'label');
  assert.ok(selectLabel.children.some(c => c.tagName === 'select' && c.getAttribute('aria-label') === 'More subjects'));

  const allLinks = [...fieldsRow.children, ...csRow.children, ...moreRow.children].filter(c => c.tagName === 'a');
  const activeLinks = allLinks.filter(a => a.classList.contains('active'));
  assert.strictEqual(activeLinks.length, 1);
  assert.strictEqual(activeLinks[0].textContent, expectedActiveLabel);
  assert.strictEqual(activeLinks[0].getAttribute('aria-current'), 'page');
  for (const link of allLinks) {
    if (link !== activeLinks[0]) {
      assert.strictEqual(link.getAttribute('aria-current'), null);
    }
  }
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
assert.strictEqual(tex('$A^2$-R1: Aesthetics'), 'A<sup>2</sup>-R1: Aesthetics');
assert.strictEqual(tex('X$^{2}$-Gaussian'), 'X<sup>2</sup>-Gaussian');
assert.strictEqual(tex('Ly$α$ of the $z=4.7$ quasar'), 'Lyα of the z=4.7 quasar');
assert.strictEqual(tex('$\\mathcal{O}(n_{\\rm eff}\\log n)$ and $\\alpha$'), 'O(n<sub>eff</sub>log n) and α');
assert.strictEqual(tex('A $5 million model'), 'A $5 million model');
assert.strictEqual(tex('<b>plain</b>'), '<b>plain</b>');

const newLi = ui.paperRow(arxivId, { id: arxivId, date: '2026-12-11', kind: 'new' }, 'new', 1, { view: 'new', subject: '', page: 1 });
const newStats = newLi.children[1].children.find(c => c.className === 'paper-stats');
assert.ok(textOf(newStats).includes('Announced 11 Dec 2026 · PDF · arXiv'), `Unexpected new stats: ${textOf(newStats)}`);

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
assert.strictEqual(textOf(shortSpan), prefix + '…');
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
                [node, str(runner_file), str(fixture_file), str(script_file)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
