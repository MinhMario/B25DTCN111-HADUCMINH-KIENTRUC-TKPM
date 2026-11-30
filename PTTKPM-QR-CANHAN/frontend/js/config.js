// Cấu hình kết nối tới Backend FastAPI (bản 2.2)
const IS_LOCAL = ["localhost", "127.0.0.1", ""].includes(window.location.hostname);
const BACKEND_ORIGIN = IS_LOCAL ? "http://127.0.0.1:8000" : window.location.origin;

const CONFIG = {
  BACKEND_ORIGIN,
  API_BASE_URL: `${BACKEND_ORIGIN}/api/v1`,
  APP_NAME: "QR Event Attendance",
};

function resolveMediaUrl(url) {
  if (!url) return "";
  if (/^https?:\/\//i.test(url)) return url;
  return `${CONFIG.BACKEND_ORIGIN}${url.startsWith("/") ? "" : "/"}${url}`;
}
