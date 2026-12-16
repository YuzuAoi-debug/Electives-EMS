(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);

  const chatState = {
    me: null,
    activeConvId: null,
    activeConvType: null,
    pollTimer: null,
    offset: 0,
  };

  async function api(url, options = {}) {
    const isForm = options.body instanceof FormData;
    const res = await fetch(url, {
      credentials: "same-origin",
      headers: isForm ? {} : { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
    return data;
  }

  async function ensureMe() {
    if (!chatState.me) {
      const { user } = await api("/api/auth/me");
      chatState.me = user;
    }
    return chatState.me;
  }

  function avatarThumb(empId, name, hasAvatar) {
    const wrap = document.createElement("span");
    wrap.style.cssText = "width:28px;height:28px;border-radius:50%;overflow:hidden;display:inline-grid;place-items:center;background:var(--bg);border:1px solid var(--border);font-size:11px;font-weight:700;flex-shrink:0;";
    const initials = (name || "?").split(" ").map((s) => s[0]).join("").slice(0, 2).toUpperCase();
    wrap.textContent = initials;
    if (hasAvatar && empId) {
      const img = document.createElement("img");
      img.src = `/api/employees/${empId}/avatar`;
      img.alt = name || "Avatar";
      img.style.cssText = "width:100%;height:100%;object-fit:cover;";
      img.onload = () => {
        wrap.textContent = "";
        wrap.appendChild(img);
      };
    }
    return wrap;
  }

  function convTitle(conv, meEid) {
    if (conv.type === "GROUP") return conv.name || "Group Chat";
    const peer = (conv.members || []).find((m) => m.id !== meEid);
    return peer ? peer.full_name : "Direct Chat";
  }

  async function loadConversations() {
    const me = await ensureMe();
    const { items } = await api("/api/chat/conversations");
    const list = $("chat-conv-list");
    if (!list) return;
    list.replaceChildren();

    let totalUnread = 0;
    if (!items.length) {
      const empty = document.createElement("p");
      empty.className = "muted small";
      empty.style.padding = "14px";
      empty.textContent = "No conversations yet. Start a direct or group chat.";
      list.appendChild(empty);
    }

    for (const c of items) {
      totalUnread += c.unread_count || 0;
      const item = document.createElement("div");
      item.className = `chat-conv-item${c.id === chatState.activeConvId ? " active" : ""}`;
      const peer = (c.members || []).find((m) => m.id !== me.eid);
      const thumb = avatarThumb(peer ? peer.id : null, convTitle(c, me.eid), peer && peer.avatar_path);
      const left = document.createElement("div");
      left.style.cssText = "display:flex;align-items:center;gap:10px;min-width:0;";
      const txt = document.createElement("div");
      txt.style.minWidth = "0";
      const name = document.createElement("div");
      name.className = "chat-conv-name";
      name.textContent = convTitle(c, me.eid);
      const prev = document.createElement("div");
      prev.className = "chat-conv-preview";
      prev.textContent = c.last_message ? `${c.last_message.sender_name}: ${c.last_message.body}` : "No messages yet";
      txt.append(name, prev);
      left.append(thumb, txt);
      item.appendChild(left);

      if (c.unread_count > 0) {
        const badge = document.createElement("span");
        badge.className = "badge";
        badge.textContent = String(c.unread_count);
        item.appendChild(badge);
      }

      item.addEventListener("click", () => selectConversation(c));
      list.appendChild(item);
    }

    const navBadge = $("chat-unread-badge");
    if (navBadge) {
      navBadge.textContent = String(totalUnread);
      navBadge.hidden = totalUnread === 0;
    }
  }

  async function selectConversation(conv) {
    const me = await ensureMe();
    chatState.activeConvId = conv.id;
    chatState.activeConvType = conv.type;
    chatState.offset = 0;
    $("chat-active-title").textContent = convTitle(conv, me.eid);
    $("chat-add-member-btn").hidden = conv.type !== "GROUP";
    $("chat-send-form").hidden = false;
    try {
      await api(`/api/chat/conversations/${conv.id}/read`, { method: "POST" });
      await loadMessages();
      await loadConversations();
    } catch (err) {
      const box = $("chat-messages");
      box.replaceChildren();
      const p = document.createElement("p");
      p.className = "error-text";
      p.textContent = err.message;
      box.appendChild(p);
    }
  }

  async function loadMessages(appendOlder = false) {
    if (!chatState.activeConvId) return;
    const me = await ensureMe();
    const { items } = await api(`/api/chat/conversations/${chatState.activeConvId}/messages?limit=30&offset=${chatState.offset}`);
    const box = $("chat-messages");
    if (!appendOlder) box.replaceChildren();

    if (items.length === 30) {
      const olderBtn = document.createElement("button");
      olderBtn.type = "button";
      olderBtn.className = "btn btn-sm btn-ghost";
      olderBtn.textContent = "Load older messages";
      olderBtn.addEventListener("click", () => {
        chatState.offset += 30;
        loadMessages(true);
      });
      box.prepend(olderBtn);
    }

    for (const m of items) {
      const bubble = document.createElement("div");
      bubble.className = `msg-bubble${m.sender_id === me.eid ? " own" : ""}`;
      const meta = document.createElement("div");
      meta.className = "msg-meta";
      const who = document.createElement("span");
      who.textContent = `${m.sender_name} · ${m.created_at.slice(11, 16)}${m.edited_at ? " (edited)" : ""}`;
      meta.appendChild(who);

      if (m.sender_id === me.eid && !m.deleted_at) {
        const acts = document.createElement("span");
        acts.className = "msg-actions";
        const editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.textContent = "Edit";
        editBtn.addEventListener("click", async () => {
          const next = window.prompt("Edit message:", m.body);
          if (next && next.trim()) {
            await api(`/api/chat/messages/${m.id}`, { method: "PATCH", body: JSON.stringify({ body: next.trim() }) });
            loadMessages();
          }
        });
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.textContent = "Delete";
        delBtn.addEventListener("click", async () => {
          await api(`/api/chat/messages/${m.id}`, { method: "DELETE" });
          loadMessages();
        });
        acts.append(editBtn, delBtn);
        meta.appendChild(acts);
      }

      const body = document.createElement("div");
      body.textContent = m.body;
      bubble.append(meta, body);
      box.appendChild(bubble);
    }
    if (!appendOlder) box.scrollTop = box.scrollHeight;
  }

  async function loadSettings() {
    const me = await ensureMe();
    const initials = me.email.slice(0, 2).toUpperCase();
    $("settings-avatar-fallback").textContent = initials;
    const img = $("settings-avatar-img");
    img.src = `/api/employees/${me.eid}/avatar?t=${Date.now()}`;
    img.onload = () => {
      img.hidden = false;
      $("settings-avatar-fallback").hidden = true;
    };
    img.onerror = () => {
      img.hidden = true;
      $("settings-avatar-fallback").hidden = false;
    };
  }

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const view = btn.dataset.view;
      if ($("view-chat")) $("view-chat").hidden = view !== "chat";
      if ($("view-settings")) $("view-settings").hidden = view !== "settings";

      if (chatState.pollTimer) {
        clearInterval(chatState.pollTimer);
        chatState.pollTimer = null;
      }
      if (view === "chat") {
        loadConversations().catch(() => {});
        chatState.pollTimer = setInterval(() => {
          loadConversations().catch(() => {});
          if (chatState.activeConvId) loadMessages().catch(() => {});
        }, 5000);
      }
      if (view === "settings") loadSettings().catch(() => {});
    });
  });

  if ($("chat-send-form")) {
    $("chat-send-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = $("chat-message-input");
      const text = input.value.trim();
      if (!text || !chatState.activeConvId) return;
      await api(`/api/chat/conversations/${chatState.activeConvId}/messages`, {
        method: "POST",
        body: JSON.stringify({ body: text }),
      });
      input.value = "";
      await loadMessages();
      await loadConversations();
    });
  }

  async function openPicker(mode) {
    const me = await ensureMe();
    const { items } = await api("/api/employees");
    const peers = items.filter((e) => e.id !== me.eid);
    const list = $("chat-picker-list");
    list.replaceChildren();

    $("chat-group-name-wrap").hidden = mode !== "group";
    $("confirm-chat-picker").hidden = mode !== "group";
    $("chat-group-name-input").value = "";
    $("chat-picker-title").textContent =
      mode === "direct" ? "Start Direct Chat" : mode === "group" ? "Create Group Chat" : "Add Member to Group";

    const selectedIds = new Set();
    for (const p of peers) {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "demo-btn";
      row.style.cssText = "display:flex;align-items:center;gap:10px;width:100%;text-align:left;";
      const lbl = document.createElement("span");
      lbl.textContent = `${p.full_name} — ${p.department}`;
      row.append(avatarThumb(p.id, p.full_name, p.avatar_path), lbl);

      if (mode === "group") {
        row.addEventListener("click", () => {
          if (selectedIds.has(p.id)) {
            selectedIds.delete(p.id);
            row.style.borderColor = "";
          } else {
            selectedIds.add(p.id);
            row.style.borderColor = "var(--accent)";
          }
        });
      } else if (mode === "direct") {
        row.addEventListener("click", async () => {
          $("chat-picker-modal").close();
          const { item } = await api("/api/chat/conversations/direct", { method: "POST", body: JSON.stringify({ peer_id: p.id }) });
          await selectConversation(item);
        });
      } else {
        row.addEventListener("click", async () => {
          $("chat-picker-modal").close();
          await api(`/api/chat/conversations/${chatState.activeConvId}/members`, {
            method: "POST",
            body: JSON.stringify({ employee_id: p.id }),
          });
          await loadConversations();
        });
      }
      list.appendChild(row);
    }

    $("confirm-chat-picker").onclick = async () => {
      const name = $("chat-group-name-input").value.trim();
      if (name.length < 2 || selectedIds.size === 0) return;
      $("chat-picker-modal").close();
      const { item } = await api("/api/chat/conversations/group", {
        method: "POST",
        body: JSON.stringify({ name, member_ids: Array.from(selectedIds) }),
      });
      await selectConversation(item);
    };

    $("chat-picker-modal").showModal();
  }

  if ($("close-chat-picker")) $("close-chat-picker").addEventListener("click", () => $("chat-picker-modal").close());
  if ($("cancel-chat-picker")) $("cancel-chat-picker").addEventListener("click", () => $("chat-picker-modal").close());

  if ($("new-direct-btn")) $("new-direct-btn").addEventListener("click", () => openPicker("direct"));
  if ($("new-group-btn")) $("new-group-btn").addEventListener("click", () => openPicker("group"));
  if ($("chat-add-member-btn")) $("chat-add-member-btn").addEventListener("click", () => openPicker("add"));

  if ($("avatar-form")) {
    $("avatar-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const file = $("avatar-file-input").files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      const statusEl = $("avatar-status");
      try {
        await api("/api/profile/avatar", { method: "POST", body: fd });
        statusEl.textContent = "Avatar updated.";
        statusEl.hidden = false;
        await loadSettings();
      } catch (err) {
        statusEl.textContent = err.message;
        statusEl.hidden = false;
      }
    });
  }

  if ($("settings-pw-form")) {
    $("settings-pw-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const statusEl = $("settings-pw-status");
      try {
        await api("/api/auth/password", {
          method: "PATCH",
          body: JSON.stringify({
            current_password: $("settings-pw-current").value,
            new_password: $("settings-pw-new").value,
          }),
        });
        $("settings-pw-form").reset();
        statusEl.textContent = "Password updated.";
        statusEl.hidden = false;
      } catch (err) {
        statusEl.textContent = err.message;
        statusEl.hidden = false;
      }
    });
  }
})();
