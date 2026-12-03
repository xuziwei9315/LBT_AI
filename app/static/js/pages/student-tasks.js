import { get } from "../api.js";
import { emptyState, fmtDateTime, fromNow, html, icon, phaseBadge, reloadWhenChanged, render, toastError } from "../ui.js";

function nextStep(t) {
  if (t.phase === "upcoming") return `${fmtDateTime(t.start_at)} 開始`;
  if (t.phase === "ended") return t.has_result ? "查看評量結果" : "任務已結束";
  if (!t.unlocked) return `觀看學習教材（${t.materials_done}/${t.materials_total}）`;
  if (!t.handout_versions) return "上傳教學教材";
  if (t.active_session_id) return "繼續講給 AI 聽";
  if (!t.session_count) return "開始講給 AI 聽";
  return t.has_result ? "查看評量結果" : "評分中";
}

const URGENT_MS = 48 * 3600 * 1000;      // 剩不到 2 天標紅

/** 已有結果的任務：讀最後一次教學的分數（和評量結果頁同一支 API） */
async function loadScores(tasks) {
  await Promise.all(tasks.filter((t) => t.has_result).map(async (t) => {
    try {
      const r = (await get(`/api/v1/student/tasks/${t.task_id}/results`)).result;
      if (r) t.scores = { ai: r.teaching, teacher: r.teacher };
    } catch { /* 分數只是預覽，失敗就不顯示 */ }
  }));
}

function scoreBox(label, part, waiting) {
  return html`<div class="mini-score"><div class="k">${label}</div>
    ${part ? html`<div><strong>${part.total / 2}</strong><span class="faint"> / ${part.max_total / 2}</span></div>`
      : html`<div class="faint small">${waiting}</div>`}</div>`;
}

function card(t) {
  const urgent = t.phase === "open" && new Date(t.end_at) - Date.now() < URGENT_MS;
  const steps = [t.unlocked, t.handout_versions > 0, t.session_count > 0, t.has_result];
  const done = steps.filter(Boolean).length;
  return html`<a class="card link stack" href="/student/tasks/${t.task_id}" style="gap:12px">
    <div class="row" style="justify-content:space-between;flex-wrap:nowrap"><h2>${t.title}</h2>${phaseBadge(t.phase)}</div>
    <p class="muted small" style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;min-height:2.6em">${t.description || "　"}</p>
    <div class="progress-row"><div class="progress ${done === 4 ? "success" : ""}"><span style="width:${done * 25}%"></span></div>
      <span class="faint nowrap">${done}/4 步</span></div>
    <div class="row" style="justify-content:space-between">
      <span class="small"><strong>${nextStep(t)}</strong></span>
      <span class="row small ${urgent ? "" : "faint"}" style="gap:4px;${urgent ? "color:var(--danger);font-weight:600" : ""}"
        title="截止：${fmtDateTime(t.end_at)}">${icon("clock")}${t.phase === "open" ? fromNow(t.end_at) : fmtDateTime(t.end_at)}</span>
    </div>
    ${t.scores ? html`<div class="grid" style="grid-template-columns:1fr 1fr;gap:8px">
      ${scoreBox("教師評分", t.scores.teacher, "老師評分中")}${scoreBox("AI 評分", t.scores.ai, "評分中")}</div>` : ""}
  </a>`;
}

async function main() {
  const tasks = await get("/api/v1/student/tasks");
  const order = { open: 0, upcoming: 1, ended: 2 };
  tasks.sort((a, b) => order[a.phase] - order[b.phase]);
  const paint = () => render("#app", html`
    <div class="page-head"><div><h1>我的任務</h1>
      <p class="sub">看完學習教材、準備教學教材，再把學到的內容教給聽眾 AI。</p></div></div>
    ${tasks.length ? html`<div class="grid grid-cards">${tasks.map(card)}</div>`
      : html`<div class="card">${emptyState("目前沒有任務", "老師發布任務後會出現在這裡。")}</div>`}`);
  paint();                       // 先顯示任務，分數載入後再補上
  await loadScores(tasks);
  paint();
  // 有任務在「評分中」：評完自動更新（2026-11-30）
  if (tasks.some((t) => nextStep(t) === "評分中")) {
    reloadWhenChanged(async () => JSON.stringify((await get("/api/v1/student/tasks")).map((t) => [t.task_id, t.has_result])));
  }
}

main().catch(toastError);
