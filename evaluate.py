"""Compare conservative routing against the highest-overlap candidate."""
import json

from triage import ROOT, candidates, triage


def evaluate():
    cases = json.loads((ROOT / "eval_cases.json").read_text(encoding="utf-8-sig"))
    outcomes = {name: {"correct": 0, "false_routes": 0, "missed_routes": 0}
                for name in ("Top match", "Review-aware routing")}
    for expected, ticket in cases:
        ranked = candidates(ticket)
        proposals = [
            ranked[0]["id"] if ranked else None,
            (triage(ticket)["runbook"] or {}).get("id"),
        ]
        for metrics, actual in zip(outcomes.values(), proposals):
            metrics["correct"] += actual == expected
            metrics["false_routes"] += actual is not None and actual != expected
            metrics["missed_routes"] += actual is None and expected is not None
    return {"cases": len(cases), "results": outcomes}


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
