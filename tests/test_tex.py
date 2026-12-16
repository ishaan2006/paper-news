import copy
import gzip
import io
import tarfile
import unittest

from scripts import tex, update
from test_contract import EXPECTED


class SourceDefinitions(unittest.TestCase):
    def test_versioned_archive_and_cache(self):
        doc = copy.deepcopy(EXPECTED)
        key = '2612.00001'
        paper = doc['papers'][key]
        paper.update(version=1, title=r'\projectname{} and $\G$', abstract=r'$\G$')
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w:gz') as archive:
            for name, body in [('main.tex', br'\newcommand{\projectname}{Sage Evolve}'),
                               ('defs.sty', br'\def\G{\mathbb{G}}'),
                               ('ignore.txt', br'\def\G{wrong}')]:
                entry = tarfile.TarInfo(name)
                entry.size = len(body)
                archive.addfile(entry, io.BytesIO(body))

        def get(url):
            self.assertEqual(url, 'https://arxiv.org/src/2612.00001v1')
            return 200, {}, data.getvalue()

        fresh = copy.deepcopy(paper)
        tex.enrich({key: paper}, {}, get)
        self.assertEqual(paper['title'], r'Sage Evolve and $\mathbb{G}$')
        public, state = update.split_artifact(doc)
        update.validate_pair(public, state)
        tex.enrich({key: fresh}, public['papers'], self.fail)
        self.assertEqual(fresh['abstract'], r'$\mathbb{G}$')
        newer = dict(fresh, version=2, title=r'$\G$')
        newer.pop('tex_macros')
        tex.enrich({key: newer}, public['papers'], lambda url: (503, {}, b''))
        self.assertEqual(newer['title'], r'$\G$')

    def test_ignore_unsafe_conflicting_or_unused_definitions(self):
        source = gzip.compress(br'''\newcommand\Foo{Example}
\def\Bad{\input{file}}
\def\Bar{one}
\def\Bar{two}
\newcommand{\Arg}[1]{#1}
\def\Unused{Other}
\begin{document}
\def\Foo{wrong}''')
        self.assertEqual(tex.definitions(source, {'Foo', 'Bad', 'Bar', 'Arg'}), {'Foo': 'Example'})

    def test_invalid_archives_are_optional_and_bounded(self):
        papers = {f'2612.{n:05}': dict(source='arxiv', version=1, title=r'$\G$') for n in range(8)}
        calls = []
        def get(url):
            calls.append(url)
            return 200, {}, b'\x1f\x8btruncated'
        with self.assertLogs('scripts.tex', 'WARNING'):
            tex.enrich(papers, {}, get)
        self.assertEqual(len(calls), 5)
        self.assertTrue(all(p['title'] == r'$\G$' for p in papers.values()))
