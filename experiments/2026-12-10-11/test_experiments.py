"""Run from this directory with python3 -B -m unittest -v."""
import importlib.util
import json
from pathlib import Path
import random
import unittest

import features
import gates
import replay
import report
import variants

ROOT = Path(__file__).resolve().parent
HAS_SOLVER = importlib.util.find_spec("scipy") is not None


def example(stem):
    return json.loads((ROOT / (stem + ".example.json")).read_text(encoding="utf-8"))


class PairedTests(unittest.TestCase):
    def test_histograms(self):
        result = report.compute()
        self.assertEqual(result["earlier"]["n"], 77)
        self.assertEqual(result["earlier"]["rrf"], dict(gain=0, loss=6, tie=71))
        self.assertEqual(result["earlier"]["rerank"], dict(gain=3, loss=2, tie=72))
        self.assertEqual(result["semantic"]["expanded"], [8, 3, 0, 0])
        self.assertEqual(result["semantic"]["given_to_expanded"][1]["loss"], 1)
        self.assertEqual(result["semantic_fallback"]["expanded"], [9, 4, 0, 0])
        self.assertEqual(result["repeat_fallback"]["expanded"], [21, 19, 19, 19])
        self.assertEqual(result["repeat"]["given_to_expanded"][-1]["tie"], 19)
        self.assertEqual(result["navigation"]["edges_not_shown"], 148)

    def test_judge_missing_and_disagreement(self):
        counts = report.judge_counts({"missing": 1, "11100/11100": 1, "11100/10000": 1})
        self.assertEqual((counts["scorable"], counts["strict_success"], counts["disagreement"]), (2, 1, 1))
        real = report.compute()["navigation"]["behavior"]
        self.assertEqual([real[k]["scorable"] for k in ("plain", "navigation")], [12, 11])
        self.assertEqual(real["navigation"]["natural_without_use"], 10)

    def test_bad_stage(self):
        data = dict(columns=["local", "given", "expanded", "deeper"], counts={"x": {"4101": 1}})
        with self.assertRaises(ValueError):
            report.tabulate(data, ["x"], 4)


class RetrievalTests(unittest.TestCase):
    def test_right_event_wrong_sentence(self):
        case = example("scores")[0]
        before = replay.evaluate(case)
        self.assertEqual(before["given4"], (0, 0, 0, 0))
        self.assertEqual(before["expanded4"], (1, 1, 0, 0))
        case["targets"] = [3]
        self.assertEqual(replay.evaluate(case)["expanded4"], (1, 1, 1, 1))
        case["targets"] = [-1]
        with self.assertRaises(ValueError):
            replay.evaluate(case)

    def test_truncation(self):
        self.assertEqual(replay.allocate([0, 1, 2], [3, 300, 300]), {0: 3, 1: 199, 2: 198})
        case = example("scores")[0]
        case["input"]["lengths"][0] = 450
        case["targets"] = [0]
        self.assertEqual(replay.evaluate(case)["given4"], (1, 1, 1, 0))

    def test_known_event_cannot_fix_sentence_order(self):
        case = example("scores")[0]
        self.assertEqual(replay.summarize([case])["within_true_event"],
                         dict(targets=1, targets_in_top_three=0, questions_in_top_three=0,
                              best_rank=4, median_best_rank=4))
        case["targets"] = [6, 4, 0, 0]
        self.assertEqual(sorted(replay.within_event_ranks(case)), [1, 2, 4])
        counts = replay.summarize([case])["within_true_event"]
        self.assertEqual((counts["targets_in_top_three"], counts["questions_in_top_three"]), (2, 1))

    def test_reserved_fourth_slot(self):
        ids = {e: list(range(e*3, e*3+3)) for e in range(4)}
        for size, expected in ((10, 4), (500, 3)):
            selected, w = replay.window(list(ids), ids, [size]*12, [1]*12, True)
            self.assertEqual(len(selected), expected)
            self.assertEqual(len(w), 9)
            self.assertLessEqual(sum(w.values()), 1200)

    def test_relevance(self):
        docs = ["red", "blue"]
        rel = features.rerank(docs, [0, 1], [True, False], "blue red", ["red"], [.4, .4])
        self.assertAlmostEqual(rel[0], .1)
        self.assertAlmostEqual(rel[1], .425)
        self.assertEqual(features.rerank(docs, [0, 1], [True, False], "red", ["red"], [.4, .4]), [.4, .2])

    def test_text_adapter(self):
        row = example("text")[0]
        self.assertEqual(len(features.prepare(row)["input"]["relevance"]), 4)
        row["mode"] = "lexical"
        self.assertEqual(replay.summarize([features.prepare(row)])["questions"], 1)
        row["prefix"].pop()
        with self.assertRaises(ValueError):
            features.prepare(row)

    def test_random_budget_properties(self):
        rng = random.Random(42)
        for _ in range(40):
            ev = [e for e in range(10) for _ in range(rng.randint(1, 7))]
            lengths = [rng.randint(1, 450) for _ in ev]
            def scores():
                return [rng.randint(0, 3) for _ in ev]
            local, given, ext, final = [scores(), scores()], [scores()], [scores(), scores()], scores()
            pools, windows = replay.retrieve(ev, lengths, local, given, ext, final)
            self.assertTrue(pools["local"] <= pools["given"] <= pools["expanded"])
            self.assertEqual(len(pools["deeper"]), len(pools["expanded"]))
            for name, (selected, w) in windows.items():
                self.assertLessEqual(len(w), 9)
                self.assertLessEqual(sum(w.values()), 1200)
                self.assertLessEqual(len(selected), 4 if name.endswith("4") else 3)
                for e in selected:
                    self.assertLessEqual(sum(n for j, n in w.items() if ev[j] == e), 400)
                self.assertTrue(all(ev[j] in selected and n <= lengths[j] for j, n in w.items()))


class OpeningTests(unittest.TestCase):
    def test_costs_diverge(self):
        spec = example("graph")
        spec["nodes"].append([5, 2, 2])
        out = gates.solve(spec)
        self.assertEqual(out["isolated"], 1)
        self.assertEqual([out[k]["layout"] for k in ("count", "fixed", "layout")], [102, 88, 78])

    @unittest.skipUnless(HAS_SOLVER, "Optional SciPy")
    def test_solver_agrees_on_optima(self):
        spec = example("graph")
        brute, ip = gates.solve(spec), gates.solve(spec, True)
        for key in ("count", "fixed", "layout"):
            self.assertEqual(brute[key][key], ip[key][key])

    @unittest.skipUnless(HAS_SOLVER, "Optional SciPy")
    def test_source_gap_and_conflict(self):
        spec = example("variants")
        self.assertEqual(variants.solve(spec), dict(units=4, missing_source=1, missing_from_conflicts=1,
                                                    all_covered=False, proxy_cost=7))
        spec["required"] = ["condition", "source"]
        self.assertTrue(variants.solve(spec)["all_covered"])


if __name__ == "__main__":
    unittest.main()
