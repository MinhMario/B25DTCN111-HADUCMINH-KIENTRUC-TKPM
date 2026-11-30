// Tiện ích định dạng, chống XSS, hiển thị badge, modal, phân trang và thông báo toast
function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatDateTime(isoStr) {
  if (!isoStr) return "—";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return escapeHtml(isoStr);
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function toInputDateTime(isoStr) {
  if (!isoStr) return "";
  return String(isoStr).slice(0, 16);
}

function fromInputDateTime(val) {
  if (!val) return null;
  return val.length === 16 ? `${val}:00` : val;
}

function nowVnIsoSeconds() {
  const now = new Date();
  const vnTime = new Date(now.getTime() + (7 * 60 + now.getTimezoneOffset()) * 60000);
  const pad = (n) => String(n).padStart(2, "0");
  return (
    `${vnTime.getFullYear()}-${pad(vnTime.getMonth() + 1)}-${pad(vnTime.getDate())}` +
    `T${pad(vnTime.getHours())}:${pad(vnTime.getMinutes())}:${pad(vnTime.getSeconds())}`
  );
}

function generateUuidV4() {
  if (window.crypto && window.crypto.randomUUID) {
    return window.crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

const STATUS_META = {
  // Event statuses
  Draft: { cls: "badge-neutral", label: "Bản nháp (Draft)" },
  Upcoming: { cls: "badge-info", label: "Sắp diễn ra" },
  Ongoing: { cls: "badge-success", label: "Đang diễn ra" },
  Completed: { cls: "badge-neutral", label: "Đã kết thúc" },
  Cancelled: { cls: "badge-danger", label: "Đã hủy" },
  // Registration statuses
  Pending: { cls: "badge-warning", label: "Chờ duyệt" },
  Registered: { cls: "badge-info", label: "Đã đăng ký" },
  Waitlisted: { cls: "badge-warning", label: "Danh sách chờ" },
  Checked_in: { cls: "badge-success", label: "Đã điểm danh" },
  Rejected: { cls: "badge-danger", label: "Từ chối" },
  // User statuses
  Active: { cls: "badge-success", label: "Hoạt động" },
  Locked: { cls: "badge-danger", label: "Đã khóa" },
};

function statusBadge(status) {
  const m = STATUS_META[status] || { cls: "badge-neutral", label: status || "—" };
  return `<span class="badge ${m.cls}">${escapeHtml(m.label)}</span>`;
}

function roleBadge(role) {
  const map = {
    Admin: "badge-danger",
    Organizer: "badge-info",
    Staff: "badge-warning",
    Attendee: "badge-neutral",
  };
  return `<span class="badge ${map[role] || "badge-neutral"}">${escapeHtml(role || "Khách")}</span>`;
}

function showToast(message, type = "info") {
  let container = document.getElementById("toast-container");
  if (!container) {
    container = document.createElement("div");
    container.id = "toast-container";
    container.className = "toast-container";
    container.setAttribute("aria-live", "polite");
    document.body.appendChild(container);
  }
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 4000);
}

function downloadBlobFile(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function openModal(id) {
  const el = document.getElementById(id);
  if (el) {
    el.hidden = false;
    const firstInput = el.querySelector("input, select, textarea, button:not([data-close-modal])");
    if (firstInput) firstInput.focus();
  }
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.hidden = true;
}

document.addEventListener("click", (e) => {
  const closeBtn = e.target.closest("[data-close-modal]");
  if (closeBtn) {
    const modal = closeBtn.closest(".modal-backdrop");
    if (modal) modal.hidden = true;
  } else if (e.target.classList.contains("modal-backdrop")) {
    e.target.hidden = true;
  }
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    document.querySelectorAll(".modal-backdrop:not([hidden])").forEach((m) => {
      m.hidden = true;
    });
  }
});

function renderPagination(containerEl, { total, page, page_size }, onPageChange) {
  if (!containerEl) return;
  const totalPages = Math.max(1, Math.ceil((total || 0) / (page_size || 20)));
  if (total <= page_size && page === 1) {
    containerEl.innerHTML = total > 0 ? `<span>Tổng cộng: <strong>${total}</strong> mục</span><span></span>` : "";
    return;
  }
  containerEl.innerHTML = `
    <span>Trang <strong>${page}</strong> / ${totalPages} (Tổng <strong>${total}</strong> mục)</span>
    <div style="display:flex;gap:0.5rem;">
      <button type="button" class="btn btn-sm" data-pg="prev" ${page <= 1 ? "disabled" : ""}>← Trước</button>
      <button type="button" class="btn btn-sm" data-pg="next" ${page >= totalPages ? "disabled" : ""}>Sau →</button>
    </div>
  `;
  containerEl.querySelector('[data-pg="prev"]')?.addEventListener("click", () => onPageChange(page - 1));
  containerEl.querySelector('[data-pg="next"]')?.addEventListener("click", () => onPageChange(page + 1));
}
