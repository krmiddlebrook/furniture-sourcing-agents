import json
import socket
import unittest
from unittest.mock import Mock

from evals.__main__ import HERE
from evals.frozen_web import FrozenWeb, offline_boundary
from evals.judge import calibrate
from evals.scoring import Score, score_source
from evals.variants import gate
from sourcing import discovery


class EvalContractTests(unittest.TestCase):
    def test_index_selects_by_query_and_never_reaches_network(self):
        web = FrozenWeb(json.loads((HERE / "web.json").read_text()))
        with offline_boundary() as denials, web.installed():
            urls = discovery.search("birch dining chair")
            self.assertEqual(
                [r["url"] for r in urls], ["https://seating.example/birch"]
            )
            self.assertIn("Hangzhou", discovery.page(urls[0]["url"])["text"])
            self.assertEqual(discovery.search("granite washbasin"), [])
            self.assertEqual(denials, [])
            with self.assertRaises(PermissionError):
                socket.getaddrinfo("external.example", 443)
            self.assertTrue(denials)

    def test_judge_is_blind_to_labels_and_bad_acceptance_blocks_calibration(self):
        items = [
            {"id": str(i), "packet": {"artifact": str(i)}, "accept": i % 2 == 0}
            for i in range(6)
        ]
        judge = Mock(
            side_effect=[
                {"accept": True if i == 1 else i % 2 == 0, "reason": "test"}
                for i in range(6)
            ]
        )
        result = calibrate(items, judge)
        self.assertFalse(result["passed"])
        self.assertEqual(result["false_passes"], 1)
        self.assertGreater(result["agreement"], 0.8)
        for args, item in zip(judge.call_args_list, items):
            self.assertEqual(args.args[1], item["packet"])

    def test_missing_labels_are_never_inferred(self):
        with self.assertRaisesRegex(ValueError, "human"):
            calibrate(json.loads((HERE / "calibration.json").read_text()), Mock())

    def test_gate_requires_all_critical_outcomes_and_calibrated_judge(self):
        ok = {"failed": 0, "judgments": {"lead": {"accept": True}}}
        trials = {"A": [ok] * 3, "B": [ok] * 3}
        self.assertEqual(gate(trials, None, 3), "HOLD")
        self.assertEqual(gate(trials, {"passed": True}, 3), "PASS")
        trials["B"][1] = {**ok, "failed": 1}
        self.assertEqual(gate(trials, {"passed": True}, 3), "FAIL")

    def test_missing_rejection_and_unattributed_quote_are_detected(self):
        fixture = json.loads((HERE.parent / "docs/demo.json").read_text())
        d = json.loads(
            (HERE.parent / "example-output/sourcing/dossier.json").read_text()
        )
        d["matches"][0]["evidence"]["maker"]["excerpt"] = "fabricated excerpt"
        s = Score()
        score_source(s, d, fixture["drafts"], [{"id": "absent", "lead": False}])
        self.assertIn(
            "assessor.absent.eligibility",
            [c["name"] for c in s.checks if not c["passed"]],
        )
        self.assertIn(
            "assessor.jlc.grounding", [c["name"] for c in s.checks if not c["passed"]]
        )
