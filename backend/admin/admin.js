(() => {
  "use strict";

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (n) => new Intl.NumberFormat("ru-RU").format(Number(n) || 0);
  const bytes = (n) => {
    n = Number(n) || 0;
    if (n < 1024) return n + " Б";
    if (n < 1024 ** 2) return (n / 1024).toFixed(1) + " КБ";
    if (n < 1024 ** 3) return (n / 1024 ** 2).toFixed(1) + " МБ";
    return (n / 1024 ** 3).toFixed(2) + " ГБ";
  };
  const dt = (iso) => {
    if (!iso) return "—";
    const d = new Date(iso);
    if (isNaN(d)) return String(iso);
    return d.toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
  };
  const day = (iso) => (iso ? String(iso).slice(0, 10).split("-").reverse().join(".") : "—");
  const secs = (n) => {
    n = Number(n) || 0;
    const d = Math.floor(n / 86400), h = Math.floor((n % 86400) / 3600), m = Math.floor((n % 3600) / 60);
    return d ? `${d} д ${h} ч` : h ? `${h} ч ${m} мин` : `${m} мин`;
  };
  const ms = (n) => (Number(n) ? (Number(n) / 1000).toFixed(1) + " с" : "—");

  const EVENT_LABELS = {
    recap_request: "Запрос рекапа",
    generation_start: "Начало генерации",
    generation_ok: "Рекап создан",
    generation_error: "Ошибка генерации",
    recap_open: "Открытие рекапа",
    cache_hit: "Отдача из кэша",
    csv_import_ok: "CSV импортирован",
    csv_import_error: "Ошибка CSV",
    youtube_error: "Ошибка YouTube API",
    quota_exceeded: "Квота исчерпана",
    recap_update: "Обновление рекапа",
    recap_delete: "Удаление рекапа",
    cache_clear: "Очистка кэша",
    admin_login: "Вход администратора",
    admin_login_failed: "Неудачный вход",
    settings_change: "Изменение настроек",
    backend_start: "Запуск backend",
    backend_stop: "Остановка backend",
    import_saved: "Сохранена расширенная версия",
    import_delete: "Удалена расширенная версия",
    backup_created: "Резервная копия",
    backup_error: "Ошибка резервной копии",
    queue_full: "Очередь заполнена",
    rate_limited: "Лимит запросов",
  };
  const TITLES = {
    overview: ["Обзор", "Сводка по сохранённым итогам"],
    recaps: ["Рекапы", "Сохранённые публичные версии"],
    youtube: ["YouTube API", "Расчётный расход квоты"],
    server: ["Сервер", "Состояние VPS и backend"],
    cache: ["Кэш и данные", "Хранение и резервные копии"],
    events: ["Журнал событий", "Структурированные логи сервиса"],
    settings: ["Настройки", "Применяются без публикации frontend"],
  };

  const state = {
    csrf: sessionStorage.getItem("recap_csrf") || "",
    view: "overview",
    rc: { page: 1, perPage: 25, q: "", status: "", csv: "", visibility: "", from: "", to: "" },
    ev: { page: 1, perPage: 50, type: "", level: "", q: "", from: "", to: "" },
    settings: null,
    loading: false,
  };

  // ---------------------------------------------------------------- api
  async function api(path, opts = {}) {
    const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
    if (state.csrf) headers["X-CSRF-Token"] = state.csrf;
    const r = await fetch(path, {
      method: opts.method || "GET",
      credentials: "same-origin",
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
    let data = {};
    try { data = await r.json(); } catch (e) { data = {}; }
    if (r.status === 401) {
      showLogin();
      throw new Error("Требуется вход.");
    }
    if (!r.ok) throw new Error((data.error && data.error.message) || "Ошибка " + r.status);
    return data;
  }

  function toast(text, isError = false) {
    const t = $("#toast");
    t.textContent = text;
    t.className = "toast" + (isError ? " err" : "");
    t.hidden = false;
    clearTimeout(toast._t);
    toast._t = setTimeout(() => { t.hidden = true; }, 3600);
  }

  function updatedNow() {
    $("#updated").textContent = "Обновлено " + new Date().toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  }

  // ---------------------------------------------------------------- auth
  function showLogin() {
    $("#app").hidden = true;
    $("#login").hidden = false;
    $("#drawer").hidden = true;
    setTimeout(() => $("#password") && $("#password").focus(), 30);
  }

  function showApp() {
    $("#login").hidden = true;
    $("#app").hidden = false;
  }

  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("#login-btn");
    const err = $("#login-error");
    err.textContent = "";
    btn.disabled = true;
    btn.textContent = "Вход…";
    try {
      const r = await fetch("/api/admin/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ password: $("#password").value }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error((data.error && data.error.message) || "Не удалось войти.");
      state.csrf = data.csrf;
      sessionStorage.setItem("recap_csrf", state.csrf);
      $("#password").value = "";
      showApp();
      go(location.hash.replace("#", "") || "overview", false);
    } catch (ex) {
      err.textContent = ex.message;
    } finally {
      btn.disabled = false;
      btn.textContent = "Войти";
    }
  });

  $("#logout").addEventListener("click", async () => {
    try { await api("/api/admin/logout", { method: "POST" }); } catch (e) {}
    state.csrf = "";
    sessionStorage.removeItem("recap_csrf");
    showLogin();
  });

  // ---------------------------------------------------------------- navigation
  function go(view, push = true) {
    if (!TITLES[view]) view = "overview";
    state.view = view;
    $$("#nav button").forEach((b) => b.classList.toggle("on", b.dataset.view === view));
    $$(".view").forEach((v) => { v.hidden = v.id !== "view-" + view; });
    $("#title").textContent = TITLES[view][0];
    $("#subtitle").textContent = TITLES[view][1];
    if (push && location.hash !== "#" + view) history.replaceState(null, "", "#" + view);
    loadView(view);
  }

  $$("#nav button").forEach((b) => b.addEventListener("click", () => go(b.dataset.view)));
  $$("[data-go]").forEach((b) => b.addEventListener("click", () => go(b.dataset.go)));
  window.addEventListener("hashchange", () => go(location.hash.replace("#", "") || "overview", false));
  $("#refresh").addEventListener("click", () => loadView(state.view, true));

  function loadView(view, force) {
    if (state.loading && !force) return;
    const fn = {
      overview: loadOverview,
      recaps: loadRecaps,
      youtube: loadYouTube,
      server: loadServer,
      cache: loadCache,
      events: loadEvents,
      settings: loadSettings,
    }[view];
    if (fn) fn().catch((e) => toast(e.message, true));
  }

  // ---------------------------------------------------------------- charts
  function chartBox(el, svg, empty) {
    el.innerHTML = empty ? `<div class="chart-empty">${esc(empty)}</div>` : `<div class="chart">${svg}</div>`;
  }

  function barChart(el, points, key, colorClass = "") {
    const data = points.map((p) => ({ x: p.date, y: Number(p[key]) || 0 }));
    if (!data.some((d) => d.y > 0)) return chartBox(el, "", "Пока нет данных");
    const W = 600, H = 150, L = 28, R = 6, T = 8, B = 22;
    const max = Math.max(1, ...data.map((d) => d.y));
    const bw = (W - L - R) / data.length;
    let g = "";
    for (let i = 0; i <= 3; i++) {
      const y = T + (H - T - B) * (i / 3);
      const v = Math.round(max * (1 - i / 3));
      g += `<line x1="${L}" y1="${y}" x2="${W - R}" y2="${y}" stroke="#2b2b2b"/>`;
      g += `<text x="2" y="${y + 3}" class="lbl">${v >= 1000 ? (v / 1000).toFixed(1) + "k" : v}</text>`;
    }
    data.forEach((d, i) => {
      const h = Math.max(d.y ? 2 : 0, (d.y / max) * (H - T - B));
      const x = L + i * bw + bw * 0.18;
      const y = H - B - h;
      const cls = d.y === max && d.y > 0 ? "hi" : colorClass;
      g += `<rect class="bar ${cls}" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${(bw * 0.64).toFixed(1)}" height="${h.toFixed(1)}" rx="2"/>`;
      if (i % Math.ceil(data.length / 5) === 0 || i === data.length - 1) {
        const label = d.x.slice(5).split("-").reverse().join(".");
        g += `<text x="${(x + bw * 0.32).toFixed(1)}" y="${H - 5}" text-anchor="middle" class="lbl">${label}</text>`;
      }
    });
    chartBox(el, `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img">${g}</svg>`);
  }

  function lineChart(el, points, key) {
    const data = points.map((p) => ({ x: p.date, y: Number(p[key]) || 0 }));
    if (!data.some((d) => d.y > 0)) return chartBox(el, "", "Пока нет данных");
    const W = 600, H = 150, L = 30, R = 6, T = 8, B = 22;
    const max = Math.max(1, ...data.map((d) => d.y));
    const X = (i) => L + (i / Math.max(1, data.length - 1)) * (W - L - R);
    const Y = (v) => T + (1 - v / max) * (H - T - B);
    let g = "";
    for (let i = 0; i <= 3; i++) {
      const y = T + (H - T - B) * (i / 3);
      const v = Math.round(max * (1 - i / 3));
      g += `<line x1="${L}" y1="${y}" x2="${W - R}" y2="${y}" stroke="#2b2b2b"/>`;
      g += `<text x="2" y="${y + 3}" class="lbl">${v >= 1000 ? (v / 1000).toFixed(1) + "k" : v}</text>`;
    }
    const pts = data.map((d, i) => `${X(i).toFixed(1)},${Y(d.y).toFixed(1)}`).join(" ");
    const area = `${L},${H - B} ${pts} ${W - R},${H - B}`;
    g += `<polygon class="area" points="${area}"/><polyline class="ln" points="${pts}"/>`;
    data.forEach((d, i) => {
      if (d.y > 0) g += `<circle cx="${X(i).toFixed(1)}" cy="${Y(d.y).toFixed(1)}" r="2" fill="#ff0033"/>`;
      if (i % Math.ceil(data.length / 5) === 0 || i === data.length - 1) {
        const label = d.x.slice(5).split("-").reverse().join(".");
        g += `<text x="${X(i).toFixed(1)}" y="${H - 5}" text-anchor="middle" class="lbl">${label}</text>`;
      }
    });
    chartBox(el, `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img">${g}</svg>`);
  }

  function kpi(items) {
    return items.map((i) => `<div class="box"><small>${esc(i[0])}</small><b>${esc(i[1])}</b>${i[2] ? `<span>${esc(i[2])}</span>` : ""}</div>`).join("");
  }

  function statusChip(status, hidden) {
    if (hidden) return `<span class="chip warn">скрыт</span>`;
    if (status === "ready") return `<span class="chip ok">готов</span>`;
    if (status === "stale") return `<span class="chip warn">устарел</span>`;
    if (status === "error") return `<span class="chip err">ошибка</span>`;
    return `<span class="chip">${esc(status || "—")}</span>`;
  }

  function levelChip(level) {
    const cls = level === "error" ? "err" : level === "warn" ? "warn" : "info";
    return `<span class="chip ${cls}">${esc(level)}</span>`;
  }

  function eventLabel(t) { return EVENT_LABELS[t] || t; }

  // ---------------------------------------------------------------- overview
  async function loadOverview() {
    state.loading = true;
    try {
      const d = await api("/api/admin/overview");
      const t = d.totals;
      $("#overview-kpi").innerHTML = kpi([
        ["Рекапов", fmt(t.recaps), "в базе"],
        ["Уникальных каналов", fmt(t.channels)],
        ["Сегодня", fmt(t.today), "новых рекапов"],
        ["За неделю", fmt(t.week)],
        ["За месяц", fmt(t.month)],
        ["С CSV", fmt(t.csv_recaps), t.csv_percent + "% от всех"],
        ["Открытий", fmt(t.opens)],
        ["Генераций", fmt(t.generations)],
        ["Размер БД", bytes(t.db_size)],
        ["Кэш", bytes(t.cache_size)],
        ["Квота", fmt(t.quota_used) + " / " + fmt(t.quota_limit), t.quota_percent + "%"],
        ["Очередь", fmt(d.service.queue.active) + " / " + fmt(d.service.queue.queue), "активно / ждёт"],
      ]);
      barChart($("#chart-recaps"), d.series, "recaps");
      barChart($("#chart-opens"), d.series, "opens");
      barChart($("#chart-csv"), d.series, "csv");
      barChart($("#chart-cache"), d.series, "cache_hits");
      lineChart($("#chart-quota"), d.series, "quota");
      const ev = d.recent_events || [];
      $("#overview-events").innerHTML = ev.length
        ? `<div class="table-wrap"><table><thead><tr><th>Время</th><th>Событие</th><th>Канал</th><th>Уровень</th></tr></thead><tbody>${ev
            .map((e) => `<tr><td>${dt(e.ts)}</td><td>${esc(eventLabel(e.type))}</td><td>${esc(e.handle || "—")}</td><td>${levelChip(e.level)}</td></tr>`)
            .join("")}</tbody></table></div>`
        : `<div class="detail-empty">Событий пока нет.</div>`;
      $("#side-dot").className = "dot" + (d.service.status === "ok" ? "" : " err");
      $("#side-status").textContent = d.service.maintenance ? "Обслуживание" : "Сервис работает";
      $("#notice").hidden = !d.service.maintenance;
      $("#notice").textContent = d.service.maintenance ? "Включён режим технического обслуживания." : "";
      updatedNow();
    } finally {
      state.loading = false;
    }
  }

  // ---------------------------------------------------------------- recaps
  function rcQuery() {
    const s = state.rc;
    return new URLSearchParams({
      q: s.q, status: s.status, csv: s.csv, visibility: s.visibility,
      date_from: s.from, date_to: s.to, sort: "created_at", order: "desc",
      page: String(s.page), per_page: String(s.perPage),
    }).toString();
  }

  async function loadRecaps() {
    state.loading = true;
    try {
      const d = await api("/api/admin/recaps?" + rcQuery());
      window.__rcItems = d.items || [];
      $("#rc-total").textContent = `${fmt(d.total)} записей`;
      $("#rc-page").textContent = `Стр. ${d.page} из ${d.pages}`;
      $("#rc-prev").disabled = d.page <= 1;
      $("#rc-next").disabled = d.page >= d.pages;
      const rows = d.items.map((r) => {
        const initial = (r.name || "?").trim()[0] || "?";
        const avatar = r.avatar ? `<img src="${esc(r.avatar)}" alt="" referrerpolicy="no-referrer">` : `<span class="ph">${esc(initial)}</span>`;
        return `<tr data-cid="${esc(r.cid)}">
          <td><div class="chan">${avatar}<span><b>${esc(r.name)}</b><small>${esc(r.handle)}</small></span></div></td>
          <td>${dt(r.created_at)}</td>
          <td>${dt(r.updated_at)}</td>
          <td>${dt(r.last_open_at)}</td>
          <td>${r.csv_used ? `<span class="chip ok">CSV</span>` : `<span class="chip">—</span>`}</td>
          <td>${fmt(r.opens)}</td>
          <td>${bytes(r.data_size)}</td>
          <td>${statusChip(r.status, r.hidden)}</td>
          <td><details class="menu"><summary aria-label="Действия">⋯</summary><div class="pop">
            <button data-act="detail">Подробнее</button>
            <button data-act="open">Открыть рекап</button>
            <button data-act="yt">Открыть YouTube</button>
            <button data-act="copy">Скопировать ссылку</button>
            <button data-act="refresh">Обновить данные</button>
            <button data-act="cache">Очистить кэш</button>
            <button data-act="hide">${r.hidden ? "Показать" : "Скрыть"}</button>
            <button data-act="delete" class="danger">Удалить</button>
          </div></details></td>
        </tr>`;
      }).join("");
      $("#rc-table tbody").innerHTML = rows || `<tr><td colspan="9"><div class="detail-empty">Ничего не найдено.</div></td></tr>`;
      updatedNow();
    } finally {
      state.loading = false;
    }
  }

  function bindRecapFilters() {
    let timer;
    const apply = () => { state.rc.page = 1; loadRecaps().catch((e) => toast(e.message, true)); };
    $("#rc-q").addEventListener("input", (e) => { state.rc.q = e.target.value.trim(); clearTimeout(timer); timer = setTimeout(apply, 280); });
    $("#rc-status").addEventListener("change", (e) => { state.rc.status = e.target.value; apply(); });
    $("#rc-csv").addEventListener("change", (e) => { state.rc.csv = e.target.value; apply(); });
    $("#rc-vis").addEventListener("change", (e) => { state.rc.visibility = e.target.value; apply(); });
    $("#rc-from").addEventListener("change", (e) => { state.rc.from = e.target.value; apply(); });
    $("#rc-to").addEventListener("change", (e) => { state.rc.to = e.target.value; apply(); });
    $("#rc-size").addEventListener("change", (e) => { state.rc.perPage = +e.target.value; state.rc.page = 1; apply(); });
    $("#rc-prev").addEventListener("click", () => { if (state.rc.page > 1) { state.rc.page--; loadRecaps().catch((e) => toast(e.message, true)); } });
    $("#rc-next").addEventListener("click", () => { state.rc.page++; loadRecaps().catch((e) => toast(e.message, true)); });
  }

  async function recapAction(cid, act, row) {
    const r = row || state.rcache || {};
    const item = (window.__rcItems || []).find((x) => x.cid === cid) || r;
    if (act === "detail") return openDetail(cid);
    if (act === "open") return item.public_url ? window.open(item.public_url, "_blank", "noopener") : toast("Ссылка недоступна", true);
    if (act === "yt") return window.open(item.youtube_url || ("https://www.youtube.com/" + (item.handle || "")), "_blank", "noopener");
    if (act === "copy") return copyText(item.public_url, "Ссылка скопирована");
    if (act === "refresh") {
      const ok = await confirmBox("Обновить данные?", "Публичная статистика будет запрошена у YouTube API и заменит сохранённую версию.");
      if (!ok) return;
      const d = await api(`/api/admin/recaps/${encodeURIComponent(cid)}/refresh`, { method: "POST" });
      toast("Обновление запущено");
      if (d.job && d.job.id) pollJob(d.job.id, () => { loadRecaps(); if (!$("#drawer").hidden) openDetail(cid); });
      return;
    }
    if (act === "cache") {
      const ok = await confirmBox("Очистить кэш канала?", "Сохранённый рекап будет удалён. При следующем открытии данные загрузятся заново.");
      if (!ok) return;
      await api(`/api/admin/recaps/${encodeURIComponent(cid)}/cache/clear`, { method: "POST" });
      toast("Кэш очищен");
      loadRecaps();
      return;
    }
    if (act === "hide") {
      const hide = !(item.hidden);
      await api(`/api/admin/recaps/${encodeURIComponent(cid)}/hide`, { method: "POST", body: { hidden: hide } });
      toast(hide ? "Рекап скрыт" : "Рекап снова публичен");
      loadRecaps();
      if (!$("#drawer").hidden) openDetail(cid);
      return;
    }
    if (act === "delete") {
      const ok = await confirmBox("Удалить рекап?", `Будут удалены публичная версия, расширенные версии и запись канала. Действие необратимо.`, "Удалить");
      if (!ok) return;
      await api(`/api/admin/recaps/${encodeURIComponent(cid)}`, { method: "DELETE" });
      toast("Рекап удалён");
      $("#drawer").hidden = true;
      loadRecaps();
    }
  }

  function bindRecapTable() {
    $("#rc-table").addEventListener("click", (e) => {
      const tr = e.target.closest("tr[data-cid]");
      if (!tr) return;
      const btn = e.target.closest("button[data-act]");
      if (!btn) return;
      const cid = tr.dataset.cid;
      const row = (window.__rcItems || []).find((x) => x.cid === cid);
      e.preventDefault();
      const det = btn.closest("details");
      if (det) det.open = false;
      recapAction(cid, btn.dataset.act, row).catch((ex) => toast(ex.message, true));
    });
    $("#rc-table").addEventListener("click", (e) => {
      const tr = e.target.closest("tr[data-cid]");
      if (tr && !e.target.closest("button,details,summary,a")) openDetail(tr.dataset.cid).catch((ex) => toast(ex.message, true));
    });
  }

  function pollJob(id, done) {
    let tries = 0;
    const tick = async () => {
      tries++;
      try {
        const j = await api("/api/jobs/" + encodeURIComponent(id));
        if (j.status === "done") { toast("Готово"); done && done(); return; }
        if (j.status === "error") { toast(j.error_message || "Ошибка генерации", true); done && done(); return; }
        if (tries < 120) setTimeout(tick, 1500);
      } catch (e) {
        if (tries < 120) setTimeout(tick, 2500);
      }
    };
    setTimeout(tick, 900);
  }

  // ---------------------------------------------------------------- detail
  async function openDetail(cid) {
    const d = await api("/api/admin/recaps/" + encodeURIComponent(cid));
    $("#drawer-title").textContent = d.name || "Рекап";
    const initial = (d.name || "?").trim()[0] || "?";
    const avatar = d.avatar ? `<img src="${esc(d.avatar)}" alt="" referrerpolicy="no-referrer">` : `<span class="ph">${esc(initial)}</span>`;
    const metrics = (d.csv_metrics || []).map((m) => ({ views: "просмотры", hours: "часы просмотра", subs: "подписчики" }[m] || m));
    const pv = (d.private_versions || []).map((p) => `<tr><td>${dt(p.created_at)}</td><td>${(p.metrics || []).map((m) => esc({ views: "просмотры", hours: "часы", subs: "подписчики" }[m] || m)).join(", ")}</td><td>${fmt(p.opens)}</td><td>${bytes(p.size_bytes)}</td></tr>`).join("");
    const jobs = (d.jobs || []).slice(0, 8).map((j) => `<tr><td>${dt(j.created_at)}</td><td>${statusChip(j.status)}</td><td>${j.error_code ? esc(j.error_code) : "—"}</td><td>${fmt(j.api_calls)}</td><td>${ms(j.started_at && j.finished_at ? (new Date(j.finished_at) - new Date(j.started_at)) : 0)}</td></tr>`).join("");
    const events = (d.events || []).slice(0, 12).map((e) => `<tr><td>${dt(e.ts)}</td><td>${esc(eventLabel(e.type))}</td><td>${levelChip(e.level)}</td></tr>`).join("");
    $("#drawer-body").innerHTML = `
      <div class="detail-top">${avatar}<div><h3>${esc(d.name)}</h3><p>${esc(d.handle)} · ${esc(d.cid)}</p></div></div>
      <div class="detail-actions">
        <a class="btn" href="${esc(d.public_url)}" target="_blank" rel="noopener">Открыть рекап</a>
        <button class="btn" data-dact="copy">Копировать ссылку</button>
        <button class="btn" data-dact="refresh">Обновить данные</button>
        <button class="btn" data-dact="cache">Очистить кэш</button>
        <button class="btn" data-dact="hide">${d.hidden ? "Показать" : "Скрыть"}</button>
        <button class="btn danger" data-dact="delete">Удалить</button>
      </div>
      <div class="kv">
        <div><span>Channel ID</span><b>${esc(d.cid)}</b></div>
        <div><span>Хэндл</span><b>${esc(d.handle)}</b></div>
        <div><span>Подписчиков</span><b>${fmt(d.subs)}</b></div>
        <div><span>Создан</span><b>${dt(d.created_at)}</b></div>
        <div><span>Обновлён</span><b>${dt(d.recap_updated_at || d.updated_at)}</b></div>
        <div><span>Данные на</span><b>${dt(d.data_as_of)}</b></div>
        <div><span>Последнее открытие</span><b>${dt(d.last_open_at)}</b></div>
        <div><span>Открытий</span><b>${fmt(d.opens)}</b></div>
        <div><span>Размер</span><b>${bytes(d.data_size)}</b></div>
        <div><span>Генерация</span><b>${ms(d.generation_ms)}</b></div>
        <div><span>Запросов API</span><b>${fmt(d.api_calls)}</b></div>
        <div><span>Статус</span><b>${statusChip(d.status, d.hidden)}</b></div>
        <div><span>Роликов</span><b>${fmt(d.videos_count)}</b></div>
        <div><span>Зрителей в выборке</span><b>${fmt(d.commenters_count)}</b></div>
      </div>
      <div class="detail-section">
        <h4>CSV и приватность</h4>
        <div class="note">Значения из CSV не передаются в админку. Здесь видны только факт импорта и перечень показателей.</div>
        <div class="kv">
          <div><span>Использован CSV</span><b>${d.csv_used ? "да" : "нет"}</b></div>
          <div><span>Показатели</span><b>${metrics.length ? esc(metrics.join(", ")) : "—"}</b></div>
          <div><span>Расширенных версий</span><b>${fmt(d.private_count)}</b></div>
        </div>
        <div class="table-wrap"><table class="mini-table"><thead><tr><th>Создана</th><th>Показатели</th><th>Открытий</th><th>Размер</th></tr></thead><tbody>${pv || `<tr><td colspan="4">Расширенных версий нет.</td></tr>`}</tbody></table></div>
      </div>
      <div class="detail-section"><h4>История генераций</h4><div class="table-wrap"><table class="mini-table"><thead><tr><th>Дата</th><th>Статус</th><th>Код</th><th>API</th><th>Время</th></tr></thead><tbody>${jobs || `<tr><td colspan="5">Генераций не было.</td></tr>`}</tbody></table></div></div>
      <div class="detail-section"><h4>Последние события</h4><div class="table-wrap"><table class="mini-table"><thead><tr><th>Время</th><th>Событие</th><th>Уровень</th></tr></thead><tbody>${events || `<tr><td colspan="3">Событий нет.</td></tr>`}</tbody></table></div></div>`;
    $("#drawer").hidden = false;
    $$("#drawer-body [data-dact]").forEach((b) => {
      b.addEventListener("click", () => {
        if (b.dataset.dact === "copy") return copyText(d.public_url, "Ссылка скопирована");
        recapAction(cid, b.dataset.dact, d).catch((ex) => toast(ex.message, true));
      });
    });
  }

  $("#drawer-close").addEventListener("click", () => { $("#drawer").hidden = true; });
  $("#drawer").addEventListener("click", (e) => { if (e.target === $("#drawer")) $("#drawer").hidden = true; });

  // ---------------------------------------------------------------- youtube
  async function loadYouTube() {
    const d = await api("/api/admin/youtube");
    $("#yt-kpi").innerHTML = kpi([
      ["Использовано", fmt(d.used), "из " + fmt(d.limit)],
      ["Осталось", fmt(d.remaining), "расчётно"],
      ["Запросов", fmt(d.requests)],
      ["Успешных", fmt(d.success)],
      ["Ошибок", fmt(d.errors)],
      ["Из кэша", fmt(d.cache_saved), "без запросов"],
      ["Сброс", dt(d.reset_at).split(", ")[0], "00:00 по Тихоокеанскому времени"],
      ["Статус", d.status === "ok" ? "работает" : "квота исчерпана"],
    ]);
    lineChart($("#yt-chart"), d.series, "units");
    $("#yt-note").textContent = d.note || "";
    $("#yt-table tbody").innerHTML = (d.methods || []).length
      ? d.methods.map((m) => `<tr><td>${esc(m.method)}</td><td>${fmt(m.requests)}</td><td>${fmt(m.units)}</td><td>${fmt(m.errors)}</td></tr>`).join("")
      : `<tr><td colspan="4"><div class="detail-empty">Запросов сегодня не было.</div></td></tr>`;
    updatedNow();
  }

  // ---------------------------------------------------------------- server
  async function loadServer() {
    const d = await api("/api/admin/server");
    const cpu = d.cpu_percent == null ? "н/д" : d.cpu_percent + "%";
    $("#sv-kpi").innerHTML = kpi([
      ["CPU", cpu],
      ["Память", d.memory_percent == null ? "н/д" : d.memory_percent + "%", d.memory_total ? bytes(d.memory_used) + " из " + bytes(d.memory_total) : ""],
      ["Диск", d.disk_percent + "%", bytes(d.disk_used) + " из " + bytes(d.disk_total)],
      ["Uptime", secs(d.app_uptime), "система: " + secs(d.system_uptime)],
      ["Активных", fmt(d.active)],
      ["В очереди", fmt(d.queue)],
      ["Средняя генерация", ms(d.avg_generation_ms)],
      ["Ошибок за 24 ч", fmt(d.errors_24h)],
    ]);
    const bar = (label, val, cls) => `<div class="bar-row"><span>${esc(label)}</span><div class="track"><div class="fill ${cls || ""}" style="width:${Math.max(0, Math.min(100, val || 0))}%"></div></div><b>${val == null ? "—" : val + "%"}</b></div>`;
    $("#sv-bars").innerHTML = `<div class="bars">${bar("CPU", d.cpu_percent)}${bar("Память", d.memory_percent, "blue")}${bar("Диск", d.disk_percent, "ok")}</div>`;
    $("#sv-queue").innerHTML = `<div class="kv">
      <div><span>Активные генерации</span><b>${fmt(d.active)}</b></div>
      <div><span>Размер очереди</span><b>${fmt(d.queue)}</b></div>
      <div><span>Воркеры</span><b>${fmt(d.workers)}</b></div>
      <div><span>Всего генераций</span><b>${fmt(d.generation_count)}</b></div>
      <div><span>Среднее время</span><b>${ms(d.avg_generation_ms)}</b></div>
      <div><span>Состояние</span><b>${d.service === "ok" ? "работает" : esc(d.service)}</b></div>
    </div>`;
    $("#sv-sizes").innerHTML = `
      <div><span>База данных</span><b>${bytes(d.db_size)}</b></div>
      <div><span>Кэш рекапов</span><b>${bytes(d.cache_size)}</b></div>
      <div><span>Логи</span><b>${bytes(d.log_size)}</b></div>
      <div><span>Резервные копии</span><b>${bytes(d.backup_size)}</b></div>`;
    updatedNow();
  }

  // ---------------------------------------------------------------- cache
  async function loadCache() {
    const d = await api("/api/admin/cache");
    $("#ch-kpi").innerHTML = kpi([
      ["Рекапов", fmt(d.recaps_count)],
      ["Размер рекапов", bytes(d.recaps_size)],
      ["Актуальных", fmt(d.fresh)],
      ["Устаревших", fmt(d.stale)],
      ["Приватных версий", fmt(d.private_count), bytes(d.private_size)],
      ["Размер БД", bytes(d.db_size)],
    ]);
    $("#ch-info").innerHTML = `
      <div><span>Срок актуальности</span><b>${fmt(d.cache_ttl_hours)} ч</b></div>
      <div><span>Хранение данных</span><b>${fmt(d.retention_days)} дн.</b></div>
      <div><span>Последняя очистка</span><b>${dt(d.last_cleanup_at)}</b></div>
      <div><span>Последний backup</span><b>${dt(d.last_backup_at)}</b></div>`;
    $("#ch-backups").innerHTML = (d.backups || []).length
      ? `<div class="table-wrap"><table><thead><tr><th>Файл</th><th>Создан</th><th>Размер</th><th>Статус</th></tr></thead><tbody>${d.backups
          .map((b) => `<tr><td>${esc(b.path)}</td><td>${dt(b.created_at)}</td><td>${bytes(b.size_bytes)}</td><td><span class="chip ok">${esc(b.status)}</span></td></tr>`)
          .join("")}</tbody></table></div>`
      : `<div class="detail-empty">Резервных копий пока нет.</div>`;
    updatedNow();
  }

  $("#ch-cleanup").addEventListener("click", async () => {
    const ok = await confirmBox("Очистить устаревший кэш?", "Будут удалены устаревшие рекапы, старые приватные версии по сроку хранения и старые события журнала.");
    if (!ok) return;
    try {
      const r = await api("/api/admin/cache/cleanup", { method: "POST" });
      toast(`Удалено: рекапы ${r.stale_recaps}, приватные ${r.private_recaps}, события ${r.events}`);
      loadCache();
    } catch (e) { toast(e.message, true); }
  });

  $("#ch-backup").addEventListener("click", async () => {
    try {
      const r = await api("/api/admin/cache/backup", { method: "POST" });
      toast("Копия создана: " + bytes(r.size_bytes));
      loadCache();
    } catch (e) { toast(e.message, true); }
  });

  // ---------------------------------------------------------------- events
  async function loadEvents() {
    const s = state.ev;
    const q = new URLSearchParams({ type: s.type, level: s.level, q: s.q, date_from: s.from, date_to: s.to, page: String(s.page), per_page: String(s.perPage) });
    const d = await api("/api/admin/events?" + q.toString());
    if (!$("#ev-type").dataset.filled) {
      const options = (d.types || []).map((t) => `<option value="${esc(t)}">${esc(eventLabel(t))}</option>`).join("");
      $("#ev-type").insertAdjacentHTML("beforeend", options);
      $("#ev-type").dataset.filled = "1";
    }
    $("#ev-total").textContent = `${fmt(d.total)} событий`;
    $("#ev-page").textContent = `Стр. ${d.page} из ${d.pages}`;
    $("#ev-prev").disabled = d.page <= 1;
    $("#ev-next").disabled = d.page >= d.pages;
    $("#ev-table tbody").innerHTML = (d.items || []).length
      ? d.items.map((e) => {
          const meta = e.meta && Object.keys(e.meta).length ? Object.entries(e.meta).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : v}`).join(" · ") : "";
          return `<tr><td>${dt(e.ts)}</td><td>${levelChip(e.level)}</td><td>${esc(eventLabel(e.type))}<span class="sub">${esc(e.type)}</span></td><td>${esc(e.handle || e.cid || "—")}</td><td class="wrap"><span class="muted small">${esc(meta)}</span></td></tr>`;
        }).join("")
      : `<tr><td colspan="5"><div class="detail-empty">Событий не найдено.</div></td></tr>`;
    updatedNow();
  }

  function bindEventFilters() {
    let timer;
    const apply = () => { state.ev.page = 1; loadEvents().catch((e) => toast(e.message, true)); };
    $("#ev-type").addEventListener("change", (e) => { state.ev.type = e.target.value; apply(); });
    $("#ev-level").addEventListener("change", (e) => { state.ev.level = e.target.value; apply(); });
    $("#ev-q").addEventListener("input", (e) => { state.ev.q = e.target.value.trim(); clearTimeout(timer); timer = setTimeout(apply, 280); });
    $("#ev-from").addEventListener("change", (e) => { state.ev.from = e.target.value; apply(); });
    $("#ev-to").addEventListener("change", (e) => { state.ev.to = e.target.value; apply(); });
    $("#ev-prev").addEventListener("click", () => { if (state.ev.page > 1) { state.ev.page--; loadEvents().catch((e) => toast(e.message, true)); } });
    $("#ev-next").addEventListener("click", () => { state.ev.page++; loadEvents().catch((e) => toast(e.message, true)); });
  }

  // ---------------------------------------------------------------- settings
  async function loadSettings() {
    const d = await api("/api/admin/settings");
    state.settings = d;
    const v = d.values;
    const meta = d.meta;
    const important = ["maintenance", "generation_enabled", "recap_open_enabled", "csv_enabled"];
    const numeric = ["max_parallel", "max_queue", "cache_ttl_hours", "retention_days", "log_retention_days", "rate_generate_per_ip_hour", "rate_import_per_ip_hour", "rate_events_per_ip_hour", "youtube_daily_quota"];
    const bools = important.map((k) => `<label class="switch"><input type="checkbox" data-key="${k}" ${v[k] === "1" ? "checked" : ""}> ${esc(meta[k] ? meta[k].label : k)}</label>`).join("");
    const nums = numeric.map((k) => {
      const m = meta[k] || { label: k };
      return `<div class="field"><label for="set-${k}">${esc(m.label)}</label><input id="set-${k}" type="number" data-key="${k}" value="${esc(v[k])}" min="${m.min || 0}" max="${m.max || 999999}" step="1"></div>`;
    }).join("");
    const sections = (d.sections || []).map((s) => `<label><input type="checkbox" data-section="${esc(s.key)}" ${(d.disabled_sections || []).includes(s.key) ? "checked" : ""}> ${esc(s.label)}</label>`).join("");
    $("#settings-fields").innerHTML = `
      <div class="detail-section"><h4>Доступность</h4><div class="settings-grid"><div>${bools}</div><div>
        <div class="field"><label for="set-notice">Уведомление на главной</label><textarea id="set-notice" data-key="notice">${esc(v.notice || "")}</textarea><span class="hint">Показывается над формой ввода. До 500 символов.</span></div>
        <div class="field"><label for="set-maintenance_message">Сообщение при обслуживании</label><textarea id="set-maintenance_message" data-key="maintenance_message">${esc(v.maintenance_message || "")}</textarea></div>
        <div class="field"><label for="set-public_site_url">Публичный адрес сайта</label><input id="set-public_site_url" type="text" data-key="public_site_url" value="${esc(v.public_site_url || "")}"></div>
      </div></div></div>
      <div class="detail-section"><h4>Очередь, кэш и лимиты</h4><div class="settings-grid">${nums}</div></div>
      <div class="detail-section"><h4>Страницы рекапа</h4><p class="muted small" style="margin-bottom:9px">Отключённые разделы будут пропущены на сайте, навигация перестроится автоматически.</p><div class="sections">${sections}</div></div>`;
    updatedNow();
  }

  $("#settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const values = {};
    $$("#settings-fields [data-key]").forEach((el) => {
      const key = el.dataset.key;
      if (el.type === "checkbox") values[key] = el.checked;
      else if (el.type === "number") values[key] = Number(el.value);
      else values[key] = el.value;
    });
    values.disabled_sections = $$("#settings-fields [data-section]:checked").map((el) => el.dataset.section);
    try {
      const r = await api("/api/admin/settings", { method: "PUT", body: { values } });
      toast("Настройки сохранены" + (r.changed && r.changed.length ? ": " + r.changed.join(", ") : ""));
      loadSettings();
    } catch (ex) { toast(ex.message, true); }
  });

  // ---------------------------------------------------------------- modal / copy
  function confirmBox(title, text, okText) {
    return new Promise((resolve) => {
      const modal = $("#modal");
      $("#modal-title").textContent = title;
      $("#modal-text").textContent = text;
      $("#modal-extra").innerHTML = "";
      $("#modal-ok").textContent = okText || "Подтвердить";
      modal.hidden = false;
      const finish = (val) => { modal.hidden = true; $("#modal-ok").onclick = null; $("#modal-cancel").onclick = null; resolve(val); };
      $("#modal-ok").onclick = () => finish(true);
      $("#modal-cancel").onclick = () => finish(false);
      modal.onclick = (e) => { if (e.target === modal) finish(false); };
    });
  }

  async function copyText(text, okMessage) {
    if (!text) return toast("Ссылка недоступна", true);
    try {
      await navigator.clipboard.writeText(text);
      toast(okMessage || "Скопировано");
    } catch (e) {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); toast(okMessage || "Скопировано"); } catch (ex) { toast("Не удалось скопировать", true); }
      ta.remove();
    }
  }

  // ---------------------------------------------------------------- boot
  async function boot() {
    try {
      const r = await fetch("/api/admin/session", { credentials: "same-origin" });
      if (!r.ok) return showLogin();
      const d = await r.json();
      state.csrf = d.csrf;
      sessionStorage.setItem("recap_csrf", d.csrf);
      showApp();
      go(location.hash.replace("#", "") || "overview", false);
    } catch (e) {
      showLogin();
    }
  }

  bindRecapFilters();
  bindRecapTable();
  bindEventFilters();
  boot();
})();
