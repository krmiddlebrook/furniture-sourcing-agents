"""Run the two routed jobs and publish complete local case directories atomically."""

import json
import re
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory

from . import discovery
from .factories import assess, evaluate, inspect, rfq, translate
from .research import research_lead
from .quotes import compare_replies, numeric
from .runtime import AgentStopped, Budget, route


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_brief(path, supplied=None):
    b = (
        read_json(path)
        if supplied is None
        else {**supplied, "reference": Path(path).name}
    )
    if not isinstance(b, dict):
        raise ValueError("Expected a JSON brief object.")
    for k in ("reference", "dimensions", "finish"):
        if not isinstance(b.get(k), str) or not b[k].strip():
            raise ValueError(f"Missing {k}")
    if type(b.get("quantity")) is not int or b["quantity"] <= 0:
        raise ValueError("Quantity must be a positive integer.")
    if not numeric(b.get("target_landed_cost")):
        raise ValueError("Target landed cost must be a positive per-unit amount.")
    b.setdefault("currency", "USD")
    if not isinstance(b["currency"], str) or not re.fullmatch(
        "[A-Z]{3}", b["currency"]
    ):
        raise ValueError("Provide an uppercase three-letter currency code.")
    for k in ("item", "material", "destination"):
        if not isinstance(b.get(k, ""), str):
            raise ValueError(f"Expected text for {k}.")
    image_path = Path(path).resolve().parent / b["reference"]
    if not 0 < image_path.stat().st_size <= 12 * 1024 * 1024:
        raise ValueError("Use a PNG or JPEG image under 12 MiB.")
    image = image_path.read_bytes()
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        b["reference"] = "reference.png"
    elif image.startswith(b"\xff\xd8\xff"):
        b["reference"] = "reference.jpg"
    else:
        raise ValueError("Expected PNG or JPEG image content.")
    return b, image


def shortlist(docs, visual, brief):
    terms = set(
        re.findall(
            r"[\w]+",
            " ".join(
                [visual["product"], brief.get("material", ""), brief["finish"]]
            ).lower(),
        )
    )

    def score(doc):
        words = set(
            re.findall(r"[\w]+", " ".join(s["text"] for s in doc["sources"]).lower())
        )
        return len(words & terms)

    return sorted(docs, key=score, reverse=True)


def assess_batches(budget, model, brief, visual, docs):
    answers, used, batches = [], [], []
    size = 0
    for doc in shortlist(docs, visual, brief):
        encoded_size = len(json.dumps(doc["sources"], ensure_ascii=False))
        if encoded_size > 14000:
            raise ValueError(
                f"Trim excerpts for {doc['id']} to under 14000 characters."
            )
        if not batches or size + encoded_size > 14000 or len(batches[-1]) >= 8:
            if len(batches) == 3:
                break
            batches.append([])
            size = 0
        batches[-1].append(doc)
        size += encoded_size
        used.append(doc)
    for batch in batches:
        answers.extend(
            budget.call("assessor", "evaluate", evaluate, model, brief, visual, batch)
        )
    return assess(used, answers, {**brief, "item": visual["product"]}), len(docs) - len(
        used
    )


def source_job(
    path, catalog_path, web, model, router, supplied=None, urls=(), *, progress=None
):
    brief, image = load_brief(path, supplied)
    budget = Budget()
    warnings = []
    discovery_mode = "local catalog" + (" + supplied URLs" if urls else "")
    if len(urls) > 3:
        raise ValueError("The page reader can read up to three source URLs per job.")
    pending = [(discovery.domain(url), url) for url in urls]
    if progress:
        progress("router")
    for worker in route(budget, "source", router):
        if progress and (worker != "reader" or pending):
            progress(worker)
        if worker == "vision":
            vision = budget.call(worker, "inspect", inspect, model, brief, image)
            vision["appearance"] = vision["appearance"].rstrip("., ")
            if brief.get("item"):
                vision["product"] = brief["item"]
        elif worker == "scout":
            docs = budget.call(worker, "catalog", discovery.catalog, catalog_path)
            if web and len(pending) < 3:
                try:
                    hits = budget.call(
                        worker,
                        "search",
                        discovery.search,
                        vision["product"] + " " + brief.get("material", ""),
                    )
                    queued = {host for host, _ in pending}
                    discovered = [
                        entry
                        for entry in discovery.candidate_urls(hits, docs)
                        if entry[0] not in queued
                    ][: 3 - len(pending)]
                    pending.extend(discovered)
                    discovery_mode += " + web search"
                    if not discovered:
                        warnings.append("Web search returned no new supplier domains.")
                except (ValueError, OSError, HTTPException) as exc:
                    warnings.append(
                        f"Live discovery unavailable ({exc}). Used available evidence."
                    )
        elif worker == "reader":
            for host, url in pending:
                try:
                    document = budget.call(worker, "page", discovery.page, url)
                    existing = next(
                        (
                            doc
                            for doc in docs
                            if any(
                                discovery.domain(s["url"]) == host
                                for s in doc["sources"]
                            )
                        ),
                        None,
                    )
                    if existing:
                        existing["sources"].append(document)
                        continue
                    docs.append(
                        {
                            "id": host,
                            "name": host,
                            "sources": [document],
                            "contact": url,
                        }
                    )
                except AgentStopped as exc:
                    warnings.append(
                        f"Could not read {url} ({exc}). Skipped remaining pages."
                    )
                    break
                except (ValueError, OSError, HTTPException) as exc:
                    warnings.append(f"Could not read {url} ({exc}).")
        elif worker == "assessor":
            matches, skipped = assess_batches(budget, model, brief, vision, docs)
            if skipped:
                warnings.append(
                    f"{skipped} lower-ranked records exceeded this job's assessment budget."
                )
        elif worker == "researcher":
            by_id = {doc["id"]: doc for doc in docs}
            for match in matches:
                if match["status"] == "manufacturer lead":
                    research_lead(
                        match, by_id[match["id"]], brief, vision["product"], web, budget
                    )
        elif worker == "writer":
            leads = [m for m in matches if m["status"] == "manufacturer lead"]
            vision = budget.call(worker, "translate", translate, model, brief, vision)
            drafts = budget.call(
                worker,
                "draft",
                lambda: {
                    m["id"]: rfq(m, brief, vision, brief["reference"]) for m in leads
                },
            )
    dossier = {
        "version": 1,
        "kind": "sourcing-case",
        "created": datetime.now(timezone.utc).isoformat(),
        "brief": brief,
        "reference_sha256": sha256(image).hexdigest(),
        "visual": vision,
        "discovery": discovery_mode,
        "matches": matches,
        "source_documents": docs,
        "warnings": warnings,
        "trace": budget.trace,
    }
    return dossier, drafts, image


def comparison_job(dossier, data, model, router):
    if dossier.get("kind") != "sourcing-case" or dossier.get("version") != 1:
        raise ValueError("Expected dossier.json from a sourcing run.")
    if not isinstance(data, dict) or type(data.get("simulation", False)) is not bool:
        raise ValueError('Expected {"simulation": false, "replies": [...]}')
    budget = Budget()
    plan = route(budget, "compare", router)
    if plan != ("extract", "analyst"):
        raise ValueError("Invalid comparison plan")
    rows = compare_replies(
        data.get("replies"), dossier["matches"], dossier["brief"], budget, model
    )
    return {
        "version": 1,
        "kind": "quote-comparison",
        "simulation": data.get("simulation", False),
        "case_created": dossier["created"],
        "reference_sha256": dossier["reference_sha256"],
        "brief": dossier["brief"],
        "rows": rows,
        "trace": budget.trace,
    }


def json_text(data):
    return json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def publish(out, files):
    out = Path(out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        raise ValueError(f"Output directory exists. Choose a new --out path: {out}")
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "case"
        stage.mkdir()
        for name, content in files.items():
            p = stage / name
            p.parent.mkdir(exist_ok=True, parents=True)
            if isinstance(content, bytes):
                p.write_bytes(content)
            else:
                p.write_text(content, encoding="utf-8")
        stage.rename(out)
    return out


def sourcing_report(d, drafts):
    leads = len(drafts)
    visual = d["visual"]
    lines = [
        "# Furniture sourcing case",
        "",
        f"The search covered {len(d['matches'])} {'supplier' if len(d['matches']) == 1 else 'suppliers'} using the {d['discovery']}. "
        f"It produced {leads} bilingual {'RFQ' if leads == 1 else 'RFQs'} for leads with cited manufacturing, product and location evidence. "
        "Matches rely on public supplier statements. Factory identity, exact specifications and commercial terms need confirmation.",
        "",
        f"Reference interpretation: {visual['product']}. {visual['appearance'].rstrip('.')}.",
        "",
        f"Buyer specification: {d['brief']['dimensions']}, {d['brief']['finish']}, {d['brief']['quantity']} pieces. "
        f"Target delivered unit cost: {d['brief']['currency']} {d['brief']['target_landed_cost']}.",
        "",
    ]
    for m in d["matches"]:
        lines += [f"## {m['name']} | {m['status']}", ""]
        for key, e in m["evidence"].items():
            if e:
                lines.append(
                    f"- {key.title()} evidence: “{e['excerpt']}” ([source]({e['url']}))."
                )
        if not any(m["evidence"].values()):
            lines.append(
                f"- Insufficient qualifying evidence. [Candidate source]({m['sources'][0]})"
            )
        for check in m.get("research", []):
            lines.append(
                f"- Research ({check['outcome']}, {check['scope']}): {check['query']}"
            )
            for e in check["evidence"]:
                lines.append(f"  - “{e['excerpt']}” ([supplier record]({e['url']})).")
            if claim := check.get("capacity_claim"):
                lines.append(
                    f"  - Stated batch size: “{claim['excerpt']}” ([supplier record]({claim['url']}))."
                )
            if check.get("error"):
                lines.append(f"  - {check['error']}")
        for gap in m["uncertainties"]:
            lines.append(f"- To confirm: {gap}")
        if m["id"] in drafts:
            lines.append(
                f"- [English and Chinese RFQ draft](rfqs/{m['id']}.txt) · Attach [{d['brief']['reference']}]({d['brief']['reference']})"
            )
        lines.append("")
    lines.extend(d["warnings"])
    return "\n".join(lines).rstrip() + "\n"


def comparison_report(c):
    b = c["brief"]
    title = "SIMULATED quote comparison" if c["simulation"] else "Quote comparison"
    lines = [
        f"# {title}",
        "",
        f"Requested {b['quantity']} units delivered to {b.get('destination') or 'destination pending'}. "
        f"Target per unit: {b['currency']} {b['target_landed_cost']}. Amounts use each reply's stated currency. "
        "The comparison uses delivered unit prices or adds remaining freight, duties and fees to the goods price. Sample charges are separate. Missing terms require clarification. Confirm the quoted terms with the supplier before ordering.",
        "",
        "| Supplier | Sample | MOQ | Lead (calendar days) | Landed/unit | Arrival at destination | Status |",
        "| --- | ---: | ---: | ---: | ---: | --- | --- |",
    ]
    for row in c["rows"]:

        def val(k):
            return row[k] if row[k] is not None else "unknown"

        lines.append(
            f"| {row['id']} | {val('currency')} {val('sample')} | {val('moq')} | {val('lead_days')} | "
            f"{val('currency')} {val('landed_unit')} | {row.get('arrival_date') or 'unconfirmed'} | {row['status']} |"
        )
    for r in c["rows"]:
        lines += ["", f"## {r['id']}", ""]
        if r["issues"]:
            lines.append("Clarify: " + ", ".join(r["issues"]) + ".")
        lines.extend("- " + q for q in r.get("follow_up", []))
        for k, s in r["quoted_evidence"].items():
            lines.append(f"- {k}: “{s}”")
        if not r["quoted_evidence"] and r["original_reply"] is None:
            lines.append(
                "Source: user-entered structured terms, preserved in comparison.json."
            )
    return "\n".join(lines).rstrip() + "\n"
