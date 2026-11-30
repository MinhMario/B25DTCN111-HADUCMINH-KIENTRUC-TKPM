// Trang chi tiết sự kiện & Đăng ký tham dự / Hiển thị vé QR trực tiếp
const eventId = Number(new URLSearchParams(window.location.search).get("id") || 0);
let activeQrObjectUrl = null;

async function renderQrInline(regId) {
  const holder = document.getElementById("inline-qr-section");
  if (!holder) return;
  holder.innerHTML = `<p class="form-hint">Đang tải vé điện tử QR...</p>`;

  try {
    const [ticket, pngBlob] = await Promise.all([
      api.get(`/registrations/${regId}/qr`),
      api.blob(`/registrations/${regId}/qr`, { format: "png" }),
    ]);
    if (activeQrObjectUrl) URL.revokeObjectURL(activeQrObjectUrl);
    activeQrObjectUrl = URL.createObjectURL(pngBlob);

    holder.innerHTML = `
      <div class="qr-ticket-box" style="margin-top:1rem;">
        <strong>Vé điện tử QR của bạn (#${ticket.registration_id})</strong>
        <img src="${activeQrObjectUrl}" alt="Mã QR điểm danh" />
        <code class="mono" style="word-break:break-all;background:#fff;padding:0.35rem 0.6rem;border-radius:6px;border:1px solid var(--border-default);">${escapeHtml(ticket.qr_token)}</code>
        <div style="display:flex;flex-wrap:wrap;gap:0.5rem;justify-content:center;">
          <button type="button" id="btn-dl-qr" class="btn btn-sm btn-primary">Tải ảnh PNG</button>
          <button type="button" id="btn-copy-qr" class="btn btn-sm">Sao chép mã token</button>
        </div>
      </div>
    `;

    document.getElementById("btn-dl-qr")?.addEventListener("click", () => {
      downloadBlobFile(pngBlob, `ve_qr_sukien_${ticket.event.event_id}_reg_${ticket.registration_id}.png`);
    });
    document.getElementById("btn-copy-qr")?.addEventListener("click", async () => {
      await navigator.clipboard.writeText(ticket.qr_token);
      showToast("Đã sao chép token QR", "success");
    });
  } catch (err) {
    holder.innerHTML = `<p class="form-hint">${escapeHtml(err.message)}</p>`;
  }
}

async function loadDetail(user) {
  const box = document.getElementById("event-detail-box");
  if (!eventId) {
    box.innerHTML = `<div class="empty-state"><h3>Thiếu mã sự kiện</h3></div>`;
    return;
  }

  try {
    const ev = await api.get(`/events/${eventId}`);
    const bannerHtml = ev.banner_url
      ? `<div style="max-height:300px;overflow:hidden;border-radius:var(--radius-md);margin-bottom:1.25rem;border:1px solid var(--border-default);">
           <img src="${escapeHtml(resolveMediaUrl(ev.banner_url))}" alt="${escapeHtml(ev.event_name)}" style="width:100%;max-height:300px;object-fit:cover;display:block;" />
         </div>`
      : "";

    const slotInfo =
      ev.max_attendees === null
        ? "Không giới hạn số lượng"
        : `Còn ${ev.remaining_slots} / ${ev.max_attendees} chỗ`;

    let actionArea = "";
    if (!user) {
      const nextUrl = encodeURIComponent(window.location.pathname + window.location.search);
      actionArea = `<a class="btn btn-primary" href="login.html?next=${nextUrl}">Đăng nhập để đăng ký tham dự</a>`;
    } else if (user.role === "Attendee") {
      const myReg = ev.my_registration;
      if (!myReg || ["Cancelled", "Rejected"].includes(myReg.status)) {
        actionArea = `
          ${myReg ? `<p class="form-hint">Đăng ký trước đó: ${statusBadge(myReg.status)} — Bạn có thể đăng ký lại.</p>` : ""}
          <button type="button" id="btn-register-now" class="btn btn-primary">Đăng ký tham dự sự kiện</button>
        `;
      } else {
        const canCancel = ["Pending", "Waitlisted", "Registered"].includes(myReg.status);
        actionArea = `
          <div style="display:flex;flex-wrap:wrap;align-items:center;gap:0.75rem;">
            <span>Trạng thái của bạn: ${statusBadge(myReg.status)}</span>
            ${canCancel ? `<button type="button" id="btn-cancel-reg" class="btn btn-sm btn-danger">Hủy đăng ký</button>` : ""}
            <a href="my-tickets.html" class="btn btn-sm">Quản lý vé của tôi</a>
          </div>
          <div id="inline-qr-section"></div>
        `;
      }
    } else if (user.role === "Organizer" && ev.organizer_id === user.user_id) {
      actionArea = `<a class="btn btn-primary" href="organizer-event.html?id=${ev.event_id}">Quản lý & Điều hành sự kiện này →</a>`;
    }

    box.innerHTML = `
      ${bannerHtml}
      <div style="display:flex;flex-wrap:wrap;align-items:center;gap:0.5rem;margin-bottom:0.5rem;">
        ${statusBadge(ev.status)}
        <span class="badge badge-neutral">${ev.require_approval ? "Cần Ban tổ chức duyệt" : "Tự động duyệt & cấp QR"}</span>
      </div>
      <h1 class="page-title" style="margin-bottom:0.75rem;">${escapeHtml(ev.event_name)}</h1>
      <div class="stats-grid" style="margin-top:1rem;">
        <div class="stat-card">
          <div class="stat-label">Thời gian bắt đầu</div>
          <div class="stat-value" style="font-size:1.05rem;">${formatDateTime(ev.start_time)}</div>
          <div class="stat-meta">Kết thúc: ${formatDateTime(ev.end_time)}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Địa điểm tổ chức</div>
          <div class="stat-value" style="font-size:1.05rem;">${escapeHtml(ev.location)}</div>
          <div class="stat-meta">Đơn vị: ${escapeHtml(ev.organizer_name || "Ban tổ chức")}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">Số chỗ & Hạn đăng ký</div>
          <div class="stat-value" style="font-size:1.05rem;">${escapeHtml(slotInfo)}</div>
          <div class="stat-meta">Hạn ĐK: ${ev.registration_deadline ? formatDateTime(ev.registration_deadline) : "Tới khi bắt đầu"}</div>
        </div>
      </div>

      ${ev.cancel_reason ? `<div class="alert alert-danger"><strong>Lý do hủy sự kiện:</strong> ${escapeHtml(ev.cancel_reason)}</div>` : ""}

      <div style="margin:1.25rem 0;padding:1rem;background:var(--bg-page);border-radius:var(--radius-md);border:1px solid var(--border-default);">
        <h2 class="card-title" style="margin-bottom:0.5rem;">Giới thiệu sự kiện</h2>
        <p style="margin:0;white-space:pre-line;color:var(--text-secondary);">${escapeHtml(ev.description || "Chưa có mô tả chi tiết.")}</p>
      </div>

      <div style="padding-top:1rem;border-top:1px solid var(--border-default);">
        ${actionArea}
      </div>
    `;

    document.getElementById("btn-register-now")?.addEventListener("click", async () => {
      try {
        const reg = await api.post(`/events/${ev.event_id}/registrations`);
        showToast(`Đăng ký thành công! Trạng thái: ${reg.status}`, "success");
        await loadDetail(user);
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("btn-cancel-reg")?.addEventListener("click", async () => {
      if (!confirm("Bạn chắc chắn muốn hủy đăng ký tham dự sự kiện này?")) return;
      try {
        await api.post(`/registrations/${ev.my_registration.registration_id}/cancel`);
        showToast("Đã hủy đăng ký tham dự", "success");
        await loadDetail(user);
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    if (
      user?.role === "Attendee" &&
      ev.my_registration &&
      ["Registered", "Checked_in"].includes(ev.my_registration.status)
    ) {
      await renderQrInline(ev.my_registration.registration_id);
    }
  } catch (err) {
    box.innerHTML = `<div class="empty-state"><h3>Không tìm thấy sự kiện</h3><p>${escapeHtml(err.message)}</p></div>`;
  }
}

(async function boot() {
  const user = await initAppLayout();
  await loadDetail(user);
})();
