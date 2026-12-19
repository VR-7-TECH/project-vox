# Microphone rehearsal · synthetic speech

The offline recognizer processed computer-generated English audio. These measurements exclude the browser, microphone hardware, people, telephone network, Twilio and playback. Do not infer field accuracy or call latency.

| Input | Exact transcripts | Word edits / reference words | Intent and slots | Intent and slots on quantities | Local decoding p50 / p95 |
|---|---|---|---|---|---|
| Clean | 102/112 | 13/700 (1.9%) | 106/112 | 67/72 | 205.4 / 461.1 ms |
| 12 dB white noise | 37/112 | 221/700 (31.6%) | 48/112 | 25/72 | 513.2 / 2408.5 ms |
## Contrast check before the local text box

| Input | Withheld | Correct intent and slots among withheld |
|---|---|---|
| clean | 0/112 | 0 |
| noise12 | 112/112 | 48 |

The raw scores above run the recognizer even when the desktop would withhold the recording. A narrow energy range causes a retry request instead of a proposed transcript. This conservative filter discards some correct answers and does not catch every error or measure real background noise. It does not run on telephone calls or the private browser practice site.


**Unrelated speech.** The constrained decoder proposed a nonempty transcript on 5/16 out-of-grammar clips. A recognizer can force unrelated input into a valid phrase. No action is sent automatically. Check every suggested transcript before pressing Send. PIN and final approval are excluded from this grammar.

## Reproduce

Run `python -m tools.acoustic` with the voice dependencies and FFmpeg built with flite. Results overwrite this report and acoustic.csv. Four stock flite voices (slt, awb, rms, kal16) each read 28 scripted phrases, with a second pass using seeded additive Gaussian noise at 12 dB relative to whole-clip RMS, plus four unrelated phrases each. Mono 16 kHz signed 16-bit PCM. No acoustic recordings are saved. Version and hardware can change results.

Word error uses summed Levenshtein edits over reference words. Intent and slots compare parser output on the hypothesis and reference for kind, product quantities, water variant, delivery, spending limit, additive flag and prior quantity. It measures agreement with the text parser. It cannot detect a common parser error. p95 is nearest rank. The set is deliberately constrained and includes development phrases. It is neither a human accent test nor an independent benchmark. Review per-clip results before the next revision.
