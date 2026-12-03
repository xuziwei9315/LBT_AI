/** 畫面共用工具：安全的 HTML 樣板、圖示、通知、確認框、格式化。 */

// 按瀏覽器「上一頁」回來時，瀏覽器可能直接拿記憶體裡的舊畫面（bfcache），不會重新向伺服器拿資料，
// 例如看完教材按上一頁，任務頁還顯示「未完成」。遇到這種情況就重新載入（2026-11-29）
window.addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });

// ---------- HTML 樣板（自動跳脫，避免 XSS） ----------

class Raw { constructor(s) { this.s = s; } toString() { return this.s; } }
export const raw = (s) => new Raw(s);

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ESC[c]);

function piece(v) {
  if (v instanceof Raw) return v.s;
  if (Array.isArray(v)) return v.map(piece).join("");
  if (v === null || v === undefined || v === false) return "";
  return esc(v);
}

/** html`<p>${userText}</p>` → 已跳脫的 Raw；巢狀 html`` 與陣列會直接輸出。 */
export function html(strings, ...values) {
  return raw(strings.reduce((out, s, i) => out + s + (i < values.length ? piece(values[i]) : ""), ""));
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function render(target, content) {
  const el = typeof target === "string" ? $(target) : target;
  el.innerHTML = piece(content);
  return el;
}

// ---------- 圖示（線條風格，24×24） ----------

const PATHS = {
  plus: "M12 5v14M5 12h14",
  upload: "M12 16V4m0 0l-4 4m4-4l4 4M4 16v2a2 2 0 002 2h12a2 2 0 002-2v-2",
  download: "M12 4v12m0 0l-4-4m4 4l4-4M4 18v0a2 2 0 002 2h12a2 2 0 002-2",
  trash: "M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 002 2h6a2 2 0 002-2l1-12M9 7V4h6v3",
  check: "M5 12.5l4.5 4.5L19 7",
  lock: "M7 11V8a5 5 0 0110 0v3M6 11h12a1 1 0 011 1v8a1 1 0 01-1 1H6a1 1 0 01-1-1v-8a1 1 0 011-1z",
  play: "M8 5.5v13l11-6.5z",
  pause: "M8 5h3v14H8zM13 5h3v14h-3z",
  video: "M15 10l5-3v10l-5-3M4 7h11v10H4z",
  mic: "M12 15a3 3 0 003-3V6a3 3 0 00-6 0v6a3 3 0 003 3zm6-3a6 6 0 01-12 0m6 6v3",
  stop: "M7 7h10v10H7z",
  back10: "M4 12a8 8 0 108-8H8M8 4L5 7l3 3",
  file: "M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8zM14 3v5h5",
  book: "M4 5a2 2 0 012-2h13v16H6a2 2 0 00-2 2zm0 0v16M8 7h7",
  users: "M16 19v-1a4 4 0 00-4-4H7a4 4 0 00-4 4v1M9.5 10a3.5 3.5 0 100-7 3.5 3.5 0 000 7zM21 19v-1a4 4 0 00-3-3.87M16 3.13a3.5 3.5 0 010 6.75",
  bell: "M6 9a6 6 0 1112 0c0 6 2.5 7.5 2.5 7.5h-17S6 15 6 9zM10 20a2 2 0 004 0",
  clock: "M12 7v5l3 2M12 21a9 9 0 100-18 9 9 0 000 18z",
  info: "M12 16v-4m0-4h.01M12 21a9 9 0 100-18 9 9 0 000 18z",
  alert: "M12 9v4m0 4h.01M10.3 3.9L2.4 17.5A2 2 0 004.1 20.5h15.8a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z",
  arrow: "M5 12h14m-6-6l6 6-6 6",
  left: "M19 12H5m6 6l-6-6 6-6",
  edit: "M4 20h4L18.5 9.5a2.8 2.8 0 00-4-4L4 16v4zM13.5 6.5l4 4",
  send: "M4 12l16-8-6 16-2.5-6.5z",
  chart: "M4 20V10m6 10V4m6 16v-7m4 7H2",
  sparkle: "M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z",
  text: "M4 6h16M4 12h16M4 18h10",
  refresh: "M20 11a8 8 0 10-2.3 5.7M20 4v7h-7",
  eye: "M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zm10 3a3 3 0 100-6 3 3 0 000 6z",
  logout: "M15 4h3a2 2 0 012 2v12a2 2 0 01-2 2h-3M10 17l5-5-5-5M15 12H3",
  expand: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5",
  volume: "M11 5L6 9H3v6h3l5 4V5zM15.5 8.5a5 5 0 010 7M18.5 5.5a9 9 0 010 13",
  close: "M6 6l12 12M18 6L6 18",
  shrink: "M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5",
};

export function icon(name, cls = "icon") {
  const fill = name === "play" || name === "pause" || name === "stop" ? "currentColor" : "none";
  return raw(`<svg class="${cls}" viewBox="0 0 24 24" fill="${fill}" stroke="currentColor" stroke-width="2" `
    + `stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${PATHS[name] || ""}"/></svg>`);
}

// ---------- 通知 ----------

export function toast(message, type = "info", ms = 3500) {
  let box = $(".toasts");
  if (!box) { box = document.createElement("div"); box.className = "toasts"; box.setAttribute("role", "status"); document.body.append(box); }
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  box.append(el);
  setTimeout(() => el.remove(), ms);
}

export const toastError = (e) => toast(e?.message || "發生錯誤", "error", 5000);

/** 逐字稿一段的來源說明；有 AI 校正時可以展開看原始辨識結果（09 的 15-22） */
export function segmentSource(seg) {
  const kind = seg.source === "voice" ? "語音" : "文字輸入";
  if (!seg.raw_text) return html`<div class="faint">${kind}</div>`;
  return html`<details class="faint small seg-raw"><summary>${kind}・已依教學教材校正聽錯的詞</summary>
    <div style="margin-top:4px">原始辨識：<span class="pre">${seg.raw_text}</span></div></details>`;
}

/** 確認框。回傳 Promise<boolean>。 */
export function confirmDialog({ title, body = "", ok = "確定", cancel = "取消", danger = false }) {
  return new Promise((resolve) => {
    const d = document.createElement("dialog");
    d.className = "modal";
    render(d, html`<form method="dialog">
      <div class="modal-body"><h2>${title}</h2><p>${body}</p></div>
      <div class="modal-actions">
        <button class="btn btn-secondary" value="no">${cancel}</button>
        <button class="btn ${danger ? "btn-danger" : "btn-primary"}" value="yes" autofocus>${ok}</button>
      </div></form>`);
    document.body.append(d);
    d.addEventListener("close", () => { resolve(d.returnValue === "yes"); d.remove(); });
    d.showModal();
  });
}

/** 輸入框。回傳 Promise<string | null>（取消時為 null）。 */
export function promptDialog({ title, label = "", value = "", ok = "儲存", maxlength = 100 }) {
  return new Promise((resolve) => {
    const d = document.createElement("dialog");
    d.className = "modal";
    render(d, html`<form method="dialog">
      <div class="modal-body"><h2>${title}</h2>
        <div class="field" style="margin-top:12px"><label for="prompt-input">${label}</label>
          <input class="input" id="prompt-input" maxlength="${maxlength}" value="${value}" required></div></div>
      <div class="modal-actions">
        <button class="btn btn-secondary" value="no" formnovalidate>取消</button>
        <button class="btn btn-primary" value="yes">${ok}</button>
      </div></form>`);
    document.body.append(d);
    const input = d.querySelector("input");
    d.addEventListener("close", () => { resolve(d.returnValue === "yes" ? input.value.trim() : null); d.remove(); });
    d.showModal();
    input.select();
  });
}

/** 按鈕執行非同步動作時顯示讀取中並防止連點。 */
export async function busy(button, fn) {
  if (!button) return fn();
  const original = button.innerHTML;
  button.disabled = true;
  button.innerHTML = `<span class="spinner"></span>${button.dataset.busy || "處理中…"}`;
  try { return await fn(); } finally { button.disabled = false; button.innerHTML = original; }
}

// ---------- 格式化 ----------

const DT = new Intl.DateTimeFormat("zh-TW", { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });
const D = new Intl.DateTimeFormat("zh-TW", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
export const fmtDateTime = (iso) => (iso ? DT.format(new Date(iso)) : "—");
export const fmtShort = (iso) => (iso ? D.format(new Date(iso)) : "—");

export function fmtDuration(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  const mm = String(m).padStart(h ? 2 : 1, "0"), ss = String(s).padStart(2, "0");
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

export function fromNow(iso) {
  const diff = new Date(iso) - Date.now();
  const abs = Math.abs(diff), past = diff < 0;
  const units = [[86400000, "天"], [3600000, "小時"], [60000, "分鐘"]];
  for (const [ms, label] of units) {
    if (abs >= ms) { const n = Math.floor(abs / ms); return past ? `${n} ${label}前` : `剩 ${n} ${label}`; }
  }
  return past ? "剛剛" : "不到 1 分鐘";
}

/** 資料庫 0/1/2 → 畫面 0/0.5/1 */
export const scoreText = (raw) => (raw === null || raw === undefined ? "—" : String(raw / 2));
export const scorePill = (raw) => html`<span class="score-pill ${raw === null || raw === undefined ? "none" : `s${raw}`}">${scoreText(raw)}</span>`;
export const totalText = (total, max) => `${total / 2} / ${max / 2}`;

export const FILE_LABEL = { "影片": "YT", pdf: "PDF", ppt: "PPT", word: "DOC" };
export const FILE_CLASS = { "影片": "video", pdf: "pdf", ppt: "ppt", word: "word" };
export const fileIcon = (type) => html`<div class="file-icon ${FILE_CLASS[type] || "pdf"}">${FILE_LABEL[type] || "FILE"}</div>`;

export const TASK_BADGE = {
  "草稿": html`<span class="badge">草稿</span>`,
  "已發布": html`<span class="badge success">已發布</span>`,
  "已結束": html`<span class="badge plain">已結束</span>`,
};

export function phaseBadge(phase) {
  return {
    upcoming: html`<span class="badge info">尚未開始</span>`,
    open: html`<span class="badge success">進行中</span>`,
    ended: html`<span class="badge plain">已結束</span>`,
    draft: html`<span class="badge">草稿</span>`,
  }[phase] || "";
}

export function sessionBadge(phase) {
  return {
    teaching: html`<span class="badge warning">講解中</span>`,
    qa: html`<span class="badge warning">問答中</span>`,
    evaluating: html`<span class="badge info">評分中</span>`,
    done: html`<span class="badge success">已完成</span>`,
  }[phase] || "";
}

export const loading = (text = "載入中…") => html`<div class="loading"><span class="spinner"></span>${text}</div>`;

export function emptyState(title, body = "", action = "") {
  return html`<div class="empty">${icon("book")}<h3>${title}</h3><p>${body}</p>${action}</div>`;
}

/** 讀取頁面上的 data-* 參數 */
export const pageData = () => ({ ...document.body.dataset });

/**
 * 等 AI 的時候自動更新（2026-11-30）：每隔幾秒呼叫 check()（回傳目前狀態的字串，例如哪些還在評分中），
 * 跟第一次不一樣就重新整理頁面。只在還有東西在等時呼叫；切到別的分頁時暫停；等太久（預設 15 分鐘）就停。
 * check() 回傳 undefined 表示停止。只查資料庫，不會呼叫 AI、不花額度。重新整理會保留網址（例如 ?session=），畫面上的監聽也不會重複綁。
 */
export function reloadWhenChanged(check, { every = 4000, maxMs = 15 * 60 * 1000 } = {}) {
  const started = Date.now();
  let first = null;
  const tick = async () => {
    if (Date.now() - started > maxMs) return;
    if (!document.hidden) {
      try {
        const now = await check();
        if (now === undefined) return;          // check() 回傳 undefined：不用再等了，停止
        if (first === null) first = now;
        else if (now !== first) { location.reload(); return; }
      } catch { /* 網路一時不通：下次再試 */ }
    }
    setTimeout(tick, every);
  };
  tick();
}
