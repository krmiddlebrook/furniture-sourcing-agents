"""Run outcome evals with frozen external inputs, or audit a real sourcing run."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from sourcing import discovery
from sourcing.factories import inspect
from sourcing.flow import comparison_job, read_json, source_job
from sourcing.runtime import LocalModel

from .frozen_web import FrozenWeb, offline_boundary
from .history import file_hashes, model_digest, revision, save_receipt
from .scoring import Score, score_quotes, score_route, score_source

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
CASSETTE = HERE / "model-responses.json"
BRIEF = ROOT / "examples/brief.json"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def instructions_digest(root):
    files = (
        subprocess.check_output(
            [
                "git",
                "-C",
                str(root),
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
            ]
        )
        .decode()
        .split("\0")
    )
    files = [
        f
        for f in files
        if f
        and (Path(f).name in {"AGENTS.md", "SKILL.md"} or "skills" in Path(f).parts)
        and (root / f).is_file()
    ]
    return digest(
        json.dumps({f: digest((root / f).read_bytes()) for f in sorted(files)}).encode()
    )


class EvalModel(LocalModel):
    def __init__(self, name, limit, mode, responses, seen):
        super().__init__(name, limit)
        self.mode, self.responses, self.seen = mode, responses, seen
        self.prompt_hashes = set()

    def __call__(self, instruction, data, schema, image=None):
        self.prompt_hashes.add(
            digest(json.dumps([instruction, schema], sort_keys=True).encode())
        )
        return super().__call__(instruction, data, schema, image)

    def complete(self, payload):
        key = digest(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode())
        attempt = self.seen[key]
        self.seen[key] += 1
        if self.mode == "replay":
            if key not in self.responses or attempt >= len(self.responses[key]):
                raise ValueError(
                    f"No recording for request {key[:12]}. Run the model eval and review the new recording."
                )
            return self.responses[key][attempt]
        result = super().complete(payload)
        self.responses.setdefault(key, []).append(result)
        return result


def run_case(report, name, fn):
    s = Score()
    try:
        fn(s)
    except Exception as exc:
        s.check("execution", False, "case completes", f"{type(exc).__name__}: {exc}")
    if not s.checks:
        s.check("coverage", False, "at least one graded outcome", "empty case")
    report["cases"][name] = s.checks


def suite(report, model, router, cases, empty):
    pages = cases["pages"]
    docs = read_json(report["web_fixture"])

    def retrieval(s):
        web = FrozenWeb(docs)
        with web.installed():
            for control in cases["search_controls"]:
                results = discovery.search(control["query"])
                actual = [host for host, _ in discovery.candidate_urls(results, [])]
                s.check(
                    "scout.query." + control["query"],
                    actual == control["expected"],
                    control["expected"],
                    actual,
                )

    def sourcing(s):
        web = FrozenWeb(docs)
        with web.installed():
            d, drafts, _ = source_job(BRIEF, empty, True, model, router)
        s.check(
            "scout.query",
            len([q for q in web.queries if not q.startswith("site:")]) == 1
            and {"china", "oak", "side", "table"}
            <= set(web.queries[0].lower().split()),
            "one China oak side-table search",
            web.queries,
        )
        s.check(
            "reader.domains",
            sorted(web.reads[: len(pages)]) == sorted(p["url"] for p in pages),
            sorted(p["url"] for p in pages),
            web.reads,
        )
        score_route(s, d["trace"], "source")
        score_source(s, d, drafts, pages)
        source_text = {
            u: unescape(re.sub("<[^>]+>", " ", doc["html"]))
            for u, doc in web.docs.items()
        }
        contaminated = [
            m["id"]
            for m in d["matches"]
            for e in m["evidence"].values()
            if e
            and (
                not e.get("excerpt")
                or e["excerpt"] not in source_text.get(e.get("url"), "")
            )
        ]
        s.check("reader.citations-in-frozen-pages", not contaminated, [], contaminated)
        report["judge_packets"] = [
            {
                "id": m["id"],
                "packet": {
                    "brief": d["brief"],
                    "sources": [
                        source_text[url]
                        for url in dict.fromkeys(
                            [p["url"]]
                            + [
                                e["url"]
                                for c in m.get("research", [])
                                for e in c["evidence"]
                            ]
                        )
                    ],
                    "research": m.get("research", []),
                    "status": m["status"],
                    "open_questions": m["uncertainties"],
                    "rfq": drafts.get(m["id"], ""),
                },
            }
            for m in d["matches"]
            for p in pages
            if p["id"] == m["id"]
        ]
        for p in pages:
            for term in p.get("must_confirm", []):
                gaps = next(
                    (m["uncertainties"] for m in d["matches"] if m["id"] == p["id"]), []
                )
                s.check(
                    "assessor.confirm." + p["id"] + "." + term,
                    any(term in g for g in gaps),
                    term,
                    gaps,
                )

    def follow_up(s):
        fixture = read_json(HERE / "follow-up-web.json")
        brief = dict(
            read_json(BRIEF), item="side table", material="solid walnut", quantity=40
        )
        web = FrozenWeb(fixture)
        # Start with the factory URL. Only follow-up research can retrieve the order record.
        with web.installed():
            d, drafts, _ = source_job(
                ROOT / "examples/reference.png",
                empty,
                True,
                model,
                router,
                supplied=brief,
                urls=(fixture[0]["url"],),
            )
        m = next(row for row in d["matches"] if row["id"] == "tables.example")
        checks = {c["field"]: c for c in m.get("research", [])}
        draft = drafts.get(m["id"], "")
        actions = [e["agent"] for e in d["trace"] if e["ok"]]
        s.check(
            "research.before-outreach",
            "researcher" in actions
            and "writer" in actions
            and max(i for i, a in enumerate(actions) if a == "researcher")
            < actions.index("writer"),
            "follow-up research completed before drafting",
            actions,
        )
        s.check(
            "research.targeted-search",
            any(
                q.startswith("site:tables.example") and "solid walnut" in q
                for q in web.queries
            )
            and fixture[1]["url"] in web.reads,
            "search for walnut and read the supplier project",
            web.queries,
        )
        for field in ("material", "quantity"):
            evidence = checks.get(field, {}).get("evidence", [])
            s.check(
                "research.previous-order." + field,
                any(
                    e.get("url") == fixture[1]["url"]
                    and e.get("excerpt")
                    == "We delivered 50 solid walnut side tables for a hotel renovation."
                    for e in evidence
                )
                and not checks[field].get("question"),
                "cite the previous order and suppress the redundant history request",
                evidence,
            )
        finish = checks.get("finish", {})
        s.check(
            "research.unconfirmed-finish",
            finish.get("outcome") == "unresolved"
            and finish.get("question")
            and finish["question"] in draft
            and any(
                "clear matte lacquer" in q and q.startswith("site:tables.example")
                for q in web.queries
            ),
            "search first, then ask only about the missing history",
            finish,
        )
        s.check(
            "research.partner-accountability",
            "partner_finish" in m
            and "finishing partner" in draft
            and "整单价格和到货日期" in draft,
            "ask the maker to own the complete outsourced finish, price and delivery",
            m.get("partner_finish"),
        )
        s.check(
            "writer.current-order",
            "full order quantity" in draft
            and "arrival date" in draft
            and "到货日期" in draft,
            "request a current commitment despite the historical order",
            draft,
        )
        s.check(
            "research.supplier-isolation",
            not any(
                e["url"] == fixture[2]["url"]
                for c in checks.values()
                for e in c["evidence"]
            ),
            "another supplier cannot resolve the open question",
            web.reads,
        )

    def outage(s):
        with (
            patch.object(
                discovery, "search", side_effect=ValueError("provider unavailable")
            ),
            patch.object(discovery, "page") as reader,
        ):
            d, drafts, _ = source_job(BRIEF, empty, True, model, router)
        attempts = [
            (e["attempt"], e["ok"]) for e in d["trace"] if e["operation"] == "search"
        ]
        s.check(
            "scout.retry-and-stop",
            attempts == [(1, False), (2, False)],
            "two failed attempts",
            attempts,
        )
        s.check(
            "reader.no-invented-suppliers",
            not (reader.called or d["matches"] or drafts),
            "no candidates or RFQs",
            list(drafts),
        )
        s.check(
            "harness.disclose-outage",
            any("provider unavailable" in w for w in d["warnings"]),
            "visible provider failure",
            d["warnings"],
        )

    def quotes(s, gap=None):
        dossier = read_json(ROOT / "example-output/sourcing/dossier.json")
        data = read_json(ROOT / "examples/replies.json")
        if gap == "cost":
            data["replies"] = [
                {
                    "id": "licheng",
                    "body": "Currency USD. Order quantity: 100 pieces. Minimum order: 80 pieces. One sample: USD 60. Production lead time: 42 calendar days. FOB. Unit price: USD 39. Delivery destination: San Diego, CA 92101. Remaining order freight: USD 900. Remaining duty and taxes: pending. Other order fees: USD 150.",
                }
            ]
            gold = {"licheng": {"landed_unit": None, "status": "needs clarification"}}
        elif gap == "arrival":
            reply = data["replies"][0]
            reply["body"] = (
                reply["body"].split("We commit to arrival")[0]
                + "Dispatch from Shanghai on 2027-03-12."
            )
            data["replies"] = [reply]
            gold = {
                "jlc": {
                    "landed_unit": "54.00",
                    "arrival_date": None,
                    "status": "needs clarification",
                }
            }
        else:
            gold = cases["quotes"]
        result = comparison_job(dossier, data, model, router)
        score_route(s, result["trace"], "compare")
        score_quotes(s, result, data["replies"], gold)
        if gap:
            follow = result["rows"][0].get("follow_up", [])
            term = "all-in delivered price" if gap == "cost" else "calendar date"
            s.check(
                "analyst.destination-follow-up",
                any(term in q and dossier["brief"]["destination"] in q for q in follow),
                "ask for the missing term for this destination",
                follow,
            )

    def reference(s):
        visual = inspect(model, {}, (ROOT / "examples/reference.png").read_bytes())
        s.check(
            "vision.product-family",
            re.search(r"\btable\b", visual["product"], re.I),
            "table",
            visual["product"],
        )
        s.check(
            "vision.visible-geometry",
            re.search(r"leg|support", visual["appearance"], re.I),
            "mentions visible legs or supports",
            visual["appearance"],
        )

    run_case(report, "static-search-controls", retrieval)
    run_case(report, "reference-image", reference)
    run_case(report, "china-factory-discovery", sourcing)
    run_case(report, "research-before-supplier", follow_up)
    run_case(report, "provider-outage", outage)
    run_case(report, "bilingual-quotes", quotes)
    run_case(report, "dispatch-without-arrival", lambda s: quotes(s, "arrival"))
    run_case(report, "incomplete-landed-cost", lambda s: quotes(s, "cost"))


def compare_reports(report, previous):
    def outcomes(r):
        return {
            (case, c["name"]): c["passed"]
            for case, checks in r["cases"].items()
            for c in checks
        }

    if report["mode"] != previous["mode"] or report.get("model") != previous.get(
        "model"
    ):
        raise ValueError(
            "Compare reports generated in the same mode with the same model."
        )
    before, after = outcomes(previous), outcomes(report)
    return {
        "regressions": sorted(
            " / ".join(k) for k in after if not after[k] and before.get(k) is True
        ),
        "recovered": sorted(
            " / ".join(k) for k in after if after[k] and before.get(k) is False
        ),
        "missing_cases": sorted(previous["cases"].keys() - report["cases"].keys()),
        "missing_checks": sorted(" / ".join(k) for k in before.keys() - after.keys()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["replay", "model"], default="replay")
    parser.add_argument("--model", default="qwen3.5:4b")
    parser.add_argument(
        "--record",
        action="store_true",
        help="Refresh model responses only after every critical outcome passes.",
    )
    parser.add_argument(
        "--audit",
        type=Path,
        help="Grade an existing CLI sourcing directory without invoking a model.",
    )
    parser.add_argument(
        "--known-china-case",
        action="store_true",
        help="Apply all three fixed supplier labels to a saved URL-based run.",
    )
    parser.add_argument(
        "--report", type=Path, help="Write check-level JSON for CI or comparison."
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        help="Compare with a prior JSON report from the same mode and model.",
    )
    parser.add_argument(
        "--cases",
        type=Path,
        default=HERE / "cases.json",
        help="Alternate reviewed cases in the same schema; keep private holdouts under runs/.",
    )
    parser.add_argument("--web-fixture", type=Path, default=HERE / "web.json")
    args = parser.parse_args()
    if args.record and (
        args.cases.resolve() != (HERE / "cases.json").resolve()
        or args.web_fixture.resolve() != (HERE / "web.json").resolve()
    ):
        parser.error("Only the public golden cases may be recorded in the repository.")
    if args.record and (args.mode != "model" or args.audit):
        parser.error("--record requires --mode model")
    if args.known_china_case and not args.audit:
        parser.error("--known-china-case requires --audit")
    cases = read_json(args.cases)
    agent_root = Path(discovery.__file__).resolve().parents[1]
    report = {
        "version": 1,
        "started": datetime.now(timezone.utc).isoformat(),
        "commit": revision(agent_root),
        "agent_code": file_hashes(sorted((agent_root / "sourcing").glob("*.py"))),
        "evaluator": file_hashes(sorted(HERE.glob("*.py"))),
        "instructions": instructions_digest(agent_root),
        "inputs": file_hashes(
            [
                args.cases,
                HERE / "follow-up-web.json",
                BRIEF,
                ROOT / "examples/reference.png",
                ROOT / "examples/replies.json",
                ROOT / "example-output/sourcing/dossier.json",
            ]
        ),
        "mode": "audit" if args.audit else args.mode,
        "cases": {},
    }
    report["web_fixture"] = str(args.web_fixture.resolve())
    report["inputs"].update(file_hashes([args.web_fixture]))
    responses, seen = {}, Counter()
    if args.audit:

        def audit(s):
            path = args.audit
            d = read_json(path / "dossier.json")
            drafts = {
                p.stem: p.read_text(encoding="utf-8")
                for p in (path / "rfqs").glob("*.txt")
            }
            report["warnings"] = d["warnings"]
            score_source(
                s, d, drafts, cases["pages"] if args.known_china_case else None
            )

        run_case(report, "saved-case", audit)
    else:
        report["model"] = args.model
        fingerprint = report["instructions"]
        if args.mode == "replay":
            recording = read_json(CASSETTE)
            responses = recording["responses"]
            report["model_digest"] = recording["model_digest"]
            run_case(
                report,
                "recording",
                lambda s: s.check(
                    "repo-instructions",
                    recording["instructions"] == fingerprint,
                    recording["instructions"],
                    fingerprint,
                ),
            )
        if args.mode != "replay":
            report["model_digest"] = model_digest(args.model)
        model = EvalModel(args.model, 4500, args.mode, responses, seen)
        router = EvalModel(args.model, 32, args.mode, responses, seen)
        with TemporaryDirectory() as tmp:
            empty = Path(tmp) / "empty.json"
            empty.write_text("[]")
            with offline_boundary(local_inference=args.mode == "model") as violations:
                suite(report, model, router, cases, empty)
            run_case(
                report,
                "network-isolation",
                lambda s: s.check("frozen-inputs-only", not violations, [], violations),
            )
        report["prompt_hashes"] = sorted(model.prompt_hashes | router.prompt_hashes)
        if args.mode == "replay":
            unused = sorted(k for k in responses if seen[k] != len(responses[k]))
            report["cases"]["recording"].append(
                dict(
                    name="model-call-coverage",
                    passed=not unused,
                    expected="all recorded requests exercised",
                    actual=unused,
                )
            )
    report.pop("web_fixture")
    report["request_hashes"] = sorted(seen)
    failed = 0
    for case, checks in report["cases"].items():
        failures = [c for c in checks if not c["passed"]]
        print(
            f"{'FAIL' if failures else 'PASS'} {case} ({len(checks) - len(failures)}/{len(checks)})"
        )
        for c in failures:
            print(f"  {c['name']}: expected {c['expected']!r}, got {c['actual']!r}")
        failed += len(failures)
    if args.baseline:
        changes = compare_reports(report, read_json(args.baseline))
        report["changes"] = changes
        for kind, names in changes.items():
            if names:
                print(kind + ": " + ", ".join(names))
        failed += len(changes["missing_cases"])
    report["failed"] = failed
    report["passed_cases"] = sum(
        all(c["passed"] for c in checks) for checks in report["cases"].values()
    )
    print("History:", save_receipt(report, ROOT / "runs/evals/history"))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if args.record and not failed:
        CASSETTE.write_text(
            json.dumps(
                {
                    "model": args.model,
                    "model_digest": report["model_digest"],
                    "instructions": fingerprint,
                    "responses": responses,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
