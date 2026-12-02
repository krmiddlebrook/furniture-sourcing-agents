"use strict";

const $ = (id) => document.getElementById(id);
const form = $("brief-form");
$("open-setup").onclick = () => {
  $("setup-status").textContent = "";
  $("agent-setup").showModal();
};
$("copy-setup").onclick = async () => {
  const prompt = $("setup-prompt");
  try {
    await navigator.clipboard.writeText(prompt.value);
    $("setup-status").textContent = "Copied. Paste the prompt into your coding agent.";
  } catch {
    prompt.focus();
    prompt.select();
    $("setup-status").textContent = "The prompt is selected. Use your device’s Copy command.";
  }
};
let current,
  local = false,
  activeDraft,
  editingImage,
  imageName,
  missingImage = false;
const element = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};
function action(label, fn, style) {
  const button = element("button", label, style);
  button.type = "button";
  button.addEventListener("click", fn);
  return button;
}
function download(name, source) {
  const link = document.createElement("a");
  const isBlob = source instanceof Blob;
  link.href = isBlob ? URL.createObjectURL(source) : source;
  link.download = name;
  link.click();
  if (isBlob) setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
function money(amount, currency) {
  if (amount == null) return "Unknown";
  if (!currency) return String(amount);
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
    maximumFractionDigits: 2,
    minimumFractionDigits: 0,
  }).format(amount);
}
function details(label) {
  const box = element("details");
  box.append(element("summary", label));
  return box;
}
function buyerDraft(id) {
  const draft = current.drafts[id];
  if (!current.finish_review?.[id] || finishChoice(id) !== "sample") return draft;
  return draft + "\nPlease provide a physical sample of the specified finish for buyer approval before production. Confirm the sample cost and delivery date.\n请在投产前提供指定表面处理的实物样品，供买方确认，并说明样品费用和送达日期。\n";
}

function openDraft(id) {
  activeDraft = id;
  const match = current.matches.find((m) => m.id === id);
  $("rfq-name").textContent = match.name;
  $("rfq-body").textContent = buyerDraft(id);
  $("rfq").showModal();
}
$("export-rfq").onclick = () =>
  download(
    activeDraft + "-RFQ.txt",
    new Blob([buyerDraft(activeDraft)], {
      type: "text/plain;charset=utf-8",
    }),
  );

function sourceLink(citation) {
  const link = element("a", new URL(citation.url).hostname + (citation.observed ? " · " + citation.observed : ""));
  if (new URL(citation.url).protocol === "https:") link.href = citation.url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

const finishLabels = {
  pending: "Awaiting buyer review",
  accepted: "Partner finishing accepted",
  sample: "Sample approval required",
  approved: "Finish sample approved",
  excluded: "Excluded by buyer",
};

function finishChoice(id) {
  return current.finish_review?.[id]?.decision?.choice || "pending";
}

function eligibleQuotes(data) {
  const makers = new Set(data.matches.filter(m => m.status === "manufacturer lead").map(m => m.id));
  return (data.comparison?.rows || []).filter(r => {
    const finish = data.finish_review?.[r.id];
    return makers.has(r.id) && ["within target", "above target"].includes(r.status) &&
      r.arrival_date && Number(r.landed_unit) > 0 && (!finish || ["accepted", "approved"].includes(finish.decision?.choice));
  });
}

function lowestQuote(rows) {
  return rows.reduce((best, r) => !best || Number(r.landed_unit) < Number(best.landed_unit) ? r : best, null);
}

function appendPriceEvidence(box, r) {
  const fields = r.incoterm === "DDP" ? ["ddp_unit"] : ["unit_price", "freight_total", "duty_total", "other_total", "quantity"];
  for (const field of fields) {
    const clause = r.quoted_evidence[field];
    if (clause) box.append(element("p", clause));
  }
  if (!r.original_reply) box.append(element("p", "Buyer-entered terms"));
  if (r.incoterm !== "DDP" && r.terms?.unit_price != null) {
    const t = r.terms;
    box.append(element("p", t.unit_price + " + (" +
      [t.freight_total, t.duty_total, t.other_total].join(" + ") + ") ÷ " + t.quantity + " = " + money(r.landed_unit, r.currency)));
  }
}

function finishingPanel(match) {
  const item = current.finish_review[match.id];
  const choice = finishChoice(match.id);
  const panel = element("article", undefined, "finish-review");
  panel.append(element("h3", match.name + " · Partner finishing"),
    element("p", "Requested finish: " + current.brief.finish),
    element("blockquote", item.excerpt));
  if (item.url) panel.append(sourceLink(item));
  else panel.append(element("small", item.source));
  const effect = {
    pending: "Review this exception before choosing this factory.",
    accepted: "This factory can be selected when its price and arrival date are complete.",
    sample: "Keep this factory on the shortlist. Its offer is on hold until you approve the physical finish sample.",
    approved: "You approved the sample. This factory can be selected when its commercial terms are complete.",
    excluded: "This factory is outside your shortlist and buying options. Its evidence is still available.",
  };
  panel.append(element("p", finishLabels[choice] + ". " + effect[choice]));
  if (item.decision?.note) panel.append(element("p", "Your reason: " + item.decision.note));
  const controls = details(choice === "pending" ? "Resolve finishing exception" : "Change finishing decision");
  const edit = element("form", undefined, "finish-form");
  const label = element("label", "Buyer decision");
  const select = element("select");
  const options = {
    pending: "Leave open for review", accepted: "Accept partner finishing", sample: "Require a finish sample",
    ...(["sample", "approved"].includes(choice) ? {approved: "I inspected and approve the finish sample"} : {}),
    excluded: "Exclude this factory",
  };
  for (const [value, text] of Object.entries(options)) {
    const option = element("option", text);
    option.value = value;
    select.append(option);
  }
  select.value = choice;
  label.append(select);
  const noteLabel = element("label", "Reason (optional)");
  const note = element("textarea");
  note.maxLength = 500;
  note.value = item.decision?.note || "";
  noteLabel.append(note);
  const save = element("button", "Save decision", "primary");
  const status = element("p");
  status.setAttribute("role", "status");
  edit.append(label, noteLabel, save, status);
  edit.onsubmit = async (event) => {
    event.preventDefault();
    save.disabled = true;
    const decision = {basis: item.basis, choice: select.value, note: note.value.trim()};
    try {
      if (current.id === "demo") {
        localStorage.setItem("factory-desk.demo.finish." + item.basis, JSON.stringify(decision));
        item.decision = decision;
      } else {
        const result = await post("finish", {id: current.id, supplier: match.id, ...decision});
        item.decision = result.decision;
      }
      renderFactories();
      renderQuotes();
      $("notice").textContent = match.name + ": " + finishLabels[item.decision.choice] + ". Decision saved.";
      $("notice").focus();
    } catch (error) {
      status.textContent = "Decision could not be saved. " + error.message;
      save.disabled = false;
    }
  };
  controls.append(edit);
  panel.append(controls);
  return panel;
}

function supplier(match) {
  const card = element("article", undefined, "supplier");
  const head = element("div", undefined, "rowhead");
  head.append(element("h3", match.name), element("span", current.finish_review?.[match.id] ? finishLabels[finishChoice(match.id)] : match.status, "tag"));
  card.append(head);
  const excerpts = Object.entries(match.evidence).filter(([, e]) => e);
  const first =
    match.evidence.maker ||
    match.evidence.intermediary ||
    match.evidence.product;
  if (first) card.append(element("p", "“" + first.excerpt + "”"), sourceLink(first));
  if (match.uncertainties.length && current.drafts[match.id]) {
    card.append(element("small", match.uncertainties[0]));
  }
  const proof = details("Inspect evidence (" + excerpts.length + ")");
  for (const [kind, e] of excerpts) {
    const row = element("div", undefined, "evidence");
    row.append(
      element(
        "strong",
        {
          maker: "Manufacturing",
          product: "Product",
          location: "Location",
          intermediary: "Intermediary",
        }[kind],
      ),
      element("p", e.excerpt),
    );
    const link = element("a", "Supplier source ↗");
    if (new URL(e.url).protocol === "https:") link.href = e.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    row.append(link);
    proof.append(row);
  }
  if (match.research?.length) {
    const research = details("What did we check before asking this factory?");
    for (const check of match.research) {
      const row = element("div", undefined, "evidence");
      row.append(element("strong", check.field + " · " + check.outcome));
      for (const e of check.evidence) row.append(element("p", e.excerpt), sourceLink(e));
      if (check.capacity_claim) row.append(element("p", "Stated capacity: " + check.capacity_claim.excerpt), sourceLink(check.capacity_claim));
      row.append(element("small", check.scope + " · " + check.query));
      if (check.error) row.append(element("p", check.error));
      if (check.question) row.append(element("p", check.question));
      research.append(row);
    }
    if (match.partner_finish) research.append(element("p", match.partner_finish.excerpt), sourceLink(match.partner_finish));
    card.append(research);
  }
  for (const gap of match.uncertainties) proof.append(element("p", gap));
  card.append(proof);
  if (current.finish_review?.[match.id]) card.append(finishingPanel(match));
  if (current.drafts[match.id] && finishChoice(match.id) !== "excluded") {
    const actions = element("div", undefined, "actions");
    actions.append(
      action("Review bilingual RFQ", () => openDraft(match.id), "primary"),
    );
    card.append(actions);
  }
  return card;
}
function renderFactories() {
  const leads = current.matches.filter((m) => m.status === "manufacturer lead" && finishChoice(m.id) !== "excluded");
  const others = current.matches.filter(
    (m) => !leads.includes(m),
  );
  $("factory-title").textContent =
    leads.length +
    (leads.length === 1
      ? " factory worth contacting"
      : " factories worth contacting");
  $("factory-note").textContent =
    "Shortlisted from " +
    current.matches.length +
    " suppliers using their public claims. Confirm ownership and specifications before ordering.";
  const nodes = leads.map(supplier);
  if (others.length) {
    const excluded = details("Review other suppliers (" + others.length + ")");
    excluded.append(...others.map(supplier));
    nodes.push(excluded);
  }
  $("matches").replaceChildren(...nodes);
  $("notice").textContent = (current.warnings || []).join(" ");
}
function renderQuotes() {
  const c = current.comparison,
    area = $("quote-content");
  area.replaceChildren();
  $("quote-title").textContent = c?.simulation
    ? "Compare simulated quotes"
    : "Compare supplier replies";
  $("quote-note").textContent = c?.simulation
    ? "Example replies for this order. Sample charges are separate from the landed unit price."
    : c
      ? "Extracted terms from your replies. Review the cited clauses before placing an order."
      : "Paste a shortlisted supplier’s reply to calculate a delivered unit price.";
  if (c) {
    const table = element("table"),
      header = table.createTHead().insertRow();
    for (const label of [
      "Supplier",
      "Sample",
      "MOQ",
      "Production",
      "Delivered / unit",
      "Arrival at destination",
      "Result",
    ])
      header.append(element("th", label));
    const followUps = [];
    const body = table.createTBody(),
      terms = details("Inspect the quoted terms");
    for (const r of c.rows) {
      const name = current.matches.find((m) => m.id === r.id)?.name || r.id;
      const row = body.insertRow();
      for (const v of [
        name,
        money(r.sample, r.currency),
        r.moq ?? "Unknown",
        r.lead_days == null ? "Unknown" : r.lead_days + " days",
        money(r.landed_unit, r.currency),
        r.arrival_date || "Unconfirmed",
        [r.arrival_date ? r.status : "Needs clarification", current.finish_review?.[r.id] ? finishLabels[finishChoice(r.id)] : ""].filter(Boolean).join(" · "),
      ])
        row.insertCell().textContent = v;
      const costCell = row.cells[4];
      if (r.landed_unit != null) {
        const cost = details(money(r.landed_unit, r.currency));
        cost.querySelector("summary").setAttribute("aria-label", "Verify delivered price for " + name);
        appendPriceEvidence(cost, r);
        costCell.replaceChildren(cost);
      }
      if (r.arrival_date) {
        const arrival = details(r.arrival_date);
        arrival.querySelector("summary").setAttribute("aria-label", "Verify arrival date for " + name);
        arrival.append(element("p", r.quoted_evidence.arrival_date || "Buyer-entered arrival date"));
        row.cells[5].replaceChildren(arrival);
      }
      if (r.follow_up?.length) {
        const ask = details("Request missing terms from " + name);
        for (const q of r.follow_up) ask.append(element("p", q));
        followUps.push(ask);
      }
      const card = element("article", undefined, "quote-card");
      card.append(element("h3", name));
      for (const [k, v] of Object.entries(r.quoted_evidence))
        card.append(element("p", k.replaceAll("_", " ") + " · “" + v + "”"));
      if (r.original_reply) {
        const original = details("Read original supplier reply");
        original.append(element("p", r.original_reply));
        card.append(original);
      }
      for (const issue of r.issues)
        card.append(element("p", "Clarify: " + issue));
      terms.append(card);
    }
    const scroll = element("div", undefined, "quote-table");
    scroll.append(table);
    for (const m of current.matches) {
      if (current.finish_review?.[m.id]) area.append(finishingPanel(m));
    }
    area.append(scroll, ...followUps, terms);
    const usable = eligibleQuotes(current);
    const nameOf = (r) => current.matches.find((m) => m.id === r.id)?.name || r.id;
    if (usable.length) {
      const cheapest = lowestQuote(usable);
      const earliest = usable.reduce((a, b) => a.arrival_date <= b.arrival_date ? a : b);
      let answer = "Lowest eligible delivered price: " + nameOf(cheapest) + " at " + money(cheapest.landed_unit, cheapest.currency) +
        " per unit, arriving " + cheapest.arrival_date + ".";
      if (earliest.arrival_date < cheapest.arrival_date) answer += " For earlier delivery, " + nameOf(earliest) +
        " quotes " + earliest.arrival_date + " at " + money(earliest.landed_unit, earliest.currency) + " per unit.";
      for (const r of c.rows) {
        if (current.finish_review?.[r.id] && ["pending", "sample"].includes(finishChoice(r.id)) &&
            r.status !== "needs clarification" && r.landed_unit && r.arrival_date && Number(r.landed_unit) < Number(cheapest.landed_unit)) {
          answer += " " + nameOf(r) + " offers " + money(r.landed_unit, r.currency) + " per unit for arrival " + r.arrival_date + ", subject to your finishing decision.";
        }
      }
      area.prepend(element("p", answer, "quote-card"));
    } else {
      area.prepend(element("p", "No offer is ready to select. Review the finishing decisions and missing commercial terms below.", "quote-card"));
    }
    if (usable.length) {
      const decision = element("form", undefined, "replies");
      decision.append(element("h3", "Save your sourcing decision"));
      const choice = element("select"),
        label = element("label", "Preferred supplier");
      for (const r of usable) {
        const option = element(
          "option",
          current.matches.find((m) => m.id === r.id).name,
        );
        option.value = r.id;
        choice.append(option);
      }
      label.append(choice);
      const note = element("textarea"),
        why = element("label", "What matters for this order?");
      note.placeholder =
        "For example, I can wait a week if the oak sample passes.";
      why.append(note);
      const save = element("button", "Download decision", "primary");
      decision.append(label, why, save);
      decision.onsubmit = (event) => {
        event.preventDefault();
        const r = usable.find((r) => r.id === choice.value);
        const match = current.matches.find((m) => m.id === r.id);
        const record = [
          c.simulation
            ? "Sourcing decision | SIMULATED QUOTES"
            : "Sourcing decision",
          match.name,
          current.brief.quantity +
            " units delivered to " +
            current.brief.destination,
          "Landed per unit: " + money(r.landed_unit, r.currency),
          "Quoted arrival: " + r.arrival_date,
          "Production: " + r.lead_days + " days",
          "Sample: " + money(r.sample, r.currency),
          "MOQ: " + r.moq,
          "",
          note.value.trim(),
          "",
          ...Object.entries(current.finish_review || {}).flatMap(([id, item]) => [
            (current.matches.find((m) => m.id === id)?.name || id) + " · " + finishLabels[finishChoice(id)],
            "Requested finish: " + current.brief.finish,
            item.source + ": " + item.excerpt,
            item.url || "",
            item.decision?.note ? "Buyer reason: " + item.decision.note : "",
          ]),
          ...match.uncertainties,
          ...new Set(match.sources),
        ];
        download(
          match.id + "-decision.txt",
          new Blob([record.join("\n")], { type: "text/plain;charset=utf-8" }),
        );
      };
      area.append(decision);
    }
  }
  const activeDrafts = Object.keys(current.drafts).filter((id) => finishChoice(id) !== "excluded");
  if (local && current.id !== "demo" && activeDrafts.length) {
    const replyForm = element("form", undefined, "replies");
    replyForm.append(
      element("h3", "Add supplier replies"),
      element("p", "Paste one or more replies in English or Chinese."),
    );
    for (const id of activeDrafts) {
      const label = element(
        "label",
        current.matches.find((m) => m.id === id).name,
      );
      const field = element("textarea");
      field.name = id;
      field.maxLength = 6000;
      label.append(field);
      replyForm.append(label);
    }
    const submit = element("button", "Compare these replies", "primary");
    const status = element("p");
    status.setAttribute("role", "status");
    replyForm.append(submit, status);
    replyForm.onsubmit = async (event) => {
      event.preventDefault();
      const replies = [...new FormData(replyForm)]
        .filter(([, v]) => v.trim())
        .map(([id, body]) => ({ id, body }));
      if (!replies.length) {
        status.textContent = "Paste at least one supplier reply.";
        return;
      }
      submit.disabled = true;
      status.textContent = "Extracting quote terms locally…";
      try {
        const result = await post("compare", { id: current.id, replies });
        current.comparison = result.comparison;
        current.finish_review = result.finish_review;
        renderFactories();
        renderQuotes();
        $("notice").textContent = "Saved " + result.file;
      } catch (e) {
        status.textContent = e.message;
      } finally {
        submit.disabled = false;
      }
    };
    area.append(replyForm);
  }
}
function tab(quotes) {
  $("quotes").hidden = !quotes;
  $("factories").hidden = quotes;
  $("quote-tab").setAttribute("aria-pressed", String(quotes));
  $("factory-tab").setAttribute("aria-pressed", String(!quotes));
}
$("factory-tab").onclick = () => tab(false);
$("quote-tab").onclick = () => tab(true);
function show(data) {
  current = data;
  if (data.id === "demo") {
    for (const item of Object.values(data.finish_review || {})) {
      try {
        const stored = JSON.parse(localStorage.getItem("factory-desk.demo.finish." + item.basis));
        if (stored?.basis === item.basis && Object.hasOwn(finishLabels, stored.choice) && typeof stored.note === "string") item.decision = stored;
      } catch { /* The public case can still be inspected without browser storage. */ }
    }
  }
  const b = data.brief;
  const name =
    [b.material, b.item || data.product].filter(Boolean).join(" ") || "Furniture brief";
  $("title").textContent = name[0].toUpperCase() + name.slice(1);
  $("case-label").textContent =
    data.id === "demo" ? "Example sourcing case" : "Your local case";
  $("reference").src = data.reference;
  $("specs").textContent = [b.dimensions, b.finish].filter(Boolean).join(" · ");
  $("quantity").textContent = b.quantity + " units";
  $("target").textContent = money(b.target_landed_cost, b.currency);
  $("destination").textContent =
    "Deliver to " + (b.destination || "destination pending");
  renderFactories();
  renderQuotes();
  tab(Boolean(data.comparison));
  $("adapt").disabled = false;
  $("workspace").hidden = false;
  $("loading").hidden = true;
}
function setFields(b) {
  for (const field of form.querySelectorAll(".fields input"))
    field.value = b[field.name] ?? "";
}
$("adapt").onclick = () => {
  form.reset();
  setFields(current.brief);
  editingImage = current.reference;
  imageName = current.brief.reference;
  missingImage = false;
  $("image-hint").textContent =
    "Using this case’s image. Choose a file to replace it.";
  $("brief-status").textContent = "";
  $("handoff").hidden = true;
  $("editor-help").textContent = local
    ? "Edit the case to match your order. Factory matching uses the three suppliers in the local catalog."
    : "Edit the example for your order and take the brief with you. Your changes stay in this browser tab.";
  $("live-option").hidden = !local;
  $("run-brief").hidden = !local;
  $("editor").showModal();
};
$("close-editor").onclick = () => $("editor").close();
$("import-brief").onchange = async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  $("upload").value = "";
  $("run-brief").disabled = $("save-brief").disabled = true;
  try {
    if (file.size > 20000) throw Error("Choose a brief JSON under 20 KB.");
    const b = JSON.parse(await file.text());
    if (!b || typeof b.reference !== "string" || !Number.isInteger(b.quantity))
      throw Error("Choose a saved sourcing brief JSON.");
    setFields(b);
    missingImage = true;
    editingImage = null;
    imageName = b.reference;
    $("handoff").hidden = true;
    $("image-hint").textContent = "Choose the matching file: " + imageName;
    $("brief-status").textContent = "Brief loaded. Select its reference image.";
  } catch (e) {
    $("brief-status").textContent = e.message;
  } finally {
    $("run-brief").disabled = $("save-brief").disabled = false;
  }
};
function readImage(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(Error("Could not read the selected image."));
    reader.readAsDataURL(file);
  });
}
$("save-image").onclick = () => download(imageName, editingImage);
async function post(path, payload) {
  const r = await fetch("./api/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await r.json();
  if (!r.ok) throw Error(data.error || "The local request failed.");
  return data;
}
form.onsubmit = async (event) => {
  event.preventDefault();
  const run = event.submitter === $("run-brief");
  const buttons = [$("save-brief"), $("run-brief")];
  buttons.forEach((b) => (b.disabled = true));
  try {
    const file = $("upload").files[0];
    if (file) {
      if (
        !["image/png", "image/jpeg"].includes(file.type) ||
        file.size > 12 * 1024 * 1024
      )
        throw Error("Choose a PNG or JPEG up to 12 MiB.");
      editingImage = await readImage(file);
      imageName = file.name;
      missingImage = false;
    }
    if (missingImage)
      throw Error("Select the reference image named in your brief.");
    const brief = Object.fromEntries(new FormData(form));
    brief.quantity = Number(brief.quantity);
    brief.target_landed_cost = Number(brief.target_landed_cost);
    brief.reference = imageName;
    if (run) {
      $("brief-status").textContent =
        "Reading the reference and checking factory evidence with Ollama. This may take a minute…";
      const result = await post("source", {
        brief,
        web: $("live-search").checked,
        image: editingImage.split(",")[1],
      });
      show(result);
      location.hash = "case=" + result.id;
      $("editor").close();
      $("notice").textContent =
        "Case saved under runs/studio/" +
        result.id +
        ". Bookmark this page to return.";
    } else {
      download(
        "brief.json",
        new Blob([JSON.stringify(brief, null, 2)], {
          type: "application/json",
        }),
      );
      $("handoff").hidden = false;
      $("brief-status").textContent =
        "Brief downloaded. Keep its reference image alongside it.";
    }
  } catch (e) {
    $("brief-status").textContent = e.message;
  } finally {
    buttons.forEach((b) => (b.disabled = false));
  }
};

async function start() {
  const finder = $("tour-dialog");
  if (finder.open) {
    finder.close();
    finder.showModal();
  }
  const demo = await fetch("./demo.json");
  if (!demo.ok) throw Error("The bundled case could not be loaded.");
  if (location.hostname === "127.0.0.1") {
    try {
      local = (await (await fetch("./api/local")).json()).local === true;
    } catch {
      local = false;
    }
  }
  const example = await demo.json();
  show(example);
  const saved = /^#case=([a-f0-9]{32})$/.exec(location.hash);
  if (local && saved) {
    const response = await fetch("./api/cases/" + saved[1]);
    if (response.ok) show(await response.json());
    else
      $("notice").textContent =
        "That saved case is unavailable. The bundled example is open.";
  }
  setupFactoryFinder(example, local, (data, focus = true) => {
    show(data);
    location.hash = data.id === "demo" ? "" : "case=" + data.id;
    tab(false);
    if (!focus) return;
    const heading = $("factory-title");
    heading.tabIndex = -1;
    heading.focus();
  });
}
start().catch((e) => {
  const message = e.message + " Reload the page or open it through studio.py.";
  $("loading").textContent = message;
  $("chat-log").textContent = message;
});
