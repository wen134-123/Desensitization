"use client";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  "https://bidredact-feedback.correhcj8.workers.dev";
const TOKEN_KEY = "bidredact_session_token";

export type Order = {
  order_no: string;
  email: string;
  plan: string;
  amount_cents: number;
  currency: string;
  status: "pending" | "paid" | "cancelled";
};

export type CurrentUser = {
  email: string;
  last_login_at?: string;
};

export type Invoice = {
  invoice_no: string;
  order_no: string;
  email: string;
  amount_cents: number;
  currency: string;
  title_type: "personal" | "company";
  title: string;
  taxpayer_id?: string;
  receive_email: string;
  status: "pending" | "issued" | "rejected";
  invoice_number?: string;
  invoice_url?: string;
  created_at: string;
  issued_at?: string;
};

export type Trial = {
  status: "pending" | "issued" | "activated" | "rejected";
  plan: string;
  duration_days: number;
  code?: string;
  expires_at?: string;
  created_at: string;
  issued_at?: string;
  days_left: number;
  message: string;
};

function authHeaders(): Record<string, string> {
  if (typeof window === "undefined") return {};
  const token = localStorage.getItem(TOKEN_KEY);
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export function setSessionToken(token: string) {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearSessionToken() {
  localStorage.removeItem(TOKEN_KEY);
}

export function hasSessionToken() {
  return typeof window !== "undefined" && Boolean(localStorage.getItem(TOKEN_KEY));
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
      ...init.headers,
    },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error((data as { error?: string }).error || "请求失败");
  }
  return data as T;
}

export function requestCode(email: string) {
  return request<{ mode: "signup" | "login" }>("/api/v1/auth/request-code", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export function verifyCode(email: string, code: string) {
  return request<{
    token: string;
    is_new_user: boolean;
    linked_orders: number;
    trial?: Trial;
  }>("/api/v1/auth/verify", {
    method: "POST",
    body: JSON.stringify({ email, code }),
  });
}

export function fetchCurrentUser() {
  return request<{ user: CurrentUser }>("/api/v1/auth/me");
}

export function logout() {
  return request("/api/v1/auth/logout", { method: "POST" });
}

export function fetchMyOrders() {
  return request<{ orders: Order[] }>("/api/v1/orders/mine");
}

export function fetchMyInvoices() {
  return request<{ invoices: Invoice[] }>("/api/v1/invoices/mine");
}

export function requestInvoice(input: {
  order_no: string;
  email?: string;
  title_type: "personal" | "company";
  title: string;
  taxpayer_id?: string;
  receive_email: string;
  phone?: string;
  remark?: string;
  agree: boolean;
}) {
  return request<{ invoice: Invoice }>("/api/v1/invoices", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function fetchMyTrial() {
  return request<{ trial: Trial | null }>("/api/v1/trials/me");
}

export function requestTrial() {
  return request<{ trial: Trial; created: boolean }>("/api/v1/trials/request", {
    method: "POST",
  });
}

export function createOrder(input: {
  plan: "single" | "dual";
  email: string;
  note?: string;
  agree: boolean;
}) {
  return request<{ order: Order; email_sent: boolean; warning?: string }>(
    "/api/v1/orders",
    { method: "POST", body: JSON.stringify(input) },
  );
}

export function lookupOrder(email: string, orderNo: string) {
  return request<{ order: Order }>("/api/v1/orders/lookup", {
    method: "POST",
    body: JSON.stringify({ email, order_no: orderNo }),
  });
}
