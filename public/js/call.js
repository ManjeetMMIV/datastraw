// One phone call with Aria: microphone, WebRTC connection to OpenAI, and the events that come back.
// It knows nothing about the page. It reports what happens through the `on` callbacks.
import { api } from "./api.js";

const SILENCE_MS = 10_000;     // quiet time before the check-in, and again before the goodbye
const STUCK_MS = 8_000;        // no reply for this long means something is wrong
const CONNECT_MS = 20_000;
const WRAP_UP_MS = 20_000;     // warning time before the maximum call length

export class Call {
  constructor({ settings, limits, on }) {
    this.settings = settings;
    this.limits = limits;
    this.on = on;                 // { status, line, tool, handoff, orders, notice, ended }
    this.lines = new Map();       // OpenAI item id -> transcript line
    this.customerTurns = 0;
    this.language = "English";    // what the customer speaks. Aria's greeting is in English
    this.usage = {};
    this.responding = false;      // OpenAI is generating a reply
    this.playing = false;         // Aria's voice is coming out of the speaker
    this.toolsRunning = 0;
    this.replyOwed = false;       // a tool result is waiting for a reply
    this.checkedIn = false;
    this.closing = null;          // reason, once Aria has been asked to say goodbye
    this.timers = {};
  }

  // --- start and end ---------------------------------------------------------

  async start() {
    this.setStatus("Connecting");
    this.mic = await openMicrophone();
    if (this.over) return this.release();

    this.pc = new RTCPeerConnection();
    this.speaker = new Audio();
    this.speaker.autoplay = true;
    this.pc.ontrack = (event) => { this.speaker.srcObject = event.streams[0]; };
    this.pc.addTrack(this.mic.getAudioTracks()[0], this.mic);
    this.pc.onconnectionstatechange = () => this.connectionChanged();
    this.mic.getAudioTracks()[0].onended = () => this.end("mic_lost", "The microphone was disconnected, so the call ended.");

    this.channel = this.pc.createDataChannel("oai-events");
    this.channel.onopen = () => this.connected();
    this.channel.onmessage = (message) => this.handle(JSON.parse(message.data));

    await this.pc.setLocalDescription(await this.pc.createOffer());
    const call = await api("/api/calls", { sdp: this.pc.localDescription.sdp, settings: this.settings }, { timeout: 25_000 });
    Object.assign(this, { id: call.id, callId: call.call_id, token: call.token });
    if (this.over) return this.release();
    this.startedAt = performance.now();
    this.after("connect", CONNECT_MS, () => this.end("connection_failed", "Could not connect the call. A firewall or VPN may be blocking it."));
    await this.pc.setRemoteDescription({ type: "answer", sdp: call.sdp });
  }

  connected() {
    this.clear("connect");
    this.startedAt = performance.now();
    const max = this.limits.max_call_seconds * 1000;
    this.after("wrapUp", max - WRAP_UP_MS, () => this.sayGoodbye("time_limit", "The call has reached its time limit. Say so politely in one sentence and say goodbye."));
    this.after("max", max, () => this.end("time_limit"));
    this.prompt("The call has just connected. Greet the customer in one short sentence: say you are Aria from Aura Skincare and ask how you can help.");
  }

  connectionChanged() {
    const state = this.pc.connectionState;
    if (state === "failed") this.end("connection_lost", "The connection was lost, so the call ended.");
    if (state === "disconnected") {
      this.on.notice("Connection is unstable. Trying to recover…");
      this.after("reconnect", 8000, () => this.end("connection_lost", "The connection was lost, so the call ended."));
    }
    if (state === "connected" && this.timers.reconnect) {
      this.clear("reconnect");
      this.on.notice(null);
    }
  }

  async end(reason = "customer_ended", error = null) {
    if (this.over) return;
    this.over = true;
    this.release();
    this.setStatus("Ended");
    this.on.ended({ reason, error, saving: Boolean(this.id) });
    if (!this.id) return;
    try {
      // The server writes the record and the quality score here, so allow it some time.
      const saved = await api(`/api/calls/${this.id}/end`, { ...this.progress(), reason, settings: this.settings }, { timeout: 90_000 });
      this.on.saved(saved);
    } catch (problem) {
      this.on.saved(null, problem.message);
    }
  }

  // The tab is closing: there is no time to wait for an answer.
  abandon() {
    if (this.over || !this.id) return;
    this.over = true;
    const body = JSON.stringify({ ...this.progress(), reason: "tab_closed", settings: this.settings });
    navigator.sendBeacon(`/api/calls/${this.id}/end`, new Blob([body], { type: "application/json" }));
  }

  release() {
    Object.keys(this.timers).forEach((name) => this.clear(name));
    this.mic?.getTracks().forEach((track) => { track.onended = null; track.stop(); });
    if (this.pc) this.pc.onconnectionstatechange = null;
    this.pc?.close();
    if (this.speaker) this.speaker.srcObject = null;
  }

  // --- events from OpenAI ------------------------------------------------------

  handle(event) {
    if (this.over) return;
    switch (event.type) {
      // The customer
      case "input_audio_buffer.speech_started":
        this.clear("silence");
        this.clear("stuck");
        this.setStatus("Listening");
        break;
      case "input_audio_buffer.speech_stopped":
        this.stoppedAt = performance.now();
        this.waitForReply();
        break;
      case "input_audio_buffer.committed":
        // Counted here because it arrives before Aria's reply. Tools use it to check for a fresh "yes".
        this.customerTurns += 1;
        this.addLine(event.item_id, "customer");
        break;
      case "conversation.item.input_audio_transcription.delta":
        this.write(event.item_id, event.delta, true);
        break;
      case "conversation.item.input_audio_transcription.completed":
        this.count({ transcribe_seconds: event.usage?.seconds });
        this.heard(event.item_id, event.transcript.trim());
        break;
      case "conversation.item.input_audio_transcription.failed":
        this.heard(event.item_id, "(could not be transcribed)");
        break;

      // Aria
      case "response.created":
        this.responding = true;
        this.replyId = event.response.id;
        break;
      case "response.output_audio_transcript.delta":
        // Two replies in a row share one "audio started" event, so her words also prove she is not stuck.
        this.clear("stuck");
        this.retried = false;
        this.addLine(event.item_id, "aria", event.response_id);
        this.write(event.item_id, event.delta, true);
        break;
      case "response.output_audio_transcript.done":
        this.addLine(event.item_id, "aria", event.response_id);
        this.write(event.item_id, event.transcript, false);
        break;
      case "output_audio_buffer.started":
        this.playing = true;
        this.clear("stuck");
        this.clear("silence");
        this.retried = false;
        this.measureReply(event.response_id);
        this.setStatus("Speaking");
        break;
      case "output_audio_buffer.stopped":
        this.playing = false;     // sent once everything generated so far has been played
        this.ariaFinished();
        break;
      case "output_audio_buffer.cleared":
        this.playing = false;
        this.markInterrupted(event.response_id);
        break;
      case "response.done":
        this.replyDone(event.response);
        break;

      case "error":
        // A bad event is not the end of the call: log it, and the stuck timer covers real failures.
        console.warn("OpenAI error event:", event.error);
        // The customer spoke at the same moment as a tool finished. Ask for our reply again afterwards.
        if (event.error?.code === "conversation_already_has_active_response") this.replyOwed = true;
        break;
    }
  }

  async replyDone(response) {
    this.responding = false;
    const used = response.usage;
    if (used) {
      const input = used.input_token_details ?? {}, cached = input.cached_tokens_details ?? {}, output = used.output_token_details ?? {};
      this.count({
        text_in: (input.text_tokens ?? 0) - (cached.text_tokens ?? 0), text_cached: cached.text_tokens,
        audio_in: (input.audio_tokens ?? 0) - (cached.audio_tokens ?? 0), audio_cached: cached.audio_tokens,
        text_out: output.text_tokens, audio_out: output.audio_tokens,
      });
    }
    this.sendPendingSettings();

    if (response.status === "failed") return this.replyFailed(response.status_details?.error);
    const requests = (response.output ?? []).filter((item) => item.type === "function_call" && response.status === "completed");
    if (requests.length) return this.runTools(requests);
    if (this.replyOwed) return this.reply();
    if (!this.playing) this.ariaFinished();
    this.save();
  }

  replyFailed(error) {
    console.warn("Reply failed:", error);
    if (error?.code === "insufficient_quota") return this.end("provider_error", "The voice provider account has run out of credit, so the call ended.");
    this.noReply();
  }

  // --- tools ---------------------------------------------------------------------

  async runTools(requests) {
    this.toolsRunning += 1;
    this.clear("stuck");
    this.clear("silence");
    if (!this.playing) this.setStatus("Thinking");
    for (const request of requests) {
      let result;
      try {
        const args = JSON.parse(request.arguments || "{}");
        const answer = await api(`/api/calls/${this.id}/tools/${request.name}`,
          { token: this.token, args, turn: this.customerTurns, at_ms: this.elapsed(), heard: this.heardLately(), language: this.settings.language },
          { timeout: STUCK_MS });
        result = answer.result;
        this.on.tool({ name: request.name, args, result });
        if (answer.orders) this.on.orders(answer.orders);
        if (request.name === "transfer_to_human") {
          this.on.handoff(answer.handoff);
          this.closing = "handed_off";
        }
      } catch (problem) {
        result = { status: "error", next: "Apologise, say the system is not responding, and offer a human." };
        this.on.tool({ name: request.name, args: {}, result });
        this.on.notice(`${request.name} failed: ${problem.message}`);
      }
      if (this.over) return;
      this.send({ type: "conversation.item.create", item: { type: "function_call_output", call_id: request.call_id, output: JSON.stringify(result) } });
    }
    this.toolsRunning -= 1;
    this.reply();
  }

  // --- making Aria speak -----------------------------------------------------------

  reply() {
    // Only one reply can run at a time. If the customer just spoke, wait for that one to finish.
    this.replyOwed = this.responding;
    if (this.responding) return;
    this.responding = true;
    if (this.closing) this.closingArmed = true;
    this.send({ type: "response.create" });
    this.waitForReply();
  }

  // Tell Aria something the customer does not hear.
  system(text) {
    this.send({ type: "conversation.item.create", item: { type: "message", role: "system", content: [{ type: "input_text", text }] } });
  }

  prompt(instruction) {
    this.system(instruction);
    this.reply();
  }

  sayGoodbye(reason, instruction) {
    if (this.closing) return;
    this.closing = reason;
    this.prompt(instruction);
    this.after("goodbye", 15_000, () => this.end(reason));
  }

  ariaFinished() {
    if (this.responding || this.playing || this.toolsRunning) return;
    // The last word is still on its way to the speaker, so wait a moment before hanging up.
    if (this.closing && this.closingArmed) return this.after("hangUp", 800, () => this.end(this.closing));
    this.setStatus("Listening");
    this.after("silence", SILENCE_MS, () => {
      if (this.checkedIn) return this.sayGoodbye("silence", "The customer is still silent. Say a polite one-sentence goodbye and that they can call again any time.");
      this.checkedIn = true;
      this.prompt("The customer has been silent for a while. Ask once, briefly, if they are still there. Use the language of the call so far.");
    });
  }

  waitForReply() {
    if (!this.playing) this.setStatus("Thinking");
    this.after("stuck", STUCK_MS, () => this.noReply());
  }

  noReply() {
    if (this.toolsRunning || this.playing) return;
    if (this.retried) return this.end("provider_error", "Aria stopped responding, so the call ended. Please try again.");
    this.retried = true;
    this.on.notice("Aria is taking longer than usual. Trying again…");
    if (this.responding) this.send({ type: "response.cancel" });
    this.responding = false;
    this.reply();
  }

  // --- control panel ------------------------------------------------------------------

  // OpenAI accepts speed changes only between replies, so an update waits for the current one to finish.
  async changeSettings(settings) {
    this.settings = { ...settings, voice: this.settings.voice };
    const version = (this.settingsVersion = (this.settingsVersion ?? 0) + 1);
    const update = await api("/api/settings/live", this.settings);
    if (version !== this.settingsVersion) return;   // a newer change is already on its way
    this.pendingSettings = update;
    if (!this.responding) this.sendPendingSettings();
  }

  sendPendingSettings() {
    if (!this.pendingSettings || this.channel?.readyState !== "open") return;
    const { session, note } = this.pendingSettings;
    this.pendingSettings = null;
    this.send({ type: "session.update", session });
    this.system(note);
  }

  // --- transcript -----------------------------------------------------------------------

  addLine(itemId, role, responseId = null) {
    if (this.lines.has(itemId)) return;
    const line = { seq: this.lines.size, role, text: "", at_ms: this.elapsed(), response_ms: null, interrupted: false, responseId };
    // Show the response time on the first line of the reply it belongs to.
    if (role === "aria" && this.measured?.responseId === responseId) {
      line.response_ms = this.measured.ms;
      this.measured = null;
    }
    this.lines.set(itemId, line);
    this.on.line(line);
  }

  write(itemId, text, append) {
    const line = this.lines.get(itemId);
    if (!line) return;
    line.text = append ? line.text + text : text;
    this.on.line(line);
  }

  heard(itemId, text) {
    if (text) this.checkedIn = false;    // real words, not just noise
    this.addLine(itemId, "customer");
    this.write(itemId, text || "(unclear)", false);
    this.save();
  }

  heardLately() { return [...this.lines.values()].filter((line) => line.role === "customer" && line.text).slice(-5).map((line) => line.text); }

  // From the end of the customer's speech to Aria's first sound. OpenAI reports the end of speech only after
  // the silence window has passed, so that window is added back to keep the number honest.
  measureReply(responseId) {
    if (!this.stoppedAt) return;
    const ms = Math.round(performance.now() - this.stoppedAt + this.limits.vad_silence_ms);
    this.stoppedAt = null;
    const line = [...this.lines.values()].find((candidate) => candidate.responseId === responseId);
    if (!line) return void (this.measured = { responseId, ms });
    line.response_ms = ms;
    this.on.line(line);
  }

  markInterrupted(responseId) {
    const line = [...this.lines.values()].findLast((candidate) => candidate.role === "aria" && (!responseId || candidate.responseId === responseId));
    if (!line) return;
    line.interrupted = true;
    this.on.line(line);
  }

  // --- saving -----------------------------------------------------------------------------

  progress() {
    const turns = [...this.lines.values()].filter((line) => line.text)
      .map(({ seq, role, text, at_ms, response_ms, interrupted }) => ({ seq, role, text: text.slice(0, 4000), at_ms, response_ms, interrupted }));
    return { token: this.token, turns, usage: this.usage };
  }

  async save() {
    if (!this.id) return;
    try {
      const { language, note } = await api(`/api/calls/${this.id}/progress`, this.progress());
      // The server worked out which language the customer is speaking. Tell Aria only when it changes.
      if (!language || language === this.language || this.over) return;
      this.language = language;
      if (this.settings.language === "Auto-detect") this.system(note);
    } catch (problem) {
      console.warn("Could not save progress:", problem.message);
    }
  }

  // --- helpers ------------------------------------------------------------------------------

  send(event) { if (this.channel?.readyState === "open") this.channel.send(JSON.stringify(event)); }
  elapsed() { return Math.max(0, Math.round(performance.now() - (this.startedAt ?? performance.now()))); }
  count(amounts) { for (const [key, value] of Object.entries(amounts)) this.usage[key] = (this.usage[key] ?? 0) + (value ?? 0); }
  setStatus(status) { if (status !== this.status) this.on.status((this.status = status)); }
  after(name, ms, action) { this.clear(name); this.timers[name] = setTimeout(() => { delete this.timers[name]; action(); }, ms); }
  clear(name) { clearTimeout(this.timers[name]); delete this.timers[name]; }
}

async function openMicrophone() {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error("This browser cannot use the microphone here. Open the page in Chrome over https.");
  try {
    return await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
  } catch (error) {
    throw new Error({
      NotAllowedError: "The microphone is blocked. Click the icon to the left of the address bar, allow the microphone, then try again.",
      NotFoundError: "No microphone was found. Plug one in and try again.",
      NotReadableError: "Another app is using the microphone. Close it and try again.",
    }[error.name] ?? `The microphone could not be opened (${error.name}).`);
  }
}
