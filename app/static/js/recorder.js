/**
 * 錄音元件：按一下開始、再按一下停止，停止後把錄音交給 onRecorded(blob, seconds)。
 * 優先使用 webm/opus（Chrome、Edge、Firefox）；Safari 退回 mp4。麥克風只能在 localhost 或 HTTPS 使用。
 */
import { fmtDuration, html, icon, render } from "./ui.js";

const PREFERRED = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];

export const isSupported = () => !!(navigator.mediaDevices?.getUserMedia && window.MediaRecorder);

const micError = (e) => (e.name === "NotAllowedError"
  ? "沒有麥克風權限。請在網址列左邊允許使用麥克風，再按一次。"
  : "找不到可用的麥克風。請接上麥克風（建議耳機麥克風）後重新整理頁面。");

/** testable：顯示「測試麥克風」按鈕（講一句話，確認有收到聲音，不會送出任何資料） */
/** onState(state)：錄音狀態改變時通知頁面（"recording" 錄音中、"processing" 辨識中、"idle" 待機），給模擬觀眾用 */
export function mountRecorder(container, { onRecorded, idleText = "按下按鈕開始錄音", testable = false, onState }) {
  render(container, html`<div class="recorder">
    <button type="button" class="rec-btn" aria-label="開始錄音">${icon("mic")}</button>
    <div class="rec-time">0:00</div>
    <div class="meter" aria-hidden="true"><span></span></div>
    <div class="rec-state" aria-live="polite">${idleText}</div>
    ${testable ? html`<button type="button" class="btn btn-ghost btn-sm rec-test">${icon("mic")}先測試麥克風</button>` : ""}
  </div>`);
  const btn = container.querySelector(".rec-btn");
  const testBtn = container.querySelector(".rec-test");
  const time = container.querySelector(".rec-time");
  const meter = container.querySelector(".meter > span");
  const state = container.querySelector(".rec-state");

  let stream = null, recorder = null, chunks = [], startedAt = 0, tick = null, audioCtx = null, raf = null;

  if (!isSupported()) {
    btn.disabled = true;
    if (testBtn) testBtn.hidden = true;
    state.textContent = "這個瀏覽器不支援錄音，請改用電腦版的 Chrome 或 Edge。";
  }

  function setIdle(text = idleText) {
    btn.classList.remove("recording");
    btn.innerHTML = icon("mic").toString();
    btn.setAttribute("aria-label", "開始錄音");
    state.textContent = text;
    meter.style.width = "0";
  }

  function watchLevel() {
    audioCtx = new AudioContext();
    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 512;
    audioCtx.createMediaStreamSource(stream).connect(analyser);
    const data = new Uint8Array(analyser.fftSize);
    const loop = () => {
      analyser.getByteTimeDomainData(data);
      let peak = 0;
      for (const v of data) peak = Math.max(peak, Math.abs(v - 128));
      meter.style.width = `${Math.min(100, (peak / 64) * 100)}%`;
      raf = requestAnimationFrame(loop);
    };
    loop();
  }

  async function start() {
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } catch (e) {
      state.textContent = micError(e);
      return;
    }
    if (testBtn) testBtn.disabled = true;
    const mime = PREFERRED.find((t) => MediaRecorder.isTypeSupported(t)) || "";
    recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : {});
    chunks = [];
    recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    recorder.start(1000);
    startedAt = Date.now();
    tick = setInterval(() => { time.textContent = fmtDuration((Date.now() - startedAt) / 1000); }, 250);
    btn.classList.add("recording");
    btn.innerHTML = icon("stop").toString();
    btn.setAttribute("aria-label", "停止錄音");
    state.textContent = "錄音中…說完後再按一次停止";
    onState?.("recording");
    try { watchLevel(); } catch { /* 音量條不是必要功能 */ }
  }

  function stop() {
    return new Promise((resolve) => {
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());     // 關閉麥克風指示燈
        cancelAnimationFrame(raf);
        audioCtx?.close();
        clearInterval(tick);
        resolve(new Blob(chunks, { type: recorder.mimeType || "audio/webm" }));
      };
      recorder.stop();
    });
  }

  btn.addEventListener("click", async () => {
    if (!recorder || recorder.state === "inactive") {
      await start();
      return;
    }
    const seconds = (Date.now() - startedAt) / 1000;
    const blob = await stop();
    recorder = null;
    setIdle("正在辨識語音…");
    onState?.("processing");
    btn.disabled = true;
    try {
      const msg = await onRecorded(blob, seconds);   // onRecorded 可以回傳一段文字，顯示在麥克風下面
      setIdle(typeof msg === "string" ? msg : idleText);
      onState?.("idle");
    } catch (e) {
      setIdle(e?.message || "送出失敗，請再錄一次");
      onState?.("idle");
    } finally {
      btn.disabled = !isSupported();
      if (testBtn) testBtn.disabled = false;
      time.textContent = "0:00";
    }
  });

  // 測試麥克風：聽 5 秒，有收到說話的音量就算正常。只在瀏覽器內，不錄音、不送出
  testBtn?.addEventListener("click", async () => {
    let s;
    try {
      s = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (e) { state.textContent = micError(e); return; }
    btn.disabled = true; testBtn.disabled = true;
    state.textContent = "請說一句話，例如「測試、測試」…";
    const ctx = new AudioContext();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 512;
    ctx.createMediaStreamSource(s).connect(analyser);
    const data = new Uint8Array(analyser.fftSize);
    const until = Date.now() + 5000;
    let heard = false;
    const finish = () => {
      s.getTracks().forEach((t) => t.stop());
      ctx.close();
      meter.style.width = "0";
      state.textContent = heard ? "✓ 有收到聲音，麥克風正常，可以開始錄音"
        : "沒有收到聲音。請確認麥克風沒有靜音、選對裝置（網址列左邊的設定）。";
      btn.disabled = !isSupported(); testBtn.disabled = false;
    };
    const loop = () => {
      analyser.getByteTimeDomainData(data);
      let peak = 0;
      for (const v of data) peak = Math.max(peak, Math.abs(v - 128));
      meter.style.width = `${Math.min(100, (peak / 64) * 100)}%`;
      if (peak > 15 && !heard) { heard = true; setTimeout(finish, 800); return; }
      if (Date.now() < until) requestAnimationFrame(loop); else finish();
    };
    loop();
  });

  return {
    setDisabled(v) { btn.disabled = v || !isSupported(); },
    get recording() { return !!recorder && recorder.state === "recording"; },
  };
}

export function audioFilename(blob) {
  const t = blob.type || "";
  return t.includes("mp4") ? "rec.m4a" : t.includes("ogg") ? "rec.ogg" : "rec.webm";
}
