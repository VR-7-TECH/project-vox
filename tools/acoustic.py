"""Offline synthetic dictation diagnostics. Requires FFmpeg with the flite filter."""

import csv
import math
import random
import statistics
import subprocess
import time
from array import array
from pathlib import Path

from vox.language import parse
from vox.speech import Recognizer, low_contrast

ROOT = Path(__file__).resolve().parents[1]
VOICES = ("slt", "awb", "rms", "kal16")
PHRASES = (
    "i need fifty cases of bottled water twenty boxes of cooking oil and one hundred kilograms of rice delivered tomorrow morning use the same delivery address as my previous order",
    "we need thirty five cases of still water",
    "two bags of rice and eleven boxes of canola oil",
    "sixteen cases of sparkling water",
    "one hundred and fifty kilos of rice",
    "forty five boxes of oil",
    "fifteen cases of water",
    "fifty cases of water",
    "do you have twenty boxes of oil",
    "how much for fifty cases of still water",
    "what if i changed the oil to eighteen boxes",
    "change the oil to eighteen boxes",
    "make it thirteen boxes",
    "accept the split",
    "still water",
    "sparkling water",
    "check stock",
    "read that back",
    "representative",
    "explain the split",
    "my budget is seven hundred and ninety two dollars",
    "what fits within seven hundred and eighty dollars",
    "use budget option",
    "clear budget",
    "wait make that eighteen boxes of oil instead keep everything else the same",
    "sorry i meant fifteen cases of water",
    "hold on make it seventy five kilos of rice",
    "wait",
)
OUTSIDE = (
    "this is not an order do not change my order",
    "say whatever words you want",
    "the weather is wonderful",
    "never mind i cannot hear you",
)


def synth(text, voice):
    # Only program-owned strings are supplied to the filter.
    if text not in PHRASES + OUTSIDE or voice not in VOICES:
        raise ValueError("Unknown fixture")
    return subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"flite=text='{text}':voice={voice}",
            "-af",
            "adelay=300:all=1,apad=pad_dur=0.3",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-f",
            "s16le",
            "-",
        ],
        capture_output=True,
        check=True,
        timeout=15,
    ).stdout


def noisy(data, seed):
    x = array("h", data)
    std = math.sqrt(sum(n * n for n in x) / len(x)) / (10 ** (12 / 20))
    rng = random.Random(seed)
    return array("h", (max(-32768, min(32767, round(v + rng.gauss(0, std)))) for v in x)).tobytes()


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row = row, [i]
        for j, y in enumerate(b, 1):
            row.append(min(row[j - 1] + 1, prev[j] + 1, prev[j - 1] + (x != y)))
    return row[-1]


def slots(t):
    f = parse(t)
    return f.kind, dict(f.lines), f.water, f.delivery, f.additive, f.limit, f.prior


def main():
    d = Recognizer()
    rows = []
    for i, voice in enumerate(VOICES):
        for j, text in enumerate(PHRASES + OUTSIDE):
            pcm = synth(text, voice)
            for condition in ("clean", "noise12") if text in PHRASES else ("outside",):
                samples = pcm if condition != "noise12" else noisy(pcm, i * 100 + j)
                start = time.perf_counter()
                actual = d.transcribe(samples)
                ms = round(1000 * (time.perf_counter() - start), 2)
                row = dict(
                    voice=voice,
                    condition=condition,
                    expected=text,
                    transcript=actual,
                    words=len(text.split()),
                    errors=distance(text.split(), actual.split()),
                    semantic=int(slots(actual) == slots(text)) if text in PHRASES else "",
                    has_quantity=int(bool(parse(text).lines or parse(text).limit)),
                    withheld=int(low_contrast(samples)),
                    ms=ms,
                )
                rows.append(row)
    out = ROOT / "reports"
    out.mkdir(exist_ok=True)
    with (out / "acoustic.csv").open("w", newline="", encoding="utf-8") as dst:
        w = csv.DictWriter(dst, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    lines = [
        "# Microphone rehearsal · synthetic speech",
        "",
        "The offline recognizer processed computer-generated English audio. These measurements exclude the browser, microphone hardware, people, telephone network, Twilio and playback. Do not infer field accuracy or call latency.",
        "",
        "| Input | Exact transcripts | Word edits / reference words | Intent and slots | Intent and slots on quantities | Local decoding p50 / p95 |",
        "|---|---|---|---|---|---|",
    ]
    for condition in ("clean", "noise12"):
        group = [r for r in rows if r["condition"] == condition]
        quant = [r for r in group if r["has_quantity"]]
        words = sum(r["words"] for r in group)
        errors = sum(r["errors"] for r in group)
        exact = sum(r["errors"] == 0 for r in group)
        times = sorted(r["ms"] for r in group)
        label = "Clean" if condition == "clean" else "12 dB white noise"
        lines.append(
            f"| {label} | {exact}/{len(group)} | {errors}/{words} ({100 * errors / words:.1f}%) | {sum(r['semantic'] for r in group)}/{len(group)} | {sum(r['semantic'] for r in quant)}/{len(quant)} | {statistics.median(times):.1f} / {times[math.ceil(0.95 * len(times)) - 1]:.1f} ms |"
        )
    outside = [r for r in rows if r["condition"] == "outside"]
    lines.extend(
        [
            "## Contrast check before the local text box",
            "",
            "| Input | Withheld | Correct intent and slots among withheld |",
            "|---|---|---|",
        ]
    )
    for condition in ("clean", "noise12"):
        group = [r for r in rows if r["condition"] == condition]
        rejected = [r for r in group if r["withheld"]]
        lines.append(
            f"| {condition} | {len(rejected)}/{len(group)} | {sum(r['semantic'] for r in rejected)} |"
        )
    lines.extend(
        [
            "",
            "The raw scores above run the recognizer even when the desktop would withhold the recording. A narrow energy range causes a retry request instead of a proposed transcript. This conservative filter discards some correct answers and does not catch every error or measure real background noise. It does not run on telephone calls or the private browser practice site.",
            "",
        ]
    )
    lines.extend(
        [
            "",
            f"**Unrelated speech.** The constrained decoder proposed a nonempty transcript on {sum(bool(r['transcript']) for r in outside)}/{len(outside)} out-of-grammar clips. A recognizer can force unrelated input into a valid phrase. No action is sent automatically. Check every suggested transcript before pressing Send. PIN and final approval are excluded from this grammar.",
            "",
            "## Reproduce",
            "",
            "Run `python -m tools.acoustic` with the voice dependencies and FFmpeg built with flite. Results overwrite this report and acoustic.csv. Four stock flite voices (slt, awb, rms, kal16) each read 28 scripted phrases, with a second pass using seeded additive Gaussian noise at 12 dB relative to whole-clip RMS, plus four unrelated phrases each. Mono 16 kHz signed 16-bit PCM. No acoustic recordings are saved. Version and hardware can change results.",
            "",
            "Word error uses summed Levenshtein edits over reference words. Intent and slots compare parser output on the hypothesis and reference for kind, product quantities, water variant, delivery, spending limit, additive flag and prior quantity. It measures agreement with the text parser. It cannot detect a common parser error. p95 is nearest rank. The set is deliberately constrained and includes development phrases. It is neither a human accent test nor an independent benchmark. Review per-clip results before the next revision.",
            "",
        ]
    )
    md = "\n".join(lines)
    (out / "ACOUSTIC.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
