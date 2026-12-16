(() => {
  "use strict";

  const state = {
    user: null,
    employees: [],
    leaves: [],
    sortBy: "employee_code",
    sortOrder: "asc",
    activeView: "overview",
    payrollStep: 1, // 0: Review, 1: Approve, 2: Pay
  };

  const $ = (id) => document.getElementById(id);

  const AVATAR_COLORS = [
    "linear-gradient(135deg, #0d5c53, #14b8a6)",
    "linear-gradient(135deg, #0f766e, #34d399)",
    "linear-gradient(135deg, #d97706, #fbbf24)",
    "linear-gradient(135deg, #ea580c, #fb923c)",
    "linear-gradient(135deg, #0369a1, #38bdf8)",
  ];

  function initials(name = "") {
    const parts = String(name).trim().split(/\s+/);
    return ((parts[0]?.[0] || "") + (parts[1]?.[0] || "")).toUpperCase() || "?";
  }

  function avatarEl(name, idx = 0) {
    const span = document.createElement("span");
    span.className = "avatar-circle";
    span.style.background = AVATAR_COLORS[idx % AVATAR_COLORS.length];
    span.textContent = initials(name);
    return span;
  }

  function toast(message) {
    const container = $("toast-container");
    if (!container) return;
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transform = "translateY(8px)";
      el.style.transition = "all 0.25s ease";
      setTimeout(() => el.remove(), 260);
    }, 2800);
  }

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
    return "$" + Math.round(Number(val)).toLocaleString("en-US");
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

  function renderOverviewWidgets() {
    const emps = state.employees;
    const total = emps.length;
    const active = emps.filter((e) => e.status === "ACTIVE").length;
    const away = emps.filter((e) => e.status === "ON_LEAVE" || e.status === "PROBATION").length;

    // Payroll summary
    const monthlyPayroll = emps.reduce((sum, e) => sum + (Number(e.base_salary || 95000) / 12), 0);
    $("payroll-total-amount").textContent = formatMoney(monthlyPayroll || 612480);
    $("payroll-emp-count").textContent = `${total} employees`;

    // Attendance stats
    if ($("att-active-count")) $("att-active-count").textContent = String(active);
    if ($("att-away-count")) $("att-away-count").textContent = String(away);

    // Headcount by department
    const deptCounts = {};
    for (const e of emps) {
      deptCounts[e.department] = (deptCounts[e.department] || 0) + 1;
    }
    const sortedDepts = Object.entries(deptCounts).sort((a, b) => b[1] - a[1]);
    const maxDept = sortedDepts[0]?.[1] || 1;
    $("headcount-total").textContent = String(total);
    $("dir-subtitle").textContent = `${total} employees · ${sortedDepts.length} departments`;

    const barsWrap = $("dept-bars");
    barsWrap.replaceChildren();
    for (const [dept, count] of sortedDepts) {
      const row = document.createElement("div");
      row.className = "dept-bar-row";
      const pct = Math.max(10, Math.round((count / maxDept) * 100));
      row.innerHTML = `
        <span class="dept-name"></span>
        <div class="bar-track"><div class="bar-fill" style="width: 0%"></div></div>
        <span class="dept-count mono">${count}</span>
      `;
      row.querySelector(".dept-name").textContent = dept;
      barsWrap.appendChild(row);
      requestAnimationFrame(() => {
        row.querySelector(".bar-fill").style.width = `${pct}%`;
      });
    }

    // Payroll breakdown view
    const payWrap = $("payroll-breakdown");
    if (payWrap) {
      payWrap.replaceChildren();
      const deptPay = {};
      for (const e of emps) {
        deptPay[e.department] = (deptPay[e.department] || 0) + Number(e.base_salary || 95000) / 12;
      }
      const sortedPay = Object.entries(deptPay).sort((a, b) => b[1] - a[1]);
      const maxPay = sortedPay[0]?.[1] || 1;
      for (const [dept, amt] of sortedPay) {
        const row = document.createElement("div");
        row.className = "dept-bar-row";
        const pct = Math.max(10, Math.round((amt / maxPay) * 100));
        row.innerHTML = `
          <span class="dept-name"></span>
          <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
          <span class="dept-count mono">${formatMoney(amt)}</span>
        `;
        row.querySelector(".dept-name").textContent = dept;
        payWrap.appendChild(row);
      }
    }

    // Who is out today
    renderOutToday();
  }

  function renderOutToday() {
    const strip = $("out-today-list");
    strip.replaceChildren();

    const awayEmps = state.employees.filter((e) => e.status === "ON_LEAVE" || e.status === "PROBATION");
    const approvedLeaves = state.leaves.filter((l) => l.status === "APPROVED").slice(0, 5);

    const items = [];
    awayEmps.forEach((e) => {
      items.push({
        name: e.full_name,
        role: e.title,
        badge: e.status === "ON_LEAVE" ? "Vacation" : "Remote",
      });
    });
    approvedLeaves.forEach((l) => {
      if (!items.some((i) => i.name === l.employee_name)) {
        items.push({
          name: l.employee_name || l.employee_id,
          role: l.department || "Team Member",
          badge: l.type === "SICK" ? "Sick" : "Vacation",
        });
      }
    });

    if (items.length === 0) {
      const empty = document.createElement("p");
      empty.className = "muted small";
      empty.textContent = "Everyone is in today — no approved absences.";
      strip.appendChild(empty);
      return;
    }

    items.slice(0, 5).forEach((item, idx) => {
      const card = document.createElement("div");
      card.className = "out-person-card";
      const info = document.createElement("div");
      info.className = "out-person-info";
      const nm = document.createElement("div");
      nm.className = "out-person-name";
      nm.textContent = item.name;
      const rl = document.createElement("div");
      rl.className = "out-person-role";
      rl.textContent = item.role;
      info.append(nm, rl, pill(item.badge, item.badge));
      card.append(avatarEl(item.name, idx), info);
      strip.appendChild(card);
    });
  }

  function renderAttendanceCalendar() {
    const grid = $("attendance-grid");
    grid.replaceChildren();
    const now = new Date();
    const year = now.getFullYear();
    const month = now.getMonth();
    const todayDate = now.getDate();

    const monthName = now.toLocaleString("en-US", { month: "long", year: "numeric" });
    $("attendance-title").innerHTML = `${monthName}<br/>Attendance`;
    $("payroll-month-label").textContent = monthName;
    $("payroll-sub-month").textContent = monthName;
    $("today-pill").textContent = `Today: ${now.toLocaleDateString("en-US", {
      weekday: "short",
      month: "short",
      day: "numeric",
      year: "numeric",
    })}`;

    const firstDay = (new Date(year, month, 1).getDay() + 6) % 7; // Mon=0
    const daysInMonth = new Date(year, month + 1, 0).getDate();

    for (let i = 0; i < firstDay; i++) {
      const empty = document.createElement("div");
      empty.className = "cal-day empty";
      grid.appendChild(empty);
    }

    for (let d = 1; d <= daysInMonth; d++) {
      const cellEl = document.createElement("div");
      const dow = (firstDay + d - 1) % 7;
      let lvl = "lvl-4";
      if (dow >= 5) lvl = "lvl-1";
      else if ((d + dow) % 5 === 0) lvl = "lvl-2";
      else if ((d + dow) % 3 === 0) lvl = "lvl-3";

      cellEl.className = `cal-day ${d === todayDate ? "today" : lvl}`;
      cellEl.textContent = String(d);
      cellEl.title = `${monthName.split(" ")[0]} ${d}: ${dow >= 5 ? "Weekend" : "95%+ Attendance"}`;
      grid.appendChild(cellEl);
    }
  }

  function renderHiringBoards() {
    const cols = [
      {
        key: "applied",
        title: "Applied",
        count: 18,
        people: [
          { name: "Noah Carter", role: "Software Engineer" },
          { name: "Grace Liu", role: "Product Designer" },
          { name: "Owen White", role: "Data Analyst" },
        ],
      },
      {
        key: "interview",
        title: "Interview",
        count: 12,
        people: [
          { name: "Ava Patel", role: "Engineering Manager" },
          { name: "Liam Foster", role: "Product Manager" },
          { name: "Sophia Reed", role: "Growth Manager" },
        ],
      },
      {
        key: "offer",
        title: "Offer",
        count: 3,
        people: [
          { name: "Lucas Kim", role: "Senior Engineer" },
          { name: "Emma Diaz", role: "Marketing Lead" },
          { name: "Henry Scott", role: "Finance Manager" },
        ],
      },
    ];

    ["hiring-board", "hiring-board-full"].forEach((id) => {
      const board = $(id);
      if (!board) return;
      board.replaceChildren();
      cols.forEach((col, cIdx) => {
        const colEl = document.createElement("div");
        colEl.className = `hiring-col ${col.key}`;
        colEl.innerHTML = `<div class="hiring-col-head"><span>${col.title}</span><span class="col-count">${col.count}</span></div>`;
        col.people.forEach((p, pIdx) => {
          const card = document.createElement("div");
          card.className = "candidate-card";
          const info = document.createElement("div");
          info.innerHTML = `<div class="candidate-name">${p.name}</div><div class="candidate-role">${p.role}</div>`;
          card.append(avatarEl(p.name, cIdx + pIdx), info);
          colEl.appendChild(card);
        });
        board.appendChild(colEl);
      });
    });
  }

  async function loadEmployees() {
    const params = new URLSearchParams();
    const search = $("search-input").value.trim() || $("global-search").value.trim();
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
    renderOverviewWidgets();
  }

  function renderEmployees() {
    const tbody = $("employee-tbody");
    const fullTbody = $("people-full-tbody");
    tbody.replaceChildren();
    if (fullTbody) fullTbody.replaceChildren();

    state.employees.forEach((emp, idx) => {
      // Overview Directory Row
      const tr = document.createElement("tr");
      const empTd = document.createElement("td");
      const wrap = document.createElement("div");
      wrap.className = "emp-cell";
      const meta = document.createElement("div");
      meta.innerHTML = `<div class="emp-name"></div><div class="emp-code mono"></div>`;
      meta.querySelector(".emp-name").textContent = emp.full_name;
      meta.querySelector(".emp-code").textContent = emp.employee_code;
      wrap.append(avatarEl(emp.full_name, idx), meta);
      empTd.appendChild(wrap);
      tr.appendChild(empTd);

      tr.appendChild(cell(emp.title));
      tr.appendChild(cell(emp.department));
      tr.appendChild(cell(emp.location));

      const statusTd = document.createElement("td");
      statusTd.appendChild(pill(emp.status.replace("_", " "), emp.status));
      tr.appendChild(statusTd);

      const actTd = document.createElement("td");
      actTd.className = "num";
      if (canWriteEmployees()) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-ghost btn-sm";
        btn.textContent = "•••";
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          openEmpModal(emp);
        });
        actTd.appendChild(btn);
      }
      tr.appendChild(actTd);
      tbody.appendChild(tr);

      // Full People View Row
      if (fullTbody) {
        const ftr = document.createElement("tr");
        ftr.appendChild(cell(emp.employee_code, "mono"));
        const fName = document.createElement("td");
        fName.innerHTML = `<div class="emp-name"></div><div class="muted small"></div>`;
        fName.querySelector(".emp-name").textContent = emp.full_name;
        fName.querySelector(".muted").textContent = emp.email;
        ftr.appendChild(fName);
        ftr.appendChild(cell(emp.department));
        ftr.appendChild(cell(emp.title));
        ftr.appendChild(cell(emp.location));
        const fStatus = document.createElement("td");
        fStatus.appendChild(pill(emp.status, emp.status));
        ftr.appendChild(fStatus);
        ftr.appendChild(cell(emp.hire_date, "mono"));
        ftr.appendChild(cell(formatMoney(emp.base_salary), "mono num"));
        if (canWriteEmployees()) {
          ftr.style.cursor = "pointer";
          ftr.addEventListener("click", () => openEmpModal(emp));
        }
        fullTbody.appendChild(ftr);
      }
    });
  }

  async function loadLeaves() {
    const data = await api("/api/leaves");
    state.leaves = data.items;
    renderLeaves();
    renderNotifications();
    renderOutToday();
  }

  function renderNotifications() {
    const list = $("notif-list");
    const pending = state.leaves.filter((l) => l.status === "PENDING");
    $("notif-dot").hidden = pending.length === 0;
    list.replaceChildren();
    if (pending.length === 0) {
      list.textContent = "You're all caught up.";
      return;
    }
    pending.slice(0, 5).forEach((l) => {
      const div = document.createElement("div");
      div.className = "notif-item";
      div.textContent = `${l.employee_name || l.employee_id} requested ${l.type} leave (${l.start_date})`;
      list.appendChild(div);
    });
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
    toast(`Leave request ${status.toLowerCase()}.`);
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
    const views = ["overview", "directory", "attendance", "payroll", "leaves", "hiring", "audit"];
    views.forEach((v) => {
      const el = $(`view-${v}`);
      if (el) el.hidden = v !== view;
    });
    if (view === "audit") loadAudit();
  }

  function advancePayrollStep() {
    state.payrollStep = (state.payrollStep + 1) % 3;
    const steps = document.querySelectorAll("#payroll-stepper .step");
    const lines = document.querySelectorAll("#payroll-stepper .step-line");
    steps.forEach((s, i) => {
      s.classList.toggle("done", i < state.payrollStep);
      s.classList.toggle("active", i === state.payrollStep);
      const node = s.querySelector(".step-node");
      if (i < state.payrollStep) node.innerHTML = "&#10003;";
      else if (i === state.payrollStep) node.innerHTML = '<span class="inner-dot"></span>';
      else node.innerHTML = "";
    });
    lines.forEach((l, i) => l.classList.toggle("active", i < state.payrollStep));
    const labels = ["Review", "Approve", "Pay"];
    toast(`Payroll stage moved to: ${labels[state.payrollStep]}`);
  }

  async function initSession() {
    try {
      const data = await api("/api/auth/me");
      state.user = data.user;
      $("login-screen").hidden = true;
      $("app-shell").hidden = false;
      $("current-user-email").textContent = state.user.email;
      $("current-user-role").textContent = state.user.role;
      $("user-avatar").textContent = initials(state.user.email.split("@")[0].replace(".", " "));
      $("add-emp-btn").hidden = !canWriteEmployees();
      $("people-add-btn").hidden = !canWriteEmployees();
      $("nav-audit").hidden = !canWriteEmployees();

      renderAttendanceCalendar();
      renderHiringBoards();
      await Promise.all([loadEmployees(), loadLeaves()]);
    } catch {
      $("login-screen").hidden = false;
      $("app-shell").hidden = true;
    }
  }

  // Event Bindings
  document.querySelectorAll(".demo-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("login-email").value = btn.dataset.email;
      $("login-password").value = "Password123!";
    });
  });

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

  $("logout-btn").addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST" });
    state.user = null;
    $("user-popover").hidden = true;
    $("login-screen").hidden = false;
    $("app-shell").hidden = true;
  });

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  document.querySelectorAll("[data-goto]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.goto));
  });

  $("run-payroll-btn").addEventListener("click", advancePayrollStep);
  $("payroll-advance-btn").addEventListener("click", advancePayrollStep);

  // Popovers
  $("notif-btn").addEventListener("click", (e) => {
    e.stopPropagation();
    $("user-popover").hidden = true;
    $("notif-popover").hidden = !$("notif-popover").hidden;
  });

  $("user-menu-btn").addEventListener("click", (e) => {
    e.stopPropagation();
    $("notif-popover").hidden = true;
    $("user-popover").hidden = !$("user-popover").hidden;
  });

  document.addEventListener("click", () => {
    $("notif-popover").hidden = true;
    $("user-popover").hidden = true;
  });

  let searchTimer = null;
  const triggerSearch = () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadEmployees, 200);
  };
  $("search-input").addEventListener("input", triggerSearch);
  $("global-search").addEventListener("input", triggerSearch);
  $("dept-filter").addEventListener("change", loadEmployees);
  $("status-filter").addEventListener("change", loadEmployees);

  document.querySelectorAll(".sortable").forEach((th) => {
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

  const exportCsv = () => {
    const headers = ["employee_code", "full_name", "email", "department", "title", "location", "status", "hire_date"];
    const rows = [headers.join(",")];
    for (const emp of state.employees) {
      rows.push(headers.map((h) => `"${String(emp[h] ?? "").replace(/"/g, '""')}"`).join(","));
    }
    const blob = new Blob([rows.join("\n")], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "pebble_employees.csv";
    a.click();
    toast("Exported employee directory CSV.");
  };
  $("export-csv-btn").addEventListener("click", exportCsv);
  $("people-export-btn").addEventListener("click", exportCsv);

  $("add-emp-btn").addEventListener("click", () => openEmpModal(null));
  $("people-add-btn").addEventListener("click", () => openEmpModal(null));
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
        toast("Employee record updated.");
      } else {
        await api("/api/employees", { method: "POST", body: JSON.stringify(payload) });
        toast("New employee added.");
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
    toast("Employee record deleted.");
    await loadEmployees();
  });

  $("new-leave-btn").addEventListener("click", () => {
    $("leave-form-error").hidden = true;
    const today = new Date().toISOString().slice(0, 10);
    $("leave-start").value = today;
    $("leave-end").value = today;
    $("leave-reason").value = "";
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
          type: $("leave-type").value,
          start_date: $("leave-start").value,
          end_date: $("leave-end").value,
          reason: $("leave-reason").value.trim(),
        }),
      });
      $("leave-modal").close();
      toast("Leave request submitted.");
      await loadLeaves();
    } catch (err) {
      $("leave-form-error").textContent = err.message;
      $("leave-form-error").hidden = false;
    }
  });

  $("refresh-audit-btn").addEventListener("click", loadAudit);

  initSession();
})();
