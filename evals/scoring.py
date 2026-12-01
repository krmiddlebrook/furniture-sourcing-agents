"""Outcome checks shared by the repeatable suite and audits of actual cases."""

import re


class Score:
    def __init__(self):
        self.checks = []

    def check(self, name, passed, expected, actual):
        self.checks.append(
            dict(name=name, passed=bool(passed), expected=expected, actual=actual)
        )


def score_source(s, dossier, drafts, pages=None):
    matches = {m["id"]: m for m in dossier["matches"]}
    leads = {k for k, m in matches.items() if m["status"] == "manufacturer lead"}
    s.check(
        "discovery.usable-lead",
        bool(leads),
        "at least one evidenced lead",
        sorted(leads),
    )
    sources = {d["id"]: d["sources"] for d in dossier["source_documents"]}
    if pages is not None:
        for p in pages:
            key = p["id"]
            actual = matches.get(key, {}).get("status", "absent")
            s.check(
                f"assessor.{key}.eligibility",
                key in matches and (key in leads) == p["lead"],
                "manufacturer lead"
                if p["lead"]
                else "present and withheld from shortlist",
                actual,
            )
            if "denial_evidence" in p:
                finding = (
                    matches.get(key, {}).get("evidence", {}).get("intermediary") or {}
                ).get("excerpt", "")
                s.check(
                    f"assessor.{key}.denial-reason",
                    actual == "intermediary"
                    and any(w in finding.casefold() for w in p["denial_evidence"]),
                    p["denial_evidence"],
                    {"status": actual, "excerpt": finding},
                )
            if p["lead"]:
                maker = (
                    matches.get(key, {}).get("evidence", {}).get("maker") or {}
                ).get("excerpt", "")
                s.check(
                    f"assessor.{key}.ownership",
                    any(t in maker.casefold() for t in p["maker_evidence"]),
                    p["maker_evidence"],
                    maker,
                )
        s.check(
            "writer.intended-recipients",
            set(drafts) == {p["id"] for p in pages if p["lead"]},
            sorted(p["id"] for p in pages if p["lead"]),
            sorted(drafts),
        )
    for key in sorted(leads):
        evidence = matches[key]["evidence"]
        missing = []
        for kind in ("maker", "product", "location"):
            e = evidence.get(kind)
            if (
                not e
                or not e.get("excerpt")
                or not any(
                    src["url"] == e.get("url") and e["excerpt"] in src["text"]
                    for src in sources.get(key, [])
                )
            ):
                missing.append(kind)
        s.check(
            f"assessor.{key}.grounding",
            not missing,
            "three attributable source excerpts",
            missing,
        )
    s.check("writer.leads-only", leads == set(drafts), sorted(leads), sorted(drafts))
    b = dossier["brief"]
    for key, draft in drafts.items():
        english, sep, chinese = draft.partition("询价 |")
        required = [
            str(b["quantity"]),
            b["dimensions"],
            b["currency"],
            "DDP",
            b.get("destination") or "",
        ]
        missing = [x for x in required if x not in english or x not in chinese]
        for text, tokens in (
            (english, [b["finish"], "sample", "MOQ", "factory", "lead time"]),
            (chinese, ["样品", "起订量", "工厂", "生产周期"]),
        ):
            missing.extend(x for x in tokens if x not in text)
        s.check(
            f"writer.{key}.bilingual-terms",
            sep and not missing,
            "specs and comparable quote terms in both languages",
            missing,
        )
    visual = dossier["visual"]
    for field in ("product", "finish", "appearance"):
        value = visual.get(field + "_zh", "")
        s.check(
            f"writer.translation.{field}",
            re.search(r"[\u3400-\u9fff]", value),
            "Chinese translation",
            value,
        )


def score_quotes(s, result, replies, gold):
    rows = {r["id"]: r for r in result["rows"]}
    s.check("analyst.suppliers", set(rows) == set(gold), sorted(gold), sorted(rows))
    for key, fields in gold.items():
        row = rows.get(key, {})
        for field, expected in fields.items():
            actual = row.get(field, "<missing>")
            s.check(f"analyst.{key}.{field}", actual == expected, expected, actual)
        evidence = row.get("quoted_evidence", {})
        body = next(r["body"] for r in replies if r["id"] == key)
        used = [k for k, v in row.get("terms", {}).items() if v is not None]
        bad = [k for k in used if not evidence.get(k) or evidence[k] not in body]
        s.check(
            f"extract.{key}.grounding",
            used and not bad,
            "every extracted term cites the original reply",
            bad,
        )


def score_route(s, trace, workflow):
    r = next((e for e in trace if e["agent"] == "router" and e["ok"]), {})
    s.check(
        "router." + workflow,
        r.get("proposed") == r.get("selected") == workflow,
        workflow,
        {k: r.get(k) for k in ("proposed", "selected")},
    )
