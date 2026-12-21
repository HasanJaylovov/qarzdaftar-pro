import { FormEvent, useEffect, useState } from "react";
import { api, AuthResult, CashSummary, Client, money, StoreChoice, Summary } from "./api";

type Session = AuthResult;
type AuthMode = "login" | "register";

export default function App() {
  const [session, setSession] = useState<Session | null>(() => {
    const saved = sessionStorage.getItem("qarzfy-session");
    return saved ? JSON.parse(saved) as Session : null;
  });
  const [mode, setMode] = useState<AuthMode>("login");
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [storeName, setStoreName] = useState("");
  const [storeChoices, setStoreChoices] = useState<StoreChoice[]>([]);
  const [pendingCredentials, setPendingCredentials] = useState<{phone:string;password:string}|null>(null);
  const [clients, setClients] = useState<Client[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [cash, setCash] = useState<CashSummary | null>(null);
  const [clientName, setClientName] = useState("");
  const [clientPhone, setClientPhone] = useState("");
  const [cashAmount, setCashAmount] = useState("");
  const [cashDirection, setCashDirection] = useState<"in"|"out">("in");
  const [cashCategory, setCashCategory] = useState("Savdo");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function loadDashboard(current: Session) {
    const [c, s, k] = await Promise.all([
      api.clients(current.access_token),
      api.summary(current.access_token),
      api.cash(current.access_token),
    ]);
    setClients(c); setSummary(s); setCash(k);
  }

  useEffect(() => {
    if (session) loadDashboard(session).catch((e: Error) => setError(e.message));
  }, [session?.access_token]);

  function saveSession(value: Session) {
    sessionStorage.setItem("qarzfy-session", JSON.stringify(value));
    setSession(value);
    setStoreChoices([]);
    setPendingCredentials(null);
    setError("");
  }

  async function submitAuth(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      if (mode === "register") {
        const result = await api.register({ phone, password, full_name: fullName, store_name: storeName });
        saveSession(result);
      } else {
        const result = await api.login(phone, password);
        if (Array.isArray(result)) {
          setStoreChoices(result);
          setPendingCredentials({ phone, password });
        } else saveSession(result);
      }
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function chooseStore(storeId: string) {
    if (!pendingCredentials) return;
    setBusy(true); setError("");
    try {
      const result = await api.login(pendingCredentials.phone, pendingCredentials.password, storeId);
      if (!Array.isArray(result)) saveSession(result);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function addClient(event: FormEvent) {
    event.preventDefault(); if (!session) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.createClient(session.access_token, { name: clientName, phone: clientPhone || undefined });
      setClientName(""); setClientPhone("");
      await loadDashboard(session); setNotice("Mijoz saqlandi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function addCash(event: FormEvent) {
    event.preventDefault(); if (!session) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.addCash(session.access_token, { amount: Number(cashAmount), direction: cashDirection, category: cashCategory });
      setCashAmount(""); setCashCategory("Savdo");
      await loadDashboard(session); setNotice("Kassa amaliyoti saqlandi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  function logout() {
    sessionStorage.removeItem("qarzfy-session");
    setSession(null); setClients([]); setSummary(null); setCash(null);
  }

  if (!session) return <main className="auth-shell">
    <section className="auth-card">
      <div className="brand-mark">Q</div>
      <p className="eyebrow">QARZFY V25 · ONLINE</p>
      <h1>{mode === "login" ? "Hisobingizga kiring" : "Yangi do‘kon oching"}</h1>
      <p className="muted">Qarz, mijoz va kassa hisobini bir joyda boshqaring.</p>
      {storeChoices.length > 0 ? <div className="store-picker">
        <h3>Do‘konni tanlang</h3>
        {storeChoices.map(store => <button className="store-option" key={store.store_id} onClick={() => chooseStore(store.store_id)} disabled={busy}>
          <span>{store.store_name}</span><small>{store.role}</small>
        </button>)}
      </div> : <form onSubmit={submitAuth} className="stack">
        {mode === "register" && <>
          <label>Ism-familiya<input required value={fullName} onChange={e=>setFullName(e.target.value)} placeholder="Hasan Jaylovov" /></label>
          <label>Do‘kon nomi<input required value={storeName} onChange={e=>setStoreName(e.target.value)} placeholder="Mening do‘konim" /></label>
        </>}
        <label>Telefon raqam<input required value={phone} onChange={e=>setPhone(e.target.value)} placeholder="+998 90 000 00 00" /></label>
        <label>Parol<input required type="password" value={password} onChange={e=>setPassword(e.target.value)} placeholder="Kamida 10 belgi" /></label>
        <button className="primary" disabled={busy}>{busy ? "Kuting..." : mode === "login" ? "Kirish" : "Ro‘yxatdan o‘tish"}</button>
      </form>}
      {error && <p className="error">{error}</p>}
      <button className="link-button" onClick={()=>{setMode(mode==="login"?"register":"login");setStoreChoices([]);setError("");}}>
        {mode === "login" ? "Yangi hisob yaratish" : "Hisobim bor — kirish"}
      </button>
    </section>
  </main>;

  return <main className="dashboard">
    <header className="topbar">
      <div className="brand-inline"><div className="brand-mark small">Q</div><div><strong>QarzFy</strong><small>V25 ONLINE</small></div></div>
      <div className="top-actions"><span className="role-pill">{session.role}</span><button className="ghost" onClick={logout}>Chiqish</button></div>
    </header>
    <section className="welcome"><div><p className="eyebrow">BOSHQARUV PANELI</p><h1>Hisob-kitoblar nazorat ostida.</h1><p className="muted">Mijozlar, qarzlar va kassa holati.</p></div><span className="live-dot">● Online API</span></section>
    {error && <p className="error banner">{error}</p>}{notice && <p className="notice">{notice}</p>}
    <section className="metric-grid">
      <Metric label="Mijozlar" value={String(summary?.clients_count ?? "—")} detail="Jami mijozlar" />
      <Metric label="Jami qarz" value={money(summary?.total_debt ?? 0)} detail="Ledger bo‘yicha" />
      <Metric label="To‘langan" value={money(summary?.total_payments ?? 0)} detail="Qabul qilingan to‘lovlar" />
      <Metric label="Qoldiq qarz" value={money(summary?.outstanding_balance ?? 0)} detail="Qarz minus to‘lov" />
      <Metric label="Kassa qoldig‘i" value={money(cash?.balance ?? 0)} detail="Kirim minus chiqim" />
    </section>
    <section className="content-grid">
      <div className="panel">
        <div className="panel-heading"><div><p className="eyebrow">MIJOZLAR</p><h2>Mijoz qo‘shish</h2></div><span className="count">{clients.length}</span></div>
        <form className="inline-form" onSubmit={addClient}>
          <input required value={clientName} onChange={e=>setClientName(e.target.value)} placeholder="Mijoz ismi" />
          <input value={clientPhone} onChange={e=>setClientPhone(e.target.value)} placeholder="Telefon (ixtiyoriy)" />
          <button className="primary" disabled={busy}>Qo‘shish</button>
        </form>
        <div className="client-list">
          {clients.length === 0 ? <p className="empty">Hozircha mijozlar mavjud emas.</p> : clients.map(client=><div className="client-row" key={client.id}><div className="avatar">{client.name.slice(0,1).toUpperCase()}</div><div><strong>{client.name}</strong><small>{client.phone || "Telefon kiritilmagan"}</small></div></div>)}
        </div>
      </div>
      <div className="panel">
        <p className="eyebrow">KASSA</p><h2>Kirim / chiqim</h2>
        <form className="stack" onSubmit={addCash}>
          <div className="segmented"><button type="button" className={cashDirection==="in"?"selected":""} onClick={()=>setCashDirection("in")}>Kirim</button><button type="button" className={cashDirection==="out"?"selected":""} onClick={()=>setCashDirection("out")}>Chiqim</button></div>
          <label>Miqdor<input required type="number" min="1" step="0.01" value={cashAmount} onChange={e=>setCashAmount(e.target.value)} placeholder="100000" /></label>
          <label>Izoh / kategoriya<input required value={cashCategory} onChange={e=>setCashCategory(e.target.value)} /></label>
          <button className="primary" disabled={busy}>Amaliyotni saqlash</button>
        </form>
        <div className="cash-line"><span>Jami kirim</span><strong>{money(cash?.total_in ?? 0)}</strong></div>
        <div className="cash-line"><span>Jami chiqim</span><strong>{money(cash?.total_out ?? 0)}</strong></div>
      </div>
    </section>
    <footer>QarzFy V25 · Ma’lumotlar serverdagi do‘kon hisobiga bog‘langan.</footer>
  </main>;
}

function Metric({label,value,detail}:{label:string;value:string;detail:string}) {
  return <article className="metric"><span>{label}</span><strong>{value}</strong><small>{detail}</small></article>;
}