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

  // Shared look with the DEWALT tag card: same skeleton, spacing, type and
  // chips. Only the accent and the data differ.
  const STYLE = `
  :host { display: block; }
  ha-card {
    container-type: inline-size; box-sizing: border-box; height: 100%;
    padding: var(--ha-space-4, 16px);
    display: flex; flex-direction: column; gap: var(--ha-space-3, 12px);
    font-family: var(--ha-font-family-body, inherit);
    color: var(--primary-text-color);
  }
  .head { display: flex; align-items: center; gap: var(--ha-space-3, 12px); min-width: 0; }
  .icon {
    flex: none; width: 40px; height: 40px; border-radius: 50%;
    display: grid; place-items: center;
    color: var(--tag-accent);
    background: color-mix(in srgb, var(--tag-accent) 16%, transparent);
    transition: color var(--ha-animation-duration-normal, 250ms), background var(--ha-animation-duration-normal, 250ms);
  }
  .away .icon { --tag-accent: var(--disabled-text-color, #9e9e9e); }
  .titles { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .name {
    font-size: var(--ha-font-size-l, 16px); font-weight: var(--ha-font-weight-medium, 500); line-height: 1.3;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .status {
    font-size: var(--ha-font-size-s, 12px); color: var(--secondary-text-color); line-height: 1.4;
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
  }
  .status .room { color: var(--primary-text-color); font-weight: var(--ha-font-weight-medium, 500); }
  .compact .status { -webkit-line-clamp: 1; }
  .foot { display: flex; align-items: center; gap: var(--ha-space-2, 8px); min-width: 0; padding-left: 52px; }
  .head > .chip { flex: none; }
  .chips { flex: 1; min-width: 0; display: flex; flex-wrap: wrap; gap: 6px; }
  .chip {
    display: inline-flex; align-items: center; gap: 4px; height: 28px; box-sizing: border-box;
    padding: 0 10px 0 8px; border-radius: 14px; border: 0; cursor: pointer; white-space: nowrap;
    font-family: inherit; font-size: var(--ha-font-size-s, 12px); font-weight: var(--ha-font-weight-medium, 500);
    font-variant-numeric: tabular-nums;
    color: var(--primary-text-color);
    background: color-mix(in srgb, var(--primary-text-color) 6%, transparent);
  }
  .chip ha-icon { --mdc-icon-size: 16px; color: var(--secondary-text-color); }
  .chip.warn { background: color-mix(in srgb, var(--warning-color, #ffa600) 18%, transparent); }
  .chip.warn ha-icon { color: var(--warning-color, #ffa600); }
  .chip.bad { color: var(--error-color, #db4437); background: color-mix(in srgb, var(--error-color, #db4437) 14%, transparent); }
  .chip.bad ha-icon { color: inherit; }
  .chip.live { background: color-mix(in srgb, var(--tag-accent) 16%, transparent); }
  .chip.live ha-icon { color: var(--tag-accent); }
  .find {
    flex: none; display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    height: 44px; width: 44px; box-sizing: border-box; padding: 0;
    border-radius: 22px; border: 0; cursor: pointer; font-family: inherit;
    font-size: var(--ha-font-size-m, 14px); font-weight: var(--ha-font-weight-medium, 500);
    color: var(--tag-accent); background: color-mix(in srgb, var(--tag-accent) 16%, transparent);
    transition: background var(--ha-animation-duration-fast, 150ms);
  }
  .find .label { display: none; }
  .find:hover:not([disabled]) { background: color-mix(in srgb, var(--tag-accent) 24%, transparent); }
  .find[disabled] { cursor: default; opacity: .55; }
  .find ha-icon { --mdc-icon-size: 20px; }
  .setup {
    flex: none; display: inline-flex; align-items: center; gap: 6px; min-height: 44px; padding: 0 4px;
    border: 0; background: none; cursor: pointer; font-family: inherit; text-align: left;
    font-size: var(--ha-font-size-s, 12px); font-weight: var(--ha-font-weight-medium, 500); color: var(--primary-color);
  }
  .setup ha-icon { --mdc-icon-size: 18px; }
  button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  .note {
    display: flex; align-items: flex-start; gap: 8px;
    font-size: var(--ha-font-size-s, 12px); line-height: 1.45; color: var(--secondary-text-color);
    padding: 8px 12px; border-radius: 8px;
    background: color-mix(in srgb, var(--primary-text-color) 5%, transparent);
  }
  .note ha-icon { --mdc-icon-size: 16px; flex: none; margin-top: 1px; }
  .note.error { color: var(--primary-text-color); background: color-mix(in srgb, var(--error-color, #db4437) 12%, transparent); }
  .note.error ha-icon { color: var(--error-color, #db4437); }
  .stale .chips, .stale .status { opacity: .6; }
  .empty { font-size: var(--ha-font-size-m, 14px); color: var(--secondary-text-color); }
  @media (prefers-reduced-motion: no-preference) {
    .chip.live ha-icon { animation: tag-pulse 1.2s ease-in-out infinite; }
  }
  @keyframes tag-pulse { 50% { opacity: .35; } }
  @container (min-width: 420px) {
    .head .find { width: auto; padding: 0 16px 0 12px; }
    .head .find .label { display: inline; }
  }
  }
  @container (max-width: 300px) {
    .head > .chip { display: none; }
  }
  @container (max-width: 260px) {
    .icon { display: none; }
    .foot { padding-left: 0; }
  }
  `;

  // "near hci0" or a MAC means nothing to people: a local adapter is Home Assistant itself.
  const receiverLabel = function (raw) {
    const text = String(raw || "").replace(/\s*\((?:[0-9A-F]{2}[:-]){5}[0-9A-F]{2}\)\s*$/i, "").trim();
    if (!text || /^hci\d+$/i.test(text) || /^(?:[0-9A-F]{2}[:-]){5}[0-9A-F]{2}$/i.test(text) || /^(core ?bluetooth|bluetooth (adapter|scanner))$/i.test(text)) {
      return "Home Assistant";
    }
    return text;
  }

  // One status line, same words on both tag cards. Returns escaped HTML.
  const whereHtml = function ({ away, room, receiver, heard, since }) {
    const r = room ? `<span class="room">${esc(room)}</span>` : "";
    if (away) {
      if (room) return since ? `Last heard in ${r}, ${esc(since)}` : `Last heard in ${r}`;
      return since ? `Out of range since ${esc(since)}` : "Out of range";
    }
    if (room) return `${r}, heard ${esc(heard)}`;
    const h = `Heard ${esc(heard)}`;
    return receiver ? `${h}, near ${esc(receiverLabel(receiver))}` : h;
  }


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
      return { columns: 12, min_columns: 6 };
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
          <div class="status">No tag picked yet. Add a tag under Settings, Devices and services, then pick it in the card settings.</div></div></div></ha-card>`;
        return;
      }

      if (!Object.keys(ents).length) {
        this._lastHtml = null;
        root.innerHTML = `<style>${STYLE}</style><ha-card style="--tag-accent: var(--error-color, #db4437)">
          <div class="head" style="align-items: flex-start"><div class="icon"><ha-icon icon="mdi:tag-outline"></ha-icon></div>
          <div class="titles"><div class="name" title="${esc(name)}">${esc(name)}</div>
          <div class="status">Not available right now. Check that the tag is still set up under Settings, Devices and services.</div></div></div></ha-card>`;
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
      const room = nearest?.attributes?.room;

      let status;
      if (away) {
        const heard = inRange.attributes?.last_heard || (okVal(lastSeenEnt) && lastSeenEnt.state);
        status = whereHtml({ away: true, room, since: heard ? when(hass, heard) : "" });
      } else if (inRange?.state === "on") {
        // last_heard moves at most every 30 seconds while in range, so allow for that.
        const fresh = seenIso && now - new Date(seenIso).getTime() < 90000;
        const a = fresh ? "just now" : ago(seenIso, now) || "recently";
        status = whereHtml({ room, receiver: proxy, heard: a });
      } else if (inRange?.state === "unavailable") {
        status = "Not available right now. Check the tag under Settings, Devices and services";
      } else {
        status = "Waiting to hear from the tag";
      }
      const statusText = status.replace(/<[^>]*>/g, "");

      const pct = okVal(battery) ? Math.round(Number(battery.state)) : null;
      const batIcon = pct == null ? "mdi:battery-unknown" : pct >= 95 ? "mdi:battery" : pct < 10 ? "mdi:battery-outline" : `mdi:battery-${Math.floor(pct / 10) * 10}`;
      const batCls = pct != null && pct <= 10 ? "bad" : pct != null && pct <= 20 ? "warn" : "";
      const batChip =
        pct == null
          ? ""
          : `<button class="chip ${batCls}" data-more="${esc(ents.battery)}" aria-label="Battery ${pct} percent"><ha-icon icon="${batIcon}"></ha-icon>${pct}%</button>`;

      // Motion entities exist only with the owner key and come from the
      // tag's own counter, read every so often. A read notices that the tag
      // moved since the last read, not when, so the chip says "noticed".
      // Without the key there is no chip at all.
      let motionChip = "";
      if (ents.moving && okVal(lastMotion)) {
        const t = when(hass, lastMotion.state);
        const live = moving?.state === "on";
        const label = live ? "Movement noticed just now" : `Movement noticed ${t}`;
        motionChip = `<button class="chip${live ? " live" : ""}" data-more="${esc(ents.last_motion)}" aria-label="${esc(label)}. The tag moved some time before this check."><ha-icon icon="${live ? "mdi:motion" : "mdi:motion-outline"}"></ha-icon>${esc(live ? "Moved, noticed just now" : `Moved, noticed ${t}`)}</button>`;
      }

      const compact = cfg.layout === "compact";
      const rs = ring?.state;
      const waiting = this._busy || rs === "waiting" || rs === "connecting";
      let findLabel = "Find it";
      let findNote = "";
      if (waiting) {
        findLabel = rs === "connecting" ? "Ringing" : "Waiting";
        findNote =
          rs === "connecting"
            ? "Ringing the tag now."
            : compact
              ? "Waiting to hear the tag."
              : "Waiting for a Bluetooth adapter or proxy that can connect to hear the tag. Gives up after a minute.";
      }
      const msg = !waiting && this._msg ? this._msg : null;
      const findBtn = toneId
        ? `<button class="find" data-find="${esc(toneId)}" ${waiting ? 'disabled aria-busy="true"' : ""} aria-label="${waiting ? esc(findNote) : "Find it. Makes the tag ring."}"><ha-icon icon="${waiting ? "mdi:bell-ring" : "mdi:bell-ring-outline"}"></ha-icon><span class="label">${findLabel}</span></button>`
        : "";
      // Header: battery chip and Find it, like the strap card. The second
      // row only appears when it has something to say.
      const chips = [motionChip].filter(Boolean);
      const foot = !compact && chips.length
        ? `<div class="foot"><div class="chips">${chips.join("")}</div></div>`
        : "";
      const mode = away ? "away" : "live";

      const html = `<style>${STYLE}</style>
        <ha-card class="${mode}${compact ? " compact" : ""}" style="--tag-accent: var(--error-color, #db4437)">
          <div class="head">
            <div class="icon" aria-hidden="true"><ha-icon icon="${away ? "mdi:tag-off-outline" : "mdi:tag-outline"}"></ha-icon></div>
            <div class="titles">
              <div class="name" title="${esc(name)}">${esc(name)}</div>
              <div class="status" role="status" aria-label="${esc(name)}: ${esc(statusText)}">${status}</div>
            </div>
            ${compact ? "" : batChip}${findBtn}
          </div>
          ${foot}
          ${waiting ? `<div class="note" role="status" aria-live="polite"><ha-icon icon="mdi:bell-ring-outline"></ha-icon><span>${esc(findNote)}</span></div>` : ""}
          ${msg ? `<div class="note ${msg.ok ? "" : "error"}" role="status" aria-live="polite"><ha-icon icon="${msg.ok ? "mdi:check-circle-outline" : "mdi:alert-circle-outline"}"></ha-icon><span>${esc(msg.text)}</span></div>` : ""}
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
      description: "Battery, where the tag was last heard, and Find it. Shows when it moved if the owner key is set.",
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
