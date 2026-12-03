/** 呼叫後端 API。錯誤統一丟出 ApiError（message 是給使用者看的中文訊息）。 */
export class ApiError extends Error {
  constructor(message, status, code) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function api(path, { method = "GET", json, form, signal } = {}) {
  const opts = { method, headers: {}, signal, credentials: "same-origin" };
  if (json !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(json);
    // 離開頁面時（例如看完影片按上一頁）最後一次進度回報不會被瀏覽器中斷；keepalive 上限 64 KB，小資料才用
    if (opts.body.length < 60000) opts.keepalive = true;
  } else if (form) {
    opts.body = form;
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new ApiError("無法連線到伺服器，請檢查網路後再試一次", 0, "NETWORK");
  }
  if (res.status === 401) {
    location.href = `/login?next=${encodeURIComponent(location.pathname)}`;
    throw new ApiError("請先登入", 401, "NOT_LOGGED_IN");
  }
  if (res.status === 204) return null;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const d = data?.detail;
    let msg = typeof d === "object" && d?.message ? d.message : "發生錯誤，請稍後再試";
    if (Array.isArray(d)) {
      // 欄位驗證錯誤：後端自訂的中文訊息（value_error）直接顯示，其他用通用訊息
      const custom = d.find((e) => e.type === "value_error");
      msg = custom ? custom.msg.replace(/^Value error, /, "") : "輸入的資料格式不正確";
    }
    throw new ApiError(msg, res.status, d?.code);
  }
  return data;
}

export const get = (path, opts) => api(path, opts);
export const post = (path, json) => api(path, { method: "POST", json });
export const put = (path, json) => api(path, { method: "PUT", json });
export const del = (path) => api(path, { method: "DELETE" });
export const patch = (path, json) => api(path, { method: "PATCH", json });
export const postForm = (path, form) => api(path, { method: "POST", form });

/** 上傳檔案並回報進度（fetch 沒有上傳進度，所以用 XHR）。 */
export function upload(path, form, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", path);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
    xhr.onerror = () => reject(new ApiError("上傳失敗，請檢查網路後再試一次", 0, "NETWORK"));
    xhr.onload = () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch { /* 非 JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new ApiError(data?.detail?.message || "上傳失敗", xhr.status, data?.detail?.code));
    };
    xhr.send(form);
  });
}
