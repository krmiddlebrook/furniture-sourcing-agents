"""Look for prior comparable orders before asking a shortlisted factory for evidence."""

import re

from . import discovery
from .runtime import AgentStopped


HISTORY = re.compile(
    r"\b(?:we |our (?:factory|workshop) )(?:previously |recently )?(?:shipped|delivered|completed|built|produced|finished|manufactured)\b|我们(?:曾|已)?(?:交付|生产)",
    re.I,
)
UNCERTAIN = re.compile(
    r"\b(?:not|never|no|without|unable|cannot|planned|could|if|sample only|partner factory|would)\b|未曾|没有|计划",
    re.I,
)
PARTNER_FINISH = re.compile(
    r"partner.{0,24}(?:lacquer|finish|coating)|(?:lacquer|finish|coating).{0,35}(?:partner|outsource)|合作.{0,12}(?:喷漆|涂装)",
    re.I,
)


def partner_disclosure(text):
    """Keep the supplier's literal affirmative statement about partner finishing."""
    for clause in re.split(r"[\n。！？]|(?<=[.!?])\s+", text or ""):
        if PARTNER_FINISH.search(clause) and not re.search(
            r"\b(?:not|never|no|without|whether|if|might|could)\b|不(?:由|使用|外包)|是否|[?？]",
            clause,
            re.I,
        ):
            return clause.strip()
    return None


def tokens_match(value, text):
    return all(
        re.search(r"(?<!\w)" + re.escape(word) + r"s?(?!\w)", text, re.I)
        for word in re.findall(r"\w+", value)
    )


def inspect_records(records, field, brief, product):
    evidence = []
    for src in records:
        for line in re.split(r"\n|(?<=[.!?。])\s+", src["text"]):
            line = line.strip()
            if not (
                HISTORY.search(line) and tokens_match(product, line)
            ) or UNCERTAIN.search(line):
                continue
            if field == "quantity":
                # Bind the count to the requested product or to an explicit piece count.
                quantities = re.findall(
                    r"\b(\d[\d,]*)\s+(?:units?\b|pieces?\b|(?:[\w-]+ ){0,4}"
                    + re.escape(product)
                    + r"s?\b)",
                    line,
                    re.I,
                )
                fits = any(
                    int(n.replace(",", "")) >= brief["quantity"] for n in quantities
                )
            else:
                fits = tokens_match(brief[field], line)
                if field == "material" and re.search(
                    r"\b(?:stain(?:ed)?|veneer|effect|tone|look)\b", line, re.I
                ):
                    fits = False
            if fits:
                evidence.append(
                    {
                        "url": src["url"],
                        "excerpt": line,
                        "observed": src.get("observed"),
                    }
                )
                break
    return evidence[:3]


def research_lead(match, doc, brief, product, web, budget):
    host = discovery.domain(doc["sources"][0]["url"])
    records = [
        s
        for s in [*doc["sources"], *doc.get("research_sources", [])]
        if discovery.domain(s["url"]) == host
    ]
    reads = {s["url"] for s in records}
    checks = match["research"] = []
    questions = []
    # Keep qualification concerns other than the material/finish handled below.
    match["uncertainties"] = [
        u
        for u in match["uncertainties"]
        if not u.startswith("Ask the supplier to confirm the requested ")
    ]
    for field in ("material", "finish", "quantity"):
        value = brief.get(field)
        if not value:
            continue
        term = f"{value} pieces" if field == "quantity" else value
        query = f"site:{host} {product} {term} past orders delivered projects"
        check = dict(
            field=field,
            query=query,
            scope="supplier website and saved records"
            if web
            else "saved supplier records",
            checked=[],
            evidence=[],
            outcome="unresolved",
        )
        checks.append(check)
        try:
            check["evidence"] = budget.call(
                "researcher", "archive", inspect_records, records, field, brief, product
            )
            check["checked"] = list(dict.fromkeys(s["url"] for s in records))
            if web and not check["evidence"]:
                hits = budget.call(
                    "researcher", "search", discovery.search_query, query
                )
                new_pages = 0
                for hit in hits:
                    url = hit.get("url", "")
                    try:
                        same_factory = discovery.domain(url) == host
                    except ValueError:
                        continue
                    if not same_factory or url in reads:
                        continue
                    reads.add(url)
                    check["checked"].append(url)
                    src = budget.call("researcher", "page", discovery.page, url)
                    records.append(src)
                    doc.setdefault("research_sources", []).append(src)
                    check["evidence"] = inspect_records([src], field, brief, product)
                    new_pages += 1
                    if check["evidence"] or new_pages >= 2:
                        break
        except AgentStopped as exc:
            check["error"] = str(exc)
            check["outcome"] = "research unavailable"
    for check in checks:
        # A page opened for a later question can answer an earlier one.
        field = check["field"]
        value = brief[field]
        term = f"{value} pieces" if field == "quantity" else value
        if check["outcome"] != "research unavailable":
            check["checked"] = list(dict.fromkeys(s["url"] for s in records))
            check["evidence"] = inspect_records(records, field, brief, product)
        if check["evidence"]:
            check["outcome"] = "prior order found"
        elif (
            field == "material"
            and (product_claim := match.get("evidence", {}).get("product"))
            and tokens_match(value, product_claim["excerpt"])
            and not re.search(
                r"\b(?:not|no|stain|veneer|tone|look|effect)\b",
                product_claim["excerpt"],
                re.I,
            )
        ):
            check["outcome"] = "listed for this product"
            check["evidence"] = [product_claim]
        elif field == "quantity" and check["outcome"] == "unresolved":
            for src in records:
                # A supplier's stated batch size is useful context even with no completed order on file.
                for line in src["text"].splitlines():
                    size = re.search(
                        r"\b(?:batches|orders) of (\d+)\+? (?:pieces|units)\b",
                        line,
                        re.I,
                    )
                    if size and not UNCERTAIN.search(line) and int(size[1]) >= value:
                        check["capacity_claim"] = {
                            "excerpt": line,
                            "url": src["url"],
                            "observed": src.get("observed"),
                        }
                        break
                if "capacity_claim" in check:
                    break
        if not check["evidence"]:
            question = f"Please provide a past {product} order showing {term}."
            check["question"] = question
            questions.append(question)
    for src in records:
        partner = partner_disclosure(src["text"])
        if partner:
            match["partner_finish"] = {
                "excerpt": partner,
                "url": src["url"],
                "observed": src.get("observed"),
            }
            questions.append(
                "Finishing involves a partner. Confirm who finishes this order and which factory guarantees its price, quantity and arrival date."
            )
            break
    match["uncertainties"].extend(questions)
