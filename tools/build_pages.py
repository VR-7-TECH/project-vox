"""Build two GitHub Pages entry points from a strict list of source files.

This target reuses the desk's rendering functions without copying its server
transport, operator login, microphone or any credentials. The real server
never serves the worker or selects this build based on browser input.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    p = ROOT / name
    if p.is_symlink() or not p.resolve().is_relative_to(ROOT):
        raise ValueError(name)
    return p.read_text(encoding="utf-8")


def between(s, start, end, replacement=""):
    if s.count(start) != 1 or s.count(end) != 1 or s.index(start) >= s.index(end):
        raise ValueError(f"Review updated dashboard boundaries around {start}")
    return s[: s.index(start)] + replacement + s[s.index(end) :]


def client():
    js = read("vox/static/app.js")
    js = between(js, "let key =", 'let page = "desk"')
    js = between(js, "const dictation = setupDictation(", "function notice(t)")
    js = between(js, "function locked(v)", "function localVoice()", "const api = rehearsal.send;\n")
    js = between(
        js,
        '  set(\n    "context",',
        '  let thread = "";',
        '  $("context").textContent = nextStep(s);\n',
    )
    js = js.replace(
        '  if (set("thread", thread))',
        '  thread += buyerBrief(s, data.events.length);\n  if (set("thread", thread))',
    )
    js = between(
        js,
        '  $("sub").textContent =',
        '  $("start").hidden =',
        """
  $("sub").textContent = "Typed rehearsal · Fictional data only · Reload clears this tab · No calls";
""",
    )
    js = between(
        js,
        "function offline(e)",
        "async function run(fn)",
        """
async function refresh() {
  const n = ++version;
  const result = await api("data?call=" + encodeURIComponent(selected));
  if (n !== version) return;
  data = result;
  selected = result.chosen;
  $("workspace").hidden = false;
  $("lock").hidden = false;
  $("link").className = "ok";
  $("link").textContent = "In this tab";
  render();
}
""",
    )
    js = between(js, '$("lock").onclick =', '$("start").onclick =')
    js = between(
        js,
        "locked(!key);",
        "function exampleQuantity",
        """
rehearsal.boot();
setInterval(async () => {
  if (!loading && data && !busy && !document.hidden && !$("workspace").hidden) {
    loading = true;
    try { await refresh(); } catch { notice("Reload to start a fresh test."); }
    finally { loading = false; }
  }
}, 4500);

""",
    )
    js = "\n".join(line for line in js.splitlines() if "dictation." not in line)
    if any(
        term in js
        for term in (
            "fetch(",
            "sessionStorage",
            "Authorization",
            "/api/",
            "secret",
            "setupDictation",
        )
    ):
        raise ValueError("Unexpected server dependency in the browser build")
    return js + "\n"


def page():
    html = read("vox/static/index.html").replace("/ui/", "./")
    html = between(
        html, '      <article id="auth"', '      <p id="notice"', read("browser/welcome.html")
    )
    html = between(html, '                <button type="button" id="mic"', "                <input")
    html = html.replace(
        '    <script src="./quantity-review.js" defer></script>',
        '    <link rel="stylesheet" href="./desk.css" />',
    )
    html = html.replace("./dictate.js", "./bridge.js")
    html = html.replace('<button id="lock">Lock', '<button id="lock" hidden>Reset tab')
    html = html.replace("Wholesale operations", "Browser rehearsal")
    html = html.replace(
        "Vox · Synthetic distributor data only",
        '<a href="../">Pack calculator</a> · Synthetic test build',
    )
    html = html.replace(
        "<title>",
        """<meta name="referrer" content="no-referrer">
    <meta http-equiv="Content-Security-Policy" content="default-src 'self'; form-action 'none'; worker-src 'self' https://cdn.jsdelivr.net/pyodide/v314.0.8/full/; object-src 'none'; base-uri 'none'; connect-src 'self' https://cdn.jsdelivr.net/pyodide/v314.0.8/full/; script-src 'self' 'wasm-unsafe-eval' https://cdn.jsdelivr.net/pyodide/v314.0.8/full/">
    <title>""",
    )
    return html


def build():
    sources = {
        name: read("vox/" + name + ".py")
        for name in ("__init__", "language", "engine", "store", "catalog")
    }
    sources["runner"] = read("browser/runner.py")
    calc = read("Vox-Pack-Check.html").replace(
        "<footer><b", '<footer><p><a href="desk/"><b>Try the full typed order desk →</b></a></p><b'
    )
    result = {
        "LICENSE": read("LICENSE"),
        "index.html": calc,
        "desk/index.html": page(),
        "desk/app.js": client(),
        "desk/engine.json": json.dumps(sources, ensure_ascii=False),
    }
    for name in ("bridge.js", "worker.mjs", "desk.css"):
        result["desk/" + name] = read("browser/" + name)
    for name in ("app.css", "quantity-review.css"):
        result["desk/" + name] = read("vox/static/" + name)
    return result


def write(folder):
    files = build()
    folder.mkdir(parents=True, exist_ok=False)
    for path, data in files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write(Path(sys.argv[1]))
