"""Compare the fine-tuned model with RelayDesk's keyword router on the 24 eval cases.

The eval cases are never used in training. A prediction counts as ABSTAIN when the
model picks ABSTAIN or when its top probability is below --threshold.
"""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from triage import triage  # noqa: E402  (RelayDesk's existing router)


def score(pairs):
    out = {"correct": 0, "false_routes": 0, "missed_routes": 0, "wrong_abstain_cases_routed": 0}
    for expected, actual in pairs:
        out["correct"] += actual == expected
        out["false_routes"] += actual is not None and actual != expected
        out["missed_routes"] += actual is None and expected is not None
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=str(ROOT / "model"))
    ap.add_argument("--threshold", type=float, default=0.6)
    ap.add_argument("--out", default=str(ROOT / "results.json"))
    args = ap.parse_args()

    cases = json.loads((ROOT.parent / "eval_cases.json").read_text(encoding="utf-8-sig"))
    tok = AutoTokenizer.from_pretrained(args.model)
    model = AutoModelForSequenceClassification.from_pretrained(args.model).eval()
    torch.set_num_threads(max(1, torch.get_num_threads()))

    # Warm-up so the first timed call isn't inflated.
    with torch.no_grad():
        model(**tok("warm up", return_tensors="pt"))

    model_preds, keyword_preds, latencies, details = [], [], [], []
    for expected, ticket in cases:
        start = time.perf_counter()
        with torch.no_grad():
            probs = model(**tok(ticket, return_tensors="pt", truncation=True, max_length=64)).logits.softmax(-1)[0]
        latencies.append((time.perf_counter() - start) * 1000)
        conf, idx = float(probs.max()), int(probs.argmax())
        label = model.config.id2label[idx]
        pred = None if label == "ABSTAIN" or conf < args.threshold else label
        kw = (triage(ticket)["runbook"] or {}).get("id")
        model_preds.append((expected, pred))
        keyword_preds.append((expected, kw))
        details.append({"ticket": ticket, "expected": expected, "model": pred,
                        "model_label": label, "confidence": round(conf, 3), "keyword": kw})

    sweep = {}
    for t in (0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
        pairs = []
        for d in details:
            p = None if d["model_label"] == "ABSTAIN" or d["confidence"] < t else d["model_label"]
            pairs.append((d["expected"], p))
        sweep[str(t)] = score(pairs)

    results = {
        "cases": len(cases),
        "threshold": args.threshold,
        "fine_tuned_distilbert": score(model_preds),
        "keyword_router": score(keyword_preds),
        "latency_ms_per_ticket_cpu": {"median": round(statistics.median(latencies), 1),
                                      "p95": round(sorted(latencies)[int(0.95 * len(latencies)) - 1], 1)},
        "threshold_sweep": sweep,
        "details": details,
    }
    for r in (results["fine_tuned_distilbert"], results["keyword_router"]):
        r.pop("wrong_abstain_cases_routed")
    for r in sweep.values():
        r.pop("wrong_abstain_cases_routed")
    Path(args.out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in results.items() if k != "details"}, indent=2))
    print("\nMisses / disagreements:")
    for d in details:
        if d["model"] != d["expected"]:
            print(f"  expected={d['expected']} model={d['model_label']}@{d['confidence']}  {d['ticket']}")


if __name__ == "__main__":
    main()
