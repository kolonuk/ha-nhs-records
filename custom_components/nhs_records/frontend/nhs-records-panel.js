// Sidebar page for NHS Records. Plain JavaScript, no build step. Everything shown comes from the
// sensors this integration creates, so it needs no extra permissions or API calls.
const SECTIONS = [
  ["actions", "To do"],
  ["ai_review", "AI review"],
  ["appointments", "Appointments"],
  ["messages", "Messages"],
  ["bmi_record", "Body measurements (GP record)"],
  ["test_results", "Test results"],
  ["test_values", "Test values (with earlier readings)"],
  ["documents", "Documents and letters"],
  ["letters", "DrDoctor"],
  ["prescriptions", "Repeat prescriptions"],
  ["medicines", "Current medicines"],
];

function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k === "class") el.className = v;
    else el.setAttribute(k, v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(typeof c === "string" ? document.createTextNode(c) : c);  // text nodes only: never HTML
  }
  return el;
}

class NhsRecordsPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._signature = "";
  }

  set hass(hass) {
    this._hass = hass;
    const sig = this._nhsEntities().map(([id, s]) => `${id}@${s.last_updated}`).join("|");
    if (sig !== this._signature) {
      this._signature = sig;
      this._render();
    }
  }
  set narrow(_) {}
  set route(_) {}
  set panel(_) {}

  _nhsEntities() {
    const registry = this._hass.entities || {};
    return Object.entries(this._hass.states).filter(([id]) => registry[id] && registry[id].platform === "nhs_records");
  }

  _people() {
    const registry = this._hass.entities;
    const people = new Map();
    for (const [id, state] of this._nhsEntities()) {
      const deviceId = registry[id].device_id || id;
      const device = (this._hass.devices || {})[deviceId];
      if (!people.has(deviceId)) people.set(deviceId, { name: device ? device.name_by_user || device.name : "NHS", kinds: {} });
      const kind = state.attributes.kind;
      if (kind) people.get(deviceId).kinds[kind] = state;
    }
    return [...people.values()].sort((a, b) => a.name.localeCompare(b.name));
  }

  _date(value, withTime) {
    if (!value) return "";
    const d = new Date(value);
    if (isNaN(d)) return String(value);
    const lang = (this._hass.locale && this._hass.locale.language) || undefined;
    const opts = withTime ? { dateStyle: "medium", timeStyle: "short" } : { dateStyle: "medium" };
    return d.toLocaleString(lang, opts);
  }

  _promptPreview(entityId) {
    const show = h("button", { class: "ai" }, "Check what is sent to the AI");
    show.addEventListener("click", async () => {
      show.setAttribute("disabled", "");
      try {
        const { response: r } = await this._hass.callWS({
          type: "call_service", domain: "nhs_records", service: "preview_ai_prompt",
          service_data: { entity_id: entityId }, return_response: true });
        show.replaceWith(h("div", {},
          h("h3", {}, "Worth checking"), this._list(r.issues.map((x) => h("li", {}, x)), "No problems found."),
          h("div", { class: "updated" }, `Uses ${r.record_characters} of ${r.record_limit} characters, set by the AI's context window (${r.context_tokens} tokens).`),
          h("details", {}, h("summary", {}, "The full text sent to the AI"), h("pre", {}, r.prompt))));
      } catch (err) {
        show.replaceWith(h("p", {}, `Could not show it: ${err.message || err}`));
      }
    });
    return show;
  }

  _age(value) {
    const days = Math.floor((Date.now() - new Date(value)) / 86400000);
    return days >= 2 ? ` (${days} days ago)` : "";
  }

  _list(rows, empty) {
    return rows.length ? h("ul", {}, rows) : h("p", { class: "empty" }, empty);
  }

  _appointment(a) {
    const note = a.source === "reminder" ? " [cancelled: no longer in your NHS App appointments]"
      : a.status && a.status !== "fulfilled" && a.status !== "booked" ? ` [${a.status}]` : "";
    const where = [a.session && a.source === "hospital" ? a.session : null, a.location].filter(Boolean).join(", ");
    return h("li", {}, h("b", {}, this._date(a.start, true)), " ", a.title || "Appointment", where ? ` (${where})` : "", note);
  }

  _section(kind, state, person) {
    const a = state.attributes;
    switch (kind) {
      case "bmi_record": {
        const v = (st, unit, dp) => (st && !isNaN(Number(st.state)) ? `${Number(st.state).toFixed(dp)} ${unit}` : null);
        const bp = person.kinds.bp_record && person.kinds.bp_record.state.includes("/") ? `Blood pressure ${person.kinds.bp_record.state} mmHg` : null;
        const parts = [bp, v(person.kinds.height, "cm", 0) && `Height ${v(person.kinds.height, "cm", 0)}`,
                       v(person.kinds.weight_record, "kg", 1) && `Weight ${v(person.kinds.weight_record, "kg", 1)}`,
                       v(state, "", 1) && `BMI ${v(state, "", 1)}`].filter(Boolean);
        return parts.length ? [h("p", {}, parts.join("  |  ")),
          a.recorded ? h("div", { class: "updated" }, `Last recorded ${this._date(a.recorded)}`) : null] : h("p", { class: "empty" }, "No measurements recorded.");
      }
      case "test_values": {
        const row = (x) => h("li", {}, h("b", {}, x.name), ` ${x.value} ${x.unit || ""}`,
          x.range ? ` [${x.range}]` : "", x.flag ? h("b", {}, ` ${x.flag.toUpperCase()}`) : "",
          h("span", { class: "updated" }, ` (${this._date(x.date)}${(x.previous || []).length ? ", earlier " + x.previous.slice(0, 3).map((p) => p.value).join(", ") : ""})`));
        const items = a.items || [];
        const odd = items.filter((x) => x.flag), rest = items.filter((x) => !x.flag);
        return [h("h3", {}, "Out of range"), this._list(odd.map(row), "Nothing is outside its reference range."),
          rest.length ? h("details", {}, h("summary", {}, `Everything else (${rest.length})`), h("ul", {}, rest.map(row))) : null];
      }
      case "ai_review": {
        if (!a.enabled) return h("p", { class: "empty" }, "Off. Choose an AI helper under Configure on the integration to turn this on.");
        const press = h("button", { class: "ai" }, a.busy ? "Working..." : "Review my record");
        const button = person.kinds.ai_review_button;  // missing while it is unavailable
        if (a.busy || !button) press.setAttribute("disabled", "");
        press.addEventListener("click", () => this._hass.callService("button", "press", { entity_id: button.entity_id }));
        return [
          a.text ? h("pre", { class: "review" }, a.text) : h("p", { class: "empty" }, "No review written yet."),
          a.error ? h("p", {}, h("b", {}, a.text ? "The latest review failed, so this is an earlier one. " : ""), a.error) : null,
          a.written ? h("div", { class: "updated" }, `Written ${this._date(a.written, true)}${this._age(a.written)}. AI can make mistakes; it is not medical advice.`) : null,
          (a.sensors_without_a_value || []).length ? h("div", { class: "updated" }, `Left out because they had no value: ${a.sensors_without_a_value.join(", ")}.`) : null,
          (a.sensors_without_room || []).length ? h("div", { class: "updated" }, `Left out because the AI had no room for them: ${a.sensors_without_room.join(", ")}.`) : null,
          press, " ", this._promptPreview(state.entity_id),
        ];
      }
      case "actions":
        return this._list((a.items || []).map((x) => h("li", {}, x.summary)), "Nothing needs doing.");
      case "messages": {
        const items = a.items || [];
        const unread = items.filter((m) => !m.read);
        const mark = (btn, ids) => {
          btn.setAttribute("disabled", "");
          btn.textContent = "Marking...";
          this._hass.callService("nhs_records", "mark_message_read", ids ? { entity_id: state.entity_id, message_id: ids } : { entity_id: state.entity_id });
        };
        let all = null;
        if (unread.length) {
          all = h("button", { class: "ai" }, `Mark ${unread.length} as read`);
          all.addEventListener("click", () => mark(all));
        }
        return [all, this._list(items.map((m) => {
          let one = null;
          if (!m.read) {
            one = h("button", { class: "ai" }, "Mark as read");
            one.addEventListener("click", () => mark(one, m.id));
          }
          return h("li", {}, h("details", {},
            h("summary", {}, m.read ? "" : h("b", {}, "NEW "), h("b", {}, this._date(m.date)), " ", m.sender || "Message"),
            h("pre", {}, m.body || ""), one));
        }), "No messages.")];
      }
      case "appointments":
        return [
          h("h3", {}, "Upcoming"),
          this._list((a.upcoming || []).map((x) => this._appointment(x)), "No upcoming appointments."),
          h("h3", {}, "Recent"),
          this._list((a.past || []).slice(0, 5).map((x) => this._appointment(x)), "No recent appointments."),
        ];
      case "test_results":
        return this._list((a.items || []).map((r) =>
          h("li", {}, h("details", {},
            h("summary", {}, h("b", {}, this._date(r.date)), " ", r.description || "Test result"),
            h("pre", {}, r.detail || "No detail available.")))), "No test results.");
      case "prescriptions":
        return this._list((a.items || []).map((c) =>
          h("li", {}, h("b", {}, c.name || "Medicine"), c.status ? ` [${c.status}${c.last_issued ? " " + this._date(c.last_issued) : ""}]` : "",
            c.details ? ` - ${c.details}` : "", c.next_issue ? ` (next issue ${this._date(c.next_issue)})` : "")), "No repeat prescriptions.");
      case "medicines":
        return [
          this._list((a.items || []).map((m) => h("li", {}, m.name, (m.details || []).length ? ` - ${m.details.join(", ")}` : "",
            h("span", { class: "updated" }, ` (${m.type === "course" ? "one-off course" : "repeat"}, prescribed ${this._date(m.date)})`))), "No current medicines."),
          (a.past || []).length ? h("details", {}, h("summary", {}, `Finished or stopped medicines (${a.past.length})`),
            h("ul", {}, a.past.map((m) => h("li", {}, m.name, h("span", { class: "updated" }, ` (prescribed ${this._date(m.date)})`))))) : null,
        ];
      case "documents":
        return this._list((a.items || []).slice(0, 30).map((d) => {
          const title = [h("b", {}, this._date(d.date)), " ", d.name];
          if (d.text) return h("li", {}, h("details", {}, h("summary", {}, title, d.ocr ? " (read from a scan)" : ""),
            d.ocr ? h("div", { class: "updated" }, "Read by AI from a scan, so it may contain mistakes.") : null, h("pre", {}, d.text)));
          const why = d.kind === "pdf" || d.kind === "png" || d.kind === "jpg" || d.kind === "jpeg" ? " (a scan or image: can't be shown as text here)" : "";
          return h("li", {}, title, why);
        }), "No documents.");
      case "letters":
        return [
          a.error ? h("p", {}, h("b", {}, "Could not refresh: "), a.error) : null,
          a.error && !(a.items || []).length ? null : this._list((a.items || []).map((d) => {
            const title = [h("b", {}, this._date(d.date)), " ", d.name, d.hospital ? ` (${d.hospital})` : ""];
            return h("li", {}, d.text ? h("details", {}, h("summary", {}, title, d.ocr ? " (read from a scan)" : ""),
              d.ocr ? h("div", { class: "updated" }, "Read by AI from a scan, so it may contain mistakes.") : null, h("pre", {}, d.text))
              : [title, " (can't be shown as text here)"]);
          }), "No letters."),
        ];
      default:
        return null;
    }
  }

  _render() {
    const style = h("style", {}, `
      :host { display: block; padding: 16px; color: var(--primary-text-color); background: var(--primary-background-color); min-height: 100%; box-sizing: border-box; }
      .bar { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
      .bar ha-menu-button { --mdc-icon-button-size: 40px; }
      h1 { font-size: 24px; font-weight: 400; margin: 0; }
      .person { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px);
                box-shadow: var(--ha-card-box-shadow, none); border: 1px solid var(--divider-color); padding: 16px; margin: 0 auto 16px; max-width: 900px; }
      .person > h2 { margin: 0 0 8px; font-size: 20px; font-weight: 500; }
      h3 { margin: 16px 0 4px; font-size: 15px; font-weight: 500; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: .04em; }
      ul { margin: 4px 0; padding-left: 20px; } li { margin: 4px 0; }
      pre { white-space: pre-wrap; margin: 6px 0 6px 12px; font-family: inherit; color: var(--secondary-text-color); }
      summary { cursor: pointer; } .empty { color: var(--secondary-text-color); margin: 4px 0; }
      .updated { color: var(--secondary-text-color); font-size: 12px; margin-top: 8px; }
      pre.review { color: var(--primary-text-color); margin: 6px 0; }
      button.ai { margin-top: 8px; padding: 8px 16px; border: none; border-radius: 8px; background: var(--primary-color); color: var(--text-primary-color, #fff); cursor: pointer; font: inherit; }
      button.ai[disabled] { opacity: .5; cursor: default; }
    `);
    const people = this._people();
    const root = h("div", {},
      h("div", { class: "bar" }, h("h1", {}, "NHS")),
      people.length ? people.map((p) => {
        const updated = (p.kinds.test_results || {}).attributes ? p.kinds.test_results.attributes.updated : null;
        return h("div", { class: "person" },
          h("h2", {}, p.name),
          SECTIONS.map(([kind, title]) => p.kinds[kind] ? [h("h3", {}, title), this._section(kind, p.kinds[kind], p)] : null),
          updated ? h("div", { class: "updated" }, `Updated ${this._date(updated, true)}`) : null);
      }) : h("p", { class: "empty" }, "No NHS records yet. Add the NHS Records integration under Settings, Devices & services."));
    this.shadowRoot.replaceChildren(style, root);
  }
}

customElements.define("nhs-records-panel", NhsRecordsPanel);
