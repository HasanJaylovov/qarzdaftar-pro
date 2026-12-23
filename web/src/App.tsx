import { FormEvent, useEffect, useState } from "react";
import { api, AuthResult, CashRegister, CashSummary, Client, money, SmsOutboxItem, StoreChoice, Summary } from "./api";

type Session = AuthResult;
type AuthMode = "login" | "register";
const canManage = (role: string) => role === "owner" || role === "manager";
const canTakePayments = (role: string) => canManage(role) || role === "cashier";
const canUseCash = (role: string) => canTakePayments(role);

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
  const [cashRegisters, setCashRegisters] = useState<CashRegister[]>([]);
  const [smsOutbox, setSmsOutbox] = useState<SmsOutboxItem[]>([]);
  const [smsGatewayActive, setSmsGatewayActive] = useState<boolean | null>(null);
  const [selectedRegisterId, setSelectedRegisterId] = useState("");
  const [newRegisterName, setNewRegisterName] = useState("");
  const [clientName, setClientName] = useState("");
  const [clientPhone, setClientPhone] = useState("");
  const [cashAmount, setCashAmount] = useState("");
  const [cashDirection, setCashDirection] = useState<"in"|"out">("in");
  const [cashCategory, setCashCategory] = useState("Savdo");
  const [transactionClient, setTransactionClient] = useState("");
  const [transactionAmount, setTransactionAmount] = useState("");
  const [transactionKind, setTransactionKind] = useState<"debt"|"payment">("payment");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function loadDashboard(current: Session) {
    const [c, registers] = await Promise.all([
      api.clients(current.access_token),
      canUseCash(current.role) ? api.cashRegisters(current.access_token) : Promise.resolve([]),
    ]);
    const activeRegisters = registers.filter(r => r.is_active);
    const chosen = activeRegisters.some(r => r.id === selectedRegisterId)
      ? selectedRegisterId
      : (activeRegisters.find(r => r.is_default)?.id || activeRegisters[0]?.id || "");
    setClients(c);
    setCashRegisters(registers);
    setSelectedRegisterId(chosen);
    setCash(canUseCash(current.role) && chosen ? await api.cash(current.access_token, chosen) : null);
    if (canManage(current.role)) setSummary(await api.summary(current.access_token));
    else setSummary(null);
    if (current.role === "owner") {
      const [outboxResult, gatewayResult] = await Promise.allSettled([api.smsOutbox(current.access_token), api.smsGatewayStatus(current.access_token)]);
      setSmsOutbox(outboxResult.status === "fulfilled" ? outboxResult.value : []);
      setSmsGatewayActive(gatewayResult.status === "fulfilled" ? gatewayResult.value.active : false);
    } else { setSmsOutbox([]); setSmsGatewayActive(null); }
    if (!transactionClient && c.length) setTransactionClient(c[0].id);
  }

  useEffect(() => {
    if (session) loadDashboard(session).catch((e: Error) => setError(e.message));
  }, [session?.access_token]);

  function saveSession(value: Session) {
    sessionStorage.setItem("qarzfy-session", JSON.stringify(value));
    setSession(value); setStoreChoices([]); setPendingCredentials(null); setError("");
  }

  async function submitAuth(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      if (mode === "register") {
        const result = await api.register({ phone, password, full_name: fullName, store_name: storeName });
        saveSession(result);
      } else {
        const result = await api.login(phone, password);
        if (Array.isArray(result)) { setStoreChoices(result); setPendingCredentials({ phone, password }); }
        else saveSession(result);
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
      setClientName(""); setClientPhone(""); await loadDashboard(session); setNotice("Mijoz saqlandi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function addCash(event: FormEvent) {
    event.preventDefault(); if (!session) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.addCash(session.access_token, { amount: Number(cashAmount), register_id: selectedRegisterId || undefined, direction: cashDirection, category: cashCategory });
      setCashAmount(""); setCashCategory("Savdo"); await loadDashboard(session); setNotice("Kassa amaliyoti saqlandi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function addCashRegister(event: FormEvent) {
    event.preventDefault(); if (!session || !newRegisterName.trim()) return;
    setBusy(true); setError(""); setNotice("");
    try { const created = await api.createCashRegister(session.access_token, { name: newRegisterName.trim() }); setNewRegisterName(""); await loadDashboard(session); setSelectedRegisterId(created.id); setCash(await api.cash(session.access_token, created.id)); setNotice("Yangi kassa qo‘shildi."); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  async function toggleCashRegister(register: CashRegister) {
    if (!session || register.is_default) return;
    setBusy(true); setError(""); setNotice("");
    try { await api.updateCashRegister(session.access_token, register.id, { is_active: !register.is_active }); await loadDashboard(session); setNotice(register.is_active ? "Kassa vaqtincha yopildi." : "Kassa qayta faollashtirildi."); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  async function addTransaction(event: FormEvent) {
    event.preventDefault(); if (!session || !transactionClient) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.addTransaction(session.access_token, {
        client_id: transactionClient, amount: Number(transactionAmount), kind: transactionKind,
      });
      setTransactionAmount(""); await loadDashboard(session); setNotice(transactionKind === "debt" ? "Qarz yozildi." : "To‘lov qabul qilindi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function retrySms(id: string) {
    if (!session) return;
    setBusy(true); setError(""); setNotice("");
    try { await api.retrySms(session.access_token, id); await loadDashboard(session); setNotice("SMS qayta yuborish navbatiga qo‘shildi."); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  function logout() {
    sessionStorage.removeItem("qarzfy-session"); setSession(null); setClients([]); setSummary(null); setCash(null); setCashRegisters([]); setSelectedRegisterId(""); setSmsOutbox([]); setSmsGatewayActive(null);
  }

  if (!session) return <main className="auth-shell">
    <section className="auth-card">
      <div className="brand-mark">Q</div><p className="eyebrow">QARZFY V25 · ONLINE</p>
      <h1>{mode === "login" ? "Hisobingizga kiring" : "Yangi do‘kon oching"}</h1>
      <p className="muted">Qarz, mijoz va savdo hisobini bir joyda boshqaring.</p>
      {storeChoices.length > 0 ? <div className="store-picker"><h3>Do‘konni tanlang</h3>
        {storeChoices.map(store => <button className="store-option" key={store.store_id} onClick={() => chooseStore(store.store_id)} disabled={busy}><span>{store.store_name}</span><small>{store.role}</small></button>)}
      </div> : <form onSubmit={submitAuth} className="stack">
        {mode === "register" && <><label>Ism-familiya<input required value={fullName} onChange={e=>setFullName(e.target.value)} placeholder="Ism Familiya" /></label><label>Do‘kon nomi<input required value={storeName} onChange={e=>setStoreName(e.target.value)} placeholder="Mening do‘konim" /></label></>}
        <label>Telefon raqam<input required value={phone} onChange={e=>setPhone(e.target.value)} placeholder="+998 90 000 00 00" /></label>
        <label>Parol<input required type="password" value={password} onChange={e=>setPassword(e.target.value)} placeholder="Kamida 10 belgi" /></label>
        <button className="primary" disabled={busy}>{busy ? "Kuting..." : mode === "login" ? "Kirish" : "Ro‘yxatdan o‘tish"}</button>
      </form>}
      {error && <p className="error">{error}</p>}
      <button className="link-button" onClick={()=>{setMode(mode==="login"?"register":"login");setStoreChoices([]);setError("");}}>{mode === "login" ? "Yangi hisob yaratish" : "Hisobim bor — kirish"}</button>
    </section>
  </main>;

  return <main className="dashboard">
    <header className="topbar"><div className="brand-inline"><div className="brand-mark small">Q</div><div><strong>QarzFy</strong><small>V25 ONLINE</small></div></div><div className="top-actions"><span className="role-pill">{session.role}</span><button className="ghost" onClick={logout}>Chiqish</button></div></header>
    <section className="welcome"><div><p className="eyebrow">BOSHQARUV PANELI</p><h1>Hisob-kitoblar nazorat ostida.</h1><p className="muted">Mijozlar, qarzlar va kassa holati.</p></div><span className="live-dot">● API ulangan</span></section>
    {error && <p className="error banner">{error}</p>}{notice && <p className="notice">{notice}</p>}
    <section className="metric-grid">
      {canManage(session.role) && <><Metric label="Mijozlar" value={String(summary?.clients_count ?? "—")} detail="Jami mijozlar" /><Metric label="Jami qarz" value={money(summary?.total_debt ?? 0)} detail="Ledger bo‘yicha" /><Metric label="To‘langan" value={money(summary?.total_payments ?? 0)} detail="Qabul qilingan to‘lovlar" /><Metric label="Qoldiq qarz" value={money(summary?.outstanding_balance ?? 0)} detail="Qarz minus to‘lov" /></>}
      {canUseCash(session.role) && <Metric label="Kassa qoldig‘i" value={money(cash?.balance ?? 0)} detail="Kirim minus chiqim" />}
    </section>
    <section className="content-grid">
      <div className="panel">
        <div className="panel-heading"><div><p className="eyebrow">MIJOZLAR</p><h2>Mijozlar ro‘yxati</h2></div><span className="count">{clients.length}</span></div>
        {canManage(session.role) && <form className="inline-form" onSubmit={addClient}><input required value={clientName} onChange={e=>setClientName(e.target.value)} placeholder="Mijoz ismi" /><input value={clientPhone} onChange={e=>setClientPhone(e.target.value)} placeholder="Telefon (ixtiyoriy)" /><button className="primary" disabled={busy}>Qo‘shish</button></form>}
        <div className="client-list">{clients.length === 0 ? <p className="empty">Hozircha mijozlar mavjud emas.</p> : clients.map(client=><div className="client-row" key={client.id}><div className="avatar">{client.name.slice(0,1).toUpperCase()}</div><div><strong>{client.name}</strong><small>{client.phone || "Telefon kiritilmagan"}</small></div></div>)}</div>
      </div>
      <div className="side-stack">
        {canTakePayments(session.role) && <div className="panel"><p className="eyebrow">QARZ DAFTARI</p><h2>Qarz / to‘lov yozish</h2>
          <form className="stack" onSubmit={addTransaction}>
            <label>Mijoz<select required value={transactionClient} onChange={e=>setTransactionClient(e.target.value)}><option value="">Mijozni tanlang</option>{clients.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
            <div className="segmented"><button type="button" className={transactionKind==="payment"?"selected":""} onClick={()=>setTransactionKind("payment")}>To‘lov</button>{canManage(session.role) && <button type="button" className={transactionKind==="debt"?"selected":""} onClick={()=>setTransactionKind("debt")}>Yangi qarz</button>}</div>
            <label>Miqdor<input required type="number" min="0.01" step="0.01" value={transactionAmount} onChange={e=>setTransactionAmount(e.target.value)} placeholder="150000" /></label>
            <button className="primary" disabled={busy || !clients.length}>Saqlash</button>
          </form>
        </div>}
        {canUseCash(session.role) && <div className="panel"><p className="eyebrow">KASSALAR</p><h2>Kassalarni boshqarish</h2>
          <label>Faol kassa<select value={selectedRegisterId} onChange={async e=>{ const id=e.target.value; setSelectedRegisterId(id); if(session && id) setCash(await api.cash(session.access_token,id)); }}><option value="">Kassani tanlang</option>{cashRegisters.filter(r=>r.is_active).map(r=><option key={r.id} value={r.id}>{r.name}{r.is_default?" · Asosiy":""}</option>)}</select></label>
          {session.role === "owner" && <form className="inline-form" onSubmit={addCashRegister}><input required minLength={2} value={newRegisterName} onChange={e=>setNewRegisterName(e.target.value)} placeholder="Yangi kassa nomi" /><button className="primary" disabled={busy}>Kassa qo‘shish</button></form>}
          <div className="history-list">{cashRegisters.map(r=><div className="history-row" key={r.id}><span>{r.name}{r.is_default?" · Asosiy":""}{!r.is_active?" · Faol emas":""}</span>{session.role==="owner" && !r.is_default && <button className="mini-button" disabled={busy} onClick={()=>toggleCashRegister(r)}>{r.is_active?"Yopish":"Faollashtirish"}</button>}</div>)}</div>
        </div>}
        {session.role === "owner" && <div className="panel"><p className="eyebrow">SMS NAZORATI</p><h2>Asosiy telefon va SMS navbati</h2>
          <div className="cash-line"><span>Asosiy telefon</span><strong>{smsGatewayActive === null ? "Tekshirilmoqda" : smsGatewayActive ? "Ulangan" : "Ulanmagan"}</strong></div>
          <div className="cash-line"><span>Navbatdagi / jarayondagi</span><strong>{smsOutbox.filter(x=>x.status==="queued" || x.status==="processing").length}</strong></div>
          <div className="cash-line"><span>Yuborilgan</span><strong>{smsOutbox.filter(x=>x.status==="sent").length}</strong></div>
          <div className="history-list">{smsOutbox.length === 0 ? <p className="empty">SMS tarixi hozircha bo‘sh.</p> : smsOutbox.slice(0,12).map(item=><div className="history-row" key={item.id}><div><strong>{item.phone} · {item.status==="sent"?"Yuborildi":item.status==="failed"?"Xatolik":item.status==="processing"?"Jarayonda":"Navbatda"}</strong><small>{item.message}</small>{item.last_error && <small className="error">{item.last_error}</small>}</div>{(item.status==="failed" || (item.status==="processing" && item.locked_at !== null && Date.now() - Date.parse(item.locked_at) > 5 * 60 * 1000)) && <button className="mini-button" disabled={busy} onClick={()=>retrySms(item.id)}>Qayta yuborish</button>}</div>)}</div>
          <button className="ghost" disabled={busy} onClick={()=>loadDashboard(session)}>SMS holatini yangilash</button>
        </div>}
        {canUseCash(session.role) && <div className="panel"><p className="eyebrow">KASSA AMALIYOTI</p><h2>Kirim / chiqim</h2>
          <form className="stack" onSubmit={addCash}>
            <div className="segmented"><button type="button" className={cashDirection==="in"?"selected":""} onClick={()=>setCashDirection("in")}>Kirim</button><button type="button" className={cashDirection==="out"?"selected":""} onClick={()=>setCashDirection("out")}>Chiqim</button></div>
            <label>Miqdor<input required type="number" min="0.01" step="0.01" value={cashAmount} onChange={e=>setCashAmount(e.target.value)} placeholder="100000" /></label>
            <label>Izoh / kategoriya<input required value={cashCategory} onChange={e=>setCashCategory(e.target.value)} /></label>
            <button className="primary" disabled={busy}>Amaliyotni saqlash</button>
          </form>
          <div className="cash-line"><span>Jami kirim</span><strong>{money(cash?.total_in ?? 0)}</strong></div><div className="cash-line"><span>Jami chiqim</span><strong>{money(cash?.total_out ?? 0)}</strong></div>
        </div>}
      </div>
    </section>
    <footer>QarzFy V25 · Hisoblar do‘kon ma’lumotlari bilan ajratilgan.</footer>
  </main>;
}

function Metric({label,value,detail}:{label:string;value:string;detail:string}) {
  return <article className="metric"><span>{label}</span><strong>{value}</strong><small>{detail}</small></article>;
}