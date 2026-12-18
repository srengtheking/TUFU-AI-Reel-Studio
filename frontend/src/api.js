// Small API client. All requests go to the same origin (FastAPI serves the UI).

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

function detailMessage(detail) {
  if (!detail) return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((d) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`)
      .join("; ");
  return JSON.stringify(detail);
}

// Set by the language provider, so errors made here are shown in the chosen language too.
let label = (key, text) => text;
export const setErrorLabels = (f) => {
  label = f;
};

export async function api(path, { method = "GET", json, form, signal } = {}) {
  const opts = { method, signal, headers: {} };
  if (json !== undefined) {
    opts.body = JSON.stringify(json);
    opts.headers["Content-Type"] = "application/json";
  }
  if (form) opts.body = form;
  let res;
  try {
    res = await fetch(path, opts);
    if (res.status === 401) window.dispatchEvent(new Event("tufu:unauthorized"));
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new ApiError(
      label("err_offline", "Cannot reach the studio server. Is it running?"),
      0,
    );
  }
  const type = res.headers.get("content-type") || "";
  const data = type.includes("application/json") ? await res.json() : res;
  if (res.status === 403 && /^(LICENSE_|TRIAL_|ACCOUNT_)/.test(data?.code || ""))
    window.dispatchEvent(new Event("tufu:subscription"));
  if (!res.ok)
    throw new ApiError(
      detailMessage(data && data.detail) || `${res.status} ${res.statusText}`,
      res.status,
    );
  return data;
}

/** Upload one file to the media library with progress (XMLHttpRequest gives upload progress). */
export function uploadAsset(
  file,
  {
    kind = "",
    license = "user-owned",
    source = "user-upload",
    onProgress,
  } = {},
) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const form = new FormData();
    form.append("file", file);
    form.append("kind", kind);
    form.append("license", license);
    form.append("source", source);
    xhr.open("POST", "/api/assets");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      let data = null;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        /* not json */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else
        reject(
          new ApiError(
            detailMessage(data && data.detail) ||
              `Upload failed (${xhr.status})`,
            xhr.status,
          ),
        );
    };
    xhr.onerror = () => reject(new ApiError(label("err_upload", "Upload failed: network error"), 0));
    xhr.send(form);
  });
}

export const isActive = (job) =>
  job && (job.status === "queued" || job.status === "running");

export function fmtTime(sec) {
  if (sec == null || Number.isNaN(sec)) return "–";
  const s = Math.max(0, sec);
  const m = Math.floor(s / 60);
  const r = (s - m * 60).toFixed(1).padStart(4, "0");
  return `${m}:${r}`;
}

export function fmtBytes(n) {
  if (!n) return "0 B";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < u.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v.toFixed(v < 10 && i ? 1 : 0)} ${u[i]}`;
}

export function fmtDate(ts) {
  if (!ts) return "";
  return new Date(ts * 1000).toLocaleString();
}

// Keep the original owner's existing drafts and separate other users' browser state.
let storageUser = 1;
export const setStorageUser = id => { storageUser = id; };
const storageKey = key => storageUser === 1 || key === "tufu.uiLang" ? key : "user." + storageUser + "." + key;
export function loadLocal(key, fallback) {
  try {
    const v = localStorage.getItem(storageKey(key));
    return v ? JSON.parse(v) : fallback;
  } catch {
    return fallback;
  }
}
/** Save in this browser; false when its storage is full or blocked. */
export function storeLocal(key, value) {
  try {
    localStorage.setItem(storageKey(key), JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}
/** The same without an answer, so it can be the whole body of an effect. */
export function saveLocal(key, value) {
  storeLocal(key, value);
}

/** Give a sound or picture element a new blob and release the one it had. */
export function setBlob(element, blob) {
  if (element.src.startsWith("blob:")) URL.revokeObjectURL(element.src);
  element.src = URL.createObjectURL(blob);
}

/** Poll a background job until it ends. Resolves with the finished job, rejects if it failed. */
export async function waitJob(
  id,
  { onProgress, interval = 1200, signal } = {},
) {
  for (;;) {
    if (signal?.aborted) throw new DOMException("aborted", "AbortError");
    const j = await api(`/api/jobs/${id}`, { signal });
    if (onProgress) onProgress(j);
    if (j.status === "done") return j;
    if (j.status === "failed" || j.status === "cancelled")
      throw new ApiError(j.message || j.status, 0);
    await new Promise((r) => setTimeout(r, interval));
  }
}

/** Where a library asset came from, for honest labelling (stock / AI / upload / built-in). */
export function assetOrigin(asset) {
  const o = (asset && asset.origin) || "";
  if (!o) return "upload";
  if (
    o.startsWith("comfyui:") ||
    o.startsWith("imagegen:") ||
    o.startsWith("aivideo:")
  )
    return "ai";
  if (o.startsWith("builtin:")) return "builtin";
  return "stock";
}
