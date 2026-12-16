(() => {
  "use strict";

  const state = {
    user: null,
    employees: [],
    leaves: [],
    sortBy: "employee_code",
    sortOrder: "asc",
    activeView: "directory",
  };

  const $ = (id) => document.getElementById(id);

  async function api(url, options = {}) {
    const res = await fetch(url, {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Request failed (${res.status})`);
    }
    return data;
  }

  function cell(text, className = "") {
    const td = document.createElement("td");
    if (className) td.className = className;
    td.textContent = text;
    return td;
  }

  function pill(text, kind) {
    const span = document.createElement("span");
    span.className = `pill pill-${kind}`;
    span.textContent = text;
    return span;
  }

  function formatMoney(val) {
    if (val === null || val === undefined) return "Redacted";
    return "$" + Number(val).toLocaleString("en-US");
  }

  function canWriteEmployees() {
    return state.user && (state.user.role === "ADMIN" || state.user.role === "HR_MANAGER");
  }

  function canReviewLeaves() {
    return (
      state.user &&
      (state.user.role === "ADMIN" ||
        state.user.role === "HR_MANAGER" ||
        state.user.role === "DEPARTMENT_LEAD")
    );
  }

  function updateKPIs() {
    const total = state.employees.length;
    const active = state.employees.filter((e) => e.status === "ACTIVE").length;
    const away = state.employees.filter((e) => e.status === "ON_LEAVE" || e.status === "PROBATION").length;
    const pending = state.leaves.filter((l) => l.status === "PENDING").length;
    $("kpi-total").textContent = String(total);
    $("kpi-active").textContent = String(active);
    $("kpi-away").textContent = String(away);
    $("kpi-pending").textContent = String(pending);
  }

  async function loadEmployees() {
    const params = new URLSearchParams();
    const search = $("search-input").value.trim();
    const dept = $("dept-filter").value;
    const status = $("status-filter").value;
    if (search) params.set("search", search);
    if (dept) params.set("department", dept);
    if (status) params.set("status", status);
    params.set("sort_by", state.sortBy);
    params.set("sort_order", state.sortOrder);

    const data = await api(`/api/employees?${params.toString()}`);
    state.employees = data.items;
    renderEmployees();
    updateKPIs();
  }

  function renderEmployees() {
    const tbody = $("employee-tbody");
    tbody.replaceChildren();

    for (const emp of state.employees) {
      const tr = document.createElement("tr");
      tr.appendChild(cell(emp.employee_code, "mono"));

      const nameTd = document.createElement("td");
      const strong = document.createElement("div");
      strong.textContent = emp.full_name;
      const email = document.createElement("div");
      email.className = "muted small";
      email.textContent = emp.email;
      nameTd.append(strong, email);
      tr.appendChild(nameTd);

      tr.appendChild(cell(emp.department));
      tr.appendChild(cell(emp.title));
      tr.appendChild(cell(emp.location));

      const statusTd = document.createElement("td");
      statusTd.appendChild(pill(emp.status, emp.status));
      tr.appendChild(statusTd);

      tr.appendChild(cell(emp.hire_date, "mono"));
      tr.appendChild(cell(formatMoney(emp.base_salary), "mono num"));

      if (canWriteEmployees()) {
        tr.addEventListener("click", () => openEmpModal(emp));
      }
      tbody.appendChild(tr);
    }
  }

  async function loadLeaves() {
    const data = await api("/api/leaves");
    state.leaves = data.items;
    renderLeaves();
    updateKPIs();
  }

  function renderLeaves() {
    const tbody = $("leave-tbody");
    tbody.replaceChildren();

    for (const lv of state.leaves) {
      const tr = document.createElement("tr");
      tr.appendChild(cell(lv.employee_name || lv.employee_id));
      tr.appendChild(cell(lv.department || "-"));
      tr.appendChild(cell(lv.type, "mono"));
      tr.appendChild(cell(`${lv.start_date} -> ${lv.end_date}`, "mono"));
      tr.appendChild(cell(lv.reason));

      const statusTd = document.createElement("td");
      statusTd.appendChild(pill(lv.status, lv.status));
      tr.appendChild(statusTd);

      const actionTd = document.createElement("td");
      if (lv.status === "PENDING" && canReviewLeaves()) {
        const approveBtn = document.createElement("button");
        approveBtn.type = "button";
        approveBtn.className = "btn btn-sm btn-primary";
        approveBtn.textContent = "Approve";
        approveBtn.addEventListener("click", () => reviewLeave(lv.id, "APPROVED"));

        const rejectBtn = document.createElement("button");
        rejectBtn.type = "button";
        rejectBtn.className = "btn btn-sm btn-ghost";
        rejectBtn.textContent = "Reject";
        rejectBtn.style.marginLeft = "6px";
        rejectBtn.addEventListener("click", () => reviewLeave(lv.id, "REJECTED"));

        actionTd.append(approveBtn, rejectBtn);
      } else {
        actionTd.textContent = lv.reviewer_note || "-";
        actionTd.className = "muted small";
      }
      tr.appendChild(actionTd);
      tbody.appendChild(tr);
    }
  }

  async function reviewLeave(leaveId, status) {
    await api(`/api/leaves/${leaveId}/review`, {
      method: "PATCH",
      body: JSON.stringify({ status, reviewer_note: `Marked ${status} via EMS` }),
    });
    await loadLeaves();
  }

  async function loadAudit() {
    if (!canWriteEmployees()) return;
    const data = await api("/api/audit-logs?limit=50");
    const tbody = $("audit-tbody");
    tbody.replaceChildren();
    for (const row of data.items) {
      const tr = document.createElement("tr");
      tr.appendChild(cell(row.created_at, "mono small"));
      tr.appendChild(cell(row.actor_email, "small"));
      tr.appendChild(cell(row.action, "mono small"));
      tr.appendChild(cell(`${row.target_type}:${row.target_id}`, "mono small"));
      tr.appendChild(cell(row.details, "small"));
      tr.appendChild(cell(row.ip_address, "mono small"));
      tbody.appendChild(tr);
    }
  }

  function openEmpModal(emp = null) {
    $("emp-form-error").hidden = true;
    $("emp-id").value = emp ? emp.id : "";
    $("emp-modal-title").textContent = emp ? `Edit ${emp.employee_code}` : "Add Employee";
    $("emp-name").value = emp ? emp.full_name : "";
    $("emp-email").value = emp ? emp.email : "";
    $("emp-dept").value = emp ? emp.department : "Engineering";
    $("emp-title").value = emp ? emp.title : "";
    $("emp-role").value = emp ? emp.role : "EMPLOYEE";
    $("emp-status").value = emp ? emp.status : "ACTIVE";
    $("emp-location").value = emp ? emp.location : "";
    $("emp-hire").value = emp ? emp.hire_date : new Date().toISOString().slice(0, 10);
    $("emp-salary").value = emp && emp.base_salary ? emp.base_salary : 95000;

    const canDelete = emp && state.user && state.user.role === "ADMIN" && emp.id !== state.user.eid;
    $("delete-emp-btn").hidden = !canDelete;
    $("emp-modal").showModal();
  }

  function switchView(view) {
    state.activeView = view;
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === view);
    });
    $("view-directory").hidden = view !== "directory";
    $("view-leaves").hidden = view !== "leaves";
    $("view-audit").hidden = view !== "audit";
    if (view === "audit") loadAudit();
  }

  async function initSession() {
    try {
      const data = await api("/api/auth/me");
      state.user = data.user;
      $("login-screen").hidden = true;
      $("app-shell").hidden = false;
      $("current-user-email").textContent = state.user.email;
      $("current-user-role").textContent = state.user.role;
      $("add-emp-btn").hidden = !canWriteEmployees();
      $("nav-audit").hidden = !canWriteEmployees();
      await Promise.all([loadEmployees(), loadLeaves()]);
    } catch {
      $("login-screen").hidden = false;
      $("app-shell").hidden = true;
    }
  }

  // Event Listeners
  $("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("login-error").hidden = true;
    try {
      await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({
          email: $("login-email").value.trim(),
          password: $("login-password").value,
        }),
      });
      await initSession();
    } catch (err) {
      $("login-error").textContent = err.message;
      $("login-error").hidden = false;
    }
  });

  document.querySelectorAll(".demo-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("login-email").value = btn.dataset.email;
      $("login-password").value = "Password123!";
    });
  });

  $("logout-btn").addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST" });
    state.user = null;
    $("app-shell").hidden = true;
    $("login-screen").hidden = false;
  });

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  $("search-input").addEventListener("input", () => loadEmployees());
  $("dept-filter").addEventListener("change", () => loadEmployees());
  $("status-filter").addEventListener("change", () => loadEmployees());

  document.querySelectorAll("th.sortable").forEach((th) => {
    th.addEventListener("click", () => {
      const col = th.dataset.sort;
      if (state.sortBy === col) {
        state.sortOrder = state.sortOrder === "asc" ? "desc" : "asc";
      } else {
        state.sortBy = col;
        state.sortOrder = "asc";
      }
      loadEmployees();
    });
  });

  $("add-emp-btn").addEventListener("click", () => openEmpModal(null));
  $("close-emp-modal").addEventListener("click", () => $("emp-modal").close());
  $("cancel-emp-modal").addEventListener("click", () => $("emp-modal").close());

  $("emp-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("emp-form-error").hidden = true;
    const id = $("emp-id").value;
    const payload = {
      full_name: $("emp-name").value.trim(),
      email: $("emp-email").value.trim(),
      department: $("emp-dept").value,
      title: $("emp-title").value.trim(),
      role: $("emp-role").value,
      status: $("emp-status").value,
      location: $("emp-location").value.trim(),
      hire_date: $("emp-hire").value,
      base_salary: Number($("emp-salary").value),
    };
    try {
      if (id) {
        await api(`/api/employees/${id}`, { method: "PATCH", body: JSON.stringify(payload) });
      } else {
        await api("/api/employees", { method: "POST", body: JSON.stringify(payload) });
      }
      $("emp-modal").close();
      await loadEmployees();
    } catch (err) {
      $("emp-form-error").textContent = err.message;
      $("emp-form-error").hidden = false;
    }
  });

  $("delete-emp-btn").addEventListener("click", async () => {
    const id = $("emp-id").value;
    if (!id) return;
    await api(`/api/employees/${id}`, { method: "DELETE" });
    $("emp-modal").close();
    await loadEmployees();
  });

  $("new-leave-btn").addEventListener("click", () => {
    $("leave-form-error").hidden = true;
    $("leave-modal").showModal();
  });
  $("close-leave-modal").addEventListener("click", () => $("leave-modal").close());
  $("cancel-leave-modal").addEventListener("click", () => $("leave-modal").close());

  $("leave-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("leave-form-error").hidden = true;
    try {
      await api("/api/leaves", {
        method: "POST",
        body: JSON.stringify({
          employee_id: state.user.eid,
          type: $("leave-type").value,
          start_date: $("leave-start").value,
          end_date: $("leave-end").value,
          reason: $("leave-reason").value.trim(),
        }),
      });
      $("leave-modal").close();
      await loadLeaves();
    } catch (err) {
      $("leave-form-error").textContent = err.message;
      $("leave-form-error").hidden = false;
    }
  });

  $("refresh-audit-btn").addEventListener("click", () => loadAudit());

  $("export-csv-btn").addEventListener("click", () => {
    const headers = ["Code", "Name", "Email", "Department", "Title", "Location", "Status", "HireDate"];
    const rows = state.employees.map((e) =>
      [e.employee_code, e.full_name, e.email, e.department, e.title, e.location, e.status, e.hire_date]
        .map((v) => `"${String(v).replace(/"/g, '""')}"`)
        .join(",")
    );
    const csv = [headers.join(","), ...rows].join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "meridian-employees.csv";
    a.click();
    URL.revokeObjectURL(url);
  });

  initSession();
})();
