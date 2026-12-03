import { get, post } from "../api.js";
import { $, fmtDuration, html, icon, pageData, render, toast, toastError } from "../ui.js";
import { YouTubeVideo } from "../youtube.js";

const { taskId, materialId } = pageData();
const SPEEDS = [0.75, 1, 1.25, 1.5, 2];      // 最快 2 倍速（與後端 MAX_PLAYBACK_RATE 一致）
const REPORT_MS = 5000;
const JUMP_SEC = 2;

function progressCard(m, gap = null) {
  const p = m.progress;
  if (!m.is_video) {
    return html`<div class="card"><div class="row" style="justify-content:space-between">
      <div><div class="label">完成條件</div><div>在系統內開啟或下載</div></div>
      ${p.completed ? html`<span class="badge success">已完成</span>` : html`<span class="badge plain">未完成</span>`}</div></div>`;
  }
  const pct = Math.round(p.ratio * 100);
  return html`<div class="card">
    <div class="row" style="justify-content:space-between">
      <div><div class="label">完成度</div><div class="total"><span class="v">${pct}%</span><span class="of">／需要 80%</span></div></div>
      ${p.completed ? html`<span class="badge success">已完成</span>` : html`<span class="badge plain">未完成</span>`}
    </div>
    <div class="progress ${p.completed ? "success" : ""}" style="margin-top:12px"><span style="width:${pct}%"></span></div>
    ${!p.completed && gap !== null ? html`<button class="btn btn-secondary btn-sm" id="jump" style="margin-top:12px">${icon("arrow")}跳到還沒看的地方（${fmtDuration(gap)}）</button>` : ""}
    <p class="faint" style="margin-top:10px">可以拖曳進度條、調整播放速度（最快 2 倍）。完成度只計算實際播放過的片段，跳過的部分不算。進度條上的藍色就是已經看過的部分。</p>
  </div>`;
}

/** [[0,10],[9.5,20]] → [[0,20]]（與後端 merge_intervals 相同規則） */
function mergeSegments(list) {
  const out = [];
  for (const [s, e] of [...list].sort((a, b) => a[0] - b[0])) {
    if (out.length && s <= out[out.length - 1][1] + 1) out[out.length - 1][1] = Math.max(out[out.length - 1][1], e);
    else out.push([s, e]);
  }
  return out;
}

/** 影片無法播放時顯示原因與處理方式。影片本身的問題會自動通知老師。 */
function playbackFailed(m, err) {
  const videoProblem = !!err.videoProblem;
  if (videoProblem) {
    post(`/api/v1/student/tasks/${taskId}/materials/${materialId}/problem`, { reason: err.message }).catch(() => {});
  }
  render("#player-area", html`<div class="card">
    <div class="notice danger">${icon("info")}<div><strong>影片無法在系統內播放</strong>${err.message}</div></div>
    <ol class="small" style="margin:14px 0 0 18px;line-height:1.9">
      <li>先按「重新載入」或重新整理頁面。</li>
      ${videoProblem
        ? html`<li>這是影片本身的問題，<strong>系統已通知老師</strong>更換連結。老師換好後重新整理即可，已看過的進度會保留。</li>`
        : html`<li>換一個網路（例如手機熱點），或暫時關閉瀏覽器的廣告阻擋擴充功能。</li>
               <li>還是不行，請告訴老師。</li>`}
    </ol>
    <div class="row" style="margin-top:14px;gap:8px">
      <button class="btn btn-primary" id="reload">${icon("arrow")}重新載入</button>
      ${m.youtube_url ? html`<a class="btn btn-secondary" href="${m.youtube_url}" target="_blank" rel="noopener">到 YouTube 開啟</a>` : ""}
    </div>
    ${m.youtube_url ? html`<p class="faint" style="margin-top:8px">在 YouTube 上觀看不會計入完成度，只能當作預習。</p>` : ""}
  </div>`);
  $("#reload").addEventListener("click", () => location.reload());
}

function playerShell() {
  return html`<div class="player">
    <div class="yt-frame"><div id="yt"></div></div>
    <div class="player-bar">
      <button id="play" aria-label="播放／暫停">${icon("play")}</button>
      <button id="back" aria-label="倒退 10 秒" title="倒退 10 秒">${icon("back10")}</button>
      <div class="player-track" id="track" role="slider" tabindex="0" aria-label="播放進度" aria-valuemin="0">
        <div class="segs"></div><div class="thumb"></div></div>
      <span class="time" id="time">0:00</span>
      <select id="speed" aria-label="播放速度">${SPEEDS.map((s) => html`<option value="${s}" ${s === 1 ? "selected" : ""}>${s}×</option>`)}</select>
      <button id="full" aria-label="全螢幕" title="全螢幕">${icon("expand")}</button>
    </div>
  </div>`;
}

async function mountVideo(m) {
  if (!m.youtube_id) {
    playbackFailed(m, Object.assign(new Error("這份影片教材的連結無效"), { videoProblem: true }));
    return;
  }
  render("#player-area", playerShell());
  let video;
  try {
    video = await YouTubeVideo.create($("#yt"), m.youtube_id, { start: m.progress.last_position_sec || 0 });
  } catch (err) {
    playbackFailed(m, err);
    return;
  }
  window.__player = video;      // 給 tools/qa/run_ui.py 檢查用（改速度、讀目前時間）；完成度由後端判斷，不影響安全
  const playBtn = $("#play"), back = $("#back"), speed = $("#speed"), full = $("#full");
  const track = $("#track"), segsEl = $("#track .segs"), thumb = $("#track .thumb"), time = $("#time");
  let state = m.progress;
  let segStart = null, last = null, pending = [];
  const duration = () => (Number.isFinite(video.duration) ? video.duration : m.duration_sec);

  // 已看過＝伺服器記錄＋還沒送出的＋正在播的這一段
  const watchedSegs = () => {
    const open = segStart !== null && last > segStart ? [[segStart, last]] : [];
    return mergeSegments([...(state.segments || []), ...pending, ...open]);
  };
  // 第一個還沒看過的位置（從頭找第一個空隙）；全部看過回傳 null
  const firstGap = () => {
    const d = duration() || 0;
    let t = 0;
    for (const [s, e] of watchedSegs()) { if (s > t + 1) break; t = Math.max(t, e); }
    return t < d - 1 ? Math.floor(t) : null;
  };
  const renderProgress = () => render("#progress", progressCard(m, firstGap()));

  const paint = () => {
    const d = duration() || 1;
    const segs = watchedSegs();
    segsEl.innerHTML = segs.map(([s, e]) => `<span style="left:${(s / d) * 100}%;width:${((e - s) / d) * 100}%"></span>`).join("");
    thumb.style.left = `${(video.currentTime / d) * 100}%`;
    track.setAttribute("aria-valuemax", String(Math.round(d)));
    track.setAttribute("aria-valuenow", String(Math.round(video.currentTime)));
    track.setAttribute("aria-valuetext", `${fmtDuration(video.currentTime)} / ${fmtDuration(d)}`);
    time.textContent = `${fmtDuration(video.currentTime)} / ${fmtDuration(d)}`;
    playBtn.innerHTML = icon(video.paused ? "play" : "pause").toString();
  };

  renderProgress();

  // 拖曳／點擊進度條跳轉。跳過的部分不會算進完成度（只記錄實際播放的片段）
  const seekTo = (sec) => { video.currentTime = Math.max(0, Math.min(sec, (duration() || 0) - 0.1)); paint(); };
  const seekFromPointer = (e) => {
    const r = track.getBoundingClientRect();
    seekTo(((e.clientX - r.left) / r.width) * (duration() || 0));
  };
  track.addEventListener("pointerdown", (e) => {
    track.setPointerCapture(e.pointerId);
    track.classList.add("dragging");
    seekFromPointer(e);
  });
  track.addEventListener("pointermove", (e) => { if (track.hasPointerCapture(e.pointerId)) seekFromPointer(e); });
  const endDrag = () => track.classList.remove("dragging");
  track.addEventListener("pointerup", endDrag);
  track.addEventListener("pointercancel", endDrag);
  track.addEventListener("keydown", (e) => {
    const step = { ArrowLeft: -5, ArrowRight: 5, ArrowDown: -5, ArrowUp: 5 }[e.key];
    if (step) seekTo(video.currentTime + step);
    else if (e.key === "Home") seekTo(0);
    else if (e.key === "End") seekTo(duration());
    else return;
    e.preventDefault();
  });

  const closeSegment = () => {
    if (segStart !== null && last !== null && last > segStart) pending.push([segStart, last]);
    segStart = null; last = null;
  };

  video.addEventListener("timeupdate", () => {
    if (!video.paused && !video.seeking) {
      const t = video.currentTime;
      if (segStart === null) { segStart = t; last = t; }
      else {
        if (t < last || t - last > JUMP_SEC * video.playbackRate) { closeSegment(); segStart = t; }
        last = t;
      }
    }
    paint();
  });

  // 跳轉時結束目前這一段，跳過去之後重新開始記錄
  video.addEventListener("seeking", closeSegment);
  video.addEventListener("ratechange", () => {
    if (video.playbackRate > 2) video.playbackRate = 2;     // YouTube 本身最快也是 2 倍
    speed.value = String(video.playbackRate);
  });

  async function report() {
    const resume = last;
    const playing = !video.paused && segStart !== null;
    closeSegment();
    if (playing) { segStart = resume; last = resume; }
    if (!pending.length) return;
    const intervals = pending;
    pending = [];
    try {
      const wasDone = state.completed;
      state = await post(`/api/v1/student/tasks/${taskId}/materials/${materialId}/video`, { intervals, position: video.currentTime });
      m.progress = state;
      renderProgress();
      if (!wasDone && state.completed) toast("這部影片已完成！", "success");
    } catch (e) {
      pending.unshift(...intervals);     // 失敗就下次再送
      if (e.code === "TASK_ENDED") { video.pause(); toastError(e); }
    }
  }

  $("#progress").addEventListener("click", (e) => {
    if (!e.target.closest("#jump")) return;
    const g = firstGap();
    if (g !== null) { seekTo(g); video.play(); }
  });
  video.addEventListener("pause", renderProgress);
  playBtn.addEventListener("click", () => {
    if (!video.paused) { video.pause(); return; }
    video.play();
    // 有些瀏覽器（例如 iPhone）不允許從外面的按鈕開始播放：沒反應時請學生直接點影片畫面
    setTimeout(() => {
      if (video.paused && video.state !== 3) toast("如果影片沒有開始播放，請直接點一下影片畫面", "info", 5000);
    }, 2000);
  });
  // 播放到一半才發生的錯誤（例如影片剛被設為私人）：先送出已看的片段再顯示原因
  video.addEventListener("error", async (e) => {
    await report();
    video.destroy();
    playbackFailed(m, Object.assign(new Error(e.detail.message), { code: e.detail.code, videoProblem: !!e.detail.video }));
  });
  back.addEventListener("click", () => { video.currentTime = Math.max(0, video.currentTime - 10); });
  speed.addEventListener("change", () => { video.playbackRate = Number(speed.value); });
  // 全螢幕：同一個按鈕切換進入／離開（10 的 A13）；按 Esc 離開時圖示也跟著換回來
  const isFull = () => document.fullscreenElement === $(".player");
  full.addEventListener("click", () => {
    const req = isFull() ? document.exitFullscreen?.() : $(".player").requestFullscreen?.();
    req?.catch?.(() => {});          // 瀏覽器不允許全螢幕時（例如某些內嵌視窗）就不動作
  });
  document.addEventListener("fullscreenchange", () => {
    const on = isFull();
    full.innerHTML = icon(on ? "shrink" : "expand").toString();
    full.setAttribute("aria-label", on ? "離開全螢幕" : "全螢幕");
    full.title = on ? "離開全螢幕（Esc）" : "全螢幕";
  });
  video.addEventListener("pause", () => { paint(); report(); });
  video.addEventListener("play", paint);
  video.addEventListener("ended", report);
  document.addEventListener("visibilitychange", () => { if (document.hidden) { video.pause(); report(); } });
  window.addEventListener("pagehide", report);
  setInterval(() => { if (!video.paused) report(); }, REPORT_MS);
  paint();
}

async function main() {
  const task = await get(`/api/v1/student/tasks/${taskId}`);
  const m = task.materials.find((x) => String(x.material_id) === materialId);
  if (!m) throw new Error("找不到這份教材");
  if (task.phase !== "open") { location.replace(`/student/tasks/${taskId}`); return; }
  const fileUrl = `/api/v1/materials/${materialId}/file?task_id=${taskId}`;
  // 影片是 YouTube 連結（2026-11-22 決議），文件只有 PDF；舊資料的 PPT／Word 只能下載

  render("#app", html`
    <div class="breadcrumb"><a href="/student">我的任務</a><span>/</span><a href="/student/tasks/${taskId}">${task.title}</a>
      <span>/</span><span>${m.title}</span></div>
    <div class="page-head"><h1>${m.title}</h1>
      <a class="btn btn-secondary" href="/student/tasks/${taskId}">${icon("left")}回到任務</a></div>
    <div class="layout-side">
      <div id="player-area">${m.is_video ? html`<div class="card">載入 YouTube 播放器中…</div>`
      : m.preview_available ? html`
        <iframe class="doc-frame" src="/api/v1/materials/${materialId}/preview?task_id=${taskId}" title="${m.title}"></iframe>
        <div class="row" style="margin-top:12px"><a class="btn btn-secondary" id="dl" href="${fileUrl}&download=1">${icon("download")}下載原始檔</a></div>`
      : html`<div class="card">
        <div class="notice info">${icon("info")}<div><strong>這份教材需要下載後開啟</strong>系統目前無法直接顯示這個格式。下載後就算完成。</div></div>
        <a class="btn btn-primary btn-lg" id="dl" href="${fileUrl}&download=1" style="margin-top:16px">${icon("download")}下載教材</a></div>`}
      </div>
      <div id="progress">${progressCard(m)}</div>
    </div>`);

  if (m.is_video) {
    await mountVideo(m);
  } else {
    // 開啟預覽或下載時，伺服器就會記錄完成；稍等後更新畫面
    const refresh = async () => {
      const t = await get(`/api/v1/student/tasks/${taskId}`);
      const cur = t.materials.find((x) => String(x.material_id) === materialId);
      render("#progress", progressCard(cur));
    };
    $("iframe")?.addEventListener("load", () => refresh().catch(() => {}));
    $("#dl")?.addEventListener("click", () => setTimeout(() => refresh().catch(() => {}), 1500));
  }
}

main().catch(toastError);
