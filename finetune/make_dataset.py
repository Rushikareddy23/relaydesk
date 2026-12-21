"""Build a synthetic training set for the ticket router.

Tickets are assembled from per-runbook pieces (system, symptom, context) so the
model sees varied wording. The 24 cases in ../eval_cases.json are never used
here; check_leakage() fails the build if any eval ticket, or a near copy of
one, ends up in the training data.

Labels: the six runbook IDs plus ABSTAIN for vague, off-topic or mixed tickets.
"""
import argparse
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EVAL = ROOT.parent / "eval_cases.json"

OPENERS = ["", "Hi team, ", "Hello, ", "Quick one: ", "Customer report: ", "Escalating from chat: ",
           "FYI ", "Ticket from an enterprise account: ", "Hey support, "]
CLOSERS = ["", " Can you help?", " Please advise.", " What should we check?", " This started today.",
           " It began after yesterday's release.", " Several users are affected.", " Any ideas?"]

PIECES = {
    "RB-101": {
        "system": ["Salesforce", "HubSpot", "the CRM connector", "our Pipedrive integration", "the Dynamics sync",
                   "the CRM integration", "the Zoho connection"],
        "symptom": [
            "stopped syncing and the logs show an expired access token",
            "fails with an unauthorized error since the refresh token was revoked",
            "asks us to reauthorize every time we open it",
            "returns invalid_grant when it tries to refresh",
            "lost its credentials after the admin changed their password",
            "shows 'authorization revoked' in the connection panel",
            "gets 401 responses on every scheduled sync",
            "disconnected because the user who authorized it was deactivated",
            "says the oauth token is no longer valid",
        ],
        "context": ["", " No records have come through since Monday.", " The last good sync was two days ago.",
                    " The admin rotated passwords last night.", " Nothing changed on our side."],
    },
    "RB-102": {
        "system": ["our webhook endpoint", "the order webhook", "the payment.succeeded event", "our consumer service",
                   "the event subscription", "the invoice webhook", "the shipment event feed"],
        "symptom": [
            "received the same event two times with one event ID",
            "is getting each delivery twice, so we created double records",
            "processed a redelivered event and charged the customer again",
            "saw a retried delivery that duplicated a downstream row",
            "got repeated events after a timeout and the handler ran twice",
            "created two tickets from one event because there is no idempotency check",
            "logged duplicate deliveries with matching delivery IDs",
            "replayed old events and we double-counted them",
        ],
        "context": ["", " Both copies have the same ID.", " We don't dedupe on our side yet.",
                    " It happens after slow responses from our server.", " Finance noticed the double entries."],
    },
    "RB-103": {
        "system": ["the CSV import", "our bulk upload", "the spreadsheet importer", "the contacts import",
                   "the data import wizard", "the product catalog upload", "the XLSX import"],
        "symptom": [
            "rejects the file because a required column is missing",
            "fails validation on a header we renamed",
            "can't map the 'Account ID' field to the template",
            "says the schema does not match the expected template",
            "drops every row because of a column mapping error",
            "complains about an unknown field in the header row",
            "worked last month but now rejects our file format",
            "shows thousands of rejected rows after the template changed",
        ],
        "context": ["", " We exported it from our old system.", " The file has 40,000 rows.",
                    " Someone edited the header in Excel.", " We used the same template as before."],
    },
    "RB-104": {
        "system": ["the job queue", "our background workers", "the export processing", "the sync jobs",
                   "the task runner", "the notification pipeline", "the report generator"],
        "symptom": [
            "has a growing backlog and the oldest job is over an hour old",
            "is lagging badly and pending jobs keep piling up",
            "looks stalled: nothing has completed for thirty minutes",
            "has queue depth climbing while the consumers sit idle",
            "is delayed by hours and new work keeps arriving",
            "shows workers stuck and the pending count rising",
            "is processing far slower than the enqueue rate",
        ],
        "context": ["", " Customers are waiting on exports.", " It started around the morning peak.",
                    " Restarting one worker didn't help.", " Job age keeps going up every sample."],
    },
    "RB-105": {
        "system": ["SSO", "our Okta login", "the Azure AD sign-in", "SAML login", "the identity provider setup",
                   "workspace sign-in", "the Google Workspace SSO"],
        "symptom": [
            "fails because the SAML assertion is rejected",
            "loops back to the sign-in page after authenticating",
            "breaks after we changed the issuer URL",
            "throws an identity provider mismatch error",
            "won't let users access the workspace after the IdP migration",
            "redirects forever between our IdP and the app",
            "says the assertion signature is invalid",
            "blocks everyone with an access denied page after login",
        ],
        "context": ["", " We moved identity providers last week.", " Local password login still works.",
                    " Our IT team updated the certificate.", " New hires can't get in at all."],
    },
    "RB-106": {
        "system": ["our API client", "the bulk API", "the partner integration", "our nightly script",
                   "the reporting API calls", "the mobile backend", "the data export API"],
        "symptom": [
            "is getting 429 Too Many Requests during bursts",
            "hits the rate limit and gets throttled",
            "exceeded the account quota for API requests",
            "ignores the Retry-After header and keeps failing",
            "keeps retrying without backoff and gets limited again",
            "is being throttled after sending thousands of requests per minute",
            "receives rate limit errors whenever the batch job runs",
        ],
        "context": ["", " We recently increased concurrency.", " It only happens at the top of the hour.",
                    " Our retry logic has no delay.", " The quota resets but it happens again."],
    },
}

# ABSTAIN examples: vague, off-topic, non-support, or mixing two runbooks' signals.
VAGUE = [
    "Something is broken, please look.", "The dashboard looks off today.", "We have an issue, call me.",
    "The numbers in the report seem wrong.", "Can someone check our account?", "Things are slow-ish, not sure why.",
    "A user said it doesn't work.", "There's an error but I don't have the message.",
    "We saw a weird token thing earlier, no details.", "Login is acting weird for one person, no error shown.",
    "Something happened with an event, not sure what.", "The import page looks different now.",
]
OFF_TOPIC = [
    "Can you change the portal theme to our brand colors?", "Please send me last month's invoice.",
    "How do I add a new teammate to billing?", "Our finance team needs a W-9.",
    "Can we schedule a renewal call?", "Do you offer a nonprofit discount?",
    "Please update the logo on our help center.", "Where can I download the mobile app?",
    "Can you cancel our trial?", "I want to change the email on my account.",
    "Is there a holiday support schedule?", "Please add dark mode as a feature request.",
]


def mixed(rng):
    a, b = rng.sample(sorted(PIECES), 2)
    pa, pb = PIECES[a], PIECES[b]
    joiner = rng.choice([", and also ", ". ", ". Separately, ", ". At the same time "])
    first = f"{rng.choice(pa['system'])} {rng.choice(pa['symptom'])}"
    # v2: mixed tickets use several joiners, so "and also" isn't the only cue.
    return f"{first[0].upper()}{first[1:]}{joiner}{rng.choice(pb['system'])} {rng.choice(pb['symptom'])}."


def ticket(rng, label):
    p = PIECES[label]
    sys_ = rng.choice(p["system"])
    body = f"{sys_[0].upper()}{sys_[1:]} {rng.choice(p['symptom'])}."
    # v2: a third of tickets are bare one-liners, so length alone can't signal ABSTAIN.
    if rng.random() < 0.33:
        return body
    return f"{rng.choice(OPENERS)}{body}{rng.choice(p['context'])}{rng.choice(CLOSERS)}".strip()


def norm(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def check_leakage(rows):
    evals = [norm(t) for _, t in json.loads(EVAL.read_text(encoding="utf-8-sig"))]
    for row in rows:
        words = set(norm(row["text"]).split())
        for e in evals:
            ew = set(e.split())
            if norm(row["text"]) == e or len(words & ew) / max(len(ew), 1) > 0.8:
                raise SystemExit(f"Leakage: training text too close to eval case: {e!r}")


def build(per_class, seed):
    rng = random.Random(seed)
    rows, seen = [], set()
    for label in sorted(PIECES):
        tries = 0
        count = 0
        while count < per_class and tries < per_class * 50:
            tries += 1
            text = ticket(rng, label)
            if text not in seen:
                seen.add(text)
                rows.append({"text": text, "label": label})
                count += 1
    abstain_pool = VAGUE + OFF_TOPIC
    for text in abstain_pool:
        rows.append({"text": text, "label": "ABSTAIN"})
    while sum(r["label"] == "ABSTAIN" for r in rows) < per_class:
        text = mixed(rng)
        if text not in seen:
            seen.add(text)
            rows.append({"text": text, "label": "ABSTAIN"})
    rng.shuffle(rows)
    check_leakage(rows)
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-class", type=int, default=80)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default=str(ROOT / "data" / "train.jsonl"))
    args = ap.parse_args()
    rows = build(args.per_class, args.seed)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    counts = {}
    for r in rows:
        counts[r["label"]] = counts.get(r["label"], 0) + 1
    print(f"Wrote {len(rows)} examples to {out}: {counts}")
