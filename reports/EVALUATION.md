# Local evaluation · synthetic text

Run with `python -m tools.evaluate` on Linux, Python 3.12.16, SQLite 3.55.0. Re-running overwrites this report and metrics.json. Single process, warm interpreter, temporary disk database, fixed business clock. No real calls, cloud models, authorized ERP, mail server or acoustic input. Session isolation uses the same code path as the phone adapter.

| Metric | Observation |
|---|---|
| Product family set exactly matched | 56/56 (100.0%) |
| Entire family → quantity map exactly matched | 56/56 (100.0%) |
| Intent routing on development questions | 34/34 (100.0%) |
| Intent routing on first probes after tuning | 35/35 (100.0%) |
| Intent routing on second probes, now regression data | 35/35 (100.0%) |
| Intent routing on third probes from version 0.2 | 49/49 (100.0%) |
| Intent routing on fourth probes, now regression data | 42/42 (100.0%) |
| Intent routing on fifth probes after recovery rule updates, reused | 41/42 (97.6%) |
| First use of sixth question set after the 0.5 update | 27/35 (77.1%) |
| Completed scripted transactions | 48/48 |
| Correct SKU counts, total, liters, dock and one order | 48/48 |
| Interrupt, revise, refuse stale code and complete | 24/24 |
| No commit on malformed or unauthorized utterance | 48/48 |
| Unsupported placement claim in final reply | 0/48 |
| Synchronous turn through commit · 576 events | median 0.415 ms · p95 1.218 ms |
| Entire in-process script · 48 flows | median 4.031 ms · p95 5.187 ms |

Median uses the middle observation(s). P95 uses nearest rank. Turn timing wraps Desk.turn including SQLite open, validation, audit and commit for successful and adversarial scripts. Whole script timing excludes initial setup and human pauses. Dashboard decision timing ends before audit persistence. Neither measures network, speech or phone response time.

The item suite includes development regressions. Families group water variants and oil sizes. The first 35 probes scored 18/35 before changes to features and training examples. See first-pass.json. Those probes became development data. The second set scored 25/35 before the 0.2 revision. Examples and features were revised using these errors, so these are regression results. The third set contains 49 questions written after the version 0.2 routing logic was frozen. Version 0.3 reuses that set. All sets are small author-written diagnostics. No independent field sample. Positive flows are deliberately in grammar and repeat combinations. The safety checks test one utterance each after a valid quote. Unsupported completion measures one narrow claim against a persisted order ID. It cannot estimate general hallucination. See metrics.json for wrong routes and per-flow fields.

The third and fourth sets influenced the current vocabulary. Before revision the fourth set scored 34/42. Only the fifth set was written after freezing the version 0.4 model at 4661551. These are six questions per intent from the same author and domain. It scored 27/42 on first use. See [original errors](round-five-first-pass.json). We then added narrow rules for dropped calls, status and transfers. The table reports a repeat on the same phrases. In 0.5, revised training examples and two narrow question rules address errors in the fifth set. The sixth set contains 35 new questions written by the same author after freezing the 0.5 model. All six rounds test text routing only.

## Errors on first probes

None in this set.

## Errors on second probes

None in this set.

## Errors on third probes

None in this set.

## Errors on fourth probes

None in this set.

## Errors on fifth probes

- “what can i say at this point” → stock (expected help)

## Errors on sixth probes

- “can you give me the bottom line” → unknown (expected review)
- “what makes this cheaper than before” → unknown (expected why)
- “do i still get the same amount of oil” → review (expected why)
- “can i double check the shipping address” → unknown (expected delivery)
- “which of your items can ship right away” → unknown (expected stock)
- “are you running low on rice” → unknown (expected stock)
- “could you take me through the process” → review (expected help)
- “what are my choices at this stage” → unknown (expected help)

See [separate synthetic speech results](ACOUSTIC.md) for the optional dictation path.

## Still unmeasured

PSTN end-to-first-audio delay, speech error rate on real people and phone lines, human accents and realistic background sounds, real barge-in recovery, carrier drops, buyer success, broad factual error rate, live cost per call/order, cloud capacity and operator response time. Text variants with fillers or noise labels are not audio. See docs/LIVE-TEST.md for collection and cost methods.
