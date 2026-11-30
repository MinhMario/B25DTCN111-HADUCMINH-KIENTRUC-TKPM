// Trạm Điểm Danh QR cho Staff: Camera / Ảnh / Chuỗi token + Offline Sync + Điểm danh thủ công + Dashboard
const OFFLINE_STORAGE_KEY = "qr_offline_scans_v2";
let html5QrScanner = null;
let cameraRunning = false;
let lastScannedToken = "";
let lastScannedAtMs = 0;

function getSelectedEventId() {
  return Number(document.getElementById("st-event-select").value || 0);
}

function getOfflineQueue() {
  try {
    return JSON.parse(localStorage.getItem(OFFLINE_STORAGE_KEY) || "[]");
  } catch {
    return [];
  }
}

function saveOfflineQueue(items) {
  localStorage.setItem(OFFLINE_STORAGE_KEY, JSON.stringify(items));
  renderOfflineQueue();
}

function enqueueOfflineScan(scanItem) {
  const queue = getOfflineQueue();
  if (queue.length >= 200) {
    showToast("Hàng đợi offline đã đầy 200 lượt, vui lòng đồng bộ trước!", "error");
    return;
  }
  queue.push(scanItem);
  saveOfflineQueue(queue);
}

function renderOfflineQueue() {
  const queue = getOfflineQueue();
  document.getElementById("offline-count").textContent = String(queue.length);
  const box = document.getElementById("offline-queue-box");
  if (!queue.length) {
    box.innerHTML = `<p class="form-hint">Chưa có lượt quét nào đang chờ đồng bộ.</p>`;
    return;
  }
  box.innerHTML = `
    <table class="table">
      <thead><tr><th>Sự kiện</th><th>Giờ quét</th><th>Cổng</th><th>Token</th></tr></thead>
      <tbody>
        ${queue
          .slice()
          .reverse()
          .map(
            (q) => `
            <tr>
              <td class="mono">#${q.event_id}</td>
              <td class="mono">${formatDateTime(q.scanned_at)}</td>
              <td>${escapeHtml(q.gate || "—")}</td>
              <td class="mono">${escapeHtml(q.qr_token.slice(0, 18))}...</td>
            </tr>`
          )
          .join("")}
      </tbody>
    </table>
  `;
}

function renderScanResult(result) {
  const el = document.getElementById("scan-result-banner");
  const isOk = Boolean(result.valid);
  const attLine = result.attendee
    ? `<div style="margin-top:0.35rem;font-size:1rem;">Người tham dự: <strong>${escapeHtml(result.attendee.full_name)}</strong> (${escapeHtml(result.attendee.email)})</div>`
    : "";
  const lateBadge =
    result.is_late === true
      ? `<span class="badge badge-warning" style="margin-left:0.5rem;">Đi muộn</span>`
      : result.is_late === false
      ? `<span class="badge badge-success" style="margin-left:0.5rem;">Đúng giờ</span>`
      : "";

  el.innerHTML = `
    <div class="scan-result-panel ${isOk ? "valid" : "invalid"}">
      <div style="font-size:1.25rem;font-weight:800;">
        ${isOk ? "✓ HỢP LỆ" : "✕ TỪ CHỐI"} · <span class="mono">${escapeHtml(result.code)}</span> ${lateBadge}
      </div>
      <div style="margin-top:0.25rem;font-weight:600;">${escapeHtml(result.message || "")}</div>
      ${attLine}
    </div>
  `;
}

async function processQrToken(rawToken) {
  const token = (rawToken || "").trim();
  const eventId = getSelectedEventId();
  if (!eventId) {
    showToast("Vui lòng chọn sự kiện được phân công trước khi quét", "error");
    return;
  }
  if (!token) return;

  const gate = document.getElementById("st-gate").value.trim() || null;
  const clientScanId = generateUuidV4();
  const offlineForced = document.getElementById("chk-offline-mode").checked;

  if (offlineForced) {
    enqueueOfflineScan({
      event_id: eventId,
      qr_token: token,
      gate,
      scanned_at: nowVnIsoSeconds(),
      client_scan_id: clientScanId,
    });
    renderScanResult({
      valid: true,
      code: "Queued_Offline",
      message: "Đã lưu lượt quét vào bộ nhớ máy chờ đồng bộ lên Server.",
    });
    return;
  }

  try {
    const res = await api.post("/checkin/scan", {
      event_id: eventId,
      qr_token: token,
      gate,
      client_scan_id: clientScanId,
    });
    renderScanResult(res);
  } catch (err) {
    if (err.status === 0) {
      enqueueOfflineScan({
        event_id: eventId,
        qr_token: token,
        gate,
        scanned_at: nowVnIsoSeconds(),
        client_scan_id: clientScanId,
      });
      renderScanResult({
        valid: true,
        code: "Queued_Offline",
        message: "Mất kết nối mạng — Đã tự động lưu lượt quét vào hàng đợi Offline!",
      });
    } else {
      renderScanResult({
        valid: false,
        code: err.code || "ERROR",
        message: err.message,
      });
    }
  }
}

async function startCamera() {
  if (cameraRunning || typeof Html5Qrcode === "undefined") return;
  try {
    html5QrScanner = new Html5Qrcode("qr-reader");
    await html5QrScanner.start(
      { facingMode: "environment" },
      { fps: 10, qrbox: { width: 240, height: 240 } },
      (decodedText) => {
        const nowMs = Date.now();
        if (decodedText === lastScannedToken && nowMs - lastScannedAtMs < 2500) return;
        lastScannedToken = decodedText;
        lastScannedAtMs = nowMs;
        processQrToken(decodedText);
      },
      () => {}
    );
    cameraRunning = true;
    document.getElementById("btn-cam-start").disabled = true;
    document.getElementById("btn-cam-stop").disabled = false;
  } catch (err) {
    showToast("Không mở được camera (cần cấp quyền hoặc dùng HTTPS/localhost).", "error");
  }
}

async function stopCamera() {
  if (!cameraRunning || !html5QrScanner) return;
  try {
    await html5QrScanner.stop();
    await html5QrScanner.clear();
  } catch {}
  cameraRunning = false;
  document.getElementById("btn-cam-start").disabled = false;
  document.getElementById("btn-cam-stop").disabled = true;
}

async function syncOfflineNow() {
  const queue = getOfflineQueue();
  if (!queue.length) {
    showToast("Hàng đợi offline đang trống", "info");
    return;
  }
  try {
    const res = await api.post("/checkin/sync", { scans: queue });
    saveOfflineQueue([]);
    const okCnt = res.results.filter((x) => x.valid).length;
    const failCnt = res.results.length - okCnt;
    document.getElementById("sync-results-box").innerHTML = `
      <div class="alert alert-success">
        <strong>Đồng bộ hoàn tất (${res.results.length} lượt):</strong> Thành công <strong>${okCnt}</strong> · Từ chối/Trùng <strong>${failCnt}</strong>.
        <ul style="margin:0.4rem 0 0 1.2rem;">
          ${res.results
            .slice(0, 15)
            .map((r) => `<li class="mono">${escapeHtml(r.client_scan_id.slice(0, 8))}… → <strong>${escapeHtml(r.code)}</strong></li>`)
            .join("")}
        </ul>
      </div>
    `;
    showToast("Đồng bộ lượt quét offline thành công!", "success");
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function loadAttendeesForManual(page = 1) {
  const eventId = getSelectedEventId();
  if (!eventId) return;
  const wrap = document.getElementById("st-attendees-table");
  const pg = document.getElementById("st-attendees-pg");

  try {
    const data = await api.get(`/events/${eventId}/attendees`, {
      page,
      page_size: 15,
      q: document.getElementById("att-q").value.trim() || undefined,
      status: document.getElementById("att-st").value || undefined,
    });

    if (!data.items.length) {
      wrap.innerHTML = `<div class="empty-state"><p>Không tìm thấy người tham dự phù hợp.</p></div>`;
      pg.innerHTML = "";
      return;
    }

    wrap.innerHTML = `
      <table class="table">
        <thead>
          <tr>
            <th>Mã ĐK</th>
            <th>Họ và tên</th>
            <th>Email</th>
            <th>Trạng thái</th>
            <th>Giờ check-in</th>
            <th>Thao tác</th>
          </tr>
        </thead>
        <tbody>
          ${data.items
            .map(
              (a) => `
              <tr>
                <td class="mono">#${a.registration_id}</td>
                <td><strong>${escapeHtml(a.full_name)}</strong></td>
                <td>${escapeHtml(a.email)}</td>
                <td>${statusBadge(a.status)}</td>
                <td class="mono">${formatDateTime(a.checkin_time)}</td>
                <td>
                  ${
                    a.status === "Registered"
                      ? `<button type="button" class="btn btn-sm btn-primary" data-manual-reg="${a.registration_id}">Điểm danh thủ công</button>`
                      : "—"
                  }
                </td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    `;

    wrap.querySelectorAll("[data-manual-reg]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const regId = Number(btn.dataset.manualReg);
        const note = prompt("Nhập lý do điểm danh thủ công (bắt buộc, vd: Camera điện thoại hỏng):");
        if (!note || !note.trim()) return;
        try {
          const res = await api.post("/checkin/manual", {
            event_id: eventId,
            registration_id: regId,
            gate: document.getElementById("st-gate").value.trim() || null,
            note: note.trim(),
          });
          if (res.valid) showToast(`Check-in thủ công thành công: ${res.attendee?.full_name || ""}`, "success");
          else showToast(`${res.code}: ${res.message}`, "error");
          await loadAttendeesForManual(page);
        } catch (err) {
          showToast(err.message, "error");
        }
      })
    );

    renderPagination(pg, data, (np) => loadAttendeesForManual(np));
  } catch (err) {
    wrap.innerHTML = `<div class="alert alert-danger">${escapeHtml(err.message)}</div>`;
  }
}

async function loadStaffDashboard(page = 1) {
  const eventId = getSelectedEventId();
  if (!eventId) return;
  try {
    const [dash, logs] = await Promise.all([
      api.get(`/events/${eventId}/dashboard`),
      api.get(`/events/${eventId}/checkins`, { page, page_size: 15 }),
    ]);
    const s = dash.summary;
    document.getElementById("st-dash-cards").innerHTML = `
      <div class="stat-card"><div class="stat-label">Tổng đăng ký</div><div class="stat-value">${s.total_registered}</div></div>
      <div class="stat-card"><div class="stat-label">Đã vào cổng</div><div class="stat-value" style="color:var(--success);">${s.total_checked_in}</div></div>
      <div class="stat-card"><div class="stat-label">Chưa vào</div><div class="stat-value">${s.total_not_checked_in}</div></div>
      <div class="stat-card"><div class="stat-label">Tỷ lệ tham dự</div><div class="stat-value">${s.attendance_rate}%</div></div>
    `;

    const tbl = document.getElementById("st-checkins-table");
    tbl.innerHTML = logs.items.length
      ? `<table class="table">
          <thead><tr><th>Người tham dự</th><th>Phương thức</th><th>Cổng</th><th>Giờ vào</th><th>Trạng thái</th></tr></thead>
          <tbody>${logs.items
            .map(
              (l) => `
              <tr>
                <td><strong>${escapeHtml(l.full_name)}</strong><div class="form-hint">${escapeHtml(l.email)}</div></td>
                <td class="mono">${escapeHtml(l.method)}</td>
                <td>${escapeHtml(l.gate || "—")}</td>
                <td class="mono">${formatDateTime(l.checkin_time)}</td>
                <td>${l.is_late ? '<span class="badge badge-warning">Đi muộn</span>' : '<span class="badge badge-success">Đúng giờ</span>'}</td>
              </tr>`
            )
            .join("")}</tbody>
        </table>`
      : `<div class="empty-state"><p>Chưa có lượt điểm danh nào.</p></div>`;

    renderPagination(document.getElementById("st-checkins-pg"), logs, (np) => loadStaffDashboard(np));
  } catch (err) {
    showToast(err.message, "error");
  }
}

(async function boot() {
  const user = await initAppLayout({ requiredRoles: ["Staff"] });
  if (!user) return;

  renderOfflineQueue();

  try {
    const evPage = await api.get("/staff/events", { page: 1, page_size: 50 });
    const sel = document.getElementById("st-event-select");
    if (!evPage.items.length) {
      document.getElementById("staff-workspace").innerHTML = `
        <div class="card empty-state">
          <h3>Bạn chưa được phân công sự kiện nào</h3>
          <p>Vui lòng liên hệ Ban tổ chức (Organizer) để được gán vào sự kiện trực cổng.</p>
        </div>
      `;
      return;
    }
    sel.innerHTML = evPage.items
      .map(
        (ev) =>
          `<option value="${ev.event_id}">[#${ev.event_id}] ${escapeHtml(ev.event_name)} (${ev.status})</option>`
      )
      .join("");
  } catch (err) {
    showToast(err.message, "error");
    return;
  }

  document.querySelectorAll("[data-st-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-st-tab]").forEach((b) => b.classList.toggle("active", b === btn));
      const tab = btn.dataset.stTab;
      ["scan", "manual", "dashboard"].forEach((t) => {
        document.getElementById(`st-pane-${t}`).hidden = t !== tab;
      });
      if (tab !== "scan") stopCamera();
      if (tab === "manual") loadAttendeesForManual(1);
      else if (tab === "dashboard") loadStaffDashboard(1);
    });
  });

  document.getElementById("st-event-select").addEventListener("change", () => {
    document.getElementById("scan-result-banner").innerHTML = "";
    if (!document.getElementById("st-pane-manual").hidden) loadAttendeesForManual(1);
    if (!document.getElementById("st-pane-dashboard").hidden) loadStaffDashboard(1);
  });

  document.getElementById("btn-cam-start").addEventListener("click", startCamera);
  document.getElementById("btn-cam-stop").addEventListener("click", stopCamera);

  document.getElementById("qr-image-file").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file || typeof Html5Qrcode === "undefined") return;
    try {
      await stopCamera();
      const reader = new Html5Qrcode("qr-reader");
      const decoded = await reader.scanFile(file, true);
      await processQrToken(decoded);
    } catch {
      showToast("Không đọc được mã QR từ ảnh này", "error");
    }
  });

  document.getElementById("form-token-scan").addEventListener("submit", async (e) => {
    e.preventDefault();
    const inp = document.getElementById("qr-token-input");
    await processQrToken(inp.value);
    inp.select();
  });

  document.getElementById("btn-sync-now").addEventListener("click", syncOfflineNow);
  document.getElementById("btn-clear-offline").addEventListener("click", () => {
    if (!confirm("Xóa toàn bộ lượt quét đang lưu trong trình duyệt?")) return;
    saveOfflineQueue([]);
  });

  document.getElementById("btn-search-att").addEventListener("click", () => loadAttendeesForManual(1));
  document.getElementById("btn-st-refresh-dash").addEventListener("click", () => loadStaffDashboard(1));
})();
