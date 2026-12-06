import { get, post, put } from "../api.js";
import {
  $, $$, busy, confirmDialog, emptyState, fileIcon, fmtDuration, html, icon, pageData, render, toast, toastError,
} from "../ui.js";

let { taskId } = pageData();

/** ISO（UTC）→ <input type="datetime-local"> 的當地時間字串 */
function toLocalInput(iso) {
  const d = iso ? new Date(iso) : new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
const fromLocalInput = (v) => new Date(v).toISOString();

function defaults() {
  const start = new Date();
  start.setSeconds(0, 0);
  const end = new Date(start.getTime() + 7 * 86400000);
  end.setHours(23, 59, 0, 0);
  return { title: "", description: "", start_at: start.toISOString(), end_at: end.toISOString(),
    shallow_count: 2, medium_count: 2, deep_count: 3, materials: [], students: [] };   // 預設 7 題：淺 2、中 2、深 3（2026-12-02）
}

async function main() {
  const [task, materials, students] = await Promise.all([
    taskId ? get(`/api/v1/teacher/tasks/${taskId}`) : Promise.resolve(defaults()),
    get("/api/v1/teacher/materials"),
    get("/api/v1/teacher/students"),
  ]);
  // 發布後也能編輯（09 的 13-28）：已有學生開始 → 學習教材、題數鎖住，已開始的學生不能取消指派
  const published = Boolean(taskId) && task.status !== "草稿";
  const locked = published && task.started;
  const chosenM = new Set(task.materials.map((m) => m.material_id));
  const chosenS = new Set(task.students.map((s) => s.user_id));
  const startedS = new Set(task.students.filter((s) => s.started).map((s) => s.user_id));
  const lockNote = (what) => (locked ? html`<div class="notice info" style="margin-bottom:12px">${icon("info")}<div>
    已經有學生開始這個任務，${what}不能再改（避免學生之間的條件不同）。</div></div>` : "");

  render("#app", html`
    <div class="breadcrumb"><a href="/teacher">學習任務</a><span>/</span><span>${taskId ? task.title : "建立任務"}</span></div>
    <div class="page-head"><div><h1>${taskId ? "編輯任務" : "建立任務"}</h1>
      <p class="sub">${published
        ? (locked ? "已發布：名稱、說明、期限、指派學生可以改；學習教材與提問題數已鎖定。" : "已發布：還沒有學生開始，所有內容都可以改。")
        : "發布前都可以修改；發布後名稱、期限、學生仍可改，學習教材與題數在學生開始後就不能改。"}</p></div></div>

    <form id="form" class="layout-side" novalidate>
      <div class="stack">
        <div class="card stack">
          <h2>基本資料</h2>
          <div class="field"><label for="title">任務名稱</label>
            <input class="input" id="title" maxlength="100" required value="${task.title}" placeholder="例如：光合作用"></div>
          <div class="field"><label for="description">說明（給學生看）</label>
            <textarea class="textarea" id="description" maxlength="5000" placeholder="這次要教的重點，例如：加法的意思、交換律、舉一個生活例子">${task.description || ""}</textarea>
            <div class="help">學生在任務頁與「講給 AI 聽」時都看得到。寫出這次要教的重點，學生比較知道要講什麼（評分依據是照學習教材產生的）。</div></div>
          <div class="grid grid-2">
            <div class="field"><label for="start">開始時間</label>
              <input class="input" type="datetime-local" id="start" required value="${toLocalInput(task.start_at)}"></div>
            <div class="field"><label for="end">截止時間</label>
              <input class="input" type="datetime-local" id="end" required value="${toLocalInput(task.end_at)}">
              <span class="help">截止後任務自動結束，未完成的學生不能再進入。</span></div>
          </div>
        </div>

        <div class="card">
          <div class="card-head"><h2>學習教材</h2><span class="hint" id="m-count"></span></div>
          ${lockNote("學習教材")}
          ${published && !locked ? html`<p class="faint small" style="margin-bottom:8px">更換學習教材後，評分依據會依新教材重新產生。</p>` : ""}
          ${materials.length ? html`<div class="check-list">${materials.filter((m) => !locked || chosenM.has(m.material_id)).map((m) => html`
            <label class="check-item"><input type="checkbox" name="material" value="${m.material_id}" ${chosenM.has(m.material_id) ? "checked" : ""} ${locked ? "disabled" : ""}>
              ${fileIcon(m.type)}<span class="grow"><strong>${m.title}</strong>
              <span class="faint"> ${m.is_video ? fmtDuration(m.duration_sec) : m.filename}</span></span></label>`)}
            </div><p class="faint" style="margin-top:8px">學生必須完成所有選取的教材（影片看到 80%、文件開啟或下載）才能開始教學。</p>`
          : emptyState("還沒有教材", "請先上傳學習教材。", html`<a class="btn btn-secondary" href="/teacher/materials">${icon("upload")}上傳教材</a>`)}
        </div>

        <div class="card">
          <div class="card-head"><h2>指派學生</h2>
            <div class="row"><span class="hint" id="s-count"></span>
              <button type="button" class="btn btn-ghost btn-sm" id="all">全選</button>
              <button type="button" class="btn btn-ghost btn-sm" id="none">全不選</button></div></div>
          ${students.length ? html`<div class="check-list">${students.map((s) => html`
            <label class="check-item"><input type="checkbox" name="student" value="${s.user_id}" ${chosenS.has(s.user_id) ? "checked" : ""} ${startedS.has(s.user_id) ? "disabled" : ""}>
              <span class="avatar">${s.name.slice(0, 1)}</span><span class="grow"><strong>${s.name}</strong>
              <span class="faint"> ${s.account}</span></span>${startedS.has(s.user_id) ? html`<span class="badge plain" title="已經開始，不能取消指派">已開始</span>` : ""}</label>`)}</div>`
          : emptyState("沒有學生帳號", "學生帳號由管理者建立。")}
        </div>
      </div>

      <div class="stack" style="position:sticky;top:80px">
        <div class="card">
          <label class="row" style="justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:nowrap;cursor:pointer">
            <span><strong>新帳號自動加入</strong>
              <span class="faint small" style="display:block;margin-top:2px">受試者在登入頁建立帳號後，自動指派這個任務，不用一個一個加</span></span>
            <input type="checkbox" id="auto-assign" ${task.auto_assign ? "checked" : ""} ${task.status === "已結束" ? "disabled" : ""}
              style="width:20px;height:20px;flex:none;margin-top:2px;accent-color:var(--primary)" aria-label="新建立的學生帳號自動加入這個任務">
          </label>
        </div>
        <div class="card stack">
          <h2>聽眾 AI 提問</h2>
          <p class="faint">學生講解完後，聽眾 AI 依這裡的題數提問。</p>
          ${lockNote("題數")}
          ${[["shallow", "淺層"], ["medium", "中層"], ["deep", "深層"]].map(([k, label]) => html`
            <div class="row" style="justify-content:space-between"><label for="${k}"><strong>${label}</strong> 題數</label>
              <input class="input" type="number" id="${k}" min="0" max="20" value="${task[`${k}_count`]}" style="width:90px" ${locked ? "disabled" : ""}></div>`)}
          <div class="divider" style="margin:4px 0"></div>
          <div class="row" style="justify-content:space-between"><span class="muted">合計</span><strong id="q-total"></strong></div>
        </div>
        <div class="card stack">
          ${published
            ? html`<button type="submit" class="btn btn-primary btn-block" data-action="save" data-busy="儲存中…">儲存變更</button>`
            : html`<button type="submit" class="btn btn-secondary btn-block" data-action="save" data-busy="儲存中…">儲存草稿</button>
              <button type="submit" class="btn btn-primary btn-block" data-action="publish" data-busy="發布中…">${icon("send")}儲存並發布</button>`}
          <a class="btn btn-ghost btn-block" href="${taskId ? `/teacher/tasks/${taskId}` : "/teacher"}">取消</a>
        </div>
      </div>
    </form>`);

  const refreshCounts = () => {
    $("#m-count").textContent = `已選 ${$$("input[name=material]:checked").length} 份`;
    $("#s-count").textContent = `已選 ${$$("input[name=student]:checked").length} 人`;
    const total = ["shallow", "medium", "deep"].reduce((n, k) => n + (Number($(`#${k}`).value) || 0), 0);
    $("#q-total").textContent = `${total} 題`;
  };
  refreshCounts();
  $("#form").addEventListener("input", refreshCounts);
  $("#all")?.addEventListener("click", () => { $$("input[name=student]").forEach((c) => { c.checked = true; }); refreshCounts(); });
  $("#none")?.addEventListener("click", () => {   // 已開始的學生（disabled）保留勾選
    $$("input[name=student]:not(:disabled)").forEach((c) => { c.checked = false; }); refreshCounts();
  });

  $("#form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const action = e.submitter?.dataset.action || "save";
    const title = $("#title").value.trim();
    if (!title) { toast("請輸入任務名稱", "error"); $("#title").focus(); return; }
    if (!$("#start").value || !$("#end").value) { toast("請設定開始與截止時間", "error"); return; }
    const body = {
      title, description: $("#description").value,
      start_at: fromLocalInput($("#start").value), end_at: fromLocalInput($("#end").value),
      shallow_count: Number($("#shallow").value) || 0, medium_count: Number($("#medium").value) || 0,
      deep_count: Number($("#deep").value) || 0,
      material_ids: $$("input[name=material]:checked").map((c) => Number(c.value)),
      student_ids: $$("input[name=student]:checked").map((c) => Number(c.value)),
    };
    if (action === "publish") {
      const ok = await confirmDialog({ title: "發布任務？", ok: "發布",
        body: `發布後 ${body.student_ids.length} 位學生會看到這個任務。學生開始後，學習教材與題數就不能再改。` });
      if (!ok) return;
    }
    if (published) {
      const removed = task.students.filter((s) => !body.student_ids.includes(s.user_id));
      if (removed.length) {
        const ok = await confirmDialog({ title: "取消指派？", ok: "取消指派", danger: true,
          body: `${removed.map((s) => s.name).join("、")} 將看不到這個任務。` });
        if (!ok) return;
      }
    }
    await busy(e.submitter, async () => {
      try {
        const saved = taskId ? await put(`/api/v1/teacher/tasks/${taskId}`, body) : await post("/api/v1/teacher/tasks", body);
        if (!taskId) {                       // 新建後改成編輯模式，避免再按一次又建立一個
          taskId = String(saved.task_id);
          history.replaceState(null, "", `/teacher/tasks/${taskId}/edit`);
        }
        // 「新帳號自動加入」（2026-12-06 起建立任務時就能勾）：有改才送，設定存在伺服器、不進資料庫。
        // 設定失敗不擋發布：先記下來，發布完再一起告訴老師（任務到底有沒有發布要說清楚）
        const auto = $("#auto-assign");
        let autoErr = null;
        if (auto && !auto.disabled && auto.checked !== Boolean(task.auto_assign)) {
          try {
            await put(`/api/v1/teacher/tasks/${saved.task_id}/auto-assign`, { enabled: auto.checked });
            task.auto_assign = auto.checked;
          } catch (err) { autoErr = err; }
        }
        const autoNote = autoErr ? `；「新帳號自動加入」也沒有設定成功（${autoErr.message}）` : "";
        if (action === "publish") {
          try { await post(`/api/v1/teacher/tasks/${saved.task_id}/publish`); }
          catch (err) {
            throw new Error(`已儲存為草稿，但無法發布：${err.message.replace(/^任務設定不完整：/, "")}${autoNote}`);
          }
        }
        if (autoErr) {                       // 任務已存好（要發布的也發布了），只有自動加入沒設定成功
          await confirmDialog({ title: "「新帳號自動加入」沒有設定成功", ok: "到任務頁", cancel: "關閉",
            body: `任務已${action === "publish" ? "儲存並發布" : published ? "儲存" : "儲存為草稿"}，但「新帳號自動加入」沒有設定成功：${autoErr.message}。請到任務頁右上角再勾一次。` });
        }
        location.href = `/teacher/tasks/${saved.task_id}`;
      } catch (err) { toastError(err); }
    });
  });
}

main().catch(toastError);
