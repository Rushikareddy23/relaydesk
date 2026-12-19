// Browser-only RelayDesk for the static demo (GitHub Pages). It mirrors triage.py and the
// /api routes of app.py, keeping cases in this browser's localStorage. build_demo.py inlines
// it with runbooks.json; test_relaydesk.py checks it agrees with triage.py on every eval case.
(function (root) {
  const RUNBOOKS = root.RELAYDESK_RUNBOOKS;
  const TOKEN = /[a-z0-9]+(?:[-_][a-z0-9]+)*/g;
  const URGENT = ["outage", "down", "urgent", "critical", "emergency", "production", "sev1", "revenue", "everyone"];
  const MINOR = ["question", "wondering", "cosmetic", "minor", "typo", "feature", "suggestion"];
  const WIDE_IMPACT = /\ball (customers|users|accounts)\b/;
  const DECISIONS = ["approved", "escalated", "info_requested"];

  function stem(word) {
    if (/^\d+s?$/.test(word)) return word.replace(/s+$/, "");
    for (const suffix of ["ing", "ed", "es", "s"]) {
      if (word.endsWith(suffix) && word.length - suffix.length >= 3) { word = word.slice(0, -suffix.length); break; }
    }
    if (word.length > 3 && word.endsWith("e")) word = word.slice(0, -1);
    return word;
  }
  const words = text => new Set((text.toLowerCase().match(TOKEN) || []).map(stem));
  const byId = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

  function candidates(ticket) {
    const found = words(ticket);
    return RUNBOOKS.map(row => ({...row, matches: row.signals.filter(s => found.has(stem(s))).sort(byId)}))
      .filter(row => row.matches.length)
      .sort((a, b) => b.matches.length - a.matches.length || byId(a.id, b.id));
  }

  function priority(ticket) {
    const lower = ticket.toLowerCase(), found = words(lower);
    const hits = URGENT.filter(word => found.has(stem(word)));
    const wide = lower.match(WIDE_IMPACT);
    if (wide) hits.push(wide[0]);
    if (hits.length) return {level: "P1", words: hits};
    const low = MINOR.filter(word => found.has(stem(word)));
    return low.length ? {level: "P3", words: low} : {level: "P2", words: []};
  }

  function draftReply(level, tied) {
    if (tied.length) return "Thanks for the details. Your report points to more than one possible cause: " +
      tied.map(row => row.title + " (" + row.matches.join(", ") + ")").join(" and ") +
      ". Which of these started first, and when (with time zone)? Any error codes or request IDs will help us route this to the right team.";
    if (level === "P3") return "Thanks for flagging this! Could you send a screenshot or the exact text you noticed, and the page where you saw it? We'll pass it to the right team.";
    return "Thanks for reaching out. To investigate, could you share the exact error message or status code, when the problem started (with time zone), which integration or system is affected, and how many users or records are involved?";
  }

  function triage(ticket) {
    const ranked = candidates(ticket);
    const eligible = ranked.slice(0, 3).filter(row => row.matches.length >= 2);
    let selected = null, tied = [];
    let reason = "Fewer than two distinct signals matched any runbook.";
    if (eligible.length) {
      selected = eligible[0];
      if (eligible.length > 1 && eligible[0].matches.length === eligible[1].matches.length) {
        tied = eligible.filter(row => row.matches.length === eligible[0].matches.length);
        selected = null;
        reason = "Multiple runbooks matched equally. Ask for clarification.";
      } else {
        const margin = selected.matches.length - (ranked.length > 1 ? ranked[1].matches.length : 0);
        reason = "The leading runbook matched " + selected.matches.length + " signals, " + margin + " more than the next best.";
      }
    }
    let confidence = null;
    if (selected) {
      const others = ranked.filter(row => row.id !== selected.id).map(row => row.matches.length);
      const margin = selected.matches.length - Math.max(0, ...others);
      confidence = selected.matches.length >= 3 && margin >= 2 ? "Strong match" : "Moderate match";
    }
    const level = priority(ticket);
    return {
      runbook: selected, reason, mode: "Offline demo",
      evidence: ranked.slice(0, 3).map(row => ({id: row.id, title: row.title, owner: row.owner, total: row.signals.length, matches: row.matches})),
      tied: tied.map(row => row.owner), confidence, priority: level,
      draft: selected ? null : draftReply(level.level, tied),
    };
  }

  root.RelayDeskCore = {stem, candidates, priority, triage};
  if (typeof localStorage === "undefined") return;   // Node (parity test): logic only

  // ---- the /api routes of app.py, stored in this browser ----
  const STORE = "relaydesk.offline.v1";
  let rows = [];
  try { rows = JSON.parse(localStorage.getItem(STORE)) || []; } catch { rows = []; }
  const save = () => { try { localStorage.setItem(STORE, JSON.stringify(rows)); } catch { /* memory only */ } };
  const now = () => new Date().toISOString();
  const reply = (status, body) => ({ok: status < 400, status, json: async () => body});

  root.RelayDeskOffline = {
    reset() { rows = []; save(); },
    async fetch(path, options) {
      const data = options ? JSON.parse(options.body) : {};
      if (path === "/api/health") return reply(200, {status: "ok", model_enabled: false, offline: true});
      if (path === "/api/runbooks") return reply(200, RUNBOOKS);
      if (path === "/api/cases" && !options) return reply(200, rows.slice(0, 200));
      if (path === "/api/cases") {
        const ticket = typeof data.ticket === "string" ? data.ticket.trim() : "";
        if (ticket.length < 10 || ticket.length > 2400) return reply(400, {error: "Enter 10 to 2,400 characters."});
        const id = rows.reduce((max, row) => Math.max(max, row.id), 0) + 1;
        rows.unshift({id, ticket, result: triage(ticket), status: "pending", note: "", created: now(), reviewed: null});
        save();
        return reply(201, {id});
      }
      if (path === "/api/review") {
        const row = rows.find(item => item.id === data.id);
        if (!DECISIONS.includes(data.decision) || typeof data.note !== "string" || !data.note.trim())
          return reply(400, {error: "Enter a valid decision and reviewer note."});
        if (!row || row.status !== "pending" || (data.decision === "approved" && !row.result.runbook))
          return reply(409, {error: "Case unavailable or decision is invalid for its state."});
        Object.assign(row, {status: data.decision, note: data.note.trim(), reviewed: now()});
        save();
        return reply(200, {status: row.status});
      }
      if (path === "/api/reopen") {
        const row = rows.find(item => item.id === data.id);
        if (!row || row.status === "pending") return reply(409, {error: "Only decided cases can be reopened."});
        Object.assign(row, {status: "pending", note: "", reviewed: null});
        save();
        return reply(200, {status: "pending"});
      }
      return reply(404, {error: "Route not found."});
    },
  };
})(globalThis);
