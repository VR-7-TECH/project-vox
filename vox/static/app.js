"use strict";
const $ = (id) => document.getElementById(id);
const script =
  "I need 50 cases of bottled water, 20 boxes of cooking oil and 100 kilograms of rice delivered tomorrow morning. Use the same delivery address as my previous order.";
const pages = {
  desk: "Call desk",
  orders: "Orders & receipts",
  stock: "Inventory",
  analytics: "Performance",
  audit: "Audit trail",
};
const final = ["Closed", "Locked", "Cancelled", "Expired", "Resolved"];
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const cash = (n) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(
    n / 100,
  );
const stamp = (t) =>
  new Date(t * 1000).toLocaleTimeString("en-US", {
    hour: "numeric",
    minute: "2-digit",
    second: "2-digit",
  });
const tag = (t, cls = "") =>
  '<span class="pill ' + cls + '">' + esc(t) + "</span>";
const status = (p) =>
  tag(
    p,
    ["Placed", "Approve"].includes(p)
      ? "good"
      : [
            "Shortage",
            "Substitute",
            "Review queue",
            "Locked",
            "Cancel approval",
          ].includes(p)
        ? "warn"
        : "",
  );
const button = (k, t, cl = "small") =>
  '<button class="' + cl + '" data-do="' + k + '">' + esc(t) + "</button>";
const table = (heads, rows) =>
  '<div class="table"><table><thead><tr>' +
  heads.map((h) => '<th scope="col">' + h + "</th>").join("") +
  "</tr></thead><tbody>" +
  rows
    .map((r) => "<tr>" + r.map((c) => "<td>" + c + "</td>").join("") + "</tr>")
    .join("") +
  "</tbody></table></div>";
const card = (name, data) =>
  '<article class="card flush"><div class="head"><h2>' +
  name +
  "</h2></div>" +
  data +
  "</article>";
const labeled = (a, b) =>
  '<div class="between"><span>' + a + "</span><strong>" + b + "</strong></div>";
function set(id, content) {
  if ($(id)._html !== content) {
    $(id).innerHTML = content;
    $(id)._html = content;
    return true;
  }
  return false;
}
let key =
  new URLSearchParams(location.hash.slice(1)).get("key") ||
  sessionStorage.getItem("voxKey") ||
  "";
if (location.hash) history.replaceState(null, "", location.pathname);
let page = "desk",
  selected = "",
  data,
  current,
  loading = false,
  busy = false,
  version = 0;
const dictation = setupDictation({
  token: () => key,
  session: () => selected,
  ready: () => !busy && !!key && page === "desk" && !$("controls").hidden,
});
function notice(t) {
  $("notice").hidden = !t;
  $("notice").textContent = t;
}
function locked(v) {
  $("auth").hidden = !v;
  $("workspace").hidden = v;
  $("lock").hidden = v;
  if (v) {
    dictation.cancel();
    key = "";
    sessionStorage.removeItem("voxKey");
    $("link").textContent = "Locked";
    $("link").className = "";
  }
}
async function api(path, body) {
  let r = await fetch("/api/" + path, {
    method: body ? "POST" : "GET",
    headers: {
      Authorization: "Bearer " + key,
      "Content-Type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(6500),
  });
  if (r.status === 401) {
    locked(true);
    throw Error("Use the private link from the running server.");
  }
  if (!r.ok)
    throw Error(
      r.status === 429
        ? "Rate limit reached. Pause for a minute."
        : "Action unavailable. Refresh and verify the current state.",
    );
  return r.json();
}
function localVoice() {
  return window.speechSynthesis
    ?.getVoices()
    .find((v) => v.localService && v.lang.startsWith("en"));
}
function speak(t) {
  window.speechSynthesis?.cancel();
  if (!$("read").checked || !t) return;
  const voice = localVoice();
  if (!voice) {
    $("read").checked = false;
    notice(
      "No local English system voice found. Text controls remain available.",
    );
    return;
  }
  let utterance = new SpeechSynthesisUtterance(t);
  utterance.voice = voice;
  speechSynthesis.speak(utterance);
}
function tips(s) {
  let a = [],
    phase = s.phase;
  if (phase === "Collect")
    a.push(["sample", "Use sample request"], ["stock", "Check stock"]);
  if (phase === "Verify") a.push(["pin", "Enter demo PIN · 4826"]);
  if (phase === "Water") a.push(["still", "Still"], ["sparkling", "Sparkling"]);
  if (["Delivery", "Substitute"].includes(phase))
    a.push(
      ["yes", phase === "Delivery" ? "Yes, same dock" : "Accept split"],
      ["pause", "Hold"],
    );
  if (phase === "Substitute") a.push(["why", "Explain the math"]);
  if (s.code)
    a.push([
      "approve",
      phase === "Cancel approval"
        ? "Approve cancellation · " + s.code
        : "Approve · " + s.code,
    ]);
  if (["Approve", "Substitute", "Paused"].includes(phase) && s.cart.oil)
    a.push([
      "revise",
      s.cart.oil === 18 ? "Change to 20 boxes" : "Change to 18 boxes",
    ]);
  if (phase === "Approve" && s.cart.oil)
    a.push(["compare", s.cart.oil === 18 ? "Compare 20 boxes" : "Compare 18 boxes"]);
  if (s.keypad) a.push(["keyExample", "Enter " + exampleQuantity(s.keypad.item) + " #"]);
  if (s.pending_amount) a.push(["useAmount", "Use this amount"]);
  if (s.auth && ["Approve", "Substitute", "Paused", "Shortage"].includes(phase) && s.cart.oil) {
    if (!s.keypad && !s.pending_amount) a.push(["useKeys","Correct oil by keypad"]);
    a.push(["minCost","Lowest full price"],["noCut","Keep volume at $780"]);
    if (s.preview?.kind === "budget") a.push(["useBudget", "Use budget option"]);
    if (!s.limit || s.limit >= 79200) a.push(["budget", "Try $792 limit"]);
    if (!s.limit || s.limit >= 78000) a.push(["less", "Try $780 limit"]);
    if (s.limit) a.push(["clearBudget", "Clear budget"]);
  }
  if (phase === "Placed")
    a.push(["status", "Check status"], ["cancel", "Request cancellation"]);
  if (phase === "Cancel approval") a.push(["pause", "Keep order"]);
  if (["Shortage", "Paused", "Approve"].includes(phase))
    a.push(["review", "Read back"]);
  if (!["Verify", "Placed", "Cancel approval"].includes(phase))
    a.push(["staff", "Ask for staff"]);
  return a.map((x) => button(...x)).join("");
}
function basket(s) {
  if (!s)
    return '<article class="card"><h2>Order preview</h2><p>Quantities, price checks and pack changes will appear here.</p></article>';
  let p = s.plan,
    html =
      '<article class="card"><div class="between"><h2>' +
      (s.order ? esc(s.order) : s.preview ? "Current draft" : "Order preview") +
      "</h2>" +
      tag(
        s.order
          ? s.phase === "Cancelled"
            ? "Cancelled"
            : "Placed"
          : s.approval_pending || s.code
            ? "Quote " + s.revision
            : "Draft",
      ) +
      "</div>";
  if (s.preview) {
    const v = s.preview;
    const caption = v.kind === "budget" ? "Budget option · " + cash(v.limit) :
      v.kind === "estimate" ? "Items checked" : "Alternative basket";
    const difference = v.delta == null
      ? "Estimate only"
      : !v.delta ? "Same price" : cash(Math.abs(v.delta)) + (v.delta < 0 ? " less" : " more");
    const detail = v.lines.map((x) =>
      x.n + " × " + esc(x.name) + " · " + esc(x.pack)
    ).join("<br>");
    html =
      '<article class="card estimate" aria-label="Read-only price comparison">' +
      labeled("<h2>" + caption + "</h2>", tag(difference, v.delta > 0 ? "warn" : "good")) +
      '<div class="quoteValue">' +
      (p && v.delta != null ? '<span class="basePrice">' + cash(p.total) + " → </span>" : "") +
      cash(v.total) + "</div>" +
      (v.liters ? "<b>" + (p && v.delta != null && p.liters !== v.liters ? p.liters + " → " : "") + v.liters + " L of oil</b>" : "") +
      '<p class="estimateLines">' + detail + "</p>" +
      "<small>Draft unchanged. " + (s.revision ? "Old code retired." : "No stock reserved.") + "</small></article>" + html;
  }
  if (s.changed)
    html += '<div class="note warn">Updated · ' + esc(s.changed) + "</div>";
  if (s.limit)
    html += '<div class="note">Spending limit · ' + cash(s.limit) + '</div>';
  if (!p) {
    let rows = Object.entries(s.cart);
    if (!rows.length) html += '<p class="muted">Waiting for items.</p>';
    for (let [k, n] of rows)
      html +=
        '<div class="items"><span>' +
        esc(
          {
            water: "Bottled water",
            rice: "Long grain rice",
            oil: "Cooking oil",
          }[k],
        ) +
        "</span><strong>" +
        n +
        " " +
        { water: "cases", rice: "kg", oil: "boxes" }[k] +
        "</strong></div>";
    if (rows.length)
      html +=
        '<p class="muted">Prices appear after identification and item selection.</p>';
  } else {
    for (let x of p.lines)
      html +=
        '<div class="items"><div><b>' +
        x.n +
        " × " +
        esc(x.name) +
        "</b><small>" +
        esc(x.pack) +
        " · " +
        cash(x.unit) +
        " each</small></div><strong>" +
        cash(x.subtotal) +
        "</strong></div>";
    html +=
      '<div class="tally">Total <strong>' + cash(p.total) + "</strong></div>";
    if (p.lines.some((x) => x.sku === "ST" && x.n >= 50))
      html +=
        '<p class="muted">50+ case price applied · $0.50 off each still water case</p>';
    if (p.small) {
      let a = Math.round(((p.big * 10) / p.liters) * 20);
      html +=
        '<div class="split">' +
        labeled("<b>Volume preserved</b>", p.liters + " L") +
        '<div class="mix" aria-hidden="true">' +
        "<i></i>".repeat(a) +
        '<i class="half"></i>'.repeat(20 - a) +
        "</div><p>" +
        p.big +
        " × 10 L + " +
        p.small +
        " × 5 L</p><small>Same oil · " +
        cash(p.saving) +
        " below original price</small></div>";
    }
    html +=
      '<p class="muted">' +
      esc(p.date) +
      " · " +
      esc(p.window) +
      "<br>" +
      esc(p.address) +
      "</p>";
    if (s.phase === "Approve" && s.cart.oil && data.mode === "Bench")
      html += button(
        "compete",
        "Test a competing 10 L reservation",
        "wide small",
      );
    if (s.order) html += button("receipt", "Open local receipt", "wide small");
  }
  return (
    html +
    '</article><article class="card"><h2>Safeguards</h2>' +
    labeled("Buyer PIN", s.auth ? tag("Verified", "good") : tag("Pending")) +
    labeled(
      "Stock check",
      p ? tag(s.order ? "Checked" : "At quote", "good") : tag("Pending"),
    ) +
    labeled(
      "Commit",
      s.order
        ? tag(s.phase === "Cancelled" ? "Reversed" : "Recorded", "good")
        : tag("No order"),
    ) +
    "</article>"
  );
}
function msg(who, body, t, ai = false) {
  return (
    '<div class="msg ' +
    (ai ? "ai" : "") +
    '"><span class="avatar" aria-hidden="true">' +
    (ai ? "V" : "HK") +
    '</span><div><div class="between"><b>' +
    esc(who) +
    "</b><small>" +
    stamp(t) +
    "</small></div><p>" +
    esc(body) +
    "</p></div></div>"
  );
}
function pilotStatus() {
  const session = data.calls.find((c) => c.source === "Twilio");
  const order = data.orders.find((o) => o.call === session?.id);
  const result = order
    ? order.status === "Cancelled" ? "Local order cancelled." : "Demo order saved locally."
    : "No order saved.";
  if ($("link").textContent === "Reconnecting")
    return ["Status unavailable", "Do not redial. Check the pilot window on your computer.", "warn"];
  if (data.pilot_closed)
    return ["Test window closed", "Do not redial. Restore the original voice routing.", "warn"];
  if (data.live.length)
    return ["Relay connected", result + " Check Twilio Voice Logs separately.", "good"];
  if (session)
    return ["Relay disconnected", result + " Do not redial. Restore the original routing after hang-up.", "warn"];
  if (data.call_slots.used)
    return ["Call slot used", "No Relay session yet. Do not redial.", "warn"];
  if (!data.call_slots.allowed)
    return ["Calls paused", "This pilot is not accepting calls.", "warn"];
  return ["Waiting for the approved caller", "Check incoming voice routing separately.", ""];
}
function renderDesk(pilot) {
  const s = current?.state;
  set("count", String(data.calls.length));
  set(
    "calls",
    data.calls
      .map(
        (c) =>
          '<button class="call" aria-pressed="' +
          (selected === c.id) +
          '" data-call="' +
          c.id +
          '"><span class="between"><strong>' +
          (c.state.auth ? "Harbor Kitchen" : "Guest buyer") +
          "</strong><small>" +
          stamp(c.at) +
          "</small></span><small>" +
          c.source +
          " · " +
          c.id.slice(-6).toUpperCase() +
          "</small>" +
          status(c.state.phase) +
          (data.live.includes(c.id) ? " " + tag("Connected", "good") : "") +
          "</button>",
      )
      .join("") || '<p class="blank">No sessions yet.</p>',
  );
  const buyer = data.customer;
  set(
    "customer",
    "<h2>Customer record</h2><b>" +
      esc(buyer.name) +
      "</b><p>Wholesale · Demo buyer</p><small>Last order · " +
      esc(buyer.prior_order) +
      "</small><p>" +
      esc(buyer.last_dock) +
      '</p><div class="muted">Route A · 8–10 AM Central</div>',
  );
  set("phase", s ? status(s.phase) : tag(pilot ? "No session" : "Standby"));
  set(
    "context",
    current
      ? (current.source === "Bench" ? "Local rehearsal" : "Twilio phone") +
          " · Normalized buyer turns · PIN hidden" +
        (current.source === "Twilio" ? " · Approval digits hidden" : "")
      : "Synthetic data · English · No external delivery",
  );
  let thread = "";
  for (const e of data.events) {
    if (e.kind !== "start")
      thread += [
        "inventory",
        "disconnect",
        "end",
        "assign",
        "resolve",
      ].includes(e.kind)
        ? '<p class="note warn">' + esc(e.info) + "</p>"
        : msg(
            "Buyer",
            e.info
              .split(" · ")
              .filter((x) => !x.includes("→"))
              .join(" · "),
            e.at,
          );
    if (e.agent) thread += msg("Vox", e.agent, e.at, true);
  }
  if (!s && pilot)
    thread =
      '<div class="intro"><h2>' + esc(pilot[0]) + "</h2>" +
      (data.call_slots.used
        ? "<p>Vox received the incoming request. The voice channel has not opened yet. The single call slot is spent even if setup fails.</p>"
        : "<p>Vox has not accepted an incoming call yet. The connection check used practice data and discarded it.</p>") +
      '<p class="script">This desk cannot confirm phone routing or permission to call. Check the private setup instructions and the incoming voice settings in Twilio.</p>' +
      "<p>Check Twilio Voice Logs for the call. A quote alone does not save an order.</p></div>";
  else if (!s)
    thread =
      '<div class="intro">' +
      tag("Training scenario", "good") +
      '<h2>Keep the full 200 liters</h2><p>The standard oil box is running short. Can a buyer keep the same volume without paying more?</p><p class="script">“' +
      script +
      '”</p><ol class="steps"><li>Verify the demo buyer.</li><li>Choose water and review the pack change.</li><li>Interrupt, revise and approve the final quote.</li></ol></div>';
  if (set("thread", thread)) $("thread").scrollTop = $("thread").scrollHeight;
  set("right", basket(s));
  let queued = s && ["Review queue", "Assigned"].includes(s.phase);
  $("controls").hidden =
    !s ||
    queued ||
    current.source !== "Bench" ||
    data.mode !== "Bench" ||
    final.includes(s.phase);
  set(
    "staff",
    queued
      ? tag("Staff review", "warn") +
          button(
            s.phase === "Assigned" ? "resolve" : "assign",
            s.phase === "Assigned"
              ? "Resolve without ordering"
              : "Assign to me",
          )
      : "",
  );
  dictation.show(data.mic && !$("controls").hidden && s.phase !== "Verify");
  if (!$("controls").hidden) {
    set("tips", tips(s));
    const pin = s.phase === "Verify";
    $("entry").type = pin ? "password" : "text";
    $("entry").placeholder = pin
      ? "Four-digit demo PIN"
      : "Type what the buyer says…";
  }
}
function detail() {
  let h = "",
    a = data.calls,
    orders = data.orders;
  if (page === "orders") {
    h = card(
      "Demo inbox · local copies only",
      orders.length
        ? table(
            ["Order", "Source", "Delivery", "Status", "Total", "Receipt"],
            orders.map((o) => [
              '<button class="action" data-call="' +
                o.call +
                '">' +
                o.id +
                "</button>",
              o.source,
              esc(o.body.date) + "<small>" + esc(o.body.address) + "</small>",
              status(o.status),
              cash(o.body.total),
              '<button class="small" data-receipt="' +
                o.id +
                '">View receipt</button>',
            ]),
          )
        : '<p class="blank">Approved orders and cancellations appear here.</p>',
    );
    let o = orders.find((x) => x.call === selected);
    if (o)
      h +=
        '<article class="card"><div class="between"><h2>Receipt · ' +
        o.id +
        "</h2>" +
        status(o.status) +
        '</div><p class="muted">' +
        esc(o.body.account) +
        " · " +
        esc(o.body.address) +
        " · " +
        esc(o.body.date) +
        " · " +
        esc(o.body.window) +
        "</p>" +
        table(
          ["Product", "Pack", "Qty", "Unit price", "Subtotal"],
          o.body.lines.map((x) => [
            esc(x.name),
            esc(x.pack),
            x.n,
            cash(x.unit),
            cash(x.subtotal),
          ]),
        ) +
        '<div class="tally">Order value <strong>' +
        cash(o.body.total) +
        "</strong></div><p>Local confirmation only. No external message, charge or shipment.</p>" +
        button("email", "Save email copy (.eml)", "wide small") +
        "</article>";
  }
  if (page === "stock")
    h = card(
      "Available packs · " +
        (current?.source === "Twilio"
          ? "isolated phone session"
          : "shared rehearsal inventory"),
      table(
        ["SKU", "Product", "Pack", "Base price", "Available", "Terms"],
        data.inventory.map((x) => [
          x.sku,
          esc(x.name),
          esc(x.pack),
          cash(x.cents),
          x.qty,
          x.sku === "ST"
            ? cash(x.cents - 50) + " at 50+ cases"
            : x.sku === "O10"
              ? "2 × 5 L equivalent"
              : x.sku === "R25"
                ? "Whole bags"
                : "Standard",
        ]),
      ),
    );
  if (page === "analytics") {
    let metrics = (a, b, c) =>
      '<article class="card"><h2>' +
      a +
      "</h2><b>" +
      b +
      "</b><p>" +
      c +
      "</p></article>";
    h =
      '<div class="grid">' +
      metrics(
        "Phone connections",
        data.live.length,
        "Currently attached relay sockets",
      ) +
      metrics(
        "Open reviews",
        a.filter((x) => ["Assigned", "Review queue"].includes(x.state.phase))
          .length,
        "Most recent 80 sessions",
      ) +
      metrics(
        "Placed orders",
        orders.filter((x) => x.status === "Placed").length,
        "Excludes cancellations · last 80 orders",
      ) +
      metrics(
        "Interruptions",
        a.reduce((n, x) => n + x.state.interrupts, 0),
        "Recorded events · last 80 sessions",
      ) +
      "</div>";
    h += card(
      "Server processing · all turns",
      table(
        ["Source", "Events", "Median", "95th percentile"],
        Object.entries(data.metrics).map(([k, m]) => [
          k,
          m.turns,
          m.p50 == null ? "—" : m.p50 + " ms",
          m.p95 == null ? "—" : m.p95 + " ms",
        ]),
      ),
    );
    h +=
      "<p>From application input through business decision, before audit persistence and commit. Excludes speech, network and playback. No audio latency estimates.</p>";
  }
  if (page === "audit") {
    h =
      card(
        "Selected session · " + (selected.slice(-6) || "none"),
        table(
          ["Time", "Event", "Normalized record", "SHA-256 prefix"],
          data.events.map((e) => [
            stamp(e.at),
            esc(e.kind),
            esc(e.info),
            esc(e.digest.slice(0, 12)),
          ]),
        ),
      ) +
      button("check", "Verify full event chain") +
      " " +
      button("export", "Save session evidence");
  }
  set("detail", h);
}
function render() {
  current = data.calls.find((x) => x.id === selected);
  $("heading").textContent = pages[page];
  const pilot = data.pilot_until && pilotStatus();
  if (pilot) {
    const [state, detail, tone] = pilot;
    const windowEnd = data.pilot_closed || $("link").textContent === "Reconnecting"
      ? ""
      : " · Until " + stamp(data.pilot_until);
    $("sub").setAttribute("role", "status");
    set("sub", "Private phone test" + esc(windowEnd) + " · " + tag(state, tone) + " " + esc(detail));
  } else {
    $("sub").textContent =
      data.mode === "Bench"
        ? (data.mic ? "Local rehearsal · Offline dictation · Synthetic stock" : "Local rehearsal · Typed turns with synthetic stock")
        : "Phone workspace · " + data.live.length + " connected · Synthetic stock per call · " +
          (data.call_slots.used >= data.call_slots.allowed
            ? "New calls paused"
            : (data.call_slots.allowed - data.call_slots.used) + " test calls left");
  }
  $("start").hidden = data.mode !== "Bench";
  $("desk").hidden = page !== "desk";
  $("detail").hidden = page === "desk";
  document.querySelectorAll("[data-page]").forEach((b) => {
    if (b.dataset.page === page) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  if (page === "desk") renderDesk(pilot);
  else detail();
}
function offline(e) {
  $("link").textContent = "Reconnecting";
  $("link").className = "";
  if (data?.pilot_until) {
    data.live = [];
    render();
    notice("Pilot status is out of date. If the pilot stopped, restore the original voice routing now.");
    return;
  }
  notice(e.message + " Check the current order before resending.");
}
async function refresh() {
  if (!key) return;
  const n = ++version;
  try {
    const result = await api("data?call=" + encodeURIComponent(selected));
    if (n !== version || !key) return;
    if ($("link").textContent === "Reconnecting") notice("");
    data = result;
    selected = data.chosen;
    sessionStorage.setItem("voxKey", key);
    locked(false);
    $("link").className = "ok";
    $("link").textContent =
      data.mode === "Bench" ? "Local server" : data.pilot_until ? "Desk online" : "Server online";
    render();
  } catch (e) {
    offline(e);
  }
}
async function run(fn) {
  if (busy) return;
  dictation.cancel();
  busy = true;
  $("submit").disabled = true;
  notice("");
  try {
    await fn();
    await refresh();
  } catch (e) {
    notice(e.message + " Check the latest order before retrying.");
  } finally {
    busy = false;
    $("submit").disabled = false;
  }
}
async function send(text, kind = "say") {
  const response = await api("turn", {
    id: selected,
    kind,
    text,
    key: crypto.randomUUID(),
  });
  $("entry").value = "";
  speak(response.reply);
}
function save(name, content, type = "application/json") {
  let url = URL.createObjectURL(new Blob([content], { type }));
  let a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}
async function act(k) {
  let s = current?.state;
  if (k === "check") {
    notice(
      (await api("integrity")).intact
        ? "Event chain verified."
        : "Integrity check failed. Stop and investigate.",
    );
    return;
  }
  if (k === "export") {
    save(
      "vox-session.json",
      JSON.stringify({ session: current, events: data.events }, null, 2),
    );
    return;
  }
  if (k === "receipt") {
    page = "orders";
    return;
  }
  if (k === "email") {
    let o = data.orders.find((x) => x.call === selected);
    if (!o) return;
    let lines = [
      "From: orders@vox.invalid",
      "To: buyer@example.invalid",
      "Subject: Demo " + o.id + " " + o.status,
      "Content-Type: text/plain; charset=UTF-8",
      "",
      "Harbor Kitchen | " + o.status,
      "",
      ...o.body.lines.map(
        (x) => x.n + " x " + x.name + " (" + x.pack + ") " + cash(x.subtotal),
      ),
      "Total " + cash(o.body.total),
      o.body.date + " / " + o.body.window + " / " + o.body.address,
      "Synthetic order. No payment or delivery.",
    ];
    save(o.id + ".eml", lines.join("\r\n"), "message/rfc822");
    return;
  }
  if (["end", "assign", "resolve", "compete"].includes(k)) {
    await api("action/" + selected + "/" + k, {});
    return;
  }
  if (k === "interrupt") {
    speak("");
    return send("", "interrupt");
  }
  if (k === "approve") return send(s.code, "approve");
  if (k === "pin") return send("4826", "pin");
  if (k === "keyExample") return send(exampleQuantity(current.state.keypad.item), "quantity_key");
  let text =
    {
      sample: script,
      minCost: "Lowest price for the full order",
      noCut: "Keep the same volume within $780",
      useKeys: "Use the keypad for oil",
      useAmount: "Use this amount",
      budget: "What fits within $792?",
      less: "What fits within $780?",
      useBudget: "Use budget option",
      clearBudget: "Clear budget",
      compare: "What if I changed the oil to " + (s.cart.oil === 18 ? 20 : 18) + " boxes?",
      revise: "Change the oil to " + (s.cart.oil === 18 ? 20 : 18) + " boxes",
      why: "Explain the split",
      staff: "Representative",
      review: "Read that back",
      pause: "Wait",
      stock: "Check stock",
      status: "Order status",
    }[k] || k;
  return send(text);
}
$("lock").onclick = () => {
  locked(true);
  location.reload();
};
$("unlock").onsubmit = (e) => {
  e.preventDefault();
  key = $("secret").value.trim();
  $("secret").value = "";
  notice("");
  refresh();
};
$("start").onclick = () =>
  run(async () => {
    speak("");
    selected = (await api("start", {})).id;
    page = "desk";
    $("entry").value = "";
  });
$("send").onsubmit = (e) => {
  e.preventDefault();
  if (dictation.active()) return;
  const t = $("entry").value.trim();
  if (current?.state?.keypad && /^\d{1,3}#?$/.test(t)) {
    run(()=>send(t.replace("#",""),"quantity_key"));
    return;
  }
  if (t)
    run(() =>
      send(
        t,
        /^\d{4}$/.test(t) ? "pin" : /^\d{2}$/.test(t) ? "approve" : "say",
      ),
    );
};
$("read").onchange = () => {
  if (!$("read").checked) speak("");
  else speak("Local voice on.");
};
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b || busy) return;
  let d = b.dataset;
  if (d.page || d.call || d.receipt) dictation.cancel();
  if (d.page) {
    page = d.page;
    notice("");
    render();
  }
  if (d.call || d.receipt) {
    speak("");
    selected = d.call || data.orders.find((o) => o.id === d.receipt).call;
    page = d.call ? "desk" : "orders";
    $("entry").value = "";
    refresh();
  }
  if (d.do) run(() => act(d.do));
});
locked(!key);
refresh();
setInterval(async () => {
  if (!loading && key && !busy && !document.hidden) {
    loading = true;
    await refresh();
    loading = false;
  }
}, 2300);

function exampleQuantity(item) {
  return { oil: "18", rice: "75", water: "45" }[item];
}
