// Tầng gọi API chuẩn hóa cho API_QR_Event.md v2.2 (axios + Bearer JWT)
class ApiError extends Error {
  constructor(message, status, code, data) {
    super(message);
    this.status = status;
    this.code = code || "ERROR";
    this.data = data;
  }
}

const http = axios.create({
  baseURL: CONFIG.API_BASE_URL,
  timeout: 15000,
});

http.interceptors.request.use((cfg) => {
  const token = localStorage.getItem("qr_access_token");
  if (token) {
    cfg.headers.Authorization = `Bearer ${token}`;
  }
  return cfg;
});

function extractApiError(status, data) {
  if (data && typeof data === "object") {
    if (typeof data.message === "string") {
      return { code: data.code || "API_ERROR", message: data.message };
    }
    if (Array.isArray(data.detail)) {
      const msg = data.detail
        .map((e) => `${(e.loc || []).slice(-1)[0] || "field"}: ${e.msg}`)
        .join("; ");
      return { code: "VALIDATION_ERROR", message: msg };
    }
    if (typeof data.detail === "string") {
      return { code: "HTTP_ERROR", message: data.detail };
    }
  }
  return { code: "HTTP_ERROR", message: `Lỗi máy chủ (${status})` };
}

http.interceptors.response.use(
  (res) => res,
  async (err) => {
    if (!err.response) {
      return Promise.reject(
        new ApiError(
          `Không kết nối được Backend (${CONFIG.API_BASE_URL}). Hãy kiểm tra Uvicorn đã bật chưa.`,
          0,
          "NETWORK_ERROR",
          null
        )
      );
    }

    let { status, data } = err.response;
    // Khi tải blob (png/xlsx/pdf) bị lỗi JSON, cần đọc lại text từ Blob
    if (data instanceof Blob && data.type && data.type.includes("application/json")) {
      try {
        data = JSON.parse(await data.text());
      } catch {}
    }

    const parsed = extractApiError(status, data);
    const reqUrl = err.config?.url || "";

    if (status === 401 && !reqUrl.includes("/auth/login")) {
      clearAuthSession();
      window.dispatchEvent(new CustomEvent("auth:expired", { detail: parsed }));
    } else if (status === 403 && parsed.code === "PASSWORD_CHANGE_REQUIRED") {
      window.dispatchEvent(new CustomEvent("auth:must-change-password"));
    }

    return Promise.reject(new ApiError(parsed.message, status, parsed.code, data));
  }
);

function saveAuthSession({ access_token, role, must_change_password }) {
  localStorage.setItem("qr_access_token", access_token);
  localStorage.setItem("qr_user_role", role || "");
  localStorage.setItem("qr_must_change_pw", must_change_password ? "1" : "0");
}

function clearAuthSession() {
  localStorage.removeItem("qr_access_token");
  localStorage.removeItem("qr_user_role");
  localStorage.removeItem("qr_must_change_pw");
  localStorage.removeItem("qr_cached_user");
}

function getAuthToken() {
  return localStorage.getItem("qr_access_token");
}

const api = {
  get: (path, params) => http.get(path, { params }).then((r) => r.data),
  post: (path, body) => http.post(path, body).then((r) => r.data),
  put: (path, body) => http.put(path, body).then((r) => r.data),
  patch: (path, body) => http.patch(path, body).then((r) => r.data),
  delete: (path, body) => http.delete(path, body ? { data: body } : undefined).then((r) => r.data),
  upload: (path, formData) =>
    http
      .post(path, formData, { headers: { "Content-Type": "multipart/form-data" } })
      .then((r) => r.data),
  blob: (path, params) =>
    http.get(path, { params, responseType: "blob" }).then((r) => r.data),
};
