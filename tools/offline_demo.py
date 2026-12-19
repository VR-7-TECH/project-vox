"""Bundle a portable calculator with all allowed outputs computed by the pricing engine."""

import json
from pathlib import Path

from vox.demo import sample

ROOT = Path(__file__).resolve().parents[1]


def build():
    ui = ROOT / "vox" / "static"
    html = (ui / "demo.html").read_text(encoding="utf-8")
    table = [sample(o, s) for o in range(1, 41) for s in range(13)]
    data = json.dumps(table, separators=(",", ":"))
    html = html.replace(
        '<link rel="stylesheet" href="/ui/demo.css">',
        "<style>" + (ui / "demo.css").read_text(encoding="utf-8") + "</style>",
    )
    html = html.replace('  <script src="/ui/demo.js" defer></script>', "")
    script = (ui / "demo.js").read_text(encoding="utf-8")
    return html.replace(
        "</body>",
        '<script type="application/json" id="sampleTable">'
        + data
        + "</script>\n<script>"
        + script
        + "</script></body>",
    )


if __name__ == "__main__":
    dest = ROOT / "Vox-Pack-Check.html"
    dest.write_text(build(), encoding="utf-8")
    print(dest.name)
