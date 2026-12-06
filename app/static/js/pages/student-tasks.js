import { get } from "../api.js";
import { $$, emptyState, fmtDateTime, fmtShort, fromNow, html, icon, phaseBadge, reloadWhenChanged, render, toastError } from "../ui.js";

/*
 * 學生「我的任務」：列表（2026-12-06 起，原本是卡片），版面跟老師的「學習任務」一樣：
 * 上方是可以切換的篩選按鈕（待完成／即將截止／已完成），再按一次回到全部
 */

function nextStep(t) {
  if (t.phase === "upcoming") return `${fmtDateTime(t.start_at)} 開始`;
  if (t.phase === "ended") return t.has_result ? "查看評量結果" : "任務已結束";
  if (!t.unlocked) return `觀看學習教材（${t.materials_done}/${t.materials_total}）`;
  if (!t.handout_versions) return "上傳教學教材";
  if (t.active_session_id) return "繼續講給 AI 聽";
  if (!t.session_count) return "開始講給 AI 聽";
  return t.has_result ? "查看評量結果" : "評分中";
}

const DUE_SOON_MS = 24 * 3600 * 1000;    // 「即將截止」：剩不到 1 天

/** 已完成：講給 AI 聽做完了（每個任務只講一次；評分中也算） */
const isDone = (t) => t.session_count > 0 && !t.active_session_id;
const isDueSoon = (t) => t.phase === "open" && !isDone(t) && new Date(t.end_at) - Date.now() < DUE_SOON_MS;
const isTodo = (t) => t.phase !== "ended" && !isDone(t);

const FILTERS = {
  todo: { label: "待完成", test: isTodo },
  soon: { label: "即將截止（1 天內）", test: isDueSoon },
  done: { label: "已完成", test: isDone },
};
let filter = "all";

/** 已有結果的任務：讀最後一次教學的分數（和評量結果頁同一支 API） */
async function loadScores(tasks) {
  await Promise.all(tasks.filter((t) => t.has_result).map(async (t) => {
    try {
      const r = (await get(`/api/v1/student/tasks/${t.task_id}/results`)).result;
      if (r) t.scores = { ai: r.teaching, teacher: r.teacher };
    } catch { /* 分數只是預覽，失敗就不顯示 */ }
  }));
}

const score = (part) => (part ? html`<strong>${part.total / 2}</strong><span class="faint">／${part.max_total / 2}</span>` : html`<span class="faint">—</span>`);

function dueCell(t) {
  if (t.phase === "upcoming") return html`<span class="faint">${fmtShort(t.start_at)} 開始</span>`;
  if (t.phase === "ended") return html`<span class="faint">${fmtShort(t.end_at)} 結束</span>`;
  const soon = isDueSoon(t);
  return html`<span class="row" style="gap:4px;flex-wrap:nowrap;${soon ? "color:var(--danger);font-weight:600" : ""}" title="截止：${fmtDateTime(t.end_at)}">
    ${icon("clock")}${fromNow(t.end_at)}</span>`;
}

function row(t) {
  const steps = [t.unlocked, t.handout_versions > 0, t.session_count > 0, t.has_result];
  const done = steps.filter(Boolean).length;
  return html`<tr class="clickable" data-href="/student/tasks/${t.task_id}">
    <td><a href="/student/tasks/${t.task_id}"><strong>${t.title}</strong></a>
      ${t.description ? html`<div class="faint small" style="display:-webkit-box;-webkit-line-clamp:1;-webkit-box-orient:vertical;overflow:hidden">${t.description}</div>` : ""}</td>
    <td>${phaseBadge(t.phase)}</td>
    <td><div class="progress-row" style="min-width:150px"><div class="progress ${done === 4 ? "success" : ""}"><span style="width:${done * 25}%"></span></div>
      <span class="faint nowrap small">${done}/4</span></div>
      <div class="small" style="margin-top:2px">${nextStep(t)}</div></td>
    <td class="nowrap small">${dueCell(t)}</td>
    <td class="nowrap">${t.has_result ? score(t.scores?.teacher) : html`<span class="faint">—</span>`}</td>
    <td class="nowrap">${t.has_result ? score(t.scores?.ai) : html`<span class="faint">—</span>`}</td>
  </tr>`;
}

async function main() {
  const tasks = await get("/api/v1/student/tasks");
  const order = { open: 0, upcoming: 1, ended: 2 };
  tasks.sort((a, b) => order[a.phase] - order[b.phase] || new Date(a.end_at) - new Date(b.end_at));

  const paint = () => {
    const list = filter === "all" ? tasks : tasks.filter(FILTERS[filter].test);
    const chip = (k) => html`<button type="button" class="stat stat-btn ${filter === k ? "on" : ""}" data-filter="${k}" aria-pressed="${filter === k}">
      <div class="k">${FILTERS[k].label}</div>
      <div class="v" style="${k === "soon" && tasks.filter(isDueSoon).length ? "color:var(--danger)" : ""}">${tasks.filter(FILTERS[k].test).length}</div></button>`;
    render("#app", html`
      <div class="page-head"><div><h1>我的任務</h1>
        <p class="sub">看完學習教材、準備教學教材，再把學到的內容教給聽眾 AI。</p></div></div>
      ${tasks.length ? html`
        <div class="stats" style="margin-bottom:16px">${Object.keys(FILTERS).map(chip)}</div>
        ${filter !== "all" ? html`<div class="row small" style="margin-bottom:12px">
          <button type="button" class="btn btn-ghost btn-sm" data-filter="all">${icon("left")}顯示全部</button></div>` : ""}
        ${list.length ? html`<div class="card flush"><div class="table-wrap"><table class="table">
          <thead><tr><th style="width:34%">任務</th><th>狀態</th><th style="width:24%">進度・下一步</th><th>截止</th>
            <th title="老師的評分">教師評分</th><th title="評分 AI 的教學評量分數">AI 評分</th></tr></thead>
          <tbody>${list.map(row)}</tbody></table></div></div>`
        : html`<div class="card">${emptyState("這一類沒有任務")}</div>`}`
      : html`<div class="card">${emptyState("目前沒有任務", "老師發布任務後會出現在這裡。")}</div>`}`);

    $$("[data-filter]").forEach((b) => b.addEventListener("click", () => {
      filter = filter === b.dataset.filter ? "all" : b.dataset.filter;
      paint();
    }));
    $$("tbody").forEach((tb) => tb.addEventListener("click", (e) => {
      const r = e.target.closest("tr[data-href]");
      if (r && !e.target.closest("a, button")) location.href = r.dataset.href;
    }));
  };
  paint();                       // 先顯示任務，分數載入後再補上
  await loadScores(tasks);
  paint();
  // 有任務在「評分中」：評完自動更新（2026-11-30）
  if (tasks.some((t) => nextStep(t) === "評分中")) {
    reloadWhenChanged(async () => JSON.stringify((await get("/api/v1/student/tasks")).map((t) => [t.task_id, t.has_result])));
  }
}

main().catch(toastError);
