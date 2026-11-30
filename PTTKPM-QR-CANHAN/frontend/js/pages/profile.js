// Hồ sơ cá nhân & Đổi mật khẩu (hỗ trợ cả chế độ ép đổi mật khẩu tạm)
(async function boot() {
  if (!getAuthToken()) {
    window.location.href = "login.html";
    return;
  }

  const user = await initAppLayout();
  const isForcePw =
    new URLSearchParams(window.location.search).get("force_pw") === "1" ||
    localStorage.getItem("qr_must_change_pw") === "1";

  const alertEl = document.getElementById("force-pw-alert");
  const profileCard = document.getElementById("profile-card");

  if (isForcePw) {
    alertEl.hidden = false;
    profileCard.style.opacity = "0.5";
    profileCard.style.pointerEvents = "none";
  } else if (user) {
    document.getElementById("profile-role-badge").innerHTML = roleBadge(user.role);
    document.getElementById("pf-email").value = user.email || "";
    document.getElementById("pf-name").value = user.full_name || "";
    document.getElementById("pf-phone").value = user.phone || "";
    document.getElementById("pf-code").value = user.student_code || "";
    document.getElementById("pf-org").value = user.organization || "";
  }

  document.getElementById("form-profile").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const updated = await api.put("/users/me", {
        full_name: document.getElementById("pf-name").value.trim(),
        phone: document.getElementById("pf-phone").value.trim() || null,
        student_code: document.getElementById("pf-code").value.trim() || null,
        organization: document.getElementById("pf-org").value.trim() || null,
      });
      renderShell(updated);
      showToast("Đã cập nhật hồ sơ cá nhân", "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("form-change-pw").addEventListener("submit", async (e) => {
    e.preventDefault();
    const curPw = document.getElementById("pw-current").value;
    const newPw = document.getElementById("pw-new").value;
    const cfmPw = document.getElementById("pw-confirm").value;
    if (newPw !== cfmPw) {
      showToast("Mật khẩu nhập lại không khớp", "error");
      return;
    }

    try {
      await api.post("/auth/change-password", {
        current_password: curPw,
        new_password: newPw,
      });
      localStorage.setItem("qr_must_change_pw", "0");
      showToast("Đổi mật khẩu thành công!", "success");
      e.target.reset();
      if (isForcePw) {
        window.location.href = "profile.html";
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  });
})();
