import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import studio


class StudioTests(unittest.TestCase):
    def test_public_example_matches_the_reviewed_case_and_quotes(self):
        example = studio.ROOT / "example-output"
        expected = studio.view(
            example / "sourcing",
            "demo",
            studio.read_json(example / "comparison/comparison.json"),
        )
        self.assertEqual(studio.read_json(studio.SITE / "demo.json"), expected)
        self.assertTrue(expected["comparison"]["simulation"])

    def test_saved_cases_require_a_generated_id(self):
        for key in ("demo", "../example-output", "a/b", None):
            with self.assertRaises(ValueError):
                studio.case_dir(key)

    def test_new_case_reads_the_uploaded_bytes_and_saves_privately(self):
        example = studio.ROOT / "example-output" / "sourcing"
        dossier = studio.read_json(example / "dossier.json")
        image = (example / "reference.png").read_bytes()
        brief = dict(dossier["brief"], reference="/irrelevant/path.png")

        def source(ref, catalog, web, model, router, supplied):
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
