"use strict";
const $ = (id) => document.getElementById(id);
const fixture = new URLSearchParams(location.search).get("fixture") || "";
let data = null;
let bootId = "";

const pad = (n) => String(n).padStart(2, "0");
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const nice = (s) => s.split("-").reverse().join("/");

function addMonths(months) {
  const d = new Date();
  const day = d.getDate();
  d.setMonth(d.getMonth() + months);
  if (d.getDate() !== day) d.setDate(0);
  return iso(d);
}

function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { $("toast").hidden = true; }, 5000);
}

function banner(text) {
  $("banner").textContent = text;
  $("banner").hidden = !text;
}

async function post(path, body) {
  if (fixture) throw new Error("Demo data: nothing is saved.");
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Token": data.token },
    body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

async function act(button, work, done) {
  button.disabled = true;
  try {
    await work();
    toast(done);
    await refresh();
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function countdown(letter) {
  if (letter.sent) return nice(letter.send_date);
  if (letter.days <= 0) return `due ${nice(letter.send_date)}`;
  const away = letter.days === 1 ? "tomorrow"
    : letter.days < 60 ? `in ${letter.days} days`
    : letter.days < 730 ? `in ${Math.round(letter.days / 30.4)} months`
    : `in ${Math.round(letter.days / 365.25)} years`;
  return `${nice(letter.send_date)} (${away})`;
}

function row(letter) {
  const item = el("li");
  item.dataset.testid = "letter";
  const head = el("div", "letter");
  const words = el("div", "words");
  words.append(el("div", "subject", letter.subject), el("div", "meta", countdown(letter)));
  const actions = el("div", "actions");
  const read = el("button", "", "Read");
  const open = async () => {
    try {
      const response = await fetch(`/api/letter?id=${encodeURIComponent(letter.id)}`);
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      item.append(el("pre", "", result.body));
      read.textContent = "Hide";
    } catch (error) { toast(error.message); }
  };
  read.onclick = () => {
    const shownBody = item.querySelector("pre");
    if (shownBody) { shownBody.remove(); read.textContent = "Read"; return; }
    askSeals(open);
  };
  actions.append(read);
  if (!letter.sent) {
    const cancel = el("button", "", "Cancel");
    cancel.onclick = () => {
      if (!confirm(`Cancel "${letter.subject}"? The file moves to the cancelled folder.`)) return;
      act(cancel, () => post("/api/cancel", { id: letter.id }), "Letter cancelled");
    };
    actions.append(cancel);
  }
  head.append(words, actions);
  item.append(head);
  return item;
}

function render() {
  const waiting = data.letters.filter((l) => !l.sent);
  const sent = data.letters.filter((l) => l.sent);
  $("waiting").replaceChildren(...(waiting.length ? waiting.map(row) : [el("li", "empty", "No letters waiting.")]));
  $("sent").replaceChildren(...sent.map(row));
  $("delivered").hidden = !sent.length;
  const next = waiting.map((l) => l.send_date).sort()[0];
  $("summary").textContent = waiting.length
    ? `${waiting.length} sealed letter${waiting.length === 1 ? "" : "s"} on the way. The next arrives ${nice(next)}.`
    : "Nothing sealed yet.";
  renderHealth();
}

const day = (seconds) => nice(iso(new Date(seconds * 1000)));

function renderHealth() {
  const h = data.health;
  const login = h.login;
  const checks = [
    [data.settings.has_password, "Password saved", "Add your address and app password to config/email.json"],
    [login && login.ok, login && login.ok ? `Mail server accepted the password on ${day(login.at)}` : "Mail server accepts the password",
      (login && login.error) || "Not checked yet"],
    [h.tested, h.tested ? `Test email sent on ${day(h.tested)}` : "Test email sent", "Press Send test email and look in your inbox"],
    [h.autostart, "Starts with Windows", "Run: python src/web.py --autostart on"],
    [h.folder, "Letters folder found", "It is created when you seal your first letter"],
  ];
  $("health").replaceChildren(...checks.map(([ok, label, fix]) => {
    const item = el("li", ok ? "" : "bad");
    const words = el("div");
    words.append(el("div", "", label));
    if (!ok) words.append(el("div", "meta", fix));
    item.append(el("span", "mark", ok ? "\u2713" : "!"), words);
    return item;
  }));
  $("nav-setup").classList.toggle("warn", checks.some(([ok]) => !ok));
}

function status() {
  const login = data.health.login;
  if (!data.settings.ready) banner("Letters will not be delivered yet: finish Setup.");
  else if (login && !login.ok) banner(`Letters cannot be delivered. ${login.error}`);
  else banner(data.failure ? `Last delivery failed: ${data.failure}` : "");
}

const shown = (d) => JSON.stringify([d.letters, d.settings, d.health, d.failure]);

const QUESTIONS = [
  ["This letter is sealed for later. Open it now?", "Break the first seal"],
  ["You wrote it to be surprised. Still want to look?", "Break the second seal"],
  ["Last one. Reading now spoils it for good.", "Break the last seal"],
];
const TABS = ["write", "questions", "sent", "setup"];
let broken = 0;
let unseal = null;

function seals() {
  document.querySelectorAll(".seals span").forEach((seal, i) => seal.classList.toggle("broken", i < broken));
  [$("question").textContent, $("break").textContent] = QUESTIONS[broken];
}

function askSeals(then) {
  broken = 0;
  unseal = then;
  seals();
  $("lock").showModal();
}

function show(name) {
  const tab = TABS.includes(name) ? name : "write";
  for (const id of TABS) {
    $(`tab-${id}`).hidden = id !== tab;
    $(`nav-${id}`).setAttribute("aria-selected", String(id === tab));
  }
  // Leaving Sent reseals whatever was read.
  if (tab !== "sent" && data) render();
  if (tab === "questions") loadDraft();
  if (tab === "write") loadCompose();
  history.replaceState(null, "", `${location.pathname}${location.search}#${tab}`);
}

for (const id of TABS) $(`nav-${id}`).onclick = () => show(id);
$("break").onclick = () => {
  broken += 1;
  if (broken < QUESTIONS.length) { seals(); return; }
  $("lock").close();
  unseal();
};
$("keep").onclick = () => $("lock").close();
addEventListener("hashchange", () => show(location.hash.slice(1)));

async function refresh() {
  try {
    const response = await fetch(`/state.json?fixture=${encodeURIComponent(fixture)}`, { cache: "no-store" });
    const next = await response.json();
    if (!response.ok) throw new Error(next.error);
    if (bootId && bootId !== next.boot_id) { location.reload(); return; }
    bootId = next.boot_id;
    const changed = !data || shown(data) !== shown(next);
    data = next;
    if (changed) render();
    status();
  } catch (error) {
    banner("CapsuleMail is not answering. Start it again with scripts/run-app.bat.");
  }
}

function markPreset(months) {
  document.querySelectorAll("[data-months]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.months === months)));
}

function pickDate(months) {
  $("date").value = addMonths(months);
  markPreset(String(months));
}

const saveDate = () => localStorage.setItem("draft-date", $("date").value);
document.querySelectorAll("[data-months]").forEach((b) => { b.onclick = () => { pickDate(Number(b.dataset.months)); saveDate(); }; });
$("date").oninput = () => { markPreset(""); saveDate(); };
const tomorrow = new Date();
tomorrow.setDate(tomorrow.getDate() + 1);
$("date").min = iso(tomorrow);
pickDate(12);
const kept = localStorage.getItem("draft-date");
if (kept && kept >= $("date").min) {
  $("date").value = kept;
  markPreset([1, 6, 12, 60].map(String).find((m) => addMonths(Number(m)) === kept) || "");
}

for (const id of ["subject", "body"]) {
  $(id).value = localStorage.getItem(`draft-${id}`) || "";
  $(id).addEventListener("input", () => localStorage.setItem(`draft-${id}`, $(id).value));
}

// The letter shows *italics* and **bold** as they will arrive; the hidden #body keeps the markdown that is sent.
function showBody() {
  const parts = $("body").value.split(/(\*\*[^*\n]+\*\*|\*[^*\n]+\*)/);
  $("view").replaceChildren(...parts.map((part, i) => {
    if (i % 2 === 0) return document.createTextNode(part);
    const marks = part.startsWith("**") ? 2 : 1;
    return el(marks === 2 ? "strong" : "em", "", part.slice(marks, -marks));
  }).filter((node) => node.textContent));
}

function markdownOf(node) {
  if (node.nodeType === Node.TEXT_NODE) return node.data;
  if (node.nodeName === "BR") return "\n";
  const inner = [...node.childNodes].map(markdownOf).join("");
  const mark = { EM: "*", I: "*", STRONG: "**", B: "**" }[node.nodeName];
  return mark && inner.trim() ? `${mark}${inner}${mark}` : inner;
}

$("view").addEventListener("input", () => {
  // A lone trailing line break is the browser's caret filler, not part of the letter.
  $("body").value = markdownOf($("view")).replace(/\n$/, "");
  if (!$("body").value) $("view").replaceChildren();
  $("body").dispatchEvent(new Event("input"));
});
showBody();

// A letter Claude drafted (data/letter.json) fills the Write tab once per id. Text the user typed is asked about first.
const COMPOSE_APPLIED = "compose-applied";
let drafted = "";  // id of the drafted letter on the page; sealing sends it so the server can clear it
let composing = false;

function showDrafted(id) {
  drafted = id;
  $("compose-hint").hidden = !id;
}

async function loadCompose() {
  if (fixture || composing) return;
  composing = true;
  try {
    const response = await fetch("/api/compose", { cache: "no-store" });
    const letter = await response.json();
    if (!response.ok) throw new Error(letter.error);
    if (!letter.id) { showDrafted(""); return; }
    if (localStorage.getItem(COMPOSE_APPLIED) === letter.id) { showDrafted(letter.id); return; }
    const other = ($("subject").value && $("subject").value !== letter.subject)
      || ($("body").value && $("body").value !== letter.body);
    if (other && !confirm("Claude drafted a letter. Replace the subject and letter in the Write tab with it?")) {
      showDrafted("");
      return;
    }
    $("subject").value = letter.subject;
    $("body").value = letter.body;
    showBody();
    localStorage.setItem("draft-subject", letter.subject);
    localStorage.setItem("draft-body", letter.body);
    if (letter.send_date >= $("date").min) {
      $("date").value = letter.send_date;
      markPreset("");
      saveDate();
    }
    localStorage.setItem(COMPOSE_APPLIED, letter.id);
    showDrafted(letter.id);
  } catch (error) {
    toast(`Could not load the drafted letter: ${error.message}`);
  } finally {
    composing = false;
  }
}

$("write").onsubmit = (event) => {
  event.preventDefault();
  const when = $("date").value;
  act($("send"), async () => {
    await post("/api/letters", { subject: $("subject").value, body: $("body").value, send_date: when, compose_id: drafted });
    for (const id of ["subject", "body"]) { $(id).value = ""; localStorage.removeItem(`draft-${id}`); }
    showBody();
    localStorage.removeItem("draft-date");
    localStorage.removeItem(COMPOSE_APPLIED);
    showDrafted("");
  }, `Sealed until ${nice(when)}`);
};

$("check").onclick = () => act($("check"), () => post("/api/check", {}), "Checked. Nothing was sent.");
$("test").onclick = () => act($("test"), () => post("/api/test", {}), "Test email sent. Check your inbox.");

// Questions tab: one textarea per question. The page never rewrites a box that has unsaved typing.
const draft = { dirty: false, saving: false, timer: null };
const SAVE_DELAY = 1000;

function setDraftStatus(text, bad) {
  $("draft-status").textContent = text;
  $("draft-status").className = bad ? "banner" : "hint";
}

let boxes = 0;
function draftBox(heading, prompt, answer) {
  const box = el("div", "draft-box");
  const label = el("label", "", heading);
  const area = el("textarea");
  area.id = `draft-answer-${boxes += 1}`;
  label.htmlFor = area.id;
  area.dataset.heading = heading;
  area.value = answer;
  area.rows = 6;
  area.addEventListener("input", onDraftInput);
  box.append(label, el("p", "hint", prompt), area);
  return box;
}

function renderDraft(form) {
  $("draft-title").textContent = form.title;
  $("draft-intro").replaceChildren(...form.intro.split("\n").filter(Boolean).map((line) => el("p", "", line)));
  $("draft-questions").replaceChildren(...form.questions.map((q) => draftBox(q.heading, q.prompt, q.answer)));
  const kept = form.extra.map((x) => draftBox(x.heading, "No longer one of your questions. Kept, not lost.", x.answer));
  $("draft-extra").replaceChildren(...kept);
}

async function loadDraft() {
  if (draft.dirty || draft.saving) return;  // never overwrite what the user is typing
  try {
    const response = await fetch("/api/draft", { cache: "no-store" });
    const form = await response.json();
    if (!response.ok) throw new Error(form.error);
    if (draft.dirty || draft.saving) return;
    renderDraft(form);
    setDraftStatus("Answers save as you type.");
  } catch (error) {
    setDraftStatus(`Could not load your answers: ${error.message}`, true);
  }
}

function onDraftInput() {
  draft.dirty = true;
  setDraftStatus("Changes not saved yet.");
  clearTimeout(draft.timer);
  draft.timer = setTimeout(saveDraft, SAVE_DELAY);
}

async function saveDraft() {
  clearTimeout(draft.timer);
  if (fixture) { setDraftStatus("Demo data: nothing is saved.", true); return; }
  const answers = {};
  for (const area of document.querySelectorAll("#tab-questions textarea")) answers[area.dataset.heading] = area.value;
  draft.dirty = false;
  draft.saving = true;
  setDraftStatus("Saving...");
  try {
    await post("/api/draft", { answers });
    setDraftStatus(`Saved ${new Date().toTimeString().slice(0, 8)}`);
  } catch (error) {
    draft.dirty = true;
    setDraftStatus(`Not saved: ${error.message}`, true);
  } finally {
    draft.saving = false;
  }
}

$("draft-save").onclick = saveDraft;
addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s" && !$("tab-questions").hidden) {
    event.preventDefault();
    saveDraft();
  }
});

window.onerror = (message, source, line) => {
  console.error("[app-error]", message);
  banner(`Page error: ${message}`);
  post("/__log", { message: `${message} at ${source}:${line}` }).catch(() => {});
};

window.__debug = {
  state: () => data,
  tab: show,
  help: () => "state(), tab('write'|'questions'|'sent'|'setup'); URL: ?fixture=full|empty|setup, #write|#questions|#sent|#setup",
};

// Demo data only: #sealing shows Sent with the seal question open, for screenshots.
if (fixture && location.hash === "#sealing") { show("sent"); askSeals(() => {}); }
else show(location.hash.slice(1));
loadCompose();
fetch("/api/build").then((r) => r.json()).then((b) => { $("build").textContent = b.line; });
Promise.all([refresh(), loadDraft()]).then(() => {
  document.body.dataset.overflow = String(document.documentElement.scrollWidth > innerWidth);
  document.body.dataset.ready = "1";
});
setInterval(refresh, 3000);
