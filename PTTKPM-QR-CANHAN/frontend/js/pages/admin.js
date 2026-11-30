// Bảng quản trị hệ thống Admin (Mục 2 API_QR_Event.md)
let currentAdminUser = null;

async function loadAdminOverview() {
  try {
    const res = await api.get("/admin/reports/overview", {
      from: fromInputDateTime(document.getElementById("ov-from").value) || undefined,
      to: fromInputDateTime(document.getElementById("ov-to").value) || undefined,
    });
    document.getElementById("ad-overview-cards").innerHTML = `
      <div class="stat-card"><div class="stat-label">Tổng số tài khoản</div><div class="stat-value">${res.total_users}</div></div>
      <div class="stat-card"><div class="stat-label">Tổng số sự kiện</div><div class="stat-value">${res.total_events}</div></div>
      <div class="stat-card"><div class="stat-label">Tổng đăng ký hợp lệ</div><div class="stat-value">${res.total_registrations}</div></div>
      <div class="stat-card"><div class="stat-label">Tổng lượt Check-in</div><div class="stat-value" style="color:var(--success);">${res.total_checked_in}</div></div>
      <div class="stat-card"><div class="stat-label">Tỷ lệ tham dự chung</div><div class="stat-value">${res.attendance_rate}%</div></div>
    `;

    const entries = Object.entries(res.events_by_status || {});
    document.getElementById("ad-overview-breakdown").innerHTML = `
      <div class="card-header"><h2 class="card-title">Phân bố sự kiện theo trạng thái</h2></div>
      ${
        entries.length
          ? `<div style="display:flex;flex-wrap:wrap;gap:0.75rem;">
              ${entries
                .map(
                  ([st, cnt]) =>
                    `<div class="stat-card" style="min-width:150px;"><div class="stat-label">${statusBadge(st)}</div><div class="stat-value" style="font-size:1.35rem;">${cnt}</div></div>`
                )
                .join("")}
            </div>`
          : `<p class="form-hint">Chưa có sự kiện nào trong khoảng thời gian này.</p>`
      }
    `;
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function loadAdminUsers(page = 1) {
  const wrap = document.getElementById("ad-users-table");
  const pg = document.getElementById("ad-users-pg");
  try {
    const data = await api.get("/admin/users", {
      page,
      page_size: 15,
      q: document.getElementById("u-q").value.trim() || undefined,
      role: document.getElementById("u-role").value || undefined,
      status: document.getElementById("u-status").value || undefined,
    });

    wrap.innerHTML = `
      <table class="table">
        <thead>
          <tr>
            <th>ID</th>
            <th>Họ tên & Email</th>
            <th>Vai trò</th>
            <th>Trạng thái</th>
            <th>Đăng nhập cuối</th>
            <th>Thao tác</th>
          </tr>
        </thead>
        <tbody>
          ${data.items
            .map((u) => {
              const isSelf = currentAdminUser && u.user_id === currentAdminUser.user_id;
              const nextStatus = u.status === "Active" ? "Locked" : "Active";
              return `
                <tr>
                  <td class="mono">#${u.user_id}</td>
                  <td>
                    <strong>${escapeHtml(u.full_name)}</strong>
                    <div class="form-hint">${escapeHtml(u.email)}${u.is_verified ? "" : " · (Chưa xác thực)"}</div>
                  </td>
                  <td>
                    ${
                      isSelf
                        ? roleBadge(u.role)
                        : `<select class="input" style="min-height:32px;padding:0.2rem 0.4rem;width:auto;" data-role-uid="${u.user_id}">
                            ${["Admin", "Organizer", "Staff", "Attendee"]
                              .map((r) => `<option value="${r}" ${u.role === r ? "selected" : ""}>${r}</option>`)
                              .join("")}
                          </select>`
                    }
                  </td>
                  <td>${statusBadge(u.status)}</td>
                  <td class="mono">${formatDateTime(u.last_login_at)}</td>
                  <td>
                    <div style="display:flex;gap:0.4rem;">
                      <button type="button" class="btn btn-sm" data-detail-uid="${u.user_id}">Chi tiết</button>
                      ${
                        isSelf
                          ? ""
                          : `<button type="button" class="btn btn-sm ${u.status === "Active" ? "btn-danger" : "btn-success"}" data-toggle-uid="${u.user_id}" data-next-st="${nextStatus}">
                              ${u.status === "Active" ? "Khóa" : "Mở khóa"}
                            </button>`
                      }
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    `;

    wrap.querySelectorAll("[data-detail-uid]").forEach((b) =>
      b.addEventListener("click", async () => {
        try {
          const u = await api.get(`/admin/users/${b.dataset.detailUid}`);
          document.getElementById("modal-user-detail-body").innerHTML = `
            <div class="form-grid" style="grid-template-columns:1fr 1fr;">
              <div><small class="form-hint">User ID</small><div class="mono">#${u.user_id}</div></div>
              <div><small class="form-hint">Vai trò & Trạng thái</small><div>${roleBadge(u.role)} ${statusBadge(u.status)}</div></div>
              <div><small class="form-hint">Họ tên</small><div><strong>${escapeHtml(u.full_name)}</strong></div></div>
              <div><small class="form-hint">Email</small><div>${escapeHtml(u.email)}</div></div>
              <div><small class="form-hint">Số điện thoại</small><div>${escapeHtml(u.phone || "—")}</div></div>
              <div><small class="form-hint">Mã SV / Đơn vị</small><div>${escapeHtml(u.student_code || "—")} · ${escapeHtml(u.organization || "—")}</div></div>
              <div><small class="form-hint">Ngày tạo</small><div class="mono">${formatDateTime(u.created_at)}</div></div>
              <div><small class="form-hint">Đăng nhập gần nhất</small><div class="mono">${formatDateTime(u.last_login_at)}</div></div>
            </div>
          `;
          openModal("modal-user-detail");
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );

    wrap.querySelectorAll("[data-toggle-uid]").forEach((b) =>
      b.addEventListener("click", async () => {
        const uid = Number(b.dataset.toggleUid);
        const nextSt = b.dataset.nextSt;
        if (!confirm(`Đổi trạng thái tài khoản #${uid} sang ${nextSt}?`)) return;
        try {
          await api.patch(`/admin/users/${uid}/status`, { status: nextSt });
          showToast(`Đã cập nhật trạng thái: ${nextSt}`, "success");
          await loadAdminUsers(page);
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );

    wrap.querySelectorAll("[data-role-uid]").forEach((sel) =>
      sel.addEventListener("change", async () => {
        const uid = Number(sel.dataset.roleUid);
        try {
          await api.patch(`/admin/users/${uid}/role`, { role: sel.value });
          showToast("Đã cập nhật vai trò tài khoản", "success");
          await loadAdminUsers(page);
        } catch (err) {
          showToast(err.message, "error");
          await loadAdminUsers(page);
        }
      })
    );

    renderPagination(pg, data, (np) => loadAdminUsers(np));
  } catch (err) {
    wrap.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
  }
}

async function loadAdminEvents(page = 1) {
  const wrap = document.getElementById("ad-events-table");
  const pg = document.getElementById("ad-events-pg");
  try {
    const data = await api.get("/admin/events", {
      page,
      page_size: 15,
      q: document.getElementById("ae-q").value.trim() || undefined,
      status: document.getElementById("ae-status").value || undefined,
    });

    wrap.innerHTML = `
      <table class="table">
        <thead>
          <tr><th>ID</th><th>Sự kiện</th><th>Organizer</th><th>Thời gian</th><th>Trạng thái</th><th>Thao tác Admin</th></tr>
        </thead>
        <tbody>
          ${data.items
            .map((ev) => {
              const canCancel = !["Completed", "Cancelled"].includes(ev.status);
              return `
                <tr>
                  <td class="mono">#${ev.event_id}</td>
                  <td><strong>${escapeHtml(ev.event_name)}</strong><div class="form-hint">${escapeHtml(ev.location)}</div></td>
                  <td>${escapeHtml(ev.organizer_name || `#${ev.organizer_id}`)}</td>
                  <td class="mono">${formatDateTime(ev.start_time)}</td>
                  <td>${statusBadge(ev.status)}</td>
                  <td>
                    ${
                      canCancel
                        ? `<button type="button" class="btn btn-sm btn-danger" data-ad-cancel-ev="${ev.event_id}">Hủy khẩn cấp</button>`
                        : "—"
                    }
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    `;

    wrap.querySelectorAll("[data-ad-cancel-ev]").forEach((b) =>
      b.addEventListener("click", async () => {
        const eid = Number(b.dataset.adCancelEv);
        const reason = prompt("Nhập lý do Admin hủy sự kiện (bắt buộc ghi vào Audit Log):");
        if (!reason || !reason.trim()) return;
        try {
          await api.post(`/admin/events/${eid}/cancel`, { reason: reason.trim() });
          showToast("Admin đã hủy sự kiện", "success");
          await loadAdminEvents(page);
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );

    renderPagination(pg, data, (np) => loadAdminEvents(np));
  } catch (err) {
    wrap.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
  }
}

async function loadAdminSettings() {
  const wrap = document.getElementById("ad-settings-table");
  try {
    const list = await api.get("/admin/settings");
    wrap.innerHTML = `
      <table class="table">
        <thead>
          <tr><th>Tham số</th><th>Mô tả</th><th>Giá trị</th><th>Cập nhật cuối</th><th></th></tr>
        </thead>
        <tbody>
          ${list
            .map(
              (s) => `
              <tr>
                <td class="mono"><strong>${escapeHtml(s.setting_key)}</strong></td>
                <td>${escapeHtml(s.description || "")}</td>
                <td>
                  <input class="input mono" type="number" min="0" style="width:110px;" value="${escapeHtml(s.setting_value)}" data-setting-inp="${escapeHtml(s.setting_key)}" />
                </td>
                <td class="mono">${formatDateTime(s.updated_at)}</td>
                <td>
                  <button type="button" class="btn btn-sm btn-primary" data-save-setting="${escapeHtml(s.setting_key)}">Lưu</button>
                </td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;

    wrap.querySelectorAll("[data-save-setting]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const key = btn.dataset.saveSetting;
        const inp = wrap.querySelector(`[data-setting-inp="${key}"]`);
        try {
          await api.put(`/admin/settings/${key}`, { setting_value: String(inp.value).trim() });
          showToast(`Đã cập nhật ${key}`, "success");
          await loadAdminSettings();
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );
  } catch (err) {
    wrap.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
  }
}

async function loadAdminAuditLogs(page = 1) {
  const wrap = document.getElementById("ad-audit-table");
  const pg = document.getElementById("ad-audit-pg");
  const uidVal = document.getElementById("al-uid").value.trim();

  try {
    const data = await api.get("/admin/audit-logs", {
      page,
      page_size: 20,
      action: document.getElementById("al-action").value.trim() || undefined,
      user_id: uidVal ? Number(uidVal) : undefined,
    });

    wrap.innerHTML = data.items.length
      ? `<table class="table">
          <thead><tr><th>Log ID</th><th>Thời gian</th><th>User ID</th><th>Action</th><th>Bảng / ID</th><th>Chi tiết</th></tr></thead>
          <tbody>
            ${data.items
              .map(
                (l) => `
                <tr>
                  <td class="mono">#${l.log_id}</td>
                  <td class="mono">${formatDateTime(l.created_at)}</td>
                  <td class="mono">${l.user_id ?? "—"}</td>
                  <td><span class="badge badge-neutral mono">${escapeHtml(l.action)}</span></td>
                  <td class="mono">${escapeHtml(l.target_table)}${l.target_id ? `#${escapeHtml(l.target_id)}` : ""}</td>
                  <td style="max-width:360px;word-break:break-word;">${escapeHtml(l.detail || "")}</td>
                </tr>`
              )
              .join("")}
          </tbody>
        </table>`
      : `<div class="empty-state"><p>Không có dòng nhật ký nào khớp bộ lọc.</p></div>`;

    renderPagination(pg, data, (np) => loadAdminAuditLogs(np));
  } catch (err) {
    wrap.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
  }
}

(async function boot() {
  currentAdminUser = await initAppLayout({ requiredRoles: ["Admin"] });
  if (!currentAdminUser) return;

  document.querySelectorAll("[data-ad-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-ad-tab]").forEach((b) => b.classList.toggle("active", b === btn));
      const tab = btn.dataset.adTab;
      ["overview", "users", "events", "settings", "audit"].forEach((t) => {
        document.getElementById(`ad-pane-${t}`).hidden = t !== tab;
      });
      if (tab === "overview") loadAdminOverview();
      else if (tab === "users") loadAdminUsers(1);
      else if (tab === "events") loadAdminEvents(1);
      else if (tab === "settings") loadAdminSettings();
      else if (tab === "audit") loadAdminAuditLogs(1);
    });
  });

  document.getElementById("btn-load-overview").addEventListener("click", loadAdminOverview);
  document.getElementById("btn-filter-users").addEventListener("click", () => loadAdminUsers(1));
  document.getElementById("btn-filter-ad-events").addEventListener("click", () => loadAdminEvents(1));
  document.getElementById("btn-filter-audit").addEventListener("click", () => loadAdminAuditLogs(1));

  document.getElementById("btn-admin-new-user").addEventListener("click", () => {
    document.getElementById("form-admin-create-user").reset();
    openModal("modal-create-user");
  });

  document.getElementById("form-admin-create-user").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const created = await api.post("/admin/users", {
        full_name: document.getElementById("cu-name").value.trim(),
        email: document.getElementById("cu-email").value.trim(),
        phone: document.getElementById("cu-phone").value.trim() || null,
        role: document.getElementById("cu-role").value,
      });
      if (created.dev_token) {
        prompt(
          `[Chế độ chưa cấu hình SMTP] Đã tạo ${created.role} (${created.email}). Sao chép mật khẩu tạm bên dưới:`,
          created.dev_token
        );
      } else {
        showToast(`Đã tạo tài khoản ${created.role}: ${created.email}`, "success");
      }
      closeModal("modal-create-user");
      if (!document.getElementById("ad-pane-users").hidden) await loadAdminUsers(1);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  await loadAdminOverview();
})();
