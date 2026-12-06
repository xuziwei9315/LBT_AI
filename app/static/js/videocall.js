/**
 * 「講給 AI 聽」右半邊：像視訊會議一樣的 7 位模擬同學（4＋3 格）。2026-12-05
 * - 有影片的同學播放真人影片：平常是「聽講」，輪到他發問時換成「舉手」
 * - 還沒有影片的同學顯示「鏡頭關閉」的頭像（視訊會議常見的樣子）
 * - 只是畫面效果，不影響聽眾 AI 的內容；誰發問沿用 classroom.js 的 askerSeat（第 1 題是 4 號同學）
 * - 影片放在 /static/media/audience/，可以是 GIF、MP4 或 WebM（說明見該資料夾的 README）
 */
import { html, icon, render } from "./ui.js";
import { seatName } from "./classroom.js";

const MEDIA = "/static/media/audience";
const SEAT_COUNT = 7;
/** 座位（0 起算）→ 影片；檔名用 1 起算的號碼（seat1 是 1 號同學）。要換某位同學，換掉檔案或改這裡即可 */
export const SEAT_MEDIA = Object.fromEntries(Array.from({ length: SEAT_COUNT }, (_, i) => [i, {
  listen: `${MEDIA}/seat${i + 1}-listen.gif`,
  raise: `${MEDIA}/seat${i + 1}-raise.gif`,
}]));
const AVATAR_COLORS = ["#5b8def", "#e07a5f", "#3fa37a", "#c58bd6", "#f2b441", "#4fb3bf", "#8d99ae"];

function mediaEl(src) {
  if (/\.gif$/i.test(src)) {
    const img = document.createElement("img");
    img.src = src;
    img.alt = "";
    img.decoding = "async";
    return img;
  }
  const v = document.createElement("video");
  Object.assign(v, { src, loop: true, muted: true, autoplay: true, playsInline: true });
  return v;
}

/** 只建立一次；頁面重畫時把 root 放回原位即可，影片不會重新載入 */
export function createVideoCall() {
  const root = document.createElement("div");
  root.className = "vcall";
  root.dataset.state = "idle";
  render(root, html`${Array.from({ length: SEAT_COUNT }, (_, i) => html`
    <div class="vtile ${SEAT_MEDIA[i] ? "has-media" : "cam-off"}" data-seat="${i}">
      <div class="vmedia"></div>
      ${SEAT_MEDIA[i] ? "" : html`<div class="vavatar" style="background:${AVATAR_COLORS[i]}">${i + 1}</div>`}
      <span class="vhand" aria-hidden="true"><span>✋</span>舉手</span>
      <span class="vmic" aria-hidden="true">${icon("mic")}</span>
      <span class="vname">${seatName(i)}</span>
    </div>`)}`);

  const tiles = [...root.querySelectorAll(".vtile")];
  const shown = {};                                  // 座位 → 目前播放的是 listen 或 raise

  function play(i, kind) {
    const m = SEAT_MEDIA[i];
    if (!m || shown[i] === kind) return;
    shown[i] = kind;
    const box = tiles[i].querySelector(".vmedia");
    box.replaceChildren(mediaEl(m[kind] || m.listen)); // 換新元素：舉手影片每次都從頭播
  }
  Object.keys(SEAT_MEDIA).forEach((i) => play(Number(i), "listen"));

  let asker = null;

  /**
   * st：idle／recording／processing（講解或回答中）、asking（有人舉手發問）
   * askerIndex：問答時是哪位同學在發問（講解時傳 null）
   */
  function setState(st, askerIndex = null) {
    root.dataset.state = st;
    asker = askerIndex;
    tiles.forEach((el, i) => {
      const isAsker = i === asker;
      el.classList.toggle("asker", isAsker);
      el.classList.toggle("raise", isAsker && st === "asking");
      play(i, isAsker && st === "asking" ? "raise" : "listen");
    });
  }

  /** 正在念題目：發問同學的麥克風亮起 */
  function speaking(on) {
    tiles.forEach((el, i) => el.classList.toggle("speaking", on && i === asker));
  }

  return { root, setState, speaking };
}
