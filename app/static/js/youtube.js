/**
 * YouTube 播放器（官方 IFrame Player API）包成和 <video> 相近的介面，讓學生頁的進度記錄邏輯不用改：
 *   currentTime（可設定）、duration、paused、playbackRate（可設定）、play()、pause()
 *   事件：play、pause、ended、timeupdate（播放中每 250ms）、seeking、ratechange、error（detail: {code, message}）
 *
 * controls=false 時隱藏 YouTube 自己的進度條與速度選單、停用鍵盤快捷鍵，
 * 跳轉與速度只能透過我們的播放列，才能確實記錄「實際播放過的片段」並限制最快 2 倍速。
 */

const API_URL = "https://www.youtube.com/iframe_api";
const S = { UNSTARTED: -1, ENDED: 0, PLAYING: 1, PAUSED: 2, BUFFERING: 3, CUED: 5 };

/** 播放器錯誤代碼 → 中文說明。video=true 表示是影片本身的問題（老師要處理），false 是學生端環境的問題。 */
export const ERRORS = {
  2: { video: true, message: "影片代碼不正確，連結可能不完整" },
  5: { video: false, message: "這個瀏覽器無法播放這部影片，請改用 Chrome、Edge 或 Safari" },
  100: { video: true, message: "找不到這部影片：可能已被刪除或設為私人" },
  101: { video: true, message: "影片擁有者不允許在其他網站播放（未開放嵌入）" },
  150: { video: true, message: "影片擁有者不允許在其他網站播放（未開放嵌入）" },
  153: { video: false, message: "播放器載入不完整，請重新整理頁面" },
  LOAD: { video: false, message: "連不上 YouTube：可能是網路擋住了 YouTube，或瀏覽器的廣告阻擋擴充功能擋住了播放器" },
  TIMEOUT: { video: false, message: "YouTube 播放器太久沒有回應，請重新整理再試一次" },
  UNPLAYABLE: { video: true, message: "這部影片無法播放：可能已被刪除、設為私人，或不允許在其他網站播放" },
};

/** 用 IP 網址開系統（例如手機測試時的 http://192.168.x.x:8000）：有版權的音樂影片會被 YouTube 拒絕嵌入（錯誤 150）。 */
const IP_HOST = /^(\d{1,3}\.){3}\d{1,3}$|^\[?[0-9a-f:]+\]?$/i.test(location.hostname);
const IP_HINT = "。目前是用 IP 網址開啟系統，部分影片（例如有版權的音樂）只能在一般網址下播放：請改用 localhost 或正式網址開啟";

export function playerError(code) {
  const e = ERRORS[code] || { video: false, message: `YouTube 播放器發生錯誤（代碼 ${code}）` };
  if (IP_HOST && [101, 150, "UNPLAYABLE"].includes(code)) {
    // 可能不是影片的問題，而是網址：不要通知老師
    return Object.assign(new Error(e.message + IP_HINT), { code, videoProblem: false });
  }
  return Object.assign(new Error(e.message), { code, videoProblem: e.video });
}

let apiPromise = null;

/** 載入 YouTube IFrame API。被擋（網路、擴充功能）或逾時會 reject，之後可以重試。 */
export function loadYouTubeApi(timeoutMs = 10000) {
  if (window.YT?.Player) return Promise.resolve(window.YT);
  if (apiPromise) return apiPromise;
  apiPromise = new Promise((resolve, reject) => {
    const fail = (code) => { apiPromise = null; reject(playerError(code)); };
    const timer = setTimeout(() => fail("LOAD"), timeoutMs);
    const prev = window.onYouTubeIframeAPIReady;
    window.onYouTubeIframeAPIReady = () => { clearTimeout(timer); prev?.(); resolve(window.YT); };
    const s = document.createElement("script");
    s.src = API_URL;
    s.async = true;
    s.onerror = () => { clearTimeout(timer); s.remove(); fail("LOAD"); };
    document.head.append(s);
  });
  return apiPromise;
}

export class YouTubeVideo extends EventTarget {
  /**
   * 在 el 建立播放器。成功時回傳 YouTubeVideo；載入失敗、影片不能播放（錯誤代碼）或逾時會 reject（error.code）。
   * 建立之後才發生的錯誤（例如播放到一半）會觸發 "error" 事件。
   */
  static async create(el, videoId, { controls = false, start = 0, timeoutMs = 15000 } = {}) {
    const YT = await loadYouTubeApi();
    return new Promise((resolve, reject) => {
      let settled = false;
      const timer = setTimeout(() => { if (!settled) { settled = true; reject(playerError("TIMEOUT")); } }, timeoutMs);
      let wrapper = null;
      const player = new YT.Player(el, {
        videoId,
        width: "100%",
        height: "100%",
        playerVars: {
          controls: controls ? 1 : 0, disablekb: controls ? 0 : 1, fs: 0, rel: 0, iv_load_policy: 3,
          playsinline: 1, modestbranding: 1, start: Math.floor(start) || undefined, origin: location.origin,
        },
        events: {
          onReady: () => {
            if (settled) return;
            settled = true;
            clearTimeout(timer);
            // 影片不存在、私人、不允許嵌入時，onReady 仍會觸發，要等按播放才有 onError；這裡先擋下來
            if (player.getVideoData?.().isPlayable === false) { reject(playerError("UNPLAYABLE")); return; }
            wrapper = new YouTubeVideo(player, videoId, start);
            resolve(wrapper);
          },
          onError: (e) => {
            if (!settled) { settled = true; clearTimeout(timer); reject(playerError(e.data)); return; }
            const pe = playerError(e.data);
            wrapper?._emit("error", { code: e.data, video: pe.videoProblem, message: pe.message });
          },
          onStateChange: (e) => wrapper?._onState(e.data),
          onPlaybackRateChange: () => wrapper?._emit("ratechange"),
        },
      });
    });
  }

  constructor(player, videoId, start) {
    super();
    this.player = player;
    this.videoId = videoId;
    this._state = S.UNSTARTED;
    this._cuedAt = start || 0;     // 還沒開始播放前，getCurrentTime() 不可靠，改用這個
    this._tick = null;
  }

  _emit(type, detail) { this.dispatchEvent(new CustomEvent(type, { detail })); }

  _onState(state) {
    const prev = this._state;
    this._state = state;
    if (state === S.PLAYING) {
      if (!this._tick) this._tick = setInterval(() => this._emit("timeupdate"), 250);
      if (prev !== S.PLAYING) this._emit("play");
    } else {
      clearInterval(this._tick);
      this._tick = null;
      this._emit("timeupdate");
      if (prev === S.PLAYING || prev === S.BUFFERING) {
        if (state === S.ENDED) this._emit("ended");
        else if (state === S.PAUSED) this._emit("pause");
      }
    }
  }

  /** 播放器狀態：-1 未開始、0 結束、1 播放中、2 暫停、3 緩衝中、5 已就緒 */
  get state() { return this._state; }

  get started() { return this._state !== S.UNSTARTED && this._state !== S.CUED; }

  get currentTime() {
    return this.started ? (this.player.getCurrentTime?.() || 0) : this._cuedAt;
  }

  set currentTime(t) {
    this._emit("seeking");
    if (this.started) this.player.seekTo(t, true);
    else {
      // 還沒播放時用 cue，避免 seekTo 直接開始播放
      this._cuedAt = t;
      this.player.cueVideoById({ videoId: this.videoId, startSeconds: t });
    }
    this._emit("timeupdate");
  }

  get duration() {
    const d = this.player.getDuration?.() || 0;
    return d > 0 ? d : NaN;
  }

  get paused() { return this._state !== S.PLAYING; }
  get playbackRate() { return this.player.getPlaybackRate?.() || 1; }
  set playbackRate(r) { this.player.setPlaybackRate(r); }
  get title() { return this.player.getVideoData?.().title || ""; }

  play() { if (!this._destroyed) this.player.playVideo(); }
  pause() { if (!this._destroyed) this.player.pauseVideo(); }

  /**
   * 讀影片長度（老師新增時用）。有些影片要開始播放才拿得到長度：先等一下，不行就靜音播放一瞬間再停回開頭。
   * 拿不到回傳 null（讓老師手動輸入）。
   */
  async readDuration(timeoutMs = 8000) {
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const end = Date.now() + timeoutMs;
    for (let i = 0; i < 10 && Date.now() < end; i++) {
      if (Number.isFinite(this.duration)) return Math.round(this.duration);
      await wait(150);
    }
    try {
      this.player.mute();
      this.player.playVideo();
      while (Date.now() < end && !Number.isFinite(this.duration)) await wait(200);
    } finally {
      this.player.pauseVideo();
      this.player.unMute();
      if (this.started) this.player.seekTo(0, true);
    }
    return Number.isFinite(this.duration) ? Math.round(this.duration) : null;
  }

  destroy() {
    this._destroyed = true;
    this._state = S.PAUSED;
    clearInterval(this._tick);
    try { this.player.destroy(); } catch { /* 已移除 */ }
  }
}
