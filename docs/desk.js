"use strict";

const $ = (id) => document.getElementById(id);
const form = $("brief-form");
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
function openDraft(id) {
  activeDraft = id;
  const match = current.matches.find((m) => m.id === id);
  $("rfq-name").textContent = match.name;
  $("rfq-body").textContent = current.drafts[id];
  $("rfq").showModal();
}
$("export-rfq").onclick = () =>
  download(
    activeDraft + "-RFQ.txt",
    new Blob([current.drafts[activeDraft]], {
      type: "text/plain;charset=utf-8",
    }),
  );

function supplier(match) {
  const card = element("article", undefined, "supplier");
  const head = element("div", undefined, "rowhead");
  head.append(element("h3", match.name), element("span", match.status, "tag"));
  card.append(head);
  const excerpts = Object.entries(match.evidence).filter(([, e]) => e);
  const first =
    match.evidence.maker ||
    match.evidence.intermediary ||
    match.evidence.product;
  if (first) card.append(element("p", "“" + first.excerpt + "”"));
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
  for (const gap of match.uncertainties) proof.append(element("p", gap));
  card.append(proof);
  if (current.drafts[match.id]) {
    const actions = element("div", undefined, "actions");
    actions.append(
      action("Review bilingual RFQ", () => openDraft(match.id), "primary"),
    );
    card.append(actions);
  }
  return card;
}
function renderFactories() {
  const leads = current.matches.filter((m) => m.status === "manufacturer lead");
  const others = current.matches.filter(
    (m) => m.status !== "manufacturer lead",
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
      "Landed / unit",
      "Result",
    ])
      header.append(element("th", label));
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
        r.status,
      ])
        row.insertCell().textContent = v;
      const card = element("article", undefined, "quote-card");
      card.append(element("h3", name));
      for (const [k, v] of Object.entries(r.quoted_evidence))
        card.append(element("p", k.replaceAll("_", " ") + " · “" + v + "”"));
      for (const issue of r.issues)
        card.append(element("p", "Clarify: " + issue));
      terms.append(card);
    }
    const scroll = element("div", undefined, "quote-table");
    scroll.append(table);
    area.append(scroll, terms);
    if (c.simulation && current.id === "demo") {
      area.prepend(
        element(
          "p",
          "Licheng saves $200 on 100 tables. JL&C quotes production seven days sooner. Neither offer confirms the sample meets the brief.",
          "quote-card",
        ),
      );
    }
    const usable = c.rows.filter((r) => r.status !== "needs clarification");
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
          "Production: " + r.lead_days + " days",
          "Sample: " + money(r.sample, r.currency),
          "MOQ: " + r.moq,
          "",
          note.value.trim(),
          "",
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
  if (local && current.id !== "demo" && Object.keys(current.drafts).length) {
    const replyForm = element("form", undefined, "replies");
    replyForm.append(
      element("h3", "Add supplier replies"),
      element("p", "Paste one or more replies in English or Chinese."),
    );
    for (const id of Object.keys(current.drafts)) {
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
  const b = data.brief;
  const name =
    [b.material, b.item].filter(Boolean).join(" ") || "Furniture brief";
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
  tab(false);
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
  const demo = await fetch("./demo.json");
  if (!demo.ok) throw Error("The bundled case could not be loaded.");
  if (location.hostname === "127.0.0.1") {
    try {
      local = (await (await fetch("./api/local")).json()).local === true;
    } catch {
      local = false;
    }
  }
  show(await demo.json());
  const saved = /^#case=([a-f0-9]{32})$/.exec(location.hash);
  if (local && saved) {
    const response = await fetch("./api/cases/" + saved[1]);
    if (response.ok) show(await response.json());
    else
      $("notice").textContent =
        "That saved case is unavailable. The bundled example is open.";
  }
}
start().catch((e) => {
  $("loading").textContent =
    e.message + " Reload the page or open it through studio.py.";
});
