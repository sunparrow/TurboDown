/* ============================================================
   TurboDown · 极速下载器 — 前端逻辑
   ============================================================ */
"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

const state = {
  tasks: {},            // id -> task
  filter: "all",
  settings: null,
  hfBase: "",
  speedHistory: [],     // [{t, v}] 聚合速度采样
  lastTotalBytes: 0,
  chartRaf: null,
  lastRender: 0,
};

/* ---------------- 工具 ---------------- */
function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function fmtBytes(n) {
  n = Number(n) || 0;
  if (n < 1024) return n + " B";
  const u = ["KB", "MB", "GB", "TB", "PB"];
  let i = -1;
  do { n /= 1024; i++; } while (n >= 1024 && i < u.length - 1);
  return (n >= 100 ? n.toFixed(0) : n.toFixed(1)) + " " + u[i];
}
const fmtSpeed = (n) => fmtBytes(n) + "/s";

function fmtEta(sec) {
  if (sec == null || !isFinite(sec)) return "";
  sec = Math.round(sec);
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  const p = (v) => String(v).padStart(2, "0");
  return h > 0 ? `${h}:${p(m)}:${p(s)}` : `${m}:${p(s)}`;
}

function fmtTime(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  const p = (v) => String(v).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

const STATE_LABEL = {
  downloading: "下载中", waiting: "排队中", paused: "已暂停",
  completed: "已完成", error: "失败", canceled: "已取消",
};

const KIND_LABEL = { hf: "HuggingFace", geo: "GEO", gdc: "TCGA", url: "URL" };
const KIND_ICON = { hf: "#i-robot", geo: "#i-dna", gdc: "#i-db", url: "#i-link" };

function toast(msg, type = "ok") {
  const box = $("#toasts");
  const el = document.createElement("div");
  el.className = "toast " + type;
  el.innerHTML = `<svg><use href="${type === "err" ? "#i-alert" : "#i-check"}"/></svg><span>${esc(msg)}</span>`;
  box.appendChild(el);
  setTimeout(() => { el.classList.add("out"); setTimeout(() => el.remove(), 260); }, 3600);
}

/* ---------------- API ---------------- */
async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
  }
  const r = await fetch(path, init);
  let data = null;
  try { data = await r.json(); } catch (e) { /* ignore */ }
  if (!r.ok || !data || data.ok === false) {
    throw new Error((data && data.error) || `请求失败 (${r.status})`);
  }
  return data;
}

/* ---------------- 渲染：任务 ---------------- */
function visibleTasks() {
  let list = Object.values(state.tasks);
  if (state.filter !== "all") list = list.filter((t) => t.state === state.filter);
  const order = { downloading: 0, waiting: 1, paused: 2, error: 3, completed: 4, canceled: 5 };
  list.sort((a, b) => (order[a.state] ?? 9) - (order[b.state] ?? 9) || b.created_at - a.created_at);
  return list;
}

function taskActions(t) {
  const b = (act, icon, cls) =>
    `<button class="t-btn ${cls || ""}" data-id="${t.id}" data-action="${act}" title="${act}">
       <svg><use href="#${icon}"/></svg></button>`;
  switch (t.state) {
    case "downloading": case "waiting":
      return b("pause", "i-pause", "pause") + b("cancel", "i-x", "danger");
    case "paused":
      return b("resume", "i-play", "play") + b("cancel", "i-x", "danger");
    case "error":
      return b("retry", "i-refresh", "play") + b("remove", "i-trash", "danger");
    case "completed":
      return b("reveal", "i-folder-open", "play") + b("remove", "i-trash", "danger");
    default:
      return "";
  }
}

function metaHtml(t) {
  const pct = t.total ? Math.min(100, (t.downloaded / t.total) * 100) : 0;
  const sizeTxt = t.total ? `${fmtBytes(t.downloaded)} / ${fmtBytes(t.total)}` : fmtBytes(t.downloaded);
  const meta = [];
  if (t.total) meta.push(`<span>${pct.toFixed(1)}%</span>`);
  meta.push(`<span>${sizeTxt}</span>`);
  if (t.state === "downloading") {
    if (t.speed > 0) meta.push(`<span class="hot">${fmtSpeed(t.speed)}</span>`);
    if (t.eta != null) meta.push(`<span>剩余 ${fmtEta(t.eta)}</span>`);
    meta.push(`<span>${t.segments} 连接</span>`);
  }
  return meta.join("");
}

// 任务卡片内部静态结构（仅首次创建时生成）
function taskCardInner(t) {
  const pct = t.total ? Math.min(100, (t.downloaded / t.total) * 100) : 0;
  return `
    <div class="t-icon ${t.kind}"><svg><use href="${KIND_ICON[t.kind] || "#i-link"}"/></svg></div>
    <div class="t-main">
      <div class="t-name-row">
        <span class="t-name" title="${esc(t.name)}">${esc(t.name)}</span>
        <span class="badge ${t.state}">${STATE_LABEL[t.state] || t.state}</span>
      </div>
      <div class="t-url mono" title="${esc(t.url)}">${esc(t.url)}</div>
      <div class="t-dest mono" style="color:var(--ink-3);display:none"></div>
      <div class="t-bar"><div class="t-fill" style="width:${t.total ? pct : 0}%"></div></div>
      <div class="t-meta mono">${metaHtml(t)}</div>
      <div class="t-error" style="display:none"></div>
    </div>
    <div class="t-actions">${taskActions(t)}</div>`;
}

// 增量更新任务卡片：只改变化的部分，不重建 DOM（丝滑的关键）
const cardEls = {};   // id -> { el, state, pct }

function updateTaskCard(rec, t) {
  const el = rec.el;
  // 状态变化：样式类、徽章、按钮组、完成信息行
  if (rec.state !== t.state) {
    el.className = "task " + t.state;
    const badge = el.querySelector(".badge");
    badge.textContent = STATE_LABEL[t.state] || t.state;
    badge.className = "badge " + t.state;
    el.querySelector(".t-actions").innerHTML = taskActions(t);
    rec.state = t.state;
  }
  // 完成信息行（无条件更新，覆盖新建即 completed 的卡片）
  const destRow = el.querySelector(".t-dest");
  if (t.state === "completed") {
    destRow.textContent = `${t.dest} · ${fmtTime(t.finished_at)}`;
    destRow.style.display = "";
  } else {
    destRow.style.display = "none";
  }
  // 进度条宽度（CSS transition 平滑过渡）
  const pct = t.total ? Math.min(100, (t.downloaded / t.total) * 100) : 0;
  if (Math.abs(pct - rec.pct) > 0.005) {
    el.querySelector(".t-fill").style.width = pct.toFixed(2) + "%";
    rec.pct = pct;
  }
  // 元信息（百分比 / 大小 / 速度 / ETA）—— 仅内容变化时写入
  const meta = metaHtml(t);
  if (rec.meta !== meta) {
    el.querySelector(".t-meta").innerHTML = meta;
    rec.meta = meta;
  }
  // 错误信息
  const errRow = el.querySelector(".t-error");
  if (t.state === "error" && t.error) {
    errRow.textContent = "⚠ " + t.error;
    errRow.style.display = "";
  } else {
    errRow.style.display = "none";
  }
}

function renderTasks() {
  const list = visibleTasks();
  const ids = new Set(list.map((t) => t.id));
  const container = $("#taskList");
  // 移除已不显示的任务
  for (const id of Object.keys(cardEls)) {
    if (!ids.has(id)) {
      cardEls[id].el.remove();
      delete cardEls[id];
    }
  }
  // 新增 + 更新 + 按序排列
  for (const t of list) {
    let rec = cardEls[t.id];
    if (!rec) {
      const el = document.createElement("div");
      el.className = "task " + t.state;
      el.dataset.id = t.id;
      el.innerHTML = taskCardInner(t);
      container.appendChild(el);
      rec = cardEls[t.id] = { el, state: t.state, pct: t.total ? (t.downloaded / t.total) * 100 : 0, meta: "" };
    } else {
      container.appendChild(rec.el);   // 按当前排序移动 DOM 节点
    }
    updateTaskCard(rec, t);
  }
  $("#emptyState").classList.toggle("hidden", list.length > 0);
}

function renderStats() {
  const all = Object.values(state.tasks);
  const counts = { downloading: 0, waiting: 0, paused: 0, completed: 0, error: 0 };
  let totalSpeed = 0, totalBytes = 0;
  for (const t of all) {
    if (counts[t.state] != null) counts[t.state]++;
    if (t.state === "downloading") totalSpeed += t.speed || 0;
    totalBytes += t.downloaded;
  }
  $("#stSpeed").textContent = fmtSpeed(totalSpeed);
  $("#stActive").textContent = counts.downloading;
  $("#stDone").textContent = counts.completed;
  $("#stBytes").textContent = fmtBytes(totalBytes);
  $("#cAll").textContent = all.length;
  $("#cDown").textContent = counts.downloading;
  $("#cWait").textContent = counts.waiting;
  $("#cPaused").textContent = counts.paused;
  $("#cDone").textContent = counts.completed;
  $("#cErr").textContent = counts.error;

  // 速度曲线采样
  const now = Date.now();
  state.speedHistory.push({ t: now, v: totalSpeed });
  while (state.speedHistory.length && now - state.speedHistory[0].t > 60000) state.speedHistory.shift();
  state.lastTotalBytes = totalBytes;
  chartDirty = true;

  if (counts.downloading > 0) {
    $("#chartNow").textContent = fmtSpeed(totalSpeed);
    $("#chartStatus").textContent = `${counts.downloading} 个任务进行中`;
  } else {
    $("#chartNow").textContent = "0 B/s";
    $("#chartStatus").textContent = all.some((t) => t.state === "waiting") ? "任务排队中…" : "等待下载任务…";
  }
}

function renderAll() {
  renderStats();
  renderTasks();
  const badge = $("#hfMirrorBadge");
  if (badge) {
    const h = (state.hfBase || "").replace(/^https?:\/\//, "");
    if (h) {
      badge.textContent = "HF: " + h;
      badge.classList.remove("off");
      badge.title = "当前 HuggingFace 服务地址：" + h;
    } else {
      badge.textContent = "HF: 未连接";
      badge.classList.add("off");
    }
  }
}

/* ---------------- 速度曲线图 ---------------- */
function niceMax(v) {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  const m = v / p;
  const n = m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10;
  return n * p;
}

function cssVar(name, fallback) {
  return (getComputedStyle(document.documentElement).getPropertyValue(name) || fallback || "").trim();
}

function hexToRgba(hex, alpha) {
  let h = (hex || "#38e1ff").replace("#", "");
  if (h.length === 3) h = h.split("").map((c) => c + c).join("");
  const n = parseInt(h, 16);
  if (isNaN(n)) return `rgba(56,225,255,${alpha})`;
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
}

let chartDirty = true;

function drawChart() {
  const canvas = $("#speedChart");
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const W = Math.max(100, rect.width), H = Math.max(40, rect.height);
  if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) {
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    chartDirty = true;   // 窗口尺寸变化时强制重绘
  }
  if (!chartDirty) {     // 数据未变化：跳过绘制，省 CPU
    state.chartRaf = requestAnimationFrame(drawChart);
    return;
  }
  chartDirty = false;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);

  const ACCENT = cssVar("--accent", "#38e1ff");
  const INK3 = cssVar("--ink-3", "#5a6682");
  const LINE = cssVar("--line", "#1c2942");

  const padL = 8, padR = 8, padT = 10, padB = 4;
  const maxV = niceMax(Math.max(...state.speedHistory.map((p) => p.v), 1));
  const hist = state.speedHistory;
  const chartW = W - padL - padR, chartH = H - padT - padB;

  // 网格 + 刻度
  ctx.font = "10px " + getComputedStyle(document.body).getPropertyValue("--mono");
  ctx.fillStyle = INK3;
  for (let i = 0; i <= 4; i++) {
    const y = padT + chartH - (chartH * i) / 4;
    ctx.strokeStyle = hexToRgba(LINE, 0.65);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(W - padR, y);
    ctx.stroke();
    ctx.fillText(fmtSpeed((maxV * i) / 4), padL + 2, y - 4);
  }

  if (hist.length < 2) {
    state.chartRaf = requestAnimationFrame(drawChart);
    return;
  }

  const x0 = hist[0].t, x1 = hist[hist.length - 1].t;
  const span = Math.max(1000, x1 - x0);
  const pt = (p) => [
    padL + ((p.t - (x1 - span)) / span) * chartW,
    padT + chartH - (Math.min(p.v, maxV) / maxV) * chartH,
  ];

  // 渐变面积
  const grad = ctx.createLinearGradient(0, padT, 0, padT + chartH);
  grad.addColorStop(0, hexToRgba(ACCENT, 0.22));
  grad.addColorStop(1, hexToRgba(ACCENT, 0));
  ctx.beginPath();
  ctx.moveTo(pt(hist[0])[0], padT + chartH);
  for (const p of hist) { const [x, y] = pt(p); ctx.lineTo(x, y); }
  ctx.lineTo(pt(hist[hist.length - 1])[0], padT + chartH);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();

  // 辉光线
  ctx.beginPath();
  for (let i = 0; i < hist.length; i++) {
    const [x, y] = pt(hist[i]);
    i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
  }
  ctx.strokeStyle = ACCENT;
  ctx.lineWidth = 1.8;
  ctx.shadowColor = hexToRgba(ACCENT, 0.65);
  ctx.shadowBlur = 8;
  ctx.stroke();
  ctx.shadowBlur = 0;

  // 当前点
  const last = pt(hist[hist.length - 1]);
  ctx.beginPath();
  ctx.arc(last[0], last[1], 3.2, 0, Math.PI * 2);
  ctx.fillStyle = ACCENT;
  ctx.shadowColor = hexToRgba(ACCENT, 0.9);
  ctx.shadowBlur = 10;
  ctx.fill();
  ctx.shadowBlur = 0;

  state.chartRaf = requestAnimationFrame(drawChart);
}

/* ---------------- SSE 实时推送 ---------------- */
function connectSSE() {
  const es = new EventSource("/api/events");
  es.onmessage = (ev) => {
    try {
      const data = JSON.parse(ev.data);
      state.tasks = {};
      for (const t of data.tasks || []) state.tasks[t.id] = t;
      state.settings = data.settings;
      state.hfBase = data.hf_base || "";
      // 正在切换主题时，避免被 SSE 快照覆盖
      if (state.pendingTheme) state.settings = { ...state.settings, theme: state.pendingTheme };
      renderAll();
    } catch (e) { /* ignore */ }
  };
  es.onerror = () => { /* EventSource 自动重连 */ };
}

/* ---------------- 新建下载 ---------------- */
let newModalTab = "url";
let pendingFiles = [];   // 当前待添加项: {url,name,size,sha256,md5,kind}

function openNewModal() {
  $("#modalNew").classList.remove("hidden");
  $("#dlDir").value = state.settings?.default_dir || "";
  $("#dlSegs").value = state.settings?.segments || 8;
  switchTab("url");
  $("#urlInput").focus();
}

function switchTab(tab) {
  newModalTab = tab;
  $$("#dlTabs .tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  $$(".panel").forEach((p) => p.classList.add("hidden"));
  $(`#panel-${tab}`).classList.remove("hidden");
  pendingFiles = [];
  const btn = $("#btnAdd");
  if (tab === "url") {
    btn.innerHTML = '<svg><use href="#i-down"/></svg>开始下载';
    btn.disabled = false;
  } else if (tab === "geo" || tab === "gdc") {
    btn.innerHTML = "逐行添加文件";
    btn.disabled = true;
  } else {
    btn.disabled = true;
  }
  updateAddButton();
}

function updateAddButton() {
  const n = pendingFiles.length;
  const btn = $("#btnAdd");
  if (newModalTab === "url") { btn.disabled = false; return; }
  if (newModalTab === "geo" || newModalTab === "gdc") { btn.disabled = true; return; }
  btn.disabled = n === 0;
  btn.innerHTML = `<svg><use href="#i-down"/></svg>添加下载${n ? `（${n} 个）` : ""}`;
}

/* --- HF 面板 --- */
let hfFiles = [], hfSelected = new Set();

async function loadHfList() {
  const repo = $("#hfRepo").value.trim();
  if (!repo) return toast("请输入仓库 ID", "err");
  const btn = $("#btnHfList");
  btn.disabled = true;
  btn.innerHTML = '<svg><use href="#i-clock"/></svg>获取中…';
  try {
    const data = await api("/api/sources/hf/list", {
      method: "POST",
      body: { repo, revision: $("#hfRev").value.trim() || "main", repo_type: $("#hfType").value, token: $("#hfToken").value.trim() || null },
    });
    hfFiles = data.files || [];
    hfSelected = new Set();
    $("#hfList").classList.remove("hidden");
    renderHfRows();
    toast(`找到 ${hfFiles.length} 个文件`);
  } catch (e) {
    $("#hfList").classList.remove("hidden");
    $("#hfRows").innerHTML = `<div class="sl-error"><svg><use href="#i-alert"/></svg><div>${esc(e.message)}</div></div>`;
    toast(e.message, "err");
  } finally {
    btn.disabled = false;
    btn.innerHTML = '<svg><use href="#i-search"/></svg>获取文件列表';
  }
}

function updateHfToolbar() {
  const q = ($("#hfSearch").value || "").toLowerCase();
  let rows = hfFiles;
  if (q) rows = rows.filter((f) => f.name.toLowerCase().includes(q));
  $("#hfCount").textContent = `${hfFiles.length} 个文件`;
  $("#hfSelAll").checked = rows.length > 0 && rows.every((f) => hfSelected.has(f.name));
  const selSize = rows.reduce((s, f) => s + (hfSelected.has(f.name) ? f.size : 0), 0);
  $("#hfSelSize").textContent = `已选 ${hfSelected.size} 个 · ${fmtBytes(selSize)}`;
}

function renderHfRows() {
  const q = ($("#hfSearch").value || "").toLowerCase();
  const sub = ($("#hfSub").value || "").trim();
  let rows = hfFiles;
  if (sub) rows = rows.filter((f) => f.name.startsWith(sub) || f.name.includes("/" + sub) || f.name.includes(sub));
  if (q) rows = rows.filter((f) => f.name.toLowerCase().includes(q));
  updateHfToolbar();

  if (!rows.length) {
    $("#hfRows").innerHTML = `<div class="sl-empty">没有匹配的文件</div>`;
    return;
  }
  $("#hfRows").innerHTML = rows.map((f) => `
    <div class="sl-row">
      <input type="checkbox" ${hfSelected.has(f.name) ? "checked" : ""}
             data-file="${esc(f.name)}"/>
      <span class="sl-name" title="${esc(f.name)}">${esc(f.name)}</span>
      <span class="sl-tag ${f.lfs ? "lfs" : ""}">${f.lfs ? "LFS" : "普通"}</span>
      <span class="sl-size">${f.size ? fmtBytes(f.size) : "?"}</span>
    </div>`).join("");
  $$("#hfRows input[type=checkbox]").forEach((cb) => {
    cb.addEventListener("change", () => {
      const name = cb.dataset.file;
      cb.checked ? hfSelected.add(name) : hfSelected.delete(name);
      updateHfToolbar();
      syncPendingFromHf();
    });
  });
  syncPendingFromHf();
}

function syncPendingFromHf() {
  if (newModalTab !== "hf") return;
  const repo = $("#hfRepo").value.trim();
  const rev = $("#hfRev").value.trim() || "main";
  const base = state.hfBase || "https://huggingface.co";
  const encRepo = repo.split("/").map(encodeURIComponent).join("/");
  pendingFiles = hfFiles
    .filter((f) => hfSelected.has(f.name))
    .map((f) => ({
      url: `${base}/${encRepo}/resolve/${encodeURIComponent(rev)}/${f.name.split("/").map(encodeURIComponent).join("/")}`,
      name: f.name.split("/").pop(),
      size: f.size, sha256: f.sha256, kind: "hf",
    }));
  updateAddButton();
}

/* --- GEO 面板 --- */
let geoFiles = [];

async function loadGeoList() {
  const gse = $("#geoId").value.trim();
  if (!gse) return toast("请输入 GSE 编号", "err");
  const btn = $("#btnGeoList");
  btn.disabled = true;
  btn.innerHTML = '<svg><use href="#i-clock"/></svg>获取中…';
  try {
    const data = await api("/api/sources/geo/list", { method: "POST", body: { gse } });
    geoFiles = data.files || [];
    $("#geoList").classList.remove("hidden");
    $("#geoCount").textContent = `${gse} · ${geoFiles.length} 个文件`;
    $("#geoRows").innerHTML = geoFiles.map((f, i) => `
      <div class="sl-row">
        <span class="sl-name" title="${esc(f.url)}">${esc(f.name)}</span>
        <span class="sl-tag ${f.kind === "series matrix" ? "matrix" : "supplementary"}">${f.kind}</span>
        <button class="btn-mini" data-i="${i}">添加</button>
      </div>`).join("");
    $$("#geoRows .btn-mini").forEach((b) => b.addEventListener("click", () => {
      const f = geoFiles[+b.dataset.i];
      addSingleTask({ url: f.url, name: f.name, kind: "geo" });
    }));
    toast(`找到 ${geoFiles.length} 个文件`);
  } catch (e) {
    $("#geoList").classList.remove("hidden");
    $("#geoRows").innerHTML = `<div class="sl-error"><svg><use href="#i-alert"/></svg><div>${esc(e.message)}</div></div>`;
    toast(e.message, "err");
  } finally {
    btn.disabled = false;
    btn.innerHTML = '<svg><use href="#i-search"/></svg>获取文件';
  }
}

/* --- GDC 面板 --- */
let gdcFiles = [];

async function parseGdcManifest() {
  const text = $("#gdcManifest").value;
  if (!text.trim()) return toast("请先粘贴清单内容", "err");
  const btn = $("#btnGdcParse");
  btn.disabled = true;
  try {
    const data = await api("/api/sources/gdc/manifest", { method: "POST", body: { text } });
    gdcFiles = data.files || [];
    $("#gdcList").classList.remove("hidden");
    $("#gdcCount").textContent = `解析出 ${gdcFiles.length} 个文件`;
    $("#gdcRows").innerHTML = gdcFiles.map((f, i) => `
      <div class="sl-row">
        <span class="sl-name" title="${esc(f.file_id)}">${esc(f.name)}</span>
        <span class="sl-size">${f.size ? fmtBytes(f.size) : "?"}</span>
        <button class="btn-mini" data-i="${i}">添加</button>
      </div>`).join("");
    $$("#gdcRows .btn-mini").forEach((b) => b.addEventListener("click", () => {
      const f = gdcFiles[+b.dataset.i];
      addSingleTask({ url: f.url, name: f.name, md5: f.md5, kind: "gdc" });
    }));
    toast(`解析出 ${gdcFiles.length} 个文件`);
  } catch (e) {
    toast(e.message, "err");
  } finally {
    btn.disabled = false;
  }
}

/* --- 添加任务 --- */
function taskCommon() {
  return {
    dest_dir: ($("#dlDir").value.trim() || state.settings?.default_dir || "~/Downloads"),
    segments: Math.max(1, Math.min(32, parseInt($("#dlSegs").value, 10) || 8)),
  };
}

async function addSingleTask(item) {
  const body = { url: item.url, name: item.name, kind: item.kind, ...taskCommon() };
  if (item.sha256) body.sha256 = item.sha256;
  if (item.md5) body.md5 = item.md5;
  try {
    const data = await api("/api/tasks", { method: "POST", body });
    toast(`已添加：${data.task.name}`);
  } catch (e) {
    toast(e.message, "err");
  }
}

async function addSelected() {
  if (newModalTab === "url") {
    const url = $("#urlInput").value.trim();
    if (!url) return toast("请输入 URL", "err");
    const name = $("#urlName").value.trim() || undefined;
    await addSingleTask({ url, name, kind: "url" });
    $("#urlInput").value = "";
    $("#urlName").value = "";
    return;
  }
  if (!pendingFiles.length) return;
  const total = pendingFiles.reduce((s, f) => s + (f.size || 0), 0);
  let ok = 0;
  for (const f of pendingFiles) {
    try {
      await api("/api/tasks", { method: "POST", body: { url: f.url, name: f.name, kind: f.kind, sha256: f.sha256, ...taskCommon() } });
      ok++;
    } catch (e) { /* 已存在等 */ }
  }
  const skip = pendingFiles.length - ok;
  toast(`已添加 ${ok} 个任务（${fmtBytes(total)}）${skip ? `，跳过 ${skip} 个重复` : ""}`);
  closeModal("modalNew");
  if (newModalTab === "hf") {
    hfFiles = []; hfSelected = new Set();
    $("#hfList").classList.add("hidden");
  }
}

/* ---------------- 任务操作 ---------------- */
async function taskAction(tid, action) {
  if (action === "cancel") {
    const t = state.tasks[tid];
    confirmBox("取消下载", `确定取消「${t.name}」吗？已下载的部分会被删除。`, async () => {
      try { await api(`/api/tasks/${tid}/cancel`, { method: "POST" }); } catch (e) { toast(e.message, "err"); }
    });
    return;
  }
  if (action === "remove") {
    const t = state.tasks[tid];
    confirmBox("删除记录", `确定删除「${t.name}」的下载记录吗？文件保留在磁盘上。`, async () => {
      try { await api(`/api/tasks/${tid}/remove`, { method: "POST" }); } catch (e) { toast(e.message, "err"); }
    });
    return;
  }
  try {
    await api(`/api/tasks/${tid}/${action}`, { method: "POST" });
  } catch (e) {
    toast(e.message, "err");
  }
}

/* ---------------- 确认框 ---------------- */
let confirmCb = null;
function confirmBox(title, text, cb) {
  $("#cfTitle").textContent = title;
  $("#cfText").textContent = text;
  $("#modalConfirm").classList.remove("hidden");
  confirmCb = cb;
}
$("#cfCancel").addEventListener("click", () => {
  $("#modalConfirm").classList.add("hidden");
  confirmCb = null;
});
$("#cfOk").addEventListener("click", async () => {
  $("#modalConfirm").classList.add("hidden");
  const cb = confirmCb;
  confirmCb = null;
  if (cb) await cb();
});

/* ---------------- 主题皮肤 ---------------- */
const THEMES = {
  ocean:   { name: "深海·青", accent: "#38e1ff", accent2: "#7c6cff" },
  aurora:  { name: "极光·绿", accent: "#5eead4", accent2: "#38bdf8", bg: "#06120f", panel: "#0b1a15", line: "#123029" },
  violet:  { name: "霓虹·紫", accent: "#c084fc", accent2: "#818cf8", bg: "#0c0916", panel: "#141024", line: "#241c3f" },
  rose:    { name: "樱花·粉", accent: "#ff8fab", accent2: "#c084fc", bg: "#150b10", panel: "#1e1017", line: "#32202b" },
  amber:   { name: "落日·橙", accent: "#ffb35c", accent2: "#ff7b72", bg: "#120d05", panel: "#1c1508", line: "#33281a" },
  emerald: { name: "翡翠·绿", accent: "#2ee6a8", accent2: "#2dd4bf", bg: "#061410", panel: "#0a1d15", line: "#123528" },
  gold:    { name: "石墨·金", accent: "#e8c66b", accent2: "#b8944a", bg: "#0e0e0c", panel: "#161613", line: "#2c2a22" },
  crimson: { name: "绯红·焰", accent: "#ff6b81", accent2: "#ffa05c", bg: "#130a0d", panel: "#1d0f13", line: "#33202a" },
};

function themeResolve(themeStr) {
  themeStr = themeStr || "ocean";
  const m = themeStr.match(/^custom:(\d+)$/);
  if (m) {
    const h = Math.max(0, Math.min(360, parseInt(m[1], 10) || 0));
    return {
      id: themeStr, preset: false, hue: h,
      accent: `hsl(${h} 95% 62%)`, accent2: `hsl(${(h + 42) % 360} 90% 68%)`,
      bg: "#070b16", panel: "#0d1424", line: "#1c2942",
    };
  }
  return { id: themeStr, preset: true, ...(THEMES[themeStr] || THEMES.ocean) };
}

function applyTheme(themeStr) {
  const t = themeResolve(themeStr);
  console.log("[theme]", themeStr, "→", t.accent, t.accent2);
  const root = document.documentElement.style;
  root.setProperty("--accent", t.accent);
  root.setProperty("--accent-2", t.accent2);
  root.setProperty("--grad", `linear-gradient(120deg, ${t.accent} 0%, ${t.accent2} 100%)`);
  root.setProperty("--bg-glow-1", hexToRgba(t.accent, 0.055));
  root.setProperty("--bg-glow-2", hexToRgba(t.accent2, 0.05));
  if (t.bg) root.setProperty("--bg", t.bg);
  if (t.panel) root.setProperty("--panel", t.panel);
  if (t.line) root.setProperty("--line", t.line);
  // 页面图标跟随主题
  const fav = document.querySelector('link[rel="icon"]');
  if (fav) {
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${t.accent}"/><stop offset="1" stop-color="${t.accent2}"/></linearGradient></defs><rect width="24" height="24" rx="6" fill="url(%23g)"/><path d="M12 5v9m-4-4 4 4 4-4M5 19h14" stroke="%23071017" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>`;
    fav.href = "data:image/svg+xml," + encodeURIComponent(svg);
  }
  return t;
}

let _themeSaveTimer = null;

function saveTheme(themeStr) {
  state.pendingTheme = themeStr;
  state.settings = { ...(state.settings || {}), theme: themeStr };
  applyTheme(themeStr);
  renderThemePicker();
  clearTimeout(_themeSaveTimer);
  _themeSaveTimer = setTimeout(async () => {
    try {
      await api("/api/settings", { method: "POST", body: { theme: themeStr } });
      state.pendingTheme = null;
    } catch (e) { /* 网络抖动忽略 */ }
  }, 250);
}

function updateHuePreview(h) {
  const p = $("#huePreview");
  if (p) p.style.background = `linear-gradient(90deg, hsl(${h} 95% 62%), hsl(${(h + 42) % 360} 90% 68%))`;
}

function renderThemePicker() {
  const grid = $("#themeGrid");
  if (!grid) return;
  const cur = state.settings?.theme || "ocean";
  const isCustom = /^custom:/.test(cur);
  const hue = isCustom ? parseInt(cur.split(":")[1], 10) : 200;
  const cards = Object.entries(THEMES).map(([id, t]) => `
    <button class="theme-card ${cur === id ? "active" : ""}" data-theme="${id}">
      <span class="theme-swatch" style="background:linear-gradient(120deg,${t.accent},${t.accent2})"></span>
      <span class="theme-name">${t.name}</span>
      ${cur === id ? '<span class="theme-check">✓</span>' : ""}
    </button>`).join("");
  grid.innerHTML = cards + `
    <button class="theme-card custom ${isCustom ? "active" : ""}" data-theme="custom">
      <span class="theme-swatch rainbow"></span>
      <span class="theme-name">自定义</span>
      ${isCustom ? '<span class="theme-check">✓</span>' : ""}
    </button>`;
  grid.querySelectorAll(".theme-card").forEach((b) =>
    b.addEventListener("click", () => {
      b.dataset.theme === "custom" ? selectTheme("custom") : selectTheme(b.dataset.theme);
    }));
  const hueInput = $("#themeHue");
  if (hueInput) {
    hueInput.value = isCustom ? hue : 200;
    updateHuePreview(hueInput.value);
  }
  const customRow = $("#themeCustom");
  if (customRow) customRow.classList.toggle("active", isCustom);
}

function selectTheme(id) {
  if (id === "custom") {
    const h = parseInt($("#themeHue").value, 10) || 200;
    saveTheme(`custom:${h}`);
  } else {
    saveTheme(id);
  }
}

/* ---------------- 设置 ---------------- */
async function openSettings() {
  const s = state.settings || {};
  $("#setDir").value = s.default_dir || "";
  $("#setSegs").value = s.segments || 8;
  $("#setMaxConn").value = s.max_connections || 48;
  $("#setSpeed").value = (s.speed_limit || 0) / (1024 * 1024);
  $("#setHfBase").value = s.hf_base || "";
  $("#setHfToken").value = "";
  $("#setGdcToken").value = "";
  $("#hfTokState").textContent = s.has_hf_token ? "✓ 已设置" : "未设置";
  $("#hfTokState").className = "tok-state" + (s.has_hf_token ? "" : " no");
  $("#gdcTokState").textContent = s.has_gdc_token ? "✓ 已设置" : "未设置";
  $("#gdcTokState").className = "tok-state" + (s.has_gdc_token ? "" : " no");
  renderThemePicker();
  $("#modalSettings").classList.remove("hidden");
}

async function saveSettings() {
  try {
    await api("/api/settings", {
      method: "POST",
      body: {
        default_dir: $("#setDir").value.trim(),
        segments: parseInt($("#setSegs").value, 10) || 8,
        max_connections: parseInt($("#setMaxConn").value, 10) || 48,
        speed_limit: Math.round((parseFloat($("#setSpeed").value) || 0) * 1024 * 1024),
        hf_base: $("#setHfBase").value.trim(),
      },
    });
    const hfTok = $("#setHfToken").value.trim();
    const gdcTok = $("#setGdcToken").value.trim();
    if (hfTok || gdcTok) {
      await api("/api/settings/tokens", { method: "POST", body: { hf_token: hfTok, gdc_token: gdcTok } });
    }
    toast("设置已保存");
    closeModal("modalSettings");
  } catch (e) {
    toast(e.message, "err");
  }
}

/* ---------------- 弹窗开关 ---------------- */
function closeModal(id) {
  $(`#${id}`).classList.add("hidden");
}

$$(".modal-mask").forEach((mask) => {
  mask.addEventListener("mousedown", (e) => {
    if (e.target === mask) mask.classList.add("hidden");
  });
});
$$("[data-close]").forEach((b) =>
  b.addEventListener("click", () => b.closest(".modal-mask").classList.add("hidden")));

/* ---------------- 事件绑定 ---------------- */
function bindEvents() {
  $("#btnNew").addEventListener("click", openNewModal);
  $("#btnEmptyNew").addEventListener("click", openNewModal);

  $$("#dlTabs .tab").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));

  $("#btnHfList").addEventListener("click", loadHfList);
  $("#hfRepo").addEventListener("keydown", (e) => e.key === "Enter" && loadHfList());
  $("#hfSearch").addEventListener("input", renderHfRows);
  $("#hfSub").addEventListener("input", renderHfRows);
  $("#hfSelAll").addEventListener("change", () => {
    const q = ($("#hfSearch").value || "").toLowerCase();
    let rows = hfFiles.filter((f) => f.name.toLowerCase().includes(q));
    const allOn = $("#hfSelAll").checked;
    rows.forEach((f) => (allOn ? hfSelected.add(f.name) : hfSelected.delete(f.name)));
    renderHfRows();
    syncPendingFromHf();
  });

  $("#btnGeoList").addEventListener("click", loadGeoList);
  $("#geoId").addEventListener("keydown", (e) => e.key === "Enter" && loadGeoList());
  $("#geoAddAll").addEventListener("click", () => {
    if (!geoFiles.length) return;
    confirmBox("全部添加", `将 ${geoFiles.length} 个文件全部加入下载队列（含 series matrix 与 supplementary）。`, async () => {
      for (const f of geoFiles) await addSingleTask({ url: f.url, name: f.name, kind: "geo" });
    });
  });

  $("#btnGdcParse").addEventListener("click", parseGdcManifest);
  $("#btnGdcAdd").addEventListener("click", () => {
    const id = $("#gdcId").value.trim();
    if (!id) return toast("请输入文件 UUID", "err");
    addSingleTask({ url: `https://api.gdc.cancer.gov/data/${encodeURIComponent(id)}`, name: undefined, kind: "gdc" });
    $("#gdcId").value = "";
  });
  $("#gdcAddAll").addEventListener("click", async () => {
    for (const f of gdcFiles) await addSingleTask({ url: f.url, name: f.name, md5: f.md5, kind: "gdc" });
  });

  $("#btnAdd").addEventListener("click", addSelected);
  $("#urlInput").addEventListener("keydown", (e) => e.key === "Enter" && addSelected());

  // 任务列表事件委托
  $("#taskList").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    taskAction(btn.dataset.id, btn.dataset.action);
  });

  // 筛选
  $$(".filter").forEach((b) =>
    b.addEventListener("click", () => {
      $$(".filter").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.filter = b.dataset.filter;
      renderTasks();
    }));

  $("#btnSettings").addEventListener("click", openSettings);
  $("#btnSaveSettings").addEventListener("click", saveSettings);

  $("#themeHue").addEventListener("input", () => {
    const h = parseInt($("#themeHue").value, 10) || 200;
    updateHuePreview(h);
    saveTheme(`custom:${h}`);
  });

  $("#btnClearDone").addEventListener("click", () => {
    confirmBox("清除已完成", "确定清除所有「已完成」任务的记录吗？下载的文件保留在磁盘上。", async () => {
      try {
        const d = await api("/api/tasks/clear", { method: "POST", body: { state: "completed" } });
        toast(`已清除 ${d.removed} 条记录`);
      } catch (e) { toast(e.message, "err"); }
    });
  });
  $("#btnOpenDir").addEventListener("click", async () => {
    try { await api("/api/reveal/dir", { method: "POST", body: { dir: state.settings?.default_dir } }); }
    catch (e) { toast(e.message, "err"); }
  });

  window.addEventListener("resize", () => { /* chart 自适应由 rAF 处理 */ });
}

/* ---------------- 原生 App 桥接（剪贴板 / 拖拽 / 菜单 / 更新） ---------------- */
window.__tdNewDownload = function () { openNewModal(); };

window.__tdToast = function (msg, type) { toast(msg, type || "ok"); };

window.__tdUpdate = function (version, url, notes) { showUpdateBar(version, url, notes); };

function showUpdateBar(version, url, notes) {
  let bar = document.getElementById("updateBar");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "updateBar";
    bar.innerHTML = `
      <div class="up-ico"><svg><use href="#i-down"/></svg></div>
      <div class="up-body">
        <div class="up-title">发现新版本 <b class="mono">${esc(version)}</b></div>
        <div class="up-notes">${esc(notes ? notes.slice(0, 140) : "点击下载更新")}</div>
      </div>
      <button class="btn-primary up-dl">下载更新</button>
      <button class="up-close" title="稍后"><svg><use href="#i-x"/></svg></button>`;
    bar.querySelector(".up-dl").addEventListener("click", () => {
      if (window.__tdNative && window.webkit) {
        window.webkit.messageHandlers.tdopenurl.postMessage(url);
      } else {
        window.open(url, "_blank");
      }
    });
    bar.querySelector(".up-close").addEventListener("click", () => bar.remove());
    document.body.appendChild(bar);
  }
  bar.classList.remove("hidden");
}

window.__tdClipboard = function (url) { console.log("[clip]", url); showClipBar(url); };

function showClipBar(url) {
  let bar = document.getElementById("clipBar");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "clipBar";
    bar.className = "hidden";
    bar.innerHTML = `
      <div class="clip-ico"><svg><use href="#i-down"/></svg></div>
      <div class="clip-body">
        <div class="clip-title">检测到链接，立即下载？</div>
        <div class="clip-url mono"></div>
      </div>
      <button class="btn-primary clip-add">添加下载</button>
      <button class="clip-close" title="忽略"><svg><use href="#i-x"/></svg></button>`;
    bar.querySelector(".clip-add").addEventListener("click", () => {
      const u = bar.dataset.url;
      if (u) addSingleTask({ url: u, kind: "url" });
      hideClipBar();
    });
    bar.querySelector(".clip-close").addEventListener("click", hideClipBar);
    document.body.appendChild(bar);
  }
  clearTimeout(bar._t);
  bar._t = setTimeout(hideClipBar, 10000);
  bar.dataset.url = url;
  bar.querySelector(".clip-url").textContent = url;
  bar.classList.remove("hidden");
}

function hideClipBar() {
  const bar = document.getElementById("clipBar");
  if (bar) bar.classList.add("hidden");
}

// 拖拽 URL 到窗口任意位置
document.addEventListener("dragover", (e) => e.preventDefault());
document.addEventListener("drop", (e) => {
  e.preventDefault();
  const text = e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain");
  const m = text && text.match(/https?:\/\/[^\s]+/);
  if (m) showClipBar(m[0]);
});

// 按住顶栏拖动窗口（原生 App 模式）
if (window.__tdNative) {
  const topbar = document.querySelector(".topbar");
  let drag = null;
  const sendWin = (msg) => {
    if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.tdwindow) {
      window.webkit.messageHandlers.tdwindow.postMessage(msg);
    }
  };
  topbar.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button, input, select, a")) return;   // 交互元素不拖动
    if (e.button !== 0) return;
    try { e.target.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
    drag = { x: e.screenX, y: e.screenY };
    e.preventDefault();
  });
  topbar.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dx = e.screenX - drag.x, dy = e.screenY - drag.y;
    if (dx === 0 && dy === 0) return;
    drag = { x: e.screenX, y: e.screenY };
    sendWin({ t: "move", dx, dy });
  });
  const endDrag = () => { drag = null; };
  topbar.addEventListener("pointerup", endDrag);
  topbar.addEventListener("pointercancel", endDrag);
  topbar.addEventListener("dblclick", (e) => {
    if (e.target.closest("button, input, select, a")) return;
    sendWin({ t: "zoom" });   // 双击顶栏缩放窗口（macOS 惯例）
  });
}

/* ---------------- 启动 ---------------- */
async function init() {
  console.log("[turbo] init", location.href, "native:", !!window.__tdNative);
  bindEvents();
  if (window.__tdNative) document.body.classList.add("native");
  try {
    const data = await api("/api/state");
    state.settings = data.settings;
    state.hfBase = data.hf_base || "";
    for (const t of data.tasks || []) state.tasks[t.id] = t;
    applyTheme(state.settings?.theme || "ocean");
  } catch (e) {
    toast("无法连接本地服务：" + e.message, "err");
  }
  connectSSE();
  drawChart();
}

init();
