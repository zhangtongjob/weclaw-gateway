import type {
  CdkItem,
  DynamicRouteItem,
  LedgerItem,
  MessageLogDetail,
  MessageLogListResponse,
  OverviewData,
  RouteConfigJson,
  RouteType,
  TenantLedgerSummary,
  TenantRow,
} from "../types/admin";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

let onUnauthorizedHandler: (() => void) | null = null;

export function setOnUnauthorized(handler: () => void): void {
  onUnauthorizedHandler = handler;
}

async function request<T>(
  url: string,
  options: RequestInit = {},
  { handle401 = true }: { handle401?: boolean } = {}
): Promise<T> {
  const resp = await fetch(url, {
    credentials: "same-origin",
    ...options,
  });
  if (resp.status === 401) {
    if (handle401 && onUnauthorizedHandler) {
      onUnauthorizedHandler();
    }
    const errBody = await resp.json().catch(() => ({}));
    throw new ApiError(errBody.detail || "登录状态已过期，请重新登录", 401);
  }
  const text = await resp.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!resp.ok) {
    const detail =
      data && typeof data === "object" && "detail" in data
        ? String((data as { detail: unknown }).detail)
        : resp.statusText || "请求失败";
    throw new ApiError(detail, resp.status);
  }
  return data as T;
}

export function adminLogin(token: string, remember: boolean): Promise<{ ok: boolean; remember: boolean }> {
  return request(
    "/api/admin/auth/login",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, remember }),
    },
    { handle401: false }
  );
}

export function adminMe(): Promise<{ authenticated: boolean }> {
  return request("/api/admin/auth/me", {}, { handle401: false });
}

export function adminLogout(): Promise<{ ok: boolean }> {
  return request("/api/admin/auth/logout", { method: "POST" }, { handle401: false });
}

export function fetchOverview(): Promise<OverviewData> {
  return request("/api/admin/overview");
}

export function fetchTenants(): Promise<TenantRow[]> {
  return request("/api/admin/tenants");
}

export function updateTenant(
  userId: number,
  body: { status?: "active" | "banned"; rate_limit_rpm?: number }
): Promise<{ ok: boolean; user_id: number }> {
  return request(`/api/admin/tenants/${userId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function adjustTenantBalance(
  userId: number,
  delta: number,
  note: string
): Promise<{ ok: boolean; user_id: number; new_balance: number }> {
  return request(`/api/admin/tenants/${userId}/balance`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ delta, note }),
  });
}

export function fetchTenantLedger(userId: number): Promise<TenantLedgerSummary> {
  return request(`/api/admin/tenants/${userId}/ledger`);
}

export function wakeTenant(userId: number): Promise<{ ok: boolean }> {
  return request(`/api/admin/tenants/${userId}/wake`, { method: "POST" });
}

export function stopTenant(userId: number): Promise<{ ok: boolean }> {
  return request(`/api/admin/tenants/${userId}/stop`, { method: "POST" });
}

export function fetchCdks(params?: { status?: string; batch_id?: string }): Promise<CdkItem[]> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  if (params?.batch_id) qs.set("batch_id", params.batch_id);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/admin/cdk${suffix}`);
}

export function generateCdks(body: {
  count: number;
  reward_type: "credits" | "days";
  reward_value: number;
  batch_id: string;
  expires_days: number | null;
}): Promise<{ ok: boolean; count: number; codes: string[] }> {
  return request("/api/admin/cdk/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function revokeCdk(code: string): Promise<{ ok: boolean }> {
  return request(`/api/admin/cdk/${encodeURIComponent(code)}/revoke`, { method: "POST" });
}

export async function exportCdksCsv(): Promise<void> {
  const resp = await fetch("/api/admin/cdk/export", { credentials: "same-origin" });
  if (resp.status === 401) {
    if (onUnauthorizedHandler) onUnauthorizedHandler();
    throw new ApiError("登录状态已过期", 401);
  }
  if (!resp.ok) {
    throw new ApiError("导出 CSV 失败", resp.status);
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "cdks.csv";
  a.click();
  URL.revokeObjectURL(url);
}

export function fetchRoutes(): Promise<DynamicRouteItem[]> {
  return request("/api/admin/routes");
}

export function upsertRoute(body: {
  command: string;
  route_type: RouteType;
  config_json: RouteConfigJson;
  enabled: boolean;
}): Promise<{ ok: boolean; command: string }> {
  return request("/api/admin/routes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function deleteRoute(command: string): Promise<{ ok: boolean }> {
  return request(`/api/admin/routes/${encodeURIComponent(command)}`, { method: "DELETE" });
}

export function fetchGlobalLedger(params?: {
  change_type?: string;
  user_id?: string;
  limit?: number;
}): Promise<LedgerItem[]> {
  const qs = new URLSearchParams();
  qs.set("limit", String(params?.limit ?? 100));
  if (params?.change_type) qs.set("change_type", params.change_type);
  if (params?.user_id) qs.set("user_id", params.user_id);
  return request(`/api/admin/ledger?${qs.toString()}`);
}

export function fetchMessages(params?: {
  user_id?: string;
  status?: string;
  q?: string;
  limit?: number;
  offset?: number;
}): Promise<MessageLogListResponse> {
  const qs = new URLSearchParams();
  qs.set("limit", String(params?.limit ?? 30));
  qs.set("offset", String(params?.offset ?? 0));
  if (params?.user_id) qs.set("user_id", params.user_id);
  if (params?.status) qs.set("status", params.status);
  if (params?.q) qs.set("q", params.q);
  return request(`/api/admin/messages?${qs.toString()}`);
}

export function fetchMessageDetail(logId: number): Promise<MessageLogDetail> {
  return request(`/api/admin/messages/${logId}`);
}
