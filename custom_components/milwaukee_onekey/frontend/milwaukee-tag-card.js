/* ONE-KEY tag card, served by the milwaukee_onekey integration. No build step. */
(() => {
  const DOMAIN = "milwaukee_onekey";
  const TYPE = "milwaukee-tag-card";
  const DEFAULT_TIMEOUT_S = 600;

  const pickEntities = (hass, deviceId) => {
    const out = {};
    if (!hass || !deviceId) return out;
    for (const ent of Object.values(hass.entities || {})) {
      if (ent.device_id !== deviceId || ent.platform !== DOMAIN) continue;
      const key = ent.translation_key;
      if (key) out[key] = ent.entity_id;
    }
    return out;
  };

  const firstDevice = (hass) => {
    for (const ent of Object.values(hass?.entities || {})) {
      if (ent.platform === DOMAIN && ent.device_id) return ent.device_id;
    }
    return undefined;
  };

  const ago = (iso, now) => {
    if (!iso) return null;
    const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
    if (s < 45) return "just now";
    const m = Math.round(s / 60);
    if (m < 60) return `${m} min ago`;
    const h = Math.round(m / 60);
    if (h < 24) return `${h} h ago`;
    const d = Math.round(h / 24);
    return `${d} day${d === 1 ? "" : "s"} ago`;
  };

  const clock = (hass, iso) => {
    if (!iso) return "";
    try {
      return new Date(iso).toLocaleTimeString(hass?.locale?.language || undefined, {
        hour: "numeric",
        minute: "2-digit",
      });
    } catch (_e) {
      return "";
    }
  };

  // Clock time, with the date when it was not today.
  const when = (hass, iso) => {
    if (!iso) return "";
    const d = new Date(iso);
    if (d.toDateString() === new Date().toDateString()) return clock(hass, iso);
    try {
      return d.toLocaleString(hass?.locale?.language || undefined, {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      });
    } catch (_e) {
      return clock(hass, iso);
    }
  };

  const esc = (v) =>
    String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  const STYLE = `
    :host { display: block; }
    ha-card {
      container-type: inline-size;
      padding: 16px;
      display: flex; flex-direction: column; gap: 12px;
      font-family: var(--ha-font-family-body, inherit);
      height: 100%; box-sizing: border-box;
    }
    .head { display: flex; align-items: center; gap: 12px; min-width: 0; }
    .icon {
      flex: none; width: 40px; height: 40px; border-radius: 50%;
      display: grid; place-items: center;
      color: var(--tag-accent);
      background: color-mix(in srgb, var(--tag-accent) 16%, transparent);
      transition: color var(--ha-animation-duration-normal, 250ms), background var(--ha-animation-duration-normal, 250ms);
    }
    .away .icon { --tag-accent: var(--disabled-text-color, #9e9e9e); }
    .titles { flex: 1; min-width: 0; }
    .name {
      font-size: var(--ha-font-size-l, 16px); font-weight: var(--ha-font-weight-medium, 500);
      color: var(--primary-text-color); line-height: 1.3;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    }
    .status { font-size: var(--ha-font-size-s, 12px); color: var(--secondary-text-color); line-height: 1.4; }
    .chip {
      flex: none; display: inline-flex; align-items: center; gap: 4px;
      padding: 4px 10px; border-radius: 999px; border: 0; cursor: pointer;
      font: inherit; font-size: var(--ha-font-size-s, 12px); font-weight: var(--ha-font-weight-medium, 500);
      font-variant-numeric: tabular-nums;
      color: var(--primary-text-color);
      background: color-mix(in srgb, var(--primary-text-color) 6%, transparent);
    }
    .chip ha-icon { --mdc-icon-size: 16px; }
    .chip.low { color: var(--error-color, #db4437); background: color-mix(in srgb, var(--error-color, #db4437) 14%, transparent); }
    .row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; justify-content: space-between; }
    .motion {
      display: inline-flex; align-items: center; gap: 6px; min-height: 36px;
      font-size: var(--ha-font-size-m, 14px); color: var(--secondary-text-color);
      background: none; border: 0; padding: 0; cursor: pointer; font-family: inherit; text-align: left;
    }
    .motion.on { color: var(--primary-text-color); font-weight: var(--ha-font-weight-medium, 500); }
    .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--disabled-text-color, #9e9e9e); flex: none; }
    .motion.on .dot { background: var(--tag-accent); }
    @media (prefers-reduced-motion: no-preference) {
      .motion.on .dot { animation: pulse 1.6s ease-out infinite; }
      @keyframes pulse { 0% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--tag-accent) 55%, transparent); } 100% { box-shadow: 0 0 0 8px transparent; } }
      .find[aria-busy="true"] ha-icon { animation: ring 1s ease-in-out infinite; }
      @keyframes ring { 0%,100% { transform: rotate(0); } 25% { transform: rotate(-12deg); } 75% { transform: rotate(12deg); } }
    }
    .find {
      display: inline-flex; align-items: center; justify-content: center; gap: 6px;
      min-height: 44px; min-width: 44px; padding: 0 16px; border-radius: 22px; border: 0; cursor: pointer;
      font: inherit; font-size: var(--ha-font-size-m, 14px); font-weight: var(--ha-font-weight-medium, 500);
      color: var(--tag-accent);
      background: color-mix(in srgb, var(--tag-accent) 14%, transparent);
      transition: background var(--ha-animation-duration-fast, 150ms);
    }
    .find:hover { background: color-mix(in srgb, var(--tag-accent) 22%, transparent); }
    .find[disabled] { cursor: default; opacity: 0.8; }
    .find ha-icon { --mdc-icon-size: 20px; }
    button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
    .note {
      font-size: var(--ha-font-size-s, 12px); line-height: 1.45; color: var(--secondary-text-color);
      padding: 8px 12px; border-radius: 8px;
      background: color-mix(in srgb, var(--primary-text-color) 5%, transparent);
    }
    .note.bad { color: var(--primary-text-color); background: color-mix(in srgb, var(--warning-color, #ffa600) 16%, transparent); }
    .stale .vals { opacity: 0.6; }
    .unavail { font-size: var(--ha-font-size-m, 14px); color: var(--secondary-text-color); }
    .status.full { margin-top: -4px; }
    .compact .status { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    @container (max-width: 260px) {
      .compact .icon { display: none; }
      .compact .status .long { display: none; }
      .find .label { display: none; }
      .find { padding: 0 12px; }
    }
  `;

  class MilwaukeeTagCard extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._busy = false;
      this._msg = null;
      this._tick = null;
    }

    static getConfigForm() {
      return {
        schema: [
          { name: "device", required: true, selector: { device: { filter: { integration: DOMAIN } } } },
          { name: "name", selector: { text: {} } },
          {
            type: "grid",
            name: "",
            schema: [
              {
                name: "find_tone",
                selector: {
                  select: {
                    mode: "dropdown",
                    options: [
                      { value: "1", label: "Tone 1" },
                      { value: "2", label: "Tone 2" },
                      { value: "3", label: "Tone 3" },
                    ],
                  },
                },
              },
              {
                name: "layout",
                selector: { select: { mode: "dropdown", options: [{ value: "full", label: "Full" }, { value: "compact", label: "Compact" }] } },
              },
            ],
          },
        ],
        computeLabel: (s) =>
          ({ device: "Tag", name: "Name (optional)", find_tone: "Find it sound", layout: "Layout" })[s.name],
        computeHelper: (s) =>
          ({
            device: "Pick one of your ONE-KEY tags.",
            find_tone: "The sound the tag plays when you press Find it.",
          })[s.name],
        assertConfig: (c) => {
          if (!c.device) throw new Error("Pick a tag.");
        },
      };
    }

    static getStubConfig(hass) {
      return { device: firstDevice(hass), find_tone: "1", layout: "full" };
    }

    setConfig(config) {
      if (!config) throw new Error("Pick a tag in the card settings.");
      this._config = { layout: "full", find_tone: "1", ...config };
      this._render();
    }

    set hass(hass) {
      this._hass = hass;
      this._render();
    }

    connectedCallback() {
      this._tick = setInterval(() => this._render(), 30000);
    }

    disconnectedCallback() {
      clearInterval(this._tick);
    }

    getCardSize() {
      return this._config?.layout === "compact" ? 1 : 2;
    }

    getGridOptions() {
      return this._config?.layout === "compact"
        ? { columns: 6, min_columns: 6 }
        : { columns: 12, min_columns: 6 };
    }

    _state(id) {
      return id ? this._hass?.states?.[id] : undefined;
    }

    _moreInfo(entityId) {
      if (!entityId) return;
      this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true }));
    }

    async _find(entityId) {
      if (this._busy || !entityId) return;
      this._busy = true;
      this._msg = null;
      this._render();
      try {
        await this._hass.callService("button", "press", {}, { entity_id: entityId }, false);
        this._msg = { ok: true, text: "The tag rang." };
      } catch (err) {
        this._msg = { ok: false, text: err?.message || "Could not reach the tag. Try again." };
      } finally {
        this._busy = false;
        this._render();
        clearTimeout(this._msgTimer);
        this._msgTimer = setTimeout(() => {
          this._msg = null;
          this._render();
        }, this._msg?.ok ? 8000 : 30000);
      }
    }

    _render() {
      const hass = this._hass;
      const cfg = this._config;
      if (!hass || !cfg) return;
      const root = this.shadowRoot;
      const ents = pickEntities(hass, cfg.device);
      const device = hass.devices?.[cfg.device];
      const name = cfg.name || device?.name_by_user || device?.name || "ONE-KEY tag";
      const now = Date.now();

      if (!cfg.device) {
        this._lastHtml = null;
        root.innerHTML = `<style>${STYLE}</style><ha-card style="--tag-accent: var(--error-color, #db4437)">
          <div class="head" style="align-items: flex-start"><div class="icon"><ha-icon icon="mdi:tag-outline"></ha-icon></div>
          <div class="titles"><div class="name">ONE-KEY tag</div>
          <div class="unavail">No tag picked yet. Add a tag under Settings, Devices and services, then pick it in the card settings.</div></div></div></ha-card>`;
        return;
      }

      if (!Object.keys(ents).length) {
        this._lastHtml = null;
        root.innerHTML = `<style>${STYLE}</style><ha-card style="--tag-accent: var(--error-color, #db4437)">
          <div class="head" style="align-items: flex-start"><div class="icon"><ha-icon icon="mdi:tag-outline"></ha-icon></div>
          <div class="titles"><div class="name" title="${esc(name)}">${esc(name)}</div>
          <div class="unavail">Not available right now. Check that the tag is still set up under Settings, Devices and services.</div></div></div></ha-card>`;
        return;
      }

      const battery = this._state(ents.battery);
      const inRange = this._state(ents.in_range);
      const moving = this._state(ents.moving);
      const lastMotion = this._state(ents.last_motion);
      const lastSeenEnt = this._state(ents.last_seen);
      const nearest = this._state(ents.nearest_scanner);
      const ring = this._state(ents.ring_status);
      const toneId = ents[`ring_tone_${cfg.find_tone || "1"}`] || ents.ring_tone_1;

      const okVal = (s) => s && !["unknown", "unavailable", ""].includes(s.state);
      const away = inRange?.state === "off";
      // last_seen is off by default for most users, so fall back to when range or the proxy last changed.
      const seenIso =
        (okVal(lastSeenEnt) && lastSeenEnt.state) ||
        inRange?.attributes?.last_heard ||
        (inRange?.state === "on" ? (nearest?.last_updated || inRange?.last_changed) : inRange?.last_changed);
      const proxy = okVal(nearest) ? nearest.state : null;

      let status;
      if (away) {
        const heard = inRange.attributes?.last_heard || (okVal(lastSeenEnt) && lastSeenEnt.state);
        status = heard ? `Out of range. Last heard ${when(hass, heard)}` : "Out of range";
      } else if (inRange?.state === "on") {
        // last_heard moves at most every 30 seconds while in range, so allow for that.
        const fresh = seenIso && now - new Date(seenIso).getTime() < 90000;
        const a = fresh ? "just now" : ago(seenIso, now);
        const seen = a === "just now" ? "Heard just now" : a ? `Heard ${a}` : "Heard recently";
        status = proxy ? `${seen}, near ${esc(proxy)}` : seen;
        if (a && a !== "just now") status += ". Resting, checks in about once a minute";
      } else if (inRange?.state === "unavailable") {
        status = "Not available right now. Check the tag under Settings, Devices and services";
      } else {
        status = "Waiting to hear from the tag";
      }

      const pct = okVal(battery) ? Math.round(Number(battery.state)) : null;
      const batIcon = pct == null ? "mdi:battery-unknown" : pct >= 95 ? "mdi:battery" : pct < 10 ? "mdi:battery-outline" : `mdi:battery-${Math.floor(pct / 10) * 10}`;
      const batChip =
        pct == null
          ? ""
          : `<button class="chip ${pct <= 15 ? "low" : ""}" data-more="${esc(ents.battery)}" aria-label="Battery ${pct} percent"><ha-icon icon="${batIcon}"></ha-icon>${pct}%</button>`;

      const isMoving = moving?.state === "on";
      const motionText = isMoving
        ? "Moving now"
        : okVal(lastMotion)
          ? `Last moved ${ago(lastMotion.state, now) === "just now" ? "just now" : clock(hass, lastMotion.state) + (now - new Date(lastMotion.state) > 86400000 ? `, ${ago(lastMotion.state, now)}` : "")}`
          : "No motion seen yet";

      const compactMode = cfg.layout === "compact";
      const rs = ring?.state;
      const waiting = this._busy || rs === "waiting" || rs === "connecting";
      let findLabel = "Find it";
      let findNote = "";
      if (waiting) {
        findLabel = rs === "connecting" ? "Ringing" : "Waiting";
        findNote =
          rs === "connecting"
            ? "Ringing the tag now."
            : compactMode
              ? "Waiting for the tag to check in."
              : "Waiting for the tag to check in. A resting tag can take up to a minute and a half. Shaking it wakes it at once.";
      }
      const msg = !waiting && this._msg ? this._msg : null;

      const compact = cfg.layout === "compact";
      // On a narrow compact card only the first part shows, so lead with being away.
      const compactStatus = away
        ? `Out of range<span class="long">${status.slice("Out of range".length)}${pct != null ? `. ${pct}% battery` : ""}</span>`
        : `${pct != null ? `${pct}% battery` : ""}<span class="long">${pct != null ? ". " : ""}${status}</span>`;
      const findBtn = toneId
        ? `<button class="find" data-find="${esc(toneId)}" ${waiting ? 'disabled aria-busy="true"' : ""} aria-label="${waiting ? esc(findNote) : "Find it. Makes the tag ring."}">
            <ha-icon icon="${waiting ? "mdi:bell-ring" : "mdi:bell-ring-outline"}"></ha-icon><span class="label">${findLabel}</span></button>`
        : "";

      const html = `<style>${STYLE}</style>
        <ha-card class="${away ? "away" : ""} ${compact ? "compact" : ""}" style="--tag-accent: var(--error-color, #db4437)">
          <div class="head">
            <div class="icon" aria-hidden="true"><ha-icon icon="${away ? "mdi:tag-off-outline" : "mdi:tag-outline"}"></ha-icon></div>
            <div class="titles">
              <div class="name" title="${esc(name)}">${esc(name)}</div>
              ${compact ? `<div class="status">${compactStatus}</div>` : ""}
            </div>
            ${compact ? findBtn : batChip}
          </div>
          ${compact ? "" : `<div class="status full">${status}</div>`}
          ${
            compact
              ? ""
              : `<div class="row vals">
                  <button class="motion ${isMoving ? "on" : ""}" data-more="${esc(isMoving ? ents.moving : ents.last_motion || ents.moving)}"><span class="dot" aria-hidden="true"></span>${esc(motionText)}</button>
                  ${findBtn}
                </div>`
          }
          ${waiting ? `<div class="note" role="status" aria-live="polite">${esc(findNote)}</div>` : ""}
          ${msg ? `<div class="note ${msg.ok ? "" : "bad"}" role="status" aria-live="polite">${esc(msg.text)}</div>` : ""}
        </ha-card>`;
      // Only touch the DOM when something visible changed, so keyboard focus survives updates.
      if (html === this._lastHtml) return;
      const hadFocus = root.activeElement?.dataset?.find ? "find" : null;
      this._lastHtml = html;
      root.innerHTML = html;
      if (hadFocus) root.querySelector("[data-find]")?.focus();

      root.querySelectorAll("[data-more]").forEach((el) => el.addEventListener("click", () => this._moreInfo(el.dataset.more)));
      const fb = root.querySelector("[data-find]");
      if (fb) fb.addEventListener("click", () => this._find(fb.dataset.find));
    }
  }

  if (!customElements.get(TYPE)) customElements.define(TYPE, MilwaukeeTagCard);

  window.customCards = window.customCards || [];
  if (!window.customCards.some((c) => c.type === TYPE)) {
    window.customCards.push({
      type: TYPE,
      name: "ONE-KEY tag",
      description: "Battery, motion, where the tag was last heard, and Find it.",
      preview: true,
      documentationURL: "https://github.com/ciaran-png/ha-milwaukee-onekey",
      getEntitySuggestion: (hass, entityId) => {
        const ent = hass?.entities?.[entityId];
        if (!ent || ent.platform !== DOMAIN || !ent.device_id) return null;
        return { config: { type: `custom:${TYPE}`, device: ent.device_id, find_tone: "1", layout: "full" } };
      },
    });
  }
})();
