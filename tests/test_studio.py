import base64
import json
from hashlib import sha256
from io import BytesIO
from shutil import copytree
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import studio


class StudioTests(unittest.TestCase):
    def test_landing_assets_change_url_when_their_contents_change(self):
        html = (studio.SITE / "index.html").read_text()
        for name in ("desk.js", "tour.js", "desk.css"):
            digest = sha256((studio.SITE / name).read_bytes()).hexdigest()[:12]
            with self.subTest(asset=name):
                self.assertIn(f'"./{name}?v={digest}"', html)

    def test_public_example_matches_the_reviewed_case_and_quotes(self):
        example = studio.ROOT / "example-output"
        expected = studio.view(
            example / "sourcing",
            "demo",
            studio.read_json(example / "comparison/comparison.json"),
        )
        self.assertEqual(studio.read_json(studio.SITE / "demo.json"), expected)
        self.assertTrue(expected["comparison"]["simulation"])

    def test_stream_emits_actual_stages_then_the_saved_case(self):
        class Stream:
            def __init__(self):
                self.wfile = BytesIO()

            def send_response(self, status):
                self.status = status

            def send_header(self, name, value):
                pass

            def end_headers(self):
                pass

        for failure in (False, True):
            stream = Stream()

            def run(data, model, router, *, progress):
                progress("scout")
                self.assertEqual(
                    json.loads(stream.wfile.getvalue()), {"stage": "scout"}
                )
                if failure:
                    raise ValueError("Research unavailable")
                return {"id": "saved"}

            with patch.object(studio, "new_case", run):
                studio.Handler.stream_source(stream, {})
            events = [json.loads(line) for line in stream.wfile.getvalue().splitlines()]
            expected = (
                {"error": "Research unavailable"}
                if failure
                else {"case": {"id": "saved"}}
            )
            self.assertEqual(events, [{"stage": "scout"}, expected])

    def test_saved_cases_require_a_generated_id(self):
        for key in ("demo", "../example-output", "a/b", None):
            with self.assertRaises(ValueError):
                studio.case_dir(key)

    def test_new_case_reads_the_uploaded_bytes_and_saves_privately(self):
        example = studio.ROOT / "example-output" / "sourcing"
        dossier = studio.read_json(example / "dossier.json")
        image = (example / "reference.png").read_bytes()
        brief = dict(dossier["brief"], reference="/irrelevant/path.png")

        def source(ref, catalog, web, model, router, supplied, *, progress=None):
            self.assertNotIn("reference", supplied)
            self.assertEqual(ref.read_bytes(), image)
            self.assertFalse(web)
            return dossier, {"jlc": "draft"}, image

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(studio, "CASES", Path(tmp)),
            patch.object(studio, "source_job", source),
        ):
            result = studio.new_case(
                {"brief": brief, "image": base64.b64encode(image).decode()}, None, None
            )
            stored = studio.case_dir(result["id"]) / "sourcing"
            self.assertTrue((stored / "report.md").is_file())
            self.assertEqual(result["drafts"], {"jlc": "draft"})
            self.assertIsNone(result["comparison"])

    def test_finish_review_persists_each_choice_and_reopens_for_changed_evidence(self):
        example = studio.ROOT / "example-output"
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(studio, "CASES", Path(tmp)),
        ):
            key = "b" * 32
            case = studio.case_dir(key) / "sourcing"
            copytree(example / "sourcing", case)
            comparison = studio.read_json(example / "comparison/comparison.json")
            report = case.parent / "comparisons" / "first" / "comparison.json"
            report.parent.mkdir(parents=True)
            report.write_text(json.dumps(comparison))

            def review():
                return studio.view(case, key, comparison)["finish_review"]

            item = review()["licheng"]
            self.assertEqual(item["source"], "Simulated supplier reply")
            self.assertNotIn("decision", item)
            self.assertNotIn("jlc", review())
            data = dict(
                id=key,
                supplier="licheng",
                basis=item["basis"],
                note="Match our approved finish.",
            )
            with self.assertRaisesRegex(ValueError, "Require a sample"):
                studio.save_finish_decision(dict(data, choice="approved"))
            for choice in ("accepted", "excluded", "pending", "sample", "approved"):
                studio.save_finish_decision(dict(data, choice=choice))
                self.assertEqual(
                    review()["licheng"]["decision"],
                    dict(basis=item["basis"], choice=choice, note=data["note"]),
                )
            self.assertNotIn(
                "decision",
                studio.view(case, "demo", comparison)["finish_review"]["licheng"],
            )
            row = next(r for r in comparison["rows"] if r["id"] == "licheng")
            row["original_reply"] = (
                "A different partner finishing shop will finish this order."
            )
            report.write_text(json.dumps(comparison))
            self.assertNotIn("decision", review()["licheng"])
            with self.assertRaisesRegex(ValueError, "evidence has changed"):
                studio.save_finish_decision(dict(data, choice="accepted"))

    def test_source_exception_remains_available_without_quotes(self):
        from sourcing.research import partner_disclosure

        self.assertIsNone(partner_disclosure("We do not use a partner lacquer shop."))
        claim = {
            "url": "https://tables.example/project",
            "excerpt": "A partner lacquer shop applies the finish.",
        }
        dossier = {
            "brief": {"finish": "matte"},
            "matches": [
                {"id": "plant", "status": "manufacturer lead", "partner_finish": claim}
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            review = studio.finish_review(Path(tmp) / "sourcing", dossier, [])
            self.assertEqual(review["plant"]["url"], claim["url"])
            self.assertEqual(review["plant"]["source"], "Supplier website")
