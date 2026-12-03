import { del, get, patch, post, put, upload } from "../api.js";
import {
  $, busy, confirmDialog, emptyState, fileIcon, fmtDateTime, fmtDuration, html, icon, promptDialog, render, toast,
  toastError,
} from "../ui.js";
import { YouTubeVideo } from "../youtube.js";

// 2026-11-22 決議：學習教材只有 YouTube 連結與 PDF
const ACCEPT = ".pdf";

/** "12:34"、"1:02:03"、"95" → 秒數；看不懂回傳 null */
function parseDuration(text) {
  const t = String(text || "").trim();
  if (!/^\d+(:\d{1,2}){0,2}$/.test(t)) return null;
  const sec = t.split(":").reduce((acc, x) => acc * 60 + Number(x), 0);
  return sec > 0 ? sec : null;
}

function shell() {
  render("#app", html`
    <div class="page-head">
      <div><h1>學習教材</h1><p class="sub">提供給學生看的 YouTube 影片與 PDF。建立任務時從這裡選擇。</p></div>
    </div>
    <div class="stack">
      <div class="grid grid-2">
        <div class="card" id="yt-card">
          <div class="card-head"><h2 id="yt-heading">新增 YouTube 影片</h2></div>
          <form id="yt-form" class="stack" style="gap:10px" novalidate>
            <div class="field">
              <label for="yt-url">影片網址</label>
              <div class="row" style="gap:8px;flex-wrap:nowrap">
                <input class="input" id="yt-url" placeholder="https://www.youtube.com/watch?v=…" autocomplete="off" style="flex:1;min-width:0">
                <button class="btn btn-secondary" id="yt-check" type="submit">檢查</button>
              </div>
              <div class="help">影片要設為「公開」並允許嵌入（評分 AI 要讀影片內容）。學生在系統內觀看，播放滿 80% 才算完成。</div>
            </div>
          </form>
          <div id="yt-result" style="margin-top:12px"></div>
        </div>
        <div class="card">
          <div class="card-head"><h2>上傳 PDF</h2></div>
          <label class="dropzone" id="drop">
            <input type="file" id="file" accept="${ACCEPT}" multiple hidden>
            <div>${icon("upload")}</div>
            <div><strong>選擇檔案</strong> 或拖曳到這裡</div>
            <div class="faint">只接受 PDF（50 MB 以內）。PPT、Word 請先「另存成 PDF」再上傳。</div>
          </label>
          <div id="uploads" class="list" style="margin-top:12px"></div>
        </div>
      </div>
      <div class="card flush" id="list">${""}</div>
    </div>`);
}

function statusBadge(m) {
  if (!m.is_video) return html`<span class="badge success">可預覽</span>`;
  if (!m.youtube_id) return html`<span class="badge danger">連結無效</span>`;
  if (m.problem) return html`<span class="badge danger" title="${m.problem.reason}（${fmtDateTime(m.problem.reported_at)}）">學生回報無法播放</span>`;
  return html`<span class="badge plain">YouTube</span>`;
}

/** 評分 AI 讀影片的狀態（2026-11-26：加入影片時先讀，發布任務時就不用再看一次）。mock 時 ai_read 是 null，不顯示。 */
function aiReadBadge(m) {
  const a = m.ai_read;
  if (!a) return "";
  const progress = a.total > 1 ? `（${a.done}/${a.total} 段）` : "";
  const retry = (label) => html`<button class="btn btn-ghost btn-sm" data-ai-read="${m.material_id}" style="padding:0 6px">${label}</button>`;
  const box = (inner) => html`<div class="row small" style="gap:4px;margin-top:6px;flex-wrap:nowrap">${inner}</div>`;
  switch (a.status) {
    case "ready": return box(html`<span class="faint" title="發布任務時用這份重點產生評分依據">${icon("check")}AI 已讀完</span>`);
    case "reading": return box(html`<span class="spinner" style="width:12px;height:12px"></span><span class="faint">AI 讀取中${progress}</span>`);
    case "retrying": return box(html`<span style="color:var(--warning)" title="${a.error?.message || ""}">AI 讀取暫時失敗，稍後自動再試${progress}</span>`);
    case "failed": return box(html`<span style="color:var(--danger)" title="${a.error?.message || ""}">AI 讀取失敗${progress}</span>${retry("重試")}`);
    default: return box(html`<span class="faint">AI 還沒讀</span>${retry("讓 AI 讀")}`);
  }
}

let materialsCache = [];
let pollTimer = null;

async function loadList() {
  const items = await get("/api/v1/teacher/materials");
  materialsCache = items;
  clearTimeout(pollTimer);
  if (items.some((m) => ["reading", "retrying"].includes(m.ai_read?.status))) {
    pollTimer = setTimeout(() => loadList().catch(() => {}), 5000);     // 讀取中：自動更新進度
  }
  const problems = items.filter((m) => m.is_video && (m.problem || !m.youtube_id));
  render("#list", items.length ? html`
    ${problems.length ? html`<div class="notice danger" style="margin:14px">${icon("info")}<div>
      <strong>有 ${problems.length} 部影片學生無法播放</strong>
      可能是影片被刪除、改成私人或關閉嵌入。請按「更換連結」換成可播放的影片，學生已看過的進度會保留。</div></div>` : ""}
    <div class="table-wrap"><table class="table">
    <thead><tr><th>教材</th><th>長度</th><th>狀態</th><th>新增時間</th><th>使用中</th><th></th></tr></thead>
    <tbody>${items.map((m) => html`<tr>
      <td><div class="row" style="flex-wrap:nowrap">${fileIcon(m.type)}
        <div style="min-width:0"><strong>${m.title}</strong><div class="faint" style="word-break:break-all">${m.filename}</div></div></div></td>
      <td class="nowrap">${m.is_video ? fmtDuration(m.duration_sec) : "—"}</td>
      <td>${statusBadge(m)}${aiReadBadge(m)}</td>
      <td class="nowrap small">${fmtDateTime(m.uploaded_at)}</td>
      <td>${m.used_in_tasks ? `${m.used_in_tasks} 個任務` : "—"}</td>
      <td class="nowrap" style="text-align:right">
        ${m.is_video
          ? html`${m.youtube_url ? html`<a class="btn btn-ghost btn-sm" target="_blank" rel="noopener" href="${m.youtube_url}">${icon("eye")}開啟</a>` : ""}
             <button class="btn btn-ghost btn-sm" data-replace="${m.material_id}">更換連結</button>`
          : html`<a class="btn btn-ghost btn-sm" target="_blank" rel="noopener" href="/api/v1/materials/${m.material_id}/preview">${icon("eye")}開啟</a>`}
        <button class="btn btn-ghost btn-sm" data-rename="${m.material_id}" data-title="${m.title}" title="修改名稱">${icon("edit")}</button>
        <button class="btn btn-ghost btn-sm" data-del="${m.material_id}" data-title="${m.title}"
                ${m.used_in_tasks ? "disabled" : ""} title="${m.used_in_tasks ? "已用在任務中，不能刪除" : "刪除"}">${icon("trash")}</button>
      </td></tr>`)}
    </tbody></table></div>`
    : emptyState("還沒有教材", "新增第一部 YouTube 影片或上傳 PDF。"));
}

// ---------- YouTube ----------

let preview = null;          // 目前的預覽播放器
let replacing = null;        // 更換連結時：要更換的教材

function resetYoutube() {
  preview?.destroy();
  preview = null;
  replacing = null;
  $("#yt-heading").textContent = "新增 YouTube 影片";
  $("#yt-url").value = "";
  render("#yt-result", "");
}

function showYtError(title, message, extra = "") {
  render("#yt-result", html`<div class="notice danger">${icon("info")}<div><strong>${title}</strong>${message}${extra}</div></div>`);
}

async function inspectYoutube() {
  const url = $("#yt-url").value.trim();
  if (!url) { showYtError("請貼上影片網址", "例如 https://www.youtube.com/watch?v=xxxxxxxxxxx 或 https://youtu.be/xxxxxxxxxxx"); return; }
  preview?.destroy();
  preview = null;
  render("#yt-result", html`<div class="faint">檢查中…</div>`);

  // ① 伺服器：解析網址、檢查能不能嵌入
  let info;
  try {
    info = await post("/api/v1/teacher/materials/youtube/check", { url });
  } catch (e) {
    showYtError(e.code === "BAD_YOUTUBE_URL" ? "看不懂這個連結" : "這部影片無法使用", e.message);
    return;
  }

  // ② 老師的瀏覽器：載入播放器預覽、讀影片長度
  render("#yt-result", html`
    <div class="yt-preview"><div id="yt-preview"></div></div>
    <div id="yt-detail" class="stack" style="gap:10px;margin-top:12px"><div class="faint">載入播放器、讀取影片長度…</div></div>`);
  let duration = null, playerTitle = "", warning = null, fatal = null;
  try {
    preview = await YouTubeVideo.create($("#yt-preview"), info.youtube_id, { controls: true });
    preview.addEventListener("error", (e) => { fatal = e.detail; });
    duration = await preview.readDuration();
    playerTitle = preview.title;
    if (fatal) throw Object.assign(new Error(fatal.message), { videoProblem: fatal.video });
    if (!duration) warning = "讀不到影片長度（可能是直播或還在處理中的影片），請手動輸入。";
  } catch (e) {
    if (e.videoProblem) {
      preview?.destroy();
      preview = null;
      showYtError("這部影片無法在系統內播放", e.message,
        html`<div class="small" style="margin-top:6px">請到 YouTube Studio 把影片設為「公開」並允許嵌入，或換一部影片。</div>`);
      return;
    }
    // 老師這台電腦連不上 YouTube 播放器（網路、擴充功能）：仍可新增，但要手動輸入長度
    $(".yt-preview")?.remove();
    warning = `${e.message}。無法預覽與自動讀取長度，請手動輸入影片長度。`;
  }

  const title = info.title || playerTitle || "";
  render("#yt-detail", html`
    ${warning ? html`<div class="notice warning">${icon("info")}<div>${warning}</div></div>` : ""}
    ${!info.checked ? html`<div class="faint small">伺服器連不上 YouTube，沒有做伺服器端檢查；以播放器的結果為準。</div>` : ""}
    ${replacing ? "" : html`<div class="field"><label for="yt-title">名稱（學生看到的名稱）</label>
      <input class="input" id="yt-title" maxlength="100" value="${title}" placeholder="例如：光合作用介紹"></div>`}
    <div class="field"><label for="yt-duration">影片長度</label>
      ${duration
        ? html`<div><strong>${fmtDuration(duration)}</strong> <span class="faint">（自動讀取）</span></div>`
        : html`<input class="input" id="yt-duration" placeholder="例如 12:34 或 1:02:03" style="max-width:200px">
               <div class="help">在 YouTube 影片右下角可以看到長度。長度用來計算學生的完成度，請輸入正確。</div>`}
    </div>
    <div class="form-actions">
      <button class="btn btn-ghost" id="yt-cancel" type="button">取消</button>
      <button class="btn btn-primary" id="yt-save" type="button">${replacing ? "更換連結" : "加入學習教材"}</button>
    </div>`);

  $("#yt-cancel").addEventListener("click", resetYoutube);
  $("#yt-save").addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    const sec = duration || parseDuration($("#yt-duration")?.value);
    if (!sec) { toast("請輸入影片長度，例如 12:34", "error"); $("#yt-duration")?.focus(); return; }
    try {
      if (replacing) {
        await put(`/api/v1/teacher/materials/${replacing.material_id}/youtube`, { url, duration_sec: sec });
        toast("已更換連結", "success");
      } else {
        await post("/api/v1/teacher/materials/youtube", { url, title: $("#yt-title").value.trim() || null, duration_sec: sec });
        toast("已加入學習教材", "success");
      }
      resetYoutube();
      await loadList();
      setTimeout(() => loadList().catch(() => {}), 1500);   // 評分 AI 在背景開始讀影片後，更新成「讀取中」
    } catch (err) { toastError(err); }
  }));
}

function startReplace(materialId) {
  const m = materialsCache.find((x) => x.material_id === Number(materialId));
  if (!m) return;
  resetYoutube();
  replacing = m;
  $("#yt-heading").textContent = `更換「${m.title}」的影片連結`;
  render("#yt-result", html`<div class="notice info">${icon("info")}<div>貼上新的網址後按「檢查」。
    學生已看過的片段會保留；新影片比較短時，超過新長度的部分不算。</div></div>
    <div class="form-actions" style="margin-top:10px"><button class="btn btn-ghost" id="yt-cancel" type="button">取消更換</button></div>`);
  $("#yt-cancel").addEventListener("click", resetYoutube);
  $("#yt-card").scrollIntoView({ behavior: "smooth", block: "start" });
  $("#yt-url").focus();
}

// ---------- PDF ----------

async function uploadFiles(files) {
  for (const file of files) {
    const row = document.createElement("div");
    row.className = "list-item";
    render(row, html`<div class="grow"><div class="title">${file.name}</div>
      <div class="progress-row"><div class="progress"><span style="width:0"></span></div><span class="faint pct">0%</span></div></div>`);
    $("#uploads").prepend(row);
    const bar = row.querySelector(".progress > span"), pct = row.querySelector(".pct");
    const fail = (message) => {
      pct.textContent = "失敗";
      const msg = document.createElement("div");
      msg.className = "small";
      msg.style.color = "var(--danger)";
      msg.textContent = message;
      row.querySelector(".grow").append(msg);
    };
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      fail(/\.(mp4|mov|avi|mkv|webm)$/i.test(file.name)
        ? "影片請上傳到 YouTube，再用左邊的「新增 YouTube 影片」加入"
        : "只接受 PDF。PPT、Word 請先另存成 PDF 再上傳");
      continue;
    }
    try {
      const form = new FormData();
      form.append("file", file);
      await upload("/api/v1/teacher/materials", form, (p) => {
        bar.style.width = `${Math.round(p * 100)}%`;
        pct.textContent = p < 1 ? `${Math.round(p * 100)}%` : "處理中…";
      });
      pct.textContent = "完成";
      row.querySelector(".progress").classList.add("success");
      setTimeout(() => row.remove(), 2500);
      await loadList();
    } catch (e) {
      fail(e.message);
    }
  }
}

async function main() {
  shell();
  await loadList();

  $("#yt-form").addEventListener("submit", (e) => { e.preventDefault(); busy($("#yt-check"), inspectYoutube); });

  const drop = $("#drop");
  $("#file").addEventListener("change", (e) => { uploadFiles([...e.target.files]); e.target.value = ""; });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); uploadFiles([...e.dataTransfer.files]); });

  $("#list").addEventListener("click", async (e) => {
    const rep = e.target.closest("[data-replace]");
    if (rep) { startReplace(rep.dataset.replace); return; }
    const ai = e.target.closest("[data-ai-read]");
    if (ai) {
      await busy(ai, async () => {
        try { await post(`/api/v1/teacher/materials/${ai.dataset.aiRead}/ai-read`); setTimeout(() => loadList().catch(toastError), 1500); }
        catch (err) { toastError(err); }
      });
      return;
    }
    const ren = e.target.closest("[data-rename]");
    if (ren) {
      const title = await promptDialog({ title: "修改教材名稱", label: "名稱（學生看到的名稱）", value: ren.dataset.title });
      if (!title || title === ren.dataset.title) return;
      try { await patch(`/api/v1/teacher/materials/${ren.dataset.rename}`, { title }); toast("已修改", "success"); await loadList(); }
      catch (err) { toastError(err); }
      return;
    }
    const btn = e.target.closest("[data-del]");
    if (!btn) return;
    const ok = await confirmDialog({ title: "刪除教材？", body: `「${btn.dataset.title}」刪除後無法復原。`, ok: "刪除", danger: true });
    if (!ok) return;
    await busy(btn, async () => {
      try { await del(`/api/v1/teacher/materials/${btn.dataset.del}`); toast("已刪除", "success"); await loadList(); }
      catch (err) { toastError(err); }
    });
  });
}

main().catch(toastError);
