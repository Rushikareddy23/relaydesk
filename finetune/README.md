# Fine-tuned ticket router (PyTorch + Hugging Face)

This folder adds a learned router to RelayDesk. It fine-tunes **DistilBERT** (`distilbert-base-uncased`) with **PyTorch** and Hugging Face **Transformers** to send a support ticket to one of the six runbooks, or to **ABSTAIN** when the ticket is vague, off-topic or matches two runbooks. It is then compared with RelayDesk's keyword router on the same 24 evaluation cases (`../eval_cases.json`). Those cases are never used for training.

## Results (CPU, 24 cases, confidence threshold 0.6 set before testing)

| Router | Correct | False routes | Missed routes | Latency / ticket |
|---|---|---|---|---|
| Keyword router (`triage.py`) | 21/24 | 0 | 3 | under 1 ms |
| Fine-tuned DistilBERT | 21/24 | 1 | 2 | 25 ms median, 30 ms p95 (2-core CPU) |

Training took about 2 minutes on 2 CPU cores: 560 examples, 4 epochs. Accuracy on a held-out synthetic split was 98%.

**What the comparison shows:** the two routers are equally accurate but make different mistakes.
- The model routes tickets that don't use the runbook keywords, for example "the CRM disconnected when the account owner left the company". The keyword router abstains on that one.
- The model also routed one ticket that mixed two problems (a webhook duplicate plus oauth errors), which it should have sent to human review. Avoiding exactly that kind of mistake is the keyword router's strength.

A threshold sweep (in `results.json`) showed that 0.7 would give 22/24 with 0 false routes. That threshold was picked after looking at the test results, so 0.6 stays as the headline number.

## Honest caveats

- **The training data is synthetic.** `make_dataset.py` builds tickets from templates. It fails the build if any training ticket is a near copy of an eval case.
- **The 24 cases are not fully blind any more.** The first run scored 17/24 with 1 false route. The model had learned that short tickets mean ABSTAIN, because all the ABSTAIN examples were short. Version 2 adds short in-class tickets and varies how the mixed tickets are joined. Because that fix came from seeing the first run's errors, the next step is a fresh held-out set.
- **24 cases is a small test.** One case is about 4 points of accuracy.

## Run it

```bash
pip install torch transformers datasets accelerate scikit-learn
python finetune/make_dataset.py     # writes finetune/data/train.jsonl
python finetune/train.py            # fine-tunes, saves finetune/model/
python finetune/evaluate_model.py   # prints the comparison, writes finetune/results.json
```

On Colab, switch the runtime to a T4 GPU first and the Trainer will use it automatically.

## Next steps

1. Write 30 to 50 new tickets in your own words as a truly blind test set.
2. Try a hybrid router: auto-route only when the model and the keyword router agree, and send everything else to human review.
3. Push the model to the Hugging Face Hub and add a "Model" mode to the RelayDesk app.
