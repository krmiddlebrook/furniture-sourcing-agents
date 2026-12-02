# Furniture Sourcing Agents

**[Open the Factory Finder demo →](https://krmiddlebrook.github.io/furniture-sourcing-agents/?view=finder)**

Every visit opens **Factory finder**, a short example conversation. Choose **Close** at any point to view the brief, factory shortlist, and quotes. Press **Send reply** to start, then send the example photo and each suggested answer to see which manufacturer can deliver the order, for how much, and when. Before the offer, a simulated exchange shows Factory Finder asking the manufacturer in Chinese for the delivered price and arrival date. Both messages include English translations. Tap the maker, price, or arrival date for its source. Choose **Review evidence** to inspect the full offer, **Ask a follow-up** for a question about the recorded terms, or **Yes, submit order** to confirm the simulated order. To build your own brief one answer at a time, close the demo and choose **Start a brief with my photo** in Factory Desk. On GitHub Pages you can download it for local use. In the local app, **Find manufacturers** runs the agents and shows their progress as they work. Open the side-table case, inspect the two factory leads, and download the bilingual RFQ. Under **Quote comparison**, pick a supplier and save your decision with the delivered price, arrival date and evidence. The public demo opens in a browser without an account, API key or model download.

A retailer wants 100 solid-oak side tables delivered to San Diego for $60 each. They have a reference image, dimensions and a finish in mind. Which factory is worth asking for a quote, and what would the retailer actually pay when the tables arrive?

I built this independent Python prototype to explore one part of Everful’s work helping small retailers buy directly from factories. It reads the buyer’s brief, finds evidence for each factory match, drafts a request for quotation (RFQ) in English and Simplified Chinese, and compares the replies. The example uses real supplier pages and simulated replies. Factory ownership, production capability and prices still need direct confirmation. [Background on Everful](https://www.squarepeg.vc/portfolio/everful)

**Try the finishing decision.** In the example, Licheng’s simulated reply discloses a partner lacquer shop. Open **Resolve finishing exception** to compare the buyer’s requested finish with the supplier’s statement. Accepting the arrangement makes the $52 offer eligible. Requiring a physical sample holds it for approval. Excluding the factory removes it from the shortlist and leaves JL&C’s $54 offer. You can change the decision and include your reason in the downloaded record. The public demo saves your choice in this browser. Private cases save it with the case on your computer.

## Set up with a coding agent

Paste this whole block into Codex, Claude Code, Cursor, Antigravity, or another coding agent with a local terminal. The demo uses the bundled supplier catalog and simulated replies. It runs without API keys.

```text
Set up and run https://github.com/krmiddlebrook/furniture-sourcing-agents on my computer.

1. Check for Git and Python 3.10 or newer. Install missing tools using the supported
   method for my OS. Use the Python command that works here (python3, python, or py -3).
2. If this workspace already contains the repo, use that checkout. Otherwise clone it
   into a new folder. From the repository root, run the local CI checks:
   python3 ci.py
3. Check for Ollama. If needed, install it from https://ollama.com/download for my OS.
   Start the local service if it is stopped and wait until "ollama list" succeeds.
   If qwen3.5:4b is missing, run "ollama pull qwen3.5:4b" and wait for it to finish.
4. Run the demo with the bundled inputs:
   python3 source.py source examples/brief.json --out runs/agent-demo/sourcing
   python3 source.py compare runs/agent-demo/sourcing examples/replies.json --out runs/agent-demo/comparison
   If runs/agent-demo already exists, use a fresh folder name in both commands.
5. Start python3 studio.py in a background terminal and give me its local URL.
   I can adapt the brief, run the agents and compare my own supplier replies there.
6. Show me the test result, which factories qualified and why, and the simulated
   landed price per table and arrival date. Link me to the two generated reports and a bilingual RFQ.
   Give me the commands to run it again. If setup is blocked, tell me which step
   failed and include the actual error.
```

## Follow one order

The buyer wants a 450 × 450 × 500 mm side table with a clear matte lacquer finish. The $60 target stays in the buyer’s dossier. Each supplier gets the same specifications and a request for its own price. [Reference image](examples/reference.png) · [Buyer brief](examples/brief.json)

1. **Choose whom to contact.** JL&C lists a solid-oak side table and describes in-house production in Shanghai. Fuzhou Licheng describes manufacturing side tables, but its listing only specifies natural wood. Its RFQ asks whether the factory can supply solid oak. A third supplier describes itself as a sourcing and procurement partner, so it drops out of the shortlist. [Supplier evidence and open questions](example-output/sourcing/report.md)
2. **Ask for a usable quote.** Each draft requests the legal factory name, production address, in-house processes, minimum order, sample cost, production lead time, delivered price and a calendar arrival date at the buyer’s address. The buyer can review the draft and attach the reference image before contacting the factory. [Bilingual RFQ](example-output/sourcing/rfqs/licheng.txt)
3. **Make the buying decision.** In the simulation, Licheng’s $39 goods price becomes $52 per table after $1,300 in remaining order costs is spread over 100 units. JL&C quotes $54 delivered. Licheng saves $200 across the order, and JL&C offers arrival seven days earlier. [Comparison with cited reply text](example-output/comparison/report.md)

| Simulated supplier reply | One sample | Minimum order | Production time | Delivered per table | Arrival in San Diego |
| --- | ---: | ---: | ---: | ---: | --- |
| Fuzhou Licheng | $60 | 80 | 42 days | $52 | March 19, 2027 |
| JL&C | $75 | 50 | 35 days | $54 | March 12, 2027 |

The sample and its shipping are separate from the production order. Both simulated offers meet the buyer’s target. An order with missing duties, an ambiguous delivery price or a minimum above 100 pieces would need clarification. The next field test would measure time from the buyer’s brief to the first complete **supplier** reply. The local demo measures only the software’s part of that process.

## Run it locally

For the visual interface, run `python3 studio.py` from the repository root and open the printed loopback URL. The example is available immediately. Once Ollama is ready, choose **Adapt this brief → Find factories locally**. Your finished case gets a bookmarkable URL and a folder under `runs/studio/`. Use **Quote comparison** to paste supplier replies and reopen the saved comparison later.

To bring a brief from the public demo, download the brief JSON and its reference image together. In the local interface, choose **Adapt this brief → Use a saved brief**, then select the JSON and image. The public site serves the bundled case. Edits and downloads stay in the browser. Live agent runs use your local machine.

Use Python 3.10 or newer and [Ollama](https://ollama.com/). The Python code uses the standard library. With Ollama running locally, these commands reproduce the example from the repository root.

```sh
ollama pull qwen3.5:4b
python3 source.py source examples/brief.json --out runs/first-case
python3 source.py compare runs/first-case examples/replies.json --out runs/first-comparison
```

If the Ollama service is stopped, run `ollama serve` in another terminal. After the model download, the example runs offline. Each command prints the path to its report. Choose a fresh output directory for a second run, or omit `--out` for a timestamped directory. To run the tests without downloading a model:

```sh
python3 ci.py
```

## Evaluate an agent change

Run `python3 ci.py` before pushing to check which factories the agents select and reject, what evidence they cite, and whether the quotes are usable. The agent searches a fixed local corpus. The gate runs entirely on your machine without a search key or model download. Paired local runs compare two revisions with the same inputs and a separate judge. Promotion requires human calibration. [Eval commands, golden cases and gate criteria](evals/README.md)

## What the agents decide

A small local model selects the sourcing or comparison workflow using up to 32 output tokens. Python controls which specialists run and which tools each may use. Every agent has at most three distinct tools. A failed call gets one retry with the same input. If it fails again, that agent stops for the job. An optional page-read failure leaves the assessor free to work from the evidence already collected. The trace records each attempt and its duration. [Routing and permissions](sourcing/runtime.py) · [Workflow](sourcing/flow.py)

| Agent | Job |
| --- | --- |
| Image reader | Describe the visible shape and construction. Dimensions, finish and material come from the buyer. |
| Supplier scout | Read the local evidence catalog and optionally search for more suppliers. |
| Page reader | Read up to three supplier pages and retain excerpts and source URLs. |
| Factory assessor | Select passages supporting manufacturing, product and location claims. Flag conflicting trading and manufacturing claims for review. |
| Follow-up researcher | Look for material, finish and batch-size evidence in saved records. With live discovery enabled, search the shortlisted factory’s site and read up to two additional pages per open question. Cite previous orders and draft questions for unresolved terms. |
| RFQ writer | Translate the specifications and render one bilingual draft per shortlisted factory. |
| Reply reader | Identify the original supplier clauses that support each quote field. |
| Quote analyst | Calculate landed cost and flag quotes that still need clarification. |

The model selects evidence from numbered passages. Python checks the citations against the source text and calculates money with decimal arithmetic. For an all-in delivered-duty-paid (DDP) quote, it uses the delivered unit price. For other terms it adds the remaining freight, duties, taxes and fees per unit. A meaningful comparison requires a common currency, quantity and destination. [Factory matching](sourcing/factories.py) · [Quote extraction and arithmetic](sourcing/quotes.py)

## Try another brief

```sh
python3 source.py source ./table.jpg --item "side table" --material "solid oak" \
  --dimensions "450 W x 450 D x 500 H mm" --finish "clear matte lacquer" \
  --quantity 100 --target-landed-cost 60 --currency USD \
  --destination "San Diego, CA 92101" --out runs/my-table
```

Supply a PNG or JPEG, dimensions, finish, quantity and target landed cost per unit. Currency defaults to USD. Include the delivery destination to compare landed prices. Use `--model` and `--router-model` to select locally installed models.

The bundled catalog covers three furniture suppliers. To research a different product, pass `--catalog FILE` with your own supplier records, add up to three known supplier pages with `--url URL`, or use `--web` for live discovery. Web search uses `BRAVE_SEARCH_API_KEY` or a configured Bright Data `bdata` CLI, with an optional `SOURCING_BDATA_ZONE`. Initial discovery uses the product and material. Follow-up searches also include the factory domain, finish or quantity. For offline follow-up, a catalog record may include additional supplier pages in `research_sources`, in the same format as `sources`. Images, replies and model inference stay local. [Catalog format](examples/supplier-evidence.json)

Save a supplier’s reply as UTF-8 text and use its ID from the case’s `dossier.json`. Repeat `--reply ID=FILE` to compare multiple suppliers.

```sh
python3 source.py compare runs/my-table --reply jlc=./jlc-reply.txt --out runs/my-quotes
```

For batch input, supply a JSON file like the [example replies](examples/replies.json). For manually reviewed terms, replace `body` with a `fields` object. The supported fields are `currency`, `quantity`, `moq`, `sample`, `lead_days`, `arrival_date` (YYYY-MM-DD at the destination), `destination`, `incoterm`, `unit_price`, `ddp_unit`, `freight_total`, `duty_total` and `other_total`.
