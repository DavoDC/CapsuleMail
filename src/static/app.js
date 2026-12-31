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
  read.onclick = async () => {
    const open = item.querySelector("pre");
    if (open) { open.remove(); read.textContent = "Read"; return; }
    try {
      const response = await fetch(`/api/letter?id=${encodeURIComponent(letter.id)}`);
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      item.append(el("pre", "", result.body));
      read.textContent = "Hide";
    } catch (error) { toast(error.message); }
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
  $("sent-section").hidden = !sent.length;
  const s = data.settings;
  if (!$("settings").contains(document.activeElement)) {
    $("provider").value = s.provider;
    $("email").value = s.email;
    $("recipient").value = s.recipient === s.email ? "" : s.recipient;
  }
  $("password").placeholder = s.has_password ? "saved (blank keeps it)" : "";
  $("folder").textContent = `Letters are saved in ${s.letters_dir}`;
}

function status() {
  if (!data.settings.ready) banner("Letters will not be delivered yet: fill in Email settings below.");
  else banner(data.failure ? `Last delivery failed: ${data.failure}` : "");
}

const shown = (d) => JSON.stringify([d.letters, d.settings, d.failure]);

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

document.querySelectorAll("[data-months]").forEach((b) => { b.onclick = () => pickDate(Number(b.dataset.months)); });
$("date").oninput = () => markPreset("");
const tomorrow = new Date();
tomorrow.setDate(tomorrow.getDate() + 1);
$("date").min = iso(tomorrow);
pickDate(12);

for (const id of ["subject", "body"]) {
  $(id).value = localStorage.getItem(`draft-${id}`) || "";
  $(id).addEventListener("input", () => localStorage.setItem(`draft-${id}`, $(id).value));
}

$("write").onsubmit = (event) => {
  event.preventDefault();
  const when = $("date").value;
  act($("send"), async () => {
    await post("/api/letters", { subject: $("subject").value, body: $("body").value, send_date: when });
    for (const id of ["subject", "body"]) { $(id).value = ""; localStorage.removeItem(`draft-${id}`); }
  }, `Sealed until ${nice(when)}`);
};

async function saveSettings() {
  await post("/api/settings", {
    provider: $("provider").value, email: $("email").value,
    app_password: $("password").value, recipient: $("recipient").value,
  });
  $("password").value = "";
}

$("settings-form").onsubmit = (event) => {
  event.preventDefault();
  act(event.submitter, saveSettings, "Saved");
};
$("test").onclick = () => {
  if (!$("settings-form").reportValidity()) return;
  act($("test"), async () => { await saveSettings(); await post("/api/test", {}); }, "Test email sent. Check your inbox.");
};

window.onerror = (message, source, line) => {
  console.error("[app-error]", message);
  banner(`Page error: ${message}`);
  post("/__log", { message: `${message} at ${source}:${line}` }).catch(() => {});
};

window.__debug = {
  state: () => data,
  openSettings: () => { $("settings").open = true; },
  help: () => "state(), openSettings(); URL: ?fixture=full|empty|setup, #settings",
};

if (location.hash === "#settings") $("settings").open = true;
fetch("/api/build").then((r) => r.json()).then((b) => { $("build").textContent = `CapsuleMail ${b.line}`; });
refresh().then(() => {
  document.body.dataset.overflow = String(document.documentElement.scrollWidth > innerWidth);
  document.body.dataset.ready = "1";
});
setInterval(refresh, 3000);
