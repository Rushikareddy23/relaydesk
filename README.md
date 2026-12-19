# RelayDesk

A support-triage workbench for a B2B SaaS team. Given a ticket, RelayDesk retrieves relevant runbooks, proposes an evidence-linked next step, flags urgency, and records the reviewer's decision in SQLite. When the evidence is weak or conflicting, it abstains and drafts a clarifying reply instead of guessing.

**[Live demo](https://rushikareddy23.github.io/relaydesk/)**: the same interface running entirely in your browser (no server, cases saved locally). Click **Load demo queue** to see every scenario.

## Try it in 90 seconds

1. Install Python 3.12 if needed. From the extracted project directory, run `python app.py`.
2. Open http://127.0.0.1:8000 and choose **Duplicate webhook**. Analyze it, inspect the matched terms and the verification step, then approve the recommendation with a note.
3. Choose **Conflicting signals** or **Missing diagnostic details** and analyze again. The system abstains and drafts a reply asking the customer for details. Record **Request info** or an escalation and refresh the page to see the decision persist.
4. Click **Load demo queue** to add nine synthetic tickets. The urgent outage is flagged P1 and sorts to the top.

The default local demo has no dependencies or API credentials. The browser needs to be on the same computer as the server.

## How it works

| Stage | Implementation |
| --- | --- |
| Intake | The API validates ticket length and opens a case for review. |
| Retrieval | Token overlap ranks a versionable set of runbooks. Words are reduced to simple stems, so “webhooks” or “duplicated” match the signals “webhook” and “duplicate”. A candidate needs two distinct signals. Ties in local mode require review. |
| Priority | Urgent wording (“down”, “production”, “all users”) marks a ticket P1; questions and cosmetic issues mark it P3. The queue lists open cases by priority. |
| Abstention | An unrouted ticket gets a drafted clarifying reply: the tied runbooks for a conflict, a screenshot request for a minor question, or a request for error codes and timing otherwise. |
| Optional model | The OpenAI Responses API may select an eligible runbook ID or abstain. The server validates the ID and renders action text exclusively from that runbook. Timeouts and invalid output fall back to local routing. |
| Review | A reviewer can approve an evidence-backed recommendation, request information, or escalate. Every decision requires a note. A conditional SQLite update prevents a second decision from overwriting the first; a decided case can be explicitly reopened. |

For a customer rollout, start by replacing the synthetic catalog in `runbooks.json` with approved runbooks from that customer's support team. Each entry declares a stable ID, owner, signals, proposed action and verification step. Update the evaluation fixtures to match the new catalog before changing the routing threshold.

## Evaluation

Run `python evaluate.py` to reproduce the comparison. The 24 hand-authored synthetic cases include 18 routable tickets and six intended abstentions.

| Strategy | Correct outcomes | False routes | Missed routes |
| --- | ---: | ---: | ---: |
| Highest-overlap candidate with no minimum score | 18/24 | 4 | 2 |
| Two-signal threshold with tie abstention | 21/24 | 0 | 3 |

A correct outcome includes a correct abstention. A false route is any incorrect runbook selection. A missed route is an abstention on a routable ticket. The stricter rule traded one additional missed route for four fewer false routes. Sparse descriptions reveal a retrieval limitation. This evaluation uses author-created cases and covers local routing. Production quality and model quality require separate evaluation with independently labeled tickets.

Word-form matching leaves both rows unchanged: the three missed routes use different words for the same problem (“the CRM disconnected” instead of a revoked token, “the same payload twice” without “webhook” or “event”, and “jobs sit untouched” instead of a queue backlog). Catching those needs semantic retrieval such as embeddings, which is the next planned step.

Run `python -m unittest -v` for the regression suite (12 tests). It covers routing, priority, drafted replies, review transitions, model fallback, and **demo parity**: the browser demo's routing in `static/offline.js` is run with Node.js on every evaluation ticket and must match `triage.py` exactly. GitHub Actions runs the tests and evaluation on pushes and pull requests.

## Live demo

`python build_demo.py` writes `docs/index.html`, one self-contained page that combines `static/`, `runbooks.json` and `static/offline.js` (a browser mirror of `triage.py` and the API routes). GitHub Pages serves it from `docs/`. A test fails if the published page is out of date with its sources. The demo has no model option and stores cases in the browser only.

## Optional model routing

Set `OPENAI_API_KEY` and `RELAYDESK_MODEL` in the environment before starting the server. Use a Responses API model available in your OpenAI project. Check **Send this ticket to OpenAI for routing** for an individual case. This sends the ticket and eligible candidate metadata to the configured provider. The server requests `store: false`. Use synthetic tickets for this demo. Automated tests mock provider failure and invalid output. Live provider execution requires credentials.

## Scope

RelayDesk is a single-user, loopback-only demo. Approvals are recorded locally. The demo contains six fictional runbooks and performs no external ticket updates or operational actions. A shared deployment would need authenticated users, tenant isolation, retention controls, an authorized ticketing connector, and an independent evaluation set.
