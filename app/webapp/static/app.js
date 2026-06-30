"use strict";

const tg = window.Telegram ? window.Telegram.WebApp : null;
const APP = document.getElementById("app");

// ---------- helpers ----------
function h(html) { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstChild; }
function clear() { APP.innerHTML = ""; }
function mount(node) { clear(); APP.appendChild(node); }
function esc(s) { return (s == null ? "" : String(s)).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

function toast(msg) {
  const t = h(`<div class="toast">${esc(msg)}</div>`);
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 2600);
}
function alertMsg(msg) { if (tg && tg.showAlert) tg.showAlert(msg); else toast(msg); }
function confirmMsg(msg) {
  return new Promise(res => {
    if (tg && tg.showConfirm) tg.showConfirm(msg, ok => res(ok));
    else res(window.confirm(msg));
  });
}

async function api(path, method = "GET", body = null) {
  const headers = { "X-Init-Data": (tg && tg.initData) || "" };
  if (body) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : null });
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  if (!res.ok) { const err = new Error((data && data.error) || res.status); err.data = data; err.status = res.status; throw err; }
  return data;
}

// ---------- view stack (Telegram BackButton) ----------
const stack = [];
function go(fn) { stack.push(fn); fn(); syncBack(); }
function back() { if (stack.length > 1) { stack.pop(); const fn = stack[stack.length - 1]; fn(); } syncBack(); }
function reset(fn) { stack.length = 0; go(fn); }
function syncBack() {
  if (!tg || !tg.BackButton) return;
  if (stack.length > 1) { tg.BackButton.show(); } else { tg.BackButton.hide(); }
}
if (tg && tg.BackButton) tg.BackButton.onClick(() => back());

// ---------- state ----------
let ME = null;

// ---------- boot ----------
async function boot() {
  if (tg) { tg.ready(); tg.expand(); }
  try {
    ME = await api("/api/me");
  } catch (e) {
    if (e.status === 401) { mount(h(`<div class="center"><h1>Откройте через Telegram</h1><p class="muted">Это приложение работает только внутри Telegram.</p></div>`)); return; }
    if (e.status === 403 && e.data && e.data.error === "banned") { mount(h(`<div class="center"><h1>⛔ Доступ ограничен</h1><p class="muted">Обратитесь к администратору.</p></div>`)); return; }
    mount(h(`<div class="center"><h1>Ошибка</h1><p class="muted">Не удалось загрузить. Попробуйте позже.</p></div>`)); return;
  }
  if (!ME.registered) reset(screenRegister);
  else reset(screenHome);
}

// ========== РЕГИСТРАЦИЯ ==========
async function screenRegister() {
  let cities = [];
  try { cities = await api("/api/cities"); } catch (e) {}
  const opts = cities.map(c => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
  const node = h(`<div>
    <h1>🚗 Регистрация автомобиля</h1>
    <p class="muted">Нужно сделать один раз. Город потом изменить нельзя.</p>
    <label>Марка и модель</label>
    <input id="brand" placeholder="Например: Lada Vesta" />
    <label>Госномер с регионом</label>
    <input id="plate" placeholder="Например: А123ВВ82" autocapitalize="characters" />
    <label>Город</label>
    <select id="city">${opts || `<option value="">Нет городов</option>`}</select>
    <div class="checkbox-row">
      <input type="checkbox" id="consent" />
      <label for="consent" style="margin:0">Согласен на обработку госномера автомобиля для оказания услуг АЗС.</label>
    </div>
    <button id="save">Зарегистрировать</button>
  </div>`);
  node.querySelector("#save").onclick = async () => {
    const brand = node.querySelector("#brand").value.trim();
    const plate = node.querySelector("#plate").value.trim();
    const city_id = node.querySelector("#city").value;
    if (!node.querySelector("#consent").checked) return alertMsg("Нужно согласие на обработку госномера.");
    if (!brand) return alertMsg("Укажите марку и модель.");
    if (!plate) return alertMsg("Укажите госномер.");
    if (!city_id) return alertMsg("Выберите город.");
    try {
      ME = await api("/api/register", "POST", { brand, plate, city_id: Number(city_id) });
      toast("✅ Авто зарегистрировано");
      reset(screenHome);
    } catch (e) {
      if (e.data && e.data.error === "bad_plate") alertMsg("Неверный формат госномера. Пример: А123ВВ82");
      else if (e.data && e.data.error === "bad_brand") alertMsg("Укажите марку и модель.");
      else alertMsg("Не удалось сохранить. Проверьте данные.");
    }
  };
  mount(node);
}

// ========== ГЛАВНАЯ ==========
async function screenHome() {
  try { ME = await api("/api/me"); } catch (e) {}
  const node = h(`<div>
    <h1>⛽ Электронная очередь АЗС</h1>
    <p class="muted">Город: ${esc(ME.city ? ME.city.name : "—")} · Авто: ${esc(ME.car ? (ME.car.brand + " · " + ME.car.plate) : "—")}</p>
    <div id="content"></div>
  </div>`);
  const content = node.querySelector("#content");
  if (ME.talon) {
    content.appendChild(talonCard(ME.talon));
    const cancel = h(`<button class="btn-danger">❌ Отменить запись</button>`);
    cancel.onclick = doCancel;
    content.appendChild(cancel);
  } else if (ME.block) {
    content.appendChild(blockBox(ME.block));
  } else if (!ME.booking_enabled) {
    content.appendChild(h(`<div class="error-box">⏸ Запись временно приостановлена. Следите за обновлениями.</div>`));
  } else {
    const book = h(`<button>⛽ Записаться</button>`);
    book.onclick = () => go(screenStations);
    content.appendChild(book);
  }
  if (ME.is_admin) {
    const adm = h(`<button class="btn-secondary">🛠 Админ-панель</button>`);
    adm.onclick = () => go(screenAdmin);
    content.appendChild(adm);
  }
  mount(node);
}

function fmtDT(iso) {
  return new Date(iso).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function blockBox(block) {
  if (block.kind === "active") {
    return h(`<div class="error-box">🎫 У вас уже есть активный талон на <b>${esc(fmtDT(block.until))}</b>.<br>Чтобы записаться заново, сначала отмените текущую запись.</div>`);
  }
  return h(`<div class="error-box">⏳ Вы недавно получали талон.<br>Записаться снова можно будет <b>${esc(fmtDT(block.until))}</b>.</div>`);
}

function talonCard(t) {
  const dt = new Date(t.active_from);
  const fields = [];
  fields.push(["🕐 Время", dt.toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit" })]);
  fields.push(["⛽ АЗС", t.station]);
  if (t.address) fields.push(["📍 Адрес", t.address]);
  if (t.fuel) fields.push(["🛢 Топливо", t.fuel]);
  fields.push(["🚗 Авто", `${t.brand} · ${t.plate}`]);
  if (t.price) fields.push(["💰 Сумма", t.price + "₽"]);
  fields.push(["🪣 Канистры", t.canisters ? "можно" : "нельзя"]);
  const rows = fields.map(f => `<div class="field"><span>${esc(f[0])}</span><span>${esc(f[1])}</span></div>`).join("");
  return h(`<div class="talon">
    <div class="muted">Ваш код-талон</div>
    <div class="code">${esc(t.code)}</div>
    ${rows}
    <p class="small muted" style="margin-top:10px">Покажите код сотруднику строго в своё время. Талон именной.</p>
  </div>`);
}

async function doCancel() {
  if (!(await confirmMsg("Отменить запись? Окно освободится для других."))) return;
  try {
    const r = await api("/api/talon/cancel", "POST");
    if (r.result === "too_late") alertMsg("Слишком поздно для безопасной отмены.");
    else { toast("Запись отменена"); reset(screenHome); }
  } catch (e) { alertMsg("Не удалось отменить."); }
}

// ========== ВЫБОР АЗС ==========
async function screenStations() {
  mount(h(`<div class="muted center">Загрузка АЗС…</div>`));
  let data;
  try { data = await api("/api/stations"); } catch (e) { if (e.data && e.data.error === "not_registered") { reset(screenRegister); return; } alertMsg("Ошибка загрузки."); back(); return; }
  if (data.error === "booking_disabled") { mount(h(`<div class="error-box">⏸ Запись временно приостановлена.</div>`)); return; }
  if (data.error === "blocked") { const n = h(`<div></div>`); n.appendChild(blockBox(data.block)); const b = h(`<button class="btn-secondary">◀️ Назад</button>`); b.onclick = back; n.appendChild(b); mount(n); return; }
  const node = h(`<div><h1>⛽ Выберите АЗС</h1><div id="list"></div></div>`);
  const list = node.querySelector("#list");
  if (!data.stations.length) list.appendChild(h(`<p class="muted">В вашем городе пока нет АЗС.</p>`));
  data.stations.forEach(s => {
    const dot = s.has ? "🟢" : "🔴";
    const item = h(`<div class="list-item"><div><div>${dot} ${esc(s.name)}</div><div class="meta">${esc(s.label)}</div></div><div>›</div></div>`);
    item.onclick = () => { if (s.paused) return alertMsg("⏸ Запись на эту АЗС временно приостановлена"); go(() => screenRounds(s.id, s.name)); };
    list.appendChild(item);
  });
  mount(node);
}

// ========== ВЫБОР РАЗДАЧИ (топливо/дата) ==========
async function screenRounds(stationId, stationName) {
  mount(h(`<div class="muted center">Загрузка…</div>`));
  let data;
  try { data = await api(`/api/stations/${stationId}/rounds`); }
  catch (e) { alertMsg(e.data && e.data.error === "paused" ? "АЗС на паузе" : "Записи нет"); back(); return; }
  if (!data.rounds.length) { alertMsg("Свободных раздач нет."); back(); return; }
  if (data.rounds.length === 1) { screenWindows(data.rounds[0].id); return; }
  const node = h(`<div><h1>🛢 ${esc(stationName)}</h1><p class="muted">Выберите топливо/дату:</p><div id="list"></div></div>`);
  const list = node.querySelector("#list");
  data.rounds.forEach(r => {
    const item = h(`<div class="list-item"><div><div>${esc(r.label)}</div><div class="meta">Свободно: ${r.free}</div></div><div>›</div></div>`);
    item.onclick = () => go(() => screenWindows(r.id));
    list.appendChild(item);
  });
  mount(node);
}

// ========== ВЫБОР ОКНА ==========
async function screenWindows(roundId) {
  async function render() {
    mount(h(`<div class="muted center">Загрузка времени…</div>`));
    let data;
    try { data = await api(`/api/rounds/${roundId}/windows`); } catch (e) { alertMsg("Ошибка загрузки."); back(); return; }
    const node = h(`<div><h1>🕐 Выберите время</h1><p class="muted">${esc(data.fuel || "")}</p><div class="slot-grid" id="grid"></div></div>`);
    const grid = node.querySelector("#grid");
    if (!data.windows.length) {
      node.appendChild(h(`<div class="error-box">⏸ Все код-талоны разобраны. Ожидайте новые.</div>`));
    } else {
      data.windows.forEach(w => {
        const s = h(`<div class="slot">🕐 ${esc(w.time)}</div>`);
        s.onclick = () => claim(roundId, w.id, render);
        grid.appendChild(s);
      });
    }
    const refresh = h(`<button class="btn-secondary">🔄 Обновить</button>`);
    refresh.onclick = render;
    node.appendChild(refresh);
    mount(node);
  }
  render();
}

async function claim(roundId, windowId, rerender) {
  try {
    const r = await api(`/api/rounds/${roundId}/claim`, "POST", { window_id: windowId });
    switch (r.result) {
      case "ok": ME.talon = r.talon; toast("🎉 Талон получен!"); if (tg && tg.HapticFeedback) tg.HapticFeedback.notificationOccurred("success"); reset(screenHome); break;
      case "already": alertMsg("У вас уже есть активный талон. Отмените его, чтобы записаться заново."); reset(screenHome); break;
      case "taken": alertMsg("⏰ Это окно уже занято. Выберите другое."); rerender(); break;
      case "soldout": alertMsg("⏸ Все код-талоны разобраны."); rerender(); break;
      case "expired": alertMsg("⏰ Это окно уже прошло."); rerender(); break;
      case "closed": alertMsg("Запись закрыта."); reset(screenHome); break;
      case "processing": alertMsg("Обрабатываю предыдущее нажатие, повторите."); break;
      default: alertMsg("Не удалось получить талон."); rerender();
    }
  } catch (e) { alertMsg("Ошибка. Попробуйте ещё раз."); }
}

// ========== АДМИН-ПАНЕЛЬ ==========
const ADMIN_TABS = [
  ["rounds", "Раздачи"], ["create", "Создать"], ["stations", "АЗС"],
  ["fuels", "Топливо"], ["cities", "Города"], ["broadcast", "Рассылка"],
  ["ban", "Бан"], ["admins", "Админы"], ["stats", "Статистика"],
];
let adminTab = "rounds";

function screenAdmin() {
  const node = h(`<div><h1>🛠 Админ-панель</h1><div class="tabs" id="tabs"></div><div id="adminBody"></div></div>`);
  const tabs = node.querySelector("#tabs");
  ADMIN_TABS.forEach(([id, name]) => {
    const t = h(`<div class="tab ${id === adminTab ? "active" : ""}">${esc(name)}</div>`);
    t.onclick = () => { adminTab = id; screenAdmin(); };
    tabs.appendChild(t);
  });
  mount(node);
  renderAdminTab(node.querySelector("#adminBody"));
}

async function renderAdminTab(body) {
  body.innerHTML = `<div class="muted center">Загрузка…</div>`;
  try {
    if (adminTab === "rounds") return adminRounds(body);
    if (adminTab === "create") return adminCreate(body);
    if (adminTab === "stations") return adminStations(body);
    if (adminTab === "fuels") return adminFuels(body);
    if (adminTab === "cities") return adminCities(body);
    if (adminTab === "broadcast") return adminBroadcast(body);
    if (adminTab === "ban") return adminBan(body);
    if (adminTab === "admins") return adminAdmins(body);
    if (adminTab === "stats") return adminStats(body);
  } catch (e) { body.innerHTML = `<div class="error-box">Ошибка загрузки раздела.</div>`; }
}

// --- Статистика + тумблер + экспорт ---
async function adminStats(body) {
  const ov = await api("/api/admin/overview");
  const s = ov.stats;
  body.innerHTML = "";
  const toggle = h(`<button class="${ov.booking_enabled ? "btn-danger" : ""}">${ov.booking_enabled ? "🔴 Выключить запись" : "🟢 Включить запись"}</button>`);
  toggle.onclick = async () => { await api("/api/admin/booking", "POST", { enabled: !ov.booking_enabled }); toast("Готово"); renderAdminTab(body); };
  body.appendChild(toggle);
  const freeze = h(`<div class="card">
    <label>❄️ Заморозка после талона (дней; 0 — выкл, 1 — сутки, 3 — три дня, 7 — неделя)</label>
    <div class="row"><input id="fd" type="number" inputmode="numeric" value="${ov.freeze_days}" /><button id="fs" style="width:auto;margin:0">OK</button></div>
  </div>`);
  freeze.querySelector("#fs").onclick = async () => {
    const dv = Number(freeze.querySelector("#fd").value);
    await api("/api/admin/freeze", "POST", { days: dv >= 0 ? dv : 0 });
    toast("Заморозка сохранена");
  };
  body.appendChild(freeze);
  body.appendChild(h(`<div class="card">
    <div class="kv"><span>👥 Пользователей</span><span>${s.total_users}</span></div>
    <div class="kv"><span>🚗 С авто</span><span>${s.registered}</span></div>
    <div class="kv"><span>🚫 Забанено</span><span>${s.banned}</span></div>
    <div class="kv"><span>🎫 Активных талонов</span><span>${s.issued}</span></div>
    <div class="kv"><span>❌ Отменено</span><span>${s.cancelled}</span></div>
    <div class="kv"><span>🪟 Свободных окон</span><span>${s.free_windows}</span></div>
  </div>`));
  const e1 = h(`<button class="btn-secondary">📥 Экспорт талонов (в чат)</button>`);
  e1.onclick = async () => { await api("/api/admin/export/talons"); toast("Файл отправлен в чат с ботом"); };
  const e2 = h(`<button class="btn-secondary">👥 Список пользователей (в чат)</button>`);
  e2.onclick = async () => { await api("/api/admin/export/users"); toast("Файл отправлен в чат с ботом"); };
  body.appendChild(e1); body.appendChild(e2);
}

// --- Раздачи ---
async function adminRounds(body) {
  const rounds = await api("/api/admin/rounds");
  body.innerHTML = "";
  if (!rounds.length) body.appendChild(h(`<p class="muted">Раздач пока нет. Создайте во вкладке «Создать».</p>`));
  rounds.forEach(r => {
    const badge = r.status === "open" ? `<span class="badge green">открыта</span>` : (r.status === "draft" ? `<span class="badge gray">черновик</span>` : `<span class="badge red">закрыта</span>`);
    const card = h(`<div class="card">
      <div class="row between"><b>${esc(r.station)}${r.fuel ? " · " + esc(r.fuel) : ""}</b>${badge}</div>
      <div class="meta small muted">${esc(r.date)} · ${esc(r.work)} · ${r.interval_min} мин · ${r.price ? r.price + "₽" : "без цены"}</div>
      <div class="kv"><span>Мест/выдано/свободно</span><span>${r.places_total} / ${r.issued} / ${r.free}</span></div>
      <div class="btn-row"></div>
    </div>`);
    const br = card.querySelector(".btn-row");
    const toggle = h(`<button class="${r.status === "open" ? "btn-danger" : ""}">${r.status === "open" ? "Закрыть" : "Открыть"}</button>`);
    toggle.onclick = async () => { await api(`/api/admin/rounds/${r.id}/${r.status === "open" ? "close" : "open"}`, "POST"); toast("Готово"); renderAdminTab(body); };
    const places = h(`<button class="btn-secondary">Мест</button>`);
    places.onclick = async () => {
      const v = await askNumber("Новое количество мест:");
      if (v == null) return;
      const res = await api(`/api/admin/rounds/${r.id}/places`, "POST", { places: v });
      toast("Мест: " + res.places + (res.note ? " — " + res.note : "")); renderAdminTab(body);
    };
    const del = h(`<button class="btn-danger">Удалить</button>`);
    del.onclick = async () => { if (await confirmMsg("Удалить раздачу и все её талоны?")) { await api(`/api/admin/rounds/${r.id}/delete`, "POST"); toast("Удалено"); renderAdminTab(body); } };
    br.appendChild(toggle); br.appendChild(places); br.appendChild(del);
    body.appendChild(card);
  });
}

// --- Создать раздачу ---
async function adminCreate(body) {
  const [cities, fuels] = await Promise.all([api("/api/admin/cities"), api("/api/admin/fuels")]);
  body.innerHTML = "";
  const cityOpts = cities.map(c => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
  const fuelOpts = `<option value="">Без выбора топлива</option>` + fuels.map(f => `<option value="${f.id}" data-price="${f.price || ""}">${esc(f.name)}${f.price ? " (" + f.price + "₽)" : ""}</option>`).join("");
  const today = new Date(); const tom = new Date(Date.now() + 86400000);
  const iso = d => d.toISOString().slice(0, 10);
  const form = h(`<div>
    <label>Город</label><select id="city">${cityOpts}</select>
    <label>АЗС</label><select id="station"></select>
    <label>Топливо</label><select id="fuel">${fuelOpts}</select>
    <label>Дата</label><input id="date" type="date" value="${iso(tom)}" min="${iso(today)}" />
    <label>Количество мест</label><input id="places" type="number" inputmode="numeric" placeholder="100" />
    <label>Часы работы окон</label>
    <div class="row"><input id="ws" placeholder="08:00" /><input id="we" placeholder="20:00" /></div>
    <label>Интервал, мин</label><input id="interval" type="number" inputmode="numeric" placeholder="30" />
    <label>Цена, ₽ (пусто — из топлива, 0 — без цены)</label><input id="price" type="number" inputmode="numeric" />
    <div class="checkbox-row"><input type="checkbox" id="open" checked /><label for="open" style="margin:0">Открыть запись сразу</label></div>
    <button id="create">Создать раздачу</button>
  </div>`);
  const stationSel = form.querySelector("#station");
  const fuelSel = form.querySelector("#fuel");
  const priceInp = form.querySelector("#price");
  async function loadStations() {
    const list = await api("/api/admin/stations?city_id=" + form.querySelector("#city").value);
    stationSel.innerHTML = list.map(s => `<option value="${s.id}" data-ws="${s.work_start}" data-we="${s.work_end}" data-int="${s.interval_min}">${esc(s.name)}</option>`).join("");
    applyStationDefaults();
  }
  function applyStationDefaults() {
    const o = stationSel.selectedOptions[0]; if (!o) return;
    form.querySelector("#ws").value = o.dataset.ws || "08:00";
    form.querySelector("#we").value = o.dataset.we || "20:00";
    form.querySelector("#interval").value = o.dataset.int || "30";
  }
  fuelSel.onchange = () => { const o = fuelSel.selectedOptions[0]; if (o && o.dataset.price) priceInp.placeholder = "из топлива: " + o.dataset.price; };
  form.querySelector("#city").onchange = loadStations;
  stationSel.onchange = applyStationDefaults;
  await loadStations();
  form.querySelector("#create").onclick = async () => {
    const payload = {
      station_id: Number(stationSel.value),
      fuel_type_id: fuelSel.value ? Number(fuelSel.value) : null,
      date: form.querySelector("#date").value,
      places: Number(form.querySelector("#places").value),
      work_start: form.querySelector("#ws").value.trim(),
      work_end: form.querySelector("#we").value.trim(),
      interval_min: Number(form.querySelector("#interval").value),
      price: form.querySelector("#price").value !== "" ? Number(form.querySelector("#price").value) : null,
      open: form.querySelector("#open").checked,
    };
    if (!payload.station_id) return alertMsg("Выберите АЗС.");
    if (!payload.places) return alertMsg("Укажите количество мест.");
    try {
      const r = await api("/api/admin/rounds", "POST", payload);
      toast(`✅ Создано окон: ${r.windows}`);
      adminTab = "rounds"; screenAdmin();
    } catch (e) { alertMsg("Не удалось создать (возможно, раздача на эту АЗС/топливо/дату уже есть)."); }
  };
  body.appendChild(form);
}

// --- АЗС ---
async function adminStations(body) {
  const cities = await api("/api/admin/cities");
  body.innerHTML = "";
  const sel = h(`<select id="city">${cities.map(c => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select>`);
  body.appendChild(h(`<label>Город</label>`)); body.appendChild(sel);
  const listBox = h(`<div id="stlist"></div>`); body.appendChild(listBox);
  async function load() {
    listBox.innerHTML = "";
    const list = await api("/api/admin/stations?city_id=" + sel.value);
    list.forEach(s => {
      const status = s.is_paused ? `<span class="badge gray">пауза</span>` : (s.is_active ? `<span class="badge green">активна</span>` : `<span class="badge red">выкл</span>`);
      const card = h(`<div class="card"><div class="row between"><b>${esc(s.name)}</b>${status}</div>
        <div class="meta small muted">${esc(s.address || "без адреса")} · ${esc(s.work_start)}–${esc(s.work_end)} · ${s.interval_min} мин</div>
        <div class="btn-row"></div></div>`);
      const br = card.querySelector(".btn-row");
      const p = h(`<button class="btn-secondary">${s.is_paused ? "▶️ Снять паузу" : "⏸ Пауза"}</button>`);
      p.onclick = async () => { await api(`/api/admin/stations/${s.id}/pause`, "POST"); load(); };
      const a = h(`<button class="btn-secondary">${s.is_active ? "Выключить" : "Включить"}</button>`);
      a.onclick = async () => { await api(`/api/admin/stations/${s.id}/active`, "POST"); load(); };
      const d = h(`<button class="btn-danger">Удалить</button>`);
      d.onclick = async () => { if (await confirmMsg("Удалить АЗС со всеми её раздачами?")) { await api(`/api/admin/stations/${s.id}/delete`, "POST"); load(); } };
      br.appendChild(p); br.appendChild(a); br.appendChild(d);
      listBox.appendChild(card);
    });
    const add = h(`<button>➕ Добавить АЗС</button>`);
    add.onclick = () => stationForm(sel.value, load);
    listBox.appendChild(add);
  }
  sel.onchange = load;
  await load();
}

function stationForm(cityId, done) {
  const form = h(`<div class="card">
    <label>Название</label><input id="name" />
    <label>Адрес (необязательно)</label><input id="addr" />
    <label>Часы работы</label><div class="row"><input id="ws" value="08:00" /><input id="we" value="20:00" /></div>
    <label>Интервал, мин</label><input id="int" type="number" value="30" />
    <div class="btn-row"><button id="ok">Создать</button><button class="btn-secondary" id="cancel">Отмена</button></div>
  </div>`);
  form.querySelector("#cancel").onclick = done;
  form.querySelector("#ok").onclick = async () => {
    const name = form.querySelector("#name").value.trim();
    if (!name) return alertMsg("Укажите название.");
    await api("/api/admin/stations", "POST", {
      city_id: Number(cityId), name, address: form.querySelector("#addr").value.trim(),
      work_start: form.querySelector("#ws").value.trim(), work_end: form.querySelector("#we").value.trim(),
      interval_min: Number(form.querySelector("#int").value),
    });
    toast("АЗС добавлена"); done();
  };
  const body = document.getElementById("adminBody"); body.appendChild(form); form.scrollIntoView({ behavior: "smooth" });
}

// --- Топливо ---
async function adminFuels(body) {
  const fuels = await api("/api/admin/fuels");
  body.innerHTML = "";
  fuels.forEach(f => {
    const status = f.is_active ? `<span class="badge green">вкл</span>` : `<span class="badge red">выкл</span>`;
    const card = h(`<div class="card"><div class="row between"><b>${esc(f.name)}</b>${status}</div>
      <div class="kv"><span>Цена</span><span>${f.price ? f.price + "₽" : "не задана"}</span></div><div class="btn-row"></div></div>`);
    const br = card.querySelector(".btn-row");
    const price = h(`<button class="btn-secondary">💰 Цена</button>`);
    price.onclick = async () => { const v = await askNumber("Цена в рублях (0 — без цены):"); if (v == null) return; await api(`/api/admin/fuels/${f.id}`, "POST", { price: v }); toast("Готово"); renderAdminTab(body); };
    const tog = h(`<button class="btn-secondary">${f.is_active ? "Выключить" : "Включить"}</button>`);
    tog.onclick = async () => { await api(`/api/admin/fuels/${f.id}`, "POST", { is_active: !f.is_active }); renderAdminTab(body); };
    const del = h(`<button class="btn-danger">Удалить</button>`);
    del.onclick = async () => { if (!(await confirmMsg("Удалить вид топлива?"))) return; try { await api(`/api/admin/fuels/${f.id}/delete`, "POST"); renderAdminTab(body); } catch (e) { alertMsg("Нельзя удалить: используется в раздачах."); } };
    br.appendChild(price); br.appendChild(tog); br.appendChild(del);
    body.appendChild(card);
  });
  const form = h(`<div class="card"><label>Новый вид топлива</label><input id="fname" placeholder="АИ-92" /><input id="fprice" type="number" placeholder="Цена, ₽ (необязательно)" style="margin-top:8px" /><button id="add">Добавить</button></div>`);
  form.querySelector("#add").onclick = async () => {
    const name = form.querySelector("#fname").value.trim(); if (!name) return alertMsg("Укажите название.");
    const price = form.querySelector("#fprice").value; await api("/api/admin/fuels", "POST", { name, price: price ? Number(price) : null });
    toast("Добавлено"); renderAdminTab(body);
  };
  body.appendChild(form);
}

// --- Города ---
async function adminCities(body) {
  const cities = await api("/api/admin/cities");
  body.innerHTML = "";
  cities.forEach(c => {
    const card = h(`<div class="list-item"><div>${c.is_active ? "🟢" : "🔴"} ${esc(c.name)}</div><button class="btn-ghost" style="width:auto;margin:0">${c.is_active ? "выключить" : "включить"}</button></div>`);
    card.querySelector("button").onclick = async () => { await api(`/api/admin/cities/${c.id}/toggle`, "POST"); renderAdminTab(body); };
    body.appendChild(card);
  });
  const form = h(`<div class="card"><label>Новый город</label><input id="cname" placeholder="Симферополь" /><button id="add">Добавить</button></div>`);
  form.querySelector("#add").onclick = async () => { const name = form.querySelector("#cname").value.trim(); if (!name) return alertMsg("Укажите название."); await api("/api/admin/cities", "POST", { name }); toast("Добавлено"); renderAdminTab(body); };
  body.appendChild(form);
}

// --- Рассылка ---
function adminBroadcast(body) {
  body.innerHTML = "";
  const form = h(`<div><label>Текст рассылки (всем, кроме админов)</label><textarea id="text" placeholder="Текст сообщения…"></textarea><button id="send">📣 Отправить всем</button></div>`);
  form.querySelector("#send").onclick = async () => {
    const text = form.querySelector("#text").value.trim(); if (!text) return alertMsg("Введите текст.");
    if (!(await confirmMsg("Отправить рассылку всем пользователям?"))) return;
    await api("/api/admin/broadcast", "POST", { text }); toast("📤 Рассылка запущена"); form.querySelector("#text").value = "";
  };
  body.appendChild(form);
}

// --- Бан ---
function adminBan(body) {
  body.innerHTML = "";
  const form = h(`<div><label>@ник или ID пользователя</label><input id="t" placeholder="@username или 123456" />
    <div class="btn-row"><button class="btn-danger" id="ban">Забанить</button><button id="unban">Разбанить</button></div>
    <p class="muted small">По нику находятся только те, кто запускал бота.</p></div>`);
  async function act(ban) {
    const target = form.querySelector("#t").value.trim(); if (!target) return alertMsg("Укажите @ник или ID.");
    try { const r = await api("/api/admin/ban", "POST", { target, ban }); toast((ban ? "🚫 Забанен: " : "✅ Разбанен: ") + (r.username ? "@" + r.username : r.user_id)); }
    catch (e) { if (e.data && e.data.error === "is_admin") alertMsg("Нельзя забанить админа."); else alertMsg((e.data && e.data.note) || "Пользователь не найден."); }
  }
  form.querySelector("#ban").onclick = () => act(true);
  form.querySelector("#unban").onclick = () => act(false);
  body.appendChild(form);
}

// --- Админы ---
async function adminAdmins(body) {
  const data = await api("/api/admin/admins");
  body.innerHTML = "";
  data.admins.forEach(a => {
    const item = h(`<div class="list-item"><div><code>${a.user_id}</code> ${a.role === "super" ? "⭐ super" : "admin"}</div></div>`);
    if (data.is_super && a.role !== "super") {
      const del = h(`<button class="btn-ghost" style="width:auto;margin:0">снять</button>`);
      del.onclick = async () => { if (await confirmMsg("Снять админа?")) { await api(`/api/admin/admins/${a.user_id}/delete`, "POST"); renderAdminTab(body); } };
      item.appendChild(del);
    }
    body.appendChild(item);
  });
  if (data.is_super) {
    const form = h(`<div class="card"><label>Добавить админа (@ник или ID)</label><input id="t" placeholder="@username или 123456" /><button id="add">Добавить</button></div>`);
    form.querySelector("#add").onclick = async () => {
      const target = form.querySelector("#t").value.trim(); if (!target) return alertMsg("Укажите @ник или ID.");
      try { await api("/api/admin/admins", "POST", { target }); toast("Добавлен"); renderAdminTab(body); }
      catch (e) { alertMsg((e.data && e.data.note) || "Пользователь не найден."); }
    };
    body.appendChild(form);
  } else {
    body.appendChild(h(`<p class="muted">Управление админами доступно только super-админам.</p>`));
  }
}

// --- ввод числа (простая форма поверх) ---
function askNumber(title) {
  return new Promise(res => {
    const ov = h(`<div class="toast" style="bottom:auto;top:30%;width:80%;max-width:320px">
      <div style="margin-bottom:8px">${esc(title)}</div>
      <input id="n" type="number" inputmode="numeric" style="color:#000" />
      <div class="btn-row" style="margin-top:8px"><button id="ok" style="margin:0">OK</button><button id="c" class="btn-secondary" style="margin:0;color:#000">Отмена</button></div>
    </div>`);
    ov.querySelector("#ok").onclick = () => { const v = ov.querySelector("#n").value; ov.remove(); res(v === "" ? null : Number(v)); };
    ov.querySelector("#c").onclick = () => { ov.remove(); res(null); };
    document.body.appendChild(ov); ov.querySelector("#n").focus();
  });
}

boot();
