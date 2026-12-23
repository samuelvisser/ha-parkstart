/**
 * ParkStart: the guest parking page in the sidebar.
 *
 * Guests are the plates saved in ParkStart itself, so adding or removing one
 * here changes the ParkStart account too. Each guest can park now, stop, and
 * get an arrival device. Schedules are events in a Home Assistant calendar:
 * the event title names the guest, and the page writes them with Home
 * Assistant's own calendar commands. Each schedule's next visit can be skipped.
 *
 * One websocket subscription (parkstart/subscribe) pushes a fresh overview
 * after every change. Plain web component, no build step.
 */

const TEXT = {
  en: {
    title: "ParkStart",
    balance: "Balance",
    costMonth: "Cost this month",
    portal: "Open ParkStart",
    guests: "Guests",
    parkedNow: "Parked now",
    otherGuests: "Other guests",
    noOtherGuests: "Every guest is parked.",
    addHomekit: "Add to HomeKit",
    inHomekit: "In HomeKit",
    removeHomekit: "Remove from HomeKit",
    removeHomekitConfirm: "Take {name} off the HomeKit bridge {bridge}?",
    noGuests: "No guests yet. Add one below; it is saved in ParkStart too.",
    parkedUntil: "Parked until {time}",
    notParked: "Not parked",
    startsIn: "Parking starts in {seconds} s",
    stopsIn: "Left · parking stops in {time}",
    undo: "Undo",
    planned: "Planned {time}",
    park: "Park",
    parkUntil: "until",
    stop: "Stop",
    settings: "Arrival",
    remove: "Remove",
    removeConfirm: "Remove {name} ({plate}) from ParkStart?",
    addGuest: "Add guest",
    plate: "Licence plate",
    name: "Name",
    add: "Add",
    arrivalDevice: "Arrival devices",
    multipleHelp: "Pick one or more, for example the phones of everyone who comes in this car. Pick none to turn arrival off.",
    arrivalHelp:
      "Pick devices that are home when the guest is, such as the guest's phone on your Wi-Fi, and what each one does:",
    arrivalMode: "What this device does",
    modeStartAndStop: "Starts and stops parking",
    modeStopOnly: "Only stops parking",
    modeStartAndStopHelp:
      "parking starts when it comes home, and stops once all of the guest's devices have been away for the delay below. Parking started any other way is never stopped by it.",
    modeStopOnlyHelp:
      "for someone who doesn't always come by car. Arriving starts nothing, but if it leaves while the car is parked, the parking stops once all of the guest's devices have been away for the delay below, however it was started.",
    none: "None",
    onWifi: "On your Wi-Fi now (newest first)",
    onNetwork: "On your network now (newest first)",
    newDevices: "New on your network, switched off (picking one switches it on)",
    switchedOff: "Switched off in Home Assistant, may be offline (picking one switches it on)",
    added: "added {time}",
    refreshList: "Refresh list",
    allDevices: "Everything else",
    selected: "Picked",
    search: "Search by name or Wi-Fi address",
    joined: "joined {time}",
    leaveDelay: "Stop after leaving (minutes)",
    save: "Save",
    cancel: "Cancel",
    schedules: "Schedules",
    history: "History",
    noHistory: "No past parking yet. Sessions show up here once they have ended.",
    showMore: "Show more",
    monthTotal: "{month} · {total}",
    noSchedules: "No schedules yet.",
    noCalendar:
      "Schedules are kept in a Home Assistant calendar. Create one to start, or pick an existing calendar in the integration's options.",
    createCalendar: "Create schedule calendar",
    nextVisit: "Next visit {time}",
    skipped: "Next visit skipped",
    nextOn: "Next visit on",
    deleteSchedule: "Delete",
    deleteConfirm: "Delete the schedule {name} and all its visits?",
    addSchedule: "Add schedule",
    guest: "Guest",
    firstDate: "First visit",
    from: "From",
    until: "Until",
    repeat: "Repeat",
    once: "Once",
    weekly: "Every week",
    every2: "Every 2 weeks",
    every3: "Every 3 weeks",
    every4: "Every 4 weeks",
    monthly: "Every month",
    everyNWeeks: "every {n} weeks on {day}",
    everyWeek: "every {day}",
    everyMonth: "every month",
    oneOff: "once",
    calendar: "Calendar",
    unknownGuest: "No guest called {name}: parking can't start",
    updateFailed: "ParkStart could not be reached at the last update.",
    loading: "Loading…",
  },
  nl: {
    title: "ParkStart",
    balance: "Saldo",
    costMonth: "Kosten deze maand",
    portal: "ParkStart openen",
    guests: "Gasten",
    parkedNow: "Nu geparkeerd",
    otherGuests: "Andere gasten",
    noOtherGuests: "Alle gasten staan geparkeerd.",
    addHomekit: "Naar HomeKit",
    inHomekit: "In HomeKit",
    removeHomekit: "Uit HomeKit halen",
    removeHomekitConfirm: "{name} van de HomeKit-bridge {bridge} halen?",
    noGuests: "Nog geen gasten. Voeg er hieronder een toe; die wordt ook in ParkStart opgeslagen.",
    parkedUntil: "Geparkeerd tot {time}",
    notParked: "Niet geparkeerd",
    startsIn: "Parkeren start over {seconds} s",
    stopsIn: "Vertrokken · parkeren stopt over {time}",
    undo: "Ongedaan maken",
    planned: "Gepland {time}",
    park: "Parkeren",
    parkUntil: "tot",
    stop: "Stoppen",
    settings: "Aankomst",
    remove: "Verwijderen",
    removeConfirm: "{name} ({plate}) uit ParkStart verwijderen?",
    addGuest: "Gast toevoegen",
    plate: "Kenteken",
    name: "Naam",
    add: "Toevoegen",
    arrivalDevice: "Aankomstapparaten",
    multipleHelp: "Kies er één of meer, bijvoorbeeld de telefoons van iedereen die met deze auto komt. Kies er geen om aankomst uit te zetten.",
    arrivalHelp:
      "Kies apparaten die thuis zijn als de gast er is, zoals de telefoon van de gast op je wifi, en wat elk ervan doet:",
    arrivalMode: "Wat dit apparaat doet",
    modeStartAndStop: "Start en stopt parkeren",
    modeStopOnly: "Stopt parkeren alleen",
    modeStartAndStopHelp:
      "parkeren start zodra het thuiskomt, en stopt als alle apparaten van de gast de vertraging hieronder weg zijn. Parkeren dat op een andere manier startte wordt hierdoor nooit gestopt.",
    modeStopOnlyHelp:
      "voor iemand die niet altijd met de auto komt. Aankomst start niets, maar vertrekt het terwijl de auto geparkeerd staat, dan stopt het parkeren als alle apparaten van de gast de vertraging hieronder weg zijn, hoe het ook gestart is.",
    none: "Geen",
    onWifi: "Nu op je wifi (nieuwste eerst)",
    onNetwork: "Nu op je netwerk (nieuwste eerst)",
    newDevices: "Nieuw op je netwerk, uitgeschakeld (aanvinken schakelt het in)",
    switchedOff: "Uitgeschakeld in Home Assistant, mogelijk offline (aanvinken schakelt het in)",
    added: "toegevoegd {time}",
    refreshList: "Lijst vernieuwen",
    allDevices: "Overige",
    selected: "Gekozen",
    search: "Zoek op naam of wifi-adres",
    joined: "verbonden {time}",
    leaveDelay: "Stoppen na vertrek (minuten)",
    save: "Opslaan",
    cancel: "Annuleren",
    schedules: "Schema's",
    history: "Geschiedenis",
    noHistory: "Nog geen eerdere parkeersessies. Sessies verschijnen hier zodra ze zijn afgelopen.",
    showMore: "Meer tonen",
    monthTotal: "{month} · {total}",
    noSchedules: "Nog geen schema's.",
    noCalendar:
      "Schema's staan in een Home Assistant-agenda. Maak er een aan om te beginnen, of kies een bestaande agenda in de opties van de integratie.",
    createCalendar: "Agenda voor schema's maken",
    nextVisit: "Volgend bezoek {time}",
    skipped: "Volgend bezoek overgeslagen",
    nextOn: "Volgend bezoek aan",
    deleteSchedule: "Verwijderen",
    deleteConfirm: "Het schema {name} met al zijn bezoeken verwijderen?",
    addSchedule: "Schema toevoegen",
    guest: "Gast",
    firstDate: "Eerste bezoek",
    from: "Van",
    until: "Tot",
    repeat: "Herhalen",
    once: "Eenmalig",
    weekly: "Elke week",
    every2: "Elke 2 weken",
    every3: "Elke 3 weken",
    every4: "Elke 4 weken",
    monthly: "Elke maand",
    everyNWeeks: "elke {n} weken op {day}",
    everyWeek: "elke {day}",
    everyMonth: "elke maand",
    oneOff: "eenmalig",
    calendar: "Agenda",
    unknownGuest: "Geen gast met de naam {name}: parkeren kan niet starten",
    updateFailed: "ParkStart was bij de laatste update niet bereikbaar.",
    loading: "Laden…",
  },
};

const REPEATS = {
  once: null,
  weekly: "FREQ=WEEKLY",
  every2: "FREQ=WEEKLY;INTERVAL=2",
  every3: "FREQ=WEEKLY;INTERVAL=3",
  every4: "FREQ=WEEKLY;INTERVAL=4",
  monthly: "FREQ=MONTHLY",
};
// How many past sessions the page shows at first, and adds per "Show more".
const HISTORY_PAGE = 20;
// States in which an arrival device counts as home (as in arrival.py).
const ARRIVED_STATES = new Set(["home", "on"]);

const RRULE_DAYS = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"];

const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );

const pad = (n) => String(n).padStart(2, "0");

class ParkStartPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._overview = null;
    this._open = {}; // which guest has its arrival settings open
    this._historyShown = {}; // account -> how many past sessions the page shows
    this._error = null;
    this._busy = false;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) this._subscribe();
  }

  set narrow(value) {
    this._narrow = value;
  }

  disconnectedCallback() {
    clearInterval(this._ticker);
    this._ticker = null;
    if (this._unsub) {
      this._unsub.then((unsub) => unsub()).catch(() => {});
      this._unsub = null;
    }
  }

  connectedCallback() {
    if (this._hass && !this._unsub) this._subscribe();
    this._render();
  }

  // Count down every start that waits out the undo time. Only the countdown texts
  // change, so forms and fields keep what is typed in them.
  _tick() {
    const counters = this.shadowRoot?.querySelectorAll("[data-countdown]") || [];
    for (const el of counters) el.textContent = this._countdown(el.dataset.countdown, el.dataset.text);
    if (counters.length && !this._ticker) this._ticker = setInterval(() => this._tick(), 1000);
    else if (!counters.length && this._ticker) {
      clearInterval(this._ticker);
      this._ticker = null;
    }
  }

  // text: a TEXT key with {seconds} (whole seconds) and/or {time} (h:mm:ss).
  _countdown(due, text = "startsIn") {
    const seconds = Math.max(0, Math.ceil((new Date(due) - Date.now()) / 1000));
    const [h, m, s] = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60];
    const time = h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
    return this._fmt(text, { seconds, time });
  }

  get _t() {
    const lang = (this._hass?.locale?.language || this._hass?.language || "en").slice(0, 2);
    return TEXT[lang] || TEXT.en;
  }

  _fmt(key, values = {}) {
    return (this._t[key] || TEXT.en[key] || key).replace(/\{(\w+)\}/g, (_, k) => values[k] ?? "");
  }

  _subscribe() {
    this._unsub = this._hass.connection.subscribeMessage(
      (overview) => {
        this._overview = overview;
        this._render();
      },
      { type: "parkstart/subscribe" },
    );
  }

  async _call(message) {
    this._busy = true;
    this._error = null;
    this._render();
    try {
      return await this._hass.callWS(message);
    } catch (err) {
      this._error = err?.message || String(err);
      return undefined;
    } finally {
      this._busy = false;
      this._render();
    }
  }

  // -- formatting ------------------------------------------------------------

  _locale() {
    return this._hass?.locale?.language || this._hass?.language || undefined;
  }

  _time(iso) {
    const date = new Date(iso);
    const now = new Date();
    const sameDay = date.toDateString() === now.toDateString();
    const opts = sameDay
      ? { hour: "2-digit", minute: "2-digit" }
      : { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" };
    return date.toLocaleString(this._locale(), opts);
  }

  _money(value) {
    if (value === null || value === undefined) return "–";
    return new Intl.NumberFormat(this._locale(), { style: "currency", currency: "EUR" }).format(
      value,
    );
  }

  _repeatText(schedule) {
    const rule = schedule.rrule || "";
    if (!rule) return this._t.oneOff;
    const parts = Object.fromEntries(rule.split(";").map((p) => p.split("=")));
    const day = new Date(schedule.start).toLocaleDateString(this._locale(), { weekday: "long" });
    if (parts.FREQ === "WEEKLY") {
      const n = Number(parts.INTERVAL || 1);
      return n === 1 ? this._fmt("everyWeek", { day }) : this._fmt("everyNWeeks", { n, day });
    }
    if (parts.FREQ === "MONTHLY") return this._t.everyMonth;
    return rule;
  }

  // A searchable checkbox list: a native multiple <select> is unusable on phones
  // ("0 items" behind a wheel) and as wide as its longest device name.
  _arrivalOptions(selected = [], modes = {}) {
    const states = this._hass?.states || {};
    // Devices their integration switched off (a router's clients): Home Assistant
    // can't tell whether they are online. Picking one switches it on.
    const added = Object.fromEntries((this._overview?.switched_off_devices || []).map((d) => [d.entity_id, d]));
    const name = (id) => states[id]?.attributes.friendly_name || added[id]?.name || id;
    // The device's Wi-Fi (MAC) address, when the router tells it: shown, and
    // searchable with or without separators, since phones not added to Home
    // Assistant often have no name.
    const mac = (id) => (states[id]?.attributes.mac || added[id]?.mac || "").toLowerCase();
    // Each picked device says what it does; the choice shows once it is picked.
    const mode = (id) =>
      `<select class="pick-mode" data-mode="${esc(id)}" aria-label="${esc(this._t.arrivalMode)}">
        ${["start_and_stop", "stop_only"]
          .map(
            (value) =>
              `<option value="${value}" ${(modes[id] || "start_and_stop") === value ? "selected" : ""}>${esc(
                value === "stop_only" ? this._t.modeStopOnly : this._t.modeStartAndStop,
              )}</option>`,
          )
          .join("")}
      </select>`;
    const option = (id, extra = "") =>
      `<div class="pick" data-search="${esc(
        `${name(id)} ${id} ${mac(id)} ${mac(id).replace(/[^0-9a-f]/g, "")}`.toLowerCase(),
      )}">
        <label>
          <input type="checkbox" name="arrival_entities" value="${esc(id)}" ${selected.includes(id) ? "checked" : ""}>
          <span><span class="pick-name">${esc(name(id))}${esc(extra)}</span>
          <span class="pick-id">${esc([id, mac(id)].filter(Boolean).join(" · "))}</span></span>
        </label>
        ${mode(id)}
      </div>`;
    const ids = Object.keys(states).filter((id) => /^(device_tracker|person|binary_sensor)\./.test(id));
    // The Wi-Fi network a router says a device is on. Wired devices and the
    // network's own equipment have none.
    const network = (id) => states[id]?.attributes.essid || states[id]?.attributes.ssid || "";
    const knowsWifi = ids.some((id) => network(id));
    // Devices on the Wi-Fi now, newest first: a guest who just joined is at the
    // top. Without a router that tells Wi-Fi from wired, every device it sees
    // at home counts. Devices already picked come first of all.
    const online = ids
      .filter(
        (id) =>
          !selected.includes(id) &&
          id.startsWith("device_tracker.") &&
          states[id].state === "home" &&
          states[id].attributes.source_type === "router" &&
          (!knowsWifi || network(id)),
      )
      .sort((a, b) => (states[b].last_changed || "").localeCompare(states[a].last_changed || ""));
    const off = Object.keys(added).filter((id) => !states[id] && !selected.includes(id));
    const fresh = off.filter((id) => added[id].new);
    const older = off.filter((id) => !added[id].new);
    const others = ids
      .filter((id) => !online.includes(id) && !selected.includes(id))
      .sort((a, b) => name(a).localeCompare(name(b)));
    const since = (id) => {
      const changed = states[id].last_changed;
      return [network(id), changed ? this._fmt("joined", { time: this._time(changed) }) : ""]
        .filter(Boolean)
        .map((part) => ` · ${part}`)
        .join("");
    };
    const addedAt = (id) => ` · ${this._fmt("added", { time: this._time(added[id].created_at) })}`;
    const group = (title, items) =>
      items.length ? `<div class="pick-group"><div class="pick-title">${esc(title)}</div>${items.join("")}</div>` : "";
    return [
      group(this._t.selected, selected.map((id) => option(id))),
      group(this._t.newDevices, fresh.map((id) => option(id, addedAt(id)))),
      group(knowsWifi ? this._t.onWifi : this._t.onNetwork, online.map((id) => option(id, since(id)))),
      group(this._t.switchedOff, older.map((id) => option(id, addedAt(id)))),
      group(this._t.allDevices, others.map((id) => option(id))),
    ].join("");
  }

  // Build the device list again (new devices may have joined), keeping what is
  // picked, each device's choice and the search.
  async _refreshDevices(form) {
    try {
      const devices = await this._hass.callWS({ type: "parkstart/devices/switched_off" });
      if (this._overview) this._overview.switched_off_devices = devices;
    } catch (err) {
      // The list is still rebuilt from what Home Assistant shows now.
    }
    const picks = form.querySelector(".picks");
    const selected = [...form.querySelectorAll('input[name="arrival_entities"]:checked')].map((box) => box.value);
    const modes = Object.fromEntries(
      [...form.querySelectorAll("select[data-mode]")].map((select) => [select.dataset.mode, select.value]),
    );
    picks.innerHTML = this._arrivalOptions(selected, modes);
    form.querySelector("input[data-filter]")?.dispatchEvent(new Event("input"));
  }

  // -- rendering -------------------------------------------------------------

  _render() {
    if (!this.shadowRoot) return;
    const t = this._t;
    const accounts = this._overview?.accounts;
    let body;
    if (!accounts) body = `<p class="muted">${esc(t.loading)}</p>`;
    else body = accounts.map((account) => this._renderAccount(account)).join("");
    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <div class="toolbar">
        <ha-menu-button></ha-menu-button>
        <div class="title">${esc(t.title)}</div>
      </div>
      <main>
        ${this._error ? `<div class="error">${esc(this._error)}</div>` : ""}
        ${body}
      </main>`;
    const menu = this.shadowRoot.querySelector("ha-menu-button");
    if (menu) {
      menu.hass = this._hass;
      menu.narrow = this._narrow;
    }
    this._bind();
    this._tick();
  }

  _renderAccount(account) {
    const t = this._t;
    // The server leaves out resident permits (a resident's own car): only guests.
    const guests = account.guests;
    // Parked guests (or about to be) get a section of their own, above the rest.
    // (A server older than the page sends no "parked": fall back on the session.)
    const isParked = (g) => g.parked ?? Boolean(g.session || g.start_pending_until);
    const parked = guests.filter(isParked);
    const others = guests.filter((g) => !isParked(g));
    const balances = account.permits
      .filter((p) => p.balance !== null && p.balance !== undefined)
      .map(
        (p) =>
          `<div class="stat"><span>${esc(t.balance)}${
            account.permits.length > 1 ? ` · ${esc(p.title)}` : ""
          }</span><strong>${this._money(p.balance)}</strong></div>`,
      )
      .join("");
    return `
      <section class="card">
        <div class="stats">
          ${balances}
          <div class="stat"><span>${esc(t.costMonth)}</span><strong>${this._money(
            account.cost_this_month,
          )}</strong></div>
          ${
            account.portal_url
              ? `<a class="portal" href="${esc(account.portal_url)}" target="_blank" rel="noreferrer">${esc(
                  t.portal,
                )}</a>`
              : ""
          }
        </div>
        ${account.last_update_success ? "" : `<div class="error">${esc(t.updateFailed)}</div>`}
      </section>
      ${
        parked.length
          ? `<section class="card parked">
        <h2>${esc(t.parkedNow)}</h2>
        ${parked.map((g) => this._renderGuest(account, g)).join("")}
      </section>`
          : ""
      }
      <section class="card">
        <h2>${esc(parked.length ? t.otherGuests : t.guests)}</h2>
        ${
          others.length
            ? others.map((g) => this._renderGuest(account, g)).join("")
            : `<p class="muted">${esc(guests.length ? t.noOtherGuests : t.noGuests)}</p>`
        }
        <form class="row add" data-action="add-guest" data-entry="${esc(account.entry_id)}">
          <input name="plate" placeholder="${esc(t.plate)}" required maxlength="10" class="plate-input">
          <input name="name" placeholder="${esc(t.name)}" required>
          <button ${this._busy ? "disabled" : ""}>${esc(t.add)}</button>
        </form>
      </section>
      <section class="card">
        <h2>${esc(t.schedules)}</h2>
        ${this._renderSchedules(account)}
      </section>
      <section class="card">
        <h2>${esc(t.history)}</h2>
        ${this._renderHistory(account)}
      </section>`;
  }

  // Past sessions, newest first, under a heading per month with its total.
  _renderHistory(account) {
    const t = this._t;
    const all = account.history || [];
    if (!all.length) return `<p class="muted">${esc(t.noHistory)}</p>`;
    const shown = all.slice(0, this._historyShown[account.entry_id] || HISTORY_PAGE);
    const months = new Map();
    for (const session of all) {
      const key = session.start.slice(0, 7);
      months.set(key, (months.get(key) || 0) + (session.cost || 0));
    }
    let month = null;
    const rows = shown.map((s) => {
      const start = new Date(s.start);
      const key = s.start.slice(0, 7);
      const heading =
        key !== month
          ? `<h3 class="month">${esc(
              this._fmt("monthTotal", {
                month: start.toLocaleDateString(this._locale(), { month: "long", year: "numeric" }),
                total: this._money(months.get(key)),
              }),
            )}</h3>`
          : "";
      month = key;
      const day = start.toLocaleDateString(this._locale(), {
        weekday: "short",
        day: "numeric",
        month: "short",
      });
      const clock = (iso) =>
        new Date(iso).toLocaleTimeString(this._locale(), { hour: "2-digit", minute: "2-digit" });
      const hours = Math.floor(s.minutes / 60);
      const duration = hours ? `${hours} h ${s.minutes % 60} min` : `${s.minutes} min`;
      return `${heading}
        <div class="past">
          <div class="past-when">${esc(day)} · ${esc(clock(s.start))}–${esc(clock(s.end))}</div>
          <div class="past-who"><span class="plate small">${esc(s.plate)}</span> ${esc(s.name || "")}</div>
          <div class="past-cost">${esc(duration)} · ${esc(this._money(s.cost))}</div>
        </div>`;
    });
    const more =
      shown.length < all.length
        ? `<button class="flat" data-action="history-more" data-entry="${esc(account.entry_id)}">${esc(
            t.showMore,
          )}</button>`
        : "";
    return rows.join("") + more;
  }

  _renderGuest(account, guest) {
    const t = this._t;
    const key = `${account.entry_id}|${guest.plate}`;
    const pending = !guest.session && guest.start_pending_until;
    const status = guest.session
      ? `<span class="on">${esc(this._fmt("parkedUntil", { time: this._time(guest.session.end) }))}</span>`
      : pending
        ? `<span class="on" data-countdown="${esc(pending)}">${esc(this._countdown(pending))}</span>`
        : `<span class="muted">${esc(t.notParked)}</span>`;
    const planned = guest.planned
      .map((p) => `<span class="muted">${esc(this._fmt("planned", { time: this._time(p.start) }))}</span>`)
      .join(" ");
    // The guest's devices, each on a line of its own; only those home right
    // now carry the connected icon. Once they left and that will stop the
    // parking, a line below them counts down to the stop.
    const leaving = guest.leave_stop_at;
    const arrival =
      guest.arrival_entities
        .map((id) => {
          const home = ARRIVED_STATES.has(this._hass.states[id]?.state);
          const name = esc(this._hass.states[id]?.attributes.friendly_name || id);
          return `<div class="device"><span class="chip${home ? "" : " away"}">${home ? "📶 " : ""}${name}</span></div>`;
        })
        .join("") +
      (leaving
        ? `<div class="device leaving" data-countdown="${esc(leaving)}" data-text="stopsIn">${esc(
            this._countdown(leaving, "stopsIn"),
          )}</div>`
        : "");
    const data = `data-entry="${esc(account.entry_id)}" data-plate="${esc(guest.plate)}" data-permit="${esc(
      guest.permit_id,
    )}"`;
    const settings = this._open[key]
      ? `<form class="settings" data-action="save-settings" ${data}>
          <p class="muted">${esc(t.arrivalHelp)}</p>
          <ul class="muted mode-help">
            <li><strong>${esc(t.modeStartAndStop)}:</strong> ${esc(t.modeStartAndStopHelp)}</li>
            <li><strong>${esc(t.modeStopOnly)}:</strong> ${esc(t.modeStopOnlyHelp)}</li>
          </ul>
          <div class="field">
            <span>${esc(t.arrivalDevice)}</span>
            <div class="row device-search">
              <input type="search" data-filter placeholder="${esc(t.search)}">
              <button type="button" class="flat" data-action="refresh-devices">↻ ${esc(t.refreshList)}</button>
            </div>
            <div class="picks">${this._arrivalOptions(guest.arrival_entities, guest.arrival_modes || {})}</div>
            <span class="muted">${esc(t.multipleHelp)}</span>
          </div>
          <label>${esc(t.leaveDelay)}
            <input name="leave_delay" type="number" min="0" max="1440" value="${esc(guest.leave_delay)}">
          </label>
          <div class="row">
            <button ${this._busy ? "disabled" : ""}>${esc(t.save)}</button>
            <button type="button" class="flat" data-action="toggle-settings" data-key="${esc(key)}">${esc(
              t.cancel,
            )}</button>
          </div>
        </form>`
      : "";
    return `
      <div class="guest">
        <div class="guest-main">
          <span class="plate">${esc(guest.plate)}</span>
          <div class="guest-text">
            <strong>${esc(guest.name)}</strong>
            <div class="sub">${[guest.vehicle, guest.color].filter(Boolean).map(esc).join(" · ")}</div>
            <div class="sub">${status} ${planned}</div>
            ${arrival}
          </div>
          <div class="actions">
            ${
              guest.session
                ? `<button class="stop" data-action="stop" ${data} ${this._busy ? "disabled" : ""}>${esc(
                    t.stop,
                  )}</button>`
                : pending
                  ? `<button class="stop" data-action="undo" ${data} ${this._busy ? "disabled" : ""}>${esc(
                      t.undo,
                    )}</button>`
                  : `<span class="park-until">${esc(t.parkUntil)}
                    <input type="time" data-until="${esc(key)}" value="${this._defaultUntil(account)}">
                  </span>
                  <button data-action="start" data-key="${esc(key)}" ${data} ${
                    this._busy ? "disabled" : ""
                  }>${esc(t.park)}</button>`
            }
            <button class="flat" data-action="toggle-settings" data-key="${esc(key)}">${esc(
              t.settings,
            )}</button>
            ${
              account.homekit_bridge && guest.entity_id
                ? `${
                    guest.in_homekit ? `<span class="in-homekit">✓ ${esc(t.inHomekit)}</span>` : ""
                  }<button class="flat${guest.in_homekit ? " danger" : ""}" data-action="homekit" data-name="${esc(
                    guest.name,
                  )}" data-bridge="${esc(account.homekit_bridge)}" data-enabled="${
                    guest.in_homekit ? "" : "1"
                  }" ${data} ${this._busy ? "disabled" : ""}>${esc(
                    guest.in_homekit ? t.removeHomekit : t.addHomekit,
                  )}</button>`
                : ""
            }
            ${
              guest.removable
                ? `<button class="flat danger" data-action="remove" data-name="${esc(guest.name)}" ${data}>${esc(
                    t.remove,
                  )}</button>`
                : ""
            }
          </div>
        </div>
        ${settings}
      </div>`;
  }

  _defaultUntil(account) {
    const end = new Date(account.default_end);
    // End of day shows as 23:59, which is what the portal shows for midnight.
    if (end.getHours() === 0 && end.getMinutes() === 0) return "23:59";
    return `${pad(end.getHours())}:${pad(end.getMinutes())}`;
  }

  _renderSchedules(account) {
    const t = this._t;
    if (!account.calendars.length) {
      return `<p class="muted">${esc(t.noCalendar)}</p>
        <button data-action="create-calendar" data-entry="${esc(account.entry_id)}" ${
          this._busy ? "disabled" : ""
        }>${esc(t.createCalendar)}</button>`;
    }
    const list = account.schedules.length
      ? account.schedules
          .map((s) => {
            const warn = s.guest_plate
              ? ""
              : `<div class="sub warn">${esc(this._fmt("unknownGuest", { name: s.summary }))}</div>`;
            const until = new Date(s.end).toLocaleTimeString(this._locale(), {
              hour: "2-digit",
              minute: "2-digit",
            });
            return `
            <div class="guest">
              <div class="guest-main">
                <label class="switch">
                  <input type="checkbox" data-action="next" data-entry="${esc(account.entry_id)}" data-series="${esc(
                    s.series_key,
                  )}" ${s.enabled ? "checked" : ""}>
                </label>
                <div class="guest-text">
                  <strong>${esc(s.summary)}</strong>
                  <div class="sub">${esc(this._repeatText(s))}</div>
                  <div class="sub ${s.enabled ? "" : "muted"}">${
                    s.enabled
                      ? esc(this._fmt("nextVisit", { time: `${this._time(s.start)}–${until}` }))
                      : `<s>${esc(this._time(s.start))}</s> · ${esc(t.skipped)}`
                  }</div>
                  ${warn}
                </div>
                <div class="actions">
                  ${
                    s.uid
                      ? `<button class="flat danger" data-action="delete-schedule" data-entry="${esc(
                          account.entry_id,
                        )}" data-calendar="${esc(s.calendar)}" data-uid="${esc(s.uid)}" data-name="${esc(
                          s.summary,
                        )}">${esc(t.deleteSchedule)}</button>`
                      : ""
                  }
                </div>
              </div>
            </div>`;
          })
          .join("")
      : `<p class="muted">${esc(t.noSchedules)}</p>`;
    const today = new Date();
    const date = `${today.getFullYear()}-${pad(today.getMonth() + 1)}-${pad(today.getDate())}`;
    const guests = account.guests
      .map((g) => `<option value="${esc(g.label || g.plate)}">${esc(g.name)} (${esc(g.plate)})</option>`)
      .join("");
    const calendars =
      account.calendars.length > 1
        ? `<label>${esc(t.calendar)}<select name="calendar">${account.calendars
            .map(
              (c) =>
                `<option value="${esc(c)}">${esc(this._hass.states[c]?.attributes.friendly_name || c)}</option>`,
            )
            .join("")}</select></label>`
        : `<input type="hidden" name="calendar" value="${esc(account.calendars[0])}">`;
    return `${list}
      <h3>${esc(t.addSchedule)}</h3>
      <form class="grid" data-action="add-schedule" data-entry="${esc(account.entry_id)}">
        <label>${esc(t.guest)}<select name="guest" required>${guests}</select></label>
        <label>${esc(t.firstDate)}<input type="date" name="date" value="${date}" required></label>
        <label>${esc(t.from)}<input type="time" name="from" value="10:00" required></label>
        <label>${esc(t.until)}<input type="time" name="until" value="15:00" required></label>
        <label>${esc(t.repeat)}<select name="repeat">${Object.keys(REPEATS)
          .map((k) => `<option value="${k}" ${k === "every2" ? "selected" : ""}>${esc(t[k])}</option>`)
          .join("")}</select></label>
        ${calendars}
        <div class="row"><button ${this._busy || !account.guests.length ? "disabled" : ""}>${esc(
          t.add,
        )}</button></div>
      </form>`;
  }

  // -- events ----------------------------------------------------------------

  _bind() {
    const root = this.shadowRoot;
    root.querySelectorAll("form[data-action]").forEach((form) =>
      form.addEventListener("submit", (ev) => {
        ev.preventDefault();
        this._submit(form);
      }),
    );
    root.querySelectorAll("button[data-action]").forEach((button) =>
      button.addEventListener("click", (ev) => {
        if (button.closest("form") && button.type !== "button") return;
        ev.preventDefault();
        this._click(button);
      }),
    );
    root.querySelectorAll("input[data-filter]").forEach((input) =>
      input.addEventListener("input", () => {
        const words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
        input.closest(".field").querySelectorAll(".pick").forEach((pick) => {
          // A Wi-Fi address matches however it is written (aa:bb, aa-bb, aabb).
          pick.hidden = !words.every(
            (word) =>
              pick.dataset.search.includes(word) || pick.dataset.search.includes(word.replace(/[:.-]/g, "")),
          );
        });
        input.closest(".field").querySelectorAll(".pick-group").forEach((group) => {
          group.hidden = !group.querySelector(".pick:not([hidden])");
        });
      }),
    );
    root.querySelectorAll('input[data-action="next"]').forEach((input) =>
      input.addEventListener("change", () =>
        this._call({
          type: "parkstart/schedule/next",
          entry_id: input.dataset.entry,
          series_key: input.dataset.series,
          enabled: input.checked,
        }),
      ),
    );
  }

  _guestMessage(el, type) {
    const message = { type, entry_id: el.dataset.entry, plate: el.dataset.plate };
    if (el.dataset.permit) message.permit_id = Number(el.dataset.permit);
    return message;
  }

  async _click(button) {
    const action = button.dataset.action;
    if (action === "refresh-devices") {
      await this._refreshDevices(button.closest("form"));
    } else if (action === "history-more") {
      const entry = button.dataset.entry;
      this._historyShown[entry] = (this._historyShown[entry] || HISTORY_PAGE) + HISTORY_PAGE;
      this._render();
    } else if (action === "toggle-settings") {
      this._open[button.dataset.key] = !this._open[button.dataset.key];
      this._render();
    } else if (action === "start") {
      const message = this._guestMessage(button, "parkstart/parking/start");
      const input = this.shadowRoot.querySelector(`input[data-until="${CSS.escape(button.dataset.key)}"]`);
      if (input?.value) {
        const [h, m] = input.value.split(":").map(Number);
        const end = new Date();
        end.setHours(h, m, 0, 0);
        if (end <= new Date()) end.setDate(end.getDate() + 1);
        // 23:59 means the end of the day.
        if (h === 23 && m === 59) end.setHours(24, 0, 0, 0);
        message.end = end.toISOString();
      }
      await this._call(message);
    } else if (action === "stop") {
      await this._call(this._guestMessage(button, "parkstart/parking/stop"));
    } else if (action === "undo") {
      const { permit_id, ...message } = this._guestMessage(button, "parkstart/parking/undo");
      await this._call(message);
    } else if (action === "remove") {
      if (!confirm(this._fmt("removeConfirm", { name: button.dataset.name, plate: button.dataset.plate })))
        return;
      await this._call(this._guestMessage(button, "parkstart/guest/remove"));
    } else if (action === "homekit") {
      const enabled = Boolean(button.dataset.enabled);
      if (
        !enabled &&
        !confirm(this._fmt("removeHomekitConfirm", { name: button.dataset.name, bridge: button.dataset.bridge }))
      )
        return;
      await this._call({ ...this._guestMessage(button, "parkstart/guest/homekit"), enabled });
    } else if (action === "create-calendar") {
      await this._call({ type: "parkstart/calendar/create", entry_id: button.dataset.entry });
    } else if (action === "delete-schedule") {
      if (!confirm(this._fmt("deleteConfirm", { name: button.dataset.name }))) return;
      const done = await this._call({
        type: "calendar/event/delete",
        entity_id: button.dataset.calendar,
        uid: button.dataset.uid,
      });
      if (done !== undefined || !this._error)
        await this._call({ type: "parkstart/schedule/refresh", entry_id: button.dataset.entry });
    }
  }

  async _submit(form) {
    const action = form.dataset.action;
    const values = Object.fromEntries(new FormData(form).entries());
    if (action === "add-guest") {
      const result = await this._call({
        type: "parkstart/guest/add",
        entry_id: form.dataset.entry,
        plate: values.plate,
        name: values.name,
      });
      if (!this._error && result === null) form.reset();
    } else if (action === "save-settings") {
      await this._call({
        ...this._guestMessage(form, "parkstart/guest/settings"),
        arrival_entities: [...form.querySelectorAll('input[name="arrival_entities"]:checked')].map(
          (box) => box.value,
        ),
        leave_delay: Number(values.leave_delay || 0),
        // Only devices that don't start and stop (the default) are sent.
        arrival_modes: Object.fromEntries(
          [...form.querySelectorAll("select[data-mode]")]
            .filter((select) => select.value !== "start_and_stop")
            .map((select) => [select.dataset.mode, select.value]),
        ),
      });
      if (!this._error) {
        this._open[`${form.dataset.entry}|${form.dataset.plate}`] = false;
        this._render();
      }
    } else if (action === "add-schedule") {
      const start = `${values.date}T${values.from}:00`;
      let endDate = values.date;
      if (values.until <= values.from) {
        const next = new Date(`${values.date}T00:00:00`);
        next.setDate(next.getDate() + 1);
        endDate = `${next.getFullYear()}-${pad(next.getMonth() + 1)}-${pad(next.getDate())}`;
      }
      const event = { summary: values.guest, dtstart: start, dtend: `${endDate}T${values.until}:00` };
      const rule = REPEATS[values.repeat];
      if (rule) {
        const day = RRULE_DAYS[new Date(`${values.date}T12:00:00`).getDay()];
        event.rrule = rule.startsWith("FREQ=WEEKLY") ? `${rule};BYDAY=${day}` : rule;
      }
      await this._call({ type: "calendar/event/create", entity_id: values.calendar, event });
      if (!this._error) {
        await this._call({ type: "parkstart/schedule/refresh", entry_id: form.dataset.entry });
      }
    }
  }
}

const STYLE = `
  :host { display: block; background: var(--primary-background-color); min-height: 100vh;
    color: var(--primary-text-color); font-family: var(--paper-font-body1_-_font-family, inherit); }
  .toolbar { display: flex; align-items: center; height: var(--header-height, 56px); padding: 0 12px;
    background: var(--app-header-background-color, var(--primary-color, #03a9f4));
    color: var(--app-header-text-color, white); font-size: 20px; }
  .title { margin-left: 8px; }
  main { max-width: 900px; margin: 0 auto; padding: 16px; display: grid; grid-template-columns: minmax(0, 1fr);
    gap: 16px; }
  .card, .guest, .guest-main, .actions, .settings { min-width: 0; }
  .guest-text, .settings { overflow-wrap: anywhere; }
  .card { background: var(--card-background-color); border-radius: var(--ha-card-border-radius, 12px);
    box-shadow: var(--ha-card-box-shadow, none); border: 1px solid var(--divider-color); padding: 16px; }
  .card.parked { border-color: var(--success-color, #2e7d32); border-width: 2px; }
  .card.parked h2 { color: var(--success-color, #2e7d32); }
  h2 { margin: 0 0 12px; font-size: 18px; font-weight: 500; }
  h3 { margin: 20px 0 8px; font-size: 15px; font-weight: 500; }
  .stats { display: flex; flex-wrap: wrap; gap: 24px; align-items: center; }
  .stat span { display: block; color: var(--secondary-text-color); font-size: 13px; }
  .stat strong { font-size: 22px; font-weight: 500; }
  .portal { margin-left: auto; color: var(--primary-color, #03a9f4); }
  .guest { border-top: 1px solid var(--divider-color); padding: 12px 0; }
  .guest:first-of-type { border-top: none; }
  .guest-main { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
  .guest-text { flex: 1; min-width: 160px; }
  .sub { font-size: 13px; color: var(--secondary-text-color); margin-top: 2px; }
  .sub.warn { color: var(--warning-color, #c77700); }
  .on { color: var(--success-color, #2e7d32); font-weight: 500; }
  .leaving { color: var(--warning-color, #c77700); font-weight: 500; }
  .muted { color: var(--secondary-text-color); }
  .device-search { flex-wrap: nowrap; }
  .device-search input { flex: 1; min-width: 0; }
  .mode-help { margin: 0; padding-left: 18px; display: grid; gap: 4px; }
  .plate { background: #f6c700; color: #111; font-weight: 700; letter-spacing: 1px; padding: 4px 10px;
    border-radius: 4px; border: 2px solid #111; font-family: monospace; font-size: 15px; min-width: 76px;
    text-align: center; }
  .chip { background: var(--secondary-background-color); border-radius: 10px; padding: 1px 8px; white-space: nowrap; }
  .device { margin-top: 4px; }
  h3.month { font-size: 14px; font-weight: 500; color: var(--secondary-text-color); margin: 16px 0 4px; }
  .past { display: grid; grid-template-columns: 1fr auto; gap: 2px 12px; padding: 8px 0;
    border-bottom: 1px solid var(--divider-color); }
  .past-when { grid-column: 1 / -1; font-size: 13px; color: var(--secondary-text-color); }
  .past-who { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .past-cost { white-space: nowrap; text-align: right; }
  .plate.small { font-size: 12px; padding: 0 6px; }
  .chip.away { color: var(--secondary-text-color); }
  .actions { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .park-until { font-size: 13px; color: var(--secondary-text-color); }
  button { background: var(--primary-color, #03a9f4); color: var(--text-primary-color, white); border: none;
    border-radius: 6px; padding: 7px 14px; cursor: pointer; font: inherit; }
  button[disabled] { opacity: .5; cursor: default; }
  button.flat { background: transparent; color: var(--primary-color, #03a9f4); padding: 7px 8px; }
  button.danger { color: var(--error-color, #c62828); }
  button.stop { background: var(--error-color, #c62828); }
  .in-homekit { color: var(--success-color, #2e7d32); font-size: 14px; padding: 0 4px; }
  input, select { font: inherit; padding: 6px 8px; border-radius: 6px; border: 1px solid var(--divider-color);
    background: var(--card-background-color); color: var(--primary-text-color); }
  .plate-input { text-transform: uppercase; width: 140px; }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .add { margin-top: 12px; }
  .settings { margin: 12px 0 0 88px; display: grid; gap: 8px; max-width: 520px; }
  .settings p { margin: 0; }
  .field { display: grid; gap: 6px; font-size: 13px; color: var(--secondary-text-color); }
  .picks { max-height: 320px; overflow-y: auto; border: 1px solid var(--divider-color); border-radius: 6px;
    -webkit-overflow-scrolling: touch; }
  .pick-group[hidden], .pick[hidden] { display: none; }
  .pick-title { position: sticky; top: 0; background: var(--secondary-background-color); padding: 6px 10px;
    font-size: 12px; font-weight: 500; text-transform: uppercase; letter-spacing: .5px; }
  .settings .pick { padding: 8px 10px; border-top: 1px solid var(--divider-color); }
  .settings .pick > label { display: flex; gap: 10px; align-items: flex-start; cursor: pointer;
    color: var(--primary-text-color); font-size: 14px; }
  .settings .pick-mode { display: none; margin: 6px 0 0 30px; width: calc(100% - 30px); }
  .settings .pick:has(input:checked) .pick-mode { display: block; }
  .pick input { width: 20px; height: 20px; margin: 0; flex: none; }
  .pick-name { display: block; }
  .pick-id { display: block; font-size: 12px; color: var(--secondary-text-color); }
  .settings label, .grid label { display: grid; gap: 4px; font-size: 13px; color: var(--secondary-text-color); }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 12px;
    align-items: end; }
  /* Form fields fill their grid cell and never push past it: a select is otherwise as
     wide as its longest option (a long guest name). */
  .grid > label { min-width: 0; }
  .grid input, .grid select { width: 100%; min-width: 0; box-sizing: border-box; }
  /* iOS draws date and time fields natively at their own width, past the cell:
     drop the native look so they size like any other field. */
  .grid input[type="date"], .grid input[type="time"] { -webkit-appearance: none; appearance: none;
    max-width: 100%; min-height: 2.4em; text-align: left; }
  .grid input::-webkit-date-and-time-value { text-align: left; }
  .error { background: var(--error-color, #c62828); color: white; padding: 8px 12px; border-radius: 6px; }
  .switch input { width: 20px; height: 20px; }
  @media (max-width: 600px) { .settings { margin-left: 0; } }
`;

customElements.define("parkstart-panel", ParkStartPanel);
