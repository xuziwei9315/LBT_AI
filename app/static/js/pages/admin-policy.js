// 管理者：AI 治理政策（唯讀；Bloom 規準寫死在 app/scoring_ai/bloom.py，2026-11-26）
import { get } from "../api.js";
import { html, loading, render, toastError } from "../ui.js";

async function main() {
  render("#app", html`
    <div class="page-head">
      <div><h1>AI 治理政策</h1><p class="sub">本系統使用 AI 的規則。這一頁只能看、不能改：規則寫在程式裡，要改只能改程式並重新啟動。</p></div>
    </div>
    <div id="body">${loading()}</div>`);
  const p = await get("/api/v1/admin/policy");
  render("#body", html`<div class="stack">
    <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px">
      ${p.rules.map((r) => html`<div class="card"><h2 style="margin:0 0 6px">${r.title}</h2><p class="muted small" style="margin:0">${r.body}</p></div>`)}
    </div>
    <div class="card" style="padding:0">
      <div class="card-head" style="padding:16px 16px 0"><h2>Bloom 評分規準</h2><span class="hint">寫死在程式，管理者與 AI 都不能修改</span></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>層次</th><th>定義</th><th>次類別與舉例</th></tr></thead>
        <tbody>${p.levels.map((lv) => html`<tr>
          <td><strong>${lv.level_id}. ${lv.name}</strong><div class="faint small">${lv.name_en}</div></td>
          <td style="white-space:normal;min-width:180px">${lv.definition}</td>
          <td style="white-space:normal;min-width:280px"><ul class="small" style="margin:0;padding-left:1.1em">
            ${lv.subcategories.map((s) => html`<li><strong>${s.code} ${s.name}</strong>：${s.definition}<div class="faint">例：${s.example}</div></li>`)}
          </ul></td></tr>`)}</tbody></table></div>
      <p class="faint small" style="margin:0;padding:12px 16px">出處：${p.source}</p>
    </div>
  </div>`);
}

main().catch(toastError);
