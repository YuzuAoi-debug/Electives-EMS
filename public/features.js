(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);

  async function api(url, options = {}) {
    const res = await fetch(url, {
      credentials: "same-origin",
      headers: options.body instanceof FormData ? {} : { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
    return data;
  }

  function renderBars(containerId, items, labelKey, valueKey) {
    const box = $(containerId);
    if (!box) return;
    box.replaceChildren();
    const maxVal = Math.max(1, ...items.map((i) => i[valueKey]));
    for (const item of items) {
      const row = document.createElement("div");
      row.className = "bar-row";
      const lbl = document.createElement("span");
      lbl.textContent = item[labelKey];
      const track = document.createElement("div");
      track.className = "bar-track";
      const fill = document.createElement("div");
      fill.className = "bar-fill";
      fill.style.width = `${Math.round((item[valueKey] / maxVal) * 100)}%`;
      track.appendChild(fill);
      const val = document.createElement("span");
      val.className = "mono";
      val.textContent = String(item[valueKey]);
      row.append(lbl, track, val);
      box.appendChild(row);
    }
  }

  async function loadAnalytics() {
    try {
      const data = await api("/api/analytics");
      renderBars("chart-dept", data.by_department, "department", "count");
      renderBars("chart-status", data.by_status, "status", "count");
      renderBars("chart-leaves", data.monthly_leaves, "month", "count");

      const panel = $("salary-band-panel");
      const tbody = $("salary-band-tbody");
      if (data.salary_bands && panel && tbody) {
        panel.hidden = false;
        tbody.replaceChildren();
        for (const row of data.salary_bands) {
          const tr = document.createElement("tr");
          [row.department, row.count, `$${row.min.toLocaleString()}`, `$${row.avg.toLocaleString()}`, `$${row.max.toLocaleString()}`].forEach((t, idx) => {
            const td = document.createElement("td");
            if (idx > 0) td.className = "num mono";
            td.textContent = String(t);
            tr.appendChild(td);
          });
          tbody.appendChild(tr);
        }
      }
    } catch {
      // Ignore if unauthenticated
    }
  }

  async function loadOrgChart() {
    const tree = $("org-tree");
    if (!tree) return;
    try {
      const { items } = await api("/api/employees");
      const byMgr = new Map();
      const ids = new Set(items.map((e) => e.id));
      for (const e of items) {
        const key = e.manager_id && ids.has(e.manager_id) ? e.manager_id : "__root__";
        if (!byMgr.has(key)) byMgr.set(key, []);
        byMgr.get(key).push(e);
      }

      function buildNode(emp) {
        const wrap = document.createElement("div");
        const node = document.createElement("div");
        node.className = "org-node";
        const left = document.createElement("div");
        left.textContent = `${emp.full_name} — ${emp.title}`;
        const right = document.createElement("span");
        right.className = "pill";
        right.textContent = emp.department;
        node.append(left, right);
        wrap.appendChild(node);

        const kids = byMgr.get(emp.id) || [];
        if (kids.length) {
          const kidsWrap = document.createElement("div");
          kidsWrap.className = "org-children";
          kids.forEach((k) => kidsWrap.appendChild(buildNode(k)));
          wrap.appendChild(kidsWrap);
        }
        return wrap;
      }

      tree.replaceChildren();
      (byMgr.get("__root__") || []).forEach((r) => tree.appendChild(buildNode(r)));
    } catch {
      // Ignore if unauthenticated
    }
  }

  async function refreshBadgeAndRoleUI() {
    try {
      const { user } = await api("/api/auth/me");
      const canWrite = user.role === "ADMIN" || user.role === "HR_MANAGER";
      if ($("import-csv-btn")) $("import-csv-btn").hidden = !canWrite;
      if (["ADMIN", "HR_MANAGER", "DEPARTMENT_LEAD"].includes(user.role)) {
        const { items } = await api("/api/leaves");
        const pending = items.filter((l) => l.status === "PENDING").length;
        const badge = $("pending-badge");
        if (badge) {
          badge.textContent = String(pending);
          badge.hidden = pending === 0;
        }
      }
    } catch {
      // Not logged in
    }
  }

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const view = btn.dataset.view;
      if ($("view-analytics")) $("view-analytics").hidden = view !== "analytics";
      if ($("view-orgchart")) $("view-orgchart").hidden = view !== "orgchart";
      if (view === "analytics") loadAnalytics();
      if (view === "orgchart") loadOrgChart();
      refreshBadgeAndRoleUI();
    });
  });

  if ($("print-pdf-btn")) $("print-pdf-btn").addEventListener("click", () => window.print());
  if ($("change-pw-btn")) $("change-pw-btn").addEventListener("click", () => $("pw-modal").showModal());
  if ($("close-pw-modal")) $("close-pw-modal").addEventListener("click", () => $("pw-modal").close());
  if ($("cancel-pw-modal")) $("cancel-pw-modal").addEventListener("click", () => $("pw-modal").close());

  if ($("pw-form")) {
    $("pw-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      $("pw-form-error").hidden = true;
      try {
        await api("/api/auth/password", {
          method: "PATCH",
          body: JSON.stringify({
            current_password: $("pw-current").value,
            new_password: $("pw-new").value,
          }),
        });
        $("pw-modal").close();
        $("pw-form").reset();
      } catch (err) {
        $("pw-form-error").textContent = err.message;
        $("pw-form-error").hidden = false;
      }
    });
  }

  if ($("import-csv-btn")) $("import-csv-btn").addEventListener("click", () => $("import-modal").showModal());
  if ($("close-import-modal")) $("close-import-modal").addEventListener("click", () => $("import-modal").close());
  if ($("cancel-import-modal")) $("cancel-import-modal").addEventListener("click", () => $("import-modal").close());

  if ($("import-form")) {
    $("import-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const file = $("import-file").files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      const resEl = $("import-result");
      try {
        const data = await api("/api/employees/import", { method: "POST", body: fd });
        resEl.textContent = `Imported ${data.imported} employees. Errors: ${data.errors.length}`;
        resEl.hidden = false;
      } catch (err) {
        resEl.textContent = err.message;
        resEl.hidden = false;
      }
    });
  }

  // Badge/role UI refreshes on navigation to avoid duplicate Supabase calls on page load.
})();
