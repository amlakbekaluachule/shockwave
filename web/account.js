// Shockwave accounts — local demo account system.
// Accounts, sessions, watchlists and saved scenarios live in this browser's
// localStorage (sessionStorage when "remember me" is off). Passwords are
// salted and hashed before storage; nothing leaves the device. This is a
// front-end demo of the account experience, not a server identity system.
{
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => "&#" + c.charCodeAt(0) + ";");
const ACCOUNTS_KEY = "shockwave.accounts.v1";
const SESSION_KEY = "shockwave.session.v1";
const COLORS = ["#0066cc", "#1d1d1f", "#0f766e", "#7c3aed", "#b42318", "#b54708"];
const UI = () => window.ShockwaveUI;
const companyName = k => (UI() ? UI().companyName(k) : k);

/* ---------- storage ---------- */
const loadAccounts = () => { try { return JSON.parse(localStorage.getItem(ACCOUNTS_KEY)) || []; } catch { return []; } };
const saveAccounts = a => localStorage.setItem(ACCOUNTS_KEY, JSON.stringify(a));
function loadSession() {
  try {
    const s = JSON.parse(localStorage.getItem(SESSION_KEY) || sessionStorage.getItem(SESSION_KEY) || "null");
    if (s && s.expires > Date.now()) return s;
  } catch {}
  return null;
}
function saveSession(userId, remember) {
  const s = { userId, remember, expires: Date.now() + (remember ? 30 : 1) * 24 * 3600 * 1000 };
  (remember ? localStorage : sessionStorage).setItem(SESSION_KEY, JSON.stringify(s));
  (remember ? sessionStorage : localStorage).removeItem(SESSION_KEY);
}
const clearSession = () => { localStorage.removeItem(SESSION_KEY); sessionStorage.removeItem(SESSION_KEY); };
const currentUser = () => {
  const s = loadSession();
  return s ? loadAccounts().find(a => a.id === s.userId) || null : null;
};
function updateUser(mutator) {
  const accounts = loadAccounts(), s = loadSession();
  const u = accounts.find(a => a.id === s?.userId);
  if (!u) return null;
  mutator(u);
  saveAccounts(accounts);
  return u;
}

/* ---------- password hashing ---------- */
const randomToken = n => [...crypto.getRandomValues(new Uint8Array(n))].map(b => b.toString(16).padStart(2, "0")).join("");
async function hashPassword(password, salt) {
  const text = salt + ":" + password;
  if (crypto.subtle?.digest) {
    const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
    return [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, "0")).join("");
  }
  // Fallback for environments without WebCrypto (still never plaintext).
  let h1 = 0x811c9dc5, h2 = 0x01000193;
  for (let round = 0; round < 4096; round++)
    for (let i = 0; i < text.length; i++) {
      h1 = Math.imul(h1 ^ text.charCodeAt(i), 0x01000193) >>> 0;
      h2 = Math.imul(h2 + text.charCodeAt(i) + round, 0x85ebca6b) >>> 0;
    }
  return h1.toString(16).padStart(8, "0") + h2.toString(16).padStart(8, "0");
}

/* ---------- toasts ---------- */
function toast(message) {
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = message;
  $("toasts").appendChild(el);
  requestAnimationFrame(() => el.classList.add("show"));
  setTimeout(() => { el.classList.remove("show"); setTimeout(() => el.remove(), 300); }, 3400);
}

/* ---------- auth modal ---------- */
let mode = "signin"; // signin | signup | forgot | reset
let resetEmail = null, resetCode = null, pendingAction = null, lastFocus = null;

function setMode(next) {
  mode = next;
  const titles = {
    signin: ["Sign in", "Save scenarios, watch suppliers and pick up where you left off.", "Sign in"],
    signup: ["Create your account", "One account for saved scenarios, watchlists and preferences.", "Create account"],
    forgot: ["Reset your password", "Enter your account email and we will generate a reset code.", "Send reset code"],
    reset: ["Choose a new password", "Enter the reset code and a new password.", "Reset password"],
  };
  const [title, sub, submit] = titles[mode];
  $("auth-title").textContent = title;
  $("auth-sub").textContent = sub;
  $("auth-submit").textContent = submit;
  $("tab-signin").setAttribute("aria-selected", mode === "signin");
  $("tab-signup").setAttribute("aria-selected", mode === "signup");
  $("field-name").hidden = mode !== "signup";
  $("field-password").hidden = mode === "forgot";
  $("field-code").hidden = mode !== "reset";
  $("auth-row").hidden = mode !== "signin";
  $("auth-password").autocomplete = mode === "signin" ? "current-password" : "new-password";
  $("auth-password").placeholder = mode === "signin" ? "Your password" : "At least 8 characters";
  clearErrors();
}
function clearErrors() {
  for (const id of ["err-name", "err-email", "err-password", "err-code", "auth-error"]) $(id).textContent = "";
  $("auth-note").textContent = "";
  for (const id of ["auth-name", "auth-email", "auth-password", "auth-code"]) $(id).removeAttribute("aria-invalid");
}
function fieldError(inputId, errId, message) {
  $(errId).textContent = message;
  $(inputId).setAttribute("aria-invalid", "true");
  $(inputId).focus();
  return false;
}
function openAuth(nextMode = "signin", action = null) {
  pendingAction = action;
  lastFocus = document.activeElement;
  setMode(nextMode);
  $("auth-backdrop").hidden = false;
  document.body.classList.add("modal-open");
  setTimeout(() => $(mode === "signup" ? "auth-name" : "auth-email").focus(), 30);
}
function closeAuth() {
  $("auth-backdrop").hidden = true;
  document.body.classList.remove("modal-open");
  $("auth-password").value = "";
  lastFocus?.focus?.();
}
const validEmail = v => /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v);

async function handleAuthSubmit(e) {
  e.preventDefault();
  clearErrors();
  const name = $("auth-name").value.trim();
  const email = $("auth-email").value.trim().toLowerCase();
  const password = $("auth-password").value;
  const accounts = loadAccounts();
  const existing = accounts.find(a => a.email === email);

  if (mode === "signup") {
    if (name.length < 2) return fieldError("auth-name", "err-name", "Enter your name.");
    if (!validEmail(email)) return fieldError("auth-email", "err-email", "Enter a valid email address.");
    if (existing) return fieldError("auth-email", "err-email", "An account with this email already exists. Sign in instead.");
    if (password.length < 8) return fieldError("auth-password", "err-password", "Use at least 8 characters.");
    const salt = randomToken(16);
    const user = {
      id: "u_" + randomToken(8), name, email, salt,
      passHash: await hashPassword(password, salt),
      color: COLORS[accounts.length % COLORS.length],
      createdAt: new Date().toISOString(),
      watchlist: [], scenarios: [],
      prefs: { digest: true, publicWatchlist: false, compact: false, reduceMotion: false, confirmDelete: true },
    };
    accounts.push(user);
    saveAccounts(accounts);
    saveSession(user.id, true);
    finishAuth(`Welcome, ${name.split(" ")[0]}. Your account is ready.`);
    return;
  }
  if (mode === "signin") {
    if (!validEmail(email)) return fieldError("auth-email", "err-email", "Enter a valid email address.");
    if (!password) return fieldError("auth-password", "err-password", "Enter your password.");
    if (!existing || (await hashPassword(password, existing.salt)) !== existing.passHash) {
      $("auth-error").textContent = "Email or password is incorrect.";
      $("auth-password").setAttribute("aria-invalid", "true");
      return;
    }
    saveSession(existing.id, $("auth-remember").checked);
    finishAuth(`Welcome back, ${existing.name.split(" ")[0]}.`);
    return;
  }
  if (mode === "forgot") {
    if (!validEmail(email)) return fieldError("auth-email", "err-email", "Enter a valid email address.");
    if (!existing) {
      $("auth-error").textContent = "No account uses that email in this browser.";
      return;
    }
    resetEmail = email;
    resetCode = String(Math.floor(100000 + Math.random() * 900000));
    setMode("reset");
    $("auth-email").value = email;
    $("auth-note").textContent = `Demo reset code (no email server yet): ${resetCode}`;
    $("auth-code").focus();
    return;
  }
  if (mode === "reset") {
    if ($("auth-code").value.trim() !== resetCode)
      return fieldError("auth-code", "err-code", "That code does not match. Check it and try again.");
    if (password.length < 8) return fieldError("auth-password", "err-password", "Use at least 8 characters.");
    const salt = randomToken(16);
    existing.salt = salt;
    existing.passHash = await hashPassword(password, salt);
    saveAccounts(accounts);
    saveSession(existing.id, true);
    resetCode = null;
    finishAuth("Password updated. You are signed in.");
  }
}
function finishAuth(message) {
  closeAuth();
  renderAll();
  toast(message);
  if (pendingAction) { const a = pendingAction; pendingAction = null; a(); }
}
async function demoAccount() {
  const accounts = loadAccounts();
  let user = accounts.find(a => a.email === "demo@shockwave.local");
  if (!user) {
    const salt = randomToken(16);
    user = {
      id: "u_" + randomToken(8), name: "Demo Analyst", email: "demo@shockwave.local", salt,
      passHash: await hashPassword("demo-password", salt), color: COLORS[0],
      createdAt: new Date().toISOString(), watchlist: [], scenarios: [],
      prefs: { digest: true, publicWatchlist: false, compact: false, reduceMotion: false, confirmDelete: true },
    };
    accounts.push(user);
    saveAccounts(accounts);
  }
  saveSession(user.id, true);
  finishAuth("Signed in to the demo account.");
}

/* ---------- nav / avatar menu ---------- */
const initials = name => name.split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0].toUpperCase()).join("") || "?";
function renderNav() {
  const user = currentUser(), el = $("nav-auth");
  $("footer-signin").textContent = user ? "Sign out" : "Sign in";
  if (!user) {
    el.innerHTML = `<button type="button" class="nav-signin" id="nav-signin">Sign in</button>`;
    $("nav-signin").onclick = () => openAuth("signin");
    return;
  }
  el.innerHTML = `
    <button type="button" class="avatar" id="avatar-button" aria-haspopup="menu" aria-expanded="false"
      style="background:${esc(user.color)}" aria-label="Account menu for ${esc(user.name)}">${esc(initials(user.name))}</button>
    <div class="avatar-menu" id="avatar-menu" role="menu" hidden>
      <p class="menu-head"><strong>${esc(user.name)}</strong><span>${esc(user.email)}</span></p>
      <a role="menuitem" href="#profile" data-menu="profile">Profile</a>
      <a role="menuitem" href="#profile" data-menu="scenarios">Saved scenarios <span class="menu-count">${user.scenarios.length}</span></a>
      <a role="menuitem" href="#profile" data-menu="watchlist">Watchlist <span class="menu-count">${user.watchlist.length}</span></a>
      <a role="menuitem" href="#profile" data-menu="settings">Settings</a>
      <button type="button" role="menuitem" id="menu-signout">Sign out</button>
    </div>`;
  const btn = $("avatar-button"), menu = $("avatar-menu");
  btn.onclick = e => {
    e.stopPropagation();
    const open = menu.hidden;
    menu.hidden = !open;
    btn.setAttribute("aria-expanded", open);
  };
  menu.addEventListener("click", e => {
    menu.hidden = true;
    btn.setAttribute("aria-expanded", "false");
    const target = e.target.closest("[data-menu]")?.dataset.menu;
    if (target) setTimeout(() => document.getElementById("profile-" + target)?.scrollIntoView({ block: "start" }), 60);
  });
  $("menu-signout").onclick = signOut;
}
document.addEventListener("click", e => {
  const menu = $("avatar-menu");
  if (menu && !menu.hidden && !e.target.closest(".nav-auth")) {
    menu.hidden = true;
    $("avatar-button")?.setAttribute("aria-expanded", "false");
  }
});
document.addEventListener("keydown", e => {
  if (e.key !== "Escape") return;
  if (!$("auth-backdrop").hidden) closeAuth();
  const menu = $("avatar-menu");
  if (menu && !menu.hidden) { menu.hidden = true; $("avatar-button")?.focus(); }
});
function signOut() {
  clearSession();
  renderAll();
  toast("Signed out. Your saved work stays in this browser.");
}

/* ---------- watchlist + scenarios ---------- */
function requireUser(action) {
  if (currentUser()) { action(); return; }
  openAuth("signin", action);
  toast("Sign in to save this to your account.");
}
function toggleWatch(k) {
  requireUser(() => {
    let added = false;
    updateUser(u => {
      const i = u.watchlist.findIndex(w => w.k === k);
      if (i >= 0) u.watchlist.splice(i, 1);
      else { u.watchlist.unshift({ k, addedAt: new Date().toISOString() }); added = true; }
    });
    renderAll();
    toast(added ? `${companyName(k)} added to your watchlist.` : `${companyName(k)} removed from your watchlist.`);
  });
}
function saveScenario() {
  requireUser(() => {
    const sc = UI().getScenario();
    const name = sc.label.charAt(0).toUpperCase() + sc.label.slice(1);
    updateUser(u => {
      u.scenarios.unshift({
        id: "s_" + randomToken(6), name, cos: sc.cos, size: sc.size,
        kind: sc.kind, len: sc.len, mood: sc.mood, headline: sc.headline,
        createdAt: new Date().toISOString(),
      });
    });
    renderAll();
    toast("Scenario saved to your profile.");
  });
}
const isWatching = k => !!currentUser()?.watchlist.some(w => w.k === k);

/* ---------- profile ---------- */
const fmtDate = iso => new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
function renderProfile() {
  const user = currentUser(), section = $("profile"), root = $("profile-root");
  section.hidden = !user;
  if (!user) { root.innerHTML = ""; return; }
  const p = user.prefs;
  root.innerHTML = `
  <div class="section-head">
    <p class="eyebrow">Your account</p>
    <h2 id="profile-profile">Profile</h2>
  </div>
  <div class="profile-head">
    <span class="avatar avatar-large" style="background:${esc(user.color)}" aria-hidden="true">${esc(initials(user.name))}</span>
    <div>
      <p class="profile-name">${esc(user.name)}</p>
      <p class="note">${esc(user.email)} · Member since ${fmtDate(user.createdAt)} · ${user.scenarios.length} saved ${user.scenarios.length === 1 ? "scenario" : "scenarios"} · Watching ${user.watchlist.length} ${user.watchlist.length === 1 ? "company" : "companies"}</p>
    </div>
    <button type="button" class="btn btn-quiet btn-small" id="profile-signout">Sign out</button>
  </div>

  <div class="cols even profile-grid">
    <div class="module card">
      <h3>Edit profile</h3>
      <form id="edit-profile" novalidate>
        <label class="field"><span>Full name</span>
          <input id="edit-name" type="text" autocomplete="name" value="${esc(user.name)}">
          <span class="field-error" id="err-edit-name" role="alert"></span></label>
        <label class="field"><span>Email</span>
          <input id="edit-email" type="email" autocomplete="email" value="${esc(user.email)}">
          <span class="field-error" id="err-edit-email" role="alert"></span></label>
        <div class="field"><span>Avatar colour</span>
          <div class="swatches" role="radiogroup" aria-label="Avatar colour">
            ${COLORS.map(c => `<button type="button" class="swatch" role="radio" aria-checked="${c === user.color}" data-color="${c}" style="background:${c}" aria-label="Avatar colour ${c}"></button>`).join("")}
          </div></div>
        <button class="btn btn-primary btn-small" type="submit">Save changes</button>
      </form>
    </div>

    <div class="module card" id="profile-watchlist">
      <h3>Watchlist</h3>
      ${user.watchlist.length ? `<ul class="item-list">${user.watchlist.map(w => `
        <li>
          <div><strong>${esc(companyName(w.k))}</strong><span class="note"> · ${esc(w.k)} · added ${fmtDate(w.addedAt)}</span></div>
          <div class="item-actions">
            <button type="button" class="link-button" data-shock="${esc(w.k)}">Shock it</button>
            <button type="button" class="link-button danger" data-unwatch="${esc(w.k)}">Remove</button>
          </div>
        </li>`).join("")}</ul>`
      : `<p class="note">Nothing here yet. Use “Watch” on any company in the model, or watch the customer you are shocking.</p>`}
    </div>

    <div class="module card" id="profile-scenarios">
      <h3>Saved scenarios</h3>
      ${user.scenarios.length ? `<ul class="item-list">${user.scenarios.map(sc => `
        <li>
          <div><strong>${esc(sc.name)}</strong><span class="note block">${esc(sc.headline)}</span>
          <span class="note">Saved ${fmtDate(sc.createdAt)}</span></div>
          <div class="item-actions">
            <button type="button" class="link-button" data-apply="${esc(sc.id)}">Run</button>
            <button type="button" class="link-button danger" data-delete-scenario="${esc(sc.id)}">Delete</button>
          </div>
        </li>`).join("")}</ul>`
      : `<p class="note">No saved scenarios yet. Set a shock above and choose “Save this scenario”.</p>`}
    </div>

    <div class="module card" id="profile-settings">
      <h3>Preferences</h3>
      ${[
        ["digest", "Research digest", "Occasional notes when the data or model changes."],
        ["publicWatchlist", "Public watchlist", "Let other Shockwave readers see what you watch."],
        ["compact", "Compact tables", "Tighter rows in the damage and ranking tables."],
        ["reduceMotion", "Reduce motion", "Turn off animation on this page."],
        ["confirmDelete", "Confirm before deleting", "Ask before removing saved work."],
      ].map(([key, label, hint]) => `
        <label class="toggle-row">
          <span><strong>${label}</strong><span class="note block">${hint}</span></span>
          <input type="checkbox" class="toggle" data-pref="${key}" ${p[key] ? "checked" : ""} aria-label="${label}">
        </label>`).join("")}
    </div>

    <div class="module card">
      <h3>Change password</h3>
      <form id="change-password" novalidate>
        <label class="field"><span>Current password</span>
          <input id="pw-current" type="password" autocomplete="current-password">
          <span class="field-error" id="err-pw-current" role="alert"></span></label>
        <label class="field"><span>New password</span>
          <span class="password-wrap">
            <input id="pw-new" type="password" autocomplete="new-password" placeholder="At least 8 characters">
            <button type="button" class="password-toggle" data-toggle-password="pw-new" aria-label="Show new password">Show</button>
          </span>
          <span class="field-error" id="err-pw-new" role="alert"></span></label>
        <button class="btn btn-primary btn-small" type="submit">Update password</button>
      </form>
    </div>

    <div class="module card danger-zone">
      <h3>Delete account</h3>
      <p class="note">Deletes this account, its watchlist and saved scenarios from this browser. This cannot be undone.</p>
      <div id="delete-zone">
        <button type="button" class="btn btn-danger btn-small" id="delete-account">Delete account</button>
      </div>
    </div>
  </div>`;

  applyPrefs(user);
  $("profile-signout").onclick = signOut;

  let chosenColor = user.color;
  root.querySelectorAll(".swatch").forEach(sw => sw.onclick = () => {
    chosenColor = sw.dataset.color;
    root.querySelectorAll(".swatch").forEach(x => x.setAttribute("aria-checked", x === sw));
    root.querySelector(".avatar-large").style.background = chosenColor;
  });
  $("edit-profile").onsubmit = e => {
    e.preventDefault();
    const name = $("edit-name").value.trim(), email = $("edit-email").value.trim().toLowerCase();
    $("err-edit-name").textContent = ""; $("err-edit-email").textContent = "";
    if (name.length < 2) { $("err-edit-name").textContent = "Enter your name."; return; }
    if (!validEmail(email)) { $("err-edit-email").textContent = "Enter a valid email address."; return; }
    if (loadAccounts().some(a => a.email === email && a.id !== user.id)) {
      $("err-edit-email").textContent = "Another account already uses this email.";
      return;
    }
    updateUser(u => { u.name = name; u.email = email; u.color = chosenColor; });
    renderAll();
    toast("Profile updated.");
  };
  root.querySelectorAll("[data-unwatch]").forEach(b => b.onclick = () => toggleWatch(b.dataset.unwatch));
  root.querySelectorAll("[data-shock]").forEach(b => b.onclick = () => UI().shockCustomer(b.dataset.shock));
  root.querySelectorAll("[data-apply]").forEach(b => b.onclick = () => {
    const sc = currentUser().scenarios.find(x => x.id === b.dataset.apply);
    if (sc) { UI().applyScenario(sc); toast("Scenario loaded in the model."); }
  });
  root.querySelectorAll("[data-delete-scenario]").forEach(b => b.onclick = () => {
    const doDelete = () => {
      updateUser(u => { u.scenarios = u.scenarios.filter(x => x.id !== b.dataset.deleteScenario); });
      renderAll();
      toast("Scenario deleted.");
    };
    if (currentUser().prefs.confirmDelete && b.dataset.armed !== "1") {
      b.dataset.armed = "1"; b.textContent = "Confirm delete?";
      setTimeout(() => { b.dataset.armed = ""; b.textContent = "Delete"; }, 3000);
      return;
    }
    doDelete();
  });
  root.querySelectorAll("[data-pref]").forEach(t => t.onchange = () => {
    updateUser(u => { u.prefs[t.dataset.pref] = t.checked; });
    applyPrefs(currentUser());
    toast("Preference saved.");
  });
  root.querySelectorAll("[data-toggle-password]").forEach(b => b.onclick = () => togglePassword($(b.dataset.togglePassword), b));
  $("change-password").onsubmit = async e => {
    e.preventDefault();
    const cur = $("pw-current").value, next = $("pw-new").value;
    $("err-pw-current").textContent = ""; $("err-pw-new").textContent = "";
    if ((await hashPassword(cur, user.salt)) !== user.passHash) {
      $("err-pw-current").textContent = "Current password is incorrect.";
      return;
    }
    if (next.length < 8) { $("err-pw-new").textContent = "Use at least 8 characters."; return; }
    const salt = randomToken(16), passHash = await hashPassword(next, salt);
    updateUser(u => { u.salt = salt; u.passHash = passHash; });
    e.target.reset();
    toast("Password updated.");
  };
  $("delete-account").onclick = () => {
    $("delete-zone").innerHTML = `
      <p class="note"><strong>Delete ${esc(user.email)}?</strong> Saved scenarios and your watchlist go with it.</p>
      <div class="item-actions">
        <button type="button" class="btn btn-danger btn-small" id="delete-confirm">Yes, delete my account</button>
        <button type="button" class="btn btn-quiet btn-small" id="delete-cancel">Cancel</button>
      </div>`;
    $("delete-cancel").onclick = renderProfile;
    $("delete-confirm").onclick = () => {
      saveAccounts(loadAccounts().filter(a => a.id !== user.id));
      clearSession();
      renderAll();
      toast("Account deleted.");
      window.scrollTo({ top: 0, behavior: "smooth" });
    };
  };
}
function applyPrefs(user) {
  document.body.classList.toggle("compact", !!user?.prefs.compact);
  document.body.classList.toggle("reduce-motion", !!user?.prefs.reduceMotion);
}
function togglePassword(input, button) {
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  button.textContent = show ? "Hide" : "Show";
  button.setAttribute("aria-label", show ? "Hide password" : "Show password");
  input.focus();
}

/* ---------- tool integration ---------- */
function refreshWatchButtons() {
  document.querySelectorAll("[data-watch]").forEach(b => {
    const k = b.dataset.watch, on = isWatching(k);
    b.textContent = on ? `Watching ${companyName(k)}` : `Watch ${companyName(k)}`;
    b.setAttribute("aria-pressed", on);
  });
  const sc = UI()?.getScenario();
  if (sc) {
    const label = sc.cos.map(companyName).join(" + ");
    const allWatched = sc.cos.every(isWatching);
    $("watch-customer").textContent = allWatched ? `Watching ${label}` : `Watch ${label}`;
    $("watch-customer").setAttribute("aria-pressed", allWatched);
  }
}
function renderAll() {
  renderNav();
  renderProfile();
  refreshWatchButtons();
}

/* ---------- wiring ---------- */
$("auth-form").addEventListener("submit", handleAuthSubmit);
$("auth-close").onclick = closeAuth;
$("auth-backdrop").addEventListener("click", e => { if (e.target === $("auth-backdrop")) closeAuth(); });
$("tab-signin").onclick = () => setMode("signin");
$("tab-signup").onclick = () => setMode("signup");
$("forgot-link").onclick = () => { setMode("forgot"); $("auth-email").focus(); };
$("password-toggle").onclick = () => togglePassword($("auth-password"), $("password-toggle"));
$("demo-account").onclick = demoAccount;
$("save-scenario").onclick = saveScenario;
$("watch-customer").onclick = () => {
  const sc = UI().getScenario();
  requireUser(() => {
    let added = 0;
    updateUser(u => {
      for (const k of sc.cos)
        if (!u.watchlist.some(w => w.k === k)) { u.watchlist.unshift({ k, addedAt: new Date().toISOString() }); added++; }
    });
    renderAll();
    toast(added ? `${sc.cos.map(companyName).join(", ")} added to your watchlist.` : "Already on your watchlist.");
  });
};
document.addEventListener("click", e => {
  const k = e.target.closest("[data-watch]")?.dataset.watch;
  if (k) toggleWatch(k);
});
$("footer-signin").onclick = e => {
  e.preventDefault();
  if (currentUser()) signOut(); else openAuth("signin");
};
$("footer-profile").onclick = e => {
  if (!currentUser()) { e.preventDefault(); openAuth("signin", () => $("profile").scrollIntoView()); }
};
// Keep watch labels in sync when the model redraws the detail panel.
new MutationObserver(() => refreshWatchButtons()).observe($("detail"), { childList: true });
for (const id of ["who", "kind", "len", "mood"]) $(id).addEventListener("change", () => setTimeout(refreshWatchButtons, 0));
$("presets").addEventListener("click", () => setTimeout(refreshWatchButtons, 0));

renderAll();
window.ShockwaveAccount = { currentUser, openAuth, toast, toggleWatch, saveScenario };
}
