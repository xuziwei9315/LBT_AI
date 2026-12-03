import { get } from "../api.js";
import { emptyState, fmtShort, html, icon, pageData, render, scorePill, toastError } from "../ui.js";

const { taskId } = pageData();

function diff(t, a) {
  if (t === null || a === null) return "";
  const d = t - a;
  return d === 0 ? "" : html`<span class="${d > 0 ? "diff-up" : "diff-down"} small">${d > 0 ? "+" : ""}${d / 2}</span>`;
}

async function main() {
  const data = await get(`/api/v1/teacher/tasks/${taskId}/scores`);
  const rows = data.students;
  const avg = data.average;

  render("#app", html`
    <div class="breadcrumb"><a href="/teacher">學習任務</a><span>/</span><a href="/teacher/tasks/${taskId}">${data.task.title}</a>
      <span>/</span><span>全班評分</span></div>
    <div class="page-head">
      <div><h1>全班評分</h1><p class="sub">每位學生最後一次「已由老師評分」的教學。還沒評分的學生不顯示 AI 分數。</p></div>
      <a class="btn btn-secondary" href="/api/v1/teacher/tasks/${taskId}/export.csv">${icon("download")}匯出 CSV</a>
    </div>
    <div class="stats" style="margin-bottom:20px">
      <div class="stat"><div class="k">已評分</div><div class="v">${data.reviewed_count} / ${rows.length}</div></div>
      <div class="stat"><div class="k">教師平均（滿分 6）</div><div class="v">${avg.teacher_total === null ? "—" : (avg.teacher_total / 2).toFixed(2)}</div></div>
      <div class="stat"><div class="k">AI 平均（滿分 6）</div><div class="v">${avg.ai_total === null ? "—" : (avg.ai_total / 2).toFixed(2)}</div></div>
    </div>
    ${rows.length ? html`<div class="card flush"><div class="table-wrap"><table class="table score-table compact">
      <thead><tr><th>學生</th>${data.levels.map((l) => html`<th style="text-align:center">${l.level_name}<div class="faint" style="font-weight:500">師／AI</div></th>`)}
        <th>教師總分</th><th>AI 總分</th><th>文字內容</th><th>評分時間</th></tr></thead>
      <tbody>${rows.map((r) => html`<tr>
        <td><a href="/teacher/tasks/${taskId}/students/${r.user_id}${r.session_id ? `?session=${r.session_id}` : ""}"><strong>${r.name}</strong></a>
          <div class="faint">${r.account}</div></td>
        ${r.session_id ? html`
          ${r.levels.map((l) => html`<td style="text-align:center;white-space:nowrap">${scorePill(l.teacher)} ${scorePill(l.ai)}<div>${diff(l.teacher, l.ai)}</div></td>`)}
          <td class="score">${r.teacher_total / 2} <span class="faint">/ ${r.max_total / 2}</span></td>
          <td class="score">${r.ai_total / 2} <span class="faint">/ ${r.max_total / 2}</span></td>
          <td class="score">${r.handout_total === null ? "—" : html`${r.handout_total / 2} <span class="faint">/ ${r.handout_max / 2}</span>`}</td>
          <td class="small nowrap">${fmtShort(r.reviewed_at)}</td>`
        : html`<td colspan="${data.levels.length + 4}" class="faint">尚未評分</td>`}
      </tr>`)}</tbody></table></div></div>`
    : html`<div class="card">${emptyState("沒有指派學生")}</div>`}
    <p class="faint" style="margin-top:12px">分數：0＝尚未展現、0.5＝部分展現、1＝充分展現。綠色＋表示老師給分比 AI 高。</p>`);
}

main().catch(toastError);
