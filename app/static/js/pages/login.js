import { get, post } from "../api.js";
import { $, busy, html, icon, render, toastError } from "../ui.js";

const ROLE = { admin: "管理者", teacher: "教師", student: "學生" };
const HOME = { admin: "/admin", teacher: "/teacher", student: "/student" };

function go(role) {
  const next = new URLSearchParams(location.search).get("next");
  const home = HOME[role] || "/";
  location.href = next && next.startsWith(home) ? next : home;
}

function passwordForm() {
  return html`<form class="stack" id="pw" style="gap:14px">
    <div class="field"><label for="account">帳號</label>
      <input class="input" id="account" autocomplete="username" placeholder="請輸入帳號" required autofocus></div>
    <div class="field"><label for="password">密碼</label>
      <input class="input" id="password" type="password" autocomplete="current-password" placeholder="請輸入密碼" required></div>
    <p class="small" id="err" style="color:var(--danger);min-height:1.2em;margin:0" role="alert"></p>
    <button class="btn btn-primary btn-block" data-busy="登入中…">登入</button>
  </form>`;
}

/** 自己建立學生帳號（不用驗證；09 的決議 2026-11-29）。教師、管理者帳號由管理者建立 */
function signupForm() {
  return html`<form class="stack" id="signup" style="gap:14px">
    <div class="field"><label for="su-account">帳號</label>
      <input class="input" id="su-account" autocomplete="username" maxlength="50" placeholder="例如學號" required autofocus>
      <span class="help">登入時用，不能有空格</span></div>
    <div class="field"><label for="su-name">姓名</label>
      <input class="input" id="su-name" autocomplete="name" maxlength="50" placeholder="老師看到的名字" required></div>
    <div class="field"><label for="su-password">密碼</label>
      <input class="input" id="su-password" type="password" autocomplete="new-password" minlength="6" placeholder="至少 6 個字元" required></div>
    <div class="field"><label for="su-password2">再輸入一次密碼</label>
      <input class="input" id="su-password2" type="password" autocomplete="new-password" required></div>
    <p class="small" id="su-err" style="color:var(--danger);min-height:1.2em;margin:0" role="alert"></p>
    <button class="btn btn-primary btn-block" data-busy="建立中…">建立學生帳號並登入</button>
    <p class="small muted" style="margin:0;text-align:center">已經有帳號？<a href="#" data-mode="login">回到登入</a></p>
  </form>`;
}

function testUsers(users) {
  return html`<details class="login-test" open>
    <summary>測試身分<span class="faint small">開發用，點一下直接登入</span></summary>
    <div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(96px,1fr));gap:8px">
      ${users.map((u) => html`<button type="button" class="btn btn-sm ${u.role === "student" ? "btn-secondary" : "btn-primary"}"
          data-account="${u.account}" title="${ROLE[u.role] || u.role}・帳號 ${u.account}">${u.name}</button>`)}
    </div>
    <p class="faint small" style="margin:10px 0 0">測試帳號是真的帳號，和一般登入一樣檢查密碼：帳號 T001、S001…，密碼是帳號的小寫（t001、s001…）。
      要測密碼錯誤，直接在上方表單輸入錯的密碼。</p>
  </details>`;
}

let opt;

function show(mode) {
  const signup = mode === "signup" && opt.signup;
  $(".login-box h2").textContent = signup ? "建立帳號" : "歡迎登入";
  $(".login-box h2 + p").textContent = signup ? "建立學生帳號後會直接登入" : "共用登入入口，登入後依帳號角色進入不同介面";
  $(".login-roles").hidden = signup;
  render("#login", signup ? signupForm() : html`<div class="stack" style="gap:18px">
    ${opt.password_login ? passwordForm() : ""}
    ${opt.signup ? html`<p class="small muted" style="margin:-6px 0 0;text-align:center">還沒有帳號？<a href="#" data-mode="signup">建立學生帳號</a></p>` : ""}
    ${opt.password_login && opt.test_users.length ? testUsers(opt.test_users) : ""}
    ${!opt.password_login ? html`<p class="muted">目前無法登入，請聯絡管理者。</p>` : ""}
  </div>`);
  if (signup) bindSignup(); else bindLogin();
}

function bindSignup() {
  $("#signup").addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = $("#su-err");
    const account = $("#su-account").value.trim(), name = $("#su-name").value.trim(), password = $("#su-password").value;
    if (/\s/.test(account)) { err.textContent = "帳號不能有空格"; $("#su-account").focus(); return; }
    if (password.length < 6) { err.textContent = "密碼至少 6 個字元"; $("#su-password").focus(); return; }
    if (password !== $("#su-password2").value) { err.textContent = "兩次輸入的密碼不一樣"; $("#su-password2").select(); return; }
    await busy(e.submitter, async () => {
      try {
        const u = await post("/api/v1/auth/signup", { account, name, password });
        go(u.role);
      } catch (ex) { err.textContent = ex.message; }
    });
  });
}

function bindLogin() {
  $("#pw")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    await busy(e.submitter, async () => {
      try {
        const u = await post("/api/v1/auth/login", { account: $("#account").value.trim(), password: $("#password").value });
        go(u.role);
      } catch (err) {
        $("#err").textContent = err.message;
        $("#password").select();
      }
    });
  });

}

async function main() {
  opt = await get("/api/v1/auth/options");
  show(location.hash === "#signup" ? "signup" : "login");

  // 切換登入／建立帳號
  $("#login").addEventListener("click", (e) => {
    const a = e.target.closest("[data-mode]");
    if (!a) return;
    e.preventDefault();
    history.replaceState(null, "", a.dataset.mode === "signup" ? "#signup" : location.pathname + location.search);
    show(a.dataset.mode);
  });

  // 測試身分：用該帳號的帳號密碼呼叫同一支登入 API（和一般登入一樣檢查密碼）。
  // 不填進畫面上的密碼欄，瀏覽器才不會把測試密碼當成真的登入而跳出「密碼外洩」警告。
  $("#login").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-account]");
    if (!btn) return;
    const u = opt.test_users.find((x) => x.account === btn.dataset.account);
    await busy(btn, async () => {
      try {
        const r = await post("/api/v1/auth/login", { account: u.account, password: u.password });
        go(r.role);
      } catch (err) { toastError(err); }
    });
  });
}

main().catch(toastError);
