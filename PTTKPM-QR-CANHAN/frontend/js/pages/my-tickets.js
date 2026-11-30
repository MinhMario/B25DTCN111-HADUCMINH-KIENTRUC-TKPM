// Quản lý vé điện tử QR & Lịch sử tham dự của Attendee
let modalQrUrl = null;

async function openTicketModal(regId) {
  const bodyEl = document.getElementById("modal-qr-body");
  bodyEl.innerHTML = `<p>Đang sinh vé điện tử QR...</p>`;
  openModal("modal-qr");

  try {
    const [ticket, pngBlob] = await Promise.all([
      api.get(`/registrations/${regId}/qr`),
      api.blob(`/registrations/${regId}/qr`, { format: "png" }),
    ]);
    if (modalQrUrl) URL.revokeObjectURL(modalQrUrl);
    modalQrUrl = URL.createObjectURL(pngBlob);

    bodyEl.innerHTML = `
      <div class="qr-ticket-box">
        <h4 style="margin:0;font-size:1.05rem;">${escapeHtml(ticket.event.event_name)}</h4>
        <div class="form-hint">
          ${formatDateTime(ticket.event.start_time)} · ${escapeHtml(ticket.event.location)}
        </div>
        <div>Người tham dự: <strong>${escapeHtml(ticket.attendee.full_name)}</strong> · Mã ĐK: <span class="mono">#${ticket.registration_id}</span></div>
        <img src="${modalQrUrl}" alt="QR Ticket" />
        <code class="mono" style="word-break:break-all;background:#fff;padding:0.35rem 0.6rem;border-radius:6px;border:1px solid var(--border-default);">${escapeHtml(ticket.qr_token)}</code>
        <div style="display:flex;gap:0.5rem;">
          <button type="button" id="modal-dl-png" class="btn btn-sm btn-primary">Tải ảnh QR (.png)</button>
          <button type="button" id="modal-copy-tok" class="btn btn-sm">Sao chép mã</button>
        </div>
      </div>
    `;

    document.getElementById("modal-dl-png")?.addEventListener("click", () => {
      downloadBlobFile(pngBlob, `qr_ticket_${ticket.registration_id}.png`);
    });
    document.getElementById("modal-copy-tok")?.addEventListener("click", async () => {
      await navigator.clipboard.writeText(ticket.qr_token);
      showToast("Đã sao chép token QR", "success");
    });
  } catch (err) {
    bodyEl.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
  }
}

async function loadMyRegistrations(page = 1) {
  const wrap = document.getElementById("my-regs-table");
  const pg = document.getElementById("my-regs-pg");
  const status = document.getElementById("reg-status-filter").value || undefined;

  try {
    const data = await api.get("/me/registrations", { status, page, page_size: 15 });
    if (!data.items.length) {
      wrap.innerHTML = `
        <div class="empty-state">
          <h3>Chưa có đăng ký nào</h3>
          <p>Hãy khám phá các sự kiện đang mở để đăng ký tham dự.</p>
          <a href="../index.html" class="btn btn-primary" style="margin-top:0.5rem;">Xem sự kiện công khai</a>
        </div>
      `;
      pg.innerHTML = "";
      return;
    }

    wrap.innerHTML = `
      <table class="table">
        <thead>
          <tr>
            <th>Mã ĐK</th>
            <th>Sự kiện</th>
            <th>Thời gian & Địa điểm</th>
            <th>Trạng thái</th>
            <th>Nguồn</th>
            <th>Thao tác</th>
          </tr>
        </thead>
        <tbody>
          ${data.items
            .map((r) => {
              const canShowQr = r.qr_active && ["Registered", "Checked_in"].includes(r.status);
              const canCancel = ["Pending", "Waitlisted", "Registered"].includes(r.status);
              return `
                <tr>
                  <td class="mono">#${r.registration_id}</td>
                  <td>
                    <a href="event-detail.html?id=${r.event_id}"><strong>${escapeHtml(r.event_name || `Sự kiện #${r.event_id}`)}</strong></a>
                    ${r.rejection_reason ? `<div class="form-hint" style="color:var(--danger);">Lý do: ${escapeHtml(r.rejection_reason)}</div>` : ""}
                  </td>
                  <td>
                    <div>${formatDateTime(r.start_time)}</div>
                    <small class="form-hint">${escapeHtml(r.location || "")}</small>
                  </td>
                  <td>${statusBadge(r.status)}</td>
                  <td><span class="mono">${escapeHtml(r.source)}</span></td>
                  <td>
                    <div style="display:flex;flex-wrap:wrap;gap:0.4rem;">
                      ${canShowQr ? `<button type="button" class="btn btn-sm btn-primary" data-open-qr="${r.registration_id}">Xem vé QR</button>` : ""}
                      ${canCancel ? `<button type="button" class="btn btn-sm btn-danger" data-cancel-reg="${r.registration_id}">Hủy</button>` : ""}
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    `;

    wrap.querySelectorAll("[data-open-qr]").forEach((btn) => {
      btn.addEventListener("click", () => openTicketModal(Number(btn.dataset.openQr)));
    });
    wrap.querySelectorAll("[data-cancel-reg]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.dataset.cancelReg);
        if (!confirm(`Hủy đăng ký #${id}?`)) return;
        try {
          await api.post(`/registrations/${id}/cancel`);
          showToast("Đã hủy đăng ký", "success");
          await loadMyRegistrations(page);
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });

    renderPagination(pg, data, (nextPage) => loadMyRegistrations(nextPage));
  } catch (err) {
    wrap.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
  }
}

async function loadMyAttendance(page = 1) {
  const wrap = document.getElementById("my-att-table");
  const pg = document.getElementById("my-att-pg");
  try {
    const data = await api.get("/me/attendance", { page, page_size: 15 });
    if (!data.items.length) {
      wrap.innerHTML = `<div class="empty-state"><h3>Chưa có lịch sử điểm danh</h3><p>Các sự kiện bạn đã check-in thành công sẽ xuất hiện tại đây.</p></div>`;
      pg.innerHTML = "";
      return;
    }

    wrap.innerHTML = `
      <table class="table">
        <thead>
          <tr>
            <th>Sự kiện</th>
            <th>Địa điểm</th>
            <th>Giờ điểm danh</th>
            <th>Phương thức</th>
            <th>Cổng</th>
            <th>Đúng giờ / Muộn</th>
          </tr>
        </thead>
        <tbody>
          ${data.items
            .map(
              (a) => `
              <tr>
                <td><a href="event-detail.html?id=${a.event_id}"><strong>${escapeHtml(a.event_name)}</strong></a></td>
                <td>${escapeHtml(a.location)}</td>
                <td class="mono">${formatDateTime(a.checkin_time)}</td>
                <td class="mono">${escapeHtml(a.method)}</td>
                <td>${escapeHtml(a.gate || "—")}</td>
                <td>${a.is_late ? '<span class="badge badge-warning">Đi muộn</span>' : '<span class="badge badge-success">Đúng giờ</span>'}</td>
              </tr>
            `
            )
            .join("")}
        </tbody>
      </table>
    `;
    renderPagination(pg, data, (nextPage) => loadMyAttendance(nextPage));
  } catch (err) {
    wrap.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
  }
}

(async function boot() {
  const user = await initAppLayout({ requiredRoles: ["Attendee"] });
  if (!user) return;

  document.querySelectorAll("[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-tab]").forEach((b) => b.classList.toggle("active", b === btn));
      const isRegs = btn.dataset.tab === "regs";
      document.getElementById("sec-regs").hidden = !isRegs;
      document.getElementById("sec-attendance").hidden = isRegs;
      if (isRegs) loadMyRegistrations(1);
      else loadMyAttendance(1);
    });
  });

  document.getElementById("reg-status-filter").addEventListener("change", () => loadMyRegistrations(1));
  await loadMyRegistrations(1);
})();
