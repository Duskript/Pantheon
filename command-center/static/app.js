/* ## Pantheon Command Center — frontend
   ## XSS note
   Every template string built for `innerHTML` passes dynamic values through
   `esc()` (escapes &, <, >, "). No raw server text is interpolated unescaped,
   and layout strings are static literals only.
   ## What this file does
   Fetches `/api/panels` for the sidebar, then `/api/panel/<id>` for the active
   section and renders the panel's declarative `blocks` generically. No block
   type is panel-specific, so a new backend panel needs zero JavaScript changes.
   ## Block renderers
   stats · cards · list · table · chart · feed · form · actions · note
   ## Actions
   Every `action` / `form` button posts `{panel, action, payload}` to
   `/api/action`, shows a toast with the server's message, then refreshes the
   active panel and the sidebar badges so the effect is visible immediately.
*/

const ICONS = {
  menu:"M3 6h18M3 12h18M3 18h18", close:"M6 6l12 12M6 18L18 6",
  bell:"M4 17h16l-2-4V9a6 6 0 0 0-12 0v4zM10 20q2 3 4 0",
  bolt:"M14 2L4 14h7l-1 8 10-12h-7z", spark:"M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3z",
  target:"M21 12a9 9 0 1 1-9-9M16 12a4 4 0 1 1-4-4M12 12L22 2",
  briefcase:"M3 7h18v13H3zM9 7V4h6v3M3 12h18M12 12v2",
  check:"M3 12l6 6L21 5", chart:"M4 4v16h17M9 15v-4m5 4V5m5 10V8",
  database:"M3 6a9 3 0 1 0 18 0 9 3 0 1 0-18 0v12a9 3 0 0 0 18 0V6M3 12a9 3 0 0 0 18 0",
  key:"M14 14a6 6 0 1 0-4-4l-8 8v4h4v-3h3zM16 8h.1",
  email:"M2 5h20v14H2zM2 6l10 8 10-8", invoices:"M5 3h14v18l-4-2-3 2-3-2-4 2zM9 8h6M9 13h4",
  refresh:"M20 10a8 8 0 1 0-1 7M20 4v6h-6", play:"M7 4l13 8-13 8z",
  dot:"M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z"
};
function icon(name) {
  const path = Object.hasOwn(ICONS,name) ? ICONS[name] : ICONS.dot;
  return `<svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg>`;
}
const TONE_CLASS = new Set(["good", "warn", "bad", "info", "muted"]);

const state = { nav: [], current: null, timer: null, busy: false };

const $ = (sel, root = document) => root.querySelector(sel);

function when(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString([], {month:"short", day:"numeric", hour:"numeric", minute:"2-digit"});
}

function esc(value) {
  return String(value == null ? "" : value)
    .replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function h(html) {
  const tpl = document.createElement("template");
  tpl.innerHTML = html.trim();
  return tpl.content.firstElementChild;
}

function toast(message, ok) {
  if ($("#sounds").open) { $("#sound-status").textContent = message; return; }
  const el = $("#toast");
  el.textContent = message;
  el.className = `toast show ${ok ? "ok" : "err"}`;
  clearTimeout(el._timer);
  el._timer = setTimeout(() => { el.className = "toast"; }, 5200);
}

// ── navigation ──────────────────────────────────────────────────────────────
const mobile = matchMedia("(max-width: 900px)");
const drawer = $("#drawer");
for (const button of document.querySelectorAll("[data-icon]")) button.innerHTML = icon(button.dataset.icon);

function setDrawer(open) {
  const restore = document.body.classList.contains("open");
  document.body.classList.toggle("open", open);
  $("#menu").setAttribute("aria-expanded", String(open));
  $("#bar").inert = $("#main").inert = open;
  drawer.inert = mobile.matches && !open;
  if (open) $("#close-menu").focus();
  else if (restore && mobile.matches) $("#menu").focus();
}

function dismiss() {
  if (!document.body.classList.contains("open")) return;
  setDrawer(false);
  if (history.state?.drawer) history.back();
}
$("#menu").onclick = () => {
  history.pushState({drawer:true}, "");
  setDrawer(true);
};
$("#close-menu").onclick = $("#scrim").onclick = dismiss;
document.addEventListener("keydown", e => { if (e.key === "Escape") dismiss(); });
mobile.onchange = () => { dismiss(); setDrawer(false); };
window.addEventListener("popstate", () => setDrawer(mobile.matches && !!history.state?.drawer));
setDrawer(mobile.matches && !!history.state?.drawer);
let touch;
drawer.ontouchstart = e => { touch = e.touches[0]; };
drawer.ontouchend = e => {
  const end = e.changedTouches[0];
  if (touch && touch.clientX - end.clientX > Math.max(55, Math.abs(touch.clientY - end.clientY))) dismiss();
};

function renderNav() {
  const wrap = $("#nav");
  const focused = document.activeElement?.dataset.id;
  wrap.replaceChildren();
  const groups = new Map([["Workspace",[]],["Operations",[]],["Tools",[]]]);
  for (const item of state.nav) {
    const group = ["now","email","tasks","social"].includes(item.id) ? "Workspace" :
      ["analytics","credentials","twenty"].includes(item.id) ? "Tools" : "Operations";
    groups.get(group).push(item);
  }
  for (const [name,items] of groups) {
    if (!items.length) continue;
    wrap.append(h(`<h3>${name}</h3>`));
    for (const item of items) {
      const active = item.id === state.current;
      if (active) $("#section").textContent = item.title;
      const btn = h(`<button class="nav-item ${active ? "active" : ""}" ${active ? 'aria-current="page"' : ''} data-id="${esc(item.id)}">
        ${icon(["email","invoices"].includes(item.id) ? item.id : item.icon)}
        <span class="label">${esc(item.title)}</span>
        ${item.badge ? `<span class="badge">${esc(item.badge)}</span>` : ""}
      </button>`);
      btn.onclick = () => selectPanel(item.id);
      wrap.append(btn);
      if (item.id === focused) btn.focus({preventScroll:true});
    }
  }
}

async function refreshNav() {
  try {
    const res = await fetch("api/panels", {cache:"no-store"});
    if (!res.ok) throw Error();
    state.nav = (await res.json()).panels || [];
    renderNav();
  } catch {
    if (!state.current) $("#main").textContent = "Sections unavailable. Reconnecting…";
  }
}

function selectPanel(id) {
  if (!state.nav.some(item => item.id === id)) return;
  if (state.current === id) return dismiss();
  if (history.state?.drawer) history.replaceState(null, "", "#" + id);
  else if (location.hash !== "#" + id) location.hash = id;
  setDrawer(false);
  state.current = id;
  renderNav();
  window.scrollTo(0,0);
  loadPanel(id, false);
}

let requestNumber = 0;
// ── panel loading ───────────────────────────────────────────────────────────
async function loadPanel(id, force, background = false) {
  const main = $("#main");
  const request = ++requestNumber;
  if (!force && !background) main.innerHTML = `<div class="loading">Loading ${esc(id)}…</div>`;
  try {
    const res = await fetch(`api/panel/${encodeURIComponent(id)}${force ? "?refresh=1" : ""}`, {cache:"no-store"});
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    const focused = $("#main :focus");
    const editing = focused && (focused.matches("input:not([type=button]):not([type=submit]),textarea,select") || focused.isContentEditable);
    if (background && (document.hidden || editing)) return true;
    if (request === requestNumber && state.current === id) renderPanel(data);
    return true;
  } catch (err) {
    if (request !== requestNumber) return true;
    if (force || background) { toast("Refresh failed. Showing previous data.", false); return false; }
    main.innerHTML = `<div class="note bad">Could not load <b>${esc(id)}</b>: ${esc(err.message)}</div>`;
    return false;
  }
}

function renderPanel(panel) {
  const main = $("#main");
  const drafts = new Map();
  for (const editor of main.querySelectorAll(".form,.prompt-row")) {
    if (!drafts.has(editor.key)) drafts.set(editor.key, []);
    drafts.get(editor.key).push(editor);
  }
  main.innerHTML = "";
  const head = h(`<div class="panel-head">
    <div>
      <h2>${esc(panel.title)}</h2>
      ${panel.subtitle ? `<div class="subtitle">${esc(panel.subtitle)}</div>` : ""}
      <div class="panel-meta">updated ${esc(when(panel.updated_at))}
        ${panel.stale ? `<span class="stale"> · stale — last good data</span>` : ""}
        ${panel.error ? `<span class="stale"> · ${esc(panel.error)}</span>` : ""}
      </div>
    </div>
    <div class="head-actions">
      <button class="btn" id="refresh-btn" aria-label="Refresh">${icon("refresh")}<span>Refresh</span></button>
    </div>
  </div>`);
  $("#refresh-btn", head).addEventListener("click", () => { if (!state.busy) loadPanel(panel.id, true); });
  main.appendChild(head);

  for (const block of panel.blocks || []) {
    const el = renderBlock(block, panel.id);
    if (el) main.appendChild(el);
  }
  for (const editor of main.querySelectorAll(".form,.prompt-row")) {
    const old = drafts.get(editor.key)?.shift();
    if (!old) continue;
    for (const field of editor.querySelectorAll("input,textarea,select")) {
      const previous = [...old.querySelectorAll("input,textarea,select")].find(f => f.name === field.name);
      if (!previous?.dirty || field.type !== previous.type) continue;
      field.value = previous.value;
      field.checked = previous.checked;
      field.dirty = true;
    }
  }
  if (!(panel.blocks || []).length) {
    main.appendChild(h(`<div class="note muted">This panel returned no blocks.</div>`));
  }
}

// ── generic block renderers ─────────────────────────────────────────────────
function renderBlock(block, panelId) {
  switch (block.type) {
    case "stats": return renderStats(block);
    case "cards": return renderCards(block, panelId);
    case "list": return renderList(block);
    case "table": return renderTable(block);
    case "chart": return renderChart(block);
    case "feed": return renderFeed(block);
    case "form": return renderForm(block, panelId);
    case "actions": return renderActions(block, panelId);
    case "note": return h(`<div class="block"><div class="note ${TONE_CLASS.has(block.tone) ? block.tone : ""}">${esc(block.text)}</div></div>`);
    default: return h(`<div class="block"><div class="note">Unsupported block type: ${esc(block.type)}</div></div>`);
  }
}

function blockShell(block) {
  const wrap = document.createElement("div");
  wrap.className = "block";
  if (block.title) wrap.appendChild(h(`<div class="block-title">${esc(block.title)}</div>`));
  if (block.help) wrap.appendChild(h(`<div class="block-help">${esc(block.help)}</div>`));
  return wrap;
}

function renderStats(block) {
  const wrap = document.createElement("div");
  wrap.className = "block stats";
  for (const item of block.items || []) {
    const tone = TONE_CLASS.has(item.tone) ? item.tone : "";
    wrap.appendChild(h(`<div class="stat ${tone}">
      <div class="label">${esc(item.label)}</div>
      <div class="value">${esc(item.value)}</div>
      ${item.sub ? `<div class="sub">${esc(item.sub)}</div>` : ""}
    </div>`));
  }
  return wrap;
}

function renderCards(block, panelId) {
  const wrap = blockShell(block);
  const list = document.createElement("div");
  list.className = "cards";
  for (const card of block.items || []) {
    const el = h(`<div class="card">
      <div class="card-top">
        <h3 class="card-title">${esc(card.title)}</h3>
        <div class="card-meta">${esc(card.meta || "")}</div>
      </div>
      ${(card.badges || []).length ? `<div class="badges" style="margin-top:8px">${(card.badges || []).map((b) =>
        `<span class="badge-chip ${TONE_CLASS.has(b.tone) ? b.tone : ""}">${esc(b.text)}</span>`).join("")}</div>` : ""}
      ${card.image_url ? `<img class="card-image" src="${esc(card.image_url)}" alt="${esc(card.image_alt ?? "post graphic")}" loading="lazy" />` : ""}
      ${card.body ? `<div class="card-body ${card.pre ? "pre" : ""}">${esc(card.body)}</div>` : ""}
    </div>`);
    if ((card.actions || []).length) {
      const actions = document.createElement("div");
      actions.className = "card-actions";
      for (const act of card.actions) actions.appendChild(renderAction(act, panelId, el, card));
      el.appendChild(actions);
    }
    list.appendChild(el);
  }
  wrap.appendChild(list);
  return wrap;
}

function renderList(block) {
  const wrap = blockShell(block);
  const list = document.createElement("div");
  list.className = "list";
  for (const item of block.items || []) {
    list.appendChild(h(`<div class="row">
      <div class="row-main">
        <div class="row-title">${esc(item.title)}</div>
        ${item.sub ? `<div class="row-sub">${esc(item.sub)}</div>` : ""}
        ${item.meta ? `<div class="row-meta">${esc(item.meta)}</div>` : ""}
      </div>
      ${item.badge ? `<span class="badge-chip ${TONE_CLASS.has(item.tone) ? item.tone : ""}">${esc(item.badge)}</span>` : ""}
    </div>`));
  }
  wrap.appendChild(list);
  return wrap;
}

function renderTable(block) {
  const wrap = blockShell(block);
  const rows = (block.rows || []).map((row) =>
    `<tr>${row.map((cell,i) => `<td data-label="${esc(block.columns?.[i])}">${esc(cell)}</td>`).join("")}</tr>`).join("");
  wrap.appendChild(h(`<div class="table-wrap"><table>
    <thead><tr>${(block.columns || []).map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
    <tbody>${rows}</tbody>
  </table></div>`));
  return wrap;
}

function renderChart(block) {
  const wrap = blockShell(block);
  const series = (block.series || [])[0] || { values: [] };
  const values = series.values || [];
  const labels = block.labels || [];
  const max = Math.max(1, ...values);
  const w = 600, hgt = 170, pad = 26;
  const step = values.length > 1 ? (w - pad * 2) / (values.length - 1) : 0;
  const points = values.map((v, i) => {
    const x = pad + i * step;
    const y = hgt - pad - (v / max) * (hgt - pad * 2);
    return [x, y];
  });
  const line = points.map((p) => p.join(",")).join(" ");
  const dots = points.map((p, i) => `<circle cx="${p[0]}" cy="${p[1]}" r="3" fill="#6ea8fe"><title>${esc(labels[i] || "")}: ${values[i]}</title></circle>`).join("");
  const labelNodes = labels.map((l, i) => (i % 2 === 0) ? `<text x="${points[i][0]}" y="${hgt - 6}" fill="#93a4c3" font-size="9" text-anchor="middle">${esc(l)}</text>` : "").join("");
  const maxLabel = `<text x="${pad}" y="14" fill="#93a4c3" font-size="10">peak ${max}</text>`;
  wrap.appendChild(h(`<div class="chart"><svg viewBox="0 0 ${w} ${hgt}" preserveAspectRatio="none">
    <polyline fill="none" stroke="#6ea8fe" stroke-width="2" points="${line}"></polyline>
    ${dots}${labelNodes}${maxLabel}
  </svg></div>`));
  return wrap;
}

function renderFeed(block) {
  const wrap = blockShell(block);
  const feed = document.createElement("div");
  feed.className = "feed";
  for (const item of block.items || []) {
    feed.appendChild(h(`<div class="feed-item ${item.tone === "user" ? "user" : ""}">
      <div class="feed-head"><span class="feed-who">${esc(item.who)}</span><span>${esc(item.when)}</span></div>
      <div class="feed-text">${esc(item.text)}</div>
    </div>`));
  }
  wrap.appendChild(feed);
  return wrap;
}

let fieldNumber = 0;
$("#main").addEventListener("input", event => { event.target.dirty = true; });

function confirmed(item) {
  return !item.confirm || window.confirm(item.confirmText || `${item.label || item.submit || "Submit"}?`);
}

function renderForm(block, panelId) {
  const wrap = blockShell(block);
  const form = h('<form class="form" autocomplete="off"></form>');
  form.key = JSON.stringify([panelId, block.action, block.payload, block.title]);
  for (const field of block.fields || []) {
    const id = "field-" + ++fieldNumber;
    const group = h(`<div class="field ${field.type === "checkbox" ? "checkbox-field" : ""}"><label for="${id}">${esc(field.label)}</label></div>`);
    const options = field.options || [];
    const input = document.createElement(["textarea","select"].includes(field.type) ? field.type : "input");
    if (field.type === "select") {
      input.add(new Option(field.placeholder || "Select…", ""));
      for (const option of options) input.add(new Option(option.label, option.value));
    } else if (field.type !== "textarea") {
      input.type = field.type || "text";
      if (input.type === "number") input.step = field.step ?? "any";
      if (options.length) {
        const list = document.createElement("datalist");
        list.id = "dl-" + id;
        for (const value of options) list.append(new Option("", value));
        group.append(list);
        input.setAttribute("list", list.id);
      }
    }
    input.id = id;
    input.name = field.name;
    input.required = !!field.required;
    input.placeholder = field.placeholder || "";
    if (input.type === "checkbox") input.checked = !!field.value;
    else if (input.type !== "file") input.value = field.value ?? "";
    group.append(input);
    form.append(group);
  }
  const btn = h(`<button class="btn primary" type="submit">${esc(block.submit || "Send")}</button>`);
  form.append(btn);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (btn.disabled || !confirmed(block)) return;
    const data = Object.fromEntries([...form.querySelectorAll("input,textarea,select")].map(input =>
      [input.name, input.type === "checkbox" ? input.checked : input.value.trim()]));
    btn.disabled = true;
    // Keep the accepted form locked if post-action refresh fails; otherwise a
    // second submit could resend mail or create another draft.
    const settled = await dispatch(panelId, block.action, {...block.payload, ...data}, form);
    btn.disabled = settled;
  });
  wrap.append(form);
  return wrap;
}

function renderActions(block, panelId) {
  const wrap = blockShell(block);
  const row = document.createElement("div");
  row.className = "card-actions";
  for (const act of block.items || []) row.appendChild(renderAction(act, panelId, wrap, null));
  wrap.appendChild(row);
  return wrap;
}

function renderAction(act, panelId, hostEl, card) {
  if (act.kind === "link" || act.href) {
    const a = h(`<a class="btn" href="${esc(act.href || "#")}" target="_blank" rel="noopener">${esc(act.label)}</a>`);
    a.onclick = () => confirmed(act);
    return a;
  }
  if (act.kind === "goto") {
    const btn = h(`<button class="btn">${esc(act.label)}</button>`);
    btn.addEventListener("click", () => confirmed(act) && selectPanel((act.payload || {}).panel));
    return btn;
  }
  if (act.kind === "prompt") {
    const wrap = document.createElement("div");
    wrap.style.width = "100%";
    const row = h(`<div class="prompt-row">
      <input autocomplete="off" aria-label="${esc(act.placeholder || act.label || "Message")}" type="text" placeholder="${esc(act.placeholder || "Type a message…")}">
      <button class="btn">${esc(act.label || "Send")}</button>
    </div>`);
    row.key = JSON.stringify([panelId, act.action, act.payload, card?.id ?? card?.title]);
    const send = async () => {
      const input = row.querySelector("input");
      const text = input.value.trim();
      if (!text || !confirmed(act)) return;
      const settled = await dispatch(panelId, act.action, { ...(act.payload || {}), text }, row);
      row.querySelector("button").disabled = settled;
    };
    row.querySelector("button").addEventListener("click", send);
    row.querySelector("input").addEventListener("keydown", (e) => { if (e.key === "Enter") send(); });
    wrap.appendChild(row);
    return wrap;
  }
  const btn = h(`<button class="btn ${act.tone === "primary" ? "primary" : ""} ${act.tone === "bad" ? "bad" : ""} ${act.tone === "muted" ? "muted" : ""}">${esc(act.label)}</button>`);
  btn.addEventListener("click", async () => {
    if (!confirmed(act)) return;
    btn.disabled = true;
    const settled = await dispatch(panelId, act.action, act.payload || {});
    btn.disabled = settled;
  });
  return btn;
}

// ── dispatch + lifecycle ────────────────────────────────────────────────────
async function dispatch(panel, action, payload, editor) {
  // True means the server accepted the action, even when reading back failed.
  // Accepted controls stay locked until a fresh panel replaces them, so an
  // ambiguous response cannot send mail twice or create a duplicate invoice.
  if (!navigator.onLine) { toast("Offline. Reconnect to submit.", false); return false; }
  if (state.busy) return false;
  state.busy = true;
  ++requestNumber;
  const fields = editor?.querySelectorAll("input,textarea,select") || [];
  let settled = false, refreshed = false;
  for (const field of fields) field.disabled = true;
  try {
    const res = await fetch("api/action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ panel, action, payload }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      toast(data.message || "Action failed", false);
      return false;
    }
    settled = true;
    refreshed = false;
    for (const field of fields) field.dirty = false;
    toast(data.message || "Done", true);
    await refreshNav();
    refreshed = (await loadPanel(state.current, true)) !== false;
    pollEvents();
  } catch (err) {
    // A rejected request or dropped connection is uncertain: keep controls
    // locked and tell the operator to refresh rather than retrying blindly.
    settled = true;
    toast("Action status uncertain. Refresh before retrying.", false);
  } finally {
    // Re-enable only on definite rejection or a successful read-back. An
    // accepted action whose refresh failed stays locked until manual refresh.
    if (!settled || refreshed) for (const field of fields) field.disabled = false;
    state.busy = false;
  }
  return settled;
}

function startAutoRefresh() {
  if (state.timer) clearInterval(state.timer);
  state.timer = setInterval(() => {
    if (document.hidden) return;
    pollEvents();
    if (state.busy) return;
    if (!state.current) return openInitialPanel();
    refreshNav();
    // The loader itself pauses only while typing. A focused button (or no
    // focus) must not freeze approvals and needs indefinitely.
    loadPanel(state.current, false, true);
  }, 20000);
}


// ── PWA + notifications ─────────────────────────────────────────────────────
function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const b64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(b64);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i);
  return out;
}

function swReady() {
  if (!("serviceWorker" in navigator)) return Promise.resolve(null);
  return navigator.serviceWorker.register("sw.js", { scope: "./" }).catch(() => null);
}

async function subscribeToPush() {
  if (!("PushManager" in window) || !("Notification" in window)) {
    toast("This browser has no push support", false);
    return false;
  }
  const permission = await Notification.requestPermission();
  if (permission !== "granted") {
    toast("Notifications were not allowed", false);
    return false;
  }
  const reg = await navigator.serviceWorker.ready;
  const keyRes = await fetch("api/push/key").then((r) => r.json()).catch(() => ({}));
  if (!keyRes.key) { toast("Server has no VAPID key", false); return false; }
  let sub = await reg.pushManager.getSubscription();
  if (!sub) {
    sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(keyRes.key),
    });
  }
  const res = await fetch("api/push/subscribe", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(sub.toJSON ? sub.toJSON() : sub),
  });
  const data = await res.json().catch(() => ({}));
  toast(data.ok ? `Notifications on (${data.subscribers} device${data.subscribers === 1 ? "" : "s"})` : "Could not save subscription", data.ok);
  return !!data.ok;
}

async function refreshNotifyButton() {
  const btn = document.getElementById("notify-btn");
  if (!btn) return;
  if (!("Notification" in window) || !("PushManager" in window) || !("serviceWorker" in navigator)) { btn.style.display = "none"; return; }
  btn.onclick = async () => {
    btn.disabled = true;
    try { if (await subscribeToPush()) refreshNotifyButton(); }
    catch { toast("Could not enable notifications", false); }
    finally { btn.disabled = false; }
  };
  if (Notification.permission === "denied") {
    btn.textContent = "Notifications blocked";
    btn.disabled = true;
  } else if (Notification.permission === "granted") {
    const reg = await navigator.serviceWorker.ready;
    if (await reg.pushManager.getSubscription().catch(() => null)) {
      btn.textContent = "Notifications on";
      btn.classList.add("on");
      btn.disabled = true;
    }
  }
}

const categories = {email:"Email", social:"Social decisions", prospecting:"Follow-ups", invoices:"Invoices", tasks:"Tasks"};
const tones = {chime:[660,880], ping:[740], ripple:[523,659,784], drop:[784,523], tap:[440]};
const settings = $("#sounds");
let audio;
function unlock() {
  if (!window.AudioContext) return;
  try { audio ??= new AudioContext(); }
  catch { return; }
  if (audio.state === "suspended") audio.resume().catch(() => {});
}
document.addEventListener("click", unlock, true);
document.addEventListener("keydown", unlock, true);

function playTone(name, delay = 0) {
  if (!audio || !Object.hasOwn(tones,name)) return;
  tones[name].forEach((frequency,i) => {
    const oscillator = audio.createOscillator();
    const gain = audio.createGain();
    const start = audio.currentTime + delay + i * 0.11;
    oscillator.frequency.value = frequency;
    gain.gain.setValueAtTime(0,start);
    gain.gain.linearRampToValueAtTime(0.055,start + 0.012);
    gain.gain.exponentialRampToValueAtTime(0.0001,start + 0.32);
    oscillator.connect(gain).connect(audio.destination);
    oscillator.start(start);
    oscillator.stop(start + 0.33);
  });
}

for (const [id,label] of Object.entries(categories)) {
  const row = h(`<div class="choice"><label for="tone-${id}">${label}</label>
    <select id="tone-${id}"><option value="silent">Silent</option></select>
    <button aria-label="Preview ${label}">${icon("play")}</button></div>`);
  const select = $("select",row);
  const button = $("button",row);
  for (const tone of Object.keys(tones)) select.add(new Option(tone[0].toUpperCase()+tone.slice(1),tone));
  try {
    const saved = localStorage.getItem("cc-tone-" + id);
    if (Object.hasOwn(tones,saved)) select.value = saved;
  } catch {}
  button.disabled = select.value === "silent";
  select.onchange = () => {
    button.disabled = select.value === "silent";
    try { localStorage.setItem("cc-tone-" + id,select.value); }
    catch { $("#sound-status").textContent = "Settings apply only to this tab."; }
  };
  button.onclick = () => {
    $("#sound-status").textContent = audio ? "Previewing " + label : "Audio unavailable";
    playTone(select.value);
  };
  $("#choices").append(row);
}
$("#mute").onclick = () => {
  for (const select of settings.querySelectorAll("select")) {
    select.value = "silent";
    select.onchange();
  }
};
$("#bell").onclick = $("#desktop-bell").onclick = () => settings.showModal();
$("#done").onclick = () => settings.close();

// Event identities are shared across visible tabs so focus changes cannot play
// the same sound twice. Messages contain opaque hashes, never mail or money data.
const seen = new Set();
const eventChannel = typeof BroadcastChannel === "function" ? new BroadcastChannel("cc-event-sounds") : null;
if (eventChannel) eventChannel.onmessage = e => {
  if (Array.isArray(e.data?.keys)) e.data.keys.forEach(key => seen.add(String(key)));
};
let baseline = true;
let polling;
function pollEvents() {
  if (document.hidden) return;
  if (polling) return polling;
  polling = fetch("api/events", {cache:"no-store",signal:AbortSignal.timeout(12000)})
    .then(async res => {
      if (!res.ok) return;
      const {events, counts} = await res.json();
      if (!Array.isArray(events) || document.hidden) return;
      if (counts && state.nav?.length) {
        let changedCount = false;
        for (const entry of state.nav) {
          if (Object.hasOwn(counts, entry.id) && entry.badge !== (counts[entry.id] || null)) {
            entry.badge = counts[entry.id] || null; changedCount = true;
          }
        }
        if (changedCount) renderNav();
      }
      const changed = new Set();
      for (const {panel,id} of events) {
        if (!Object.hasOwn(categories,panel) || id == null || id === "") continue;
        const key = JSON.stringify([panel,String(id)]);
        if (!seen.has(key)) changed.add(panel);
        seen.add(key);
      }
      if (!baseline && document.hasFocus() && audio?.state === "running" && changed.size) {
        eventChannel?.postMessage({keys: [...seen.keys()]});
        let delay = 0;
        for (const panel of changed) {
          const tone = $("#tone-" + panel).value;
          if (tone === "silent") continue;
          playTone(tone,delay);
          delay += 0.42;
        }
      }
      baseline = false;
    }).catch(() => {}).finally(() => { polling = null; });
  return polling;
}
document.addEventListener("visibilitychange", () => {
  baseline = true;
  if (!document.hidden) pollEvents();
});
window.addEventListener("blur", () => { baseline = true; });
window.addEventListener("focus", () => { if (baseline) pollEvents(); });

async function openInitialPanel() {
  await refreshNav();
  const id = location.hash.slice(1);
  const first = state.nav.find(p => p.id === id) || state.nav.find(p => p.id === "now") || state.nav[0];
  if (!first) return;
  state.current = first.id;
  history.replaceState(history.state, "", "#" + first.id);
  renderNav();
  await loadPanel(first.id, false);
}

window.addEventListener("hashchange", () => selectPanel(location.hash.slice(1)));
if ("serviceWorker" in navigator) {
  swReady().then(reg => {
    if (reg) refreshNotifyButton();
    else $("#notify-btn").hidden = true;
  });
  navigator.serviceWorker.addEventListener("message", ({data}) => {
    if (data?.type === "navigate") selectPanel(String(data.url).split("#")[1]);
    if (data?.type === "refresh-events") pollEvents();
  });
} else $("#notify-btn").hidden = true;
pollEvents();
openInitialPanel();
startAutoRefresh();
