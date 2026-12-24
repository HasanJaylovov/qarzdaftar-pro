const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api/v1").replace(/\/$/, "");

export type AuthResult = { access_token: string; token_type: string; expires_in: number; user_id: string; store_id: string; role: string };
export type StoreChoice = { store_id: string; store_name: string; role: string };
export type Client = { id: string; name: string; phone: string | null; note: string | null; total_debt: string; total_payments: string; outstanding_balance: string; currency_totals: { currency: string; total_debt: string; total_payments: string; outstanding_balance: string }[] };
export type ClientTransaction = { id: string; amount: string; currency: string; kind: "debt" | "payment"; note: string | null; created_at: string };
export type Summary = { clients_count: number; total_debt: string; total_payments: string; outstanding_balance: string; currency_totals: { currency: string; total_debt: string; total_payments: string; outstanding_balance: string }[] };
export type CashSummary = { total_in: string; total_out: string; balance: string; currency_totals?: { currency: string; total_in: string; total_out: string; balance: string }[] };
export type CashRegister = { id: string; name: string; code: string | null; is_default: boolean; is_active: boolean };
export type SmsOutboxItem = { id: string; phone: string; message: string; status: "queued" | "processing" | "sent" | "failed"; attempts: number; last_error: string | null; created_at: string; sent_at: string | null; locked_at: string | null };
export type Product = { id: string; name: string; sku: string | null; barcode: string | null; unit: string; quantity: string; sale_price: string; is_active: boolean };
export type PosSale = { id: string; receipt_no: string; total: string; currency: string; status: string; client_id: string | null; register_id: string; created_at: string; items: {id:string;product_id:string;product_name:string;sku:string|null;unit:string;quantity:string;unit_price:string;unit_cost:string;line_total:string}[]; payments: {id:string;method:string;amount:string}[] };
export type CashEntry = { id: string; amount: string; currency: string; direction: "in" | "out"; category: string; note: string | null };
export type Member = { id: string; user_id: string; full_name: string; phone: string; role: string; is_blocked: boolean; permissions: string };
export type MemberPermissions = Record<string, boolean>;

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
  archivedClients: (token: string) => request<Client[]>("/clients/archived", token),
  archiveClient: (token: string, id: string) => request<void>("/clients/" + id, token, { method: "DELETE" }),
  restoreClient: (token: string, id: string) => request<Client>("/clients/" + id + "/restore", token, { method: "POST" }),
  clientTransactions: (token: string, id: string) => request<ClientTransaction[]>("/clients/" + id + "/transactions", token),
  summary: (token: string) => request<Summary>("/reports/summary", token),
  cashRegisters: (token: string) => request<CashRegister[]>("/cash-registers", token),
  createCashRegister: (token: string, payload: { name: string; code?: string }) => request<CashRegister>("/cash-registers", token, { method: "POST", body: JSON.stringify(payload) }),
  updateCashRegister: (token: string, id: string, payload: { name?: string; is_active?: boolean }) => request<CashRegister>("/cash-registers/" + id, token, { method: "PATCH", body: JSON.stringify(payload) }),
  cash: (token: string, registerId?: string) => request<CashSummary>("/cash/summary" + (registerId ? "?register_id=" + encodeURIComponent(registerId) : ""), token),
  cashEntries: (token: string) => request<CashEntry[]>("/cash/entries", token),
  products: (token: string) => request<Product[]>("/products", token),
  createPosSale: (token: string, payload: { items:{product_id:string;quantity:number}[]; payments:{method:"cash"|"card"|"debt";amount:number}[]; client_id?:string; register_id:string }) => request<PosSale>("/pos/sales", token, { method:"POST", headers:{"Idempotency-Key":crypto.randomUUID()}, body:JSON.stringify(payload) }),
  posSales: (token: string) => request<PosSale[]>("/pos/sales", token),
  createProduct: (token: string, payload: { name: string; sku?: string; unit: string; quantity: number; sale_price: number; barcode?: string }) => request<Product>("/products", token, { method: "POST", body: JSON.stringify(payload) }),
  adjustStock: (token: string, id: string, payload: { delta: number; reason: string }) => request<Product>("/products/" + id + "/adjust", token, { method: "POST", body: JSON.stringify(payload) }),
  members: (token: string) => request<Member[]>("/members", token),
  createMember: (token: string, payload: { phone: string; full_name: string; password: string; role: string; permissions: MemberPermissions }) => request<Member>("/members", token, { method: "POST", body: JSON.stringify(payload) }),
  setMemberBlocked: (token: string, id: string, is_blocked: boolean) => request<Member>("/members/" + id + "/block", token, { method: "PATCH", body: JSON.stringify({ is_blocked }) }),
  updateMemberPermissions: (token: string, id: string, permissions: MemberPermissions) => request<Member>("/members/" + id + "/permissions", token, { method: "PATCH", body: JSON.stringify({ permissions }) }),
  addCash: (token: string, payload: { amount: number; register_id?: string; currency?: "UZS" | "USD"; direction: "in" | "out"; category: string; note?: string }) => request("/cash/entries", token, { method: "POST", body: JSON.stringify(payload) }),
  addTransaction: (token: string, payload: { client_id: string; amount: number; currency?: "UZS" | "USD"; kind: "debt" | "payment"; note?: string }) => request("/transactions/" + payload.kind, token, { method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify(payload) }),
  reverseTransaction: (token: string, id: string) => request<ClientTransaction>("/transactions/" + id + "/reverse", token, { method: "POST" }),
  smsOutbox: (token: string) => request<SmsOutboxItem[]>("/sms/gateway/outbox?limit=100", token),
  retrySms: (token: string, id: string) => request<void>("/sms/gateway/jobs/" + id + "/retry", token, { method: "POST" }),
  smsGatewayStatus: (token: string) => request<{ active: boolean; device_id: string; device_name: string | null; last_seen_at: string }>("/sms/gateway/status", token),
};

export function currencyMoney(value: string | number, currency: string): string {
  return new Intl.NumberFormat("uz-UZ", { maximumFractionDigits: 2 }).format(Number(value || 0)) + (currency === "USD" ? " $" : " so‘m");
}

export function money(value: string | number): string {
  return new Intl.NumberFormat("uz-UZ", { maximumFractionDigits: 0 }).format(Number(value || 0)) + " so‘m";
}