import unittest
from urllib.parse import parse_qs, urlsplit

from scripts.graph import build


class GraphTests(unittest.TestCase):
    key = "doi:10.1234/test"
    data = {"generation": "a", "generated_at": "2026-12-16T00:00:00Z",
            "papers": {key: {"code": "https://github.com/lab/paper"}}}

    def test_edges_require_matching_records(self):
        def get(url):
            host = urlsplit(url).hostname
            if host == "api.openalex.org":
                field = parse_qs(urlsplit(url).query)["filter"][0].split(":")[0]
                base = "https://openalex.org/W"
                return {"results": {"doi": [{"id": base+"1", "doi": self.key[4:],
                                             "referenced_works": [base+"2"]}],
                                    "openalex": [{"id": base+"2", "title": "Methods"},
                                                 {"id": "javascript:alert(1)", "title": "bad"}],
                                    "cites": [{"id": base+"3", "title": "Follow-up",
                                               "referenced_works": [base+"1"]}]}[field]}
            if host == "api.datacite.org":
                return {"data": [{"id": "10.1234/dataset", "attributes": {
                    "types": {"resourceTypeGeneral": "Dataset"}, "titles": [{"title": "Raw"}],
                    "relatedIdentifiers": [{"relatedIdentifier": self.key[4:], "relationType": "IsSupplementTo"}]}}]}
            if host == "api.github.com":
                return {"html_url": "https://github.com/other/project"}
            raise OSError("offline")
        graph, report = build(self.data, [self.key], get)
        self.assertEqual([e["title"] for e in graph["edges"][self.key]], ["Methods", "Follow-up", "Raw"])
        self.assertEqual(report["providers"]["Crossref"]["errors"], 1)
        self.assertEqual(report["stars"], {})

    def test_no_release_retains_repository(self):
        from urllib.error import HTTPError
        def get(url):
            if url.endswith("/releases/latest"):
                raise HTTPError(url, 404, "missing", {}, None)
            return {"html_url": "https://github.com/lab/paper"}
        graph, report = build(self.data, [self.key], get)
        self.assertEqual(graph["edges"][self.key][0]["title"], "lab/paper")
        self.assertEqual(report["providers"]["GitHub"]["no_release"], 1)

    def test_offline(self):
        graph, report = build(self.data, [self.key], lambda url: [])
        self.assertFalse(graph["edges"])
        self.assertTrue(all(m["errors"] for m in report["providers"].values()))
