import unittest
from scripts import benchmark as b


class BenchmarkTests(unittest.TestCase):
    def test_grades(self):
        self.assertEqual(b.metrics(["a","b"], {"a":3,"b":1}, {"a"}), (1, .1, 1))
        self.assertLess(b.metrics(["b","a"], {"a":3,"b":1}, set())[0], 1)
        with self.assertRaises(KeyError):
            b.metrics(["a"], {}, set())

    def test_holdout(self):
        self.assertIn("Pending", b.gates({}))
        days = {i:{q:{"A":(.4,0,0), "B":(.6,0,2), "C":(.5,0,1), "New":(.2,0,0)}
                   for q in b.QUERIES} for i in range(28)}
        self.assertIn("Eligible", b.gates(days))
        for day in days.values():
            day["quant"]["B"] = (.4,0,2)
        self.assertIn("Hold", b.gates(days))
