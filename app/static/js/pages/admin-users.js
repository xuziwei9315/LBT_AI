// 管理者：帳號與權限（畫面取自聽眾 AI 同學的管理者端，2026-11-26）
import { get, patch, post } from "../api.js";
import { $, emptyState, fmtDateTime, html, icon, loading, render, toast, toastError } from "../ui.js";

const ROLES = [["student", "學生"], ["teacher", "教師"], ["admin", "管理者"]];
const ROLE_BADGE = { admin: "warning", teacher: "info", student: "success" };
let users = [];
let me = null;

function shell() {
  render("#app", html`
    <div class="page-head">
      <div><h1>帳號與權限</h1><p class="sub">新增老師、學生與管理者帳號，停用不再使用的帳號。密碼用 bcrypt 加密保存，管理者也看不到。</p></div>
      <button class="btn btn-primary" id="add">${icon("plus")}新增帳號</button>
    </div>
    <div class="stack">
      <div class="stats" id="stats"></div>
      <div class="card" style="padding:0">
        <div class="row" style="padding:14px 16px;border-bottom:1px solid var(--border)">
          <input class="input" id="q" placeholder="搜尋帳號或姓名" aria-label="搜尋帳號或姓名" style="flex:1;min-width:160px">
          <select class="select" id="role" aria-label="角色" style="width:auto">
            <option value="">全部角色</option>${ROLES.map(([v, t]) => html`<option value="${v}">${t}</option>`)}
          </select>
        </div>
        <div class="table-wrap" id="list">${loading()}</div>
      </div>
    </div>`);
}

function renderStats() {
  const n = (role) => users.filter((u) => u.role === role && u.user_status === "啟用").length;
  const off = users.filter((u) => u.user_status !== "啟用").length;
  render("#stats", html`
    <div class="stat"><div class="k">學生</div><div class="v">${n("student")}</div></div>
    <div class="stat"><div class="k">教師</div><div class="v">${n("teacher")}</div></div>
    <div class="stat"><div class="k">管理者</div><div class="v">${n("admin")}</div></div>
    <div class="stat"><div class="k">停用中</div><div class="v">${off}</div></div>`);
}

function renderList() {
  const q = $("#q").value.trim().toLowerCase();
  const role = $("#role").value;
  const rows = users.filter((u) => (!role || u.role === role)
    && (!q || u.account.toLowerCase().includes(q) || u.name.toLowerCase().includes(q)));
  if (!rows.length) { render("#list", emptyState("沒有符合的帳號", q || role ? "換個搜尋條件試試。" : "")); return; }
  render("#list", html`<table class="table" style="min-width:640px">
    <thead><tr><th>帳號</th><th>姓名</th><th>角色</th><th>狀態</th><th>建立時間</th><th></th></tr></thead>
    <tbody>${rows.map((u) => html`<tr>
      <td><strong>${u.account}</strong>${u.user_id === me?.user_id ? html` <span class="faint">（你）</span>` : ""}</td>
      <td>${u.name}</td>
      <td><span class="badge ${ROLE_BADGE[u.role] || ""}">${u.role_label}</span></td>
      <td><span class="badge ${u.user_status === "啟用" ? "success" : ""}">${u.user_status}</span></td>
      <td class="muted small">${fmtDateTime(u.created_at)}</td>
      <td style="text-align:right"><button class="btn btn-secondary btn-sm" data-edit="${u.user_id}">${icon("edit")}編輯</button></td>
    </tr>`)}</tbody></table>`);
}

/** 新增／編輯帳號的對話框。編輯時帳號不能改；密碼留空表示不變。 */
function userDialog(u = null) {
  const self = u && u.user_id === me?.user_id;
  const d = document.createElement("dialog");
  d.className = "modal";
  render(d, html`<form method="dialog" id="uf" novalidate>
    <div class="modal-body stack" style="gap:12px">
      <h2>${u ? `編輯 ${u.account}` : "新增帳號"}</h2>
      ${u ? "" : html`<div class="field"><label for="uf-account">帳號</label>
        <input class="input" id="uf-account" maxlength="50" autocomplete="off" required placeholder="例如 S101、T002">
        <div class="help">登入用，不分大小寫，建立後不能改。</div></div>`}
      <div class="field"><label for="uf-name">姓名</label>
        <input class="input" id="uf-name" maxlength="50" required value="${u?.name || ""}"></div>
      <div class="grid grid-2" style="gap:12px">
        <div class="field"><label for="uf-role">角色</label>
          <select class="select" id="uf-role" ${self ? "disabled" : ""}>
            ${ROLES.map(([v, t]) => html`<option value="${v}" ${(u?.role || "student") === v ? "selected" : ""}>${t}</option>`)}
          </select></div>
        ${u ? html`<div class="field"><label for="uf-status">狀態</label>
          <select class="select" id="uf-status" ${self ? "disabled" : ""}>
            ${["啟用", "停用"].map((s) => html`<option ${u.user_status === s ? "selected" : ""}>${s}</option>`)}
          </select></div>` : ""}
      </div>
      ${self ? html`<p class="faint small" style="margin:0">不能修改自己的角色或停用自己的帳號。</p>` : ""}
      <div class="field"><label for="uf-password">${u ? "重設密碼" : "密碼"}</label>
        <input class="input" id="uf-password" type="password" autocomplete="new-password" ${u ? "" : "required"}
          placeholder="${u ? "留空表示不變" : "至少 6 個字元"}">
        <div class="help">${u ? "填了才會重設；記得告訴使用者新密碼。" : "至少 6 個字元；請另外告訴使用者。"}</div></div>
      <p class="small" id="uf-err" style="color:var(--danger);min-height:1.2em;margin:0" role="alert"></p>
    </div>
    <div class="modal-actions">
      <button class="btn btn-secondary" value="cancel" formnovalidate>取消</button>
      <button class="btn btn-primary" id="uf-save" value="save">${u ? "儲存" : "建立帳號"}</button>
    </div></form>`);
  document.body.append(d);
  d.addEventListener("close", () => d.remove());
  d.querySelector("#uf").addEventListener("submit", async (e) => {
    if (e.submitter?.value !== "save") return;
    e.preventDefault();
    const err = d.querySelector("#uf-err");
    const val = (id) => d.querySelector(id)?.value ?? "";
    const btn = d.querySelector("#uf-save");
    btn.disabled = true;
    try {
      if (u) {
        const body = { name: val("#uf-name") };
        if (!self) { body.role = val("#uf-role"); body.user_status = val("#uf-status"); }
        if (val("#uf-password")) body.password = val("#uf-password");
        await patch(`/api/v1/admin/users/${u.user_id}`, body);
        toast(`已更新 ${u.account}`, "success");
      } else {
        const r = await post("/api/v1/admin/users", {
          account: val("#uf-account").trim(), name: val("#uf-name"), role: val("#uf-role"), password: val("#uf-password"),
        });
        toast(`已建立 ${r.account}`, "success");
      }
      d.close();
      await load();
    } catch (ex) {
      err.textContent = ex.message;
      btn.disabled = false;
    }
  });
  d.showModal();
  (d.querySelector("#uf-account") || d.querySelector("#uf-name")).focus();
}

async function load() {
  users = await get("/api/v1/admin/users");
  renderStats();
  renderList();
}

async function main() {
  shell();
  me = await get("/api/v1/me");
  await load();
  $("#q").addEventListener("input", renderList);
  $("#role").addEventListener("change", renderList);
  $("#add").addEventListener("click", () => userDialog());
  $("#list").addEventListener("click", (e) => {
    const b = e.target.closest("[data-edit]");
    if (b) userDialog(users.find((u) => u.user_id === Number(b.dataset.edit)));
  });
}

main().catch(toastError);
