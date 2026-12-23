const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api/v1").replace(/\/$/, "");

export type AuthResult = { access_token: string; token_type: string; expires_in: number; user_id: string; store_id: string; role: string };
export type StoreChoice = { store_id: string; store_name: string; role: string };
export type Client = { id: string; name: string; phone: string | null; note: string | null };
export type Summary = { clients_count: number; total_debt: string; total_payments: string; outstanding_balance: string };
export type CashSummary = { total_in: string; total_out: string; balance: string; currency_totals?: { currency: string; total_in: string; total_out: string; balance: string }[] };
export type CashRegister = { id: string; name: string; code: string | null; is_default: boolean; is_active: boolean };
export type SmsOutboxItem = { id: string; phone: string; message: string; status: "queued" | "processing" | "sent" | "failed"; attempts: number; last_error: string | null; created_at: string; sent_at: string | null; locked_at: string | null };

async function request<T>(path: string, token?: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(API_BASE + path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...init.headers },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `So‘rov xatosi: ${response.status}`);
  return data as T;
}

export const api = {
  login: (phone: string, password: string, store_id?: string) => request<AuthResult | StoreChoice[]>("/auth/login", undefined, { method: "POST", body: JSON.stringify({ phone, password, ...(store_id ? { store_id } : {}) }) }),
  register: (payload: { phone: string; full_name: string; store_name: string; password: string }) => request<AuthResult>("/auth/register", undefined, { method: "POST", body: JSON.stringify(payload) }),
  clients: (token: string) => request<Client[]>("/clients", token),
  createClient: (token: string, payload: { name: string; phone?: string; note?: string }) => request<Client>("/clients", token, { method: "POST", body: JSON.stringify(payload) }),
  summary: (token: string) => request<Summary>("/reports/summary", token),
  cashRegisters: (token: string) => request<CashRegister[]>("/cash-registers", token),
  createCashRegister: (token: string, payload: { name: string; code?: string }) => request<CashRegister>("/cash-registers", token, { method: "POST", body: JSON.stringify(payload) }),
  updateCashRegister: (token: string, id: string, payload: { name?: string; is_active?: boolean }) => request<CashRegister>("/cash-registers/" + id, token, { method: "PATCH", body: JSON.stringify(payload) }),
  cash: (token: string, registerId?: string) => request<CashSummary>("/cash/summary" + (registerId ? "?register_id=" + encodeURIComponent(registerId) : ""), token),
  addCash: (token: string, payload: { amount: number; register_id?: string; direction: "in" | "out"; category: string; note?: string }) => request("/cash/entries", token, { method: "POST", body: JSON.stringify(payload) }),
  addTransaction: (token: string, payload: { client_id: string; amount: number; kind: "debt" | "payment" }) => request("/transactions/" + payload.kind, token, { method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify(payload) }),
  smsOutbox: (token: string) => request<SmsOutboxItem[]>("/sms/gateway/outbox?limit=100", token),
  retrySms: (token: string, id: string) => request<void>("/sms/gateway/jobs/" + id + "/retry", token, { method: "POST" }),
  smsGatewayStatus: (token: string) => request<{ active: boolean; device_id: string; device_name: string | null; last_seen_at: string }>("/sms/gateway/status", token),
};

export function money(value: string | number): string {
  return new Intl.NumberFormat("uz-UZ", { maximumFractionDigits: 0 }).format(Number(value || 0)) + " so‘m";
}