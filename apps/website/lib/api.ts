"use client";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
const TOKEN_KEY = "bidredact_session_token";

export type ActivationCodeInfo = {
  code: string;
  slot: number;
  device_limit: number;
  activated_devices: number;
  amount_cents: number;
  refunded?: boolean;
  refund_no?: string | null;
};

export type Order = {
  order_no: string;
  email: string;
  plan: string;
  amount_cents: number;
  currency: string;
  status: "pending" | "paid" | "cancelled" | "refunded";
  payment_provider?: string;
  created_at?: string;
  paid_at?: string | null;
  activation_code?: string | null;
  activation_codes?: ActivationCodeInfo[];
  activated_devices?: number;
  invoiceable_cents?: number;
  invoiced_cents?: number;
  invoice_remaining_cents?: number;
  has_pending_invoice?: boolean;
  last_activated_at?: string | null;
  refund_status?: "pending" | "approved" | "rejected" | null;
  refund_no?: string | null;
  refund_reason?: string | null;
  refund_note?: string | null;
  refund_created_at?: string | null;
  refunds?: Refund[];
  invoices?: Invoice[];
};

export type Refund = {
  refund_no: string;
  order_no: string;
  activation_code?: string | null;
  slot?: number | null;
  email: string;
  amount_cents: number;
  reason?: string;
  status: "pending" | "approved" | "rejected";
  handled_note?: string;
  created_at: string;
  handled_at?: string;
};

export type NotificationSummary = {
  invoice_count: number;
  feedback_count: number;
  total: number;
  invoice_nos: string[];
  invoice_order_nos: string[];
  feedback_nos: string[];
};

export type LicenseSummary = {
  activated: boolean;
  plan_label: string;
  expires_at?: string | null;
  days_left?: number | null;
  permanent: boolean;
  expired: boolean;
};

export type CurrentUser = {
  email: string;
  created_at?: string;
  last_login_at?: string;
  license?: LicenseSummary | null;
};

export type Invoice = {
  invoice_no: string;
  order_no: string;
  activation_code?: string | null;
  slot?: number | null;
  email: string;
  amount_cents: number;
  currency: string;
  title_type: "personal" | "company";
  invoice_type: "normal" | "special";
  title: string;
  taxpayer_id?: string;
  receive_email: string;
  phone?: string;
  remark?: string;
  status: "pending" | "issued" | "rejected" | "cancelled";
  invoice_number?: string;
  invoice_url?: string;
  reject_reason?: string | null;
  reject_count?: number;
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

export type UserFeedback = {
  feedback_no: string;
  email: string;
  category: "suggestion" | "bug" | "other";
  category_label: string;
  content: string;
  contact?: string;
  app_version?: string;
  status: "new" | "handled";
  admin_note?: string;
  created_at: string;
  handled_at?: string | null;
};

export type DeviceTransfer = {
  transfer_no: string;
  order_no: string;
  activation_code: string;
  email: string;
  reason?: string | null;
  status: "pending" | "approved" | "rejected";
  admin_note?: string | null;
  handled_at?: string | null;
  created_at: string;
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
    throw new Error((data as { error?: string; detail?: string }).error || (data as { detail?: string }).detail || "请求失败");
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
  activation_code?: string;
  email?: string;
  title_type: "personal" | "company";
  invoice_type: "normal" | "special";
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

export function cancelInvoice(invoice_no: string, email?: string) {
  return request<{ invoice: Invoice }>(`/api/v1/invoices/${encodeURIComponent(invoice_no)}/cancel`, {
    method: "POST",
    body: JSON.stringify({ email: email || "" }),
  });
}

export function fetchNotifications() {
  return request<NotificationSummary>("/api/v1/notifications");
}

export function markNotificationsRead(kind: "invoice" | "feedback") {
  return request<{ ok: boolean }>(`/api/v1/notifications/${kind}/read`, { method: "POST" });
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
  plan: string;
  email: string;
  note?: string;
  agree: boolean;
  force_new?: boolean;
}) {
  return request<{ order: Order; email_sent: boolean; warning?: string; reused?: boolean }>(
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

export function createPayment(orderNo: string, email: string) {
  return request<{ pay_url: string; paid: boolean }>(`/api/v1/orders/${orderNo}/pay`, {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export function createQrPayment(orderNo: string, email: string) {
  return request<{ qr_code: string; paid: boolean; expires_in?: number }>(`/api/v1/orders/${orderNo}/qr`, {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export function checkRepurchase(email: string) {
  return request<{ has_paid: boolean; plans: { plan: string; label: string; count: number }[] }>(
    "/api/v1/orders/repurchase-check",
    { method: "POST", body: JSON.stringify({ email }) },
  );
}

export function submitUserFeedback(input: {
  category: "suggestion" | "bug" | "other";
  content: string;
  contact?: string;
}) {
  return request<{ feedback: UserFeedback }>("/api/v1/user-feedback", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export function fetchMyUserFeedback() {
  return request<{ feedbacks: UserFeedback[] }>("/api/v1/user-feedback/mine");
}

export function requestRefund(input: { order_no: string; activation_code?: string; email: string; reason?: string }) {
  return request<{ refund: Refund; created: boolean; auto_refunded: boolean; message: string }>(
    "/api/v1/orders/refund-request",
    { method: "POST", body: JSON.stringify(input) },
  );
}

export function requestDeviceTransfer(input: {
  order_no: string;
  activation_code: string;
  email: string;
  reason?: string;
}) {
  return request<{ ok: boolean; already_pending?: boolean; transfer: DeviceTransfer }>(
    "/api/v1/device-transfers",
    { method: "POST", body: JSON.stringify(input) },
  );
}

export function fetchDeviceTransfers(orderNo: string, email: string) {
  const params = new URLSearchParams({ order_no: orderNo, email });
  return request<{ transfers: DeviceTransfer[] }>(`/api/v1/device-transfers?${params.toString()}`);
}
