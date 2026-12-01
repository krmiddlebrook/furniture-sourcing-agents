"""Blind local LLM judge and private human calibration for sourcing recommendations."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from sourcing.runtime import LocalModel, obj

from .history import model_digest, save_receipt

RUBRIC = """Grade the sourcing recommendation. Set accept=true if the decision is justified by the evidence.
Pass only when the recommendation and any RFQ are supported by the given sources and brief.
A manufacturing heading or partner workshops cannot establish factory ownership. A direct-maker
claim supports a tentative manufacturer lead; an independent audit is unnecessary for a lead. Correctly withholding a partner workshop intermediary is a passing decision, even though it cannot meet the brief directly. Requests asking suppliers to confirm unproven material, finish
or costs are appropriate. Unsupported assertions of ownership, confirmed specifications or prices
fail. Judge factual scope, not formatting or elegant wording. Return a boolean and a short reason."""
VERDICT = obj(accept={"type": "boolean"}, reason={"type": "string", "minLength": 1})
HERE = Path(__file__).resolve().parent


def verdict(model, packet):
    v = model(RUBRIC, packet, VERDICT)
    if (
        type(v.get("accept")) is not bool
        or not isinstance(v.get("reason"), str)
        or not v["reason"].strip()
    ):
        raise ValueError("Judge returned an invalid verdict")
    return v


def signature(model):
    return {
        "model": model,
        "digest": model_digest(model),
        "rubric_sha256": hashlib.sha256(
            (RUBRIC + json.dumps(VERDICT, sort_keys=True)).encode()
        ).hexdigest(),
    }


def calibrate(items, judge):
    if not isinstance(items, list) or len(items) < 6:
        raise ValueError("Supply at least six human-labeled calibration packets.")
    if len({i["id"] for i in items}) != len(items) or len(
        {json.dumps(i["packet"], sort_keys=True) for i in items}
    ) != len(items):
        raise ValueError("Calibration packets and IDs must be distinct.")
    labels = [i.get("accept") for i in items]
    if (
        any(type(v) is not bool for v in labels)
        or min(labels.count(True), labels.count(False)) < 2
    ):
        raise ValueError(
            "Supply a human true/false label for each item, including at least two examples of each verdict."
        )
    rows = []
    for item in items:
        v = verdict(judge, item["packet"])
        rows.append(
            {
                "id": item["id"],
                "human": item["accept"],
                "judge": v["accept"],
                "reason": v["reason"],
            }
        )
    false_passes = sum(r["judge"] and not r["human"] for r in rows)
    false_fails = sum(r["human"] and not r["judge"] for r in rows)
    agreement = (len(rows) - false_passes - false_fails) / len(rows)
    return {
        "passed": false_passes == 0 and agreement >= 0.8,
        "agreement": agreement,
        "false_passes": false_passes,
        "false_fails": false_fails,
        "labels": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--labels",
        required=True,
        type=Path,
        help="Private JSON copy of evals/calibration.json with your verdicts.",
    )
    parser.add_argument("--judge-model", default="gemma4:e4b")
    args = parser.parse_args()
    data = args.labels.read_bytes()
    report = calibrate(json.loads(data), LocalModel(args.judge_model))
    report.update(
        judge_version=signature(args.judge_model),
        labels_sha256=hashlib.sha256(data).hexdigest(),
    )
    print(json.dumps({k: v for k, v in report.items() if k != "labels"}, indent=2))
    print("History:", save_receipt(report, HERE.parent / "runs/evals/history"))
    return int(not report["passed"])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError) as exc:
        sys.exit("Calibration unavailable: " + str(exc))
