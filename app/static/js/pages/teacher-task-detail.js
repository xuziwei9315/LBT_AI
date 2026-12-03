import { del, get, post, put } from "../api.js";
import { markRead } from "../notify.js";
import {
  $, TASK_BADGE, busy, confirmDialog, emptyState, fileIcon, fmtDateTime, fmtDuration, html, icon, pageData, render,
  promptDialog, reloadWhenChanged, sessionBadge, toast, toastError,
} from "../ui.js";

const { taskId } = pageData();

const pad = (n) => String(n).padStart(2, "0");
/** ISO（UTC）→ <input type="datetime-local"> 的當地時間 */
function toLocalInput(d) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** 延長期限（09 的 15-4）：只能往後延。回傳新的 ISO 時間，取消時為 null。 */
function extendDialog(task) {
  return new Promise((resolve) => {
    const cur = new Date(task.end_at);
    const base = new Date(Math.max(cur.getTime(), Date.now()));
    const suggest = new Date(base.getTime() + 7 * 86400000);
    const d = document.createElement("dialog");
    d.className = "modal";
    render(d, html`<form method="dialog">
      <div class="modal-body"><h2>延長期限</h2>
        <p class="muted">目前截止：${fmtDateTime(task.end_at)}。只能往後延${task.status === "已結束" ? "；延長後任務會重新開放，學生可以繼續完成" : ""}。要改成更早的時間請用「編輯」。</p>
        <div class="field" style="margin-top:12px"><label for="new-end">新的截止時間</label>
          <input class="input" type="datetime-local" id="new-end" required value="${toLocalInput(suggest)}" min="${toLocalInput(base)}"></div>
        <p class="small" id="extend-err" style="color:var(--danger);min-height:1.2em"></p></div>
      <div class="modal-actions">
        <button class="btn btn-secondary" value="no" formnovalidate>取消</button>
        <button class="btn btn-primary" value="yes">延長</button>
      </div></form>`);
    document.body.append(d);
    const input = d.querySelector("#new-end");
    d.querySelector("form").addEventListener("submit", (e) => {
      if (e.submitter?.value !== "yes") return;
      const v = new Date(input.value);
      if (!(v > cur) || !(v > new Date())) {
        e.preventDefault();
        d.querySelector("#extend-err").textContent = "新的截止時間要比原本的晚，而且還沒過";
      }
    });
    d.addEventListener("close", () => { resolve(d.returnValue === "yes" ? new Date(input.value).toISOString() : null); d.remove(); });
    d.showModal();
  });
}

const CRITERIA_STATUS = {
  pending: html`<span class="badge plain">產生中</span>`,
  retrying: html`<span class="badge warning">暫時失敗，稍後自動再試</span>`,
  failed: html`<span class="badge danger">產生失敗</span>`,
  overdue: html`<span class="badge danger">太久沒有結果</span>`,
  ready: html`<span class="badge success">已完成</span>`,
};

/** 評分依據：評分 AI 依學習教材產生的六層規準（只看，不能修改；09 的 15-15） */
function criteriaCard(c) {
  if (c.status === "draft") return "";
  const canRetry = ["failed", "overdue"].includes(c.status);
  return html`<div class="card" id="criteria">
    <div class="card-head"><h2>評分依據</h2>${CRITERIA_STATUS[c.status] || ""}</div>
    ${c.status === "ready" ? html`
      <p class="faint small" style="margin-bottom:8px">評分 AI 依學習教材產生，評講義與教學時都以此為準（不含學生分數）。</p>
      <details><summary class="small" style="cursor:pointer">查看六個層次的評分依據</summary>
        <div class="list" style="margin-top:8px">${c.items.map((i) => html`
          <div class="list-item" style="display:block"><div class="label">${i.level_id}. ${i.level_name}</div>
            <div class="small pre">${i.content}</div></div>`)}</div></details>`
    : c.status === "pending" ? html`<p class="faint small">發布後由評分 AI 依學習教材產生，影片較長時可能要幾分鐘。</p>`
    : html`<div class="notice ${c.status === "retrying" ? "warning" : "danger"}">${icon("info")}<div>
        ${c.error ? html`<strong>原因</strong>${c.error.message}` : html`<strong>評分 AI 太久沒有回應</strong>`}
        ${c.status === "retrying" ? html`<div class="small" style="margin-top:4px">系統會自動再送，不用處理。</div>`
          : html`<div class="small" style="margin-top:4px">沒有評分依據時，學生的講義與教學都無法評分。確認學習教材（例如影片是否公開、可嵌入）後按「重新產生」。</div>`}</div></div>
      ${canRetry ? html`<button class="btn btn-secondary btn-sm" id="criteria-retry" style="margin-top:10px" data-busy="送出中…">重新產生評分依據</button>` : ""}`}
  </div>`;
}

function reviewCell(s) {
  if (!s.evaluated_count) return html`<span class="faint">—</span>`;
  if (s.pending_reviews) return html`<span class="badge warning">待評分 ${s.pending_reviews}</span>`;
  return html`<span class="badge success">已評分</span>`;
}

let watching = false;          // 自動更新只開一次（延長期限後 main() 會再跑）

async function main() {
  const [task, overview, criteria] = await Promise.all([
    get(`/api/v1/teacher/tasks/${taskId}`),
    get(`/api/v1/teacher/tasks/${taskId}/students`),
    get(`/api/v1/teacher/tasks/${taskId}/criteria`),
  ]);
  const rows = overview.students;
  // 看過這個任務，就把「○ 份教學等你評分」標為已讀（id 規則見 notify.js）
  markRead(`review-${taskId}-${rows.reduce((n, s) => n + s.evaluated_count, 0)}`);
  const isDraft = task.status === "草稿";
  const pending = rows.reduce((n, s) => n + s.pending_reviews, 0);
  const unlocked = rows.filter((s) => s.materials_total && s.materials_done === s.materials_total).length;
  const taught = rows.filter((s) => s.evaluated_count).length;
  // 評分依據產生中、或有學生的教學在評分中：評完自動更新（2026-11-30）
  if (!watching && (["pending", "retrying"].includes(criteria.status) || rows.some((s) => s.latest_phase === "evaluating"))) {
    watching = true;
    reloadWhenChanged(async () => {
      const [o, c] = await Promise.all([get(`/api/v1/teacher/tasks/${taskId}/students`), get(`/api/v1/teacher/tasks/${taskId}/criteria`)]);
      return JSON.stringify([c.status, o.students.map((s) => [s.user_id, s.evaluated_count, s.latest_phase, s.handout_versions])]);
    });
  }

  render("#app", html`
    <div class="breadcrumb"><a href="/teacher">學習任務</a><span>/</span><span>${task.title}</span></div>
    <div class="page-head">
      <div><div class="row"><h1>${task.title}</h1>${TASK_BADGE[task.status]}</div>
        <p class="sub">${fmtDateTime(task.start_at)} – ${fmtDateTime(task.end_at)}</p></div>
      <div class="row">
        ${isDraft ? html`
          <button class="btn btn-danger" id="delete">${icon("trash")}刪除</button>
          <a class="btn btn-secondary" href="/teacher/tasks/${taskId}/edit">${icon("edit")}編輯</a>
          <button class="btn btn-primary" id="publish" data-busy="發布中…">${icon("send")}發布</button>`
        : html`<button class="btn btn-danger" id="delete">${icon("trash")}刪除</button>
          <a class="btn btn-secondary" href="/teacher/tasks/${taskId}/edit">${icon("edit")}編輯</a>
          <button class="btn btn-secondary" id="extend" data-busy="延長中…">${icon("clock")}延長期限</button>
          <a class="btn btn-secondary" href="/teacher/tasks/${taskId}/scores">${icon("chart")}全班評分</a>
          <a class="btn btn-secondary" href="/api/v1/teacher/tasks/${taskId}/export.csv">${icon("download")}匯出 CSV</a>`}
      </div>
    </div>

    ${isDraft ? html`<div class="notice info" style="margin-bottom:20px">${icon("info")}<div>
      <strong>這是草稿</strong>學生還看不到這個任務。確認內容後按「發布」。</div></div>` : ""}

    <div class="layout-side">
      <div class="stack">
        ${!isDraft ? html`<div class="stats">
          <div class="stat"><div class="k">指派學生</div><div class="v">${rows.length}</div></div>
          <div class="stat"><div class="k">已完成教材</div><div class="v">${unlocked}</div></div>
          <div class="stat"><div class="k">已完成教學</div><div class="v">${taught}</div></div>
          <div class="stat"><div class="k">待評分</div><div class="v" style="color:${pending ? "var(--warning)" : "inherit"}">${pending}</div></div>
        </div>` : ""}
        <div class="card flush">
          <div class="card-head" style="padding:16px 20px 0"><h2>學生學習狀態</h2>
            <span class="hint">點選學生查看紀錄與評分</span></div>
          ${rows.length ? html`<div class="table-wrap"><table class="table">
            <thead><tr><th>學生</th><th>學習教材</th><th>教學教材</th><th>教學</th><th>評分</th></tr></thead>
            <tbody>${rows.map((s) => html`
              <tr class="${isDraft ? "" : "clickable"}" data-href="/teacher/tasks/${taskId}/students/${s.user_id}">
                <td><strong>${s.name}</strong><div class="faint">${s.account}</div></td>
                <td style="min-width:140px"><div class="progress-row">
                  <div class="progress ${s.materials_done === s.materials_total ? "success" : ""}">
                    <span style="width:${s.materials_total ? (s.materials_done / s.materials_total) * 100 : 0}%"></span></div>
                  <span class="small nowrap">${s.materials_done}/${s.materials_total}</span></div></td>
                <td>${s.handout_versions ? html`<span class="small">第 ${s.handout_versions} 版</span>` : html`<span class="faint">未上傳</span>`}</td>
                <td>${s.session_count ? html`<div class="row">
                    ${s.latest_overdue ? html`<span class="badge danger" title="評分 AI 太久沒有結果，點進去可重新送出">評分逾時</span>`
                      : s.latest_idle ? html`<span class="badge plain" title="最後活動：${fmtDateTime(s.last_activity)}">可能已中斷</span>`
                      : sessionBadge(s.latest_phase)}
                    <span class="faint">${s.session_count} 次</span></div>`
                  : html`<span class="faint">尚未開始</span>`}</td>
                <td>${reviewCell(s)}</td>
              </tr>`)}</tbody></table></div>`
          : emptyState("沒有指派學生")}
        </div>
      </div>

      <div class="stack">
        <div class="card">
          <label class="row" style="justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:nowrap;cursor:pointer">
            <span><strong>新帳號自動加入</strong>
              <span class="faint small" style="display:block;margin-top:2px">受試者在登入頁建立帳號後，自動指派這個任務，不用一個一個加</span></span>
            <input type="checkbox" id="auto-assign" ${task.auto_assign ? "checked" : ""} ${task.status === "已結束" ? "disabled" : ""}
              style="width:20px;height:20px;flex:none;margin-top:2px;accent-color:var(--primary)" aria-label="新建立的學生帳號自動加入這個任務">
          </label>
          ${task.status === "已結束" ? html`<p class="faint small" style="margin:8px 0 0">任務已結束，新帳號不會加入。</p>` : ""}
        </div>
        <div class="card">
          <h2 style="margin-bottom:12px">任務說明</h2>
          <p class="pre muted">${task.description || "（未填寫）"}</p>
          <hr class="divider">
          <div class="label" style="margin-bottom:8px">聽眾 AI 提問</div>
          <div class="row"><span class="badge plain">淺 ${task.shallow_count}</span><span class="badge plain">中 ${task.medium_count}</span>
            <span class="badge plain">深 ${task.deep_count}</span><span class="faint">共 ${task.question_total} 題</span></div>
        </div>
        <div class="card">
          <h2 style="margin-bottom:12px">學習教材</h2>
          <div class="list">${task.materials.length ? task.materials.map((m) => html`
            <div class="list-item">${fileIcon(m.type)}<div class="grow"><div class="title">${m.title}</div>
              <div class="faint">${m.is_video ? fmtDuration(m.duration_sec) : m.preview_available ? "可在系統內閱讀" : "僅提供下載"}</div></div></div>`)
            : html`<p class="faint">尚未選擇</p>`}</div>
        </div>
        ${criteriaCard(criteria)}
      </div>
    </div>`);

  $("tbody")?.addEventListener("click", (e) => {
    const row = e.target.closest("tr.clickable");
    if (row) location.href = row.dataset.href;
  });

  $("#extend")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const end = await extendDialog(task);
    if (!end) return;
    await busy(btn, async () => {
      try {
        await post(`/api/v1/teacher/tasks/${taskId}/extend`, { end_at: end });
        toast(`已延長到 ${fmtDateTime(end)}`, "success");
        await main();
      } catch (err) { toastError(err); }
    });
  });

  $("#publish")?.addEventListener("click", async (e) => {
    const ok = await confirmDialog({ title: "發布任務？", ok: "發布",
      body: `發布後 ${task.students.length} 位學生會看到這個任務。學生開始後，學習教材與題數就不能再改。` });
    if (!ok) return;
    await busy(e.currentTarget, async () => {
      try { await post(`/api/v1/teacher/tasks/${taskId}/publish`); toast("已發布", "success"); location.reload(); }
      catch (err) { toastError(err); }
    });
  });

  $("#app").addEventListener("click", async (e) => {
    const btn = e.target.closest("#criteria-retry");
    if (!btn) return;
    await busy(btn, async () => {
      try {
        await post(`/api/v1/teacher/tasks/${taskId}/criteria/retry`);
        toast("已重新送出，完成後會顯示在這裡", "success");
        $("#criteria").outerHTML = criteriaCard({ status: "pending", items: [] }).toString();
      } catch (err) { toastError(err); }
    });
  });

  $("#auto-assign")?.addEventListener("change", async (e) => {
    const box = e.currentTarget;
    box.disabled = true;
    try {
      await put(`/api/v1/teacher/tasks/${taskId}/auto-assign`, { enabled: box.checked });
      toast(box.checked ? "之後新建立的學生帳號會自動加入這個任務" : "已關閉自動加入", "success");
    } catch (err) { box.checked = !box.checked; toastError(err); }
    finally { box.disabled = false; }
  });

  $("#delete")?.addEventListener("click", async () => {
    let ok;
    if (task.started) {
      // 已有學生開始：會連同學生的教學紀錄與評分一起刪，要輸入任務名稱確認（2026-11-29）
      const n = task.students.filter((s) => s.started).length;
      const typed = await promptDialog({ title: "刪除這個任務與所有學生紀錄？", ok: "刪除",
        label: `已有 ${n} 位學生開始。學生的觀看進度、教學教材、講給 AI 聽的紀錄、AI 評分與老師評分會一起刪除，無法復原。確定要刪除請輸入任務名稱「${task.title}」` });
      if (typed === null) return;
      ok = typed.trim() === task.title.trim();
      if (!ok) { toast("任務名稱不一致，沒有刪除", "error"); return; }
    } else {
      ok = await confirmDialog({ title: isDraft ? "刪除這個草稿？" : "刪除這個任務？", ok: "刪除", danger: true,
        body: isDraft ? "刪除後無法復原。" : `還沒有學生開始，刪除後 ${task.students.length} 位學生就看不到這個任務。刪除後無法復原。` });
    }
    if (!ok) return;
    try { await del(`/api/v1/teacher/tasks/${taskId}`); location.href = "/teacher"; }
    catch (err) { toastError(err); }
  });
}

main().catch(toastError);
