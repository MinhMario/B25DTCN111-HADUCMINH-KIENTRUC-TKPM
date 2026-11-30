// Danh sách & CRUD sự kiện của Organizer
let orgEventsCache = [];
let orgPage = 1;
let bannerTargetEventId = null;

async function loadOrganizerEvents(page = 1) {
  orgPage = page;
  const wrap = document.getElementById("org-events-table");
  const pg = document.getElementById("org-events-pg");

  const params = {
    page,
    page_size: 15,
    q: document.getElementById("of-q").value.trim() || undefined,
    status: document.getElementById("of-status").value || undefined,
    from: fromInputDateTime(document.getElementById("of-from").value) || undefined,
    to: fromInputDateTime(document.getElementById("of-to").value) || undefined,
  };

  try {
    const data = await api.get("/organizer/events", params);
    orgEventsCache = data.items || [];

    if (!orgEventsCache.length) {
      wrap.innerHTML = `
        <div class="empty-state">
          <h3>Chưa có sự kiện nào</h3>
          <p>Nhấn "+ Tạo sự kiện mới" để bắt đầu tạo bản nháp đầu tiên.</p>
        </div>
      `;
      pg.innerHTML = "";
      return;
    }

    wrap.innerHTML = `
      <table class="table">
        <thead>
          <tr>
            <th>ID</th>
            <th>Sự kiện & Banner</th>
            <th>Thời gian</th>
            <th>Sức chứa</th>
            <th>Trạng thái</th>
            <th>Thao tác</th>
          </tr>
        </thead>
        <tbody>
          ${orgEventsCache
            .map((ev) => {
              const editable = !["Completed", "Cancelled"].includes(ev.status);
              const isDraft = ev.status === "Draft";
              const cancellable = !["Completed", "Cancelled"].includes(ev.status);
              const capText =
                ev.max_attendees === null
                  ? "Không giới hạn"
                  : `Còn ${ev.remaining_slots}/${ev.max_attendees}`;
              return `
                <tr>
                  <td class="mono">#${ev.event_id}</td>
                  <td>
                    <strong>${escapeHtml(ev.event_name)}</strong>
                    <div class="form-hint">${escapeHtml(ev.location)} · ${ev.require_approval ? "Cần duyệt" : "Tự động QR"}</div>
                    ${ev.banner_url ? `<a class="form-hint" href="${escapeHtml(resolveMediaUrl(ev.banner_url))}" target="_blank" rel="noopener">Xem ảnh banner</a>` : ""}
                  </td>
                  <td>
                    <div>${formatDateTime(ev.start_time)}</div>
                    <small class="form-hint">→ ${formatDateTime(ev.end_time)}</small>
                  </td>
                  <td class="mono">${escapeHtml(capText)}</td>
                  <td>${statusBadge(ev.status)}</td>
                  <td>
                    <div style="display:flex;flex-wrap:wrap;gap:0.35rem;">
                      <a href="organizer-event.html?id=${ev.event_id}" class="btn btn-sm btn-primary">Điều hành →</a>
                      ${isDraft ? `<button type="button" class="btn btn-sm btn-success" data-pub="${ev.event_id}">Công bố</button>` : ""}
                      ${editable ? `<button type="button" class="btn btn-sm" data-edit="${ev.event_id}">Sửa</button>` : ""}
                      ${editable ? `<button type="button" class="btn btn-sm" data-banner="${ev.event_id}">Tải Banner</button>` : ""}
                      ${isDraft ? `<button type="button" class="btn btn-sm btn-danger" data-del="${ev.event_id}">Xóa nháp</button>` : ""}
                      ${!isDraft && cancellable ? `<button type="button" class="btn btn-sm btn-danger" data-cancel="${ev.event_id}">Hủy SK</button>` : ""}
                    </div>
                  </td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    `;

    wrap.querySelectorAll("[data-edit]").forEach((btn) => {
      btn.addEventListener("click", () => openEditEventModal(Number(btn.dataset.edit)));
    });
    wrap.querySelectorAll("[data-banner]").forEach((btn) => {
      btn.addEventListener("click", () => {
        bannerTargetEventId = Number(btn.dataset.banner);
        const inp = document.getElementById("hidden-banner-input");
        inp.value = "";
        inp.click();
      });
    });
    wrap.querySelectorAll("[data-pub]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.dataset.pub);
        if (!confirm(`Công bố sự kiện #${id} sang trạng thái Upcoming?`)) return;
        try {
          await api.post(`/events/${id}/publish`);
          showToast("Đã công bố sự kiện!", "success");
          await loadOrganizerEvents(orgPage);
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });
    wrap.querySelectorAll("[data-del]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.dataset.del);
        if (!confirm(`Xóa vĩnh viễn sự kiện nháp #${id}?`)) return;
        try {
          await api.delete(`/events/${id}`);
          showToast("Đã xóa bản nháp", "success");
          await loadOrganizerEvents(orgPage);
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });
    wrap.querySelectorAll("[data-cancel]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = Number(btn.dataset.cancel);
        const reason = prompt("Nhập lý do hủy sự kiện (bắt buộc):");
        if (!reason || !reason.trim()) return;
        try {
          await api.post(`/events/${id}/cancel`, { reason: reason.trim() });
          showToast("Đã hủy sự kiện và thu hồi toàn bộ QR", "success");
          await loadOrganizerEvents(orgPage);
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });

    renderPagination(pg, data, (nextPage) => loadOrganizerEvents(nextPage));
  } catch (err) {
    wrap.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
  }
}

function openCreateEventModal() {
  document.getElementById("modal-event-title").textContent = "Tạo sự kiện mới (Bản nháp)";
  document.getElementById("form-event").reset();
  document.getElementById("ev-id").value = "";
  openModal("modal-event-form");
}

function openEditEventModal(eventId) {
  const ev = orgEventsCache.find((x) => x.event_id === eventId);
  if (!ev) return;
  document.getElementById("modal-event-title").textContent = `Chỉnh sửa sự kiện #${ev.event_id}`;
  document.getElementById("ev-id").value = String(ev.event_id);
  document.getElementById("ev-name").value = ev.event_name;
  document.getElementById("ev-location").value = ev.location;
  document.getElementById("ev-start").value = toInputDateTime(ev.start_time);
  document.getElementById("ev-end").value = toInputDateTime(ev.end_time);
  document.getElementById("ev-deadline").value = toInputDateTime(ev.registration_deadline);
  document.getElementById("ev-max").value = ev.max_attendees ?? "";
  document.getElementById("ev-banner-url").value = ev.banner_url || "";
  document.getElementById("ev-approval").checked = Boolean(ev.require_approval);
  document.getElementById("ev-desc").value = ev.description || "";
  openModal("modal-event-form");
}

(async function boot() {
  const user = await initAppLayout({ requiredRoles: ["Organizer"] });
  if (!user) return;

  document.getElementById("btn-new-event").addEventListener("click", openCreateEventModal);

  document.getElementById("org-filter-form").addEventListener("submit", (e) => {
    e.preventDefault();
    loadOrganizerEvents(1);
  });

  document.getElementById("btn-org-reset").addEventListener("click", () => {
    document.getElementById("org-filter-form").reset();
    loadOrganizerEvents(1);
  });

  document.getElementById("form-event").addEventListener("submit", async (e) => {
    e.preventDefault();
    const idVal = document.getElementById("ev-id").value;
    const maxRaw = document.getElementById("ev-max").value.trim();
    const payload = {
      event_name: document.getElementById("ev-name").value.trim(),
      location: document.getElementById("ev-location").value.trim(),
      start_time: fromInputDateTime(document.getElementById("ev-start").value),
      end_time: fromInputDateTime(document.getElementById("ev-end").value),
      registration_deadline: fromInputDateTime(document.getElementById("ev-deadline").value),
      max_attendees: maxRaw ? Number(maxRaw) : null,
      banner_url: document.getElementById("ev-banner-url").value.trim() || null,
      require_approval: document.getElementById("ev-approval").checked,
      description: document.getElementById("ev-desc").value.trim() || null,
    };

    try {
      if (idVal) {
        await api.put(`/events/${idVal}`, payload);
        showToast("Đã cập nhật sự kiện", "success");
      } else {
        await api.post("/events", payload);
        showToast("Đã tạo sự kiện nháp mới", "success");
      }
      closeModal("modal-event-form");
      await loadOrganizerEvents(orgPage);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("hidden-banner-input").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file || !bannerTargetEventId) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      await api.upload(`/events/${bannerTargetEventId}/banner`, fd);
      showToast("Tải ảnh banner thành công!", "success");
      await loadOrganizerEvents(orgPage);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  await loadOrganizerEvents(1);
})();
