"""Fine-tune DistilBERT to route support tickets to a runbook (or ABSTAIN).

Runs on CPU in a few minutes, or faster on a free Colab T4:
    python finetune/make_dataset.py
    python finetune/train.py
"""
import argparse
import json
import random
from pathlib import Path

import numpy as np
import torch
from datasets import Dataset
from transformers import (AutoModelForSequenceClassification, AutoTokenizer,
                          DataCollatorWithPadding, Trainer, TrainingArguments)

ROOT = Path(__file__).resolve().parent
LABELS = ["RB-101", "RB-102", "RB-103", "RB-104", "RB-105", "RB-106", "ABSTAIN"]
LABEL2ID = {label: i for i, label in enumerate(LABELS)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="distilbert-base-uncased")
    ap.add_argument("--data", default=str(ROOT / "data" / "train.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "model"))
    ap.add_argument("--epochs", type=float, default=4)
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)

    rows = [json.loads(line) for line in Path(args.data).read_text(encoding="utf-8").splitlines()]
    ds = Dataset.from_list([{"text": r["text"], "label": LABEL2ID[r["label"]]} for r in rows])
    split = ds.train_test_split(test_size=0.1, seed=args.seed, stratify_by_column=None)

    tok = AutoTokenizer.from_pretrained(args.model)
    enc = split.map(lambda b: tok(b["text"], truncation=True, max_length=64), batched=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        args.model, num_labels=len(LABELS),
        id2label=dict(enumerate(LABELS)), label2id=LABEL2ID)

    def metrics(pred):
        return {"accuracy": float((pred.predictions.argmax(-1) == pred.label_ids).mean())}

    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=str(ROOT / "runs"), num_train_epochs=args.epochs,
            learning_rate=args.lr, per_device_train_batch_size=args.batch,
            per_device_eval_batch_size=64, eval_strategy="epoch", save_strategy="no",
            logging_steps=10, seed=args.seed, report_to=[]),
        train_dataset=enc["train"], eval_dataset=enc["test"],
        data_collator=DataCollatorWithPadding(tok), compute_metrics=metrics)
    trainer.train()
    print("Validation (synthetic, held out):", trainer.evaluate())
    trainer.save_model(args.out)
    tok.save_pretrained(args.out)
    print(f"Saved model to {args.out}")


if __name__ == "__main__":
    main()
