// 亮色／暗色手動切換（layout.html 右上角的按鈕）。
// 沒按過：跟隨系統（作業系統或瀏覽器的設定）；按過：<html data-theme="light|dark">，選擇存在 localStorage。
(() => {
  const KEY = "s2l-theme";
  const root = document.documentElement;
  const btn = document.getElementById("theme-toggle");
  if (!btn) return;
  const systemDark = () => window.matchMedia("(prefers-color-scheme: dark)").matches;
  const current = () => root.dataset.theme || (systemDark() ? "dark" : "light");
  const label = () => {
    const next = current() === "dark" ? "亮色" : "暗色";
    btn.title = `切換成${next}`;
    btn.setAttribute("aria-label", `切換成${next}`);
  };
  btn.addEventListener("click", () => {
    const next = current() === "dark" ? "light" : "dark";
    root.dataset.theme = next;
    try { localStorage.setItem(KEY, next); } catch { /* 無痕模式等存不了：這次有效，下次回到跟隨系統 */ }
    label();
  });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", label);
  label();
})();
