import { get } from "../api.js";
import { markRead } from "../notify.js";
import { emptyState, fmtDateTime, html, icon, pageData, reloadWhenChanged, render, scorePill, segmentSource, toastError } from "../ui.js";

const { taskId } = pageData();

function scoreList(items, commentKey = "comment") {
  return html`<div class="list">${items.map((i) => html`<div class="list-item" style="align-items:flex-start">
    <strong style="width:48px;flex:none">${i.level_name}</strong>${scorePill(i.score)}
    <span class="grow small muted">${i[commentKey] || ""}</span></div>`)}</div>`;
}

function totalBox(label, total, max) {
  return html`<div class="stat"><div class="k">${label}</div>
    <div class="total"><span class="v">${total / 2}</span><span class="of">/ ${max / 2}</span></div></div>`;
}

/** 這次教學講了什麼、聽眾 AI 問了什麼（預設收合，和老師評分頁同樣的呈現）。 */
function recordView(r) {
  const segs = r.segments || [];
  const qa = r.qa || [];
  return html`
    <details class="card">
      <summary style="cursor:pointer"><h2 style="display:inline">我的講解逐字稿</h2> <span class="faint">${segs.length} 段</span></summary>
      <div style="margin-top:12px">${segs.length ? segs.map((s) => html`
        <div class="segment"><span class="no">${s.seq}</span><div class="grow"><p class="pre">${s.text}</p>
          ${segmentSource(s)}</div></div>`) : html`<p class="faint">沒有內容</p>`}</div>
    </details>
    <details class="card">
      <summary style="cursor:pointer"><h2 style="display:inline">聽眾 AI 問答</h2> <span class="faint">${qa.length} 題</span></summary>
      <div class="chat" style="margin-top:14px">${qa.length ? qa.map((q) => html`
        <div class="bubble ai"><div class="who">聽眾 AI・${q.difficulty_label}</div><span class="pre">${q.question}</span></div>
        <div class="bubble me"><div class="who">我</div><span class="pre">${q.answer}</span></div>`) : html`<p class="faint">沒有問答</p>`}</div>
    </details>`;
}

function resultView(r) {
  const hev = r.handout.evaluation;
  return html`
    <div class="stats">
      ${hev ? totalBox("文字內容分數", hev.total, hev.max_total) : ""}
      ${totalBox("教學評量分數（AI）", r.teaching.total, r.teaching.max_total)}
      ${r.teacher ? totalBox("老師評分", r.teacher.total, r.teacher.max_total) : html`<div class="stat"><div class="k">老師評分</div><div class="v" style="font-size:16px;margin-top:6px">${icon("clock")} 老師評分中</div></div>`}
    </div>
    <div class="grid grid-2">
      <div class="card">
        <div class="card-head"><h2>教學評量分數</h2><span class="hint">評分 AI・Bloom 六層次</span></div>
        ${scoreList(r.teaching.items)}
      </div>
      <div class="stack">
        <div class="card">
          <div class="card-head"><h2>文字內容分數</h2><span class="hint">教學教材第 ${r.handout.version} 版</span></div>
          ${hev ? scoreList(hev.items) : html`<p class="faint">評分 AI 尚未評完。</p>`}
        </div>
        <div class="card">
          <div class="card-head"><h2>老師評分</h2>${r.teacher ? html`<span class="hint">${fmtDateTime(r.teacher.reviewed_at)}</span>` : ""}</div>
          ${r.teacher ? scoreList(r.teacher.items) : html`<p class="muted">老師還在評分，評完後會顯示在這裡。</p>`}
        </div>
      </div>
    </div>
    <p class="faint">分數：0 = 尚未展現、0.5 = 部分展現、1 = 充分展現。</p>
    ${recordView(r)}`;
}

async function load(sessionId) {
  const q = sessionId ? `?session_id=${sessionId}` : "";
  const data = await get(`/api/v1/student/tasks/${taskId}/results${q}`);
  if (data.result) markRead(`result-${taskId}`);
  const sessions = data.sessions;
  const n = sessions.length;
  render("#app", html`
    <div class="breadcrumb"><a href="/student">我的任務</a><span>/</span><a href="/student/tasks/${taskId}">${data.task.title}</a>
      <span>/</span><span>評量結果</span></div>
    <div class="page-head"><div><h1>評量結果</h1><p class="sub">預設顯示最後一次教學的結果。</p></div>
      ${sessions.some((s) => s.evaluated) ? html`<div class="field" style="min-width:240px"><label for="pick">選擇教學</label>
        <select class="select" id="pick">${sessions.map((s, i) => html`<option value="${s.session_id}" ${s.session_id === data.session_id ? "selected" : ""}
          ${s.evaluated ? "" : "disabled"}>第 ${n - i} 次・${fmtDateTime(s.started_at)}${s.evaluated ? "" : "（評分中）"}</option>`)}</select></div>` : ""}
    </div>
    <div class="stack">${data.result ? resultView(data.result)
      : html`<div class="card">${emptyState("還沒有評量結果", "完成「講給 AI 聽」與問答後，評分 AI 會產生結果。",
          html`<a class="btn btn-primary" href="/student/tasks/${taskId}">回到任務</a>`)}</div>`}</div>`);

  document.querySelector("#pick")?.addEventListener("change", (e) => {
    const id = Number(e.target.value);
    history.replaceState(null, "", `?session=${id}`);
    load(id).catch(toastError);
  });
  return data;
}

// 還有教學在評分中、或教學教材的分數還沒出來：評完自動更新（2026-11-30）
const resultsState = (d) => JSON.stringify([d.sessions.map((s) => s.evaluated), !!d.result?.handout?.evaluation]);
const stillWaiting = (d) => d.sessions.some((s) => !s.evaluated && s.phase === "evaluating") || (d.result && !d.result.handout.evaluation);

const fromUrl = new URLSearchParams(location.search).get("session");
load(fromUrl ? Number(fromUrl) : null).then((d) => {
  if (d && stillWaiting(d)) {
    const q = fromUrl ? `?session_id=${fromUrl}` : "";
    reloadWhenChanged(async () => resultsState(await get(`/api/v1/student/tasks/${taskId}/results${q}`)));
  }
}).catch(toastError);
