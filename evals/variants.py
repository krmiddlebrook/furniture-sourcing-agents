"""Paired evaluation of two trusted agent revisions with one evaluator and frozen corpus."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from sourcing.runtime import LocalModel

from .history import model_digest, save_receipt
from .judge import calibrate, signature, verdict

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "evals"
# Keep the evaluator from this checkout while loading production sourcing modules from the variant.
LAUNCH = """import evals, runpy, sys
from pathlib import Path
root = Path(sys.argv.pop(1)).resolve()
sys.path.insert(0,str(root))
from sourcing import flow
assert Path(flow.__file__).resolve().parents[1] == root
runpy.run_module('evals',run_name='__main__')
"""


def checkout(ref, destination):
    if ref == "WORKTREE":
        return ROOT
    sha = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", ref + "^{commit}"],
        cwd=ROOT,
        text=True,
    ).strip()
    subprocess.run(
        [
            "git",
            "clone",
            "--quiet",
            "--shared",
            "--no-checkout",
            str(ROOT),
            str(destination),
        ],
        check=True,
    )
    subprocess.run(
        ["git", "checkout", "--quiet", "--detach", sha], cwd=destination, check=True
    )
    return destination


def gate(trials, calibration, repeats):
    if len(trials["A"]) != repeats or len(trials["B"]) != repeats:
        return "HOLD"
    if any(t["failed"] for t in trials["B"]):
        return "FAIL"
    if repeats < 3 or not calibration or not calibration["passed"]:
        return "HOLD"
    if any(not t.get("judgments") for t in trials["B"]):
        return "HOLD"
    if any(not v["accept"] for t in trials["B"] for v in t["judgments"].values()):
        return "FAIL"
    return "PASS"


def paired(args):
    judge = LocalModel(args.judge_model)
    judge_version = signature(args.judge_model)
    if judge_version["digest"] in {
        model_digest(args.model_a),
        model_digest(args.model_b),
    }:
        raise ValueError("Use a judge different from both agents.")
    cal = None
    if args.labels:
        raw = args.labels.read_bytes()
        cal = calibrate(json.loads(raw), judge)
        cal["labels_sha256"] = hashlib.sha256(raw).hexdigest()
    trials = {"A": [], "B": []}
    benchmark_version = None
    expected_judgments = {p["id"] for p in json.loads(args.cases.read_text())["pages"]}
    with TemporaryDirectory() as tmp:
        temp = Path(tmp)
        variants = {
            "A": (checkout(args.a, temp / "a"), args.model_a),
            "B": (checkout(args.b, temp / "b"), args.model_b),
        }
        for i in range(args.repeats):
            for tag in "AB" if i % 2 == 0 else "BA":
                path, model = variants[tag]
                target = temp / f"{tag}-{i}.json"
                result = subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        LAUNCH,
                        str(path),
                        "--mode",
                        "model",
                        "--model",
                        model,
                        "--cases",
                        str(args.cases.resolve()),
                        "--web-fixture",
                        str(args.web_fixture.resolve()),
                        "--report",
                        str(target),
                    ],
                    cwd=ROOT,
                )
                if not target.is_file():
                    raise ValueError(
                        f"Variant {tag} failed to produce a report (exit {result.returncode})."
                    )
                report = json.loads(target.read_text())
                if bool(result.returncode) != bool(report["failed"]):
                    raise ValueError("Run exit code disagrees with its report.")
                current_version = (report["evaluator"], report["inputs"])
                if (
                    benchmark_version is not None
                    and current_version != benchmark_version
                ):
                    raise ValueError(
                        "Evaluator or frozen case inputs changed during A/B. Rerun both variants."
                    )
                benchmark_version = current_version
                packets = report.pop("judge_packets", [])
                if {p["id"] for p in packets} != expected_judgments and not report[
                    "failed"
                ]:
                    raise ValueError(
                        "Incomplete judge coverage on an otherwise passing run."
                    )
                # Send only buyer, sources and candidate output. No variant identity, gold verdict or history.
                report["judgments"] = {
                    p["id"]: verdict(judge, p["packet"]) for p in packets
                }
                trials[tag].append(report)
    outcome = gate(trials, cal, args.repeats)
    summary = {}
    for tag, runs in trials.items():
        summary[tag] = {
            "objective_passes": sum(not r["failed"] for r in runs),
            "runs": len(runs),
            "semantic_passes": sum(
                v["accept"] for r in runs for v in r["judgments"].values()
            ),
            "semantic_verdicts": sum(len(r["judgments"]) for r in runs),
        }
    changed = []
    for index, (a, b) in enumerate(zip(trials["A"], trials["B"]), 1):

        def verdicts(r):
            return {
                case: all(c["passed"] for c in checks)
                for case, checks in r["cases"].items()
            }

        av, bv = verdicts(a), verdicts(b)
        for case in sorted(av.keys() | bv.keys()):
            if av.get(case) != bv.get(case):
                changed.append(
                    {"trial": index, "case": case, "A": av.get(case), "B": bv.get(case)}
                )
    receipt = {
        "gate": outcome,
        "refs": {"A": args.a, "B": args.b},
        "summary": summary,
        "changes": changed,
        "trials": trials,
        "judge": judge_version,
        "calibration": cal,
    }
    print(
        json.dumps({"gate": outcome, "summary": summary, "changes": changed}, indent=2)
    )
    if not cal:
        print("Judge is uncalibrated. Its verdicts are advisory.")
    print("Paired history:", save_receipt(receipt, ROOT / "runs/evals/history"))
    return {"PASS": 0, "FAIL": 1, "HOLD": 2}[outcome]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--a", required=True, help="Baseline Git ref (or WORKTREE)")
    p.add_argument("--b", default="WORKTREE", help="Candidate Git ref (or WORKTREE)")
    p.add_argument("--model-a", default="qwen3.5:4b")
    p.add_argument("--model-b", default="qwen3.5:4b")
    p.add_argument("--judge-model", default="gemma4:e4b")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--labels", type=Path)
    p.add_argument("--cases", type=Path, default=HERE / "cases.json")
    p.add_argument("--web-fixture", type=Path, default=HERE / "web.json")
    args = p.parse_args()
    if args.repeats < 1:
        p.error("--repeats must be positive")
    return paired(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit("Paired eval incomplete: " + str(exc))
