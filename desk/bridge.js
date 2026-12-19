"use strict";
function buyerBrief(state, count) {
  if (state?.phase !== "Collect" || count !== 1 || data.calls.length !== 1) return "";
  return '<section id="brief" aria-label="Sample request">' +
    '<b>BUYER BRIEF &nbsp; / &nbsp; HARBOR KITCHEN</b>' +
    '<h2>Can we keep all 200 liters?</h2>' +
    '<p>The kitchen needs tomorrow’s delivery. Only twelve of its usual twenty oil boxes are left.</p>' +
    '<dl><div><dt>Still water</dt><dd>50 cases</dd></div>' +
    '<div><dt>Cooking oil</dt><dd>20 × 10 L</dd></div>' +
    '<div><dt>Rice</dt><dd>100 kg</dd></div></dl>' +
    '<p class="prompt">Choose <strong>Use sample request</strong>, or type your own order below.</p></section>';
}
function nextStep(s) {
  if (!s) return "Fictional buyer · Start a rehearsal";
  if (s.pending_amount) return "Check the quantity before changing the draft.";
  if (s.keypad) return "Enter the new quantity, then check the readback.";
  if (s.preview) return "This is a price check. Your current order has not changed.";
  return ({
    Collect: "Buyer view · Choose a sample or type your own order",
    Verify: "Use the sample PIN button. Never enter your real PIN.",
    Water: "Choose Still for the example, or try sparkling water.",
    Substitute: "Check the liters and the price before accepting the new mix.",
    Approve: "Try a correction, or approve the current order with the two digits.",
    Placed: "Open Orders to inspect your receipt, or request cancellation.",
    "Cancel approval": "Confirm the cancellation separately to put stock back.",
    Cancelled: "Stock restored. Inspect the audit trail or start another order."
  })[s.phase] || "Typed rehearsal · Personal information stays out of the example";
}

// Only loaded by the browser test build. The server has its own authentication and API.
const rehearsal = (() => {
  const pending = new Map();
  let next = 0, worker, timer, failed = false;
  function stop() {
    if (failed) return;
    failed = true;
    clearTimeout(timer);
    worker?.terminate();
    for (const job of pending.values()) job.reject(Error("Rehearsal unavailable."));
    pending.clear();
    $("link").textContent = "Unavailable";
    $("link").className = "";
    $("workspace").hidden = true;
    $("loading").hidden = false;
    $("loadTitle").textContent = "The order desk couldn’t load";
    $("progress").hidden = true;
    $("loadCopy").textContent = "This test needs WebAssembly and a connection to jsDelivr. Reload this tab to try again with fresh inventory, or open the small calculator below.";
    $("retry").hidden = false;
  }
  async function boot() {
    $("retry").onclick = () => location.reload();
    $("lock").onclick = () => {
      if (confirm("Clear all synthetic orders and stock changes in this tab?")) location.reload();
    };
    try {
      worker = new Worker("worker.mjs", {type: "module", credentials: "omit"});
      timer = setTimeout(stop, 60000);
      worker.onerror = stop;
      worker.onmessageerror = stop;
      worker.onmessage = async ({data}) => {
        if (data.failed) return stop();
        if (data.ready) {
          clearTimeout(timer);
          try {
            selected = (await api("start", {})).id;
            await refresh();
            if (!current) return stop();
            $("loading").hidden = true;
          } catch { stop(); }
          return;
        }
        const job = pending.get(data.id);
        if (!job) return;
        pending.delete(data.id);
        clearTimeout(job.timeout);
        if (data.error) job.reject(Error("That action is unavailable."));
        else job.resolve(data.result);
      };
    } catch { stop(); }
  }
  function send(path, body) {
    return new Promise((resolve, reject) => {
      if (failed) return reject(Error("Reload to start again."));
      const id = ++next;
      pending.set(id, {resolve, reject, timeout:setTimeout(stop, 12000)});
      worker.postMessage({id,path,body});
    });
  }
  return {boot,send};
})();
