import { get, post } from "../api.js";
import {
  $, $$, busy, confirmDialog, emptyState, fileIcon, fmtDateTime, html, icon, pageData, reloadWhenChanged, render, scorePill,
  scoreText, segmentSource, sessionBadge, toast, toastError, totalText,
} from "../ui.js";

const { taskId, studentId } = pageData();
let detail = null;
let nextPending = null;
let watchingSession = null;     // 正在自動更新的教學（切換教學時不重複開）     // 下一位有待評分教學的學生（依學生狀態表的順序，從目前這位往後找）

async function findNextPending() {
  const { students } = await get(`/api/v1/teacher/tasks/${taskId}/students`);
  const i = students.findIndex((s) => String(s.user_id) === String(studentId));
  const order = [...students.slice(i + 1), ...students.slice(0, Math.max(i, 0))];
  return order.find((s) => s.pending_reviews > 0) || null;
}

const nextButton = (cls = "btn-secondary") => (nextPending
  ? html`<a class="btn ${cls}" href="/teacher/tasks/${taskId}/students/${nextPending.user_id}">下一位待評分：${nextPending.name}${icon("arrow")}</a>`
  : "");

function sessionList(sessions, current) {
  if (!sessions.length) return html`<p class="faint">學生還沒有開始教學。</p>`;
  return html`<div class="list">${sessions.map((s, i) => html`
    <a class="list-item" href="?session=${s.session_id}" style="color:inherit;text-decoration:none;${s.session_id === current ? "font-weight:700" : ""}">
      <div class="grow"><div class="title">${s.session_id === current ? "▸ " : ""}第 ${sessions.length - i} 次教學</div>
        <div class="faint">${fmtDateTime(s.started_at)}・教學教材第 ${s.handout_version} 版</div></div>
      ${s.reviewed ? html`<span class="badge success">已評分</span>` : s.evaluated ? html`<span class="badge warning">待評分</span>`
        : s.evaluation_overdue ? html`<span class="badge danger">評分逾時</span>` : s.idle ? html`<span class="badge plain">可能已中斷</span>`
        : sessionBadge(s.phase)}
    </a>`)}</div>`;
}

function transcriptBlock(v) {
  return html`
    <details class="card" ${v.reviewed ? "" : "open"}>
      <summary style="cursor:pointer"><h2 style="display:inline">教學逐字稿</h2> <span class="faint">${v.segments.length} 段</span></summary>
      <div style="margin-top:12px">${v.segments.length ? v.segments.map((s) => html`
        <div class="segment"><span class="no">${s.seq}</span><div class="grow"><p class="pre">${s.text}</p>
          ${segmentSource(s)}</div></div>`) : html`<p class="faint">沒有內容</p>`}</div>
    </details>
    <details class="card" ${v.reviewed ? "" : "open"}>
      <summary style="cursor:pointer"><h2 style="display:inline">聽眾 AI 問答</h2> <span class="faint">${v.qa.length} 題</span></summary>
      <div class="chat" style="margin-top:14px">${v.qa.map((q) => html`
        <div class="bubble ai"><div class="who">聽眾 AI・${q.difficulty_label}</div><span class="pre">${q.question}</span></div>
        <div class="bubble me"><div class="who">學生</div><span class="pre">${q.answer}</span></div>`)}</div>
    </details>
    <details class="card">
      <summary style="cursor:pointer"><h2 style="display:inline">學生的教學教材</h2> <span class="faint">第 ${v.handout.version} 版</span></summary>
      <div style="margin-top:12px" class="stack">
        <div class="row">${fileIcon(v.handout.type)}<div class="grow"><strong>${v.handout.title}</strong>
          <div class="faint">${fmtDateTime(v.handout.uploaded_at)}</div></div>
          <a class="btn btn-secondary btn-sm" href="/api/v1/teacher/handouts/${v.handout.handout_id}/file">${icon("download")}下載</a></div>
        ${v.handout.text_preview ? html`<div class="card" style="background:var(--surface-2);box-shadow:none;max-height:360px;overflow:auto">
          <p class="pre small">${v.handout.text_preview}</p></div>` : html`<p class="faint">無法擷取文字，請下載檔案查看。</p>`}
      </div>
    </details>`;
}

function reviewForm(v) {
  return html`
    <div class="card">
      <div class="card-head"><h2>Bloom 重點摘要</h2><span class="hint">由評分 AI 整理，不含分數</span></div>
      <div class="list">${v.summaries.map((s) => html`
        <div class="list-item" style="align-items:flex-start"><span class="badge primary plain" style="min-width:64px;justify-content:center">${s.level_name}</span>
          <p class="grow pre">${s.text}</p></div>`)}</div>
    </div>
    ${transcriptBlock(v)}
    <form class="card" id="review">
      <div class="card-head"><h2>人工評分</h2><span class="hint">送出後才會顯示 AI 評分，並且不能修改</span></div>
      ${v.summaries.map((s) => html`
        <div class="level-row">
          <div class="level-name">${s.level_name}</div>
          <div class="seg-choice" role="radiogroup" aria-label="${s.level_name}">
            ${[0, 1, 2].map((n) => html`<input type="radio" id="l${s.level_id}-${n}" name="l${s.level_id}" value="${n}" required>
              <label for="l${s.level_id}-${n}">${scoreText(n)}</label>`)}
          </div>
          <input class="input" name="c${s.level_id}" maxlength="2000" placeholder="評語（選填）">
        </div>`)}
      <div class="form-actions" style="margin-top:16px">
        <button class="btn btn-primary" data-busy="送出中…">${icon("check")}送出評分</button></div>
    </form>`;
}

function comparison(v) {
  const c = v.comparison;
  const diffCell = (d) => (d === null ? "—" : d === 0 ? html`<span class="faint">相同</span>`
    : html`<span class="${d > 0 ? "diff-up" : "diff-down"}">${d > 0 ? "+" : ""}${d / 2}</span>`);
  const hev = c.handout_evaluation;
  return html`
    <div class="notice success">${icon("check")}<div><strong>已完成評分</strong>${fmtDateTime(c.reviewed_at)} 送出。以下為 AI 與人工評分的比較。
      ${nextPending ? html`<div style="margin-top:10px">${nextButton("btn-primary btn-sm")}</div>`
        : html`<div style="margin-top:6px"><a href="/teacher/tasks/${taskId}">這個任務沒有其他待評分的學生，回到任務</a></div>`}</div></div>
    <div class="card">
      <div class="card-head"><h2>教學評量分數</h2></div>
      <div class="grid grid-2" style="margin-bottom:16px">
        <div class="stat"><div class="k">教師評分</div><div class="total"><span class="v">${c.teacher_total / 2}</span><span class="of">/ ${c.max_total / 2}</span></div></div>
        <div class="stat"><div class="k">AI 評分</div><div class="total"><span class="v">${c.ai_total / 2}</span><span class="of">/ ${c.max_total / 2}</span></div></div>
      </div>
      <div class="table-wrap"><table class="table score-table">
        <thead><tr><th>指標</th><th>教師</th><th>AI</th><th>差異</th><th>教師評語</th></tr></thead>
        <tbody>${c.levels.map((l) => html`<tr>
          <td><strong>${l.level_name}</strong></td><td>${scorePill(l.teacher_score)}</td><td>${scorePill(l.ai_score)}</td>
          <td>${diffCell(l.diff)}</td><td class="small">${l.teacher_comment || html`<span class="faint">—</span>`}</td></tr>`)}
        </tbody></table></div>
    </div>
    <div class="card">
      <div class="card-head"><h2>文字內容分數（AI）</h2><span class="hint">教學教材第 ${v.handout.version} 版</span></div>
      ${hev ? html`<div class="list">${hev.items.map((i) => html`<div class="list-item">
          <strong style="width:56px">${i.level_name}</strong>${scorePill(i.score)}<span class="grow small muted">${i.comment}</span></div>`)}</div>
        <p class="faint" style="margin-top:10px">合計 ${totalText(hev.total, hev.max_total)}</p>`
      : html`<p class="faint">評分 AI 尚未評完。</p>`}
    </div>
    <details class="card"><summary style="cursor:pointer"><h2 style="display:inline">Bloom 重點摘要</h2></summary>
      <div class="list" style="margin-top:12px">${v.summaries.map((s) => html`<div class="list-item" style="align-items:flex-start">
        <strong style="width:56px">${s.level_name}</strong><p class="grow pre small">${s.text}</p></div>`)}</div></details>
    ${transcriptBlock(v)}`;
}

function sessionPanel(v) {
  if (!v.evaluated) {
    if (v.evaluation_overdue) {
      return html`<div class="notice danger">${icon("alert")}<div><strong>評分 AI 太久沒有結果</strong>
        問答在 ${fmtDateTime(v.ended_at)} 結束，到現在還沒有評分。可以重新送出；若仍然失敗，請通知 AI 組並查看 logs/app.log。
        <div style="margin-top:10px"><button class="btn btn-primary btn-sm" id="retry" data-busy="送出中…">${icon("refresh")}重新送出評分</button></div></div></div>
        ${transcriptBlock(v)}`;
    }
    if (v.idle) {
      return html`<div class="notice warning">${icon("clock")}<div><strong>可能已中斷</strong>
        學生最後一次動作是 ${fmtDateTime(v.last_activity)}，之後就沒有進度。學生回來後可以接續，資料不會遺失。</div></div>${transcriptBlock(v)}`;
    }
    const text = { teaching: "學生正在講解。", qa: "學生正在回答聽眾 AI 的問題。", evaluating: "評分 AI 正在評量，完成後才能評分。" }[v.phase] || "";
    return html`<div class="notice info">${icon("clock")}<div><strong>尚無法評分</strong>${text}</div></div>${transcriptBlock(v)}`;
  }
  return v.reviewed ? comparison(v) : reviewForm(v);
}

async function loadSession(sessionId) {
  render("#session", html`<div class="loading"><span class="spinner"></span>載入中…</div>`);
  const v = await get(`/api/v1/teacher/sessions/${sessionId}`);
  render("#session", html`<div class="stack">
    <div class="row"><h2>${fmtDateTime(v.started_at)} 的教學</h2>${sessionBadge(v.phase)}</div>
    ${sessionPanel(v)}</div>`);
  // 還沒評完（學生還在講、或評分 AI 正在評）：狀態一變就自動更新（2026-11-30）；評完才出現評分表，所以不會打斷老師填寫
  if (!v.evaluated && watchingSession !== sessionId) {
    watchingSession = sessionId;
    reloadWhenChanged(async () => {
      if (watchingSession !== sessionId) return undefined;       // 老師已切到別的教學：停止這個
      const x = await get(`/api/v1/teacher/sessions/${sessionId}`);
      return `${x.phase}|${x.evaluated}`;
    }, { every: 5000 });
  }

  $("#retry")?.addEventListener("click", (e) => busy(e.currentTarget, async () => {
    try {
      await post(`/api/v1/teacher/sessions/${sessionId}/retry-evaluation`);
      toast("已重新送出，請稍後重新整理", "success");
      setTimeout(() => reload(sessionId).catch(toastError), 3000);
    } catch (err) { toastError(err); }
  }));

  $("#review")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    const items = v.summaries.map((s) => ({
      level_id: s.level_id,
      score: Number(form.querySelector(`input[name=l${s.level_id}]:checked`)?.value ?? NaN),
      comment: form.querySelector(`input[name=c${s.level_id}]`).value.trim() || null,
    }));
    const missing = items.filter((i) => Number.isNaN(i.score));
    if (missing.length) { toast(`還有 ${missing.length} 個指標沒有評分`, "error"); return; }
    const ok = await confirmDialog({ title: "送出評分？", ok: "送出", body: "送出後不能修改，並會顯示 AI 的評分供比較。" });
    if (!ok) return;
    await busy(e.submitter, async () => {
      try {
        await post(`/api/v1/teacher/sessions/${sessionId}/review`, { items });
        toast("評分已送出", "success");
        await reload(sessionId);
      } catch (err) { toastError(err); }
    });
  });
}

async function reload(sessionId) {
  [detail, nextPending] = await Promise.all([
    get(`/api/v1/teacher/tasks/${taskId}/students/${studentId}`),
    findNextPending().catch(() => null),
  ]);
  const d = detail;
  const evaluated = d.sessions.filter((s) => s.evaluated);
  // 預設：最新一個待評分的場次；沒有的話選最新的場次
  const current = sessionId ?? (evaluated.find((s) => !s.reviewed) || evaluated[0] || d.sessions[0])?.session_id ?? null;

  render("#app", html`
    <div class="breadcrumb"><a href="/teacher">學習任務</a><span>/</span><a href="/teacher/tasks/${taskId}">${d.task.title}</a>
      <span>/</span><span>${d.student.name}</span></div>
    <div class="page-head">
      <div class="row"><span class="avatar" style="width:44px;height:44px;font-size:18px">${d.student.name.slice(0, 1)}</span>
        <div><h1>${d.student.name}</h1><p class="faint">${d.student.account}</p></div></div>
      <div class="row"><a class="btn btn-secondary" href="/api/v1/teacher/tasks/${taskId}/export.csv?student_id=${studentId}">${icon("download")}匯出個人評分</a>
        ${nextButton()}</div>
    </div>
    <div class="layout-side">
      <div id="session">${current ? "" : html`<div class="card">${emptyState("還沒有教學紀錄", "學生完成「講給 AI 聽」與問答後，會出現在這裡。")}</div>`}</div>
      <div class="stack">
        <div class="card"><h2 style="margin-bottom:12px">教學紀錄</h2>${sessionList(d.sessions, current)}</div>
        <div class="card"><h2 style="margin-bottom:12px">學習教材</h2>
          <div class="list">${d.materials.map((m) => html`<div class="list-item">${fileIcon(m.type)}
            <div class="grow"><div class="title">${m.title}</div>
              <div class="faint">${m.is_video ? `已看 ${Math.round(m.progress.ratio * 100)}%` : m.progress.completed ? "已開啟" : "未開啟"}</div></div>
            ${m.progress.completed ? html`<span class="badge success">完成</span>` : html`<span class="badge plain">未完成</span>`}</div>`)}</div></div>
        <div class="card"><h2 style="margin-bottom:12px">教學教材</h2>
          ${d.handouts.length ? html`<div class="list">${d.handouts.map((h) => html`<div class="list-item">
            <div class="grow"><div class="title">第 ${h.version} 版・${h.title}</div><div class="faint">${fmtDateTime(h.uploaded_at)}</div>
              ${h.evaluation_overdue ? html`<button class="btn btn-danger btn-sm" style="margin-top:6px" data-retry-handout="${h.handout_id}">${icon("refresh")}評分逾時，重新送出</button>` : ""}</div>
            <a class="btn btn-ghost btn-sm" href="/api/v1/teacher/handouts/${h.handout_id}/file" title="下載">${icon("download")}</a></div>`)}</div>`
          : html`<p class="faint">尚未上傳</p>`}</div>
      </div>
    </div>`);

  $$("[data-retry-handout]").forEach((b) => b.addEventListener("click", () => busy(b, async () => {
    try { await post(`/api/v1/teacher/handouts/${b.dataset.retryHandout}/retry-evaluation`); toast("已重新送出", "success"); b.remove(); }
    catch (err) { toastError(err); }
  })));

  $$(".list a[href^='?session=']").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    const id = Number(new URL(a.href).searchParams.get("session"));
    history.replaceState(null, "", `?session=${id}`);
    reload(id).catch(toastError);
  }));
  if (current) await loadSession(current);
}

const fromUrl = new URLSearchParams(location.search).get("session");
reload(fromUrl ? Number(fromUrl) : null).catch(toastError);
