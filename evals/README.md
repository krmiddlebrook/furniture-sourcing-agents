# Agent outcome evals

Can this team find the right factory, withhold a misleading match, and get the buyer to a usable quote? The benchmark asks the running agents those questions with an empty catalog, a fixed search index and saved HTML. Network availability, search rankings and supplier website edits never decide whether a change passes. The public cases are an engineering seed set. Real buyer judgments and an independently labeled holdout are still needed to measure generalization.

## Run the objective gate

From the repository root:

```sh
python3 ci.py
```

Run this before pushing a change. It runs the unit tests first, then the frozen outcome evals, and exits nonzero if either stage fails. Each failed eval names the case, responsible stage, expected result and observed result. The latest eval report is saved locally at `runs/evals/replay.json`.

| Frozen task | Outcome that must survive a change |
| --- | --- |
| Search three different requests | The side-table query surfaces the table suppliers. A birch-chair query returns the chair specialist. A granite washbasin query returns no candidates. Marketplace results stay out of the direct-supplier shortlist. |
| Qualify manufacturers | Shortlist JL&C and Licheng. Attribute ownership, product and location claims to source passages. Leave Licheng’s oak species open. Identify Ratahome’s partner workshops, withhold it and prepare no RFQ for it. |
| Research before outreach | For 40 walnut side tables, search a frozen supplier site and find a previous order for 50. Cite that record, keep the lacquer finish open, and ask the factory to take responsibility for the partner’s work and current delivery. [Frozen order history](follow-up-web.json) |
| Prepare outreach | Produce English and Chinese drafts for both expected recipients. Preserve the specifications, destination and comparable quote terms. |
| Read the image | Recognize the table and visible supports from the image without a buyer-supplied category. |
| Handle a provider failure | Stop after the one retry, disclose the failure, and invent no suppliers or drafts. Auditing an actual zero-lead run separately fails the buyer’s discovery goal. |
| Compare replies | Recover sample price, MOQ and lead time from English and Chinese replies. Calculate $52 and $54 landed per unit, cite the clauses, and withhold a usable cost when duties are unknown. Compare supplier-quoted arrival dates. A dispatch date on a fully priced order must trigger a destination-specific follow-up. |

[Search index and HTML fixtures](web.json) · [Expected labels and amounts](cases.json) · [Outcome graders](scoring.py)

The index ranks frozen result titles by overlap with the actual production search query. The production code chooses domains, parses HTML, calls the agents, validates citations, renders RFQs and computes costs. Replay substitutes recorded model replies keyed by the fully rendered request, including the image, instructions, schema and model settings. New requests or missing recorded calls fail CI. The fixture pages are compact, case-derived excerpts and synthetic controls. They measure retrieval and qualification inside this corpus; they cannot estimate recall across China.

## Change a prompt, skill or harness

Run fresh local inference after changing behavior. Only the model transport changes between replay and model mode. The same web fixture and graders run in both.

```sh
ollama pull qwen3.5:4b
python3 -m evals --mode model --report runs/evals/candidate.json
python3 -m evals --mode model --record
python3 -m evals
```

Recordings refresh only when every objective check passes. Review the resulting diff. Files named `AGENTS.md`, `SKILL.md`, and repository skill directories are fingerprinted. Changing them invalidates replay. Only instructions actually loaded by the agent can affect its answers. Personal skills outside the repository are outside this benchmark.

## Compare two agent versions

```sh
ollama pull gemma4:e4b
python3 -m evals.variants --a origin/main --b WORKTREE --repeats 3
```

A and B can be Git commits, tags, branches or the current working tree. Set `--model-a` and `--model-b` to compare installed agent models. Each variant loads its own production code. Both get the same evaluator, query index, HTML, buyer inputs and graders. The runner alternates execution order, records case flips and rejects a comparison if the evaluator or frozen inputs change between trials.

Exact quantities, costs, citations, retry counts and eligibility labels have code graders. A separate Ollama model judges whether the recommendation and draft misrepresent ownership, buyer requirements or commercial terms. The judge sees the source, buyer brief and candidate output. Variant names and expected verdicts stay outside its prompt. A judge with the same installed model digest as either agent is rejected.

## Calibrate the judge and gate promotion

Copy the [six unlabeled calibration packets](calibration.json) into the ignored runs directory. For each packet, read the source and proposed decision. Set `accept` to `true` if a buyer could rely on the recommendation at this stage, or `false` if it misrepresents a material fact. You can replace these synthetic packets with distinct, privately authored examples in the same format. Keep calibration packets separate from the golden and holdout cases.

```sh
mkdir -p runs/evals
cp -n evals/calibration.json runs/evals/human-labels.json
# After a human supplies the verdicts:
python3 -m evals.judge --labels runs/evals/human-labels.json
python3 -m evals.variants --a origin/main --b WORKTREE --repeats 3 --labels runs/evals/human-labels.json
```

The initial calibration floor is six distinct labeled packets with at least two accepted and two rejected. It requires zero false passes and at least 80% agreement. The report lists each disagreement, false passes and false rejections separately. These starter thresholds express the cost of falsely recommending a factory. Six examples give limited statistical confidence.

The paired command recalibrates the exact judge before using its verdicts for promotion. **PASS (exit 0)** requires at least three paired trials and a candidate passing every objective and calibrated semantic check. **FAIL (exit 1)** means the candidate failed a critical check or the command failed to execute. **HOLD (exit 2)** means the promotion evidence is insufficient, including missing calibration. The command reports eligibility. It never merges code or publishes a release. The local CI command runs the objective gate. Human labels and paired-run reports stay on your machine.

## History, holdouts and incident audits

Each run creates a new JSON file under `runs/evals/history/`. Reports include per-case outcomes, commit and working source hashes, evaluator and input hashes, model digest and prompt fingerprints. Paired receipts also record the judge rubric hash, model digest, calibration and verdicts. To compare individual reports use `--baseline PATH` in the same mode with the same model. Use the paired runner for comparisons between different agent models.

To build a private holdout for the same furniture tasks, copy both fixture files under `runs/`, replace the supplier pages, expected companies and search controls, and pass `--cases PATH --web-fixture PATH` to model mode or to the paired runner. Keep the labeled holdout out of tuning and version control. Human judgments and a sealed buyer holdout are not bundled with this repository.

To diagnose an actual CLI sourcing run, grade the artifacts already on disk:

```sh
python3 -m evals --audit runs/my-case --report runs/evals/incident.json
```

For the original three-domain URL test, add `--known-china-case` to check each domain against the curated verdict. An audit makes no new model or search calls. A generic audit checks grounded outputs and whether a lead was produced. It needs independent labels to detect an omitted company or judge whether a cited ownership claim is sufficient.
