/** 后端 REST API 请求封装与轻提示工具 */

export function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function toast(msg, type = "info") {
  const stack = document.getElementById("toastStack");
  if (!stack) return;
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 3400);
}

export function qs(params) {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") sp.set(k, String(v));
  });
  return sp.toString();
}

export async function apiGet(path, params = {}) {
  const query = qs(params);
  const url = query ? `${path}?${query}` : path;
  const resp = await fetch(url);
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: `HTTP ${resp.status}` }));
    throw new Error(err.detail || `请求失败 (${resp.status})`);
  }
  return resp.json();
}

export async function apiPost(path, body = {}) {
  const resp = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: `HTTP ${resp.status}` }));
    throw new Error(err.detail || `请求失败 (${resp.status})`);
  }
  return resp.json();
}

export async function apiUpload(path, formData) {
  const resp = await fetch(path, { method: "POST", body: formData });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: `HTTP ${resp.status}` }));
    throw new Error(err.detail || `上传失败 (${resp.status})`);
  }
  return resp.json();
}

export function levelBadgeClass(level) {
  if (level === "重点预警") return "badge badge-focus";
  if (level === "关注") return "badge badge-watch";
  if (level === "苗头") return "badge badge-early";
  return "badge badge-normal";
}

export function statusBadgeClass(status) {
  if (status === "已闭环" || status === "已确认外因") return "badge badge-closed";
  if (status === "已派单排查") return "badge badge-early";
  if (status === "核实为误报") return "badge badge-normal";
  return "badge badge-watch";
}

export async function copyText(text, okMsg = "已复制到剪贴板") {
  try {
    await navigator.clipboard.writeText(text);
    toast(okMsg, "ok");
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    toast(okMsg, "ok");
  }
}
