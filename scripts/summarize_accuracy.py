#!/usr/bin/env python
"""Summarize measured extraction accuracy from data/accuracy_log.jsonl.

Every line in that file is one human judgment ("was this field's extracted value correct?")
recorded via the Results screen's review modal / accuracy validation mode. This script turns
that raw log into the real, evidence-based accuracy numbers per model and per vendor that the
spec asks for (section 4/11) — instead of anyone having to guess at accuracy from vibes.

Usage:
    python scripts/summarize_accuracy.py [path/to/accuracy_log.jsonl]
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

DEFAULT_LOG_PATH = Path(__file__).resolve().parent.parent / "data" / "accuracy_log.jsonl"


def load_entries(path: Path) -> list[dict]:
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def summarize(entries: list[dict]) -> None:
    if not entries:
        print("No accuracy log entries found yet. Use the Results screen's review modal to mark fields correct/incorrect.")
        return

    by_model = defaultdict(lambda: [0, 0])  # model -> [correct, total]
    by_vendor = defaultdict(lambda: [0, 0])
    by_model_field = defaultdict(lambda: [0, 0])  # (model, field) -> [correct, total]

    for e in entries:
        model = e.get("model") or "unknown"
        vendor = e.get("vendor") or "unknown"
        field = e.get("field") or "unknown"
        correct = 1 if e.get("is_correct") else 0

        by_model[model][0] += correct
        by_model[model][1] += 1
        by_vendor[vendor][0] += correct
        by_vendor[vendor][1] += 1
        by_model_field[(model, field)][0] += correct
        by_model_field[(model, field)][1] += 1

    def pct(c: int, t: int) -> str:
        return f"{(100 * c / t):.1f}%" if t else "n/a"

    print(f"Total reviewed field judgments: {len(entries)}\n")

    print("Accuracy by model:")
    for model, (c, t) in sorted(by_model.items()):
        print(f"  {model:<20} {pct(c, t):>7}  ({c}/{t})")

    print("\nAccuracy by vendor:")
    for vendor, (c, t) in sorted(by_vendor.items()):
        print(f"  {vendor:<20} {pct(c, t):>7}  ({c}/{t})")

    print("\nAccuracy by model x field:")
    for (model, field), (c, t) in sorted(by_model_field.items()):
        print(f"  {model:<14} {field:<20} {pct(c, t):>7}  ({c}/{t})")


if __name__ == "__main__":
    log_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_LOG_PATH
    summarize(load_entries(log_path))
