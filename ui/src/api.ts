// Thin client for the platform API. Errors keep the API's {error, message, detail} body.

export type ApiErr = { status: number; error: string; message: string; detail?: string; current_status?: string };

const BASE = "/api";

export async function api<T = any>(path: string, opts: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, {
      ...opts,
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    });
  } catch (e) {
    throw { status: 0, error: "API_UNREACHABLE", message: "The platform API is not reachable", detail: "Start it with: uvicorn app.api:app --port 8000" } as ApiErr;
  }
  const text = await res.text();
  let body: any = null;
  try { body = text ? JSON.parse(text) : null; } catch { body = { message: text }; }
  if (!res.ok) {
    throw { status: res.status, error: body?.error || `HTTP_${res.status}`, message: body?.message || res.statusText,
            detail: body?.detail || (Array.isArray(body?.detail) ? JSON.stringify(body.detail) : ""), current_status: body?.current_status } as ApiErr;
  }
  return body as T;
}

export const post = <T = any>(path: string, body: any) => api<T>(path, { method: "POST", body: JSON.stringify(body) });
export const put = <T = any>(path: string, body: any) => api<T>(path, { method: "PUT", body: JSON.stringify(body) });

export function observeUrl(id: string, q: { reading?: string; objective?: number; fill?: string; disabled?: string[] } = {}) {
  const p = new URLSearchParams();
  if (q.reading) p.set("reading", q.reading);
  if (q.objective) p.set("objective", String(q.objective));
  if (q.fill) p.set("fill", q.fill);
  if (q.disabled) p.set("disabled", q.disabled.join(","));
  const s = p.toString();
  return `/scenarios/${id}/observe${s ? "?" + s : ""}`;
}

// ---- formatting --------------------------------------------------------------

export const pct = (x: number | null | undefined, d = 2) =>
  x === null || x === undefined || Number.isNaN(x) ? "–" : `${(x * 100).toFixed(d)}%`;

export const burnX = (x: number | null | undefined) =>
  x === null || x === undefined ? "–" : x >= 100 ? `${x.toFixed(0)}×` : x >= 10 ? `${x.toFixed(1)}×` : `${x.toFixed(2)}×`;

export const num = (x: number | null | undefined) => (x === null || x === undefined ? "–" : Math.round(x).toLocaleString("en-US"));

export function bst(iso?: string) {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-GB", { timeZone: "Asia/Dhaka", hour12: false, year: "numeric", month: "short",
    day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" }) + " BST";
}

export const objectiveLabel = (o: number) => `${(o * 100).toFixed(o >= 0.999 ? 2 : 1)}%`;
