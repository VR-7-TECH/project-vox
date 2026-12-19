"use strict";
const el = (id) => document.getElementById(id);
const usd = (cents) => (cents / 100).toLocaleString("en-US", {style: "currency", currency: "USD"});
const samples = el("sampleTable");
const table = samples ? JSON.parse(samples.textContent) : null;
let request = 0, timer;
if (table) el("mode").textContent = "Offline calculator · 520 precomputed combinations from the Vox pricing engine";
async function render(id, oil, stock) {
  try {
    let p;
    if (table) p = table[(oil - 1) * 13 + stock];
    else {
      const r = await fetch("/demo/quote?oil=" + oil + "&large=" + stock, {credentials:"omit", signal:AbortSignal.timeout(5000)});
      if (!r.ok) throw Error();
      p = await r.json();
    }
    if (request !== id) return;
    if (p.liters !== 10 * oil || 10*p.big + 5*p.small !== p.liters || p.total !== p.water + p.rice + p.oil) throw Error();
    el("liters").textContent = p.liters + " L";
    el("status").textContent = p.small ? "Needs buyer approval" : "Standard packs";
    el("mix").replaceChildren(...Array.from({length:oil}, (_,i) => {
      const s = document.createElement("span");
      if (i >= p.big) s.className = "half";
      return s;
    }));
    el("big").textContent = p.big;
    el("small").textContent = p.small;
    el("explain").textContent = p.small
      ? "Each missing 10 L box is replaced by two 5 L boxes of the same oil. The buyer keeps all " + p.liters + " liters."
      : "All " + p.liters + " liters fit in the requested 10 L boxes. No substitution is needed.";
    el("packCount").textContent = (p.big + p.small) + (p.big + p.small === 1 ? " box" : " boxes");
    el("oilSum").textContent = usd(p.oil);
    for (const k of ["water","rice","total"]) el(k).textContent = usd(p[k]);
    el("difference").textContent = p.saving ? usd(p.saving) + " below the standard price for the same volume." : "Standard price for the requested volume.";
    el("loading").hidden = true;
    el("result").hidden = false;
  } catch {
    if (request === id) el("loading").textContent = "Price unavailable. Wait a minute and click Reset.";
  }
}
function update() {
  const oil=+el("oil").value, stock=+el("large").value;
  el("oQty").textContent = oil;
  el("sQty").textContent = stock;
  el("original").setAttribute("aria-pressed", String(oil===20));
  el("revised").setAttribute("aria-pressed", String(oil===18));
  el("result").hidden = true;
  el("loading").textContent = "Calculating…";
  el("loading").hidden = false;
  clearTimeout(timer);
  const id=++request;
  if (table) render(id,oil,stock);
  else timer=setTimeout(()=>render(id,oil,stock),95);
}
el("oil").oninput = el("large").oninput = update;
el("reset").onclick = () => { el("large").value=12; el("oil").value=20; update(); };
el("original").onclick = () => { el("oil").value=20; update(); };
el("revised").onclick = () => { el("oil").value=18; update(); };
update();
