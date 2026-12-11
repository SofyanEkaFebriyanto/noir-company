"use strict";
const $ = (id) => document.getElementById(id);
let token = localStorage.getItem("nc_token") || "";
let selectedThread = null;
let agentsCache = [];
let scope = "";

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

function renderAgents(agents) {
  agentsCache = agents;
  const awake = agents.filter((a) => a.status === "awake").length;
  $("agents-summary").textContent =
    agents.length + " kepala divisi, " + awake + " lagi bangun";
  $("agents").innerHTML = agents.map((a) => {
    const cap = a.budget_cap || 1;
    const left = a.budget.llm_calls;
    const pct = Math.max(0, Math.min(100, Math.round(left / cap * 100)));
    const killBtn = a.status === "killed"
      ? `<button data-verb="revive" data-agent="${a.id}">Hidupkan</button>`
      : `<button data-verb="kill" data-agent="${a.id}">Matikan</button>`;
    return `<article class="agent ${a.active_v1 ? "active" : ""}">
      <div class="name">${esc(a.name)}</div>
      <div class="division">${esc(a.division.replace(/-/g, " "))}${a.active_v1 ? " · aktif v1" : ""}</div>
      <div class="status ${a.status}">${STATUS_LABEL[a.status] || a.status}</div>
      <div class="budget-bar" role="progressbar" aria-valuemin="0" aria-valuemax="${cap}" aria-valuenow="${left}" aria-label="Sisa budget LLM ${esc(a.name)}"><div class="budget-fill" style="width:${pct}%"></div></div>
      <div class="budget-text">Sisa ${left}/${cap} panggilan LLM hari ini</div>
      <div class="lane-text">${esc(a.lane_model || "")}</div>
      <div class="actions">
        <button data-verb="wake" data-agent="${a.id}">Bangunkan</button>
        ${killBtn}
      </div>
    </article>`;
  }).join("");
  const select = $("brief-to");
  const current = select.value;
  select.innerHTML = agents.map((a) =>
    `<option value="${a.id}">${esc(a.name)} (${esc(a.division)})</option>`).join("");
  if (current) select.value = current;
  for (const id of ["discussion-participants", "discussion-moderator"]) {
    const el = $(id);
    const picked = [...el.selectedOptions].map((o) => o.value);
    el.innerHTML = agents.map((a) =>
      `<option value="${a.id}">${esc(a.name)} (${esc(a.division)})</option>`).join("");
    for (const o of el.options) o.selected = picked.includes(o.value);
  }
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
    <article class="goal ${d.status === "selesai" || d.status === "ditutup" ? "goal-done" : ""}">
      <div class="goal-head"><strong>#${d.id} ${esc(d.topic)}</strong>
      <span class="muted">${esc(DISCUSSION_STATUS[d.status] || d.status)} · ronde ${d.current_round} dari ${d.rounds}</span></div>
      <p class="goal-detail">Peserta: ${esc(d.participants.join(", "))} · moderator ${esc(d.moderator)}${d.current_speaker ? " · giliran " + esc(d.current_speaker) : ""}${d.task_id ? " · jadi task #" + d.task_id : ""}</p>
      ${d.conclusion ? `<p class="goal-detail">Kesimpulan: ${esc(d.conclusion)}</p>` : ""}
      <div class="approval-actions">
        <button data-discussion-thread="${d.thread_id}">Lihat transkrip</button>
        ${d.status === "jalan" || d.status === "kesimpulan" ? `
        <button data-discussion-wake="${d.id}">Bangunkan giliran</button>
        <button data-discussion-close="${d.id}" class="danger">Tutup diskusi</button>` : ""}
      </div>
    </article>`).join("")
    : '<p class="muted">Belum ada diskusi. Mulai satu topik, peserta bicara bergiliran, moderator menutup dengan kesimpulan.</p>';
}

function renderThreads(threads) {
  $("threads").innerHTML = threads.map((t) => `
    <li data-thread="${t.id}" class="${t.id === selectedThread ? "selected" : ""}" tabindex="0" role="button" aria-pressed="${t.id === selectedThread}" aria-label="Buka thread ${esc(t.title || "(tanpa judul)")}">
      <div class="t-title">${esc(t.title || "(tanpa judul)")}</div>
      <div class="t-meta">#${t.id} · ${esc(t.participants.join(", "))} · ${t.message_count} pesan · ${t.status === "open" ? "terbuka" : "tertutup"}</div>
      <div class="t-last">${esc(t.last_sender || "")}: ${esc(t.last_body || "")}</div>
    </li>`).join("") || '<li class="t-meta">Belum ada thread. Kirim brief pertama ke kepala divisi.</li>';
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
    <span class="muted">${esc(JSON.stringify(r.detail).slice(0, 110))}</span></li>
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

function renderTasks(tasks) {
  const open = tasks.filter((t) => t.status !== "selesai" && t.status !== "gagal").length;
  $("tasks-summary").textContent = open + " task terbuka dari " + tasks.length;
  $("tasks").innerHTML = TASK_STATUS.map(([status, label]) => {
    const items = tasks.filter((t) => t.status === status);
    const cards = items.map((t) => `
      <article class="task">
        <div class="task-title">#${t.id} ${esc(t.title)}</div>
        <div class="t-meta">${esc(t.owner)} · dari ${esc(t.created_by)}${t.parent_id ? " · anak #" + t.parent_id : ""}</div>
        ${t.description ? `<div class="task-desc">${esc(t.description)}</div>` : ""}
        ${t.result ? `<div class="task-result">${esc(t.result)}</div>` : ""}
      </article>`).join("") || '<p class="muted task-empty">Kosong</p>';
    return `<div class="task-col"><h3>${label} <span class="muted">${items.length}</span></h3>${cards}</div>`;
  }).join("");
}

function renderApprovals(approvals) {
  const pending = approvals.filter((a) => a.status === "pending");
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
        <button data-decide="approved" data-approval="${a.id}" class="approve">Setuju</button>
        <button data-decide="rejected" data-approval="${a.id}" class="danger">Tolak</button>
      </div>` : '<p class="muted">Keputusan hanya bisa diambil Bos.</p>'}
    </article>`).join("");
}

function renderExec(status, auditRows) {
  $("exec-panel").hidden = false;
  $("exec-allowlist").textContent =
    (status.exec_allowlist || []).join(", ") || "kosong";
  const active = status.exec_active || [];
  $("exec-active").innerHTML = active.length ? active.map((r) => `
    <p class="exec-row"><span class="exec-dot"></span>
    ${esc(r.division)} menjalankan <code>${esc((r.argv || []).join(" "))}</code>
    <span class="muted">${r.age_s} detik</span></p>`).join("")
    : '<p class="muted">Tidak ada perintah berjalan.</p>';
  const history = auditRows.filter((r) =>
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

async function refresh() {
  if (!token || refreshing) return;
  refreshing = true;
  const wantedFocus = focusKey(document.activeElement);
  try {
    const status = await api("GET", "/api/status");
    scope = status.scope || "";
    renderAgents(status.agents);
    $("queue-info").textContent = "Antrian LLM: " + status.queue_pending;
    const ks = $("kill-switch");
    ks.classList.toggle("on", status.kill_switch);
    ks.textContent = status.kill_switch ? "Kill switch AKTIF" : "Kill switch";
    const threads = await api("GET", "/api/threads");
    renderThreads(threads.threads);
    const tasks = await api("GET", "/api/tasks");
    renderTasks(tasks.tasks);
    const approvals = await api("GET", "/api/approvals");
    renderApprovals(approvals.approvals);
    const goals = await api("GET", "/api/goals");
    renderGoals(goals.goals);
    const discussions = await api("GET", "/api/discussions");
    renderDiscussions(discussions.discussions);
    const audit = await api("GET", "/api/audit?n=40");
    renderAudit(audit.audit);
    renderExec(status, audit.audit);
    if (selectedThread) await openThread(selectedThread, { fromRefresh: true });
  } catch (e) { /* 401 sudah ditangani api() */ } finally {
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
    timeZone: "Asia/Jakarta", weekday: "long", day: "numeric",
    month: "long", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
  $("clock").textContent = now + " WIB";
}

$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  token = $("token").value.trim();
  try {
    await api("GET", "/api/status");
    localStorage.setItem("nc_token", token);
    showApp();
    refresh();
  } catch (_) { /* pesan error sudah tampil */ }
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
  await api("POST", "/api/agents/" + btn.dataset.agent + "/" + btn.dataset.verb, {});
  refresh();
});
$("approvals").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-decide]");
  if (!btn) return;
  const verb = btn.dataset.decide === "approved" ? "Setujui" : "Tolak";
  if (!confirm(verb + " approval #" + btn.dataset.approval + "?")) return;
  await api("POST", "/api/approvals/" + btn.dataset.approval + "/decide",
            { decision: btn.dataset.decide });
  refresh();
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
});
$("new-discussion-toggle").addEventListener("click", () => {
  $("discussion-form").hidden = !$("discussion-form").hidden;
});
$("company-brief-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("company-brief-error").textContent = "";
  try {
    await api("POST", "/api/briefs",
              { brief: $("company-brief-text").value });
  } catch (_) {
    $("company-brief-error").textContent =
      "Brief gagal dikirim. Diskusi terbuka mungkin sudah mencapai maks 3, atau divisi aktif kurang dari 2.";
    return;
  }
  $("company-brief-text").value = "";
  refresh();
});
$("discussion-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const participants = [...$("discussion-participants").selectedOptions]
    .map((o) => o.value);
  const moderator = $("discussion-moderator").value;
  if (!participants.includes(moderator)) participants.unshift(moderator);
  $("discussion-error").textContent = "";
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
  await api("POST", "/api/threads/" + selectedThread + "/message",
            { body: $("reply-body").value });
  $("reply-body").value = "";
  refresh();
});

tickClock();
setInterval(tickClock, 1000);
if (token) { showApp(); refresh(); } else { showLogin(""); }
setInterval(refresh, 15000);
