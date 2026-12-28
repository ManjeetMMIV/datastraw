// The voice control panel. Settings are kept in this browser, so one visitor cannot change another's calls.
const KEY = "aria-settings";

export class Panel {
  constructor(form, config, onChange) {
    this.form = form;
    this.config = config;
    this.onChange = onChange;
    this.fill("tone", config.tones);
    this.fill("language", config.languages);
    this.fill("reply_length", config.lengths);
    this.fillVoices(config.voices);
    form.custom_instructions.maxLength = config.max_custom_chars;

    this.write({ ...config.defaults, ...this.load() });
    form.addEventListener("input", () => this.changed());
    form.addEventListener("submit", (event) => event.preventDefault());
    form.querySelector("[data-reset]").addEventListener("click", () => { this.write(config.defaults); this.changed(); });
  }

  load() {
    try { return JSON.parse(localStorage.getItem(KEY)) ?? {}; } catch { return {}; }
  }

  read() {
    const data = new FormData(this.form);
    return { speed: Number(data.get("speed")), tone: data.get("tone"), voice: data.get("voice"), language: data.get("language"),
             reply_length: data.get("reply_length"), custom_instructions: data.get("custom_instructions") };
  }

  write(settings) {
    for (const [name, value] of Object.entries(settings)) {
      const field = this.form.elements[name];
      if (!field) continue;
      field.value = value;
      // A saved value that no longer exists would leave nothing selected.
      if (field instanceof RadioNodeList && !field.value) field.value = this.config.defaults[name];
    }
    this.showNumbers();
  }

  changed() {
    this.showNumbers();
    localStorage.setItem(KEY, JSON.stringify(this.read()));
    clearTimeout(this.timer);     // wait until the slider or typing settles
    this.timer = setTimeout(() => this.onChange(this.read()), 400);
  }

  showNumbers() {
    this.form.querySelector("[data-speed]").textContent = `${Number(this.form.speed.value).toFixed(2)}x`;
    this.form.querySelector("[data-count]").textContent = `${this.form.custom_instructions.value.length} / ${this.config.max_custom_chars}`;
  }

  fill(name, options) {
    this.form.querySelector(`[data-options="${name}"]`).replaceChildren(...options.map((option) => {
      const label = document.createElement("label");
      const input = Object.assign(document.createElement("input"), { type: "radio", name, value: option });
      const text = Object.assign(document.createElement("span"), { textContent: option });
      label.append(input, text);
      return label;
    }));
  }

  fillVoices(voices) {
    this.form.querySelector('[data-options="voice"]').replaceChildren(...Object.entries(voices).map(([id, description]) => {
      const row = Object.assign(document.createElement("div"), { className: "voice" });
      const label = document.createElement("label");
      label.append(Object.assign(document.createElement("input"), { type: "radio", name: "voice", value: id }),
                   Object.assign(document.createElement("span"), { textContent: description }));
      const button = Object.assign(document.createElement("button"), { type: "button", className: "ghost small", textContent: "Preview" });
      button.setAttribute("aria-label", `Preview ${description}`);
      button.addEventListener("click", () => this.preview(id, button));
      row.append(label, button);
      return row;
    }));
  }

  // Previews are recorded files, so playing them is free.
  preview(id, button) {
    const same = this.playing?.button === button;
    this.stopPreview();
    if (same) return;
    const audio = new Audio(`/previews/${id}.wav`);
    this.playing = { audio, button };
    button.textContent = "Stop";
    audio.onended = () => this.stopPreview();
    audio.play().catch(() => { this.stopPreview(); button.textContent = "Unavailable"; });
  }

  stopPreview() {
    if (!this.playing) return;
    this.playing.audio.pause();
    this.playing.button.textContent = "Preview";
    this.playing = null;
  }
}
