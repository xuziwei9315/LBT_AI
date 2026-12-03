import { get, post } from "../api.js";
import { $, $$, busy, confirmDialog, emptyState, fmtShort, fromNow, html, icon, render, toast, toastError } from "../ui.js";

const SORTS = {
  due: { label: "截止日期", hint: "進行中：截止近的在上；已結束：最近結束的在上" },
  created: { label: "建立時間", hint: "最新建立的在上" },
  pending: { label: "待評分最多", hint: "待評分多的在上" },
  title: { label: "名稱", hint: "依任務名稱" },
};
const SORT_KEY = "s2l-teacher-task-sort";
const DUE_SOON_MS = 48 * 3600 * 1000;

const loadSort = () => { try { return SORTS[localStorage.getItem(SORT_KEY)] ? localStorage.getItem(SORT_KEY) : "due"; } catch { return "due"; } };
const saveSort = (v) => { try { localStorage.setItem(SORT_KEY, v); } catch { /* 只是偏好 */ } };

let tasks = [];
let sortBy = loadSort();
let filter = "all";      // all | active | ended | draft

/** 每個任務的學生統計：已完成（老師已評完分）人數、待評分份數。資料來自「任務學習狀態」API。 */
async function loadStats(list) {
  await Promise.all(list.filter((t) => t.status !== "草稿").map(async (t) => {
    try {
      const { students } = await get(`/api/v1/teacher/tasks/${t.task_id}/students`);
      t.total = students.length;
      t.done = students.filter((s) => s.evaluated_count && !s.pending_reviews).length;
      t.pending = students.reduce((n, s) => n + s.pending_reviews, 0);
    } catch { t.total = null; }
  }));
}

function sorted(list, group) {
  const by = {
    due: group === "ended" ? (a, b) => new Date(b.end_at) - new Date(a.end_at)
      : (a, b) => (a.phase === "upcoming") - (b.phase === "upcoming") || new Date(a.end_at) - new Date(b.end_at),
    created: (a, b) => new Date(b.created_at) - new Date(a.created_at),
    pending: (a, b) => (b.pending || 0) - (a.pending || 0) || new Date(a.end_at) - new Date(b.end_at),
    title: (a, b) => a.title.localeCompare(b.title, "zh-Hant"),
  }[group === "draft" && sortBy === "due" ? "created" : sortBy];
  return [...list].sort(by);
}

function dueCell(t) {
  if (t.phase === "upcoming") return html`<span class="faint">${fmtShort(t.start_at)} 開始</span>`;
  if (t.status === "已結束") return html`<span class="faint">${fmtShort(t.end_at)} 結束</span>`;
  const soon = new Date(t.end_at) - Date.now() < DUE_SOON_MS;
  return html`<span style="${soon ? "color:var(--danger);font-weight:600" : ""}" title="截止：${fmtShort(t.end_at)}">${fromNow(t.end_at)}</span>`;
}

function doneCell(t) {
  if (t.total === null || t.total === undefined) return html`<span class="faint">—</span>`;
  const pct = t.total ? (t.done / t.total) * 100 : 0;
  return html`<div class="progress-row" style="min-width:150px">
    <div class="progress ${t.total && t.done === t.total ? "success" : ""}"><span style="width:${pct}%"></span></div>
    <span class="nowrap"><strong>${t.done}</strong><span class="faint">／${t.total}</span></span></div>`;
}

const pendingCell = (t) => (t.pending ? html`<span class="badge warning">${t.pending}</span>` : html`<span class="faint">0</span>`);

function taskName(t) {
  return html`<a href="/teacher/tasks/${t.task_id}"><strong>${t.title}</strong></a>
    <div class="faint small">${fmtShort(t.start_at)} – ${fmtShort(t.end_at)}・教材 ${t.material_count} 份</div>`;
}

function section(title, hint, list, group) {
  if (!list.length) return "";
  if (group === "draft") {
    return html`<section class="stack" style="gap:10px">
      <div class="row" style="justify-content:space-between"><h2>${title} <span class="faint small">${list.length}</span></h2><span class="hint faint small">${hint}</span></div>
      <div class="card flush"><div class="table-wrap"><table class="table">
        <thead><tr><th style="width:44%">任務</th><th style="width:16%">學生</th><th style="width:16%">建立時間</th><th style="text-align:right">操作</th></tr></thead>
        <tbody>${sorted(list, group).map((t) => html`<tr class="clickable" data-href="/teacher/tasks/${t.task_id}">
          <td>${taskName(t)}</td><td>${t.student_count} 人</td><td class="nowrap small">${fmtShort(t.created_at)}</td>
          <td style="text-align:right" class="nowrap">
            <a class="btn btn-secondary btn-sm" href="/teacher/tasks/${t.task_id}/edit">${icon("edit")}編輯</a>
            <button class="btn btn-primary btn-sm" data-publish="${t.task_id}" data-busy="發布中…">${icon("send")}發布</button></td>
        </tr>`)}</tbody></table></div></div></section>`;
  }
  return html`<section class="stack" style="gap:10px">
    <div class="row" style="justify-content:space-between"><h2>${title} <span class="faint small">${list.length}</span></h2><span class="hint faint small">${hint}</span></div>
    <div class="card flush"><div class="table-wrap"><table class="table">
      <thead><tr><th style="width:44%">任務</th><th style="width:16%">${group === "ended" ? "結束" : "截止"}</th>
        <th style="width:28%" title="老師已評完分的學生／指派學生">已完成</th><th style="width:12%">待評分</th></tr></thead>
      <tbody>${sorted(list, group).map((t) => html`<tr class="clickable" data-href="/teacher/tasks/${t.task_id}">
        <td>${taskName(t)}</td><td class="nowrap">${dueCell(t)}</td><td>${doneCell(t)}</td><td>${pendingCell(t)}</td>
      </tr>`)}</tbody></table></div></div></section>`;
}

function paint() {
  const groups = {
    active: tasks.filter((t) => t.status === "已發布"),
    ended: tasks.filter((t) => t.status === "已結束"),
    draft: tasks.filter((t) => t.status === "草稿"),
  };
  const show = (g) => filter === "all" || filter === g;
  const chip = (g, label) => html`<button type="button" class="stat stat-btn ${filter === g ? "on" : ""}" data-filter="${g}" aria-pressed="${filter === g}">
    <div class="k">${label}</div><div class="v">${groups[g].length}</div></button>`;
  const pendingAll = tasks.reduce((n, t) => n + (t.pending || 0), 0);

  render("#app", html`
    <div class="page-head">
      <div><h1>學習任務</h1><p class="sub">建立任務、指派學生，並查看學習狀態與評分。</p></div>
      <a class="btn btn-primary" href="/teacher/tasks/new">${icon("plus")}建立任務</a>
    </div>
    ${tasks.length ? html`
      <div class="stats" style="margin-bottom:16px">
        ${chip("active", "進行中")}${chip("ended", "已結束")}${chip("draft", "草稿")}
        <div class="stat"><div class="k">待評分（全部任務）</div><div class="v" style="color:${pendingAll ? "var(--warning)" : "inherit"}">${pendingAll}</div></div>
      </div>
      <div class="row" style="justify-content:space-between;margin-bottom:16px">
        <div class="row small">${filter !== "all" ? html`<button type="button" class="btn btn-ghost btn-sm" data-filter="all">${icon("left")}顯示全部</button>` : ""}</div>
        <label class="row small" style="gap:8px">排序
          <select class="select" id="sort" style="width:auto">${Object.entries(SORTS).map(([k, v]) => html`<option value="${k}" ${k === sortBy ? "selected" : ""}>${v.label}</option>`)}</select></label>
      </div>
      <div class="stack" style="gap:28px">
        ${show("active") ? section("進行中", sortBy === "due" ? "截止近的在上" : SORTS[sortBy].hint, groups.active, "active") : ""}
        ${show("ended") ? section("已結束", sortBy === "due" ? "最近結束的在上" : SORTS[sortBy].hint, groups.ended, "ended") : ""}
        ${show("draft") ? section("草稿", "還沒發布，學生看不到", groups.draft, "draft") : ""}
        ${!groups[filter]?.length && filter !== "all" ? html`<div class="card">${emptyState("這一類沒有任務")}</div>` : ""}
      </div>`
    : html`<div class="card">${emptyState("還沒有任務", "先到「學習教材」上傳影片或文件，再建立第一個任務。",
        html`<a class="btn btn-primary" href="/teacher/tasks/new">${icon("plus")}建立任務</a>`)}</div>`}`);

  $("#sort")?.addEventListener("change", (e) => { sortBy = e.target.value; saveSort(sortBy); paint(); });
  $$("[data-filter]").forEach((b) => b.addEventListener("click", () => {
    filter = filter === b.dataset.filter ? "all" : b.dataset.filter;
    paint();
  }));
  $$("tbody").forEach((tb) => tb.addEventListener("click", (e) => {
    const row = e.target.closest("tr[data-href]");
    if (row && !e.target.closest("a, button")) location.href = row.dataset.href;
  }));
  $$("[data-publish]").forEach((b) => b.addEventListener("click", async () => {
    const t = tasks.find((x) => String(x.task_id) === b.dataset.publish);
    const ok = await confirmDialog({ title: `發布「${t.title}」？`, ok: "發布",
      body: `發布後 ${t.student_count} 位學生會看到這個任務，任務內容不能再修改。` });
    if (!ok) return;
    await busy(b, async () => {
      try { await post(`/api/v1/teacher/tasks/${t.task_id}/publish`); toast("已發布", "success"); await main(); }
      catch (err) { toastError(err); }
    });
  }));
}

async function main() {
  tasks = await get("/api/v1/teacher/tasks");
  paint();                      // 先顯示任務，學生統計載入後再補上
  await loadStats(tasks);
  paint();
}

main().catch(toastError);
