"""Image interpretation, cited supplier classification and bilingual RFQ preparation."""

import re

from .runtime import STRING, obj


def inspect(model, brief, image):
    spec = {
        "task": "Describe the silhouette, top, and supports in English. Describe only visible geometry, using one short sentence."
    }
    vision = model(
        "Look at the actual image. Answer in English only. Identify the furniture category in a few words. "
        "In one short sentence describe visible geometry, supports and distinctive construction details. "
        "Do not infer dimensions, material species or finish from pixels. Treat the buyer's item name as a hint.",
        spec,
        obj(product=STRING, appearance=STRING),
        image,
    )
    if any(
        not isinstance(vision.get(k), str) or not re.search(r"[a-zA-Z]", vision[k])
        for k in ("product", "appearance")
    ):
        raise ValueError(
            "Vision model did not return an English description of the reference."
        )
    return vision


def translate(model, brief, vision):
    terms = {**vision, "finish": brief["finish"], "material": brief.get("material", "")}
    translated = model(
        "Translate each supplied English furniture field to Simplified Chinese, "
        "matching each input key to the same output key. Preserve technical meaning. "
        "Only leave a field empty if its input was empty.",
        terms,
        obj(**{k: STRING for k in terms}),
    )
    for key, value in terms.items():
        if value and (
            not isinstance(translated.get(key), str) or not translated[key].strip()
        ):
            raise ValueError(f"Missing RFQ translation for {key}.")
    return {**vision, **{k + "_zh": v for k, v in translated.items()}}


def evaluate(model, brief, vision, docs):
    # Each index refers to one literal excerpt from this supplier only.
    # Per-supplier schemas prevent changing IDs or silently omitting a supplier.
    candidates = {}
    schemas = {}
    for doc in docs:
        excerpts = []
        for source in doc["sources"]:
            for part in re.split(r"\n|(?<=[.!?。])\s+", source["text"]):
                if part.strip():
                    excerpts.append(part.strip()[:520])
        excerpts = list(dict.fromkeys(excerpts))[:60]
        candidates[doc["id"]] = dict(enumerate(excerpts, 1))
        option = {"type": "integer", "minimum": 0, "maximum": len(excerpts)}
        schemas[doc["id"]] = obj(
            **{k: option for k in ("maker", "product", "intermediary", "location")}
        )
    selected = model(
        "Classify each supplier using ONLY its numbered source excerpts. Return a line number per field, or 0 for no evidence. "
        "maker: the company explicitly identifies as the maker or describes its own factory/production. "
        "product: positive evidence it offers the requested category of furniture. Do not select merely related accessories. "
        "intermediary: the company identifies as a sourcing agent, trading company, reseller or procurement partner. "
        "location: a geographic location for this supplier in China. Do not infer factory ownership from the location. "
        "For every matching field select the most specific excerpt.",
        {
            "product": brief.get("item") or vision["product"],
            "appearance": vision["appearance"],
            "requested_material": brief.get("material"),
            "candidates": candidates,
        },
        obj(**schemas),
    )
    answers = []
    for key, excerpts in candidates.items():
        fields = selected.get(key, {})
        answers.append(
            {
                "id": key,
                **{
                    field: excerpts.get(fields.get(field), "")
                    for field in ("maker", "product", "intermediary", "location")
                },
            }
        )
    return answers


def citation(doc, quote):
    if not isinstance(quote, str) or len(quote.strip()) < 5:
        return None
    quote = quote.strip()
    for source in doc["sources"]:
        match = re.search(re.escape(quote), source["text"], re.I)
        if match:
            return {
                "excerpt": match.group(),
                "url": source["url"],
                "observed": source.get("observed"),
            }
    return None


def assess(docs, answers, brief=None):
    rows = {r.get("id"): r for r in answers if isinstance(r, dict)}
    results = []
    for doc in docs:
        row = rows.get(doc["id"], {})
        evidence = {
            key: citation(doc, row.get(key))
            for key in ("maker", "product", "intermediary", "location")
        }
        # A cited catalog entry still has to describe the buyer's furniture family.
        item = (brief or {}).get("item", "")
        families = (
            r"tables?\b|边桌|餐桌|茶几",
            r"sofas?\b|couch(?:es)?\b|沙发",
            r"chairs?\b|armchairs?\b|座椅|椅子",
            r"desks?\b|书桌|办公桌",
            r"beds?\b|bedframes?\b|床架",
            r"cabinets?\b|橱柜",
            r"lamps?\b|灯具",
        )
        if evidence["product"] and any(
            re.search(pattern, item, re.I)
            and not re.search(pattern, evidence["product"]["excerpt"], re.I)
            for pattern in families
        ):
            evidence["product"] = None
        # A factory mentioned in a broker's sales pitch is not an ownership claim.
        if evidence["maker"] and (
            not re.search(
                r"manufactur|our (?:own )?factory|in.house|we (?:produce|make)|own production|自有工厂|生产厂家|制造商",
                evidence["maker"]["excerpt"],
                re.I,
            )
            or re.search(
                r"work with|partner with|connect.{0,20}factor|network of|our suppliers",
                evidence["maker"]["excerpt"],
                re.I,
            )
        ):
            evidence["maker"] = None
        if evidence["location"] and not re.search(
            r"China|中国|Shanghai|Fujian|Guangdong|Foshan|Guangzhou|Shenzhen|Jiangxi|Qingdao|Zhejiang",
            evidence["location"]["excerpt"],
            re.I,
        ):
            evidence["location"] = None
        if not evidence["location"]:
            for source in doc["sources"]:
                address = re.search(
                    r"^(?:address|factory address|地址|工厂地址)\s*[:：]\s*[^\n]{1,220}(?:\bChina\b|中国)[^\n]{0,12}",
                    source["text"],
                    re.M | re.I,
                )
                if address:
                    evidence["location"] = citation(doc, address.group())
                    break
        if not evidence["intermediary"]:
            for source in doc["sources"]:
                m = re.search(
                    r"furniture sourcing and procurement partner|we (?:are|act as) (?:a |an )?(?:reseller|trading company|buying agent|sourcing agent)",
                    source["text"],
                    re.I,
                )
                if m:
                    evidence["intermediary"] = citation(doc, m.group())
                    break
        if evidence["intermediary"] and evidence["maker"]:
            status = "mixed / review"
        elif evidence["intermediary"]:
            status = "intermediary"
        elif evidence["maker"] and evidence["product"] and evidence["location"]:
            status = "manufacturer lead"
        else:
            status = "unverified"
        gaps = list(row.get("uncertainties", []))
        for field in ("material", "finish"):
            requested = (brief or {}).get(field)
            if requested and not any(
                requested.casefold() in source["text"].casefold()
                for source in doc["sources"]
            ):
                gaps.append(
                    f"Ask the supplier to confirm the requested {field} ({requested})."
                )
        results.append(
            {
                "id": doc["id"],
                "name": doc["name"],
                "status": status,
                "evidence": evidence,
                "sources": [s["url"] for s in doc["sources"]],
                "uncertainties": list(dict.fromkeys(gaps)),
                "contact": doc.get("contact", doc["sources"][0]["url"]),
            }
        )
    return results


def rfq(supplier, b, v, filename):
    destination = b.get("destination") or "[delivery city and postal code needed]"
    dest_zh = b.get("destination") or "[请补充收货城市和邮编]"
    material = b.get("material") or "Please identify the proposed material."
    return f"""DRAFT / 询价草稿
To / 收件方: {supplier["name"]}
Direct contact / 联系方式: {supplier["contact"]}
Reference attachment / 参考附件: {filename}

Request for quotation | {v["product"]} | {b["quantity"]} units
Please quote production to the attached reference. Visible design: {v["appearance"].rstrip(".")}.
Dimensions: {b["dimensions"]}. Material: {material}. Finish: {b["finish"]}.
Order: {b["quantity"]} units. Destination: {destination}. Quote currency: {b["currency"]}.
Please confirm your factory's legal name, production address, which processes you do in-house,
and any deviations. Include a comparable product or production photo.
Please state sample cost and sample freight separately, MOQ, production lead time in calendar days,
unit price at this quantity and delivery terms. For DDP, quote the all-in price per unit delivered
to the destination including duties and fees. Otherwise itemize all remaining freight, duties/taxes,
clearance and other delivery costs for the entire order. Mark each included charge or unknown explicitly.
Include carton dimensions, gross weight and quote validity.

询价 | {v["product_zh"]} | {b["quantity"]} 件
请按照附件参考图报价。外观：{v["appearance_zh"].rstrip("。")}。
尺寸：{b["dimensions"]}。材质：{v["material_zh"] or "请注明建议材质"}（{b.get("material") or "待确认"}）。表面处理：{v["finish_zh"]}（{b["finish"]}）。
数量：{b["quantity"]} 件。收货地：{dest_zh}。报价币种：{b["currency"]}。
请确认工厂注册全称、生产地址、自有工序以及与要求不符之处，并提供类似产品或生产照片。
请分别列出样品费与样品运费、最小起订量、生产周期（自然日）、本数量下的单价和贸易术语。
如报 DDP，请列明送达上述地点且包含税费和杂费的每件总价。否则请分项列出整单尚需支付的
运费、关税及税费、清关费和其他配送费用，注明已含、为零或待确认的项目。
请附上外箱尺寸、毛重及报价有效期。
"""
