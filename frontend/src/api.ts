// Small wrapper around fetch: sends the CSRF token, turns errors into readable messages.

let csrf = "";
export function setCsrf(token: string) {
  csrf = token;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function handle<T>(r: Response): Promise<T> {
  if (r.ok) return (await r.json()) as T;
  let msg = `Something went wrong (${r.status}). Try again.`;
  try {
    const body = await r.json();
    if (body?.detail && typeof body.detail === "string") msg = body.detail;
  } catch {
    /* not JSON */
  }
  if (r.status === 401) window.dispatchEvent(new Event("signed-out"));
  throw new ApiError(r.status, msg);
}

export function get<T = any>(url: string, params?: Record<string, string | number | undefined>): Promise<T> {
  const q = params
    ? "?" + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v)]))
    : "";
  return fetch(url + q, { credentials: "same-origin" }).then((r) => handle<T>(r));
}

function send<T>(method: string, url: string, body?: unknown): Promise<T> {
  const isForm = body instanceof FormData;
  return fetch(url, {
    method,
    credentials: "same-origin",
    headers: { "X-CSRF-Token": csrf, ...(isForm || body === undefined ? {} : { "Content-Type": "application/json" }) },
    body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
  }).then((r) => handle<T>(r));
}

export const post = <T = any>(url: string, body?: unknown) => send<T>("POST", url, body ?? {});
export const del = <T = any>(url: string) => send<T>("DELETE", url);

export function upload<T = any>(url: string, file: File, extra: Record<string, string> = {}) {
  const fd = new FormData();
  fd.append("file", file);
  for (const [k, v] of Object.entries(extra)) fd.append(k, v);
  return send<T>("POST", url, fd);
}

// ------------------------------------------------------------------ types
export type Job = {
  id: number;
  campaign: string;
  status: "running" | "done" | "stopped" | "failed";
  total: number;
  sent: number;
  failed: number;
  left: number;
  message: string;
  events: string[];
  created_at: string;
  finished_at: string | null;
};

export type Me = {
  email: string;
  name: string;
  picture: string;
  role: "admin" | "user";
  status: "active" | "pending" | "rejected" | "disabled";
  request_note: string;
  gmail?: { connected: boolean; bounces: boolean; bounce_allowed: boolean; fake: boolean; connected_at: string | null };
  daily_cap?: number;
  delay_seconds?: number;
  max_daily_cap?: number;
  sent_today?: number;
  has_signature?: boolean;
  list?: { rows: number; unique_emails: number; ports: number };
  ports?: { name: string; count: number }[];
  can_undo?: boolean;
  customers?: { rows: number; unique_emails: number; groups: number };
  groups?: { name: string; count: number }[];
  customers_can_undo?: boolean;
  can_read_replies?: boolean;
  templates?: string[];
  running_job?: Job | null;
  org?: {
    name: string; plan: "internal" | "free" | "pro"; plan_name: string; can_manage: boolean; has_address: boolean;
    postal_address: string; footer: { name: string; address: string };
  };
};

export type PlanCard = { plan: string; name: string; price: string; per: string; points: string[] };

export type SessionInfo = {
  user: Me | null;
  csrf: string;
  domains: string[];
  allow_requests: boolean;
  dev_login: boolean;
  password_login: boolean;
  public: boolean;
  billing: boolean;
  product_name: string;
  support_email: string;
  plans: PlanCard[];
};

export type Field = { name: string; label: string; optional: boolean };

export function fmtDate(iso: string | null | undefined, withTime = true) {
  if (!iso) return "";
  const d = new Date(iso);
  return withTime
    ? d.toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export function fmtSize(n: number) {
  return n < 1024 ? `${n} B` : n < 1024 * 1024 ? `${Math.round(n / 1024)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;
}
