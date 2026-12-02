"use strict";

// The film and stills show the bundled order, including when replayed from a private case.
function setupWelcomeTour(enterCase, hasQuotes) {
  const get = (id) => document.getElementById(id);
  const dialog = get("tour-dialog");
  const film = get("tour-film");
  const opener = get("open-tour");
  const next = get("tour-next");
  const back = get("tour-back");
  const play = get("tour-play");
  const sound = get("tour-sound");
  const steps = [...dialog.querySelectorAll(".tour-steps button")];
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const greeting = new Audio();
  greeting.preload = "none";
  greeting.src = "./welcome.mp3";
  const scenes = [
    ["I want to buy furniture directly from a factory in China.",
      "Add your photo, size, finish, quantity and budget to compare factory prices and delivery dates.",
      "Example brief · 100 solid-oak tables"],
    ["Show me who actually makes it.",
      "In Factory shortlist, open “Inspect evidence” to read the supplier’s claim and see what still needs confirmation.",
      "Supplier evidence · JL&C’s published factory claim"],
    ["Help me ask for a quote in Mandarin.",
      "Choose “Review bilingual RFQ.” Check the English and Chinese, then download the draft to send directly to the factory.",
      "Example inquiry · Delivered price and arrival date"],
    ["Which offer works for my order?",
      "Expand a price or arrival date to read the reply. Accept partner finishing, require a sample, or exclude the factory.",
      "Simulated replies · San Diego delivery"],
  ];
  const seenKey = "factory-desk.welcome.v1";
  const stepMs = 6000;
  let step = 0;
  let elapsed = 0;
  let started = 0;
  let timer;
  let playing = true;
  let finished = false;

  function freezeClock() {
    clearTimeout(timer);
    if (started) elapsed = Math.min(stepMs, elapsed + performance.now() - started);
    started = 0;
    film.pause();
  }

  function runClock() {
    if (!playing || document.hidden || !dialog.open) return;
    started = performance.now();
    timer = setTimeout(() => {
      if (step < scenes.length - 1) selectStep(step + 1);
      else {
        freezeClock();
        playing = false;
        finished = true;
        play.textContent = "Replay tour";
      }
    }, Math.max(0, stepMs - elapsed));
  }

  function syncFilm() {
    // The still is always available during loading, seeking and reduced-motion playback.
    film.hidden = true;
    if (!dialog.open || document.hidden || reducedMotion.matches || film.readyState < 1) return;
    const offset = elapsed + (started ? performance.now() - started : 0);
    const position = (step * stepMs + Math.min(stepMs - 60, offset)) / 1000;
    if (Math.abs(film.currentTime - position) > 0.08) film.currentTime = position;
    if (!film.seeking && film.readyState >= 2) film.hidden = false;
    if (playing) film.play().catch(() => { film.hidden = true; });
  }

  function selectStep(index) {
    freezeClock();
    step = index;
    elapsed = 0;
    finished = false;
    const [title, text, caption] = scenes[index];
    get("tour-title").textContent = title;
    get("tour-text").textContent = text;
    get("tour-caption").textContent = caption;
    get("tour-art").setAttribute("aria-label", [
      "A side table with a $60 delivered budget per unit and a clear matte finish.",
      "JL&C states that it manufactures in-house without subcontracting at any production stage.",
      "A request for the delivered price and arrival date in San Diego, written in English and Chinese.",
      "Simulated offers: JL&C, $54 per table arriving March 12. Licheng, $52 arriving March 19 with partner finishing to review.",
    ][index]);
    get("tour-art").style.backgroundPosition =
      (index % 2 ? "100%" : "0%") + " " + (index > 1 ? "100%" : "0%");
    steps.forEach((button, i) => {
      if (i === index) button.setAttribute("aria-current", "step");
      else button.removeAttribute("aria-current");
    });
    next.textContent = index < 3 ? "Next" : hasQuotes() ? "Compare offers" : "See factory shortlist";
    back.disabled = index === 0;
    play.textContent = playing ? "Pause tour" : "Play tour";
    runClock();
    syncFilm();
  }

  function welcome() {
    greeting.currentTime = 0;
    greeting.play().catch(() => { sound.textContent = "Hear welcome"; });
  }
  greeting.onplay = () => { sound.textContent = "Silence welcome"; };
  greeting.onpause = greeting.onended = () => { sound.textContent = "Hear welcome"; };
  sound.onclick = () => { if (greeting.paused) welcome(); else greeting.pause(); };
  film.onloadedmetadata = syncFilm;
  film.onloadeddata = film.onseeked = () => {
    film.hidden = reducedMotion.matches || !dialog.open || Math.floor(film.currentTime / 6) !== step;
  };

  function openTour() {
    dialog.showModal();
    get("tour-welcome").focus();
    playing = !reducedMotion.matches;
    if (!film.hasAttribute("src") && !reducedMotion.matches) {
      film.preload = "auto";
      film.src = "./tour.mp4";
      film.load();
    }
    selectStep(0);
    welcome();
  }
  opener.disabled = false;
  opener.onclick = openTour;
  steps.forEach((button, index) => { button.onclick = () => selectStep(index); });
  back.onclick = () => selectStep(step - 1);
  next.onclick = () => {
    if (step < 3) selectStep(step + 1);
    else closeTour("finish");
  };
  play.onclick = () => {
    if (finished) {
      playing = true;
      selectStep(0);
    } else {
      freezeClock();
      playing = !playing;
      play.textContent = playing ? "Pause tour" : "Play tour";
      runClock();
      syncFilm();
    }
  };
  function closeTour(reason) {
    freezeClock();
    greeting.pause();
    try { localStorage.setItem(seenKey, "seen"); } catch { /* Storage is optional. */ }
    dialog.close(reason);
    if (reason === "finish") enterCase();
    else opener.focus();
  }
  get("tour-skip").onclick = () => closeTour("skip");
  dialog.oncancel = (event) => {
    event.preventDefault();
    closeTour("skip");
  };
  document.addEventListener("visibilitychange", () => {
    if (!dialog.open) return;
    if (document.hidden) {
      freezeClock();
      greeting.pause();
    } else {
      runClock();
      syncFilm();
    }
  });
  reducedMotion.addEventListener("change", () => {
    if (!dialog.open || !reducedMotion.matches) return;
    freezeClock();
    playing = false;
    play.textContent = "Play tour";
    film.hidden = true;
  });
  let seen = false;
  try { seen = localStorage.getItem(seenKey) === "seen"; } catch { /* Show on this visit. */ }
  if (!seen) openTour();
}
