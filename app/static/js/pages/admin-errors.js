// 管理者：系統錯誤紀錄（讀 logs/app.log 的警告與錯誤，新的在前；2026-11-26）
import { get } from "../api.js";
import { $, busy, emptyState, html, icon, loading, render, toastError } from "../ui.js";

const LEVEL_BADGE = { ERROR: "danger", CRITICAL: "danger", WARNING: "warning" };

async function main() {
  render("#app", html`
    <div class="page-head">
      <div><h1>錯誤紀錄</h1><p class="sub">伺服器記錄的警告與錯誤（logs/app.log），新的在最上面。點一筆可以看詳細內容。</p></div>
      <div class="row">
        <label class="row small" style="gap:6px"><input type="checkbox" id="only">只看錯誤</label>
        <button class="btn btn-secondary" id="reload">${icon("refresh")}重新整理</button>
      </div>
    </div>
    <div id="body">${loading()}</div>`);
  const load = async () => {
    const r = await get(`/api/v1/admin/errors?errors_only=${$("#only").checked}`);
    const counts = Object.entries(r.counts).map(([k, v]) => `${k} ${v}`).join("・");
    render("#body", html`<div class="stack">
      <p class="faint small" style="margin:0">最近的紀錄：${counts}（最多顯示 200 筆）</p>
      ${r.entries.length ? html`<div class="card" style="padding:0"><div class="table-wrap"><table class="table compact">
        <thead><tr><th>時間</th><th>等級</th><th>來源</th><th>內容</th></tr></thead>
        <tbody>${r.entries.map((e) => html`<tr>
          <td class="small">${e.time}</td>
          <td><span class="badge ${LEVEL_BADGE[e.level] || ""}">${e.level_label}</span></td>
          <td class="faint small">${e.source}</td>
          <td style="white-space:normal;min-width:260px">${e.detail ? html`<details><summary>${e.message}</summary>
            <pre class="small" style="white-space:pre-wrap;margin:8px 0 0;max-height:320px;overflow:auto">${e.detail}</pre></details>` : e.message}</td>
        </tr>`)}</tbody></table></div></div>`
        : emptyState("沒有警告或錯誤", "系統目前運作正常。")}
    </div>`);
  };
  await load();
  $("#only").addEventListener("change", () => load().catch(toastError));
  $("#reload").addEventListener("click", (e) => busy(e.currentTarget, () => load().catch(toastError)));
}

main().catch(toastError);
