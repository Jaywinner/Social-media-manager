/* Freelance Agent — single-page control room. */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const PAGES = {
  home: ["Control room", "Home"],
  accounts: ["Your channels", "Accounts"],
  studio: ["Make something", "Studio"],
  jobs: ["Find work", "Jobs"],
  inbox: ["Stay on top", "Inbox"],
  clients: ["Who you work with", "Clients"],
  tasks: ["Human in the loop", "Tasks"],
  profile: ["The human behind the agent", "Profile"],
  settings: ["Plumbing", "Settings"],
};

const state = { data: null, page: "home", vnc: null, pollTimer: null, lastDesign: null };

/* ------------------------------------------------------------------ api */
async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
  }
  const res = await fetch(path, init);
  const ct = res.headers.get("content-type") || "";
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = j.detail || j.error || j.message || msg; } catch (e) {}
    throw new Error(msg);
  }
  return ct.includes("application/json") ? res.json() : res.text();
}

/* ------------------------------------------------------------------ ui bits */
function toast(msg, type = "info") {
  const el = document.createElement("div");
  el.className = `toast toast-${type}`;
  el.textContent = msg;
  $("#toasts").appendChild(el);
  setTimeout(() => { el.style.opacity = "0"; el.style.transform = "translateX(20px)"; el.style.transition = "0.3s"; }, 4200);
  setTimeout(() => el.remove(), 4700);
}

function openModal(html, { wide = false } = {}) {
  $("#modal-root").innerHTML = `<div class="modal-backdrop" data-action="close-modal"><div class="modal ${wide ? "wide" : ""}" onclick="event.stopPropagation()">${html}</div></div>`;
}
function closeModal() { $("#modal-root").innerHTML = ""; }

function confetti() {
  const canvas = $("#confetti");
  const ctx = canvas.getContext("2d");
  canvas.width = innerWidth; canvas.height = innerHeight;
  const colors = ["#7c5cff", "#00e0ff", "#ffd166", "#ff5c8a", "#3ddc97"];
  const parts = Array.from({ length: 140 }, () => ({
    x: innerWidth / 2 + (Math.random() - 0.5) * 200,
    y: innerHeight / 2 + (Math.random() - 0.5) * 120,
    vx: (Math.random() - 0.5) * 12,
    vy: Math.random() * -12 - 3,
    size: 4 + Math.random() * 6,
    color: colors[(Math.random() * colors.length) | 0],
    rot: Math.random() * Math.PI,
    vr: (Math.random() - 0.5) * 0.3,
    life: 90 + Math.random() * 40,
  }));
  let frame = 0;
  function tick() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    parts.forEach((p) => {
      p.vy += 0.35; p.x += p.vx; p.y += p.vy; p.rot += p.vr; p.life -= 1;
      ctx.save(); ctx.translate(p.x, p.y); ctx.rotate(p.rot); ctx.fillStyle = p.color;
      ctx.fillRect(-p.size / 2, -p.size / 2, p.size, p.size * 0.6); ctx.restore();
    });
    frame += 1;
    if (frame < 160) requestAnimationFrame(tick); else ctx.clearRect(0, 0, canvas.width, canvas.height);
  }
  tick();
}

/* ------------------------------------------------------------------ data */
async function loadState() {
  state.data = await api("/api/state");
  state.vnc = await api("/api/vnc").catch(() => ({ enabled: false }));
  renderChrome();
  renderOnboarding();
  renderPage();
}

function connectedAccounts() {
  return (state.data?.accounts || []).filter((a) => a.connected);
}

function workspace() {
  const id = state.data?.workspace_id;
  return (state.data?.engagements || []).find((e) => e.id === id) || (state.data?.engagements || [])[0];
}

function accountFor(platform, engagementId) {
  return (state.data?.accounts || []).find((a) => a.platform === platform && a.engagement_id === engagementId);
}

/* ------------------------------------------------------------------ chrome */
function renderChrome() {
  const d = state.data;
  const [eyebrow, title] = PAGES[state.page] || PAGES.home;
  $("#page-eyebrow").textContent = eyebrow;
  $("#page-title").textContent = title;
  $$(".nav-item").forEach((el) => el.classList.toggle("active", el.dataset.page === state.page));
  const open = d.counts.human_tasks_open || 0;
  const badge = $("#nav-task-badge");
  badge.hidden = open === 0; badge.textContent = open;
  $("#pill-accounts").textContent = `${connectedAccounts().length} accounts`;
  $("#pill-tasks").textContent = `${open} task${open === 1 ? "" : "s"}`;
  const llm = d.settings_status.llm;
  $("#llm-dot").className = `status-dot ${llm ? "on" : "off"}`;
  $("#llm-label").textContent = llm ? "Model connected" : "Model key missing";
  $("#foot-sub").textContent = d.settings_status.on_render ? "Render · live" : "Live mode";
}

function navigate(page) {
  state.page = page;
  document.querySelector(".sidebar")?.classList.remove("open");
  renderChrome();
  renderPage();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function renderPage() {
  const view = $("#view");
  const fn = { home: renderHome, accounts: renderAccounts, studio: renderStudio, jobs: renderJobs, inbox: renderInbox, clients: renderClients, tasks: renderTasks, profile: renderProfile, settings: renderSettings }[state.page];
  view.innerHTML = fn ? fn() : renderHome();
}

/* ------------------------------------------------------------------ onboarding */
function renderOnboarding() {
  const box = $("#onboarding");
  if (state.data.onboarding?.complete) { box.innerHTML = ""; return; }
  const p = state.data.profile || {};
  const llm = !!state.data.settings_status?.llm;
  const accounts = (state.data.accounts || []).length;
  const profileDone = !!(p.name && p.email && !/@example\.com$/i.test(p.email) && !/^maya\b/i.test(p.name));
  const missing = [];
  const buttons = [];
  if (!profileDone) {
    missing.push("your real profile details");
    buttons.push(`<button class="btn btn-ghost" data-action="navigate" data-page="profile">1 · Profile</button>`);
  }
  if (!llm) {
    missing.push("a model key");
    buttons.push(`<button class="btn btn-ghost" data-action="navigate" data-page="settings">2 · Model key</button>`);
  }
  if (!accounts) {
    missing.push("your first account");
    buttons.push(`<button class="btn btn-primary" data-action="navigate" data-page="accounts">3 · Connect account</button>`);
  }
  if (!missing.length) { box.innerHTML = ""; return; }
  box.innerHTML = `
    <div class="onboard">
      <div>
        <div class="onboard-title">👋 A couple of things to finish</div>
        <div class="onboard-sub">Still needed: ${esc(missing.join(", "))}. Everything else is real — no demo jobs or accounts.</div>
      </div>
      <div class="toolbar">
        ${buttons.join("")}
        <button class="btn btn-ghost" data-action="dismiss-onboarding">Dismiss</button>
      </div>
    </div>`;
}

/* ------------------------------------------------------------------ home */
function taskCard(t, compact = false) {
  const ico = { approval: "✅", login_handoff: "🔐", manual_apply: "📨", missing_info: "❓", ads_setup: "📣", captcha: "🤖", review: "👀" }[t.kind] || "⚡";
  return `<div class="task ${t.priority === "high" ? "task-urgent" : ""}">
    <div class="task-ico">${ico}</div>
    <div class="task-main">
      <div class="task-title">${esc(t.title)}</div>
      <div class="task-detail">${esc(t.detail || "")}</div>
      ${compact ? "" : `<div class="task-actions">
        <button class="btn btn-sm btn-success" data-action="resolve-task" data-id="${t.id}" data-decision="approve">Approve</button>
        <button class="btn btn-sm btn-ghost" data-action="resolve-task" data-id="${t.id}" data-decision="reject">Dismiss</button>
        ${t.kind === "login_handoff" ? `<button class="btn btn-sm btn-primary" data-action="navigate" data-page="accounts">Connect</button>` : ""}
        ${t.kind === "ads_setup" && t.payload?.url ? `<a class="btn btn-sm" href="${esc(t.payload.url)}" target="_blank" rel="noopener">Open Ads Manager</a>` : ""}
      </div>`}
    </div>
  </div>`;
}

function renderHome() {
  const d = state.data;
  const name = (d.profile?.name || "there").split(" ")[0];
  const headline = (d.profile?.headline || "Your social media manager is ready").replace(/[.!?]+$/, "");
  const stats = [
    ["Jobs found", d.counts.jobs, "💼"],
    ["Applications", d.counts.applications, "📨"],
    ["Needs you", d.counts.human_tasks_open, "⚡"],
    ["Connected", connectedAccounts().length, "🔗"],
  ];
  const tasks = d.tasks.slice(0, 5);
  const accounts = connectedAccounts();
  const posts = (d.posts || []).slice(0, 5);
  return `
  <section class="hero">
    <div class="eyebrow">Live workspace</div>
    <h2 class="hero-title">Hey ${esc(name)} — let's grow something today.</h2>
    <p class="hero-sub">${esc(headline)}. I can find work, tailor your CV, run your channels, design posts and keep the humans in the loop.</p>
    <div class="hero-actions">
      <button class="btn btn-primary" data-action="navigate" data-page="accounts">🔐 Connect an account</button>
      <button class="btn" data-action="navigate" data-page="studio">🎨 Create a design</button>
      <button class="btn btn-ghost" data-action="run-workflow" data-workflow="daily">✦ Run daily routine</button>
    </div>
  </section>

  <div class="grid grid-4">
    ${stats.map(([label, value, icon]) => `<div class="card stat"><div class="stat-icon">${icon}</div><div class="stat-value">${value}</div><div class="stat-label">${label}</div></div>`).join("")}
  </div>

  <div class="grid grid-2">
    <div class="card">
      <div class="card-head"><div><div class="card-title">Needs your attention</div><div class="card-sub">Approvals and login hand-offs</div></div><button class="btn btn-sm btn-ghost" data-action="navigate" data-page="tasks">All tasks</button></div>
      <div class="list">${tasks.length ? tasks.map((t) => taskCard(t, true)).join("") : `<div class="empty">Nothing waiting on you. The agent is free to work. ✨</div>`}</div>
    </div>
    <div class="card">
      <div class="card-head"><div><div class="card-title">Your channels</div><div class="card-sub">Real sessions, managed for you</div></div><button class="btn btn-sm btn-ghost" data-action="navigate" data-page="accounts">Manage</button></div>
      ${accounts.length ? `<div class="chips">${accounts.map((a) => `<span class="chip"><span class="dot on"></span>${esc(platformLabel(a.platform))}${a.handle ? " · " + esc(a.handle) : ""}</span>`).join("")}</div>` : `<div class="empty">No accounts connected yet. <button class="btn btn-sm btn-primary" data-action="navigate" data-page="accounts">Connect one</button></div>`}
      <div class="divider"></div>
      <div class="card-sub">Recent publishing</div>
      <div class="list">${posts.length ? posts.map((p) => `<div class="list-item"><div class="list-main"><div class="list-title">${esc(platformLabel(p.platform))} · ${esc(p.status)}</div><div class="list-meta">${esc(p.posted_at || p.created_at || "")}</div></div></div>`).join("") : `<div class="empty">No posts yet.</div>`}</div>
    </div>
  </div>`;
}

function platformLabel(key) {
  return state.data?.platforms?.[key]?.label || key;
}

/* ------------------------------------------------------------------ accounts */
function renderAccounts() {
  const d = state.data;
  const ws = workspace();
  const platforms = Object.entries(d.platforms || {});
  return `
  <div class="card">
    <div class="card-head">
      <div><div class="card-title">Connect your real accounts</div><div class="card-sub">Click login, sign in yourself in the live browser, and the agent keeps the session. No passwords, no API keys.</div></div>
      <button class="btn btn-primary" data-action="connect-platform">＋ Connect account</button>
    </div>
    <div class="platform-grid">
      ${platforms.map(([key, p]) => {
        const acct = accountFor(key, ws?.id);
        const on = acct?.connected;
        return `<div class="platform-card" style="--pcolor:${esc(p.color || "#7c5cff")}">
          <div class="platform-top">
            <div class="platform-glyph">${esc(p.glyph || key[0])}</div>
            <div><div class="platform-name">${esc(p.label || key)}</div>
              <div class="platform-status"><span class="dot ${on ? "on" : "off"}"></span>${on ? esc(acct.handle || "connected") : "not connected"}</div></div>
          </div>
          <div class="platform-actions">
            ${on
              ? `<button class="btn btn-sm" data-action="test-account" data-platform="${key}" data-engagement="${ws?.id || ""}">Test</button>
                 <button class="btn btn-sm btn-ghost" data-action="open-composer" data-platform="${key}" data-engagement="${ws?.id || ""}">Open composer</button>
                 <button class="btn btn-sm btn-danger" data-action="disconnect-account" data-platform="${key}" data-engagement="${ws?.id || ""}">Disconnect</button>`
              : `<button class="btn btn-sm btn-primary" data-action="connect-platform" data-platform="${key}">🔐 Login</button>`}
          </div>
        </div>`;
      }).join("")}
    </div>
  </div>
  <div class="card">
    <div class="card-head"><div><div class="card-title">How the login works</div><div class="card-sub">You stay in control of every credential.</div></div></div>
    <div class="grid grid-3">
      <div class="list-item"><div class="list-main"><div class="list-title">1 · Click Login</div><div class="list-meta">A real Chromium window opens on the server, streamed to this page.</div></div></div>
      <div class="list-item"><div class="list-main"><div class="list-title">2 · Sign in yourself</div><div class="list-meta">Password, 2FA, CAPTCHA — all yours. The agent never sees them.</div></div></div>
      <div class="list-item"><div class="list-main"><div class="list-title">3 · Session captured</div><div class="list-meta">We save the browser session and reuse it to post, comment and report.</div></div></div>
    </div>
  </div>`;
}

function openConnectModal(platform) {
  const d = state.data;
  const platforms = Object.entries(d.platforms || {});
  const engs = d.engagements || [];
  const selected = platform || "linkedin";
  openModal(`
    <div class="modal-head">
      <div><div class="modal-title">Connect an account</div><div class="modal-sub">Pick a channel, then log in yourself in the live browser.</div></div>
      <button class="modal-close" data-action="close-modal">✕</button>
    </div>
    <div class="modal-body">
      <div class="platform-grid" style="grid-template-columns:repeat(auto-fill,minmax(150px,1fr))">
        ${platforms.map(([key, p]) => `<button class="platform-card ${key === selected ? "selected" : ""}" data-action="pick-platform" data-platform="${key}" style="--pcolor:${esc(p.color || "#7c5cff")};text-align:left;cursor:pointer;${key === selected ? "border-color:var(--primary)" : ""}">
          <div class="platform-top" style="margin:0"><div class="platform-glyph">${esc(p.glyph || key[0])}</div><div><div class="platform-name">${esc(p.label || key)}</div></div></div>
        </button>`).join("")}
      </div>
      <form class="form" data-form="start-login" style="margin-top:18px">
        <input type="hidden" name="platform" id="connect-platform" value="${esc(selected)}" />
        <div class="field"><label>Client / workspace</label>
          <select name="engagement_id">${engs.map((e) => `<option value="${e.id}" ${e.id === d.workspace_id ? "selected" : ""}>${esc(e.company)}</option>`).join("")}</select>
        </div>
        <div class="form-actions"><button class="btn btn-primary" type="submit">🔐 Start live login</button></div>
      </form>
      <div class="divider"></div>
      <details>
        <summary class="muted" style="cursor:pointer;font-size:13px">Advanced: paste a Playwright storage_state JSON</summary>
        <form class="form" data-form="upload-session" style="margin-top:12px">
          <input type="hidden" name="platform" id="upload-platform" value="${esc(selected)}" />
          <div class="field"><label>Client / workspace</label>
            <select name="engagement_id">${engs.map((e) => `<option value="${e.id}" ${e.id === d.workspace_id ? "selected" : ""}>${esc(e.company)}</option>`).join("")}</select>
          </div>
          <div class="field"><label>storage_state JSON</label><textarea name="storage_state" rows="6" placeholder='{"cookies": [...], "origins": [...]}'></textarea></div>
          <div class="form-actions"><button class="btn btn-ghost" type="submit">Upload session</button></div>
        </form>
      </details>
    </div>`, { wide: true });
}

function pickPlatform(platform) {
  const a = $("#connect-platform"); if (a) a.value = platform;
  const b = $("#upload-platform"); if (b) b.value = platform;
  $$("[data-action='pick-platform']").forEach((el) => el.style.borderColor = el.dataset.platform === platform ? "var(--primary)" : "");
}

function showLiveSession(sessionId, platform, engagementId, mode) {
  const vnc = state.vnc && state.vnc.enabled;
  const viewer = vnc
    ? `<iframe src="${esc(state.vnc.viewer_url)}" allow="clipboard-read; clipboard-write"></iframe>`
    : `<img id="live-img" src="/api/accounts/session/${sessionId}/frame?t=${Date.now()}" />`;
  const isComposer = mode === "composer";
  openModal(`
    <div class="modal-head">
      <div><div class="modal-title">${isComposer ? "Composer" : "Live login"} · ${esc(platformLabel(platform))}</div>
      <div class="modal-sub">${isComposer ? "Review the pre-filled post in the browser. Click Post yourself, then press Done." : "Sign in in the browser below. This closes automatically when you're in."}</div></div>
      <button class="modal-close" data-action="close-session" data-id="${sessionId}">✕</button>
    </div>
    <div class="modal-body">
      <div class="live-view">
        <div class="live-frame">${viewer}</div>
        <div class="live-status"><span class="pulse"></span><span id="live-status-text">Starting browser…</span></div>
        <div class="live-actions">
          ${isComposer
            ? `<button class="btn btn-success" data-action="close-session" data-id="${sessionId}">Done</button>`
            : `<button class="btn btn-success" data-action="capture-login" data-id="${sessionId}">I'm logged in</button>
               <button class="btn btn-ghost" data-action="cancel-login" data-id="${sessionId}">Cancel</button>`}
          ${vnc ? "" : `<span class="faint" style="font-size:12px">Live view unavailable — using screenshots. The browser still works; use “I'm logged in” when done.</span>`}
        </div>
      </div>
    </div>`, { wide: true });
  pollSession(sessionId, platform, engagementId, mode);
}

function pollSession(sessionId, platform, engagementId, mode) {
  clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    let s;
    try { s = await api(`/api/accounts/session/${sessionId}`); } catch (e) { clearInterval(state.pollTimer); return; }
    const label = $("#live-status-text");
    if (label) label.textContent = `${s.state}${s.message ? " · " + s.message : ""}`;
    const img = $("#live-img");
    if (img) img.src = `/api/accounts/session/${sessionId}/frame?t=${Date.now()}`;
    if (s.state === "connected" && mode === "login") {
      clearInterval(state.pollTimer);
      try {
        await api("/api/accounts/connect", { method: "POST", body: { platform, engagement_id: engagementId, session_id: sessionId } });
        confetti(); toast("Account connected — session saved.", "success");
        closeModal(); loadState();
      } catch (e) { toast(e.message, "error"); }
    } else if (["failed", "timeout"].includes(s.state)) {
      clearInterval(state.pollTimer);
      toast(s.message || "Session ended", "error");
    } else if (s.state === "closed" && mode === "login") {
      clearInterval(state.pollTimer);
    }
  }, 1500);
}

async function testAccount(platform, engagementId) {
  const r = await api("/api/accounts/test", { method: "POST", body: { platform, engagement_id: engagementId } });
  if (r.ok) { toast(`Session valid${r.handle ? " as " + r.handle : ""}`, "success"); confetti(); }
  else toast(r.error || r.status || "Session invalid", "error");
  loadState();
}

function openComposerModal(platform, engagementId, caption = "", image = "") {
  openModal(`
    <div class="modal-head"><div><div class="modal-title">Open composer · ${esc(platformLabel(platform))}</div><div class="modal-sub">We pre-fill it and open a live browser. You click the final Post.</div></div><button class="modal-close" data-action="close-modal">✕</button></div>
    <div class="modal-body">
      <form class="form" data-form="composer">
        <input type="hidden" name="platform" value="${esc(platform)}" />
        <input type="hidden" name="engagement_id" value="${esc(engagementId)}" />
        <div class="field"><label>Caption</label><textarea name="caption" rows="5">${esc(caption)}</textarea></div>
        <div class="field"><label>Image path (optional)</label><input name="image_path" value="${esc(image)}" placeholder="/data/designs/your-post.png" /></div>
        <div class="form-actions"><button class="btn btn-primary" type="submit">Open live browser</button></div>
      </form>
    </div>`);
}

/* ------------------------------------------------------------------ studio */
function renderStudio() {
  const d = state.data;
  const engs = d.engagements || [];
  const designs = d.designs || [];
  const plans = d.plans || [];
  return `
  <div class="grid grid-2">
    <div class="card">
      <div class="card-head"><div><div class="card-title">Design a post</div><div class="card-sub">Real 1080px graphics, generated locally.</div></div></div>
      <form class="form" data-form="design">
        <div class="row">
          <div class="field"><label>Template</label><select name="template"><option value="announcement">Announcement</option><option value="quote">Quote card</option><option value="stat">Stat card</option><option value="carousel">Carousel slide</option><option value="story">Story</option></select></div>
          <div class="field"><label>Size</label><select name="size"><option value="square">Square 1080×1080</option><option value="portrait">Portrait 1080×1350</option><option value="story">Story 1080×1920</option><option value="landscape">Landscape 1200×628</option></select></div>
        </div>
        <div class="field"><label>Client / brand</label><select name="engagement_id"><option value="">No brand kit</option>${engs.map((e) => `<option value="${e.id}">${esc(e.company)}</option>`).join("")}</select></div>
        <div class="field"><label>Eyebrow</label><input name="eyebrow" placeholder="NEW · THIS WEEK" /></div>
        <div class="field"><label>Headline</label><input name="headline" required placeholder="Your big idea" /></div>
        <div class="field"><label>Subtext</label><textarea name="subtext" rows="2" placeholder="One clear supporting line"></textarea></div>
        <div class="field"><label>CTA</label><input name="cta" placeholder="Book a call" /></div>
        <div class="row">
          <div class="field"><label>Primary</label><input name="primary" value="#6C5CE7" /></div>
          <div class="field"><label>Secondary</label><input name="secondary" value="#00D2FF" /></div>
        </div>
        <div class="row">
          <div class="field"><label>Accent</label><input name="accent" value="#FFE66D" /></div>
          <div class="field"><label>Handle</label><input name="handle" placeholder="@yourbrand" /></div>
        </div>
        <div class="form-actions"><button class="btn btn-primary" type="submit">✨ Generate design</button></div>
      </form>
    </div>
    <div class="card">
      <div class="card-head"><div><div class="card-title">Preview</div><div class="card-sub">Saved to your workspace automatically.</div></div></div>
      <div id="design-preview">${state.lastDesign ? `<img class="design-img" style="border-radius:14px" src="${esc(state.lastDesign.url)}" />` : `<div class="empty">Your generated design will appear here.</div>`}</div>
      <div class="divider"></div>
      <div class="card-sub">Recent designs</div>
      <div class="design-grid" id="design-gallery">
        ${designs.length ? designs.map((x) => `<div class="design-card"><img class="design-img" src="${esc(x.url)}" /><div class="design-meta"><span>${esc(x.template || "design")}</span><span>${esc(x.size || "")}</span></div></div>`).join("") : `<div class="empty">No designs yet.</div>`}
      </div>
    </div>
  </div>

  <div class="card">
    <div class="card-head"><div><div class="card-title">Content calendar</div><div class="card-sub">Plan, preview, then publish or hand off to you.</div></div>
      <button class="btn btn-sm btn-ghost" data-action="plan-modal">＋ Plan a week</button></div>
    ${plans.length ? plans.map((p) => `
      <div class="card" style="background:rgba(255,255,255,0.025)">
        <div class="card-head"><div><div class="card-title">${esc(p.theme || "Content plan")}</div><div class="card-sub">${esc(p.week_start || "")} · ${p.items.length} items · ${esc(p.status)}</div></div>
          <div class="toolbar"><button class="btn btn-sm" data-action="publish-plan" data-id="${p.id}" data-mode="dry_run">Dry run</button>
          <button class="btn btn-sm btn-primary" data-action="publish-plan" data-id="${p.id}" data-mode="real">Publish for real</button></div></div>
        <div class="list">${p.items.map((it) => `
          <div class="plan-item">
            <div class="plan-head"><span class="badge badge-violet">${esc(platformLabel(it.platform))}</span><span class="badge">${esc(it.content_type)}</span><span class="badge ${it.status === "posted" ? "badge-green" : ""}">${esc(it.status)}</span><span class="faint">${esc(it.date)} ${esc(it.time)}</span></div>
            <div class="plan-caption">${esc(it.caption)}</div>
            ${it.hashtags?.length ? `<div class="chips">${it.hashtags.map((h) => `<span class="chip">#${esc(h)}</span>`).join("")}</div>` : ""}
            ${it.error ? `<div class="faint" style="font-size:12px">${esc(it.error)}</div>` : ""}
            <div class="plan-actions">
              ${accountFor(it.platform, p.engagement_id)?.connected ? `<button class="btn btn-sm btn-ghost" data-action="open-composer" data-platform="${esc(it.platform)}" data-engagement="${esc(p.engagement_id)}" data-caption="${esc(it.caption)}" data-image="${esc(it.design_path || it.image_path || "")}">Open composer</button>` : `<span class="tag">connect ${esc(platformLabel(it.platform))} to post</span>`}
            </div>
          </div>`).join("")}</div>
      </div>`).join("") : `<div class="empty">No content planned yet. Plan a week to get started.</div>`}
  </div>`;
}

/* ------------------------------------------------------------------ jobs */
function renderJobs() {
  const rank = (j) => {
    const t = (j.title || "").toLowerCase();
    if (/social media|community manager|content strategist|content lead/.test(t)) return 0;
    if (j.source === "linkedin") return 1;
    if (/content|copywriter|marketing|brand|growth|communications/.test(t)) return 2;
    return 3;
  };
  const jobs = [...(state.data.jobs || [])].sort(
    (a, b) => rank(a) - rank(b) || String(b.found_at || "").localeCompare(String(a.found_at || ""))
  );
  return `
  <div class="card">
    <div class="card-head"><div><div class="card-title">Find freelance work</div><div class="card-sub">Live web search, deduplicated and scored against your skills.</div></div></div>
    <form class="form" data-form="search-jobs">
      <div class="toolbar"><input class="field search" style="padding:11px 12px;border-radius:11px;border:1px solid var(--border);background:rgba(0,0,0,0.28);color:var(--text)" name="queries" placeholder="social media manager remote freelance" />
      <button class="btn btn-primary" type="submit">Search</button></div>
    </form>
  </div>
  <div class="grid grid-2">
    ${jobs.length ? jobs.map((j) => `<div class="card">
      <div class="card-head"><div><div class="card-title">${esc(j.title)}</div><div class="card-sub">${esc(j.company)} · ${esc(j.location || "remote")}</div></div><span class="badge ${j.status === "applied" ? "badge-green" : "badge-violet"}">${esc(j.status)}</span></div>
      <div class="card-body">
        <div class="muted" style="font-size:13px">${esc((j.description || "").slice(0, 220))}</div>
        <div class="chips">
          <span class="chip">${esc(j.source || "web")}</span>
          ${j.salary ? `<span class="chip">${esc(j.salary)}</span>` : ""}
          ${j.remote ? `<span class="chip">remote</span>` : ""}
        </div>
        <div class="toolbar">
          <button class="btn btn-sm" data-action="shortlist-job" data-id="${j.id}">Shortlist</button>
          <button class="btn btn-sm btn-primary" data-action="apply-job" data-id="${j.id}">Tailor CV & apply</button>
          ${j.url ? `<a class="btn btn-sm btn-ghost" href="${esc(j.url)}" target="_blank" rel="noopener">Open</a>` : ""}
        </div>
      </div>
    </div>`).join("") : `<div class="empty">No jobs yet. Run a search to pull live roles.</div>`}
  </div>`;
}

/* ------------------------------------------------------------------ inbox */
function renderInbox() {
  const emails = state.data.emails || [];
  return `
  <div class="card">
    <div class="card-head"><div><div class="card-title">Inbox</div><div class="card-sub">Triage, classify and draft replies. Sending stays behind an approval.</div></div>
      <button class="btn btn-primary" data-action="check-inbox">Check inbox</button></div>
    ${emails.length ? `<div class="list">${emails.map((m) => `<div class="list-item"><div class="list-main"><div class="list-title">${esc(m.subject || "(no subject)")}</div><div class="list-meta">${esc(m.from_addr)} · ${esc(m.classification)}</div>${m.draft_reply ? `<div class="plan-caption" style="margin-top:6px">${esc(m.draft_reply.slice(0, 240))}</div>` : ""}</div><span class="badge ${m.handled ? "badge-green" : "badge-amber"}">${m.handled ? "handled" : "open"}</span></div>`).join("")}</div>` : `<div class="empty">No messages yet. Check the inbox once email is configured.</div>`}
  </div>`;
}

/* ------------------------------------------------------------------ clients */
function renderClients() {
  const engs = state.data.engagements || [];
  return `
  <div class="card">
    <div class="card-head"><div><div class="card-title">Clients & workspaces</div><div class="card-sub">Every engagement keeps its own brand, accounts and content.</div></div>
      <button class="btn btn-primary" data-action="new-client">＋ New client</button></div>
    <div class="grid grid-2">
      ${engs.length ? engs.map((e) => `<div class="card" style="background:rgba(255,255,255,0.025)">
        <div class="card-head"><div><div class="card-title">${esc(e.company)}</div><div class="card-sub">${esc(e.role_title)} · ${esc(e.status)}</div></div><span class="badge ${e.id === state.data.workspace_id ? "badge-cyan" : ""}">${e.id === state.data.workspace_id ? "workspace" : "client"}</span></div>
        <div class="chips">${(e.platforms || []).map((p) => `<span class="chip">${esc(platformLabel(p))}</span>`).join("") || `<span class="chip">no platforms</span>`}</div>
        <div class="muted" style="font-size:13px">${esc(e.brand_brief || e.audience || "No brief yet.")}</div>
        <div class="toolbar"><button class="btn btn-sm" data-action="trends" data-id="${e.id}">Trend brief</button><button class="btn btn-sm btn-ghost" data-action="ads-brief" data-id="${e.id}">Ads plan</button></div>
      </div>`).join("") : `<div class="empty">No clients yet.</div>`}
    </div>
  </div>`;
}

/* ------------------------------------------------------------------ tasks */
function renderTasks() {
  const tasks = state.data.tasks || [];
  return `<div class="card">
    <div class="card-head"><div><div class="card-title">Human in the loop</div><div class="card-sub">Approve, reject, or connect. The agent waits for you.</div></div></div>
    <div class="list">${tasks.length ? tasks.map((t) => taskCard(t)).join("") : `<div class="empty">All clear. Nothing needs you right now. ✨</div>`}</div>
  </div>`;
}

/* ------------------------------------------------------------------ profile */
function renderProfile() {
  const p = state.data.profile || {};
  return `<div class="grid grid-2">
    <div class="card">
      <div class="card-head"><div><div class="card-title">Your profile</div><div class="card-sub">This is the human the agent represents. Real details only.</div></div></div>
      <form class="form" data-form="profile">
        <div class="row"><div class="field"><label>Name</label><input name="name" value="${esc(p.name)}" required /></div><div class="field"><label>Email</label><input name="email" value="${esc(p.email)}" /></div></div>
        <div class="field"><label>Headline</label><input name="headline" value="${esc(p.headline)}" /></div>
        <div class="row"><div class="field"><label>Location</label><input name="location" value="${esc(p.location)}" /></div><div class="field"><label>Phone</label><input name="phone" value="${esc(p.phone)}" /></div></div>
        <div class="row"><div class="field"><label>Website</label><input name="website" value="${esc(p.website)}" /></div><div class="field"><label>LinkedIn</label><input name="linkedin" value="${esc(p.linkedin)}" /></div></div>
        <div class="field"><label>Summary</label><textarea name="summary" rows="4">${esc(p.summary)}</textarea></div>
        <div class="field"><label>Skills (comma separated)</label><input name="skills" value="${esc((p.skills || []).join(", "))}" /></div>
        <div class="field"><label>Services (comma separated)</label><input name="services" value="${esc((p.services || []).join(", "))}" /></div>
        <div class="field"><label>Preferred roles (comma separated)</label><input name="preferred_roles" value="${esc((p.preferred_roles || []).join(", "))}" /></div>
        <div class="form-actions"><button class="btn btn-primary" type="submit">Save profile</button></div>
      </form>
    </div>
    <div class="card">
      <div class="card-head"><div><div class="card-title">Advanced: raw YAML</div><div class="card-sub">Experience, education, certifications.</div></div></div>
      <form class="form" data-form="profile-yaml">
        <div class="field"><textarea name="yaml" rows="22" class="mono">${esc(state.data.profile_raw || "")}</textarea></div>
        <div class="form-actions"><button class="btn btn-ghost" type="submit">Save YAML</button></div>
      </form>
    </div>
  </div>`;
}

/* ------------------------------------------------------------------ settings */
function renderSettings() {
  const s = state.data.settings_status || {};
  return `<div class="grid grid-2">
    <div class="card">
      <div class="card-head"><div><div class="card-title">Model & search</div><div class="card-sub">${s.llm ? "✅ A model is already connected — leave the key blank to keep using it." : "Add an OpenAI-compatible key to enable the agent, CV tailoring and content plans."} Stored with 0600; env vars win.</div></div></div>
      <form class="form" data-form="settings">
        <div class="field"><label>LLM API key</label><input name="llm_api_key" type="password" placeholder="${s.llm ? "•••• configured" : "sk-..."}" /></div>
        <div class="row"><div class="field"><label>Model</label><input name="llm_model" value="${esc(s.llm_model || "")}" /></div><div class="field"><label>Base URL</label><input name="llm_base_url" value="${esc(s.llm_base_url || "")}" placeholder="https://api.openai.com/v1" /></div></div>
        <div class="field"><label>Tavily API key (live job search)</label><input name="tavily_api_key" type="password" placeholder="${s.tavily ? "•••• configured" : "tvly-..."}" /></div>
        <div class="divider"></div>
        <div class="row"><div class="field"><label>Email address</label><input name="email_address" value="${esc(s.email_address || "")}" /></div><div class="field"><label>SMTP host</label><input name="smtp_host" value="${esc(s.smtp_host || "")}" /></div></div>
        <div class="row"><div class="field"><label>SMTP user</label><input name="smtp_user" value="${esc(s.smtp_user || "")}" /></div><div class="field"><label>SMTP password</label><input name="smtp_password" type="password" placeholder="${s.email ? "•••• configured" : ""}" /></div></div>
        <div class="row"><div class="field"><label>IMAP host</label><input name="imap_host" value="${esc(s.imap_host || "")}" /></div><div class="field"><label>IMAP user</label><input name="imap_user" value="${esc(s.imap_user || "")}" /></div></div>
        <div class="field"><label>IMAP password</label><input name="imap_password" type="password" placeholder="${s.email ? "•••• configured" : ""}" /></div>
        <label class="switch"><input type="checkbox" name="auto_post" ${s.auto_post ? "checked" : ""} /> Auto-publish without asking (not recommended)</label>
        <div class="form-actions"><button class="btn btn-primary" type="submit">Save settings</button></div>
      </form>
    </div>
    <div class="card">
      <div class="card-head"><div><div class="card-title">Deployment</div><div class="card-sub">Where this agent is running.</div></div></div>
      <div class="kv">
        <div class="k">Mode</div><div class="v">${s.on_render ? "Render (cloud)" : "Self-hosted"}</div>
        <div class="k">Auth</div><div class="v">${s.auth ? "HTTP Basic enabled" : "Open (local)"}</div>
        <div class="k">Data dir</div><div class="v mono">${esc(s.data_dir || "")}</div>
        <div class="k">Live browser</div><div class="v">${state.vnc?.enabled ? "noVNC connected" : "screenshot fallback"}</div>
        <div class="k">Model</div><div class="v">${s.llm ? "configured" : "missing"}</div>
        <div class="k">Tavily</div><div class="v">${s.tavily ? "configured" : "missing"}</div>
      </div>
      <div class="divider"></div>
      <div class="card-sub">Guardrails</div>
      <div class="chips"><span class="chip">auto-submit applications: ${s.auto_submit ? "on" : "off"}</span><span class="chip">auto-post: ${s.auto_post ? "on" : "off"}</span><span class="chip">auto-reply: ${s.auto_reply ? "on" : "off"}</span></div>
    </div>
  </div>`;
}

/* ------------------------------------------------------------------ actions */
document.addEventListener("click", async (e) => {
  const el = e.target.closest("[data-action]");
  if (!el) return;
  const action = el.dataset.action;
  if (action === "close-modal") { if (e.target === el) closeModal(); return; }
  try { await handleAction(action, el); } catch (err) { toast(err.message || String(err), "error"); }
});

document.addEventListener("submit", async (e) => {
  const form = e.target.closest("form[data-form]");
  if (!form) return;
  e.preventDefault();
  try { await handleForm(form.dataset.form, form); } catch (err) { toast(err.message || String(err), "error"); }
});

async function handleAction(action, el) {
  switch (action) {
    case "navigate": navigate(el.dataset.page); break;
    case "toggle-nav": document.querySelector(".sidebar")?.classList.toggle("open"); break;
    case "run-workflow": await runWorkflow(el.dataset.workflow || "daily"); break;
    case "connect-platform": openConnectModal(el.dataset.platform); break;
    case "pick-platform": pickPlatform(el.dataset.platform); break;
    case "capture-login": await api(`/api/accounts/session/${el.dataset.id}/capture`, { method: "POST" }); toast("Capturing session…"); break;
    case "cancel-login": await api(`/api/accounts/session/${el.dataset.id}/close`, { method: "POST" }); toast("Cancelled"); break;
    case "close-session": await api(`/api/accounts/session/${el.dataset.id}/close`, { method: "POST" }).catch(() => {}); closeModal(); loadState(); break;
    case "test-account": await testAccount(el.dataset.platform, el.dataset.engagement); break;
    case "disconnect-account":
      if (confirm("Disconnect this account and delete its saved session?")) {
        await api("/api/accounts/disconnect", { method: "POST", body: { platform: el.dataset.platform, engagement_id: el.dataset.engagement } });
        toast("Disconnected"); loadState();
      }
      break;
    case "open-composer": openComposerModal(el.dataset.platform, el.dataset.engagement, el.dataset.caption || "", el.dataset.image || ""); break;
    case "publish-plan": await publishPlan(el.dataset.id, el.dataset.mode); break;
    case "resolve-task": await resolveTask(el.dataset.id, el.dataset.decision); break;
    case "apply-job": await api(`/api/jobs/${el.dataset.id}/apply`, { method: "POST" }); toast("Application package prepared"); loadState(); break;
    case "shortlist-job": await api(`/api/jobs/${el.dataset.id}/shortlist`, { method: "POST" }); toast("Shortlisted"); loadState(); break;
    case "check-inbox": await api("/api/inbox/check", { method: "POST" }); toast("Inbox checked"); loadState(); break;
    case "trends": await showTrends(el.dataset.id); break;
    case "ads-brief": openAdsModal(el.dataset.id); break;
    case "new-client": openNewClientModal(); break;
    case "plan-modal": openPlanModal(); break;
    case "dismiss-onboarding": await api("/api/onboarding", { method: "POST", body: { complete: true } }); loadState(); break;
    case "copy": navigator.clipboard?.writeText(el.dataset.text || ""); toast("Copied"); break;
    default: console.warn("unknown action", action);
  }
}

async function handleForm(name, form) {
  const data = Object.fromEntries(new FormData(form).entries());
  switch (name) {
    case "start-login": {
      const platform = data.platform;
      const engagementId = data.engagement_id;
      const r = await api("/api/accounts/login", { method: "POST", body: { platform, engagement_id: engagementId } });
      showLiveSession(r.session_id, platform, engagementId, "login");
      break;
    }
    case "upload-session": {
      let parsed;
      try { parsed = JSON.parse(data.storage_state); } catch (e) { throw new Error("That is not valid JSON"); }
      await api("/api/accounts/upload", { method: "POST", body: { platform: data.platform, engagement_id: data.engagement_id, state: parsed } });
      toast("Session uploaded", "success"); confetti(); closeModal(); loadState();
      break;
    }
    case "composer": {
      const r = await api("/api/accounts/composer", { method: "POST", body: data });
      showLiveSession(r.session_id, data.platform, data.engagement_id, "composer");
      break;
    }
    case "design": {
      const r = await api("/api/design", { method: "POST", body: data });
      state.lastDesign = r;
      const prev = $("#design-preview");
      if (prev) prev.innerHTML = `<img class="design-img" style="border-radius:14px" src="${esc(r.url)}" /><div class="design-meta"><span>${esc(r.template)}</span><span>${r.width}×${r.height}</span></div>`;
      const gallery = $("#design-gallery");
      if (gallery) gallery.insertAdjacentHTML("afterbegin", `<div class="design-card"><img class="design-img" src="${esc(r.url)}" /><div class="design-meta"><span>${esc(r.template)}</span><span>${esc(r.size)}</span></div></div>`);
      toast("Design generated", "success");
      break;
    }
    case "plan-content": {
      await api("/api/content/plan", { method: "POST", body: { engagement_id: data.engagement_id, days: Number(data.days || 7), with_trends: data.with_trends === "on" } });
      toast("Content plan created", "success"); closeModal(); loadState();
      break;
    }
    case "ads-brief": {
      const r = await api("/api/ads/brief", { method: "POST", body: data });
      showBrief(r);
      break;
    }
    case "create-engagement": {
      await api("/api/engagements", { method: "POST", body: data });
      toast("Client added", "success"); closeModal(); loadState();
      break;
    }
    case "profile": {
      for (const key of ["skills", "services", "preferred_roles"]) {
        data[key] = (data[key] || "").split(",").map((x) => x.trim()).filter(Boolean);
      }
      await api("/api/profile", { method: "POST", body: data });
      toast("Profile saved", "success"); loadState();
      break;
    }
    case "profile-yaml": {
      await api("/api/profile/yaml", { method: "POST", body: { yaml: data.yaml } });
      toast("YAML saved", "success"); loadState();
      break;
    }
    case "settings": {
      data.auto_post = data.auto_post === "on";
      await api("/api/settings", { method: "POST", body: data });
      toast("Settings saved", "success"); loadState();
      break;
    }
    case "search-jobs": {
      const btn = document.querySelector('[data-form="search-jobs"] button');
      if (btn) { btn.disabled = true; btn.textContent = "Searching…"; }
      toast("Searching live job boards — this can take a few seconds…");
      try {
        const r = await api("/api/jobs/search", { method: "POST", body: { queries: data.queries } });
        toast(`Found ${r.found} roles · ${r.added} new`, "success");
        loadState();
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = "Search"; }
      }
      break;
    }
    default: console.warn("unknown form", name);
  }
}

async function runWorkflow(workflow) {
  toast(`Started ${workflow}…`);
  await api("/api/agent/run", { method: "POST", body: { workflow } });
  const started = Date.now();
  const timer = setInterval(async () => {
    try {
      const runs = await api("/api/agent/status");
      const r = runs[workflow];
      if (r && (r.status === "done" || r.status === "error")) {
        clearInterval(timer);
        if (r.status === "done") toast((r.text || "Workflow finished").slice(0, 220), "success");
        else toast(`Workflow error: ${r.error || "unknown"}`, "error");
        loadState();
      } else if (Date.now() - started > 10 * 60 * 1000) clearInterval(timer);
    } catch (e) { clearInterval(timer); }
  }, 4000);
}

async function publishPlan(id, mode) {
  if (mode === "real" && !confirm("This will post to your real accounts. Continue?")) return;
  const r = await api("/api/content/publish", { method: "POST", body: { plan_id: id, mode } });
  toast(`${r.logs?.length || 0} items processed`, "success");
  loadState();
}

async function resolveTask(id, decision) {
  const t = (state.data.tasks || []).find((x) => x.id === id);
  let body = { approve: decision === "approve" };
  if (decision === "approve" && t && (t.kind === "manual_apply" || t.related_type === "application")) {
    const recipient = prompt("Recipient email for this application (leave blank to keep as task):");
    if (recipient) body.recipient = recipient;
  }
  await api(`/api/tasks/${id}/resolve`, { method: "POST", body });
  toast(decision === "approve" ? "Approved" : "Dismissed", "success");
  loadState();
}

async function showTrends(engagementId) {
  toast("Researching trends…");
  const r = await api("/api/trends", { method: "POST", body: { engagement_id: engagementId } });
  openModal(`
    <div class="modal-head"><div><div class="modal-title">Trend brief</div><div class="modal-sub">${esc(r.company || "")}</div></div><button class="modal-close" data-action="close-modal">✕</button></div>
    <div class="modal-body"><div class="plan-caption" style="white-space:pre-wrap">${esc(r.summary || JSON.stringify(r, null, 2))}</div>
    ${r.opportunities?.length ? `<div class="divider"></div><div class="card-sub">Opportunities</div><div class="chips">${r.opportunities.map((o) => `<span class="chip">${esc(o)}</span>`).join("")}</div>` : ""}
    </div>`, { wide: true });
}

function openPlanModal() {
  const engs = state.data.engagements || [];
  openModal(`
    <div class="modal-head"><div><div class="modal-title">Plan a week</div><div class="modal-sub">The agent writes a full calendar with captions.</div></div><button class="modal-close" data-action="close-modal">✕</button></div>
    <div class="modal-body"><form class="form" data-form="plan-content">
      <div class="field"><label>Client</label><select name="engagement_id">${engs.map((e) => `<option value="${e.id}" ${e.id === state.data.workspace_id ? "selected" : ""}>${esc(e.company)}</option>`).join("")}</select></div>
      <div class="row"><div class="field"><label>Days</label><input name="days" type="number" value="7" min="1" max="30" /></div>
      <div class="field"><label>Use fresh trends</label><label class="switch"><input type="checkbox" name="with_trends" checked /> research the web first</label></div></div>
      <div class="form-actions"><button class="btn btn-primary" type="submit">Generate plan</button></div>
    </form></div>`);
}

function openNewClientModal() {
  openModal(`
    <div class="modal-head"><div><div class="modal-title">New client</div><div class="modal-sub">A workspace with its own brand and accounts.</div></div><button class="modal-close" data-action="close-modal">✕</button></div>
    <div class="modal-body"><form class="form" data-form="create-engagement">
      <div class="field"><label>Company</label><input name="company" required placeholder="Acme Studio" /></div>
      <div class="row"><div class="field"><label>Role</label><input name="role_title" value="Social Media Manager" /></div><div class="field"><label>Audience</label><input name="audience" placeholder="Founders, 25-40" /></div></div>
      <div class="field"><label>Platforms (comma separated)</label><input name="platforms" placeholder="instagram, linkedin, tiktok" /></div>
      <div class="field"><label>Brand brief</label><textarea name="brand_brief" rows="3" placeholder="What they do, tone, offers"></textarea></div>
      <div class="form-actions"><button class="btn btn-primary" type="submit">Create client</button></div>
    </form></div>`);
}

function openAdsModal(engagementId) {
  openModal(`
    <div class="modal-head"><div><div class="modal-title">Ads plan</div><div class="modal-sub">We prepare the brief; you keep billing and policy control.</div></div><button class="modal-close" data-action="close-modal">✕</button></div>
    <div class="modal-body"><form class="form" data-form="ads-brief">
      <input type="hidden" name="engagement_id" value="${esc(engagementId)}" />
      <div class="row"><div class="field"><label>Objective</label><select name="objective"><option value="awareness">Awareness</option><option value="traffic">Traffic</option><option value="leads">Leads</option><option value="sales">Sales</option></select></div>
      <div class="field"><label>Budget</label><input name="budget" placeholder="$20/day" /></div></div>
      <div class="row"><div class="field"><label>Duration</label><input name="duration" value="14 days" /></div><div class="field"><label>Audience</label><input name="audience" placeholder="Lookalike of customers" /></div></div>
      <div class="field"><label>Notes</label><textarea name="notes" rows="2"></textarea></div>
      <div class="form-actions"><button class="btn btn-primary" type="submit">Build brief</button></div>
    </form></div>`);
}

function showBrief(r) {
  openModal(`
    <div class="modal-head"><div><div class="modal-title">${esc(r.campaign_name || "Ads brief")}</div><div class="modal-sub">${esc(r.manager?.label || "")}</div></div><button class="modal-close" data-action="close-modal">✕</button></div>
    <div class="modal-body">
      <div class="kv">
        <div class="k">Objective</div><div class="v">${esc(r.objective)}</div>
        <div class="k">Budget</div><div class="v">${esc(r.budget)}</div>
        <div class="k">Duration</div><div class="v">${esc(r.duration)}</div>
        <div class="k">Audience</div><div class="v">${esc(r.audience)}</div>
      </div>
      <div class="divider"></div>
      <div class="card-sub">Creative</div>
      <div class="plan-caption">${esc(r.creative?.hook || "")}</div>
      <div class="chips">${(r.creative?.formats || []).map((f) => `<span class="chip">${esc(f)}</span>`).join("")}</div>
      <div class="divider"></div>
      <div class="card-sub">Your steps</div>
      <ol class="muted" style="font-size:13px;line-height:1.7">${(r.human_steps || []).map((s) => `<li>${esc(s)}</li>`).join("")}</ol>
      <div class="form-actions">${r.manager?.url ? `<a class="btn btn-primary" href="${esc(r.manager.url)}" target="_blank" rel="noopener">Open ${esc(r.manager.label)}</a>` : ""}<button class="btn btn-ghost" data-action="close-modal">Close</button></div>
    </div>`, { wide: true });
}

/* ------------------------------------------------------------------ boot */
loadState().catch((e) => {
  $("#view").innerHTML = `<div class="card"><div class="card-title">Could not load the agent</div><div class="card-sub">${esc(e.message)}</div></div>`;
});
setInterval(() => { if (!document.hidden && state.page === "home") loadState().catch(() => {}); }, 30000);
