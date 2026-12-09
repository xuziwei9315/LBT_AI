import { get, post, upload } from "../api.js";
import { markRead } from "../notify.js";
import {
  $, busy, fileIcon, fmtDateTime, fmtDuration, fromNow, html, icon, pageData, phaseBadge, render, scorePill,
  sessionBadge, toast, toastError, totalText,
} from "../ui.js";

const { taskId } = pageData();
const ACCEPT = ".pdf,.ppt,.pptx,.doc,.docx";
let pollTimer = null;

function stepper(t) {
  const steps = [["學習教材", t.unlocked], ["教學教材", t.handout_versions > 0], ["講給 AI 聽", t.session_count > 0], ["評量結果", t.has_result]];
  const current = steps.findIndex(([, done]) => !done);
  return html`<div class="stepper">${steps.map(([label, done], i) => html`
    <div class="step ${done ? "done" : i === current ? "current" : ""}">
      <span class="num">${done ? icon("check", "icon") : i + 1}</span>${label}</div>`)}</div>`;
}

function materialsCard(t) {
  return html`<div class="card">
    <div class="card-head"><h2>1. 學習教材</h2>
      <span class="hint">${t.materials_done}/${t.materials_total} 完成</span></div>
    <div class="list">${t.materials.map((m) => {
      const p = m.progress;
      const status = m.is_video
        ? html`<div class="progress-row" style="max-width:260px"><div class="progress ${p.completed ? "success" : ""}">
            <span style="width:${Math.round(p.ratio * 100)}%"></span></div><span class="faint nowrap">${Math.round(p.ratio * 100)}%</span></div>`
        : html`<span class="faint">${p.completed ? "已開啟" : "開啟或下載即完成"}</span>`;
      return html`<div class="list-item">${fileIcon(m.type)}
        <div class="grow"><div class="title">${m.title}</div>
          <div class="row" style="gap:8px">${m.is_video ? html`<span class="faint">${fmtDuration(m.duration_sec)}</span>` : ""}${status}</div></div>
        ${p.completed ? html`<span class="badge success">完成</span>` : ""}
        ${t.phase === "open" ? html`<a class="btn ${p.completed ? "btn-secondary" : "btn-primary"} btn-sm"
            href="/student/tasks/${taskId}/materials/${m.material_id}">${p.completed ? "再看一次" : m.is_video ? "觀看" : "開啟"}</a>` : ""}
      </div>`;
    })}</div>
    ${!t.unlocked && t.phase === "open" ? html`<p class="faint" style="margin-top:12px">影片看到 80%、文件開啟或下載，全部完成後就能進行下一步。</p>` : ""}
  </div>`;
}

function evaluationBlock(ev, overdue) {
  if (!ev && overdue) {
    return html`<div class="notice warning">${icon("alert")}<div><strong>評分時間比預期久</strong>
      可以先繼續下一步；如果一直沒有結果，請通知老師。</div></div>`;
  }
  if (!ev) return html`<div class="row faint"><span class="spinner"></span>評分 AI 正在評量…</div>`;
  return html`<div class="list">${ev.items.map((i) => html`<div class="list-item" style="align-items:flex-start">
      <strong style="width:48px">${i.level_name}</strong>${scorePill(i.score)}<span class="grow small muted">${i.comment}</span></div>`)}</div>
    <p class="faint" style="margin-top:8px">文字內容分數 ${totalText(ev.total, ev.max_total)}</p>`;
}

function handoutCard(t) {
  const locked = !t.unlocked;
  const latest = t.handouts[0];
  const older = t.handouts.slice(1);
  return html`<div class="card ${locked ? "locked" : ""}" style="${locked ? "opacity:.6" : ""}">
    <div class="card-head"><h2>2. 教學教材</h2>${locked ? html`<span class="badge plain">${icon("lock")}完成學習教材後開放</span>` : ""}</div>
    ${locked ? html`<p class="muted">把你準備的講稿或簡報上傳，評分 AI 會給你文字內容分數與修改建議。</p>` : html`
      ${latest ? html`<div class="stack">
        <div class="row">${fileIcon(latest.type)}<div class="grow"><strong>第 ${latest.version} 版・${latest.title}</strong>
          <div class="faint">${fmtDateTime(latest.uploaded_at)}${latest.text_extracted ? "" : "・無法讀取文字，評分可能不準確"}</div></div>
          <a class="btn btn-ghost btn-sm" href="/api/v1/student/handouts/${latest.handout_id}/file" title="下載">${icon("download")}</a></div>
        ${evaluationBlock(latest.evaluation, latest.evaluation_overdue)}
      </div><hr class="divider">` : ""}
      ${t.phase === "open" ? html`<label class="dropzone" id="drop" style="padding:20px">
        <input type="file" id="file" accept="${ACCEPT}" hidden>
        <div><strong>${latest ? "上傳修改後的版本" : "上傳教學教材"}</strong></div>
        <div class="faint">PDF、PPT／PPTX、Word。重新上傳會新增一個版本，舊版本與評分都會保留。</div>
      </label><div id="up" class="faint" style="margin-top:8px"></div>` : ""}
      ${older.length ? html`<details style="margin-top:12px"><summary class="faint" style="cursor:pointer">之前的版本（${older.length}）</summary>
        <div class="list" style="margin-top:8px">${older.map((h) => html`<div class="list-item">
          <div class="grow"><div class="title">第 ${h.version} 版・${h.title}</div><div class="faint">${fmtDateTime(h.uploaded_at)}</div></div>
          ${h.evaluation ? html`<span class="small">${totalText(h.evaluation.total, h.evaluation.max_total)}</span>` : ""}
          <a class="btn btn-ghost btn-sm" href="/api/v1/student/handouts/${h.handout_id}/file">${icon("download")}</a></div>`)}</div></details>` : ""}
    `}
  </div>`;
}

function teachCard(t) {
  const ready = t.unlocked && t.handout_versions > 0;
  const active = t.active_session_id;
  // 因1209改回不限次數，故將此程式保留但不使用：
  //   按鈕條件原本是 t.phase === "open" && ready && (active || t.can_teach_again !== false)
  //   達到次數時顯示的提示：
  //   ${t.session_count && !active && t.can_teach_again === false ? html`<p class="faint">已達這個任務可以講的次數，結果請看「評量結果」。</p>` : ""}
  return html`<div class="card" style="${ready ? "" : "opacity:.6"}">
    <div class="card-head"><h2>3. 講給 AI 聽</h2>${!ready ? html`<span class="badge plain">${icon("lock")}上傳教學教材後開放</span>` : ""}</div>
    <p class="muted" style="margin-bottom:14px">用麥克風把你學到的內容教給聽眾 AI。聽眾 AI 一開始什麼都不知道，只會根據你講的內容提問。</p>
    ${t.phase === "open" && ready ? html`<button class="btn btn-primary btn-lg" id="teach" data-busy="準備中…">
      ${icon("mic")}${active ? "繼續上次的講解" : t.session_count ? "再講一次" : "開始講給 AI 聽"}</button>` : ""}
    ${t.sessions.length ? html`<div class="list" style="margin-top:16px">${t.sessions.map((s, i) => html`<div class="list-item">
      <div class="grow"><div class="title">第 ${t.sessions.length - i} 次</div><div class="faint">${fmtDateTime(s.started_at)}</div></div>
      ${sessionBadge(s.phase)}</div>`)}</div>` : ""}
  </div>`;
}

function resultCard(t) {
  return html`<div class="card" style="${t.has_result ? "" : "opacity:.6"}">
    <div class="card-head"><h2>4. 評量結果</h2></div>
    <p class="muted" style="margin-bottom:14px">文字內容分數、教學評量分數，以及老師的評分。</p>
    ${t.has_result ? html`<a class="btn btn-secondary" href="/student/tasks/${taskId}/results">${icon("chart")}查看評量結果</a>`
      : html`<span class="faint">完成「講給 AI 聽」後就能查看。</span>`}
  </div>`;
}

function banner(t) {
  if (t.phase === "upcoming") return html`<div class="notice info">${icon("clock")}<div><strong>任務尚未開始</strong>${fmtDateTime(t.start_at)} 開始。</div></div>`;
  if (t.phase === "ended") return html`<div class="notice warning">${icon("lock")}<div><strong>任務已結束</strong>已經不能再進行學習活動，評量結果仍可以查看。</div></div>`;
  return "";
}

async function load() {
  const t = await get(`/api/v1/student/tasks/${taskId}`);
  markRead(`new-${taskId}`);      // 打開過就不算新任務
  render("#app", html`
    <div class="breadcrumb"><a href="/student">我的任務</a><span>/</span><span>${t.title}</span></div>
    <div class="page-head"><div><div class="row"><h1>${t.title}</h1>${phaseBadge(t.phase)}</div>
      <p class="sub">截止：${fmtDateTime(t.end_at)}${t.phase === "open" ? `（${fromNow(t.end_at)}）` : ""}</p></div></div>
    ${banner(t)}
    ${t.description ? html`<div class="card" style="margin:16px 0"><p class="pre">${t.description}</p></div>` : ""}
    <div style="margin-top:16px">${stepper(t)}</div>
    <div class="grid grid-2">${materialsCard(t)}${handoutCard(t)}${teachCard(t)}${resultCard(t)}</div>`);

  $("#file")?.addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    const status = $("#up");
    try {
      await upload(`/api/v1/student/tasks/${taskId}/handouts`, form, (p) => { status.textContent = p < 1 ? `上傳中 ${Math.round(p * 100)}%` : "處理中…"; });
      toast("已上傳，評分 AI 正在評量", "success");
      await load();
    } catch (err) { status.textContent = ""; toastError(err); }
  });
  const drop = $("#drop");
  drop?.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop?.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop?.addEventListener("drop", (e) => {
    e.preventDefault(); drop.classList.remove("over");
    const input = $("#file");
    input.files = e.dataTransfer.files;
    input.dispatchEvent(new Event("change"));
  });

  $("#teach")?.addEventListener("click", (e) => busy(e.currentTarget, async () => {
    try {
      const s = await post(`/api/v1/student/tasks/${taskId}/sessions`);
      location.href = `/student/tasks/${taskId}/teach?session=${s.session_id}`;
    } catch (err) { toastError(err); }
  }));

  // 最新版教學教材還在評分中 → 自動更新
  clearTimeout(pollTimer);
  const waiting = t.handouts[0] && !t.handouts[0].evaluation;
  if (waiting) pollTimer = setTimeout(() => load().catch(toastError), t.handouts[0].evaluation_overdue ? 30000 : 2500);
}

load().catch(toastError);
