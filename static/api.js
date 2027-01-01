"use strict";

const HoloSession = {
  user: null,
  csrf: null,
  bearer: null,
  config: null,
};

class HoloError extends Error {
  constructor(message, status, code, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function holoEscape(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;"}[character]));
}

function holoMoney(value) {
  return value && typeof value === "object" ? value.formatted : new Intl.NumberFormat("en-IE", {style: "currency", currency: "EUR"}).format((value || 0) / 100);
}

function holoSetSession(data, telegram = false) {
  HoloSession.user = data.user;
  HoloSession.csrf = data.csrf_token;
  HoloSession.bearer = telegram ? data.session_token : null;
  window.dispatchEvent(new CustomEvent("holo-session", {detail: HoloSession.user}));
}

function holoClearSession() {
  HoloSession.user = null;
  HoloSession.csrf = null;
  HoloSession.bearer = null;
  window.dispatchEvent(new CustomEvent("holo-session", {detail: null}));
}

async function holoApi(path, options = {}) {
  const method = options.method || "GET";
  const headers = {Accept: "application/json", ...(options.headers || {})};
  if (HoloSession.csrf && !["GET", "HEAD", "OPTIONS"].includes(method)) headers["X-CSRF-Token"] = HoloSession.csrf;
  if (HoloSession.bearer) headers.Authorization = `Bearer ${HoloSession.bearer}`;
  let body = options.body;
  if (body !== undefined && typeof body !== "string" && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  if (typeof body === "string" && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {...options, method, headers, body, credentials: "same-origin"});
  const type = response.headers.get("content-type") || "";
  const data = type.includes("json") ? await response.json() : await response.text();
  if (!response.ok) {
    const error = data && data.error ? data.error : {};
    throw new HoloError(error.message || `Request failed (${response.status})`, response.status, error.code || "http_error", error.fields || data);
  }
  return data;
}

function holoForm(form) {
  return Object.fromEntries(new FormData(form).entries());
}

function holoNotify(message, error = false) {
  const notice = document.querySelector("#notice");
  if (!notice) return;
  notice.textContent = message;
  notice.classList.toggle("error", error);
  notice.hidden = false;
  clearTimeout(holoNotify.timer);
  holoNotify.timer = setTimeout(() => { notice.hidden = true; }, error ? 8000 : 4500);
}

function holoErrorText(error) {
  return error instanceof HoloError ? error.message : "The request could not be completed. Check your connection and retry.";
}

function holoLoading(target, label = "Loading…") {
  target.innerHTML = `<div class="loading" role="status"><span class="spinner" aria-hidden="true"></span>${holoEscape(label)}</div>`;
}

function holoEmpty(title, message, action = "") {
  return `<section class="empty-state"><div class="empty-icon" aria-hidden="true">◇</div><h2>${holoEscape(title)}</h2><p>${holoEscape(message)}</p>${action}</section>`;
}
