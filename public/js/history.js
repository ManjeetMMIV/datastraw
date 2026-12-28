// Drawing code shared by the live call, the after-call summary and the history page.
// Everything goes through textContent, so nothing a caller says can run as HTML.
import { api } from "./api.js";

export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

export const clock = (ms) => `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;
const words = (value) => value ? value.toLowerCase().replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase()) : "Unknown";

export function drawLine(line, node = el("li")) {
  node.className = `line ${line.role}${line.interrupted ? " cut" : ""}`;
  const meta = el("div", { className: "meta" }, el("span", { textContent: line.role === "aria" ? "Aria" : "Customer" }), el("span", { textContent: clock(line.at_ms) }));
  if (line.response_ms) meta.append(el("span", { textContent: `replied in ${(line.response_ms / 1000).toFixed(1)} s` }));
  if (line.interrupted) meta.append(el("span", { textContent: "cut off by customer" }));
  node.replaceChildren(meta, el("div", { className: "bubble", textContent: line.text || "…" }));
  return node;
}

export function drawTool(event) {
  const { order_id, phone_last4, reason } = event.args ?? {};
  const args = [order_id, phone_last4, reason && words(reason)].filter(Boolean).join(", ");
  return el("li", { className: "tool" }, el("b", { textContent: event.name }), ` ${args ? `(${args}) ` : ""}→ ${words(event.result.status)}`);
}

export function drawHandoff(handoff) {
  const facts = [["Customer", handoff.customer], ["Order", handoff.order_id ? `${handoff.order_id}, ${handoff.item}` : "Not verified"],
                 ["Reason", handoff.reason_text], ["Summary", handoff.summary]];
  if (handoff.policy_note) facts.push(["Policy", handoff.policy_note]);
  return [el("div", { className: "card-head" }, el("h2", { textContent: "Handed to a person" }), el("span", { className: "tag", textContent: "Simulated" })),
          el("dl", { className: "facts" }, ...facts.flatMap(([name, value]) => [el("dt", { textContent: name }), el("dd", { textContent: value })]))];
}

function drawScore(score) {
  const box = el("section", {}, el("h3", { textContent: "Call quality score" }));
  if (!score) {
    box.append(el("p", { className: "hint", textContent: "Not scored. The customer did not speak, or the scoring service did not answer." }));
    return box;
  }
  box.append(el("div", { className: "score" }, el("strong", { textContent: score.overall }),
    el("span", { className: "muted", textContent: `Accuracy ${score.accuracy} · Policy ${score.policy}` }),
    score.needs_review ? el("span", { className: "tag bad", textContent: "Needs review" }) : el("span", { className: "tag good", textContent: "Good" })));
  if (!score.lost_marks.length) box.append(el("p", { className: "hint", textContent: "No line lost marks." }));
  for (const lost of score.lost_marks) {
    box.append(el("div", { className: "lost" }, el("span", { textContent: `−${lost.points} · ${words(lost.rule)} · ${clock(lost.at_ms)}` }),
      el("q", { textContent: lost.quote }), el("span", { textContent: lost.why })));
  }
  return box;
}

export function drawCall(call) {
  const lostAt = new Set((call.score?.lost_marks ?? []).map((lost) => lost.at_ms));
  const entries = [
    ...call.turns.map((turn) => { const node = drawLine(turn); if (turn.role === "aria" && lostAt.has(turn.at_ms)) node.classList.add("flagged"); return [turn.at_ms, node]; }),
    ...call.tool_events.map((event) => [event.at_ms, drawTool(event)]),
  ].sort((a, b) => a[0] - b[0]);
  const times = call.turns.map((turn) => turn.response_ms).filter(Boolean).sort((a, b) => a - b);
  const average = times.length ? ` · typical reply ${(times[Math.floor(times.length / 2)] / 1000).toFixed(1)} s` : "";
  return [
    el("div", {}, el("h2", { textContent: `${call.call_id} · ${words(call.record.customer_intent)}` }),
      el("p", { className: "muted", textContent: `${new Date(call.started_at).toLocaleString()} · ${words(call.end_reason)}${average} · cost $${call.cost_usd.toFixed(3)}` })),
    el("p", { textContent: call.record.call_summary }),
    drawScore(call.score),
    call.handoff ? el("section", { className: "card handoff" }, ...drawHandoff(call.handoff)) : null,
    el("section", {}, el("h3", { textContent: "Transcript and tools" }), entries.length ? el("ol", { className: "transcript" }, ...entries.map((entry) => entry[1])) : el("p", { className: "hint", textContent: "Nothing was said." })),
    el("section", {}, el("h3", { textContent: "Structured record" }), el("pre", { tabIndex: 0, textContent: JSON.stringify(call.record, null, 2) })),
  ].filter(Boolean);
}

export class History {
  constructor(list, detail) {
    this.list = list;
    this.detail = detail;
  }

  async refresh() {
    try {
      this.calls = await api("/api/calls");
    } catch (error) {
      this.list.replaceChildren(el("p", { className: "notice error", textContent: error.message }));
      return;
    }
    if (!this.calls.length) return this.list.replaceChildren(el("p", { className: "empty", textContent: "No calls yet. Finished calls appear here." }));
    this.list.replaceChildren(...this.calls.map((call) => this.row(call)));
  }

  row(call) {
    const status = call.record?.resolution_status;
    const button = el("button", { className: "call-row", type: "button" },
      el("div", { className: "row" }, el("strong", { textContent: call.call_id }),
        call.score ? el("span", { className: `tag ${call.score.needs_review ? "bad" : "good"}`, textContent: `Score ${call.score.overall}` }) : null),
      el("span", { textContent: call.record ? `${words(call.record.customer_intent)}${call.record.order_id ? ` · ${call.record.order_id}` : ""}` : "Not finished" }),
      el("div", { className: "row" }, el("small", { className: "muted", textContent: new Date(call.started_at).toLocaleString() }),
        status ? el("span", { className: `tag ${status === "RESOLVED" ? "good" : status === "ESCALATED" ? "" : "plain"}`, textContent: words(status) }) : null));
    button.addEventListener("click", () => this.open(call.id, button));
    if (call.id === this.openId) button.setAttribute("aria-current", "true");
    return button;
  }

  async open(id, button) {
    this.openId = id;
    this.list.querySelectorAll("[aria-current]").forEach((row) => row.removeAttribute("aria-current"));
    button?.setAttribute("aria-current", "true");
    try {
      const call = await api(`/api/calls/${id}`);
      if (this.openId === id) this.detail.replaceChildren(...drawCall(call));
    } catch (error) {
      this.detail.replaceChildren(el("p", { className: "notice error", textContent: error.message }));
    }
  }
}
