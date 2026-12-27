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
| Intent routing on fifth probes after recovery rule updates, reused | 42/42 (100.0%) |
| Sixth question set from version 0.5, reused | 33/35 (94.3%) |
| Seventh question set, held out for 0.5.4 | 35/42 (83.3%) |
| Completed scripted transactions | 48/48 |
| Correct SKU counts, total, liters, dock and one order | 48/48 |
| Interrupt, revise, refuse stale code and complete | 24/24 |
| No commit on malformed or unauthorized utterance | 48/48 |
| Unsupported placement claim in final reply | 0/48 |
| Synchronous turn through commit · 576 events | median 0.411 ms · p95 1.292 ms |
| Entire in-process script · 48 flows | median 4.063 ms · p95 5.141 ms |

Median uses the middle observation(s). P95 uses nearest rank. Turn timing wraps Desk.turn including SQLite open, validation, audit and commit for successful and adversarial scripts. Whole script timing excludes initial setup and human pauses. Dashboard decision timing ends before audit persistence. Neither measures network, speech or phone response time.

The item suite includes development regressions. Families group water variants and oil sizes. The first 35 probes scored 18/35 before changes to features and training examples. See first-pass.json. Those probes became development data. The second set scored 25/35 before the 0.2 revision. Examples and features were revised using these errors, so these are regression results. The third set contains 49 questions written after the version 0.2 routing logic was frozen. Version 0.3 reuses that set. All sets are small synthetic diagnostics. No independent field sample. Positive flows are deliberately in grammar and repeat combinations. The safety checks test one utterance each after a valid quote. Unsupported completion measures one narrow claim against a persisted order ID. It cannot estimate general hallucination. See metrics.json for wrong routes and per-flow fields.

The third and fourth sets influenced the current vocabulary. Before revision the fourth set scored 34/42. Only the fifth set was written after freezing the version 0.4 model at 4661551. These are six questions per intent from the same author and domain. It scored 27/42 on first use. See [original errors](round-five-first-pass.json). We then added narrow rules for dropped calls, status and transfers. The table reports a repeat on the same phrases. In 0.5, revised training examples and two narrow question rules address errors in the fifth set. The sixth set contains 35 questions written by the same author after freezing the 0.5 model. The sixth set scored 27/35 before tuning. It became a regression set for 0.5.4.

## Held-out comparison

A separate AI assistant wrote [42 questions](../tests/round_seven.py) from seven intent descriptions without seeing the model, examples or earlier questions. The 0.5.4 parser was fixed before reading or scoring these questions. Its language.py Git blob was 09d84f2d45df9c1642189eece76486e5d2fbf767. It routed 35/42 correctly. The prior [version](https://github.com/VR-7-TECH/project-vox/tree/094e62bfb39e95b0410d8bb0806c5af27bca1dfe) scored 33/42 on the same set when tested afterward. Two more correct answers on this small sample do not establish field performance. All seven rounds test text only.

To repeat the baseline, copy tests/round_seven.py into the old checkout, open a terminal at its root and run this command.

```sh
python -c "from tests.round_seven import QUESTIONS as q; from tools.evaluate import score; print(score([(x,k) for k,v in q.items() for x in v]))"
```

## Errors on first probes

None in this set.

## Errors on second probes

None in this set.

## Errors on third probes

None in this set.

## Errors on fourth probes

None in this set.

## Errors on fifth probes

None in this set.

## Errors on sixth probes

- “can i double check the shipping address” → unknown (expected delivery)
- “which of your items can ship right away” → unknown (expected stock)

## Errors on seventh probes

- “What's the thinking behind swapping out the 10 litre boxes of oil?” → clarify (expected why)
- “Do those smaller containers of oil really add up to ten liters?” → clarify (expected why)
- “Run through my order again, please.” → unknown (expected review)
- “I'm more comfortable talking this over with a member of staff. Can you connect me?” → unknown (expected staff)
- “We've got a couple of receiving sites. Which one is this load headed to?” → clarify (expected delivery)
- “Do I need to type things a certain way for you to understand me?” → unknown (expected help)
- “Did the system actually register my order or is it still a draft?” → blocked (expected status)

See [separate synthetic speech results](ACOUSTIC.md) for the optional dictation path.

## Still unmeasured

PSTN end-to-first-audio delay, speech error rate on real people and phone lines, human accents and realistic background sounds, real barge-in recovery, carrier drops, buyer success, broad factual error rate, live cost per call/order, cloud capacity and operator response time. Text variants with fillers or noise labels are not audio. See docs/LIVE-TEST.md for collection and cost methods.
