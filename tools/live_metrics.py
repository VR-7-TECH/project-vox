"""Aggregate an operator-filled de-identified CSV. No recording or network code."""

import argparse
import csv
import json
import math
import statistics
from decimal import Decimal as D


def ratio(a, b):
    return None if b == 0 else round(float(a / b), 4)


def summarize(rows):
    """One row per connected test call. Leave unmeasured columns empty."""
    out = {"connected_calls": len(rows)}
    for k in (
        "completed",
        "correct",
        "intent_ok",
        "products_ok",
        "quantities_ok",
        "interrupt_recovered",
        "error_recovered",
        "unauthorized_prevented",
    ):
        values = [int(r[k]) for r in rows if r[k] != ""]
        if any(x not in (0, 1) for x in values):
            raise ValueError("Use 0, 1 or empty in indicator columns")
        out[k] = dict(n=len(values), rate=ratio(sum(values), len(values)))
    for top, bottom in (("edit_errors", "reference_words"), ("false_claims", "checked_claims")):
        pairs = [(int(r[top]), int(r[bottom])) for r in rows if r[top] != "" and r[bottom] != ""]
        out[top + "_rate"] = ratio(sum(a for a, b in pairs), sum(b for a, b in pairs))
    ms = sorted(float(x) for r in rows for x in r["latencies_ms"].split() if x)
    if any((not math.isfinite(x)) or x < 0 for x in ms):
        raise ValueError("Use nonnegative milliseconds")
    out["latency"] = {
        "turns": len(ms),
        "median": statistics.median(ms) if ms else None,
        "p95": ms[math.ceil(0.95 * len(ms)) - 1] if ms else None,
    }
    billed = bool(rows) and all(r["cost_usd"] != "" for r in rows)
    cost = sum(D(r["cost_usd"]) for r in rows) if billed else None
    out["cost_per_connected_call"] = ratio(cost, len(rows)) if billed else None
    out["cost_per_completed_order"] = (
        ratio(cost, sum(int(r["completed"]) for r in rows))
        if billed and all(r["completed"] != "" for r in rows)
        else None
    )
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("file")
    args = p.parse_args()
    with open(args.file, encoding="utf-8-sig", newline="") as f:
        print(json.dumps(summarize(list(csv.DictReader(f))), indent=2))
