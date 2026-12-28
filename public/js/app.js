// Connects the page to the call, the control panel and the history.
import { api } from "./api.js";
import { Call } from "./call.js";
import { History, clock, drawCall, drawHandoff, drawLine, drawTool, el } from "./history.js";
import { Panel } from "./panel.js";

const $ = (id) => document.getElementById(id);
const history = new History($("calls"), $("detail"));
let call = null, panel = null, config = null, ticking = null;

// --- messages and status -----------------------------------------------------

function notice(message, isError = false) {
  $("notice").hidden = !message;
  $("notice").textContent = message ?? "";
  $("notice").classList.toggle("error", isError);
}

function status(name) {
  $("status").textContent = name;
  $("orb").dataset.status = name;
}

function inCall(active) {
  $("start").hidden = active;
  $("end").hidden = !active;
  $("voice-note").hidden = !active;
  clearInterval(ticking);
  if (active) ticking = setInterval(() => { if (call?.startedAt) $("clock").textContent = clock(call.elapsed()); }, 500);
}

function drawOrders(orders) {
  const look = { Processing: "good", Cancelled: "bad" };
  $("orders").replaceChildren(...orders.map((order) => el("tr", {},
    el("td", { textContent: order.order_id }), el("td", { textContent: order.phone_last4 }),
    el("td", {}, order.customer, el("small", { textContent: `${order.item}, ₹${order.value_inr.toLocaleString("en-IN")} ${order.payment}` })),
    el("td", {}, el("span", { className: `tag ${look[order.status] ?? "plain"}`, textContent: order.status }), el("small", { textContent: order.notes })))));
}

// --- the call -------------------------------------------------------------------

async function startCall() {
  panel.stopPreview();
  notice(null);
  $("transcript").replaceChildren();
  $("clock").textContent = "";
  $("empty").hidden = true;
  $("handoff").hidden = $("result").hidden = true;
  inCall(true);

  const rows = new Map();
  const scroll = () => { $("transcript").scrollTop = $("transcript").scrollHeight; };
  call = new Call({
    settings: panel.read(), limits: config,
    on: {
      status, notice, orders: drawOrders,
      line(line) {
        if (rows.has(line)) drawLine(line, rows.get(line));
        else { rows.set(line, drawLine(line)); $("transcript").append(rows.get(line)); }
        scroll();
      },
      tool(event) { $("transcript").append(drawTool(event)); scroll(); },
      handoff(handoff) { $("handoff").replaceChildren(...drawHandoff(handoff)); $("handoff").hidden = false; },
      ended({ reason, error, saving }) {
        inCall(false);
        const why = { silence: "Aria ended the call because nobody was speaking.", time_limit: "The call reached its time limit.", handed_off: "Aria handed the call to a person." }[reason];
        notice(error ?? why ?? null, Boolean(error));
        if (!saving) return;
        $("result").replaceChildren(el("p", { className: "muted", textContent: "Writing the call record and quality score…" }));
        $("result").hidden = false;
      },
      saved(record, problem) {
        if (record) $("transcript").replaceChildren();   // the full transcript is in the result below
        $("result").replaceChildren(...(record ? drawCall(record) : [el("p", { className: "notice error", textContent: `The call record could not be saved. ${problem}` })]));
      },
    },
  });
  try {
    await call.start();
  } catch (error) {
    call.end("could_not_start", error.message);
  }
}

$("start").addEventListener("click", startCall);
$("end").addEventListener("click", () => call?.end());
window.addEventListener("pagehide", () => call?.abandon());
window.addEventListener("offline", () => { if (call && !call.over) notice("You are offline. Trying to recover…"); });

// --- control panel -------------------------------------------------------------------

async function settingsChanged(settings) {
  if (!call || call.over || !call.id) return void ($("applied").textContent = "Saved. Used in your next call.");
  try {
    await call.changeSettings(settings);
    $("applied").textContent = "Saved. Applies from Aria's next reply.";
  } catch (error) {
    $("applied").textContent = `Saved, but not applied to this call: ${error.message}`;
  }
}

// --- test helper and tabs ----------------------------------------------------------------

$("reset-data").addEventListener("click", async (event) => {
  event.target.disabled = true;
  try { drawOrders(await api("/api/orders/reset", {})); } catch (error) { notice(error.message, true); }
  event.target.disabled = false;
});

function showTab(name) {
  for (const tab of ["call", "history"]) {
    $(`tab-${tab}`).setAttribute("aria-selected", String(tab === name));
    $(`view-${tab}`).hidden = tab !== name;
  }
  if (name === "history") history.refresh();
}
$("tab-call").addEventListener("click", () => { location.hash = ""; });
$("tab-history").addEventListener("click", () => { location.hash = "history"; });
window.addEventListener("hashchange", () => showTab(location.hash === "#history" ? "history" : "call"));

// --- first load ------------------------------------------------------------------------------

$("start").disabled = true;
showTab(location.hash === "#history" ? "history" : "call");
try {
  config = await api("/api/config");
  panel = new Panel($("panel"), config, settingsChanged);
  $("start").disabled = false;
  drawOrders(await api("/api/orders"));
} catch (error) {
  notice(error.message, true);
}
