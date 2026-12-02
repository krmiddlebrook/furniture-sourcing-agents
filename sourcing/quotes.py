"""Quote extraction with source spans; deterministic delivered-cost calculations."""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .runtime import obj

TEXT = {"incoterm", "destination", "currency"}
FIELDS = (
    "currency",
    "quantity",
    "moq",
    "sample",
    "lead_days",
    "arrival_date",
    "destination",
    "incoterm",
    "unit_price",
    "ddp_unit",
    "freight_total",
    "duty_total",
    "other_total",
)
DEFINITIONS = {
    "currency": "single quote currency explicitly given (ISO code)",
    "quantity": "order quantity quoted for, distinct from MOQ",
    "moq": "minimum order quantity in pieces",
    "sample": "one sample item cost, excluding sample delivery",
    "lead_days": "production lead time in calendar days; if a range use upper bound; leave out business days",
    "destination": "verbatim delivery city/address; use complete address as quoted",
    "incoterm": "quoted delivery term, such as FOB or DDP",
    "unit_price": "per-unit goods price for the quoted quantity",
    "ddp_unit": "explicit all-in delivered duty paid total per unit; never use an order total",
    "freight_total": "all remaining transport costs for the whole order after the unit price",
    "duty_total": "all remaining duties and taxes for the whole order",
    "other_total": "all remaining clearance, handling and other fees for the whole order",
}


def numeric(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = Decimal(str(value).replace(",", ""))
        return n if n.is_finite() and 0 <= n <= Decimal("1e12") else None
    except (InvalidOperation, ValueError):
        return None


def money(n):
    return format(n.quantize(Decimal(".01"), rounding=ROUND_HALF_UP), "f")


# Clause selection is the only model decision. Field values and citations come from the reply.
FIELD_CUES = {
    "quantity": r"order|quot(?:ed|ation) quant|batch|订单|数量|报价量",
    "moq": r"MOQ|minimum|起订|起定",
    "sample": r"sample|样品|样板",
    "lead_days": r"days?|天|日",
    "unit_price": r"unit|piece|each|单价|每件",
    "ddp_unit": r"unit|piece|each|单价|每件",
    "freight_total": r"freight|shipping|transport|运费|运输",
    "duty_total": r"duty|duties|tax|tariff|关税|税费",
    "other_total": r"other|clearance|remaining fees|其他|清关",
}
CURRENCIES = {
    "美元": "USD",
    "美金": "USD",
    "人民币": "CNY",
    "欧元": "EUR",
    "RMB": "CNY",
}


def clauses(body):
    return [
        part.strip()
        for part in re.split(
            r"[;；。\n]|\.(?=\s|$)|[，,]\s*(?=(?:整单|起订|样品费|MOQ\b|freight\b|dut(?:y|ies)\b|other fees\b))",
            body,
            flags=re.I,
        )
        if part.strip()
    ]


def decode_field(field, clause, destination):
    if field == "currency":
        codes = set(
            re.findall(
                r"\b(?:USD|CNY|RMB|EUR|GBP|CAD|AUD|HKD|JPY|CHF|NZD|SGD)\b", clause, re.I
            )
        )
        codes = {CURRENCIES.get(c.upper(), c.upper()) for c in codes}
        codes.update(v for k, v in CURRENCIES.items() if k in clause)
        return codes.pop() if len(codes) == 1 else None
    if field == "incoterm":
        terms = re.findall(
            r"\b(?:EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b", clause, re.I
        )
        return terms[0].upper() if len(terms) == 1 else None
    if field == "destination":
        return (
            destination
            if destination and destination.casefold() in clause.casefold()
            else None
        )
    if field == "quantity" and re.search(r"minimum|MOQ|起订|起定", clause, re.I):
        return None
    if not re.search(FIELD_CUES[field], clause, re.I):
        return None
    if re.search(r"[%％]", clause):
        return None
    if re.search(
        r"estimated?|approximately|subject to|roughly|约为|预计|估算", clause, re.I
    ):
        return None
    if field == "lead_days" and re.search(r"working|business|工作日", clause, re.I):
        return None
    if field.endswith("_total") and re.search(
        r"per (?:unit|piece)|each|/pc|每件", clause, re.I
    ):
        return None
    if field == "ddp_unit" and (
        not re.search(r"DDP|完税|含税到门", clause, re.I)
        or re.search(r"exclu|subject to|不含|另计", clause, re.I)
    ):
        return None
    if field == "sample" and re.search(
        r"sample (?:shipping|freight)(?: cost)?[: ]+[$\d]|样品运费[：:]?\s*[¥￥$0-9]",
        clause,
        re.I,
    ):
        return None
    numbers = re.findall(r"(?<![\d.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?!\d|\.\d)", clause)
    if len(numbers) != 1 or numeric(numbers[0]) is None:
        return None
    return numbers[0].replace(",", "")


def arrival_from_reply(lines, destination):
    """Accept one explicit calendar date for arrival at the buyer's destination."""
    if not destination:
        return None
    found = {}
    for line in lines:
        if destination.casefold() not in line.casefold() or not re.search(
            r"\b(?:arriv(?:e|es|al)|deliver(?:ed|y) (?:on|by|date))\b|送达|到货",
            line,
            re.I,
        ):
            continue
        if re.search(
            r"estimate|approx|subject to|tentative|pending|target|cannot|unconfirmed|not |port of|airport|sample|if |预计|暂定|样品|不能|港口|待定",
            line,
            re.I,
        ):
            continue
        dates = re.findall(
            r"(?<!\d)(\d{4})[-年](\d{1,2})[-月](\d{1,2})(?:日)?(?!\d)", line
        )
        if len(dates) != 1 or re.search(
            r"\b(?:dispatch|depart|expires?|valid until)\b|发货|有效期", line, re.I
        ):
            continue
        try:
            found[date(*map(int, dates[0])).isoformat()] = line
        except ValueError:
            continue
    return next(iter(found.items())) if len(found) == 1 else None


def extract(model, items, destination):
    selections = {}
    documents = {}
    for item in items:
        lines = clauses(item["body"])
        documents[item["id"]] = dict(enumerate(lines, 1))
        choice = {"type": "integer", "minimum": 0, "maximum": len(lines)}
        selections[item["id"]] = obj(
            **{
                field: {**choice, "description": desc}
                for field, desc in DEFINITIONS.items()
            }
        )
    selected = model(
        "You label clauses in supplier replies. For EVERY requested field, select the NUMBER of the clause "
        "that explicitly states that field, or 0 if absent, ambiguous or conditional. Choose clause numbers, "
        "never the commercial values themselves. Currency and incoterm may use the same line as another field. "
        "ddp_unit needs the duty-paid delivered per-piece price. For a non-DDP quote identify the order totals "
        "for freight, duty/taxes and all other fees separately. Read Chinese as well as English.",
        documents,
        obj(**selections),
    )
    results = {}
    for item in items:
        key = item["id"]
        values = dict.fromkeys(FIELDS)
        evidence = {}
        for field, index in selected.get(key, {}).items():
            line = documents[key].get(index)
            if field in values and line:
                value = decode_field(field, line, destination)
                if value is not None:
                    values[field] = value
                    evidence[field] = line
        # A standalone DDP address establishes both fields. Recover a missing
        # label only when the reply contains no competing trade term.
        trade_terms = {
            decode_field("incoterm", line, destination)
            for line in documents[key].values()
        } - {None}
        if destination and trade_terms == {"DDP"}:
            delivery = next(
                (
                    line
                    for line in documents[key].values()
                    if re.fullmatch(
                        r"DDP\s+" + re.escape(destination.strip()), line, re.I
                    )
                ),
                None,
            )
            if delivery:
                for field, value in (("incoterm", "DDP"), ("destination", destination)):
                    if not values[field]:
                        values[field], evidence[field] = value, delivery
        arrival = arrival_from_reply(documents[key].values(), destination)
        if arrival:
            values["arrival_date"], evidence["arrival_date"] = arrival
        # A separate caveat about delivery charges can invalidate a DDP price.
        for line in documents[key].values():
            if re.search(r"sample|样品", line, re.I):
                continue
            if re.search(
                r"freight|shipping|dut(?:y|ies)|tax|clearance|delivery (?:cost|charge)|fees|运费|税费|清关",
                line,
                re.I,
            ) and re.search(
                r"exclud|excluding|not included|additional|pending|unknown|to be (?:confirmed|quoted)|另计|不含|待定",
                line,
                re.I,
            ):
                values["ddp_unit"] = None
                evidence.pop("ddp_unit", None)
        # A figure quoted in a different currency cannot inherit the primary currency.
        for field, basis in list(evidence.items()):
            if field in {
                "sample",
                "unit_price",
                "ddp_unit",
                "freight_total",
                "duty_total",
                "other_total",
            }:
                code = decode_field("currency", basis, destination)
                if code and code != values["currency"]:
                    values[field] = None
                    del evidence[field]
        results[key] = (values, evidence)
    return results


def compare(fields, b):
    issues = []

    def amount(key, integer=False, positive=False):
        n = numeric(fields.get(key))
        if (
            n is None
            or (integer and n != n.to_integral_value())
            or (positive and n == 0)
        ):
            issues.append(key)
            return None
        return n

    def label(key):
        value = fields.get(key)
        return value.strip() if isinstance(value, str) else ""

    currency = label("currency").upper()
    destination = label("destination")
    terms = label("incoterm").upper()
    if not currency or currency != b["currency"]:
        issues.append("currency")
    if (
        not b.get("destination")
        or not destination
        or " ".join(destination.casefold().split())
        != " ".join(b["destination"].casefold().split())
    ):
        issues.append("destination")
    quantity = amount("quantity", True, True)
    if quantity is not None and quantity != b["quantity"]:
        issues.append("quantity")
    same_basis = not issues
    moq = amount("moq", True, True)
    if moq and moq > b["quantity"]:
        issues.append("MOQ exceeds requested quantity")
    sample = amount("sample")
    lead = amount("lead_days", True, True)
    arrival = label("arrival_date")
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", arrival):
            raise ValueError
        date.fromisoformat(arrival)
    except ValueError:
        issues.append("arrival_date")
        arrival = None
    landed = None
    if terms == "DDP":
        landed = amount("ddp_unit", positive=True)
    elif terms in {
        "EXW",
        "FCA",
        "FAS",
        "FOB",
        "CFR",
        "CIF",
        "CPT",
        "CIP",
        "DAP",
        "DPU",
    }:
        price = amount("unit_price", positive=True)
        extras = [amount(k) for k in ("freight_total", "duty_total", "other_total")]
        if quantity and price is not None and None not in extras:
            landed = price + sum(extras) / quantity
    else:
        issues.append("incoterm")
    status = "needs clarification"
    if landed is not None and not issues:
        status = (
            "within target"
            if landed <= Decimal(str(b["target_landed_cost"]))
            else "above target"
        )
    follow_up = []
    dest = b.get("destination") or "the buyer’s delivery address"
    if any(
        i in issues
        for i in (
            "ddp_unit",
            "freight_total",
            "duty_total",
            "other_total",
            "unit_price",
            "incoterm",
            "destination",
            "quantity",
            "currency",
        )
    ):
        follow_up.append(
            f"Please quote the all-in delivered price in {b['currency']} for {b['quantity']} units to {dest}, including freight, duties, clearance and final delivery."
        )
    if not arrival or not same_basis:
        follow_up.append(
            f"What calendar date can you commit to for arrival of {b['quantity']} units at {dest}? Please include the destination with the date (YYYY-MM-DD)."
        )
    for field, question in (
        ("moq", "What is the minimum order quantity?"),
        (
            "MOQ exceeds requested quantity",
            f"Can you quote the requested {b['quantity']} units?",
        ),
        ("sample", "What is the sample cost?"),
        ("lead_days", "What is the production lead time in calendar days?"),
    ):
        if field in issues:
            follow_up.append(question)
    return {
        "arrival_date": arrival if same_basis else None,
        "follow_up": follow_up,
        "sample": money(sample) if sample is not None else None,
        "moq": int(moq) if moq is not None else None,
        "lead_days": int(lead) if lead else None,
        "currency": currency or None,
        "incoterm": terms or None,
        "landed_unit": money(landed) if landed is not None and same_basis else None,
        "status": status,
        "issues": issues,
    }


def compare_replies(replies, matches, brief, budget, model):
    if not isinstance(replies, list) or not replies:
        raise ValueError("Supply one or more reply objects.")
    eligible = {r["id"] for r in matches if r["status"] == "manufacturer lead"}
    ids = set()
    parsed = {}
    notes = {}
    raw = []
    for reply in replies:
        if not isinstance(reply, dict) or not isinstance(reply.get("id"), str):
            raise ValueError("Each reply needs a unique supplier id.")
        key = reply["id"]
        if key in ids or key not in eligible:
            raise ValueError(f"Unknown, duplicate or unqualified supplier: {key}")
        ids.add(key)
        if ("fields" in reply) == ("body" in reply):
            raise ValueError("Provide exactly one of fields or body per reply.")
        if "fields" in reply:
            if not isinstance(reply["fields"], dict) or set(reply["fields"]) - set(
                FIELDS
            ):
                raise ValueError(
                    "Invalid quote fields. See the example or field reference."
                )
            parsed[key] = (reply["fields"], {})
        else:
            body = reply["body"]
            if not isinstance(body, str) or not body.strip() or len(body) > 6000:
                raise ValueError("Reply text must be between 1 and 6000 characters.")
            raw.append({"id": key, "body": body})
            notes[key] = body
    if len(raw) > 9:
        raise ValueError(
            "Compare up to nine free-text replies per run, or supply structured fields."
        )
    for offset in range(0, len(raw), 3):
        parsed.update(
            budget.call(
                "extract",
                "parse",
                extract,
                model,
                raw[offset : offset + 3],
                brief.get("destination", ""),
            )
        )

    def calculate():
        rows = []
        for key, (fields, evidence) in parsed.items():
            row = compare(fields, brief)
            row.update(
                id=key,
                terms=fields,
                quoted_evidence=evidence,
                original_reply=notes.get(key),
            )
            rows.append(row)
        return sorted(
            rows,
            key=lambda r: (
                r["status"] == "needs clarification",
                Decimal(r["landed_unit"]) if r["landed_unit"] else Decimal("Infinity"),
                r["id"],
            ),
        )

    return budget.call("analyst", "compare", calculate)
