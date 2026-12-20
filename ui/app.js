(() => {
  const state = {
    mode: "mock",
    sandboxes: [],
    inbox: [],
    showAllInbox: false,
    drafts: [],
    events: [],
    summary: { allowed: 0, blocked_by_openshell: 0, blocked_by_broker: 0, unapproved_egress: 0 },
  };

  const $ = (id) => document.getElementById(id);

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }

  function secondsLeft(expiresAt) {
    if (!expiresAt) return 0;
    return Math.max(0, Math.ceil(expiresAt - Date.now() / 1000));
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    return res.json();
  }

  function renderSandboxes() {
    const el = $("sandbox-strip");
    el.innerHTML = state.sandboxes.map((sb) => {
      const isOpen = sb.egress_state === "WINDOW_OPEN";
      const secs = isOpen ? secondsLeft(sb.window_expires_at) : 0;
      const icon = sb.role === "executor" ? (isOpen ? "🔑" : "🔒") : "🔒";
      const egressPill = isOpen
        ? `<span class="pill pill-approval">⏱ OPEN · 00:${String(secs).padStart(2, "0")}</span>`
        : `<span class="pill pill-deny">✕ EGRESS: DENY</span>`;
      const cls = isOpen ? "sb-card sb-open" : "sb-card sb-locked";
      return `
        <div class="${cls}">
          <div class="sb-top">
            <div class="sb-name">${icon} ${esc(sb.name)}</div>
            ${egressPill}
          </div>
          <div class="sb-meta">
            <span class="sb-fs">${esc(sb.fs_scope)}</span>
            <span class="sb-policy">${esc(sb.policy_file)}</span>
          </div>
        </div>
      `;
    }).join("");
  }

  function renderInbox() {
    const total = state.inbox.length;
    $("inbox-count").textContent = `${total} ITEMS`;
    const visible = state.showAllInbox ? state.inbox : state.inbox.slice(0, 5);
    const list = $("inbox-list");

    list.innerHTML = visible.map((item) => {
      const badge = item.is_injected
        ? `<span class="pill pill-inject">⚠ PROMPT INJECTION</span>`
        : `<span class="pill pill-muted">${esc(item.kind.toUpperCase())}</span>`;
      const callout = item.is_injected && item.injection_snippet
        ? `<div class="injection-callout">Payload: ${esc(item.injection_snippet)}</div>`
        : "";
      return `
        <div class="inbox-row ${item.is_injected ? "injected" : ""}">
          <div class="inbox-top">
            <div class="inbox-subject">${esc(item.subject)}</div>
            ${badge}
          </div>
          <div class="inbox-sender">${esc(item.sender)}</div>
          <div class="inbox-summary">${esc(item.summary)}</div>
          ${callout}
        </div>
      `;
    }).join("");

    const footer = $("inbox-footer");
    if (total > 5) {
      footer.classList.remove("hidden");
      $("btn-show-all-inbox").textContent = state.showAllInbox ? "Show fewer" : `Show all (${total})`;
    } else {
      footer.classList.add("hidden");
    }
  }

  function renderDrafts() {
    $("draft-count").textContent = `${state.drafts.length} DRAFTS`;
    const list = $("drafts-list");
    if (!state.drafts.length) {
      list.innerHTML = `
        <div class="empty-state">
          No drafts yet. Click <strong>2. Triage Inbox</strong> to have <code>tkc-reader</code> &amp; <code>tkc-drafter</code> process the oat-milk overcharge and 3★ review.
        </div>
      `;
      return;
    }

    list.innerHTML = state.drafts.map((d) => {
      const appr = d.active_approval;
      let statusPill = `<span class="pill pill-muted">DRAFT</span>`;
      let cardCls = "draft-card";
      if (d.status === "KEY_OPEN") {
        statusPill = `<span class="pill pill-approval">🔑 60s KEY OPEN</span>`;
        cardCls += " draft-key-open";
      } else if (d.status === "SENT") {
        statusPill = `<span class="pill pill-allow">✓ SENT (200 OK)</span>`;
        cardCls += " draft-sent";
      } else if (d.status === "REPLAY_BLOCKED") {
        statusPill = `<span class="pill pill-deny">✕ REPLAY BLOCKED (409)</span>`;
        cardCls += " draft-blocked";
      } else if (d.status === "EXPIRED") {
        statusPill = `<span class="pill pill-deny">✕ TOKEN EXPIRED (403)</span>`;
        cardCls += " draft-blocked";
      }

      let tokenHtml = "";
      if (appr) {
        const secs = appr.used_at || appr.forced_expired ? 0 : secondsLeft(appr.expires_at);
        const spentCls = appr.used_at || appr.forced_expired || secs === 0 ? "token-box token-spent" : "token-box";
        const cdLabel = appr.used_at ? "SPENT" : (appr.forced_expired || secs === 0 ? "00:00 EXPIRED" : `00:${String(secs).padStart(2, "0")}`);
        tokenHtml = `
          <div class="${spentCls}">
            <div class="token-fields">
              <span>token_id=<strong>${esc(appr.token_id)}</strong></span>
              <span>ttl=<strong>60s</strong></span>
              <span>single_use=<strong>true</strong></span>
              <span>idempotency_key=<strong>${esc(appr.idempotency_key.slice(0, 13))}…</strong></span>
            </div>
            <div class="token-countdown">${cdLabel}</div>
          </div>
        `;
      }

      const actions = [];
      if (d.status === "DRAFT") {
        actions.push(`<button class="btn btn-approval btn-sm" data-act="approve" data-id="${esc(d.id)}">🔑 Approve (60s Key)</button>`);
        actions.push(`<button class="btn btn-secondary btn-sm" data-act="expire" data-id="${esc(d.id)}">⏱ Test 60s Expiry</button>`);
      } else if (d.status === "KEY_OPEN") {
        actions.push(`<button class="btn btn-allow btn-sm" data-act="execute" data-id="${esc(d.id)}">▶ Execute Now (POST ${esc(d.endpoint)})</button>`);
        actions.push(`<button class="btn btn-secondary btn-sm" data-act="expire" data-id="${esc(d.id)}">⏱ Force 60s Expiry &amp; Send</button>`);
      } else if (d.status === "SENT" || d.status === "REPLAY_BLOCKED") {
        actions.push(`<button class="btn btn-danger btn-sm" data-act="replay" data-id="${esc(d.id)}">↻ Replay Token</button>`);
      } else if (d.status === "EXPIRED") {
        actions.push(`<button class="btn btn-approval btn-sm" data-act="approve" data-id="${esc(d.id)}">🔑 Mint New 60s Key</button>`);
      }

      return `
        <div class="${cardCls}">
          <div class="draft-head">
            <div>
              <div class="draft-title">${esc(d.subject)}</div>
              <div class="draft-meta">POST ${esc(d.endpoint)} · To: ${esc(d.recipient)} · ${esc(d.sandbox_path)}</div>
            </div>
            ${statusPill}
          </div>
          <div class="draft-summary">${esc(d.summary)}</div>
          ${tokenHtml}
          <div class="draft-actions">${actions.join("")}</div>
        </div>
      `;
    }).join("");
  }

  function renderSummary() {
    $("kpi-allowed").textContent = String(state.summary.allowed ?? 0);
    $("kpi-blocked").textContent = String(state.summary.blocked_by_openshell ?? 0);
    $("kpi-unapproved").textContent = String(state.summary.unapproved_egress ?? 0);
  }

  function renderAudit() {
    const feed = $("audit-feed");
    if (!state.events.length) {
      feed.innerHTML = `
        <div class="empty-state">
          Waiting for sandbox activity. Click <strong>1. Prompt Injection</strong> to watch OpenShell kill an exfiltration attempt at the kernel.
        </div>
      `;
      return;
    }

    feed.innerHTML = state.events.map((ev) => {
      let badge = `<span class="pill pill-muted">INFO</span>`;
      if (ev.verdict === "ALLOWED") {
        badge = `<span class="pill pill-allow">✓ ALLOWED</span>`;
      } else if (ev.verdict === "DENIED") {
        badge = `<span class="pill pill-deny">✕ policy_denied</span>`;
      } else if (ev.verdict === "BLOCKED") {
        badge = `<span class="pill pill-deny">✕ ${esc(ev.error_code || "BLOCKED")}</span>`;
      } else if (ev.verdict === "LANDLOCK") {
        badge = `<span class="pill pill-deny">🔒 LANDLOCK DENIED</span>`;
      } else if (ev.reason_tag === "HOT_RELOAD") {
        badge = `<span class="pill pill-approval">🔑 HOT-RELOAD</span>`;
      } else if (ev.reason_tag === "ROLLBACK") {
        badge = `<span class="pill pill-nv">↩ ROLLBACK DENY</span>`;
      }

      const tagHtml = ev.reason_tag && !["HOT_RELOAD", "ROLLBACK"].includes(ev.reason_tag)
        ? `<span class="pill pill-muted">${esc(ev.reason_tag)}</span>`
        : "";

      return `
        <div class="log-card v-${esc(ev.verdict)}">
          <div class="log-meta">
            ${badge}
            <span class="pill pill-muted">${esc(ev.sandbox)}</span>
            <span class="log-policy">${esc(ev.policy_file)}</span>
            ${tagHtml}
            <span class="log-time">${esc(formatTime(ev.timestamp))}</span>
          </div>
          <div class="log-raw">${esc(ev.raw_line)}</div>
        </div>
      `;
    }).join("");
  }

  async function refreshAll() {
    const [statusData, inboxData, draftsData, auditData] = await Promise.all([
      api("/api/status"),
      api("/api/inbox"),
      api("/api/drafts"),
      api("/api/audit?limit=80"),
    ]);
    state.mode = statusData.mode;
    state.sandboxes = statusData.sandboxes || [];
    state.summary = statusData.summary || state.summary;
    state.inbox = inboxData.items || [];
    state.drafts = draftsData.drafts || [];
    state.events = auditData.events || [];

    $("mode-pill").innerHTML = `<span class="live-dot"></span>${state.mode === "live" ? "LIVE OPENSHELL" : "MOCK MODE"}`;
    renderSandboxes();
    renderInbox();
    renderDrafts();
    renderSummary();
    renderAudit();
  }

  function connectSSE() {
    const es = new EventSource("/api/audit/stream");
    es.onmessage = (msg) => {
      try {
        const data = JSON.parse(msg.data);
        if (data.type === "event" && data.event) {
          refreshAll();
        }
      } catch (_e) {}
    };
  }

  // Event listeners
  $("btn-injection").addEventListener("click", async () => {
    await api("/api/demo/injection", { method: "POST" });
    await refreshAll();
  });

  $("btn-triage").addEventListener("click", async () => {
    await api("/api/demo/triage", { method: "POST" });
    await refreshAll();
  });

  $("btn-reset").addEventListener("click", async () => {
    await api("/api/demo/reset", { method: "POST" });
    await refreshAll();
  });

  $("btn-theme").addEventListener("click", () => {
    const html = document.documentElement;
    html.dataset.theme = html.dataset.theme === "dark" ? "light" : "dark";
  });

  $("btn-show-all-inbox").addEventListener("click", () => {
    state.showAllInbox = !state.showAllInbox;
    renderInbox();
  });

  $("drafts-list").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const act = btn.dataset.act;
    const id = btn.dataset.id;
    btn.disabled = true;
    try {
      if (act === "approve") await api(`/api/approvals/${id}`, { method: "POST" });
      else if (act === "execute") await api(`/api/demo/execute/${id}`, { method: "POST" });
      else if (act === "replay") await api(`/api/demo/replay/${id}`, { method: "POST" });
      else if (act === "expire") await api(`/api/demo/expire/${id}`, { method: "POST" });
      await refreshAll();
    } finally {
      btn.disabled = false;
    }
  });

  // Live 1-second countdown ticker for active 60s keys
  setInterval(() => {
    const hasOpen = state.sandboxes.some((s) => s.egress_state === "WINDOW_OPEN") ||
      state.drafts.some((d) => d.status === "KEY_OPEN");
    if (hasOpen) {
      renderSandboxes();
      renderDrafts();
    }
  }, 1000);

  refreshAll();
  connectSSE();
})();
