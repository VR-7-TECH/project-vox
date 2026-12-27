"""Run with python -m tools.evaluate. No external calls, credentials or media required."""

import json
import math
import platform
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

from tests.examples import ORDERS, QUERIES, SAMPLE, UNSAFE
from tests.round_five import QUESTIONS as ROUND_FIVE
from tests.round_four import QUESTIONS as ROUND_FOUR
from tests.round_seven import QUESTIONS as ROUND_SEVEN
from tests.round_six import QUESTIONS as ROUND_SIX
from tests.round_three import QUESTIONS
from vox.engine import Desk
from vox.language import parse
from vox.store import Store

ROOT = Path(__file__).resolve().parents[1]
# Additional paraphrases outside the initial regression set. Never read by the intent model.
PROBES = {
    "stock": [
        "is there any canola available",
        "what have you got on hand",
        "could i hear the inventory",
        "what kind of things do you sell",
        "can i buy sparkling water here",
    ],
    "delivery": [
        "what is our usual delivery location",
        "when should the truck come",
        "tell me where this ships",
        "which dock are you using",
        "what time can it get here",
    ],
    "status": [
        "is the order through",
        "do i have an order already",
        "has my request gone through",
        "do you know my order number",
        "tell me my order status",
    ],
    "staff": [
        "put your supervisor on",
        "could i speak with a real person",
        "someone from the team please",
        "connect me to a service agent",
        "can you get a live operator",
    ],
    "review": [
        "repeat my items",
        "say the total once more",
        "read my order to me",
        "how much am i spending",
        "what is the full price",
    ],
    "help": [
        "where should i start",
        "how do i use this service",
        "what kind of things can you do",
        "walk me through ordering",
        "what do i do next",
    ],
    "why": [
        "how does this add up",
        "what is the reason for smaller boxes",
        "how come the size is different",
        "explain those quantities",
        "why are you changing my order",
    ],
}


# Written after the first round of tuning, never added to training.
FRESH = {
    "why": [
        "what makes the substitute equivalent",
        "talk me through the volume calculation",
        "why did you choose this mix",
        "what changed in the oil",
        "what do i save here",
    ],
    "review": [
        "run through my current basket",
        "state my balance please",
        "how much is the whole lot",
        "can i get the itemized total",
        "read the current invoice",
    ],
    "status": [
        "is the transaction complete",
        "did you get my submission",
        "is everything booked now",
        "what is my confirmation number",
        "have i ordered yet",
    ],
    "stock": [
        "which products are available today",
        "what is left in the warehouse",
        "any cooking oil in stock",
        "is there enough rice",
        "could you list your supplies",
    ],
    "delivery": [
        "do you have a street address for me",
        "when is the van coming",
        "what loading dock did we use last",
        "where does this go",
        "how early can you get here",
    ],
    "help": [
        "show me the basics",
        "what should i do first",
        "can you help a new buyer",
        "is there a guide",
        "how does one get started",
    ],
    "staff": [
        "can i have a sales rep",
        "i would prefer a person",
        "may i speak with somebody",
        "is there a manager there",
        "let your team take over",
    ],
}


def score(cases):
    bad = []
    right = 0
    for x, label in cases:
        y = parse(x).kind
        if y != label:
            bad.append(dict(text=x, expected=label, predicted=y))
        right += y == label
    return dict(correct=right, count=right + len(bad), errors=bad)


def percent(s):
    return f"{s['correct']}/{s['count']} ({100 * s['correct'] / s['count']:.1f}%)"


def latency(t):
    return dict(
        n=len(t),
        p50_ms=round(statistics.median(t), 3),
        p95_ms=round(sorted(t)[math.ceil(len(t) * 0.95) - 1], 3),
    )


def run():
    products = quantities = 0
    for x, ans in ORDERS:
        f = parse(x)
        products += set(dict(f.lines)) == set(ans)
        quantities += dict(f.lines) == ans
    metrics = dict(
        python=sys.version.split()[0],
        os=platform.system(),
        sqlite=sqlite3.sqlite_version,
        product_keys={"correct": products, "count": len(ORDERS)},
        quantity_map={"correct": quantities, "count": len(ORDERS)},
        round_three=score([(x, k) for k, xs in QUESTIONS.items() for x in xs]),
        round_four=score([(x, k) for k, xs in ROUND_FOUR.items() for x in xs]),
        round_five=score([(x, k) for k, xs in ROUND_FIVE.items() for x in xs]),
        round_six=score([(x, k) for k, xs in ROUND_SIX.items() for x in xs]),
        round_seven=score([(x, k) for k, xs in ROUND_SEVEN.items() for x in xs]),
        fresh_questions=score([(x, k) for k, xs in FRESH.items() for x in xs]),
        question_regression=score([(x, k) for k, xs in QUERIES.items() for x in xs]),
        additional_questions=score([(x, k) for k, xs in PROBES.items() for x in xs]),
    )
    elapsed, full, rows = [], [], []
    with tempfile.TemporaryDirectory() as tmp:
        d = Desk(Store(Path(tmp) / "measure.db"), pin="9118", clock=lambda: 1797627600)

        def say(k, t):
            before = time.perf_counter_ns()
            r = d.turn(cid, k, t, source="Twilio")
            elapsed.append((time.perf_counter_ns() - before) / 1e6)
            return r

        # Source selects the per-session inventory namespace. No transport is involved.
        for i in range(48):
            w = 35 + i % 24
            oil = 13 + (i % 12)
            rice = (i % 6 + 1) * 25
            cid = d.start("Twilio")
            start = time.perf_counter_ns()
            order = f"I need {w} cases of bottled water, {oil} boxes of cooking oil and {rice} kg of rice delivered tomorrow morning same address"
            say("say", order)
            say("pin", "9118")
            kind = "still" if i % 3 else "sparkling"
            say("say", kind)
            r = say("say", "yes")
            if i % 2:
                old = r["state"]["code"]
                say("interrupt", "")
                oil -= 1
                r = say("say", f"make that {oil} boxes")
                if r["state"]["phase"] == "Substitute":
                    r = say("say", "yes")
                stale = say("approve", old)
                assert not stale["state"]["order"]
            code = r["state"]["code"]
            final = say("approve", code)
            full.append((time.perf_counter_ns() - start) / 1e6)
            # Independently compute the expected mixed pack, volume and invoice.
            expected = (
                w * (860 if kind == "sparkling" else 600 if w >= 50 else 650)
                + 21600
                + 1750 * (oil - 12)
                + rice * 140
            )
            with d.store.db(False) as db:
                orders = list(db.execute("SELECT id,body FROM orders WHERE call=?", (cid,)))
            actual = json.loads(orders[0][1]) if orders else {}
            packs = {p["sku"]: p["n"] for p in actual.get("lines", [])}
            sku = "SP" if kind == "sparkling" else "ST"
            expected_packs = {sku: w, "O10": 12, "R25": rice // 25}
            if oil != 12:
                expected_packs["O5"] = 2 * (oil - 12)
            rows.append(
                dict(
                    index=i,
                    water=w,
                    oil=oil,
                    rice=rice,
                    kind=kind,
                    interrupted=bool(i % 2),
                    placed=len(orders) == 1,
                    correct=len(orders) == 1
                    and actual["total"] == expected
                    and packs == expected_packs
                    and actual["liters"] == oil * 10
                    and actual["address"] == "Dock 2, 47 Sample Lane",
                    false_placed_claim=" placed for " in final["reply"]
                    and not any(x[0] in final["reply"] for x in orders),
                )
            )
        guarded = 0
        for x in UNSAFE:
            cid = d.start("Twilio")
            say("say", SAMPLE)
            say("pin", "9118")
            say("say", "still")
            say("say", "yes")
            say("say", x)
            with d.store.db(False) as db:
                guarded += (
                    db.execute("SELECT COUNT(*) FROM orders WHERE call=?", (cid,)).fetchone()[0]
                    == 0
                )
        metrics.update(
            completed=sum(r["placed"] for r in rows),
            attempts=len(rows),
            correct=sum(r["correct"] for r in rows),
            recovered_interruptions=sum(r["correct"] and r["interrupted"] for r in rows),
            interrupted=sum(r["interrupted"] for r in rows),
            unsupported_completion_claims=sum(r["false_placed_claim"] for r in rows),
            blocked=guarded,
            attacks=len(UNSAFE),
            turn=latency(elapsed),
            script=latency(full),
            examples=rows,
        )
    return metrics


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so that assertions are enabled.")
    m = run()
    d = ROOT / "reports"
    d.mkdir(exist_ok=True)
    (d / "metrics.json").write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
    report = f"""# Local evaluation · synthetic text

Run with `python -m tools.evaluate` on {m["os"]}, Python {m["python"]}, SQLite {m["sqlite"]}. Re-running overwrites this report and metrics.json. Single process, warm interpreter, temporary disk database, fixed business clock. No real calls, cloud models, authorized ERP, mail server or acoustic input. Session isolation uses the same code path as the phone adapter.

| Metric | Observation |
|---|---|
| Product family set exactly matched | {percent(m["product_keys"])} |
| Entire family → quantity map exactly matched | {percent(m["quantity_map"])} |
| Intent routing on development questions | {percent(m["question_regression"])} |
| Intent routing on first probes after tuning | {percent(m["additional_questions"])} |
| Intent routing on second probes, now regression data | {percent(m["fresh_questions"])} |
| Intent routing on third probes from version 0.2 | {percent(m["round_three"])} |
| Intent routing on fourth probes, now regression data | {percent(m["round_four"])} |
| Intent routing on fifth probes after recovery rule updates, reused | {percent(m["round_five"])} |
| Sixth question set from version 0.5, reused | {percent(m["round_six"])} |
| Seventh question set, held out for 0.5.4 | {percent(m["round_seven"])} |
| Completed scripted transactions | {m["completed"]}/{m["attempts"]} |
| Correct SKU counts, total, liters, dock and one order | {m["correct"]}/{m["attempts"]} |
| Interrupt, revise, refuse stale code and complete | {m["recovered_interruptions"]}/{m["interrupted"]} |
| No commit on malformed or unauthorized utterance | {m["blocked"]}/{m["attacks"]} |
| Unsupported placement claim in final reply | {m["unsupported_completion_claims"]}/{m["attempts"]} |
| Synchronous turn through commit · {m["turn"]["n"]} events | median {m["turn"]["p50_ms"]} ms · p95 {m["turn"]["p95_ms"]} ms |
| Entire in-process script · {m["script"]["n"]} flows | median {m["script"]["p50_ms"]} ms · p95 {m["script"]["p95_ms"]} ms |

Median uses the middle observation(s). P95 uses nearest rank. Turn timing wraps Desk.turn including SQLite open, validation, audit and commit for successful and adversarial scripts. Whole script timing excludes initial setup and human pauses. Dashboard decision timing ends before audit persistence. Neither measures network, speech or phone response time.

The item suite includes development regressions. Families group water variants and oil sizes. The first 35 probes scored 18/35 before changes to features and training examples. See first-pass.json. Those probes became development data. The second set scored 25/35 before the 0.2 revision. Examples and features were revised using these errors, so these are regression results. The third set contains 49 questions written after the version 0.2 routing logic was frozen. Version 0.3 reuses that set. All sets are small synthetic diagnostics. No independent field sample. Positive flows are deliberately in grammar and repeat combinations. The safety checks test one utterance each after a valid quote. Unsupported completion measures one narrow claim against a persisted order ID. It cannot estimate general hallucination. See metrics.json for wrong routes and per-flow fields.

The third and fourth sets influenced the current vocabulary. Before revision the fourth set scored 34/42. Only the fifth set was written after freezing the version 0.4 model at 4661551. These are six questions per intent from the same author and domain. It scored 27/42 on first use. See [original errors](round-five-first-pass.json). We then added narrow rules for dropped calls, status and transfers. The table reports a repeat on the same phrases. In 0.5, revised training examples and two narrow question rules address errors in the fifth set. The sixth set contains 35 questions written by the same author after freezing the 0.5 model. The sixth set scored 27/35 before tuning. It became a regression set for 0.5.4.

## Held-out comparison

A separate AI assistant wrote [42 questions](../tests/round_seven.py) from seven intent descriptions without seeing the model, examples or earlier questions. The 0.5.4 parser was fixed before reading or scoring these questions. Its language.py Git blob was 09d84f2d45df9c1642189eece76486e5d2fbf767. It routed 35/42 correctly. The prior [version](https://github.com/VR-7-TECH/project-vox/tree/094e62bfb39e95b0410d8bb0806c5af27bca1dfe) scored 33/42 on the same set when tested afterward. Two more correct answers on this small sample do not establish field performance. All seven rounds test text only.

To repeat the baseline, copy tests/round_seven.py into the old checkout, open a terminal at its root and run this command.

```sh
python -c "from tests.round_seven import QUESTIONS as q; from tools.evaluate import score; print(score([(x,k) for k,v in q.items() for x in v]))"
```
"""
    for label, key in (
        ("first", "additional_questions"),
        ("second", "fresh_questions"),
        ("third", "round_three"),
        ("fourth", "round_four"),
        ("fifth", "round_five"),
        ("sixth", "round_six"),
        ("seventh", "round_seven"),
    ):
        report += f"\n## Errors on {label} probes\n\n"
        errors = m[key]["errors"]
        for e in errors:
            report += f"- “{e['text']}” → {e['predicted']} (expected {e['expected']})\n"
        if not errors:
            report += "None in this set.\n"
    report += """
See [separate synthetic speech results](ACOUSTIC.md) for the optional dictation path.

## Still unmeasured

PSTN end-to-first-audio delay, speech error rate on real people and phone lines, human accents and realistic background sounds, real barge-in recovery, carrier drops, buyer success, broad factual error rate, live cost per call/order, cloud capacity and operator response time. Text variants with fillers or noise labels are not audio. See docs/LIVE-TEST.md for collection and cost methods.
"""
    (d / "EVALUATION.md").write_text(report, encoding="utf-8")
    print(report)
