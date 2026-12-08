export class ApiError extends Error {
  status: number;
  code?: string;
  data?: any;
  constructor(status: number, message: string, data?: any) {
    super(message);
    this.status = status;
    this.data = data;
    this.code = data?.code;
  }
}

/** Pages anyone can open without signing in (a 401 there must not bounce to /login). */
export const PUBLIC_PATHS = ["/login", "/signup", "/verify-email", "/forgot-password", "/reset-password", "/invite"];

async function request<T>(method: string, path: string, body?: unknown, isForm = false): Promise<T> {
  const headers: Record<string, string> = { "X-Factory-Client": "web" };
  if (body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  const res = await fetch(`/api${path}`, {
    method,
    headers,
    credentials: "same-origin",
    body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
  });
  if (res.status === 401 && typeof window !== "undefined" && !PUBLIC_PATHS.some((p) => window.location.pathname.startsWith(p))) {
    window.location.href = "/login";
  }
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    let data: any;
    try {
      const j = await res.json();
      data = j;
      msg = typeof j.detail === "string" ? j.detail : Array.isArray(j.detail)
        ? j.detail.map((d: { loc?: string[]; msg: string }) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("; ")
        : msg;
    } catch { /* not json */ }
    throw new ApiError(res.status, msg, data);
  }
  const ct = res.headers.get("content-type") || "";
  return (ct.includes("application/json") ? res.json() : (res.blob() as unknown)) as T;
}

export const api = {
  get: <T = any>(p: string) => request<T>("GET", p),
  post: <T = any>(p: string, b: unknown = {}) => request<T>("POST", p, b),
  put: <T = any>(p: string, b: unknown) => request<T>("PUT", p, b),
  patch: <T = any>(p: string, b: unknown) => request<T>("PATCH", p, b),
  del: <T = any>(p: string) => request<T>("DELETE", p),
  upload: <T = any>(p: string, f: FormData) => request<T>("POST", p, f, true),
};

export const fileUrl = (rel?: string | null) => (rel ? `/api/files/${rel}` : "");

export function fmtDate(iso?: string | null, tz = "Asia/Riyadh") {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { timeZone: tz, dateStyle: "medium", timeStyle: "short" });
}

export function fmtNum(n?: number | null) {
  if (n === null || n === undefined) return "—";
  return Intl.NumberFormat(undefined, { notation: n >= 10000 ? "compact" : "standard" }).format(n);
}

export function fmtBytes(b?: number | null) {
  if (!b) return "0 B";
  const u = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(u.length - 1, Math.floor(Math.log(b) / Math.log(1024)));
  return `${(b / 1024 ** i).toFixed(i ? 1 : 0)} ${u[i]}`;
}
