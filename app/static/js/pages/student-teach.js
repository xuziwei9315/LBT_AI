import { del, get, post, postForm } from "../api.js";
import { askerSeat } from "../classroom.js";
import { audioFilename, mountRecorder } from "../recorder.js";
import { $, busy, confirmDialog, html, icon, pageData, render, segmentSource, toast, toastError } from "../ui.js";
import { createVideoCall } from "../videocall.js";

/*
 * 講給 AI 聽（2026-12-02 Meeting 改版）：全螢幕「舞台」
 * - 左半邊：學生自己的視訊（只在自己的畫面，不錄影、不上傳）
 * - 右半邊：像視訊會議的 7 位模擬同學（videocall.js，2026-12-05）：有影片的同學播真人影片（聽講／舉手），
 *   其他顯示鏡頭關閉的頭像；問答時發問的同學舉手、念題目時麥克風亮起
 * - 下方：麥克風、進度、講解完畢／問答進度；對話紀錄從右邊抽屜打開
 * - 只能用語音（取消文字輸入）；問答時聽眾 AI 用瀏覽器內建語音念出題目
 * - 開始前只簡短提示：好的教學要包含 Bloom 六個層次
 */

const { taskId } = pageData();
let sessionId = new URLSearchParams(location.search).get("session");
let pollTimer = null;
let chatOpen = false;

// ---------- 模擬觀眾：像視訊會議的 7 位同學（videocall.js） ----------

const call = createVideoCall();
const audience = document.createElement("div");
audience.className = "stage-audience";
audience.setAttribute("aria-label", "模擬觀眾");
audience.append(call.root);
/** asker：問答時發問的座位（講解時是 null） */
function audienceState(st, asker = null) {
  audience.dataset.state = st;                   // 右下角的小標示（聽你講／思考中）
  call.setState(st, asker);
}

// ---------- 學生視訊：只建一次，每次重畫後放回原位 ----------

const cam = document.createElement("div");
cam.className = "stage-cam";
const camVideo = document.createElement("video");
Object.assign(camVideo, { autoplay: true, muted: true, playsInline: true });
const camOff = document.createElement("div");
camOff.className = "stage-cam-off";
cam.append(camVideo, camOff);
let camStream = null;

function renderCamOff(msg = "") {
  render(camOff, html`<div class="stage-avatar">${icon("users")}</div>
    <p>${msg || "開啟視訊，看著自己講，比較像真的在上課"}</p>
    <button type="button" class="btn btn-secondary btn-sm" id="cam-on">${icon("video")}開啟視訊</button>
    <p class="small faint">視訊只顯示在你的畫面，不會錄影或上傳</p>`);
  camOff.querySelector("#cam-on").addEventListener("click", startCamera);
}
async function startCamera() {
  if (!navigator.mediaDevices?.getUserMedia) { renderCamOff("這個瀏覽器不能開視訊（不影響錄音）"); return; }
  try {
    camStream = await navigator.mediaDevices.getUserMedia({ video: { width: 1280, height: 720 }, audio: false });
    camVideo.srcObject = camStream;
    cam.classList.add("on");
  } catch {
    renderCamOff("沒有開啟視訊（沒有鏡頭或沒有允許），不影響錄音");
  }
}
function stopCamera() {
  camStream?.getTracks().forEach((t) => t.stop());
  camStream = null;
  camVideo.srcObject = null;
  cam.classList.remove("on");
  renderCamOff();
}
window.addEventListener("pagehide", stopCamera);
renderCamOff();

// ---------- 念出題目（瀏覽器內建語音，不花 AI 額度） ----------

const spokenKey = () => `s2l-spoken-${sessionId}`;
function spokenUpTo() {
  try { const v = sessionStorage.getItem(spokenKey()); return v === null ? -1 : Number(v); } catch { return -1; }
}
function markSpoken(n) {
  try { sessionStorage.setItem(spokenKey(), String(n)); } catch { /* 無痕模式等：忽略 */ }
}
function pickVoice() {
  const voices = window.speechSynthesis?.getVoices() || [];
  return voices.find((v) => v.lang === "zh-TW") || voices.find((v) => /zh[-_](TW|Hant)/i.test(v.lang))
    || voices.find((v) => v.lang.startsWith("zh")) || null;
}
function speak(text, onEnd) {
  if (!window.speechSynthesis) { onEnd?.(); return; }
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  const v = pickVoice();
  if (v) u.voice = v;
  u.lang = v?.lang || "zh-TW";
  u.rate = 1;
  u.onend = u.onerror = () => onEnd?.();
  speechSynthesis.speak(u);
}
window.speechSynthesis?.getVoices();             // 有些瀏覽器要先叫一次才會載入語音清單

// ---------- 最後一題的回答：先存在瀏覽器，按右下角「完成所有教學，送出評分」才送（2026-12-06） ----------
// 跟講解一樣：錄完不會馬上送，不滿意可以重錄；確定後按右下角按鈕送出。錄好但還沒送就關掉視窗，
// 同一台電腦、同一個瀏覽器再進來，錄音還在、按鈕可以直接按。送出時辨識失敗（沒聽到聲音等）就丟掉這段、重錄。
// 存在 IndexedDB（只在這台電腦的瀏覽器，不經過伺服器、不動資料庫）；換電腦或清除瀏覽器資料就要重新回答最後一題

const IDB = { name: "s2l-teach", store: "final-answer" };
const finalKey = () => `session-${sessionId}`;
function idb(mode, fn) {
  return new Promise((resolve) => {
    let req;
    try { req = indexedDB.open(IDB.name, 1); } catch { resolve(null); return; }
    req.onupgradeneeded = () => req.result.createObjectStore(IDB.store);
    req.onerror = () => resolve(null);
    req.onsuccess = () => {
      const db = req.result;
      try {
        const r = fn(db.transaction(IDB.store, mode).objectStore(IDB.store));
        r.onsuccess = () => { resolve(r.result ?? null); db.close(); };
        r.onerror = () => { resolve(null); db.close(); };
      } catch { resolve(null); db.close(); }
    };
  });
}
const saveFinal = (v) => idb("readwrite", (st) => st.put(v, finalKey()));
const loadFinal = () => idb("readonly", (st) => st.get(finalKey()));
const clearFinal = () => idb("readwrite", (st) => st.delete(finalKey()));

// 送出最後一題時，錄音本身的問題（沒聽到聲音、空檔、太大、格式不對）：丟掉這段錄音，讓學生重錄
const RECORDING_PROBLEMS = ["NO_SPEECH", "EMPTY", "TOO_LARGE", "BAD_AUDIO"];
// 回答其實已經存好（上次送出成功但畫面沒收到回應、聽眾 AI 沒回應）或任務已結束：重新讀取畫面
const RELOAD_CODES = ["ALREADY_ANSWERED", "NO_QUESTION", "LISTENER_FAILED", "TASK_ENDED", "WRONG_PHASE"];

// ---------- 畫面 ----------

const BLOOM_HINT = html`好的教學要包含 Bloom 認知的六個層次：<b>記憶、理解、應用、分析、評鑑、創造</b>。
  除了說出重點，也要解釋原因、舉例應用、比較異同、判斷對錯並說明理由，最後提出你自己的想法或例子。`;

const introKey = () => `s2l-intro-${sessionId}`;
const introSeen = () => { try { return sessionStorage.getItem(introKey()) === "1"; } catch { return false; } };

function chatLog(s) {
  const q = s.pending_question;
  return html`
    <div class="chat-note">每講完一段、每回答一題都會出現在這裡。</div>
    ${s.segments.map((g) => html`<div class="bubble me"><div class="who">我・第 ${g.seq} 段</div><span class="pre">${g.text}</span>${segmentSource(g)}</div>`)}
    ${s.phase === "qa" ? html`<div class="chat-note">講解完畢，開始問答（共 ${s.question_total} 題）</div>
      ${s.qa.map((x) => html`
        <div class="bubble ai"><div class="who">聽眾・${x.difficulty_label}</div><span class="pre">${x.question}</span></div>
        <div class="bubble me"><div class="who">我</div><span class="pre">${x.answer}</span></div>`)}
      ${q ? html`<div class="bubble ai pending"><div class="who">聽眾・${q.difficulty_label}</div><span class="pre">${q.question}</span></div>` : ""}` : ""}`;
}

/** 觀眾畫面下方的字幕：講解時顯示剛講的那段，問答時顯示目前的題目 */
function caption(s) {
  if (s.phase === "qa" && s.pending_question) {
    const q = s.pending_question;
    return html`<div class="stage-caption question">
      <div class="who">聽眾發問・第 ${(s.answered || 0) + 1}／${s.question_total} 題・${q.difficulty_label}
        <button type="button" class="stage-icon-btn" id="replay" title="再念一次">${icon("volume")}</button></div>
      <p>${q.question}</p></div>`;
  }
  const last = s.segments[s.segments.length - 1];
  return last
    ? html`<div class="stage-caption"><div class="who">你剛剛講的（第 ${last.seq} 段）</div><p class="clamp">${last.text}</p></div>`
    : html`<div class="stage-caption muted-caption"><p>觀眾已經就座，按下麥克風開始講解</p></div>`;
}

function stageView(s) {
  const qa = s.phase === "qa";
  if (qa && !s.pending_question) return retryView(s);
  const answered = s.answered || 0;
  const showIntro = !qa && !s.segments.length && !introSeen();

  render("#app", html`<div class="tstage" role="region" aria-label="講給 AI 聽">
    <header class="stage-top">
      <a class="stage-icon-btn" href="/student/tasks/${taskId}" title="回到任務">${icon("left")}</a>
      <div class="stage-title"><strong>${s.task_title}</strong>
        <span>${qa ? `問答・已回答 ${answered}／${s.question_total} 題` : `講解・已講 ${s.segments.length} 段`}</span></div>
      <div class="stage-steps">${["講解", "問答", "評分"].map((t, i) => html`
        <span class="${i === (qa ? 1 : 0) ? "current" : i < (qa ? 1 : 0) ? "done" : ""}">${t}</span>`)}</div>
      <button type="button" class="stage-icon-btn" id="tips" title="提示">${icon("info")}</button>
      <button type="button" class="stage-icon-btn" id="chat-toggle" title="對話紀錄">${icon("text")}</button>
      <button type="button" class="stage-icon-btn" id="fullscreen" title="全螢幕">${icon(document.fullscreenElement ? "shrink" : "expand")}</button>
    </header>

    <div class="stage-body">
      <section class="stage-panel"><div id="cam-slot" class="stage-slot"></div><span class="stage-tag">你</span></section>
      <section class="stage-panel audience-panel"><div id="audience-slot" class="stage-slot"></div>
        <span class="stage-tag">${qa ? "聽眾發問中" : "聽眾"}</span>
        <span class="stage-live" aria-hidden="true"></span>
        ${caption(s)}</section>
      <aside class="stage-chat ${chatOpen ? "open" : ""}" aria-label="對話紀錄">
        <div class="stage-chat-head"><strong>對話紀錄</strong>
          <button type="button" class="stage-icon-btn" id="chat-close" title="關閉">${icon("close")}</button></div>
        <div class="chat" id="chat">${chatLog(s)}</div>
      </aside>
    </div>

    <footer class="stage-dock">
      <div class="dock-side">
        ${!qa && s.segments.length ? html`<button type="button" class="btn btn-ghost btn-sm stage-ghost" id="undo">${icon("trash")}刪除最後一段</button>` : ""}
      </div>
      <div id="rec" class="dock-rec"></div>
      <div class="dock-side right">
        ${!qa ? html`<button class="btn btn-primary" id="to-qa" ${s.segments.length ? "" : "disabled"} data-busy="準備中…">${icon("check")}講解完畢，開始問答</button>`
          : answered + 1 >= s.question_total
          ? html`<button class="btn btn-primary" id="finish" disabled data-busy="送出評分中…" title="回答最後一題後才能按">${icon("check")}完成所有教學，送出評分</button>`
          : html`<div class="dock-progress">${Array.from({ length: s.question_total }, (_, i) => html`<span class="${i < answered ? "done" : i === answered ? "now" : ""}"></span>`)}</div>`}
      </div>
    </footer>

    ${showIntro ? html`<div class="stage-intro" role="dialog" aria-modal="true" aria-labelledby="intro-title">
      <div class="stage-intro-card">
        <h2 id="intro-title">開始前</h2>
        <p>你要把學到的內容講給聽眾 AI 聽。聽眾一開始什麼都不知道，只會根據你講的內容提問。</p>
        <div class="notice info">${icon("info")}<div>${BLOOM_HINT}</div></div>
        ${s.task_description ? html`<div class="teach-tips-teacher"><strong>老師的提醒</strong><p class="pre">${s.task_description}</p></div>` : ""}
        <p class="small muted">全程用麥克風講，建議戴耳機麥克風、在安靜的地方。可以分好幾段講，講完按「講解完畢」開始問答。每個任務只能做一次。</p>
        <div id="mic-test"></div>
        <div class="form-actions"><button class="btn btn-primary btn-lg" id="intro-go">${icon("mic")}進入教室</button></div>
      </div></div>` : ""}
  </div>`);

  $("#cam-slot").append(cam);
  if (camStream) camVideo.play().catch(() => {});
  $("#audience-slot").append(audience);
  audience.querySelectorAll("video").forEach((v) => v.play?.().catch(() => {}));   // 搬動後影片要重新播放
  const chat = $("#chat");
  chat.scrollTop = chat.scrollHeight;
  bindStage(s);
  if (showIntro) bindIntro();
  else if (qa) bindQa(s);
  else bindTeaching(s);
}

function bindStage(s) {
  $("#chat-toggle").addEventListener("click", () => { chatOpen = !chatOpen; $(".stage-chat").classList.toggle("open", chatOpen); });
  $("#chat-close").addEventListener("click", () => { chatOpen = false; $(".stage-chat").classList.remove("open"); });
  $("#fullscreen").addEventListener("click", async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    } catch { toast("這個瀏覽器不能切換全螢幕", "error"); }
  });
  $("#tips").addEventListener("click", () => confirmDialog({
    title: "怎麼教比較好？", ok: "知道了", cancel: "關閉",
    body: html`${BLOOM_HINT}${s.task_description ? html`<br><br><strong>老師的提醒：</strong>${s.task_description}` : ""}`,
  }));
}

document.addEventListener("fullscreenchange", () => {
  const b = $("#fullscreen");
  if (b) b.innerHTML = icon(document.fullscreenElement ? "shrink" : "expand").toString();
});

function bindIntro() {
  audienceState("idle");
  mountRecorder($("#mic-test"), { idleText: "先測試麥克風，確認有收到聲音", testable: true, onRecorded: async () => {} });
  $("#mic-test .rec-btn")?.remove();            // 這裡只測試，不錄音
  $("#mic-test .rec-time")?.remove();
  $("#intro-go").addEventListener("click", async () => {
    try { sessionStorage.setItem(introKey(), "1"); } catch { /* 忽略 */ }
    try { if (!document.fullscreenElement) await document.documentElement.requestFullscreen(); } catch { /* 不支援就維持視窗大小 */ }
    if (!camStream) startCamera();
    show(await get(`/api/v1/student/sessions/${sessionId}`));
  });
}

function bindTeaching(s) {
  call.speaking(false);
  audienceState("idle");
  mountRecorder($("#rec"), {
    idleText: s.segments.length ? "繼續講下一段，或按右邊「講解完畢」" : "按下麥克風開始講解",
    onState: audienceState,
    onRecorded: async (blob, seconds) => {
      const form = new FormData();
      form.append("audio", blob, audioFilename(blob));
      form.append("duration_sec", seconds.toFixed(1));
      show(await postForm(`/api/v1/student/sessions/${sessionId}/segments`, form));
      toast("已加入這一段", "success");
    },
  });
  $("#undo")?.addEventListener("click", async () => {
    const ok = await confirmDialog({ title: "刪除最後一段？", body: "刪除後可以重新講這一段。", ok: "刪除", danger: true });
    if (!ok) return;
    try { show(await del(`/api/v1/student/sessions/${sessionId}/segments/last`)); } catch (e) { toastError(e); }
  });
  $("#to-qa").addEventListener("click", async (e) => {
    const ok = await confirmDialog({ title: "講解完畢？", body: "開始問答後就不能再補充講解內容，聽眾會開始發問。", ok: "開始問答" });
    if (!ok) return;
    await busy(e.currentTarget, async () => {
      try { show(await post(`/api/v1/student/sessions/${sessionId}/qa/start`)); } catch (err) { toastError(err); }
    });
  });
}

function bindQa(s) {
  const answered = s.answered || 0;
  const q = s.pending_question;
  const asker = askerSeat(answered);             // 這題由哪位同學發問（第 1 題是 4 號同學）
  const isLast = answered + 1 >= s.question_total;
  audienceState("asking", asker);
  const host = $("#rec");
  const finish = $("#finish");
  const READY_TEXT = "已錄好最後一題。不滿意可以按麥克風重錄；確定後按右下角「完成所有教學，送出評分」";
  let finalBlob = null;                          // 最後一題錄好、還沒送出的錄音
  const setRecText = (t) => { const el = host.querySelector(".rec-state"); if (el) el.textContent = t; };

  const rec = mountRecorder(host, {
    idleText: "聽完題目後，按下麥克風回答",
    onState: (st) => {
      if (!document.contains(host)) return;      // 送出後畫面已換成下一題，舊的錄音元件不再改狀態
      if (st === "recording") speechSynthesis?.cancel();
      if (finish) finish.disabled = st !== "idle" || !finalBlob;   // 錄音中不能送出
      audienceState(st === "idle" ? "asking" : st, asker);
    },
    onRecorded: async (blob) => {
      // 最後一題：錄完先存在瀏覽器，不馬上送；按右下角「完成所有教學，送出評分」才送（2026-12-06）
      if (isLast) {
        finalBlob = blob;
        await saveFinal({ answered, blob });
        return READY_TEXT;
      }
      const form = new FormData();
      form.append("audio", blob, audioFilename(blob));
      try {
        const r = await postForm(`/api/v1/student/sessions/${sessionId}/qa/answer`, form);
        show(r);
        if (r.phase === "qa" && r.pending_question) toast("已送出回答", "success");
      } catch (err) { await refreshIfListenerFailed(err); throw err; }
    },
  });
  const read = () => {
    host.classList.add("speaking");
    call.speaking(true);
    speak(q.question, () => { host.classList.remove("speaking"); call.speaking(false); });
  };
  $("#replay")?.addEventListener("click", read);
  const autoRead = () => {
    if (spokenUpTo() < answered) {               // 每題只自動念一次（重新整理不會再念）
      markSpoken(answered);
      read();
    }
  };
  if (!isLast) { autoRead(); return; }

  finish.addEventListener("click", async () => {
    if (!finalBlob) return;
    const ok = await confirmDialog({ title: "完成所有教學？", ok: "送出評分",
      body: "下一步將送出評分：評分 AI 會開始評量你的講解與回答，送出後就不能再修改。" });
    if (!ok) return;
    await busy(finish, async () => {
      rec.setDisabled(true);
      const form = new FormData();
      form.append("audio", finalBlob, audioFilename(finalBlob));
      try {
        const r = await postForm(`/api/v1/student/sessions/${sessionId}/qa/answer`, form);
        await clearFinal();
        show(r);
      } catch (err) {
        if (RECORDING_PROBLEMS.includes(err?.code)) {          // 錄音本身有問題：丟掉，重錄最後一題
          finalBlob = null;
          await clearFinal();
          setRecText(`${err.message}`);
          toastError(err);
        } else if (RELOAD_CODES.includes(err?.code)) {          // 已經送過、聽眾 AI 沒回應、任務已結束：重新讀取畫面
          await clearFinal();
          try { show(await get(`/api/v1/student/sessions/${sessionId}`)); } catch (e) { toastError(e); }
        } else {                                                // 網路或語音辨識服務暫時失敗：錄音保留，可以再按一次
          toastError(err);
          setRecText(`${err?.message || "送出失敗"}。錄音還在，可以再按右下角送出，或按麥克風重錄`);
        }
      } finally {
        if (document.contains(host)) rec.setDisabled(false);
      }
    });
    if (document.contains(finish)) finish.disabled = !finalBlob;   // busy 結束會把按鈕打開，沒有錄音時要關回去
  });

  // 最後一題：上次已經錄好但還沒送出（例如直接關掉視窗）→ 錄音還在，按鈕可以直接按，不再念題目
  loadFinal().then((saved) => {
    if (!document.contains(host)) return;
    if (saved?.blob && saved.answered === answered) {
      markSpoken(answered);
      finalBlob = saved.blob;
      finish.disabled = false;
      setRecText(READY_TEXT);
    } else autoRead();
  });
}

// 回答已存，但聽眾 AI 沒出下一題：重新整理畫面，顯示「重新出題」
async function refreshIfListenerFailed(err) {
  if (err?.code === "LISTENER_FAILED") show(await get(`/api/v1/student/sessions/${sessionId}`));
}

// ---------- 其他狀態（一般頁面） ----------

function pageHead(s, step) {
  const steps = ["講解", "問答", "評分"];
  const idx = { teaching: 0, qa: 1, evaluating: 2, done: 3 }[step];
  return html`
    <div class="breadcrumb"><a href="/student">我的任務</a><span>/</span><a href="/student/tasks/${taskId}">${s.task_title}</a>
      <span>/</span><span>講給 AI 聽</span></div>
    <div class="page-head"><div><h1>講給 AI 聽</h1></div>
      <a class="btn btn-secondary" href="/student/tasks/${taskId}">${icon("left")}回到任務</a></div>
    <div class="stepper" style="grid-template-columns:repeat(3,1fr)">${steps.map((label, i) => html`
      <div class="step ${i < idx ? "done" : i === idx ? "current" : ""}"><span class="num">${i < idx ? icon("check") : i + 1}</span>${label}</div>`)}</div>`;
}

const centerCard = (inner) => html`<div class="card" style="max-width:560px;margin:0 auto;text-align:center;padding:40px 24px">${inner}</div>`;
const roundIcon = (name, tone) => html`<div class="file-icon" style="margin:0 auto 16px;background:var(--${tone}-soft);color:var(--${tone});width:56px;height:56px;border-radius:50%">${icon(name)}</div>`;

async function leaveStage() {
  stopCamera();
  speechSynthesis?.cancel();
  if (document.fullscreenElement) { try { await document.exitFullscreen(); } catch { /* 忽略 */ } }
}

function retryView(s) {
  leaveStage();
  render("#app", html`${pageHead(s, "qa")}${centerCard(html`${roundIcon("alert", "warning")}
    <h2 style="margin-bottom:8px">聽眾 AI 還沒出下一題</h2>
    <p class="muted">你的回答已經保存（已回答 ${s.answered} 題）。可能是聽眾 AI 暫時沒有回應，請按下方按鈕再試一次。</p>
    <button class="btn btn-primary" style="margin-top:20px" id="retry" data-busy="請聽眾 AI 出題中…">${icon("arrow")}重新請聽眾 AI 出題</button>`)}`);
  $("#retry").addEventListener("click", async (e) => {
    await busy(e.currentTarget, async () => {
      try { show(await post(`/api/v1/student/sessions/${sessionId}/qa/next`)); } catch (err) { toastError(err); }
    });
  });
}

function waitingView(s) {
  leaveStage();
  const late = s.evaluation_overdue;
  render("#app", html`${pageHead(s, "evaluating")}${centerCard(late
    ? html`${roundIcon("alert", "warning")}<h2 style="margin-bottom:8px">評分時間比預期久</h2>
      <p class="muted">你的教學內容已經保存，不會遺失。請通知老師，老師可以重新送出評分。</p>`
    : html`<div class="spinner" style="width:40px;height:40px;border-width:3px;margin-bottom:16px"></div>
      <h2 style="margin-bottom:8px">評分 AI 正在評量你的教學</h2>
      <p class="muted">可以先離開這個頁面，稍後回到任務頁查看結果。</p>`)}
    <p style="text-align:center;margin-top:16px"><a class="btn btn-secondary" href="/student/tasks/${taskId}">回到任務</a></p>`);
  clearTimeout(pollTimer);
  pollTimer = setTimeout(async () => {
    try { show(await get(`/api/v1/student/sessions/${sessionId}`)); } catch (e) { toastError(e); }
  }, late ? 30000 : 2500);
}

function doneView(s) {
  leaveStage();
  render("#app", html`${pageHead(s, "done")}${centerCard(html`${roundIcon("check", "success")}
    <h2 style="margin-bottom:8px">教學完成！</h2>
    <p class="muted">評量結果已經出來了。老師評分後，也會顯示在結果頁。</p>
    <div class="row" style="justify-content:center;margin-top:20px">
      <a class="btn btn-secondary" href="/student/tasks/${taskId}">回到任務</a>
      <a class="btn btn-primary" href="/student/tasks/${taskId}/results?session=${s.session_id}">${icon("chart")}查看評量結果</a></div>`)}`);
}

function show(s) {
  if (!s.task_open && (s.phase === "teaching" || s.phase === "qa")) {
    leaveStage();
    render("#app", html`${pageHead(s, s.phase)}<div class="notice warning">${icon("lock")}<div><strong>任務已結束</strong>這次教學沒有完成，已經不能再繼續。</div></div>`);
    return;
  }
  ({ teaching: stageView, qa: stageView, evaluating: waitingView, done: doneView })[s.phase](s);
}

async function main() {
  const s = sessionId
    ? await get(`/api/v1/student/sessions/${sessionId}`)
    : await post(`/api/v1/student/tasks/${taskId}/sessions`);
  sessionId = s.session_id;
  history.replaceState(null, "", `?session=${sessionId}`);
  show(s);
}

window.addEventListener("beforeunload", (e) => {
  if (document.querySelector(".rec-btn.recording")) { e.preventDefault(); e.returnValue = ""; }
});

main().catch(async (e) => {
  // 因1209改回不限次數，故將此程式保留但不使用（達到次數時直接跳到評量結果）
  // if (e?.code === "ALREADY_TAUGHT") { location.href = `/student/tasks/${taskId}/results`; return; }
  toastError(e);
});
