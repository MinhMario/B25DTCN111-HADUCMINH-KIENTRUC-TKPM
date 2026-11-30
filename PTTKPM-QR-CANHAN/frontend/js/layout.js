// App Shell dùng chung: Header + Sidebar phân quyền theo vai trò + Kiểm tra kết nối Backend
let currentUser = null;

const ICONS = {
  calendar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>',
  ticket: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z"/><path d="M13 5v2"/><path d="M13 17v2"/><path d="M13 11v2"/></svg>',
  briefcase: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/></svg>',
  scan: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/><line x1="7" y1="12" x2="17" y2="12"/></svg>',
  shield: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>',
  user: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>',
  menu: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="20" height="20"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>',
};

function getRootPrefix() {
  return document.body.dataset.root || "./";
}

function buildNavItems(role, root) {
  const items = [
    { href: `${root}index.html`, match: "index.html", label: "Sự kiện công khai", icon: ICONS.calendar },
  ];

  if (role === "Attendee") {
    items.push({
      href: `${root}pages/my-tickets.html`,
      match: "my-tickets.html",
      label: "Vé QR & Lịch sử tham dự",
      icon: ICONS.ticket,
    });
  }

  if (role === "Organizer") {
    items.push({
      href: `${root}pages/organizer.html`,
      match: "organizer",
      label: "Quản lý sự kiện (Organizer)",
      icon: ICONS.briefcase,
    });
  }

  if (role === "Staff") {
    items.push({
      href: `${root}pages/staff-checkin.html`,
      match: "staff-checkin.html",
      label: "Trạm Điểm danh QR (Staff)",
      icon: ICONS.scan,
    });
  }

  if (role === "Admin") {
    items.push({
      href: `${root}pages/admin.html`,
      match: "admin.html",
      label: "Quản trị hệ thống (Admin)",
      icon: ICONS.shield,
    });
  }

  if (role) {
    items.push({
      href: `${root}pages/profile.html`,
      match: "profile.html",
      label: "Hồ sơ & Đổi mật khẩu",
      icon: ICONS.user,
    });
  }

  return items;
}

function renderShell(user) {
  const root = getRootPrefix();
  const headerEl = document.getElementById("app-header");
  const sidebarEl = document.getElementById("app-sidebar");
  if (!headerEl || !sidebarEl) return;

  const pathname = window.location.pathname;
  const isHome = pathname.endsWith("index.html") || pathname.endsWith("/") || pathname.endsWith("/frontend");

  const authButtons = user
    ? `
      <span class="hide-sm">${roleBadge(user.role)}</span>
      <a href="${root}pages/profile.html" class="btn btn-sm hide-sm">${escapeHtml(user.full_name)}</a>
      <button type="button" id="btn-logout" class="btn btn-sm btn-danger">Đăng xuất</button>
    `
    : `
      <a href="${root}pages/login.html" class="btn btn-sm btn-primary">Đăng nhập / Đăng ký</a>
    `;

  headerEl.innerHTML = `
    <div class="header-left">
      <button type="button" id="btn-mobile-menu" class="btn btn-sm mobile-menu-btn" aria-label="Mở menu điều hướng">${ICONS.menu}</button>
      <a href="${root}index.html" class="brand-link">
        <span class="brand-mark">QR</span>
        <span>QR Event Attendance</span>
      </a>
      <span id="backend-health-pill" class="health-pill hide-sm" title="Trạng thái kết nối Backend & CSDL SQLite">
        <span class="health-dot"></span>
        <span id="backend-health-text">Đang kiểm tra API...</span>
      </span>
    </div>
    <div class="header-right">
      ${authButtons}
    </div>
  `;

  const navItems = buildNavItems(user?.role || null, root);
  sidebarEl.innerHTML = `
    <div class="sidebar-role-box">
      <strong>${escapeHtml(user ? user.full_name : "Khách tham quan")}</strong>
      <small>${escapeHtml(user ? `${user.email} · ${user.role}` : "Đăng nhập để đăng ký & nhận vé QR")}</small>
    </div>
    <div>
      <p class="nav-group-label">Điều hướng</p>
      <ul class="nav-list">
        ${navItems
          .map((it) => {
            const active =
              it.match === "index.html"
                ? isHome
                : pathname.includes(it.match);
            return `
              <li>
                <a href="${it.href}" class="nav-link ${active ? "active" : ""}">
                  ${it.icon}
                  <span>${escapeHtml(it.label)}</span>
                </a>
              </li>
            `;
          })
          .join("")}
      </ul>
    </div>
  `;

  document.getElementById("btn-mobile-menu")?.addEventListener("click", () => {
    sidebarEl.classList.toggle("open");
  });

  document.getElementById("btn-logout")?.addEventListener("click", () => {
    clearAuthSession();
    showToast("Đã đăng xuất", "info");
    window.location.href = `${root}pages/login.html`;
  });
}

async function checkBackendHealth() {
  const pill = document.getElementById("backend-health-pill");
  const txt = document.getElementById("backend-health-text");
  if (!pill || !txt) return;
  try {
    const res = await api.get("/health");
    pill.classList.remove("err");
    pill.classList.add("ok");
    const dbLabel = (res.engine || "sqlite").toUpperCase();
    txt.textContent = `API OK · ${dbLabel} ${res.database}`;
  } catch {
    pill.classList.remove("ok");
    pill.classList.add("err");
    txt.textContent = "Mất kết nối API";
  }
}

async function initAppLayout({ requiredRoles = null } = {}) {
  const root = getRootPrefix();
  const token = getAuthToken();
  const mustChangePw = localStorage.getItem("qr_must_change_pw") === "1";
  const onProfilePage = window.location.pathname.endsWith("profile.html");
  const onLoginPage = window.location.pathname.endsWith("login.html");

  renderShell(null);

  if (token) {
    if (mustChangePw && !onProfilePage && !onLoginPage) {
      window.location.href = `${root}pages/profile.html?force_pw=1`;
      return null;
    }
    try {
      currentUser = await api.get("/users/me");
      localStorage.setItem("qr_user_role", currentUser.role);
      localStorage.setItem("qr_must_change_pw", currentUser.must_change_password ? "1" : "0");
      renderShell(currentUser);
    } catch (err) {
      if (err.code === "PASSWORD_CHANGE_REQUIRED") {
        const minimalUser = {
          full_name: "Tài khoản mật khẩu tạm",
          email: "Bắt buộc đổi mật khẩu",
          role: localStorage.getItem("qr_user_role") || "Staff",
          must_change_password: true,
        };
        currentUser = minimalUser;
        renderShell(minimalUser);
        if (!onProfilePage && !onLoginPage) {
          window.location.href = `${root}pages/profile.html?force_pw=1`;
          return null;
        }
      } else {
        currentUser = null;
        renderShell(null);
      }
    }
  }

  checkBackendHealth();

  if (requiredRoles && requiredRoles.length > 0) {
    if (!currentUser) {
      const next = encodeURIComponent(window.location.pathname + window.location.search);
      window.location.href = `${root}pages/login.html?next=${next}`;
      return null;
    }
    if (!requiredRoles.includes(currentUser.role)) {
      const main = document.getElementById("page-root");
      if (main) {
        main.innerHTML = `
          <div class="card empty-state">
            <h3>Không đủ quyền truy cập (403)</h3>
            <p>Trang này chỉ dành cho vai trò: <strong>${escapeHtml(requiredRoles.join(", "))}</strong>. Vai trò hiện tại của bạn là <strong>${escapeHtml(currentUser.role)}</strong>.</p>
            <a class="btn btn-primary" href="${root}index.html" style="margin-top:0.75rem;">Về trang chủ</a>
          </div>
        `;
      }
      return null;
    }
  }

  return currentUser;
}

window.addEventListener("auth:expired", (e) => {
  if (window.location.pathname.endsWith("login.html")) return;
  const root = getRootPrefix();
  showToast(e.detail?.message || "Phiên đăng nhập đã hết hạn", "error");
  setTimeout(() => {
    window.location.href = `${root}pages/login.html`;
  }, 600);
});

window.addEventListener("auth:must-change-password", () => {
  const root = getRootPrefix();
  if (!window.location.pathname.endsWith("profile.html")) {
    window.location.href = `${root}pages/profile.html?force_pw=1`;
  }
});
