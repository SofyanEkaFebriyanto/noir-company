"use strict";
const $ = (id) => document.getElementById(id);
let token = localStorage.getItem("nc_token") || "";
let selectedThread = null;
let agentsCache = [];
let threadsCache = [];
let searchQuery = "";
let pendingApprovals = null;
let scope = "";
const expandedClamps = new Set();
let showAllDone = false;

const ICON = {
  check: '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M4 12.5l5 5L20 6.5"/></svg>',
  x: '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M5 5l14 14M19 5L5 19"/></svg>',
};

async function api(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: {
      "Content-Type": "application/json",
      "Authorization": "Bearer " + token,
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401) { showLogin("Token tidak valid."); throw new Error("401"); }
  if (!res.ok) throw new Error(method + " " + path + " -> " + res.status);
  return res.json();
}

function showLogin(msg) {
  $("app").hidden = true;
  $("login").hidden = false;
  if (msg) $("login-error").textContent = msg;
}
function showApp() {
  $("login").hidden = true;
  $("app").hidden = false;
  if (typeof updateScrollspy === "function") updateScrollspy();
}

const STATUS_LABEL = {
  awake: "Bangun, lagi kerja",
  sleeping: "Tidur",
  budget_out: "Budget habis hari ini",
  killed: "Dimatikan Bos",
};

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function matchesQuery(text) {
  const q = searchQuery.trim().toLowerCase();
  return !q || text.toLowerCase().includes(q);
}

function fillAgentSelects(agents) {
  const briefTo = $("brief-to");
  const current = briefTo.value;
  briefTo.innerHTML = agents.map((a) =>
    `<option value="${esc(a.id)}">${esc(a.name)} (${esc(a.division)})</option>`).join("");
  if (current) briefTo.value = current;

  const moderator = $("discussion-moderator");
  const pickedModerator = moderator.value;
  moderator.innerHTML = agents.map((a) =>
    `<option value="${esc(a.id)}">${esc(a.name)} (${esc(a.division)})</option>`).join("");
  if (pickedModerator) moderator.value = pickedModerator;

  const box = $("participant-options");
  const picked = new Set(
    [...box.querySelectorAll("input:checked")].map((i) => i.value));
  box.innerHTML = agents.map((a) =>
    `<label class="participant-option"><input type="checkbox" name="participant" value="${esc(a.id)}"${picked.has(a.id) ? " checked" : ""}><span>${esc(a.name)} <span class="muted">(${esc(a.division)})</span></span></label>`).join("");
  $("participants-empty").hidden = agents.length > 0;
}

function renderAgents(agents) {
  agentsCache = agents;
  const awake = agents.filter((a) => a.status === "awake").length;
  const visible = agents.filter((a) =>
    matchesQuery(a.name + " " + a.division + " " + (a.lane_model || "")));
  $("agents-summary").textContent = searchQuery.trim()
    ? visible.length + " dari " + agents.length + " divisi cocok"
    : agents.length + " kepala divisi, " + awake + " lagi bangun";
  $("agents").innerHTML = visible.length ? visible.map((a) => {
    const cap = a.budget_cap || 1;
    const left = a.budget.llm_calls;
    const pct = Math.max(0, Math.min(100, Math.round(left / cap * 100)));
    const fillClass = pct === 0 ? "out" : pct <= 25 ? "low" : "";
    const killBtn = a.status === "killed"
      ? `<button class="btn-wake" data-verb="revive" data-agent="${esc(a.id)}">Hidupkan</button>`
      : `<button class="btn-kill" data-verb="kill" data-agent="${esc(a.id)}">Matikan</button>`;
    const lane = a.lane_model && a.lane_model !== "mock" ? a.lane_model : "";
    return `<article class="agent ${a.active_v1 ? "active" : ""}">
      <div class="agent-top"><span class="name">${esc(a.name)}</span>${a.active_v1 ? '<span class="chip-active">Aktif v1</span>' : ""}</div>
      <div class="division">${esc(a.division.replace(/-/g, " "))}</div>
      <div class="status ${a.status}"><span class="status-dot" aria-hidden="true"></span>${STATUS_LABEL[a.status] || a.status}</div>
      <div class="budget-bar" role="progressbar" aria-valuemin="0" aria-valuemax="${cap}" aria-valuenow="${left}" aria-label="Sisa budget LLM ${esc(a.name)}"><div class="budget-fill ${fillClass}" style="width:${pct}%"></div></div>
      <div class="budget-text">Sisa ${left}/${cap} panggilan LLM · ${pct}%</div>
      ${lane ? `<div class="lane-text" title="${esc(lane)}">${esc(lane)}</div>` : ""}
      <div class="actions">
        <button class="btn-wake" data-verb="wake" data-agent="${esc(a.id)}">Bangunkan</button>
        ${killBtn}
      </div>
    </article>`;
  }).join("") : '<p class="muted">Tidak ada divisi yang cocok dengan pencarian. Hapus kata kunci untuk melihat semua.</p>';
  fillAgentSelects(agents);
}

const DISCUSSION_STATUS = {
  jalan: "Berjalan", kesimpulan: "Menunggu kesimpulan moderator",
  selesai: "Selesai", ditutup: "Ditutup",
};

function renderDiscussions(discussions) {
  const open = discussions.filter(
    (d) => d.status === "jalan" || d.status === "kesimpulan").length;
  $("discussions-summary").textContent =
    open + " diskusi terbuka dari " + discussions.length;
  $("discussions").innerHTML = discussions.length ? discussions.map((d) => `
    <article class="discussion-card ${d.status === "selesai" || d.status === "ditutup" ? "goal-done" : ""}">
      <div class="goal-head"><strong>#${d.id} ${esc(d.topic)}</strong>
      <span class="disc-status ${esc(d.status)}">${esc(DISCUSSION_STATUS[d.status] || d.status)} · ronde ${d.current_round} dari ${d.rounds}</span></div>
      <p class="goal-detail">Peserta: ${esc(d.participants.join(", "))} · moderator ${esc(d.moderator)}${d.current_speaker ? " · giliran " + esc(d.current_speaker) : ""}${d.task_id ? " · jadi task #" + d.task_id : ""}</p>
      ${d.conclusion ? `<p class="goal-detail"><strong>Kesimpulan:</strong> ${esc(d.conclusion)}</p>` : ""}
      <div class="approval-actions">
        <button data-discussion-thread="${d.thread_id}">Lihat transkrip</button>
        ${d.status === "jalan" || d.status === "kesimpulan" ? `
        <button data-discussion-wake="${d.id}">Bangunkan giliran</button>
        <button data-discussion-close="${d.id}" class="danger">Tutup diskusi</button>` : ""}
      </div>
    </article>`).join("")
    : '<p class="muted">Belum ada diskusi. Kirim brief perusahaan di atas, atau mulai diskusi manual dengan tombol di kanan atas bagian ini.</p>';
}

function renderThreads(threads) {
  threadsCache = threads;
  const visible = threads.filter((t) =>
    matchesQuery((t.title || "") + " " + t.participants.join(" ") + " " + (t.last_body || "")));
  $("threads").innerHTML = visible.map((t) => `
    <li data-thread="${t.id}" class="${t.id === selectedThread ? "selected" : ""}" tabindex="0" role="button" aria-pressed="${t.id === selectedThread}" aria-label="Buka thread ${esc(t.title || "(tanpa judul)")}">
      <div class="t-title">${esc(t.title || "(tanpa judul)")}</div>
      <div class="t-meta">#${t.id} · ${esc(t.participants.join(", "))} · ${t.message_count} pesan · ${t.status === "open" ? "terbuka" : "tertutup"}</div>
      <div class="t-last">${esc(t.last_sender || "")}: ${esc(t.last_body || "")}</div>
    </li>`).join("") || `<li class="t-meta">${searchQuery.trim() ? "Tidak ada thread yang cocok dengan pencarian." : "Belum ada thread. Kirim brief pertama lewat tombol Brief baru."}</li>`;
}

async function openThread(id, opts = {}) {
  const boxBefore = $("thread-messages");
  const nearBottom = boxBefore.scrollHeight - boxBefore.scrollTop
    - boxBefore.clientHeight < 80;
  const sameThread = selectedThread === id;
  selectedThread = id;
  const data = await api("GET", "/api/threads/" + id);
  $("thread-view").hidden = false;
  $("thread-title").textContent = "Thread #" + id + " · " + data.participants.join(", ");
  $("thread-messages").innerHTML = data.messages.map((m) => `
    <div class="msg ${m.sender === "bos" ? "from-bos" : ""}">
      <div class="m-head">${esc(m.sender)} ke ${esc(m.recipient)} · ${esc(m.kind)} · ${esc((m.created_at || "").slice(0, 16).replace("T", " "))} UTC</div>
      <div class="m-body">${esc(m.body)}</div>
    </div>`).join("") || '<p class="muted">Belum ada pesan.</p>';
  const box = $("thread-messages");
  // Auto-refresh tidak menarik Bos yang lagi baca riwayat ke bawah;
  // hanya ikut ke bawah bila memang lagi di dekat dasar atau thread baru.
  if (!sameThread || !opts.fromRefresh || nearBottom) {
    box.scrollTop = box.scrollHeight;
  }
  document.querySelectorAll("#threads li").forEach((li) => {
    const on = Number(li.dataset.thread) === id;
    li.classList.toggle("selected", on);
    li.setAttribute("aria-pressed", String(on));
  });
}

function renderAudit(rows) {
  $("audit").innerHTML = rows.map((r) => `
    <li><span class="a-time">${esc((r.ts || "").slice(11, 19))}</span>
    <span class="a-actor">${esc(r.actor)}</span> ${esc(r.action)}
    <span class="a-detail" title="${esc(JSON.stringify(r.detail))}">${esc(JSON.stringify(r.detail).slice(0, 110))}</span></li>
  `).join("") || '<li class="muted">Belum ada aktivitas.</li>';
}

const TASK_STATUS = [
  ["baru", "Baru"], ["jalan", "Jalan"],
  ["menunggu_approval", "Menunggu approval"],
  ["selesai", "Selesai"], ["gagal", "Gagal"],
];
const KIND_LABEL = {
  uang: "Uang", kirim_keluar: "Kirim keluar",
  hapus: "Hapus data", data_pelanggan: "Data pelanggan",
};

// Teks task (aturan riset, hasil) panjangnya ratusan kata: tampilkan
// terpotong dengan tombol eksplisit, jangan dinding teks penuh.
const CLAMP_MIN = 280;
const DONE_CAP = 5;

function taskTextBlock(t, part, text, cls) {
  if (!text) return "";
  const long = text.length > CLAMP_MIN;
  const isOpen = expandedClamps.has(t.id + ":" + part);
  const btn = long
    ? `<button type="button" class="clamp-toggle" data-clamp-task="${t.id}" data-clamp-part="${part}" aria-expanded="${isOpen}">${isOpen ? "Ciutkan" : "Selengkapnya"}</button>`
    : "";
  return `<div class="clamp-wrap${isOpen ? " is-open" : ""}"><div class="${cls}${long ? " clamp" : ""}">${esc(text)}</div>${btn}</div>`;
}

function taskCard(t) {
  return `<article class="task">
    <div class="task-title" title="${esc(t.title)}">#${t.id} ${esc(t.title)}</div>
    <div class="task-meta">${esc(t.owner)} · dari ${esc(t.created_by)}${t.parent_id ? " · anak #" + t.parent_id : ""}</div>
    ${taskTextBlock(t, "desc", t.description, "task-desc")}
    ${taskTextBlock(t, "result", t.result, "task-result")}
  </article>`;
}

function renderTasks(tasks) {
  const open = tasks.filter((t) => t.status !== "selesai" && t.status !== "gagal").length;
  $("tasks-summary").textContent = open + " task terbuka dari " + tasks.length;
  $("tasks").innerHTML = TASK_STATUS.map(([status, label]) => {
    const items = tasks.filter((t) => t.status === status);
    let cards;
    if (!items.length) {
      cards = '<p class="task-empty">Kosong</p>';
    } else if (status === "selesai" && items.length > DONE_CAP) {
      const rest = items.slice(DONE_CAP);
      cards = items.slice(0, DONE_CAP).map(taskCard).join("")
        + `<div class="task-extra"${showAllDone ? "" : " hidden"}>${rest.map(taskCard).join("")}</div>`
        + `<button type="button" class="show-more-done" data-show-done="1" aria-expanded="${showAllDone}">${showAllDone ? "Tampilkan lebih sedikit" : "Tampilkan " + rest.length + " selesai lainnya"}</button>`;
    } else {
      cards = items.map(taskCard).join("");
    }
    return `<div class="task-col"><h3>${label} <span class="count">${items.length}</span></h3>${cards}</div>`;
  }).join("");
}

function renderApprovals(approvals) {
  const pending = approvals.filter((a) => a.status === "pending");
  pendingApprovals = pending.length;
  $("approvals-section").hidden = pending.length === 0;
  $("approvals-summary").textContent = pending.length + " menunggu keputusan";
  $("approvals").innerHTML = pending.map((a) => `
    <article class="approval">
      <div class="approval-head">
        <span class="kind">${esc(KIND_LABEL[a.kind] || a.kind)}</span>
        <strong>#${a.id} ${esc(a.title)}</strong>
        <span class="muted">dari ${esc(a.agent)}${a.task_id ? " · task #" + a.task_id : ""}</span>
      </div>
      <p class="approval-detail">${esc(a.detail)}</p>
      ${a.recommendation ? `<p class="approval-reco">Rekomendasi ${esc(a.agent)}: ${esc(a.recommendation)}</p>` : ""}
      ${scope === "bos" ? `<div class="approval-actions">
        <button data-decide="approved" data-approval="${a.id}" class="approve">${ICON.check}Setuju</button>
        <button data-decide="rejected" data-approval="${a.id}" class="danger">${ICON.x}Tolak</button>
      </div>` : '<p class="muted">Keputusan hanya bisa diambil Bos.</p>'}
    </article>`).join("");
}

function renderExec(status, auditRows) {
  $("exec-panel").hidden = false;
  $("exec-allowlist").textContent =
    ((status && status.exec_allowlist) || []).join(", ") || "kosong";
  const active = (status && status.exec_active) || [];
  $("exec-active").innerHTML = active.length ? active.map((r) => `
    <p class="exec-row"><span class="exec-dot"></span>
    ${esc(r.division)} menjalankan <code>${esc((r.argv || []).join(" "))}</code>
    <span class="muted">${r.age_s} detik</span></p>`).join("")
    : '<p class="muted">Tidak ada perintah berjalan.</p>';
  const history = (auditRows || []).filter((r) =>
    r.action === "tool_call" && r.detail && r.detail.tool === "run_command");
  $("exec-history").innerHTML = history.length ? history.map((r) => `
    <p class="exec-row"><span class="a-time">${esc((r.ts || "").slice(11, 19))}</span>
    ${esc(r.actor)} <code>${esc(JSON.stringify(
      (r.detail.args || {}).argv || []))}</code></p>`).join("")
    : '<p class="muted">Belum ada perintah dijalankan.</p>';
}

function renderGoals(goals) {
  $("goals-panel").hidden = false;
  const active = goals.filter((g) => g.status === "aktif");
  $("goals-summary").textContent = active.length + " goal aktif";
  $("goals").innerHTML = goals.length ? goals.map((g) => `
    <article class="goal ${g.status !== "aktif" ? "goal-done" : ""}">
      <div class="goal-head"><strong>${esc(g.title)}</strong>
      <span class="muted">${esc(g.status)} · dari ${esc(g.created_by)}</span></div>
      ${g.detail ? `<p class="goal-detail">${esc(g.detail)}</p>` : ""}
    </article>`).join("")
    : '<p class="muted">Belum ada goal. Bos atau manajer bisa menambah lewat API.</p>';
}

function renderOverview(parts) {
  if (parts.status) {
    const awake = parts.status.agents.filter((a) => a.status === "awake").length;
    $("stat-awake").textContent = awake + "/" + parts.status.agents.length;
    $("stat-queue").textContent = parts.status.queue_pending;
  }
  if (parts.tasks) {
    const open = parts.tasks.filter((t) =>
      t.status !== "selesai" && t.status !== "gagal").length;
    $("stat-tasks").textContent = open + " dari " + parts.tasks.length;
  }
  if (pendingApprovals !== null) {
    $("stat-approvals").textContent = pendingApprovals;
    $("overview").classList.toggle("has-pending", pendingApprovals > 0);
    const badge = $("nav-approvals-badge");
    badge.hidden = pendingApprovals === 0;
    badge.textContent = pendingApprovals;
  }
}

let refreshing = false;

function focusKey(el) {
  if (!el || el === document.body || !document.contains(el)) return null;
  if (el.id) return "#" + CSS.escape(el.id);
  const threadLi = el.closest && el.closest("li[data-thread]");
  if (threadLi) return `li[data-thread="${threadLi.dataset.thread}"]`;
  const ds = Object.entries(el.dataset)
    .map(([k, v]) => `[data-${k}="${CSS.escape(v)}"]`).join("");
  return ds ? el.tagName.toLowerCase() + ds : null;
}

function setBusy(btn, busy) {
  if (!btn) return;
  btn.disabled = busy;
  if (busy) btn.dataset.label = btn.textContent;
  else if (btn.dataset.label) {
    btn.textContent = btn.dataset.label;
    delete btn.dataset.label;
  }
}

async function refresh() {
  if (!token || refreshing) return;
  refreshing = true;
  const wantedFocus = focusKey(document.activeElement);
  try {
    const paths = {
      status: "/api/status",
      threads: "/api/threads",
      tasks: "/api/tasks",
      approvals: "/api/approvals",
      goals: "/api/goals",
      discussions: "/api/discussions",
      audit: "/api/audit?n=40",
    };
    const keys = Object.keys(paths);
    const results = await Promise.allSettled(
      keys.map((k) => api("GET", paths[k])));
    const byKey = {};
    const failed = [];
    let unauthorized = false;
    results.forEach((r, i) => {
      if (r.status === "fulfilled") byKey[keys[i]] = r.value;
      else if (r.reason && r.reason.message === "401") unauthorized = true;
      else failed.push(keys[i]);
    });
    if (unauthorized) return;

    if (byKey.status) {
      scope = byKey.status.scope || "";
      renderAgents(byKey.status.agents);
      $("queue-info").textContent = "Antrian LLM: " + byKey.status.queue_pending;
      const ks = $("kill-switch");
      ks.classList.toggle("on", byKey.status.kill_switch);
      ks.textContent = byKey.status.kill_switch ? "Kill switch AKTIF" : "Kill switch";
    }
    if (byKey.threads) renderThreads(byKey.threads.threads);
    if (byKey.tasks) renderTasks(byKey.tasks.tasks);
    if (byKey.approvals) renderApprovals(byKey.approvals.approvals);
    if (byKey.goals) renderGoals(byKey.goals.goals);
    if (byKey.discussions) renderDiscussions(byKey.discussions.discussions);
    if (byKey.audit) renderAudit(byKey.audit.audit);
    if (byKey.status || byKey.audit) {
      renderExec(byKey.status || null,
                 byKey.audit ? byKey.audit.audit : []);
    }
    renderOverview({
      status: byKey.status || null,
      tasks: byKey.tasks ? byKey.tasks.tasks : null,
    });
    updateScrollspy();
    for (const id of ["agents", "threads", "tasks", "discussions", "audit"]) {
      $(id).removeAttribute("aria-busy");
    }

    const banner = $("status-banner");
    if (failed.length) {
      banner.hidden = false;
      $("status-banner-text").textContent =
        "Gagal memuat sebagian data (" + failed.join(", ") +
        "). Bagian lain tetap ditampilkan; coba lagi sebentar.";
    } else {
      banner.hidden = true;
    }

    if (selectedThread && byKey.threads &&
        byKey.threads.threads.some((t) => t.id === selectedThread)) {
      try {
        await openThread(selectedThread, { fromRefresh: true });
      } catch (_) { /* thread gagal dibuka, daftar tetap tampil */ }
    }
  } finally {
    refreshing = false;
    // Render ulang innerHTML tiap 15 detik tidak boleh mencuri fokus Bos.
    if (wantedFocus) {
      const target = document.querySelector(wantedFocus);
      if (target && document.activeElement === document.body) {
        target.focus({ preventScroll: true });
      }
    }
  }
}

function tickClock() {
  const now = new Date().toLocaleString("id-ID", {
    timeZone: "Asia/Jakarta", day: "numeric",
    month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
  $("clock").textContent = now + " WIB";
}

$("refresh-retry").addEventListener("click", () => refresh());

$("agent-search").addEventListener("input", (e) => {
  searchQuery = e.target.value;
  if (agentsCache.length) renderAgents(agentsCache);
  if (threadsCache.length) renderThreads(threadsCache);
});

document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    const box = $("agent-search");
    box.focus();
    box.select();
  }
});

const spySections = ["overview", "approvals-section", "tasks-section",
                     "discussions-section", "threads-section", "agents-section",
                     "goals-panel", "audit-section"]
  .map((id) => $(id)).filter(Boolean);
const spyLinks = [...document.querySelectorAll(".side-nav a")];
let spyTicking = false;
function updateScrollspy() {
  spyTicking = false;
  const line = window.scrollY + 140;
  let current = spySections[0];
  for (const sec of spySections) {
    if (sec.offsetHeight && sec.offsetTop <= line) current = sec;
  }
  if (!current) return;
  for (const a of spyLinks) {
    if (a.getAttribute("href") === "#" + current.id) {
      a.setAttribute("aria-current", "page");
    } else {
      a.removeAttribute("aria-current");
    }
  }
}
window.addEventListener("scroll", () => {
  if (!spyTicking) {
    spyTicking = true;
    requestAnimationFrame(updateScrollspy);
  }
}, { passive: true });
updateScrollspy();

$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = e.target.querySelector("button[type=submit]");
  setBusy(btn, true);
  token = $("token").value.trim();
  try {
    await api("GET", "/api/status");
    localStorage.setItem("nc_token", token);
    showApp();
    refresh();
  } catch (_) { /* pesan error sudah tampil */ }
  finally { setBusy(btn, false); }
});
$("logout").addEventListener("click", () => {
  token = "";
  localStorage.removeItem("nc_token");
  showLogin("");
});
$("kill-switch").addEventListener("click", async () => {
  const on = !$("kill-switch").classList.contains("on");
  const msg = on
    ? "Nyalakan kill switch? Semua agent berhenti bangun."
    : "Matikan kill switch? Agent boleh bangun lagi.";
  if (!confirm(msg)) return;
  await api("POST", "/api/kill-switch", { on });
  refresh();
});
$("agents").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-verb]");
  if (!btn) return;
  btn.disabled = true;
  try {
    await api("POST", "/api/agents/" + btn.dataset.agent + "/" + btn.dataset.verb, {});
  } finally {
    refresh();
  }
});
$("approvals").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-decide]");
  if (!btn) return;
  const verb = btn.dataset.decide === "approved" ? "Setujui" : "Tolak";
  if (!confirm(verb + " approval #" + btn.dataset.approval + "?")) return;
  btn.disabled = true;
  try {
    await api("POST", "/api/approvals/" + btn.dataset.approval + "/decide",
              { decision: btn.dataset.decide });
  } finally {
    refresh();
  }
});
$("tasks").addEventListener("click", (e) => {
  const toggle = e.target.closest("button[data-clamp-task]");
  if (toggle) {
    const key = toggle.dataset.clampTask + ":" + toggle.dataset.clampPart;
    const wrap = toggle.closest(".clamp-wrap");
    const isOpenNow = wrap.classList.toggle("is-open");
    if (isOpenNow) expandedClamps.add(key);
    else expandedClamps.delete(key);
    toggle.setAttribute("aria-expanded", String(isOpenNow));
    toggle.textContent = isOpenNow ? "Ciutkan" : "Selengkapnya";
    return;
  }
  const more = e.target.closest("button[data-show-done]");
  if (more) {
    showAllDone = !showAllDone;
    const col = more.closest(".task-col");
    const extra = col.querySelector(".task-extra");
    if (extra) extra.hidden = !showAllDone;
    more.setAttribute("aria-expanded", String(showAllDone));
    const hiddenCount = col.querySelectorAll(".task-extra .task").length;
    more.textContent = showAllDone
      ? "Tampilkan lebih sedikit"
      : "Tampilkan " + hiddenCount + " selesai lainnya";
  }
});
$("threads").addEventListener("click", (e) => {
  const li = e.target.closest("li[data-thread]");
  if (li) openThread(Number(li.dataset.thread));
});
$("threads").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" && e.key !== " ") return;
  const li = e.target.closest("li[data-thread]");
  if (!li) return;
  e.preventDefault();
  openThread(Number(li.dataset.thread));
});
$("new-brief-toggle").addEventListener("click", () => {
  $("brief-form").hidden = !$("brief-form").hidden;
});
$("brief-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = e.target.querySelector("button[type=submit]");
  setBusy(btn, true);
  try {
    const data = await api("POST", "/api/threads", {
      to: $("brief-to").value,
      title: $("brief-title").value,
      body: $("brief-body").value,
    });
    $("brief-form").hidden = true;
    $("brief-title").value = "";
    $("brief-body").value = "";
    await refresh();
    openThread(data.thread_id);
  } finally {
    setBusy(btn, false);
  }
});
$("new-discussion-toggle").addEventListener("click", () => {
  $("discussion-form").hidden = !$("discussion-form").hidden;
});
$("company-brief-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = e.target.querySelector("button[type=submit]");
  setBusy(btn, true);
  $("company-brief-error").textContent = "";
  try {
    await api("POST", "/api/briefs",
              { brief: $("company-brief-text").value });
  } catch (_) {
    $("company-brief-error").textContent =
      "Brief gagal dikirim. Diskusi terbuka mungkin sudah mencapai maks 3, atau divisi aktif kurang dari 2.";
    return;
  } finally {
    setBusy(btn, false);
  }
  $("company-brief-text").value = "";
  refresh();
});
$("discussion-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = e.target.querySelector("button[type=submit]");
  const participants = [...document.querySelectorAll(
    '#participant-options input[name="participant"]:checked')]
    .map((i) => i.value);
  $("discussion-error").textContent = "";
  if (participants.length < 2 || participants.length > 6) {
    $("discussion-error").textContent =
      "Pilih 2 sampai 6 peserta dulu.";
    return;
  }
  const moderator = $("discussion-moderator").value;
  if (!participants.includes(moderator)) participants.unshift(moderator);
  setBusy(btn, true);
  try {
    await api("POST", "/api/discussions", {
      topic: $("discussion-topic").value,
      participants,
      moderator,
      rounds: Number($("discussion-rounds").value),
    });
  } catch (_) {
    $("discussion-error").textContent =
      "Diskusi gagal dimulai. Cek peserta 2 sampai 6 divisi dan diskusi terbuka maks 3.";
    return;
  } finally {
    setBusy(btn, false);
  }
  $("discussion-form").hidden = true;
  $("discussion-topic").value = "";
  refresh();
});
$("discussions").addEventListener("click", async (e) => {
  const threadBtn = e.target.closest("button[data-discussion-thread]");
  if (threadBtn) { openThread(Number(threadBtn.dataset.discussionThread)); return; }
  const wakeBtn = e.target.closest("button[data-discussion-wake]");
  if (wakeBtn) {
    await api("POST", "/api/discussions/" + wakeBtn.dataset.discussionWake + "/wake", {});
    refresh();
    return;
  }
  const closeBtn = e.target.closest("button[data-discussion-close]");
  if (closeBtn) {
    if (!confirm("Tutup diskusi #" + closeBtn.dataset.discussionClose + "?")) return;
    await api("POST", "/api/discussions/" + closeBtn.dataset.discussionClose + "/close", {});
    refresh();
  }
});
$("reply-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!selectedThread) return;
  const btn = e.target.querySelector("button[type=submit]");
  setBusy(btn, true);
  try {
    await api("POST", "/api/threads/" + selectedThread + "/message",
              { body: $("reply-body").value });
    $("reply-body").value = "";
  } finally {
    setBusy(btn, false);
    refresh();
  }
});

tickClock();
setInterval(tickClock, 1000);
if (token) { showApp(); refresh(); } else { showLogin(""); }
setInterval(refresh, 15000);
