"use strict";

// Keep /api/source a single job. Each newline is a real worker transition or the saved case.
async function runFinder(payload, onStage) {
  const response = await fetch("./api/source", {
    method: "POST",
    headers: {"Content-Type": "application/json", Accept: "application/x-ndjson"},
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw Error((await response.json()).error || "Unable to start research.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let result;
  while (true) {
    const {done, value} = await reader.read();
    buffer += decoder.decode(value, {stream: !done});
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const line of lines) {
      if (!line) continue;
      const event = JSON.parse(line);
      if (event.error) throw Error(event.error);
      if (event.stage) onStage(event.stage);
      if (event.case) result = event.case;
    }
    if (done) break;
  }
  if (!result) throw Error("The connection ended before a case was returned. Try the brief again.");
  return result;
}

function setupFactoryFinder(example, local, openCase) {
  const dialog = $("tour-dialog"), log = $("chat-log"), actions = $("chat-actions");
  const answer = $("chat-answer"), input = $("chat-input"), upload = $("chat-upload");
  const typing = element("div", undefined, "finder-typing");
  typing.setAttribute("role", "img");
  typing.setAttribute("aria-label", "Factory finder is preparing a response");
  typing.append(element("span"), element("span"), element("span"));
  const greeting = new Audio("./welcome.mp3");
  const opening = "I like this piece. Can you find a factory in China that can make it for me?";
  const prompts = [
    ["quantity", "How many pieces do you need?", "e.g. 100"],
    ["material", "What material should the factory use?", "e.g. solid oak"],
    ["dimensions", "What dimensions should it be? Include the units.", "e.g. 450 × 450 × 500 mm"],
    ["finish", "What finish do you want?", "e.g. clear matte lacquer"],
    ["destination", "Where should the order arrive?", "City and postal code"],
    ["currency", "Which currency should factories quote in?", "USD"],
    ["target_landed_cost", "What is your delivered budget per piece?", "e.g. 60"],
  ];
  const stages = {
    router: "Assigning the brief to the sourcing agents",
    vision: "Reading the reference image",
    scout: "Looking for potential manufacturers",
    reader: "Reading supplier pages",
    assessor: "Checking factory, product and location evidence",
    researcher: "Researching open questions about production",
    writer: "Preparing English and Chinese quote requests",
  };
  let mode, brief, reference, filename, question, timeline, frame, timer, tasks;
  let remainingMs = 0;
  let clockStarted = null;
  let web = false;
  let version = 0;

  function phase(index) {
    dialog.querySelectorAll(".finder-steps li").forEach((li, i) => {
      if (i === index) li.setAttribute("aria-current", "step");
      else li.removeAttribute("aria-current");
    });
  }
  function scroll() { log.scrollTop = log.scrollHeight; }
  function message(who, content) {
    const row = element("div", undefined, "chat-line " + (who === "Buyer" ? "buyer" : "finder"));
    row.append(element("small", who), typeof content === "string" ? element("p", content) : content);
    log.insertBefore(row, typing.parentNode === log ? typing : null);
    scroll();
    return row;
  }
  function attachment(src, name) {
    const box = element("figure", undefined, "chat-photo");
    const image = element("img");
    image.alt = "Buyer's furniture reference";
    image.src = src;
    image.onload = scroll;
    box.append(image, element("figcaption", name));
    return message("Buyer", box);
  }
  function stageList() {
    tasks = element("ol", undefined, "finder-tasks");
    message("Factory finder", tasks);
  }
  function stage(name) {
    if (!stages[name]) return;
    if (tasks.lastElementChild) tasks.lastElementChild.classList.remove("working");
    const item = element("li", stages[name], "working");
    tasks.append(item);
    scroll();
    return item;
  }
  function arrivalDate(quote, locale) {
    return new Intl.DateTimeFormat(locale, {dateStyle: "long", timeZone: "UTC"})
      .format(new Date(quote.arrival_date + "T00:00:00Z"));
  }
  function supplierExchange(data, quote) {
    const b = data.brief;
    const name = data.matches.find(m => m.id === quote.id).name;
    const t = quote.terms;
    const amount = value => money(value, quote.currency);
    const price = quote.incoterm === "DDP"
      ? amount(Number(quote.landed_unit) * b.quantity) + " for the order (" + amount(quote.landed_unit) + " each), including freight, duties and fees."
      : amount(t.unit_price) + " per table, plus " + amount(t.freight_total) + " freight, " +
        amount(t.duty_total) + " duties and " + amount(t.other_total) + " in other fees for the order.";
    const priceZh = quote.incoterm === "DDP"
      ? "整单" + Number(quote.landed_unit) * b.quantity + "美元，每张" + t.ddp_unit + "美元，已含运费、关税及其他费用。"
      : "每张" + t.unit_price + "美元，整单另收运费" + t.freight_total + "美元、关税" +
        t.duty_total + "美元及其他费用" + t.other_total + "美元。";
    function exchangeLine(speaker, english, chinese, translationFirst = false) {
      const bubble = element("div", undefined, "supplier-exchange");
      const zh = element("p", chinese);
      zh.lang = "zh-Hans";
      const en = element("p", english);
      if (translationFirst) bubble.append(en, zh);
      else bubble.append(zh, en);
      return message(speaker, bubble);
    }
    return [
      {show: () => {
        tasks?.lastElementChild?.classList.remove("working");
        return exchangeLine("Factory Finder → " + name + " · Simulated inquiry",
          "For " + b.quantity + " oak side tables, what’s the total delivered to " + b.destination +
          ", including freight and duties? What arrival date can you commit to?",
          "这" + b.quantity + "张橡木边桌送到" + b.destination + "，含运费和关税的总价是多少？能保证哪天送达？");
      }},
      {show: () => exchangeLine(name + " → Factory Finder · Simulated reply",
        price + " We can deliver on " + arrivalDate(quote, "en-US") + ".",
        priceZh + "我们可以在" + arrivalDate(quote, "zh-CN") + "送达。", true)},
    ];
  }
  function presentDemoOffer(data, quote) {
    const b = data.brief;
    const maker = data.matches.find(m => m.id === quote.id);
    const unit = money(quote.landed_unit, quote.currency);
    const total = money(Number(quote.landed_unit) * b.quantity, quote.currency);
    const arrival = arrivalDate(quote, "en-US");
    const tables = b.quantity + " " + b.material + " " + b.item + (b.quantity === 1 ? "" : "s");
    const result = element("div", undefined, "chat-result chat-offer");
    const evidence = details("Offer details");
    evidence.className = "offer-evidence";
    const factory = details("Factory source");
    for (const record of [maker.evidence.maker, maker.evidence.product].filter(Boolean)) {
      factory.append(element("blockquote", record.excerpt), sourceLink(record));
    }
    if (maker.uncertainties?.length) {
      const gaps = details("Still to verify");
      for (const question of maker.uncertainties) gaps.append(element("p", question));
      factory.append(gaps);
    }
    const price = details("Delivered price calculation");
    price.append(element("p", b.quantity + " × " + unit + " = " + total + " delivered."));
    appendPriceEvidence(price, quote);
    price.append(element("p", "Sample charges are separate."));
    const delivery = details("Arrival commitment");
    delivery.append(element("blockquote", quote.quoted_evidence.arrival_date));
    const reply = details("Full simulated supplier reply");
    reply.append(element("p", quote.original_reply));
    evidence.append(factory, price, delivery, reply);
    const finish = data.finish_review?.[maker.id];
    if (finish) {
      const finishing = details("Finishing decision");
      finishing.append(element("blockquote", finish.excerpt), element("p", finishLabels[finish.decision.choice]));
      evidence.append(finishing);
    }

    function reveal(card = evidence) {
      evidence.open = true;
      card.open = true;
      const summary = card.querySelector("summary");
      summary.focus({preventScroll: true});
      summary.scrollIntoView({block: "start"});
    }
    function claim(label, card) {
      const button = action(label, () => reveal(card), "offer-claim");
      const icon = element("span", "ⓘ");
      icon.setAttribute("aria-hidden", "true");
      button.append(icon);
      button.setAttribute("aria-label", label + ". Review " + card.firstElementChild.textContent.toLowerCase());
      return button;
    }
    const recommendation = element("strong");
    recommendation.append(claim(maker.name, factory), " can make your " + tables + ".");
    const terms = element("p");
    terms.append(claim(total + " delivered", price), " (" + unit + " each), arriving in " + b.destination + " on ",
      claim(arrival, delivery), ".");
    result.append(element("small", "Simulated quote"), recommendation, terms, evidence);
    message("Factory finder", result);

    const review = action("Review evidence", () => reveal());
    const confirm = action("Yes, submit order", () => {
      evidence.open = false;
      const receipt = message("Factory finder", "Demo order confirmed with " + maker.name + " for " + tables +
        " at " + total + " delivered to " + b.destination + " on " + arrival + ". This simulation stays in your browser.");
      actions.replaceChildren(review, action("Open factory shortlist", () => { close(); openCase(data); }), action("Replay example", startExample));
      receipt.tabIndex = -1;
      receipt.focus({preventScroll: true});
      scroll();
    }, "primary");

    const questions = [
      {label: "What does a sample cost?", match: /^(?:what does (?:a|the) sample cost|what is the (?:cost of a sample|sample (?:cost|price))|how much (?:is (?:a|the) sample|does (?:a|the) sample cost))$/,
        text: "One sample costs " + money(quote.sample, quote.currency) + " before sample delivery.", clause: "sample", card: reply},
      {label: "What is the minimum order?", match: /^(?:what is (?:the |their )?(?:moq|minimum order(?: quantity)?)|how many (?:tables|pieces) (?:do i (?:have|need) to|must i) order)$/,
        text: "The minimum order is " + quote.moq + " pieces. Your brief is for " + b.quantity + ".", clause: "moq", card: reply},
      {label: "When would it arrive?", match: /^(?:when (?:would|will|does) (?:it|the order|my order) (?:arrive|get here)|what is the (?:delivery|arrival) date)$/,
        text: "The quoted arrival in " + b.destination + " is " + arrival + ".", clause: "arrival_date", card: delivery},
      {label: "What is the delivered price?", match: /^(?:what is the (?:delivered price|landed cost|total cost)|how much is the order|is (?:shipping|freight|delivery) included|does (?:the price|that|it) include (?:shipping|freight|delivery))$/,
        text: "The delivered price is " + unit + " per table, or " + total + " for " + b.quantity + ".", card: price},
      {label: "How do we know this is a factory?", match: /^(?:how do (?:we|you|i) know this is a factory|(?:is this|are they) (?:a |the )?(?:direct manufacturer|factory|reseller|middleman))$/,
        text: maker.name + " describes its production on its own site. The factory record contains its statement and the questions still open.", card: factory},
    ];
    function showAnswer(question) {
      clearControls();
      const key = question.toLowerCase().replace(/[’']/g, "'").replace(/what's/g, "what is").replace(/[?!.]+$/, "").trim();
      const topic = questions.find(q => q.match.test(key));
      const response = element("div", undefined, "chat-result");
      if (topic) {
        response.append(element("p", topic.text));
        if (topic.clause) response.append(element("blockquote", quote.quoted_evidence[topic.clause]));
        response.append(action("See source", () => reveal(topic.card), "textbutton"));
      } else {
        response.append(element("p", "I don’t have a verified answer to that question in this demo. You can check the recorded terms or ask about sample cost, minimum order, delivered price, or arrival."),
          action("Read the simulated reply", () => reveal(reply), "textbutton"));
      }
      const row = message("Factory finder", response);
      actions.replaceChildren(confirm, review, followUp);
      row.tabIndex = -1;
      row.focus({preventScroll: true});
      scroll();
    }
    function respond(question) {
      timeline.push(buyerReply(question), {show: () => showAnswer(question)});
      advance();
    }
    const followUp = action("Ask a follow-up", () => {
      const form = element("form", undefined, "offer-question");
      const label = element("label", "Ask about " + maker.name);
      const field = element("input");
      field.required = true;
      field.maxLength = 280;
      label.append(field);
      const send = element("button", "Send question", "primary");
      form.append(label, send);
      form.onsubmit = event => {
        event.preventDefault();
        if (field.value.trim()) respond(field.value.trim());
      };
      const back = action("Back to offer", () => {
        actions.replaceChildren(confirm, review, followUp);
        followUp.focus({preventScroll: true});
        result.scrollIntoView({block: "start"});
      });
      actions.replaceChildren(form, ...questions.slice(0, 2).map(q => action(q.label, () => respond(q.label))), back);
      field.focus();
    });
    actions.replaceChildren(confirm, review, followUp);
    scroll();
  }
  function deliver(data, offer) {
    typing.remove();
    tasks?.lastElementChild?.classList.remove("working");
    phase(3);
    if (mode === "example") {
      clearControls();
      if (offer) { presentDemoOffer(data, offer); return; }
      message("Factory finder", "There’s no eligible quote within your delivered budget. Review the factory leads and outstanding terms before choosing a supplier.");
      actions.append(action("Open factory shortlist", () => { close(); openCase(data); }, "primary"), action("Replay example", startExample));
      return;
    }
    const leads = data.matches.filter(m => m.status === "manufacturer lead");
    const result = element("div", undefined, "chat-result");
    result.append(element("strong", leads.length + (leads.length === 1 ? " factory lead" : " factory leads")));
    result.append(element("p", data.matches.length + " suppliers reviewed · " + Object.keys(data.drafts).length + " bilingual RFQ drafts"));
    if (leads.length) {
      const lead = leads[0];
      result.append(element("p", lead.name));
      if (lead.evidence.maker) result.append(element("blockquote", lead.evidence.maker.excerpt), sourceLink(lead.evidence.maker));
      result.append(element("p", "Open the shortlist to check sources and review each bilingual RFQ."));
    } else result.append(element("p", "Open the case to review the candidates and missing evidence."));
    message("Factory finder", result);
    actions.replaceChildren(action("Open factory shortlist", () => { close(); openCase(data); }, "primary"));
  }
  function clearControls() {
    clearTimeout(timer);
    typing.remove();
    actions.replaceChildren();
    answer.hidden = true;
  }
  function exampleControls() {
    if (frame === timeline.length) return;
    const next = timeline[frame];
    const previousReply = log.querySelector(".chat-reply");
    const keepFocus = actions.contains(document.activeElement) || previousReply === document.activeElement;
    previousReply?.remove();
    actions.replaceChildren();
    if (next.reply) {
      const control = action("", () => {
        if (mode === "example" && timeline[frame] === next) advance();
      }, "primary chat-reply");
      typing.remove();
      const send = element("strong", next.intro ? "Send reply to start" : "Send reply", "send-cue");
      const arrow = element("span", "↑");
      arrow.setAttribute("aria-hidden", "true");
      send.append(arrow);
      control.append(element("small", "Your suggested reply"), element("span", next.reply, "reply-text"), send);
      if (next.intro) control.classList.add("first-reply");
      log.append(control);
      if (keepFocus) control.focus({preventScroll: true});
    } else {
      if (!typing.isConnected) log.append(typing);
    }
    scroll();
  }
  function stopClock() {
    clearTimeout(timer);
    if (clockStarted !== null) remainingMs = Math.max(0, remainingMs - (performance.now() - clockStarted));
    clockStarted = null;
  }
  function schedule() {
    stopClock();
    if (document.hidden || !dialog.open || frame >= timeline.length || timeline[frame].reply) return;
    clockStarted = performance.now();
    timer = setTimeout(advance, remainingMs);
  }
  function advance() {
    stopClock();
    if (mode !== "example" || frame >= timeline.length) return;
    const visible = timeline[frame++].show();
    if (frame === timeline.length) return; // The result stays until the buyer chooses an action.
    // Budget for the content just revealed, including its speaker or photo caption.
    // 200 wpm is deliberately below the 238 wpm adult English non-fiction average.
    const words = visible.innerText.match(/[\p{L}\p{N}]+(?:[’'-][\p{L}\p{N}]+)*/gu) || [];
    remainingMs = Math.max(3000, words.length * 300 + 1000);
    exampleControls();
    schedule();
  }
  function buyerReply(text) {
    return {reply: text, show: () => message("Buyer", text)};
  }
  function startExample() {
    version++;
    stopClock();
    clearControls();
    mode = "example";
    log.replaceChildren();
    tasks = null;
    $("finder-mode").textContent = "Example conversation · recorded run";
    phase(0);
    const b = example.brief;
    const offer = example.comparison?.simulation && lowestQuote(eligibleQuotes(example).filter(r => r.status === "within target"));
    const stagesInRun = example.source_stages.filter(name => stages[name] && name !== "router");
    timeline = [
      {show: () => message("Factory finder", "Welcome. What would you like to source?")},
      {...buyerReply(opening), intro: true},
      {show: () => message("Factory finder", "Share a photo and I’ll look for makers with evidence they can build it.")},
      {reply: "Attach the example side-table photo", show: () => attachment(example.reference, "Reference · oak side table")},
      {show: () => { phase(1); return message("Factory finder", "How many pieces do you need?"); }},
      buyerReply(b.quantity + " tables."),
      {show: () => message("Factory finder", "What material and finish?")},
      buyerReply(b.material + ", " + b.finish + "."),
      {show: () => message("Factory finder", "And the size, destination and delivered budget?")},
      buyerReply(b.dimensions + ". " + b.destination + ". Up to " + money(b.target_landed_cost, b.currency) + " per table."),
      {show: () => { phase(2); return message("Factory finder", "I’ll find a direct manufacturer and ask in Chinese what it would cost to deliver your tables and when they could arrive."); }},
      ...stagesInRun.map((name, index) => ({show: () => {
        if (index === 0) stageList();
        return stage(name);
      }})),
      ...(offer ? supplierExchange(example, offer) : []),
      {show: () => deliver(example, offer)},
    ];
    frame = 0;
    advance();
  }
  function personal(src, name) {
    version++;
    clearControls();
    mode = "brief";
    reference = src;
    filename = name;
    brief = {currency: "USD", reference: name};
    web = false;
    question = 0;
    $("finder-mode").textContent = local ? "Your brief · local research" : "Your brief · saved in this browser tab";
    drawBrief();
  }
  function drawBrief() {
    clearControls();
    mode = "brief";
    phase(1);
    log.replaceChildren();
    message("Buyer", opening);
    attachment(reference, filename);
    message("Factory finder", local
      ? "I’ll look for direct manufacturers and check the evidence against your brief."
      : "Let’s prepare your brief here. You can download it and run the factory search in the local app.");
    for (let i = 0; i < question; i++) {
      message("Factory finder", prompts[i][1]);
      message("Buyer", String(brief[prompts[i][0]]));
    }
    if (question === prompts.length) { review(); return; }
    const [key, prompt, hint] = prompts[question];
    message("Factory finder", prompt);
    $("chat-label").textContent = prompt;
    input.setCustomValidity("");
    input.type = ["quantity", "target_landed_cost"].includes(key) ? "number" : "text";
    input.step = key === "quantity" ? "1" : "any";
    input.min = key === "quantity" ? "1" : "0.01";
    input.maxLength = key === "currency" ? 3 : 180;
    input.value = brief[key] ?? "";
    input.placeholder = hint;
    answer.hidden = false;
    if (question) actions.append(action("Previous answer", () => { question--; drawBrief(); }));
    input.focus({preventScroll: true});
    scroll();
  }
  function review() {
    mode = "review";
    clearControls();
    if (local) {
      message("Factory finder", "Your brief is ready. I can check saved supplier records or search supplier websites as well.");
      const label = element("label", undefined, "finder-web");
      const check = element("input");
      check.type = "checkbox";
      check.checked = web;
      check.onchange = () => { web = check.checked; };
      label.append(check, "Include live supplier web search");
      actions.append(label, action("Find manufacturers", research, "primary"));
    } else {
      message("Factory finder", "Your brief is ready. Download it and the reference image, then open them in Factory Desk on your computer to research this order.");
      const guide = element("a", "Local setup instructions");
      guide.href = "https://github.com/krmiddlebrook/furniture-sourcing-agents#set-up-with-a-coding-agent";
      actions.append(action("Download brief", () => download("brief.json", new Blob([JSON.stringify(brief, null, 2)], {type:"application/json"})), "primary"),
        action("Download reference image", () => download(filename, reference)), guide, action("See example results", () => { close(); openCase(example); }));
    }
    actions.append(action("Edit answers", () => { question = 0; drawBrief(); }));
    scroll();
  }
  async function research() {
    mode = "running";
    $("chat-upload-label").hidden = true;
    clearControls();
    phase(2);
    stageList();
    log.append(typing);
    scroll();
    try {
      const data = await runFinder({brief, image:reference.split(",")[1], web}, stage);
      mode = "done";
      openCase(data, false);
      deliver(data);
      if (!dialog.open) {
        $("notice").replaceChildren(document.createTextNode("Your sourcing case is ready. "), action("Open factory shortlist", () => openCase(data)));
      }
    } catch (error) {
      typing.remove();
      tasks.lastElementChild?.classList.remove("working");
      message("Factory finder", error.message);
      mode = "retry";
      actions.replaceChildren(action("Retry research", research, "primary"), action("Edit answers", () => { question = 0; drawBrief(); }));
    } finally {
      $("chat-upload-label").hidden = false;
    }
  }
  answer.onsubmit = (event) => {
    event.preventDefault();
    const key = prompts[question][0];
    let value = input.value.trim();
    input.setCustomValidity("");
    if (key === "currency") {
      value = value.toUpperCase();
      if (!/^[A-Z]{3}$/.test(value)) input.setCustomValidity("Use a three-letter currency code, such as USD.");
    } else if (input.type === "number") {
      value = Number(value);
      if (!Number.isFinite(value) || value <= 0 || (key === "quantity" && !Number.isSafeInteger(value))) input.setCustomValidity("Enter a positive amount.");
    } else if (!value) input.setCustomValidity("Enter an answer to continue.");
    if (!input.reportValidity()) return;
    brief[key] = value;
    question++;
    drawBrief();
  };
  input.oninput = () => input.setCustomValidity("");
  $("chat-upload-label").hidden = false;
  upload.onchange = async () => {
    const file = upload.files[0];
    if (!file) return;
    const ticket = ++version;
    try {
      if (!["image/png","image/jpeg"].includes(file.type) || file.size > 12 * 1024 * 1024) throw Error("Choose a PNG or JPEG under 12 MiB.");
      const data = await readImage(file);
      const image = new Image();
      image.src = data;
      await image.decode();
      if (ticket === version && !dialog.open && mode !== "running") {
        dialog.showModal();
        personal(data, file.name);
        input.focus();
      }
    } catch { $("notice").textContent = "Choose a readable PNG or JPEG under 12 MiB."; }
    upload.value = "";
  };
  function welcome() {
    greeting.currentTime = 0;
    greeting.play().catch(() => {});
  }
  function close() {
    stopClock();
    greeting.pause();
    dialog.close();
    $("open-tour").focus();
  }
  function open() {
    if (!dialog.open) dialog.showModal();
    $("tour-welcome").focus();
    if (!mode || mode === "example") startExample();
    else {
      scroll();
      if (mode !== "running" && !actions.querySelector("[data-restart]")) {
        const restart = action("Restart conversation", startExample);
        restart.dataset.restart = "true";
        actions.append(restart);
      }
    }
    welcome();
  }
  $("open-tour").disabled = false;
  $("open-tour").onclick = open;
  $("tour-skip").onclick = (event) => { event.preventDefault(); close(); };
  dialog.oncancel = (event) => { event.preventDefault(); close(); };
  document.addEventListener("visibilitychange", () => { if (mode === "example") schedule(); });
  window.addEventListener("pageshow", (event) => { if (event.persisted && !dialog.open) open(); });
  if (dialog.open) open();
}
