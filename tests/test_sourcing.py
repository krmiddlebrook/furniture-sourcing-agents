import json
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

from sourcing.factories import assess, rfq
from sourcing.flow import load_brief, source_job
from sourcing.quotes import compare, decode_field, extract
from sourcing.runtime import ALLOWED, Budget, route

ROOT = Path(__file__).resolve().parents[1]
BRIEF = {
    "currency": "USD",
    "quantity": 100,
    "target_landed_cost": 60,
    "destination": "San Diego, CA",
    "dimensions": "450 x 450 x 500 mm",
    "finish": "clear lacquer",
    "reference": "reference.png",
    "material": "solid oak",
}
DOC = {
    "id": "plant",
    "name": "Plant",
    "sources": [
        {
            "url": "https://example.org",
            "text": "We manufacture custom solid oak side tables in our factory in China.",
        },
        {
            "url": "https://example.org/story",
            "text": "For this line we work as a buying agent.",
        },
    ],
}
VISION = {
    "product": "side table",
    "product_zh": "边桌",
    "finish_zh": "清漆",
    "material_zh": "实心橡木",
    "appearance": "rectangular top on four legs",
    "appearance_zh": "四条腿的长方形桌子",
}
QUOTE = {
    "currency": "USD",
    "quantity": 100,
    "moq": 50,
    "sample": 75,
    "lead_days": 35,
    "destination": "San Diego, CA",
    "incoterm": "FOB",
    "unit_price": 35,
    "freight_total": 400,
    "duty_total": 250,
    "other_total": 50,
    "ddp_unit": None,
}


class RuntimeTests(unittest.TestCase):
    def test_each_agent_has_at_most_three_specific_tools(self):
        self.assertTrue(all(0 < len(tools) <= 3 for tools in ALLOWED.values()))
        page = Mock()
        b = Budget()
        with self.assertRaises(ValueError):
            b.call("scout", "page", page)
        page.assert_not_called()
        self.assertEqual(b.trace, [])

    def test_retry_is_for_the_same_input_and_success_continues(self):
        page = Mock(side_effect=["a", "b", OSError("timeout"), "c"])
        b = Budget()
        results = [b.call("reader", "page", page, url) for url in ("a", "b", "c")]
        self.assertEqual(results, ["a", "b", "c"])
        self.assertEqual(
            page.call_args_list, [call("a"), call("b"), call("c"), call("c")]
        )
        self.assertEqual(
            [(e["attempt"], e["ok"]) for e in b.trace],
            [(1, True), (1, True), (1, False), (2, True)],
        )

    def test_failed_retry_stops_only_that_agent_for_this_job(self):
        search = Mock(side_effect=OSError("unavailable"))
        catalog = Mock(return_value=[])
        b = Budget()
        with self.assertRaisesRegex(ValueError, "unavailable"):
            b.call("scout", "search", search, "oak")
        with self.assertRaisesRegex(ValueError, "stopped"):
            b.call("scout", "catalog", catalog)
        self.assertEqual(search.call_args_list, [call("oak"), call("oak")])
        catalog.assert_not_called()
        self.assertEqual(len(b.trace), 2)
        self.assertEqual(b.call("reader", "page", str, "ok"), "ok")
        self.assertEqual(Budget().call("scout", "catalog", catalog), [])

    def test_page_failure_skips_remaining_urls_and_finishes_from_catalog(self):
        urls = ["https://example.org/a", "https://example.org/b"]
        with (
            patch("sourcing.flow.inspect", return_value=dict(VISION)),
            patch("sourcing.flow.discovery.catalog", return_value=[]),
            patch(
                "sourcing.flow.discovery.page", side_effect=OSError("timeout")
            ) as page,
            patch("sourcing.flow.translate", return_value=VISION),
        ):
            dossier, _, _ = source_job(
                ROOT / "examples/brief.json",
                None,
                False,
                None,
                lambda *args: {"workflow": "source"},
                urls=urls,
            )
        self.assertEqual(page.call_args_list, [call(urls[0]), call(urls[0])])
        self.assertIn("timeout", " ".join(dossier["warnings"]))
        self.assertTrue(
            any(e["agent"] == "writer" and e["ok"] for e in dossier["trace"])
        )

    def test_router_cannot_dispatch_arbitrary_tasks(self):
        b = Budget()
        plan = route(b, "source", lambda *args: {"workflow": "compare"})
        self.assertIn("vision", plan)
        self.assertNotIn("extract", plan)

    def test_bad_brief(self):
        import tempfile

        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "brief.json"
            p.write_text(json.dumps(dict(BRIEF, quantity=0)))
            with self.assertRaises(ValueError):
                load_brief(p)


class FactoryTests(unittest.TestCase):
    def pick(self, **updates):
        row = dict(
            id="plant",
            maker="We manufacture custom solid oak side tables in our factory in China.",
            product="custom solid oak side tables",
            location="factory in China",
            intermediary="",
            uncertainties=["finish"],
        )
        return assess([DOC], [dict(row, **updates)])[0]

    def test_evidence_must_exist_in_suppliers_sources(self):
        self.assertEqual(self.pick(maker="invented factory")["status"], "unverified")
        self.assertEqual(self.pick(product="leather sofa")["status"], "unverified")
        self.assertEqual(self.pick()["status"], "manufacturer lead")

    def test_conflicting_roles_require_review(self):
        self.assertEqual(
            self.pick(intermediary="we work as a buying agent")["status"],
            "mixed / review",
        )

    def test_real_table_excerpt_does_not_qualify_a_sofa(self):
        sentence = DOC["sources"][0]["text"]
        fields = dict(id="plant", maker=sentence, product=sentence, location=sentence)
        match = assess([DOC], [fields], {"item": "sectional sofa"})[0]
        self.assertIsNone(match["evidence"]["product"])
        self.assertEqual(match["status"], "unverified")

    def test_address_fallback_cites_the_literal_source(self):
        address = "Address: Wuyi Middle Road, Fuzhou, Fujian, China 350001"
        doc = {
            **DOC,
            "sources": [
                *DOC["sources"],
                {"url": "https://example.org/contact", "text": address},
            ],
        }
        row = assess([doc], [{"id": "plant"}])[0]
        self.assertEqual(row["evidence"]["location"]["excerpt"], address)
        self.assertEqual(row["status"], "unverified")

    def test_bilingual_draft_preserves_specs_and_attachment(self):
        draft = rfq(self.pick(), BRIEF, VISION, "reference.png")
        for term in [
            "450 x 450 x 500 mm",
            "clear lacquer",
            "清漆",
            "100",
            "San Diego, CA",
            "reference.png",
            "USD",
            "DDP",
            "工厂",
        ]:
            self.assertIn(term, draft)


class QuoteTests(unittest.TestCase):
    def test_complete_quote(self):
        row = compare(QUOTE, BRIEF)
        self.assertEqual(row["landed_unit"], "42.00")
        self.assertEqual(row["status"], "within target")

    def test_missing_cost_not_zero_or_usable(self):
        row = compare(dict(QUOTE, duty_total=None), BRIEF)
        self.assertIsNone(row["landed_unit"])
        self.assertIn("duty_total", row["issues"])

    def test_ddp_does_not_add_freight_twice(self):
        self.assertEqual(
            compare(dict(QUOTE, incoterm="DDP", ddp_unit=47), BRIEF)["landed_unit"],
            "47.00",
        )

    def test_incomparable_quotes(self):
        for update in [
            dict(currency="CNY"),
            dict(quantity=200),
            dict(moq=101),
            dict(destination="Berlin"),
            dict(sample=None),
            dict(lead_days=None),
            dict(duty_total=-20),
        ]:
            self.assertNotIn(
                compare(dict(QUOTE, **update), BRIEF)["status"],
                ["within target", "above target"],
            )

    def test_numeric_extraction_must_be_in_cited_reply(self):
        def model(*args):
            return {"plant": {"sample": 1, "currency": 1, "moq": 22}}

        reply = {"id": "plant", "body": "Sample USD 75."}
        fields, evidence = extract(model, [reply], "")["plant"]
        self.assertEqual(fields["sample"], "75")
        self.assertEqual(evidence["sample"], "Sample USD 75")
        self.assertIsNone(fields["moq"])
        self.assertIsNone(decode_field("moq", "Sample USD 75", ""))
        self.assertIsNone(decode_field("freight_total", "freight USD 5 per unit", ""))
        self.assertIsNone(decode_field("lead_days", "20 business days", ""))
        self.assertIsNone(decode_field("duty_total", "Import duty 15%", ""))


if __name__ == "__main__":
    unittest.main()
