/**
 * 右上角的通知鈴鐺。只用現有 API 的資料在前端計算，不需要後端通知功能。
 * - 頁面開著時每分鐘檢查一次；關掉網頁就不會收到（不是推播）
 * - 「已讀」記在這台電腦的瀏覽器（localStorage），換電腦會再出現一次
 */
import { get } from "./api.js";
import { $, fromNow, html, icon, render } from "./ui.js";

const POLL_MS = 60_000;
const DUE_SOON_MS = 48 * 3600 * 1000;       // 剩不到 2 天提醒

const root = document.getElementById("notif");
const { uid, role } = root?.dataset ?? {};
const KEY = `s2l-notif-read-${uid}`;
let items = [];

function readSet() {
  try { return new Set(JSON.parse(localStorage.getItem(KEY) || "[]")); } catch { return new Set(); }
}

/** 頁面也可以呼叫，例如看過評量結果就把「結果出來了」標為已讀。 */
export function markRead(...ids) {
  const set = readSet();
  ids.forEach((id) => set.add(id));
  try { localStorage.setItem(KEY, JSON.stringify([...set].slice(-500))); } catch { /* 無法儲存就每次都顯示 */ }
  paint();
}

// ---------- 從現有 API 算出通知 ----------

async function studentItems() {
  const out = [];
  for (const t of await get("/api/v1/student/tasks")) {
    const url = `/student/tasks/${t.task_id}`;
    if (t.has_result) {
      out.push({ id: `result-${t.task_id}`, kind: "success", title: "評量結果出來了", body: t.title, url: `${url}/results` });
    }
    if (t.phase === "open" && !t.has_result && new Date(t.end_at) - Date.now() < DUE_SOON_MS) {
      out.push({ id: `due-${t.task_id}`, kind: "danger", title: `任務快截止了（${fromNow(t.end_at)}）`, body: t.title, url });
    }
    if (t.phase !== "ended" && !t.materials_done && !t.handout_versions && !t.session_count) {
      out.push({ id: `new-${t.task_id}`, kind: "info", title: t.phase === "upcoming" ? "新任務（還沒開始）" : "新任務", body: t.title, url });
    }
  }
  return out;
}

async function teacherItems() {
  const tasks = (await get("/api/v1/teacher/tasks")).filter((t) => t.status !== "草稿");
  const rows = await Promise.all(tasks.map((t) => get(`/api/v1/teacher/tasks/${t.task_id}/students`)
    .then((o) => [t, o.students]).catch(() => null)));
  const out = [];
  for (const row of rows.filter(Boolean)) {
    const [t, students] = row;
    const pending = students.reduce((n, s) => n + s.pending_reviews, 0);
    const evaluated = students.reduce((n, s) => n + s.evaluated_count, 0);
    if (pending) {
      // id 用「已評量的總數」：有新的教學評完才會再跳出未讀，老師評掉一份不會重新提醒
      out.push({ id: `review-${t.task_id}-${evaluated}`, kind: "warning", title: `${pending} 份教學等你評分`, body: t.title,
        url: `/teacher/tasks/${t.task_id}` });
    }
    for (const s of students.filter((x) => x.latest_overdue)) {
      out.push({ id: `overdue-${t.task_id}-${s.user_id}-${s.session_count}`, kind: "danger", title: "評分 AI 太久沒有結果",
        body: `${t.title}・${s.name}（可重新送出評分）`, url: `/teacher/tasks/${t.task_id}/students/${s.user_id}` });
    }
  }
  return out;
}

// ---------- 畫面 ----------

function paint() {
  if (!root) return;
  const read = readSet();
  const unread = items.filter((i) => !read.has(i.id)).length;
  $(".notif-count", root).textContent = unread > 9 ? "9+" : String(unread);
  $(".notif-count", root).hidden = !unread;
  $(".notif-btn", root).setAttribute("aria-label", unread ? `通知（${unread} 則未讀）` : "通知");
  render($(".notif-list", root), items.length
    ? html`${items.map((i) => html`<a class="notif-item ${read.has(i.id) ? "" : "unread"}" href="${i.url}" data-id="${i.id}">
        <span class="notif-dot ${i.kind}"></span><span class="grow"><strong>${i.title}</strong><span class="faint">${i.body}</span></span></a>`)}`
    : html`<p class="faint notif-empty">目前沒有通知</p>`);
  $(".notif-all", root).disabled = !unread;
}

async function refresh() {
  try {
    items = await (role === "teacher" ? teacherItems() : studentItems());
    paint();
  } catch { /* 通知失敗不影響頁面，下次再試 */ }
}

function mount() {
  render(root, html`
    <button type="button" class="notif-btn" aria-haspopup="true" aria-expanded="false" aria-label="通知">${icon("bell")}
      <span class="notif-count" hidden>0</span></button>
    <div class="notif-panel" hidden>
      <div class="notif-head"><strong>通知</strong><button type="button" class="btn btn-ghost btn-sm notif-all">${icon("check")}全部已讀</button></div>
      <div class="notif-list"></div>
      <p class="notif-foot faint">頁面開著時每分鐘更新</p>
    </div>`);
  const btn = $(".notif-btn", root), panel = $(".notif-panel", root);
  const setOpen = (open) => { panel.hidden = !open; btn.setAttribute("aria-expanded", String(open)); };
  btn.addEventListener("click", () => setOpen(panel.hidden));
  document.addEventListener("click", (e) => { if (!root.contains(e.target)) setOpen(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") setOpen(false); });
  $(".notif-all", root).addEventListener("click", () => markRead(...items.map((i) => i.id)));
  $(".notif-list", root).addEventListener("click", (e) => {
    const a = e.target.closest("[data-id]");
    if (a) markRead(a.dataset.id);
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  setInterval(() => { if (!document.hidden) refresh(); }, POLL_MS);
  refresh();
}

if (root && uid) mount();
