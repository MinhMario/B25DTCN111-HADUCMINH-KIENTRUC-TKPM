// Xử lý Đăng nhập, Đăng ký Attendee, Xác thực Email & Quên / Đặt lại mật khẩu
function switchAuthTab(tabName) {
  document.querySelectorAll("[data-auth-tab]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.authTab === tabName);
  });
  ["login", "register", "verify", "forgot"].forEach((name) => {
    const pane = document.getElementById(`pane-${name}`);
    if (pane) pane.hidden = name !== tabName;
  });
}

function showVerifyDevToken(devToken, email) {
  const banner = document.getElementById("verify-dev-banner");
  if (!banner) return;
  if (!devToken) {
    banner.innerHTML = "";
    return;
  }
  document.getElementById("ver-token").value = devToken;
  banner.innerHTML = `
    <div class="alert alert-warning">
      <strong>Chế độ Local (chưa điền SMTP_HOST trong .env):</strong><br/>
      Hệ thống đã tự động điền mã xác thực của <strong>${escapeHtml(email || "tài khoản")}</strong> vào ô bên dưới.<br/>
      Bạn chỉ cần nhấn nút <strong>"Kích hoạt tài khoản"</strong> ngay bên dưới để hoàn tất!
    </div>
  `;
}

function showForgotDevToken(devToken, email) {
  const banner = document.getElementById("forgot-dev-banner");
  if (!banner) return;
  if (!devToken) {
    banner.innerHTML = "";
    return;
  }
  document.getElementById("reset-token").value = devToken;
  banner.innerHTML = `
    <div class="alert alert-warning">
      <strong>Chế độ Local (chưa điền SMTP_HOST trong .env):</strong><br/>
      Đã tự động điền mã đặt lại mật khẩu cho <strong>${escapeHtml(email || "tài khoản")}</strong> vào Bước 2 bên dưới. Hãy nhập mật khẩu mới và bấm xác nhận.
    </div>
  `;
}

function redirectAfterLogin(role, mustChangePw) {
  if (mustChangePw) {
    window.location.href = "profile.html?force_pw=1";
    return;
  }
  const params = new URLSearchParams(window.location.search);
  const next = params.get("next");
  if (next && next.startsWith("/")) {
    window.location.href = next;
    return;
  }
  if (role === "Admin") window.location.href = "admin.html";
  else if (role === "Organizer") window.location.href = "organizer.html";
  else if (role === "Staff") window.location.href = "staff-checkin.html";
  else window.location.href = "../index.html";
}

(async function boot() {
  await initAppLayout();

  document.querySelectorAll("[data-auth-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchAuthTab(btn.dataset.authTab));
  });

  document.querySelectorAll("[data-demo]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("login-email").value = btn.dataset.demo;
      document.getElementById("login-password").value = "QrEvent@2026";
      showToast(`Đã điền ${btn.dataset.demo}`, "info");
    });
  });

  document.getElementById("form-login").addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = document.getElementById("login-email").value.trim();
    try {
      const res = await api.post("/auth/login", {
        email,
        password: document.getElementById("login-password").value,
      });
      saveAuthSession(res);
      showToast("Đăng nhập thành công!", "success");
      redirectAfterLogin(res.role, res.must_change_password);
    } catch (err) {
      showToast(err.message, "error");
      if (err.code === "EMAIL_NOT_VERIFIED") {
        document.getElementById("resend-email").value = email;
        switchAuthTab("verify");
        // Tự động cấp lại mã xác thực ngay để người dùng kích hoạt luôn nếu chưa có mã
        try {
          const rResend = await api.post("/auth/resend-verification", { email });
          if (rResend.dev_token) {
            showVerifyDevToken(rResend.dev_token, email);
          }
        } catch {}
      }
    }
  });

  document.getElementById("form-register").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const email = document.getElementById("reg-email").value.trim();
      const created = await api.post("/auth/register", {
        full_name: document.getElementById("reg-name").value.trim(),
        email,
        password: document.getElementById("reg-password").value,
        phone: document.getElementById("reg-phone").value.trim() || null,
        student_code: document.getElementById("reg-code").value.trim() || null,
        organization: document.getElementById("reg-org").value.trim() || null,
      });
      document.getElementById("resend-email").value = email;
      document.getElementById("login-email").value = email;
      switchAuthTab("verify");
      if (created.dev_token) {
        showVerifyDevToken(created.dev_token, email);
        showToast("Đăng ký thành công! Nhấn 'Kích hoạt tài khoản' để xác thực ngay.", "success");
      } else {
        showToast("Đăng ký thành công! Vui lòng kiểm tra hộp thư email để xác thực.", "success");
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("form-verify").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api.post("/auth/verify-email", {
        token: document.getElementById("ver-token").value.trim(),
      });
      document.getElementById("verify-dev-banner").innerHTML = "";
      document.getElementById("ver-token").value = "";
      showToast("Xác thực email thành công! Bạn có thể đăng nhập ngay.", "success");
      switchAuthTab("login");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("form-resend-verify").addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = document.getElementById("resend-email").value.trim();
    try {
      const res = await api.post("/auth/resend-verification", { email });
      if (res.dev_token) {
        showVerifyDevToken(res.dev_token, email);
      }
      showToast(res.message, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("form-forgot").addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = document.getElementById("forgot-email").value.trim();
    try {
      const res = await api.post("/auth/forgot-password", { email });
      if (res.dev_token) {
        showForgotDevToken(res.dev_token, email);
        document.getElementById("reset-pw").focus();
      }
      showToast(res.message, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("form-reset").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api.post("/auth/reset-password", {
        token: document.getElementById("reset-token").value.trim(),
        new_password: document.getElementById("reset-pw").value,
      });
      document.getElementById("forgot-dev-banner").innerHTML = "";
      showToast("Đặt lại mật khẩu thành công! Mời bạn đăng nhập.", "success");
      switchAuthTab("login");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Hỗ trợ bấm thẳng liên kết từ email (?verify_token=... hoặc ?reset_token=...)
  const query = new URLSearchParams(window.location.search);
  const urlVerifyToken = query.get("verify_token");
  const urlResetToken = query.get("reset_token");
  if (urlVerifyToken) {
    switchAuthTab("verify");
    document.getElementById("ver-token").value = urlVerifyToken;
    try {
      await api.post("/auth/verify-email", { token: urlVerifyToken });
      showToast("Xác thực email từ liên kết thành công! Mời bạn đăng nhập.", "success");
      switchAuthTab("login");
    } catch (err) {
      showToast(err.message, "error");
    }
  } else if (urlResetToken) {
    switchAuthTab("forgot");
    document.getElementById("reset-token").value = urlResetToken;
  }
})();
