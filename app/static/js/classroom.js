/**
 * 「講給 AI 聽」的課堂場景：從講台看出去的教室＋自己的視訊畫面。
 * - 前排 7 位是會發問的模擬學生（問答時輪流舉手，點他才出現題目）；後排是背景學生，只做氣氛
 * - 模擬學生只是畫面效果，跟著錄音狀態反應（聽講、思考、舉手），不影響聽眾 AI 的內容
 * - 視訊只顯示在自己的螢幕上，不錄影、不上傳、不存檔
 */
import { html, icon, render } from "./ui.js";

/** 前排 7 位（會發問）。名字用座號，題目在對話框顯示「○ 號同學」 */
export const SEATS = [
  { skin: "#f2c9a5", hair: "#3b2a20", shirt: "#5b8def" },
  { skin: "#e8b48f", hair: "#1f1f1f", shirt: "#e07a5f" },
  { skin: "#f5d2b5", hair: "#6b4a2f", shirt: "#3fa37a" },
  { skin: "#d9a07a", hair: "#2b2b2b", shirt: "#c58bd6" },
  { skin: "#f0c4a0", hair: "#8a5a3b", shirt: "#f2b441" },
  { skin: "#e3a987", hair: "#4a3424", shirt: "#4fb3bf" },
  { skin: "#f6d6bd", hair: "#1c1c1c", shirt: "#8d99ae" },
];
/** 後排背景學生（不發問） */
const BACK = [
  { skin: "#eac0a0", hair: "#2e2018", shirt: "#7f9cc9" },
  { skin: "#f3cfb2", hair: "#5a3b26", shirt: "#9bbf8a" },
  { skin: "#dca582", hair: "#1e1e1e", shirt: "#d7a3a3" },
  { skin: "#f0c8a6", hair: "#3a2a1e", shirt: "#a8a3d6" },
  { skin: "#e6b593", hair: "#232323", shirt: "#d9c27a" },
  { skin: "#f5d4ba", hair: "#704b30", shirt: "#86b7bd" },
  { skin: "#e0ab88", hair: "#2a1d14", shirt: "#b9a28c" },
  { skin: "#f2cbab", hair: "#191919", shirt: "#9fb0c4" },
  { skin: "#e9bb98", hair: "#4d3322", shirt: "#c39bc2" },
];
const STATE_TEXT = {
  idle: "同學們正在等你開始",
  listening: "同學們正在專心聽你講",
  thinking: "同學們正在消化你講的內容…",
  asking: "有同學舉手想發問",
  answering: "同學在等你回答",
};

const person = (s) => html`<svg viewBox="0 0 60 70" aria-hidden="true">
    <g class="arm"><path d="M44 46 l8 -18" stroke="${s.skin}" stroke-width="6" stroke-linecap="round"/></g>
    <rect x="14" y="40" width="32" height="28" rx="12" fill="${s.shirt}"/>
    <g class="head"><circle cx="30" cy="26" r="13" fill="${s.skin}"/>
      <path d="M17 24 a13 13 0 0 1 26 0 q-6 -7 -13 -6 q-7 -1 -13 6z" fill="${s.hair}"/>
      <circle cx="25" cy="27" r="1.6" fill="#222"/><circle cx="35" cy="27" r="1.6" fill="#222"/>
      <path class="mouth" d="M26 33 q4 3 8 0" stroke="#7a4a3a" stroke-width="1.5" fill="none" stroke-linecap="round"/></g>
  </svg>`;

/** 第 n 題由哪位同學發問（0 起算的座位）：輪流，不會連續同一人 */
const ORDER = [3, 1, 5, 0, 6, 2, 4];
export const askerSeat = (n) => ORDER[n % ORDER.length];
export const seatName = (i) => `${i + 1} 號同學`;

/** 只建立一次；頁面每次重畫後用 attach(位置) 放回去，視訊與狀態不會中斷 */
export function createClassroom() {
  const container = document.createElement("div");
  render(container, html`<div class="classroom" data-state="idle">
    <div class="stage">
      <div class="room-wall" aria-hidden="true"><span></span><span></span><span></span></div>
      <div class="row-back" aria-hidden="true">${BACK.map((s, i) => html`<div class="seat back" style="--d:${(i * 0.53) % 3}s">${person(s)}</div>`)}</div>
      <div class="row-front">${SEATS.map((s, i) => html`<div class="seat front" data-seat="${i}" style="--d:${i * 0.35}s">
          <span class="seat-hint">點我發問</span>${person(s)}<span class="seat-no">${i + 1}</span></div>`)}</div>
      <div class="desks" aria-hidden="true"></div>
      <div class="bubble-think" aria-hidden="true"><span></span><span></span><span></span></div>
      <div class="cam" hidden><video autoplay playsinline muted></video><span class="cam-tag">你</span></div>
    </div>
    <div class="classroom-bar">
      <span class="classroom-state" aria-live="polite">${STATE_TEXT.idle}</span>
      <span class="faint small">模擬學生（畫面效果）</span>
      <button type="button" class="btn btn-ghost btn-sm cam-btn">${icon("video")}開啟視訊</button>
    </div>
    <p class="faint small cam-note" hidden>視訊只顯示在你自己的螢幕上，不會錄影、上傳或存檔。</p>
  </div>`);

  const root = container.querySelector(".classroom");
  const label = root.querySelector(".classroom-state");
  const camBox = root.querySelector(".cam");
  const video = camBox.querySelector("video");
  const camBtn = root.querySelector(".cam-btn");
  const note = root.querySelector(".cam-note");
  const seats = [...root.querySelectorAll(".seat.front")];
  let stream = null;
  let onRaiseClick = null;

  function setState(state, text) {
    root.dataset.state = state;
    label.textContent = text || STATE_TEXT[state] || "";
  }

  function clearSeats() {
    onRaiseClick = null;
    seats.forEach((el) => {
      el.classList.remove("raise", "speaking");
      el.removeAttribute("role");
      el.removeAttribute("tabindex");
      el.removeAttribute("aria-label");
    });
  }

  /** 第 i 位同學舉手；點他（或按 Enter）呼叫 onClick */
  function raise(i, onClick) {
    clearSeats();
    const el = seats[i];
    el.classList.add("raise");
    el.setAttribute("role", "button");
    el.setAttribute("tabindex", "0");
    el.setAttribute("aria-label", `${seatName(i)}舉手了，按下請他發問`);
    onRaiseClick = onClick;
    setState("asking", `${seatName(i)}舉手了，點他請他發問`);
  }

  /** 第 i 位同學正在發問（等學生回答） */
  function speak(i) {
    clearSeats();
    seats[i].classList.add("speaking");
    setState("answering", `${seatName(i)}在等你回答`);
  }

  const fire = (e) => {
    const el = e.target.closest(".seat.raise");
    if (el && onRaiseClick) onRaiseClick();
  };
  root.addEventListener("click", fire);
  root.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fire(e); } });

  function stopCamera() {
    stream?.getTracks().forEach((t) => t.stop());
    stream = null;
    video.srcObject = null;
    camBox.hidden = true;
    note.hidden = true;
    root.classList.remove("with-cam");
    camBtn.innerHTML = `${icon("video")}開啟視訊`;
  }

  camBtn.addEventListener("click", async () => {
    if (stream) { stopCamera(); return; }
    if (!navigator.mediaDevices?.getUserMedia) {
      label.textContent = "這個瀏覽器不支援視訊";
      return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 }, audio: false });
    } catch (e) {
      label.textContent = e.name === "NotAllowedError"
        ? "沒有攝影機權限：請在網址列左邊允許使用攝影機" : "找不到可用的攝影機";
      return;
    }
    video.srcObject = stream;
    camBox.hidden = false;
    note.hidden = false;
    root.classList.add("with-cam");          // 學生往左讓出位置，視訊不會蓋到人
    camBtn.innerHTML = `${icon("video")}關閉視訊`;
  });

  // 離開頁面或切到背景時關掉攝影機（指示燈熄滅）
  window.addEventListener("pagehide", stopCamera);

  /** 把教室放進頁面上的佔位元素（例如 <div id="classroom-slot">）；搬動後視訊要重新播放 */
  function attach(slot) {
    if (!slot) return;
    slot.replaceWith(root);
    if (stream) video.play().catch(() => {});
  }

  return { setState, raise, speak, clearSeats, stopCamera, attach };
}
