// Trang chủ khám phá sự kiện công khai (P / Attendee)
let currentPage = 1;

function renderRoleShortcut(user) {
  const banner = document.getElementById("role-shortcut-banner");
  if (!banner || !user) return;

  const map = {
    Organizer: {
      text: "Bạn đang đăng nhập với vai trò Người tổ chức (Organizer).",
      href: "pages/organizer.html",
      btn: "Mở Quản lý sự kiện →",
    },
    Staff: {
      text: "Bạn đang đăng nhập với vai trò Nhân viên điểm danh (Staff).",
      href: "pages/staff-checkin.html",
      btn: "Mở Trạm quét QR →",
    },
    Admin: {
      text: "Bạn đang đăng nhập với vai trò Quản trị viên (Admin).",
      href: "pages/admin.html",
      btn: "Mở Bảng quản trị →",
    },
  };
  const info = map[user.role];
  if (!info) return;

  banner.innerHTML = `
    <div class="alert" style="display:flex;align-items:center;justify-content:space-between;gap:1rem;background:var(--primary-soft);border-color:#bfdbfe;">
      <span><strong>Không gian làm việc:</strong> ${escapeHtml(info.text)}</span>
      <a href="${info.href}" class="btn btn-sm btn-primary">${escapeHtml(info.btn)}</a>
    </div>
  `;
}

async function loadPublicEvents(page = 1) {
  currentPage = page;
  const container = document.getElementById("events-container");
  const pgEl = document.getElementById("events-pagination");
  container.innerHTML = `<div class="card empty-state" style="grid-column:1/-1;"><p>Đang tải danh sách sự kiện...</p></div>`;

  const params = {
    page,
    page_size: 9,
    q: document.getElementById("f-q").value.trim() || undefined,
    status: document.getElementById("f-status").value || undefined,
    from: fromInputDateTime(document.getElementById("f-from").value) || undefined,
    to: fromInputDateTime(document.getElementById("f-to").value) || undefined,
  };

  try {
    const data = await api.get("/events", params);
    if (!data.items || data.items.length === 0) {
      container.innerHTML = `
        <div class="card empty-state" style="grid-column:1/-1;">
          <h3>Không tìm thấy sự kiện nào</h3>
          <p>Hiện chưa có sự kiện công khai phù hợp với bộ lọc của bạn.</p>
        </div>
      `;
      pgEl.innerHTML = "";
      return;
    }

    container.innerHTML = data.items
      .map((ev) => {
        const bannerHtml = ev.banner_url
          ? `<img src="${escapeHtml(resolveMediaUrl(ev.banner_url))}" alt="${escapeHtml(ev.event_name)}" />`
          : `<span class="event-banner-placeholder">QR EVENT · #${ev.event_id}</span>`;

        const slotText =
          ev.max_attendees === null
            ? "Không giới hạn chỗ"
            : `Còn ${ev.remaining_slots} / ${ev.max_attendees} chỗ`;

        const myRegHtml = ev.my_registration
          ? statusBadge(ev.my_registration.status)
          : `<span class="form-hint">${ev.require_approval ? "Cần BTC duyệt" : "Cấp vé tự động"}</span>`;

        return `
          <article class="event-card">
            <div class="event-banner">${bannerHtml}</div>
            <div class="event-card-body">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:0.5rem;">
                ${statusBadge(ev.status)}
                <span class="form-hint">${escapeHtml(slotText)}</span>
              </div>
              <h2 class="event-card-title">${escapeHtml(ev.event_name)}</h2>
              <div class="event-meta-list">
                <span><strong>Thời gian:</strong> ${formatDateTime(ev.start_time)}</span>
                <span><strong>Địa điểm:</strong> ${escapeHtml(ev.location)}</span>
                <span><strong>Tổ chức:</strong> ${escapeHtml(ev.organizer_name || "Ban tổ chức")}</span>
              </div>
            </div>
            <div class="event-card-footer">
              <div>${myRegHtml}</div>
              <a href="pages/event-detail.html?id=${ev.event_id}" class="btn btn-sm btn-primary">Xem chi tiết →</a>
            </div>
          </article>
        `;
      })
      .join("");

    renderPagination(pgEl, data, (nextPage) => loadPublicEvents(nextPage));
  } catch (err) {
    container.innerHTML = `
      <div class="card empty-state" style="grid-column:1/-1;">
        <h3>Không tải được sự kiện</h3>
        <p>${escapeHtml(err.message)}</p>
      </div>
    `;
  }
}

(async function boot() {
  const user = await initAppLayout();
  renderRoleShortcut(user);

  document.getElementById("filter-form").addEventListener("submit", (e) => {
    e.preventDefault();
    loadPublicEvents(1);
  });

  document.getElementById("btn-reset-filter").addEventListener("click", () => {
    document.getElementById("filter-form").reset();
    loadPublicEvents(1);
  });

  await loadPublicEvents(1);
})();
