// 管理者：平台設定與 AI 服務監控（畫面取自聽眾 AI 同學的管理者端，2026-11-26）
import { get, post } from "../api.js";
import { $, busy, html, icon, loading, render, toastError } from "../ui.js";

const STATUS = {
  ready: ["success", "真的 AI"], missing_key: ["danger", "缺少金鑰"], mock: ["", "mock（假資料）"],
  off: ["", "關閉"], http: ["info", "HTTP 接法"], unknown: ["warning", "未知設定"],
};

function serviceCard(s) {
  const [cls, label] = STATUS[s.status] || ["", s.status];
  return html`<div class="card stack" style="gap:8px">
    <div class="row" style="justify-content:space-between"><h2 style="margin:0">${s.name}</h2><span class="badge ${cls}">${label}</span></div>
    <p class="muted small" style="margin:0">${s.note}</p>
    ${s.model ? html`<p class="small" style="margin:0">模型：${s.model}</p>` : ""}
    <p class="faint small" style="margin:0">設定：<code>${s.mode}</code></p>
    ${s.status === "ready" ? html`<div class="row"><button class="btn btn-secondary btn-sm" data-test="${s.key}">${icon("refresh")}實際測試連線</button>
      <span class="small" id="test-${s.key}"></span></div>` : ""}
  </div>`;
}

function countTable(title, obj) {
  const rows = Object.entries(obj);
  return html`<div class="card"><div class="card-head"><h2>${title}</h2></div>
    ${rows.length ? html`<table class="table compact"><tbody>${rows.map(([k, v]) => html`<tr><td>${k}</td><td style="text-align:right"><strong>${v}</strong></td></tr>`)}</tbody></table>`
      : html`<p class="faint" style="margin:0">還沒有資料</p>`}</div>`;
}

async function main() {
  render("#app", html`
    <div class="page-head">
      <div><h1>AI 服務監控</h1><p class="sub">各 AI 模組目前用真的服務還是 mock、金鑰有沒有設定，以及平台的基本設定。要修改請編輯伺服器的 .env 後重新啟動。</p></div>
      <button class="btn btn-secondary" id="reload">${icon("refresh")}重新整理</button>
    </div>
    <div id="body">${loading()}</div>`);
  const load = async () => {
    const m = await get("/api/v1/admin/monitor");
    render("#body", html`<div class="stack">
      <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:16px">${m.services.map(serviceCard)}</div>
      <p class="faint small" style="margin:0">「實際測試連線」會真的呼叫一次服務，用到一點點額度；語音轉文字只檢查金鑰，不上傳錄音。</p>
      <div class="card"><div class="card-head"><h2>平台設定</h2><span class="hint">唯讀</span></div>
        <div class="table-wrap"><table class="table compact"><tbody>${m.settings.map((r) => html`<tr><td style="width:9em;color:var(--text-2)">${r.label}</td><td style="white-space:normal;overflow-wrap:anywhere">${r.value}</td></tr>`)}</tbody></table></div></div>
      <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px">
        ${Object.entries(m.counts).map(([k, v]) => countTable(k, v))}
      </div>
    </div>`);
  };
  await load();
  $("#reload").addEventListener("click", (e) => busy(e.currentTarget, () => load().catch(toastError)));
  $("#body").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-test]");
    if (!b) return;
    const out = $(`#test-${b.dataset.test}`);
    out.textContent = "測試中…";
    out.style.color = "var(--text-2)";
    await busy(b, async () => {
      try {
        const r = await post(`/api/v1/admin/monitor/test/${b.dataset.test}`);
        out.textContent = r.ok ? `正常（${(r.ms / 1000).toFixed(1)} 秒）：${r.message}` : `失敗：${r.message}`;
        out.style.color = r.ok ? "var(--success)" : "var(--danger)";
      } catch (err) {
        out.textContent = err.message;
        out.style.color = "var(--danger)";
      }
    });
  });
}

main().catch(toastError);
