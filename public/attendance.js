(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);

  async function api(url, options = {}) {
    const res = await fetch(url, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
    return data;
  }

  async function initAttendanceUI() {
    const view = $("view-attendance");
    if (!view || view.dataset.wired) return;
    view.dataset.wired = "1";

    const panel = document.createElement("div");
    panel.className = "panel";
    panel.style.marginTop = "16px";
    panel.innerHTML = `
      <div class="toolbar">
        <h2 class="panel-title">QR Attendance Check-In &amp; Records</h2>
        <div class="toolbar-actions">
          <a href="/api/attendance/export" class="btn btn-ghost">Export CSV</a>
          <button id="att-new-session-btn" type="button" class="btn btn-primary" hidden>+ New Session</button>
        </div>
      </div>
      <div style="padding:14px 16px;display:flex;gap:10px;flex-wrap:wrap;border-bottom:1px solid var(--border);">
        <input id="att-qr-input" type="text" placeholder="Paste QR check-in token..." style="max-width:360px;" />
        <button id="att-checkin-btn" type="button" class="btn btn-primary">Check In</button>
        <span id="att-status-msg" class="small" style="align-self:center;"></span>
      </div>
      <div id="att-sessions-box" style="padding:12px 16px;border-bottom:1px solid var(--border);display:flex;gap:8px;flex-wrap:wrap;"></div>
      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Session</th><th>Employee</th><th>Department</th><th>Status</th><th>Checked In (UTC)</th><th>Correction</th></tr></thead>
          <tbody id="att-records-tbody"></tbody>
        </table>
      </div>
    `;
    view.appendChild(panel);

    const { user } = await api("/api/auth/me");
    const canManage = ["ADMIN", "HR_MANAGER", "DEPARTMENT_LEAD"].includes(user.role);
    const canCorrect = ["ADMIN", "HR_MANAGER"].includes(user.role);
    $("att-new-session-btn").hidden = !canManage;

    async function refresh() {
      const [{ items: sessions }, { items: records }] = await Promise.all([
        api("/api/attendance/sessions"),
        api("/api/attendance/records"),
      ]);

      const sBox = $("att-sessions-box");
      sBox.replaceChildren();
      for (const s of sessions.slice(0, 5)) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "btn btn-sm btn-ghost";
        chip.textContent = `${s.title} (${s.session_date} ${s.window_start}-${s.window_end})`;
        if (canManage) {
          chip.addEventListener("click", async () => {
            const { token, expires_in } = await api(`/api/attendance/sessions/${s.id}/qr`);
            $("att-qr-input").value = token;
            $("att-status-msg").textContent = `QR token generated (expires in ${expires_in}s).`;
          });
        }
        sBox.appendChild(chip);
      }

      const tbody = $("att-records-tbody");
      tbody.replaceChildren();
      for (const r of records) {
        const tr = document.createElement("tr");
        [r.session_title, r.employee_name, r.department, r.status, r.checked_in_at].forEach((val) => {
          const td = document.createElement("td");
          td.textContent = String(val || "-");
          tr.appendChild(td);
        });
        const corrTd = document.createElement("td");
        if (canCorrect) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "btn btn-sm btn-ghost";
          btn.textContent = r.correction_reason ? `Edited: ${r.correction_reason}` : "Correct";
          btn.addEventListener("click", async () => {
            const nextStatus = window.prompt("Status (PRESENT, LATE, ABSENT, EXCUSED):", r.status);
            const reason = window.prompt("Correction reason:");
            if (nextStatus && reason) {
              await api(`/api/attendance/records/${r.id}`, {
                method: "PATCH",
                body: JSON.stringify({ status: nextStatus.trim().toUpperCase(), reason: reason.trim() }),
              });
              refresh();
            }
          });
          corrTd.appendChild(btn);
        } else {
          corrTd.textContent = r.correction_reason || "-";
        }
        tr.appendChild(corrTd);
        tbody.appendChild(tr);
      }
    }

    $("att-checkin-btn").addEventListener("click", async () => {
      const token = $("att-qr-input").value.trim();
      if (!token) return;
      try {
        await api("/api/attendance/check-in", { method: "POST", body: JSON.stringify({ qr_token: token }) });
        $("att-status-msg").textContent = "Checked in successfully.";
        $("att-qr-input").value = "";
        refresh();
      } catch (err) {
        $("att-status-msg").textContent = err.message;
      }
    });

    $("att-new-session-btn").addEventListener("click", async () => {
      const title = window.prompt("Session title:", "Daily Standup");
      if (!title) return;
      const today = new Date().toISOString().slice(0, 10);
      await api("/api/attendance/sessions", {
        method: "POST",
        body: JSON.stringify({ title: title.trim(), session_date: today, window_start: "00:00", window_end: "23:59" }),
      });
      refresh();
    });

    refresh();
  }

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.dataset.view === "attendance") initAttendanceUI().catch(() => {});
    });
  });
})();
