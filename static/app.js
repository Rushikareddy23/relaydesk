// RelayDesk reviewer UI. Talks to app.py, or to static/offline.js in the browser-only demo.
const offline = window.RelayDeskOffline;
const LABEL = {pending: "Pending", approved: "Approved", escalated: "Escalated", info_requested: "Info requested"};
const RANK = {P1: 0, P2: 1, P3: 2};
const TOKEN = /[a-z0-9]+(?:[-_][a-z0-9]+)*/g;
const samples = {
  duplicate: "The customer received the same webhook event twice. Delivery logs show a redelivery and the integration created a duplicate order.",
  quota: "The partner API returns 429 during request bursts. The client ignores Retry-After and continues sending requests without backoff.",
  outage: "URGENT: SSO login is down in production for all users. The SAML assertion fails with an issuer mismatch after this morning's identity change.",
  unclear: "The customer says reporting looks wrong this morning. We do not have a timestamp, screenshot, or reproduction steps.",
  mixed: "A webhook event arrived twice. The connector also shows OAuth token credentials errors."
};
const seedTickets = [
  samples.duplicate, samples.quota, samples.outage, samples.unclear, samples.mixed,
  "Our CSV import keeps failing: the column headers don't match the field mapping in the upload template.",
  "Jobs are stuck pending. The worker queue backlog keeps growing and consumer lag is over 40 minutes.",
  "Salesforce sync stopped with invalid_grant. Looks like the OAuth token was revoked when an admin left.",
  "Quick question: is there a typo on the billing settings page? Minor, not blocking anything."
];
const find = (selector) => document.querySelector(selector);
const notice = find("#notice");
const ticketBox = find("#ticket");
let activeId;
let filter = "all";
let query = "";
let lastRows = [];

// Display-only copy of triage.stem, used to highlight matched words in the ticket.
function stem(word) {
  if (/^\d+s?$/.test(word)) return word.replace(/s+$/, "");
  for (const suffix of ["ing", "ed", "es", "s"]) {
    if (word.endsWith(suffix) && word.length - suffix.length >= 3) { word = word.slice(0, -suffix.length); break; }
  }
  if (word.length > 3 && word.endsWith("e")) word = word.slice(0, -1);
  return word;
}
// SQLite stores UTC as "YYYY-MM-DD HH:MM:SS"; the offline demo stores ISO strings.
function when(value) {
  if (!value) return "";
  const date = new Date(value.includes("T") ? value : value.replace(" ", "T") + "Z");
  return isNaN(date) ? value : date.toLocaleString([], {dateStyle: "medium", timeStyle: "short"});
}
const priorityOf = row => row.result.priority || {level: "P2", words: []};

async function api(path, data) {
  const send = offline ? offline.fetch : fetch;
  const response = await send(path, data === undefined ? undefined : {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

// Matched runbook words are highlighted yellow, urgency words red.
function highlight(target, text, signals, urgent) {
  const wanted = new Set(signals.map(stem)), hot = new Set(urgent.map(stem));
  let last = 0;
  for (const m of text.toLowerCase().matchAll(TOKEN)) {
    const s = stem(m[0]);
    if (!wanted.has(s) && !hot.has(s)) continue;
    target.append(document.createTextNode(text.slice(last, m.index)));
    const mark = document.createElement("mark");
    if (!wanted.has(s)) mark.className = "urgent";
    mark.textContent = text.slice(m.index, m.index + m[0].length);
    target.append(mark);
    last = m.index + m[0].length;
  }
  target.append(document.createTextNode(text.slice(last)));
}

async function copy(text, what) {
  try { await navigator.clipboard.writeText(text); notice.textContent = what + " copied to the clipboard."; }
  catch { notice.textContent = "Copy was blocked by the browser."; }
}

function chipList(words) {
  const chips = document.createElement("div");
  chips.className = "chips";
  for (const word of words) {
    const chip = document.createElement("span");
    chip.textContent = word;
    chips.append(chip);
  }
  return chips;
}

function render(row) {
  activeId = row.id;
  const detail = find("#detail");
  detail.replaceChildren(find("#case-template").content.cloneNode(true));
  const field = name => detail.querySelector('[data-field="' + name + '"]');
  const set = (name, value) => { field(name).textContent = value; };
  const { runbook, reason, mode, evidence, confidence, draft } = row.result;
  const tied = row.result.tied || [];
  const priority = priorityOf(row);
  set("id", "Case #" + row.id + " / " + mode + " / " + when(row.created));
  set("title", runbook ? runbook.title : "Needs human triage");
  set("status", LABEL[row.status] || row.status);
  field("status").classList.add(row.status);
  set("priority", priority.level + (priority.words.length ? " · " + priority.words.join(", ") : ""));
  field("priority").classList.add(priority.level.toLowerCase());
  highlight(field("ticket"), row.ticket, evidence.flatMap(item => item.matches), priority.level === "P1" ? priority.words : []);
  set("reason", reason);
  if (runbook) {
    detail.querySelector(".guidance").hidden = false;
    set("runbook", runbook.id + " / " + runbook.owner + (confidence ? " / " + confidence : ""));
    set("action", runbook.action);
    set("check", runbook.check);
  }
  if (draft) {
    detail.querySelector(".draft").hidden = false;
    set("draft", draft);
    detail.querySelector(".copy-draft").addEventListener("click", () => copy(draft, "Reply"));
  }
  const list = detail.querySelector(".evidence");
  for (const item of evidence) {
    const entry = document.createElement("li");
    if (runbook && item.id === runbook.id) entry.className = "lead";
    const head = document.createElement("div");
    head.className = "row";
    const source = document.createElement("strong");
    source.textContent = item.id + " · " + item.title;
    head.append(source);
    if (item.total) {
      const score = document.createElement("span");
      score.textContent = item.matches.length + " of " + item.total + " signals";
      head.append(score);
    }
    const meter = document.createElement("div");
    meter.className = "meter";
    const fill = document.createElement("span");
    fill.style.width = Math.round(100 * item.matches.length / (item.total || 9)) + "%";
    meter.append(fill);
    entry.append(head, meter, chipList(item.matches));
    list.append(entry);
  }
  if (!evidence.length) {
    const entry = document.createElement("li");
    entry.textContent = "No matching runbook signals.";
    list.append(entry);
  }
  const review = detail.querySelector(".review");
  review.hidden = row.status !== "pending";
  review.querySelector('[value="approved"]').disabled = !runbook;
  const owners = runbook ? [runbook.owner] : tied;
  if (owners.length) review.querySelector('[value="escalated"]').textContent = "Escalate to " + owners.join(" / ");
  if (!runbook) {
    const why = review.querySelector(".why");
    why.hidden = false;
    why.textContent = (tied.length
      ? "Approve is off because two runbooks matched equally."
      : "Approve is off because no runbook matched at least two signals.") +
      " Send the suggested reply with Request info, or escalate.";
  }
  if (row.status !== "pending") {
    const box = detail.querySelector(".decision");
    box.hidden = false;
    set("decision", (LABEL[row.status] || row.status) + " · " + row.note + " (" + when(row.reviewed) + ")");
    box.querySelector(".reopen").addEventListener("click", async () => {
      try { await api("/api/reopen", {id: row.id}); notice.textContent = "Case #" + row.id + " reopened."; await refresh(row.id); }
      catch (error) { notice.textContent = error.message; }
    });
  }
  const note = review.querySelector("#review-note");
  note.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") review.querySelector("button:not(:disabled)").click();
  });
  review.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = event.submitter;
    button.disabled = true;
    try {
      await api("/api/review", {id: row.id, decision: button.value, note: note.value});
      notice.textContent = "Decision recorded for case #" + row.id + ".";
      await refresh(row.id);
    } catch (error) {
      notice.textContent = error.message;
      button.disabled = false;
    }
  });
}

function renderStats(rows) {
  const open = rows.filter(row => row.status === "pending");
  find("#s-open").textContent = open.length;
  find("#s-p1").textContent = open.filter(row => priorityOf(row).level === "P1").length;
  find("#s-routed").textContent = rows.length ? Math.round(100 * rows.filter(row => row.result.runbook).length / rows.length) + "%" : "–";
  find("#s-done").textContent = rows.length - open.length;
}

function renderFilters(rows) {
  const box = find(".filters");
  box.replaceChildren();
  for (const name of ["all", "pending", "approved", "info_requested", "escalated"]) {
    const count = name === "all" ? rows.length : rows.filter(row => row.status === name).length;
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = (name === "all" ? "All" : LABEL[name]) + " " + count;
    button.setAttribute("aria-pressed", String(filter === name));
    button.addEventListener("click", () => { filter = name; refresh(); });
    box.append(button);
  }
}

async function refresh(selectedId = activeId) {
  const rows = lastRows = await api("/api/cases");
  renderStats(rows);
  renderFilters(rows);
  const queue = find("#cases");
  queue.replaceChildren();
  // Open cases first, most urgent first, then newest.
  const shown = rows.filter(row => (filter === "all" || row.status === filter) &&
      (!query || row.ticket.toLowerCase().includes(query) || "#" + row.id === query))
    .sort((a, b) => (a.status !== "pending") - (b.status !== "pending") ||
      RANK[priorityOf(a).level] - RANK[priorityOf(b).level] || b.id - a.id);
  if (!rows.length) queue.textContent = "No tickets yet. Analyze one, or load the demo queue.";
  else if (!shown.length) queue.textContent = "No matching cases.";
  for (const row of shown) {
    const button = document.createElement("button");
    const pr = document.createElement("span");
    pr.className = "pr " + priorityOf(row).level.toLowerCase();
    pr.textContent = priorityOf(row).level;
    const label = document.createElement("span");
    label.textContent = "#" + row.id + " " + (row.result.runbook?.title || "Needs human triage");
    const status = document.createElement("small");
    status.textContent = LABEL[row.status] || row.status;
    status.className = row.status;
    button.append(pr, label, status);
    button.setAttribute("aria-current", String(row.id === selectedId));
    button.addEventListener("click", () => {
      queue.querySelectorAll("button").forEach((item) => item.setAttribute("aria-current", String(item === button)));
      render(row);
    });
    queue.append(button);
  }
  const selected = rows.find((row) => row.id === selectedId);
  if (selected) render(selected);
  else if (!rows.length) {
    const detail = find("#detail");
    detail.replaceChildren();
    const title = document.createElement("h2");
    title.textContent = "Case review";
    const text = document.createElement("p");
    text.textContent = "Analyze a ticket, load the demo queue, or select a case to inspect its evidence.";
    detail.append(title, text);
  }
}

async function renderLibrary() {
  const runbooks = await api("/api/runbooks");
  find("#rb-count").textContent = "(" + runbooks.length + ")";
  const grid = find("#rb-grid");
  for (const rb of runbooks) {
    const card = document.createElement("div");
    card.className = "rb";
    const eyebrow = document.createElement("p");
    eyebrow.className = "eyebrow";
    eyebrow.textContent = rb.id + " / " + rb.owner;
    const title = document.createElement("h3");
    title.textContent = rb.title;
    const action = document.createElement("p");
    action.textContent = rb.action;
    card.append(eyebrow, title, action, chipList(rb.signals));
    grid.append(card);
  }
}

function updateCount() {
  find("#count").textContent = ticketBox.value.length.toLocaleString() + " / 2,400";
}
find("#sample").addEventListener("change", (event) => {
  if (event.target.value) ticketBox.value = samples[event.target.value];
  updateCount();
});
ticketBox.addEventListener("input", updateCount);
ticketBox.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") find("#intake").requestSubmit();
});
find("#search").addEventListener("input", (event) => { query = event.target.value.trim().toLowerCase(); refresh(); });

find("#intake").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.target.querySelector('button[type="submit"]');
  button.disabled = true;
  notice.textContent = "Analyzing ticket…";
  try {
    const row = await api("/api/cases", {ticket: ticketBox.value, use_model: find("#model").checked});
    filter = "all";
    await refresh(row.id);
    event.target.reset();
    updateCount();
    notice.textContent = "Case #" + row.id + " is ready for review.";
  } catch (error) {
    notice.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

find("#seed").addEventListener("click", async () => {
  let last;
  try {
    for (const ticket of seedTickets) last = await api("/api/cases", {ticket, use_model: false});
    filter = "all";
    await refresh(last.id);
    notice.textContent = "Loaded " + seedTickets.length + " synthetic tickets.";
  } catch (error) {
    notice.textContent = error.message;
  }
});

// Reset only exists in the offline demo; the server keeps its SQLite history.
const resetButton = find("#reset");
let resetArmed = false;
resetButton.addEventListener("click", async () => {
  if (!resetArmed) {   // two-step reset instead of confirm(), which some frames block
    resetArmed = true;
    resetButton.textContent = "Click again to clear all cases";
    setTimeout(() => { resetArmed = false; resetButton.textContent = "Reset demo"; }, 4000);
    return;
  }
  resetArmed = false;
  resetButton.textContent = "Reset demo";
  offline.reset();
  activeId = undefined;
  filter = "all";
  await refresh();
  notice.textContent = "Demo cleared.";
});

// Copy every case and decision as JSON, for an audit trail or a hand-off.
find("#export").addEventListener("click", () => {
  const log = lastRows.map(row => ({
    case: row.id, created: row.created, priority: priorityOf(row).level, status: row.status,
    runbook: row.result.runbook?.id || null, confidence: row.result.confidence || null, reason: row.result.reason,
    note: row.note || null, reviewed: row.reviewed || null, ticket: row.ticket
  }));
  copy(JSON.stringify(log, null, 2), log.length + " case" + (log.length === 1 ? "" : "s"));
});

if (offline) {
  resetButton.hidden = false;
  find("#mode").textContent = "Offline demo";
  find("#storage-note").textContent = "This demo runs in your browser and saves cases here until you reset it.";
}
Promise.all([refresh(), renderLibrary(), api("/api/health").then((health) => {
  find("#model-option").hidden = !health.model_enabled;
  if (health.model_enabled) find("#mode").textContent = "Model available";
})]).catch((error) => { notice.textContent = error.message; });
