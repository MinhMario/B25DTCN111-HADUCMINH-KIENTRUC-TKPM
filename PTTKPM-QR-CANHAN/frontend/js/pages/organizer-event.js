// Trung tâm điều hành 1 sự kiện của Organizer: Đăng ký, QR, Import, Walk-in, Staff, Dashboard, Undo, Báo cáo
const eventId = Number(new URLSearchParams(window.location.search).get("id") || 0);
let currentEvent = null;
let regPage = 1;
let orgQrBlobUrl = null;

async function loadEventHeader() {
  currentEvent = await api.get(`/events/${eventId}`);
  const slotInfo =
    currentEvent.max_attendees === null
      ? "Không giới hạn chỗ"
      : `Còn ${currentEvent.remaining_slots}/${currentEvent.max_attendees} chỗ`;

  document.getElementById("org-ev-header").innerHTML = `
    <div>
      <div style="display:flex;align-items:center;gap:0.5rem;margin-bottom:0.35rem;">
        ${statusBadge(currentEvent.status)}
        <span class="mono">#${currentEvent.event_id}</span>
        <span class="form-hint">· ${escapeHtml(slotInfo)}</span>
      </div>
      <h1 class="page-title">${escapeHtml(currentEvent.event_name)}</h1>
      <p class="page-subtitle">${formatDateTime(currentEvent.start_time)} → ${formatDateTime(currentEvent.end_time)} · ${escapeHtml(currentEvent.location)}</p>
    </div>
    <div class="page-actions">
      <a href="event-detail.html?id=${currentEvent.event_id}" class="btn btn-sm">Xem trang công khai</a>
    </div>
  `;
}

// ---------------- Tab 1: Registrations & QR ----------------
async function loadEventRegistrations(page = 1) {
  regPage = page;
  const wrap = document.getElementById("ev-regs-table");
  const pg = document.getElementById("ev-regs-pg");
  const params = {
    page,
    page_size: 15,
    q: document.getElementById("reg-q").value.trim() || undefined,
    status: document.getElementById("reg-st").value || undefined,
  };

  try {
    const data = await api.get(`/events/${eventId}/registrations`, params);
    if (!data.items.length) {
      wrap.innerHTML = `<div class="empty-state"><h3>Chưa có đăng ký phù hợp</h3></div>`;
      pg.innerHTML = "";
      return;
    }

    wrap.innerHTML = `
      <table class="table">
        <thead>
          <tr>
            <th>ID</th>
            <th>Người tham dự</th>
            <th>Mã SV / Đơn vị</th>
            <th>Nguồn</th>
            <th>Trạng thái</th>
            <th>Thời gian ĐK</th>
            <th>Thao tác</th>
          </tr>
        </thead>
        <tbody>
          ${data.items
            .map((r) => {
              const isPending = r.status === "Pending";
              const hasQr = r.qr_active && ["Registered", "Checked_in"].includes(r.status);
              const canCancel = ["Pending", "Waitlisted", "Registered"].includes(r.status);
              return `
                <tr>
                  <td class="mono">#${r.registration_id}</td>
                  <td>
                    <strong>${escapeHtml(r.full_name || "")}</strong>
                    <div class="form-hint">${escapeHtml(r.email || "")}${r.phone ? ` · ${escapeHtml(r.phone)}` : ""}</div>
                  </td>
                  <td>
                    <div class="mono">${escapeHtml(r.student_code || "—")}</div>
                    <small class="form-hint">${escapeHtml(r.organization || "")}</small>
                  </td>
                  <td class="mono">${escapeHtml(r.source)}</td>
                  <td>
                    ${statusBadge(r.status)}
                    ${r.rejection_reason ? `<div class="form-hint" style="color:var(--danger);">${escapeHtml(r.rejection_reason)}</div>` : ""}
                  </td>
                  <td class="mono">${formatDateTime(r.registration_time)}</td>
                  <td>
                    <div style="display:flex;flex-wrap:wrap;gap:0.35rem;">
                      ${isPending ? `<button type="button" class="btn btn-sm btn-success" data-approve="${r.registration_id}">Duyệt</button>` : ""}
                      ${isPending ? `<button type="button" class="btn btn-sm btn-danger" data-reject="${r.registration_id}">Từ chối</button>` : ""}
                      ${hasQr ? `<button type="button" class="btn btn-sm btn-primary" data-view-qr="${r.registration_id}">Vé QR</button>` : ""}
                      ${hasQr ? `<button type="button" class="btn btn-sm" data-regen-qr="${r.registration_id}" title="Thu hồi mã cũ, cấp mã QR mới">Cấp lại QR</button>` : ""}
                      ${hasQr ? `<button type="button" class="btn btn-sm" data-resend-qr="${r.registration_id}">Gửi lại Email</button>` : ""}
                      ${canCancel ? `<button type="button" class="btn btn-sm btn-danger" data-org-cancel="${r.registration_id}">Hủy</button>` : ""}
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    `;

    wrap.querySelectorAll("[data-approve]").forEach((b) =>
      b.addEventListener("click", async () => {
        try {
          await api.post(`/registrations/${b.dataset.approve}/approve`);
          showToast("Đã duyệt đăng ký và cấp vé QR", "success");
          await loadEventHeader();
          await loadEventRegistrations(regPage);
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );

    wrap.querySelectorAll("[data-reject]").forEach((b) =>
      b.addEventListener("click", async () => {
        const reason = prompt("Nhập lý do từ chối đăng ký:");
        if (!reason || !reason.trim()) return;
        try {
          await api.post(`/registrations/${b.dataset.reject}/reject`, { reason: reason.trim() });
          showToast("Đã từ chối đăng ký", "success");
          await loadEventHeader();
          await loadEventRegistrations(regPage);
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );

    wrap.querySelectorAll("[data-org-cancel]").forEach((b) =>
      b.addEventListener("click", async () => {
        if (!confirm(`Hủy đăng ký #${b.dataset.orgCancel}?`)) return;
        try {
          await api.post(`/registrations/${b.dataset.orgCancel}/cancel`);
          showToast("Đã hủy đăng ký", "success");
          await loadEventHeader();
          await loadEventRegistrations(regPage);
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );

    wrap.querySelectorAll("[data-view-qr]").forEach((b) =>
      b.addEventListener("click", () => showOrganizerQrModal(Number(b.dataset.viewQr)))
    );

    wrap.querySelectorAll("[data-regen-qr]").forEach((b) =>
      b.addEventListener("click", async () => {
        if (!confirm("Cấp lại mã QR mới? Mã QR cũ của người này sẽ lập tức mất hiệu lực.")) return;
        try {
          await api.post(`/registrations/${b.dataset.regenQr}/qr/regenerate`);
          showToast("Đã cấp mã QR mới và xếp hàng gửi email", "success");
          await showOrganizerQrModal(Number(b.dataset.regenQr));
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );

    wrap.querySelectorAll("[data-resend-qr]").forEach((b) =>
      b.addEventListener("click", async () => {
        try {
          const res = await api.post(`/registrations/${b.dataset.resendQr}/qr/resend`);
          showToast(res.message, "success");
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );

    renderPagination(pg, data, (nextPage) => loadEventRegistrations(nextPage));
  } catch (err) {
    wrap.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
  }
}

async function showOrganizerQrModal(regId) {
  const bodyEl = document.getElementById("modal-org-qr-body");
  bodyEl.innerHTML = `<p>Đang tải vé QR...</p>`;
  openModal("modal-org-qr");
  try {
    const [ticket, pngBlob] = await Promise.all([
      api.get(`/registrations/${regId}/qr`),
      api.blob(`/registrations/${regId}/qr`, { format: "png" }),
    ]);
    if (orgQrBlobUrl) URL.revokeObjectURL(orgQrBlobUrl);
    orgQrBlobUrl = URL.createObjectURL(pngBlob);
    bodyEl.innerHTML = `
      <div class="qr-ticket-box">
        <div><strong>${escapeHtml(ticket.attendee.full_name)}</strong> · Đăng ký <span class="mono">#${ticket.registration_id}</span></div>
        <img src="${orgQrBlobUrl}" alt="QR" />
        <code class="mono" style="word-break:break-all;background:#fff;padding:0.35rem 0.6rem;border-radius:6px;border:1px solid var(--border-default);">${escapeHtml(ticket.qr_token)}</code>
      </div>
    `;
  } catch (err) {
    bodyEl.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
  }
}

// ---------------- Tab 2: Staff Assignment ----------------
async function loadStaffTab() {
  const q = document.getElementById("staff-search").value.trim() || undefined;
  const candBox = document.getElementById("staff-candidates-box");
  const assignedBox = document.getElementById("assigned-staff-box");

  try {
    const [candidates, assigned] = await Promise.all([
      api.get("/organizer/staff-candidates", { q }),
      api.get(`/events/${eventId}/staff`),
    ]);
    const assignedIds = new Set(assigned.map((s) => s.staff_id));

    candBox.innerHTML = candidates.length
      ? `<table class="table"><tbody>${candidates
          .map(
            (c) => `
            <tr>
              <td>
                <strong>${escapeHtml(c.full_name)}</strong>
                <div class="form-hint">${escapeHtml(c.email)}</div>
              </td>
              <td style="text-align:right;">
                ${
                  assignedIds.has(c.staff_id)
                    ? `<span class="badge badge-success">Đã gán</span>`
                    : `<button type="button" class="btn btn-sm btn-primary" data-assign-staff="${c.staff_id}">Phân công</button>`
                }
              </td>
            </tr>`
          )
          .join("")}</tbody></table>`
      : `<p class="form-hint">Không tìm thấy tài khoản Staff nào.</p>`;

    assignedBox.innerHTML = assigned.length
      ? `<table class="table">
          <thead><tr><th>Họ tên</th><th>Email</th><th>Thời điểm gán</th><th></th></tr></thead>
          <tbody>${assigned
            .map(
              (a) => `
              <tr>
                <td><strong>${escapeHtml(a.full_name)}</strong></td>
                <td>${escapeHtml(a.email)}</td>
                <td class="mono">${formatDateTime(a.assigned_at)}</td>
                <td><button type="button" class="btn btn-sm btn-danger" data-remove-staff="${a.staff_id}">Gỡ</button></td>
              </tr>`
            )
            .join("")}</tbody>
        </table>`
      : `<div class="empty-state"><p>Chưa có Staff nào được phân công cho sự kiện này.</p></div>`;

    candBox.querySelectorAll("[data-assign-staff]").forEach((b) =>
      b.addEventListener("click", async () => {
        try {
          await api.post(`/events/${eventId}/staff`, { staff_id: Number(b.dataset.assignStaff) });
          showToast("Đã phân công Staff", "success");
          await loadStaffTab();
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );

    assignedBox.querySelectorAll("[data-remove-staff]").forEach((b) =>
      b.addEventListener("click", async () => {
        try {
          await api.delete(`/events/${eventId}/staff/${b.dataset.removeStaff}`);
          showToast("Đã gỡ phân công Staff", "success");
          await loadStaffTab();
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ---------------- Tab 3: Dashboard & Checkins Undo ----------------
async function loadDashboardAndCheckins(chkPage = 1) {
  try {
    const [dash, checkins] = await Promise.all([
      api.get(`/events/${eventId}/dashboard`),
      api.get(`/events/${eventId}/checkins`, { page: chkPage, page_size: 15 }),
    ]);

    const s = dash.summary;
    document.getElementById("dash-summary-cards").innerHTML = `
      <div class="stat-card"><div class="stat-label">Tổng đăng ký hợp lệ</div><div class="stat-value">${s.total_registered}</div></div>
      <div class="stat-card"><div class="stat-label">Đã điểm danh</div><div class="stat-value" style="color:var(--success);">${s.total_checked_in}</div></div>
      <div class="stat-card"><div class="stat-label">Chưa điểm danh</div><div class="stat-value">${s.total_not_checked_in}</div></div>
      <div class="stat-card"><div class="stat-label">Tỷ lệ tham dự</div><div class="stat-value">${s.attendance_rate}%</div></div>
      <div class="stat-card"><div class="stat-label">Chờ duyệt / Waitlist</div><div class="stat-value">${s.total_pending} / ${s.total_waitlisted}</div></div>
    `;

    document.getElementById("dash-by-staff").innerHTML = dash.by_staff.length
      ? `<table class="table">
          <thead><tr><th>Staff</th><th>Tổng check-in</th><th>Quét QR</th><th>Thủ công</th><th>Đi muộn</th></tr></thead>
          <tbody>${dash.by_staff
            .map(
              (st) => `
              <tr>
                <td><strong>${escapeHtml(st.full_name)}</strong> (#${st.staff_id})</td>
                <td class="mono">${st.total_checkins}</td>
                <td class="mono">${st.qr_checkins}</td>
                <td class="mono">${st.manual_checkins}</td>
                <td class="mono">${st.late_checkins}</td>
              </tr>`
            )
            .join("")}</tbody>
        </table>`
      : `<p class="form-hint">Chưa có lượt check-in nào.</p>`;

    const chkWrap = document.getElementById("ev-checkins-table");
    chkWrap.innerHTML = checkins.items.length
      ? `<table class="table">
          <thead><tr><th>Log ID</th><th>Người tham dự</th><th>Staff thực hiện</th><th>Phương thức</th><th>Giờ check-in</th><th>Trạng thái</th><th>Hoàn tác</th></tr></thead>
          <tbody>${checkins.items
            .map(
              (c) => `
              <tr>
                <td class="mono">#${c.log_id}</td>
                <td><strong>${escapeHtml(c.full_name)}</strong><div class="form-hint">${escapeHtml(c.email)}</div></td>
                <td>${escapeHtml(c.staff_name)}</td>
                <td class="mono">${escapeHtml(c.method)}${c.gate ? ` (${escapeHtml(c.gate)})` : ""}${c.note ? `<div class="form-hint">${escapeHtml(c.note)}</div>` : ""}</td>
                <td class="mono">${formatDateTime(c.checkin_time)}</td>
                <td>${c.is_late ? '<span class="badge badge-warning">Muộn</span>' : '<span class="badge badge-success">Đúng giờ</span>'}</td>
                <td><button type="button" class="btn btn-sm btn-danger" data-undo-log="${c.log_id}">Hoàn tác</button></td>
              </tr>`
            )
            .join("")}</tbody>
        </table>`
      : `<div class="empty-state"><p>Chưa có lịch sử điểm danh.</p></div>`;

    chkWrap.querySelectorAll("[data-undo-log]").forEach((b) =>
      b.addEventListener("click", async () => {
        const reason = prompt("Nhập lý do hoàn tác điểm danh (lưu ý: Organizer chỉ hoàn tác được khi sự kiện đang Ongoing):");
        if (!reason || !reason.trim()) return;
        try {
          await api.delete(`/checkin/${b.dataset.undoLog}`, { reason: reason.trim() });
          showToast("Đã hoàn tác điểm danh thành công", "success");
          await loadDashboardAndCheckins(chkPage);
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );

    renderPagination(document.getElementById("ev-checkins-pg"), checkins, (np) => loadDashboardAndCheckins(np));
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ---------------- Tab 4: Report & Exports ----------------
async function loadReportTab() {
  try {
    const rep = await api.get(`/events/${eventId}/report`);
    const s = rep.summary;
    document.getElementById("report-summary-line").innerHTML = `
      <div class="alert" style="background:var(--bg-page);">
        Tổng hợp lệ: <strong>${s.total_registered}</strong> ·
        Đã check-in: <strong>${s.total_checked_in}</strong> ·
        Chưa check-in: <strong>${s.total_not_checked_in}</strong> ·
        Đi muộn: <strong>${s.late_checkins}</strong> ·
        Tỷ lệ tham dự: <strong>${s.attendance_rate}%</strong>
      </div>
    `;
    document.getElementById("report-items-table").innerHTML = rep.items.length
      ? `<table class="table">
          <thead><tr><th>ID</th><th>Họ tên</th><th>Email</th><th>Mã SV</th><th>Nguồn</th><th>Trạng thái</th><th>Giờ check-in</th></tr></thead>
          <tbody>${rep.items
            .map(
              (it) => `
              <tr>
                <td class="mono">#${it.registration_id}</td>
                <td><strong>${escapeHtml(it.full_name)}</strong></td>
                <td>${escapeHtml(it.email)}</td>
                <td class="mono">${escapeHtml(it.student_code || "—")}</td>
                <td class="mono">${escapeHtml(it.source)}</td>
                <td>${statusBadge(it.status)}</td>
                <td class="mono">${formatDateTime(it.checkin_time)}</td>
              </tr>`
            )
            .join("")}</tbody>
        </table>`
      : `<div class="empty-state"><p>Chưa có dữ liệu người tham dự hợp lệ.</p></div>`;
  } catch (err) {
    showToast(err.message, "error");
  }
}

(async function boot() {
  const user = await initAppLayout({ requiredRoles: ["Organizer"] });
  if (!user) return;
  if (!eventId) {
    window.location.href = "organizer.html";
    return;
  }

  try {
    await loadEventHeader();
  } catch (err) {
    document.getElementById("page-root").innerHTML = `<div class="card empty-state"><h3>${escapeHtml(err.message)}</h3><a class="btn btn-primary" href="organizer.html">Quay lại</a></div>`;
    return;
  }

  document.querySelectorAll("[data-ev-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-ev-tab]").forEach((b) => b.classList.toggle("active", b === btn));
      const tab = btn.dataset.evTab;
      ["registrations", "staff", "dashboard", "report"].forEach((t) => {
        document.getElementById(`tab-${t}`).hidden = t !== tab;
      });
      if (tab === "registrations") loadEventRegistrations(1);
      else if (tab === "staff") loadStaffTab();
      else if (tab === "dashboard") loadDashboardAndCheckins(1);
      else if (tab === "report") loadReportTab();
    });
  });

  document.getElementById("btn-filter-regs").addEventListener("click", () => loadEventRegistrations(1));
  document.getElementById("btn-open-walkin").addEventListener("click", () => {
    document.getElementById("form-walkin").reset();
    openModal("modal-walkin");
  });

  document.getElementById("form-walkin").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api.post(`/events/${eventId}/registrations/walk-in`, {
        full_name: document.getElementById("wk-name").value.trim(),
        email: document.getElementById("wk-email").value.trim(),
        phone: document.getElementById("wk-phone").value.trim() || null,
        student_code: document.getElementById("wk-code").value.trim() || null,
        organization: document.getElementById("wk-org").value.trim() || null,
      });
      showToast("Đăng ký Walk-in thành công!", "success");
      closeModal("modal-walkin");
      await loadEventHeader();
      await loadEventRegistrations(1);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("btn-trigger-import").addEventListener("click", () => {
    const inp = document.getElementById("input-import-file");
    inp.value = "";
    inp.click();
  });

  document.getElementById("input-import-file").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await api.upload(`/events/${eventId}/registrations/import`, fd);
      const errLines = (res.errors || [])
        .map((er) => `<li>Dòng ${er.row}: <strong>${escapeHtml(er.reason)}</strong></li>`)
        .join("");
      document.getElementById("import-result-banner").innerHTML = `
        <div class="alert ${res.errors?.length ? "alert-warning" : "alert-success"}">
          <strong>Kết quả Import:</strong> Tạo mới <strong>${res.created}</strong> · Bỏ qua trùng lặp <strong>${res.skipped_existing}</strong> · Lỗi <strong>${res.errors?.length || 0}</strong> dòng.
          ${errLines ? `<ul style="margin:0.4rem 0 0 1.2rem;">${errLines}</ul>` : ""}
        </div>
      `;
      await loadEventHeader();
      await loadEventRegistrations(1);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("btn-export-regs").addEventListener("click", async () => {
    try {
      const status = document.getElementById("reg-st").value || undefined;
      const blob = await api.blob(`/events/${eventId}/registrations/export`, { format: "xlsx", status });
      downloadBlobFile(blob, `registrations_event_${eventId}.xlsx`);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("btn-search-staff").addEventListener("click", loadStaffTab);
  document.getElementById("btn-refresh-dash").addEventListener("click", () => loadDashboardAndCheckins(1));

  document.getElementById("btn-exp-report-xlsx").addEventListener("click", async () => {
    try {
      const blob = await api.blob(`/events/${eventId}/report/export`, { format: "xlsx" });
      downloadBlobFile(blob, `report_event_${eventId}.xlsx`);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("btn-exp-report-pdf").addEventListener("click", async () => {
    try {
      const blob = await api.blob(`/events/${eventId}/report/export`, { format: "pdf" });
      downloadBlobFile(blob, `report_event_${eventId}.pdf`);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  await loadEventRegistrations(1);
})();
