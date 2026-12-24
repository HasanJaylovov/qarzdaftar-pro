import { FormEvent, useEffect, useState } from "react";
import { api, AuthResult, CashEntry, CashRegister, CashSummary, Client, ClientTransaction, currencyMoney, money, Product, Member, MemberPermissions, SmsOutboxItem, StoreChoice, Summary } from "./api";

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
  const [archivedClients, setArchivedClients] = useState<Client[]>([]);
  const [showArchived, setShowArchived] = useState(false);
  const [selectedClient, setSelectedClient] = useState<string | null>(null);
  const [clientHistory, setClientHistory] = useState<ClientTransaction[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [cash, setCash] = useState<CashSummary | null>(null);
  const [cashRegisters, setCashRegisters] = useState<CashRegister[]>([]);
  const [smsOutbox, setSmsOutbox] = useState<SmsOutboxItem[]>([]);
  const [smsGatewayActive, setSmsGatewayActive] = useState<boolean | null>(null);
  const [selectedRegisterId, setSelectedRegisterId] = useState("");
  const [newRegisterName, setNewRegisterName] = useState("");
  const [cashEntries, setCashEntries] = useState<CashEntry[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [posCart, setPosCart] = useState<{product:Product;quantity:number}[]>([]);
  const [posSearch, setPosSearch] = useState("");
  const [posClientId, setPosClientId] = useState("");
  const [posCashAmount, setPosCashAmount] = useState("");
  const [posCardAmount, setPosCardAmount] = useState("");
  const [posDebtAmount, setPosDebtAmount] = useState("");
  const [lastReceipt, setLastReceipt] = useState<string | null>(null);
  const [posSales, setPosSales] = useState<import("./api").PosSale[]>([]);
  const [members, setMembers] = useState<Member[]>([]);
  const [memberName, setMemberName] = useState("");
  const [memberPhone, setMemberPhone] = useState("");
  const [memberPassword, setMemberPassword] = useState("");
  const [memberRole, setMemberRole] = useState("cashier");
  const [selectedMemberId, setSelectedMemberId] = useState("");
  const [memberPermissions, setMemberPermissions] = useState<MemberPermissions>({});
  const permissionOptions = [
    ["view_customers","Mijozlarni ko‘rish"],["add_customer","Mijoz qo‘shish"],["create_debt","Qarz yozish"],
    ["view_debts","Qarzlarni ko‘rish"],["accept_payment","To‘lov qabul qilish"],["view_payments","To‘lovlarni ko‘rish"],
    ["cash_operations","Kassa amaliyotlari"],["view_reports","Hisobotlarni ko‘rish"],["view_products","Omborni ko‘rish"],
    ["manage_products","Mahsulotlarni boshqarish"],["pos_sell","POS savdo"],["view_pos_sales","POS savdolarini ko‘rish"],["view_employees","Xodimlarni ko‘rish"],["manage_employees","Xodimlarni boshqarish"]
  ] as const;
  const [productName, setProductName] = useState("");
  const [productSku, setProductSku] = useState("");
  const [productBarcode, setProductBarcode] = useState("");
  const [productUnit, setProductUnit] = useState("dona");
  const [productQuantity, setProductQuantity] = useState("0");
  const [productPrice, setProductPrice] = useState("0");
  const [stockDelta, setStockDelta] = useState<Record<string, string>>({});
  const [stockReason, setStockReason] = useState<Record<string, string>>({});
  const [clientName, setClientName] = useState("");
  const [clientPhone, setClientPhone] = useState("");
  const [clientNote, setClientNote] = useState("");
  const [cashAmount, setCashAmount] = useState("");
  const [cashCurrency, setCashCurrency] = useState<"UZS"|"USD">("UZS");
  const [cashNote, setCashNote] = useState("");
  const [cashDirection, setCashDirection] = useState<"in"|"out">("in");
  const [cashCategory, setCashCategory] = useState("Savdo");
  const [transactionClient, setTransactionClient] = useState("");
  const [transactionAmount, setTransactionAmount] = useState("");
  const [transactionCurrency, setTransactionCurrency] = useState<"UZS"|"USD">("UZS");
  const [transactionNote, setTransactionNote] = useState("");
  const [transactionKind, setTransactionKind] = useState<"debt"|"payment">("payment");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [activeModule, setActiveModule] = useState("home");

  async function loadDashboard(current: Session) {
    const [c, entries, inventory, team, registers] = await Promise.all([
      api.clients(current.access_token),
      canUseCash(current.role) ? api.cashEntries(current.access_token).catch(()=>[]) : Promise.resolve([]),
      canTakePayments(current.role) ? api.products(current.access_token).catch(()=>[]) : Promise.resolve([]),
      canManage(current.role) ? api.members(current.access_token).catch(()=>[]) : Promise.resolve([]),
      canUseCash(current.role) ? api.cashRegisters(current.access_token).catch(()=>[]) : Promise.resolve([]),
    ]);
    const activeRegisters = registers.filter(r => r.is_active);
    const chosen = activeRegisters.some(r => r.id === selectedRegisterId)
      ? selectedRegisterId
      : (activeRegisters.find(r => r.is_default)?.id || activeRegisters[0]?.id || "");
    const k = canUseCash(current.role) && chosen
      ? await api.cash(current.access_token, chosen).catch(()=>null)
      : null;
    setClients(c); setCash(k); setCashEntries(entries); setProducts(inventory); setMembers(team);
    setCashRegisters(registers); setSelectedRegisterId(chosen);
    if (current.role === "owner") {
      const [outboxResult, gatewayResult] = await Promise.allSettled([
        api.smsOutbox(current.access_token), api.smsGatewayStatus(current.access_token)
      ]);
      setSmsOutbox(outboxResult.status === "fulfilled" ? outboxResult.value : []);
      setSmsGatewayActive(gatewayResult.status === "fulfilled" ? gatewayResult.value.active : false);
    } else {
      setSmsOutbox([]); setSmsGatewayActive(null);
    }
    if (canManage(current.role)) {
      try { setArchivedClients(await api.archivedClients(current.access_token)); }
      catch { setArchivedClients([]); }
    }
    if (canManage(current.role)) setSummary(await api.summary(current.access_token).catch(()=>null));
    else setSummary(null);
    if (!transactionClient && c.length) setTransactionClient(c[0].id);
  }

  useEffect(() => {
    if (session) loadDashboard(session).catch((e: Error) => setError(e.message));
  }, [session?.access_token]);

  useEffect(() => {
    if (session && activeModule === "pos") loadPosSales();
  }, [activeModule, session?.access_token]);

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
      await api.createClient(session.access_token, { name: clientName, phone: clientPhone || undefined, note: clientNote || undefined });
      setClientName(""); setClientPhone(""); setClientNote(""); await loadDashboard(session); setNotice("Mijoz saqlandi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function toggleClientHistory(clientId: string) {
    if (!session) return;
    if (selectedClient === clientId) { setSelectedClient(null); setClientHistory([]); return; }
    setBusy(true); setError("");
    try { setClientHistory(await api.clientTransactions(session.access_token, clientId)); setSelectedClient(clientId); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function archiveClient(client: Client) {
    if (!session || !window.confirm(`"${client.name}" mijozini arxivga o'tkazasizmi? Qarz va to'lov tarixi saqlanadi.`)) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.archiveClient(session.access_token, client.id);
      setSelectedClient(null); setClientHistory([]);
      await loadDashboard(session); setNotice("Mijoz arxivga o'tkazildi. Moliyaviy tarixi saqlandi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function restoreClient(client: Client) {
    if (!session) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.restoreClient(session.access_token, client.id);
      await loadDashboard(session); setNotice("Mijoz qayta tiklandi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function addCash(event: FormEvent) {
    event.preventDefault(); if (!session) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.addCash(session.access_token, { amount: Number(cashAmount), register_id: selectedRegisterId || undefined, currency: cashCurrency, direction: cashDirection, category: cashCategory, note: cashNote || undefined });
      setCashAmount(""); setCashCategory("Savdo"); await loadDashboard(session); setNotice("Kassa amaliyoti saqlandi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function addCashRegister(event: FormEvent) {
    event.preventDefault(); if (!session || session.role !== "owner" || !newRegisterName.trim()) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const created = await api.createCashRegister(session.access_token, { name: newRegisterName.trim() });
      setNewRegisterName("");
      await loadDashboard(session);
      setSelectedRegisterId(created.id);
      setCash(await api.cash(session.access_token, created.id));
      setNotice("Yangi kassa qo‘shildi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function toggleCashRegister(register: CashRegister) {
    if (!session || session.role !== "owner" || register.is_default) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.updateCashRegister(session.access_token, register.id, { is_active: !register.is_active });
      await loadDashboard(session);
      setNotice(register.is_active ? "Kassa vaqtincha yopildi." : "Kassa qayta faollashtirildi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function retrySms(id: string) {
    if (!session || session.role !== "owner") return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.retrySms(session.access_token, id);
      await loadDashboard(session);
      setNotice("SMS qayta yuborish navbatiga qo‘shildi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function addTransaction(event: FormEvent) {
    event.preventDefault(); if (!session || !transactionClient) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.addTransaction(session.access_token, {
        client_id: transactionClient, amount: Number(transactionAmount), currency: transactionCurrency, kind: transactionKind, note: transactionNote || undefined,
      });
      setTransactionAmount(""); setTransactionNote(""); await loadDashboard(session); setNotice(transactionKind === "debt" ? "Qarz yozildi." : "To‘lov qabul qilindi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function addProduct(event: FormEvent) {
    event.preventDefault(); if (!session) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.createProduct(session.access_token, { name: productName, sku: productSku || undefined, barcode: productBarcode || undefined, unit: productUnit, quantity: Number(productQuantity), sale_price: Number(productPrice) });
      setProductName(""); setProductSku(""); setProductBarcode(""); setProductQuantity("0"); setProductPrice("0");
      await loadDashboard(session); setNotice("Mahsulot omborga qo‘shildi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  // Inventory adjustments are audited by the API; this UI requires a reason for every stock change.
  async function adjustProduct(product: Product) {
    if (!session) return;
    const delta = Number(stockDelta[product.id] || 0);
    const reason = (stockReason[product.id] || "").trim();
    if (!delta || !reason) { setError("Ombor miqdorini o‘zgartirish uchun miqdor va sabab kiriting."); return; }
    setBusy(true); setError(""); setNotice("");
    try {
      await api.adjustStock(session.access_token, product.id, { delta, reason });
      setStockDelta(v=>({...v,[product.id]:""})); setStockReason(v=>({...v,[product.id]:""}));
      await loadDashboard(session); setNotice("Ombor qoldig‘i yangilandi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  function handlePosScannerInput(rawCode: string) {
    const code = rawCode.trim().toLocaleUpperCase();
    if (!code) return;
    const product = products.find(p => p.is_active && (
      (p.barcode || "").trim().toLocaleUpperCase() === code ||
      (p.sku || "").trim().toLocaleUpperCase() === code
    ));
    if (!product) { setError(`SKU / shtrix-kod topilmadi: ${code}`); return; }
    if (Number(product.quantity) <= 0) { setError(`${product.name}: omborda qoldiq yo‘q.`); return; }
    setError("");
    addToPosCart(product);
    setPosSearch("");
  }

  function addToPosCart(product: Product) {
    if (Number(product.quantity) <= 0) { setError("Mahsulot qoldig‘i mavjud emas."); return; }
    setPosCart(current => {
      const found = current.find(row => row.product.id === product.id);
      if (found) return current.map(row => row.product.id === product.id
        ? {...row, quantity: Math.min(row.quantity + 1, Number(product.quantity))} : row);
      return [...current, {product, quantity:1}];
    });
  }

  async function completePosSale(event: FormEvent) {
    event.preventDefault();
    if (!session || !selectedRegisterId || !posCart.length) return;
    const total = posCart.reduce((sum,row)=>sum + Number(row.product.sale_price) * row.quantity,0);
    const payments = [
      {method:"cash" as const, amount:Number(posCashAmount || 0)},
      {method:"card" as const, amount:Number(posCardAmount || 0)},
      {method:"debt" as const, amount:Number(posDebtAmount || 0)},
    ].filter(p=>p.amount > 0);
    const paid = payments.reduce((sum,p)=>sum+p.amount,0);
    if (Math.abs(paid-total) > 0.01) { setError("Naqd + karta + nasiya summasi savdo jami bilan teng bo‘lishi kerak."); return; }
    if (payments.some(p=>p.method==="debt") && !posClientId) { setError("Nasiya uchun mijozni tanlang."); return; }
    setBusy(true); setError(""); setNotice("");
    try {
      const sale = await api.createPosSale(session.access_token, {
        items:posCart.map(row=>({product_id:row.product.id,quantity:row.quantity})),
        payments, client_id:posClientId || undefined, register_id:selectedRegisterId,
      });
      setLastReceipt(sale.receipt_no);
      setPosCart([]); setPosSearch(""); setPosClientId("");
      setPosCashAmount(""); setPosCardAmount(""); setPosDebtAmount("");
      await loadDashboard(session);
      setNotice(`Savdo ${sale.receipt_no} raqami bilan saqlandi. Nasiya bo‘lsa SMS asosiy telefon navbatiga qo‘shildi.`);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function loadPosSales() {
    if (!session) return;
    setBusy(true); setError("");
    try { setPosSales(await api.posSales(session.access_token)); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function addMember(event: FormEvent) {
    event.preventDefault(); if (!session) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.createMember(session.access_token, { phone: memberPhone, full_name: memberName, password: memberPassword, role: memberRole, permissions: memberPermissions });
      setMemberName(""); setMemberPhone(""); setMemberPassword(""); setMemberPermissions({});
      await loadDashboard(session); setNotice("Xodim hisobi yaratildi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function toggleMemberBlock(member: Member) {
    if (!session) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.setMemberBlocked(session.access_token, member.id, !member.is_blocked);
      await loadDashboard(session); setNotice(member.is_blocked ? "Xodim qayta faollashtirildi." : "Xodim bloklandi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  function selectMemberForPermissions(member: Member) {
    setSelectedMemberId(member.id);
    try { setMemberPermissions(JSON.parse(member.permissions || "{}") as MemberPermissions); }
    catch { setMemberPermissions({}); }
  }

  async function saveMemberPermissions() {
    if (!session || !selectedMemberId) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.updateMemberPermissions(session.access_token, selectedMemberId, memberPermissions);
      await loadDashboard(session); setNotice("Xodim ruxsatlari yangilandi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function reverseTransaction(tx: ClientTransaction) {
    if (!session) return;
    if (tx.note?.startsWith("Bekor qilish:")) { setError("Bekor qilish yozuvini yana bekor qilib bo‘lmaydi."); return; }
    if (clientHistory.some(item=>item.note === "Bekor qilish: " + tx.id)) { setError("Bu operatsiya avval bekor qilingan."); return; }
    const label = tx.kind === "debt" ? "qarz" : "to‘lov";
    if (!window.confirm(`Ushbu ${label} yozuvini bekor qilasizmi? Asl yozuv saqlanadi va qarama-qarshi yozuv qo‘shiladi.`)) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.reverseTransaction(session.access_token, tx.id);
      if (selectedClient) setClientHistory(await api.clientTransactions(session.access_token, selectedClient));
      await loadDashboard(session); setNotice("Operatsiya bekor qilindi. Asl yozuv tarixda saqlandi.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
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

  return <main className="dashboard" data-view={activeModule}>
    <header className="topbar"><div className="brand-inline"><div className="brand-mark small">Q</div><div><strong>QarzFy</strong><small>V25 ONLINE</small></div></div><div className="top-actions"><span className="role-pill">{session.role}</span><button className="ghost" onClick={logout}>Chiqish</button></div></header>
    <section className="welcome"><div><p className="eyebrow">BOSHQARUV PANELI</p><h1>Hisob-kitoblar nazorat ostida.</h1><p className="muted">Mijozlar, qarzlar va kassa holati.</p></div><span className="live-dot">● API ulangan</span></section>
    {canTakePayments(session.role) && <button type="button" className="home-pos-launch" onClick={() => setActiveModule("pos")}><span className="home-pos-icon">▣</span><span><strong>POS SAVDO</strong><small>Tezkor sotuv · SKU / shtrix-kod skaneri</small></span><b>→</b></button>}
    {error && <p className="error banner">{error}</p>}{notice && <p className="notice">{notice}</p>}
    <nav className="module-nav" aria-label="Asosiy bo‘limlar">
      <button className={activeModule === "home" ? "active" : ""} onClick={() => setActiveModule("home")}>⌂ <span>Bosh sahifa</span></button>
      <button className={activeModule === "clients" ? "active" : ""} onClick={() => setActiveModule("clients")}>♙ <span>Mijozlar</span></button>
      {canTakePayments(session.role) && <button className={activeModule === "pos" ? "active" : ""} onClick={() => setActiveModule("pos")}>▣ <span>POS Savdo</span></button>}\n      {canTakePayments(session.role) && <button className={activeModule === "debts" ? "active" : ""} onClick={() => setActiveModule("debts")}>▤ <span>Qarz / to‘lov</span></button>}
      {canUseCash(session.role) && <button className={activeModule === "cash" ? "active" : ""} onClick={() => setActiveModule("cash")}>▣ <span>Kassa</span></button>}
      {session.role === "owner" && <button className={activeModule === "sms" ? "active" : ""} onClick={() => setActiveModule("sms")}>✉ <span>SMS markazi</span></button>}
      {canManage(session.role) && <><button className={activeModule === "reports" ? "active" : ""} onClick={() => setActiveModule("reports")}>▥ <span>Hisobotlar</span></button><button className={activeModule === "team" ? "active" : ""} onClick={() => setActiveModule("team")}>♧ <span>Xodimlar</span></button><button className={activeModule === "stock" ? "active" : ""} onClick={() => setActiveModule("stock")}>▦ <span>Ombor</span></button></>}
    </nav>
    <section className="metric-grid">
      {canManage(session.role) && <><Metric label="Mijozlar" value={String(summary?.clients_count ?? "—")} detail="Jami mijozlar" /><Metric label="Jami qarz" value={money(summary?.total_debt ?? 0)} detail="Ledger bo‘yicha" /><Metric label="To‘langan" value={money(summary?.total_payments ?? 0)} detail="Qabul qilingan to‘lovlar" /><Metric label="Qoldiq qarz" value={money(summary?.outstanding_balance ?? 0)} detail="Qarz minus to‘lov" /></>}
      {canUseCash(session.role) && <Metric label="Kassa qoldig‘i" value={money(cash?.balance ?? 0)} detail="Kirim minus chiqim" />}
    </section>
    {canManage(session.role) && (summary?.currency_totals.length ?? 0) > 0 && <section className="currency-summary"><strong>Valyutalar bo‘yicha umumiy hisob</strong><div>{summary!.currency_totals.map(t=><span key={t.currency}>{t.currency}: qarz <b>{currencyMoney(t.total_debt,t.currency)}</b> · to‘lov <b>{currencyMoney(t.total_payments,t.currency)}</b> · qoldiq <b>{currencyMoney(t.outstanding_balance,t.currency)}</b></span>)}</div></section>}
    <section className="content-grid">
      <div className="panel" data-module="clients">
        <div className="panel-heading"><div><p className="eyebrow">MIJOZLAR</p><h2>Mijozlar ro‘yxati</h2></div><span className="count">{clients.length}</span></div>
        {canManage(session.role) && <form className="inline-form" onSubmit={addClient}><input required value={clientName} onChange={e=>setClientName(e.target.value)} placeholder="Mijoz ismi" /><input value={clientPhone} onChange={e=>setClientPhone(e.target.value)} placeholder="Telefon (ixtiyoriy)" /><input value={clientNote} onChange={e=>setClientNote(e.target.value)} placeholder="Izoh (ixtiyoriy)" /><button className="primary" disabled={busy}>Qo‘shish</button></form>}
        <div className="client-list">{clients.length === 0 ? <p className="empty">Hozircha mijozlar mavjud emas.</p> : clients.map(client=><div className="client-entry" key={client.id}>
          <div className="client-row"><div className="avatar">{client.name.slice(0,1).toUpperCase()}</div><div className="client-main"><strong>{client.name}</strong><small>{client.phone || "Telefon kiritilmagan"}</small><div className="client-balances">{client.currency_totals.length ? client.currency_totals.map(t=><span key={t.currency}>{t.currency} · Qarz <b>{currencyMoney(t.total_debt,t.currency)}</b> · To'lov <b>{currencyMoney(t.total_payments,t.currency)}</b> · Qoldiq <b>{currencyMoney(t.outstanding_balance,t.currency)}</b></span>) : <span>Hozircha qarz yoki to'lov yo'q.</span>}</div></div></div>
          <div className="client-actions"><button className="mini-button" onClick={()=>toggleClientHistory(client.id)}>{selectedClient===client.id?"Tarixni yopish":"Tarix"}</button>{canManage(session.role) && <button className="mini-button danger" disabled={busy} onClick={()=>archiveClient(client)}>Arxivlash</button>}</div>
          {selectedClient===client.id && <div className="history-list">{clientHistory.length===0?<p className="empty">Operatsiyalar topilmadi.</p>:clientHistory.map(tx=><div className="history-row" key={tx.id}><span>{new Date(tx.created_at).toLocaleString("uz-UZ")}<small>{tx.note || ""}</small></span><b className={tx.note?.startsWith("Bekor qilish:")?"muted":tx.kind==="debt"?"debt":"payment"}>{tx.note?.startsWith("Bekor qilish:")?"Bekor qilish · ":tx.kind==="debt"?"Qarz +":"To‘lov −"} {currencyMoney(tx.amount,tx.currency)}</b>{canManage(session.role) && !tx.note?.startsWith("Bekor qilish:") && (clientHistory.some(item=>item.note === "Bekor qilish: " + tx.id) ? <small className="muted">Bekor qilingan</small> : <button className="mini-button danger" disabled={busy} onClick={()=>reverseTransaction(tx)}>Bekor qilish</button>)}</div>)}</div>}
        </div>)}</div>
        {canManage(session.role) && <div className="archive-panel"><button className="archive-toggle" onClick={()=>setShowArchived(!showArchived)}>🗃 O'chirilgan mijozlar ({archivedClients.length}) {showArchived?"▲":"▼"}</button>
          {showArchived && <div className="archive-list">{archivedClients.length===0?<p className="empty">Arxiv bo'sh.</p>:archivedClients.map(client=><div className="archive-row" key={client.id}><div><strong>{client.name}</strong><small>Qoldiq: {client.currency_totals.map(t=>currencyMoney(t.outstanding_balance,t.currency)).join(" / ") || "0 so‘m"}</small></div><button className="mini-button" disabled={busy} onClick={()=>restoreClient(client)}>Tiklash</button></div>)}</div>}
        </div>}
      </div>
      {canTakePayments(session.role) && <div className="panel pos-workspace" data-module="pos">
        <div className="panel-heading"><div><p className="eyebrow">POINT OF SALE</p><h2>Tezkor savdo</h2></div><span className="count">{posCart.length} tur</span></div>
        <div className="pos-layout">
          <div className="pos-products">
            <label className="pos-scanner-label">SKU / SHtrix-kod skaneri
              <input autoFocus value={posSearch} onChange={e=>setPosSearch(e.target.value)} placeholder="Skanerni ulang va kodni o‘qing yoki qo‘lda kiriting..." onKeyDown={e=>{if(e.key==="Enter"){e.preventDefault();handlePosScannerInput(posSearch);}}} />
            </label>
            <p className="pos-scanner-hint">USB / Bluetooth skaner klaviatura kabi ishlaydi: kodni o‘qiting — Enter orqali mahsulot savatga qo‘shiladi. SKU va EAN/UPC shtrix-kod qo‘llab-quvvatlanadi.</p>
            <div className="pos-product-grid">{products.filter(p=>p.is_active && (p.name.toLowerCase().includes(posSearch.toLowerCase()) || (p.sku||"").toLowerCase().includes(posSearch.toLowerCase()) || (p.barcode||"").toLowerCase().includes(posSearch.toLowerCase()))).map(product=>
              <button type="button" className="pos-product" key={product.id} disabled={Number(product.quantity)<=0 || busy} onClick={()=>addToPosCart(product)}>
                <strong>{product.name}</strong><span>{money(product.sale_price)}</span><small>Qoldiq: {product.quantity} {product.unit} · {product.barcode||product.sku||"Kod yo‘q"}</small>
              </button>)}
              {products.length===0 && <p className="empty">POS uchun mahsulotlar topilmadi. Xodim ruxsatlarida “Omborni ko‘rish” huquqini yoqing.</p>}
            </div>
          </div>
          <div className="pos-checkout">
            <h3>Savatcha</h3>
            {posCart.length===0 ? <p className="empty">Savdo boshlash uchun mahsulot tanlang.</p> : posCart.map(row=><div className="pos-cart-row" key={row.product.id}>
              <div><strong>{row.product.name}</strong><small>{money(row.product.sale_price)} × {row.quantity} {row.product.unit}</small></div>
              <div className="pos-qty"><button type="button" onClick={()=>setPosCart(v=>v.map(x=>x.product.id===row.product.id?{...x,quantity:Math.max(1,x.quantity-1)}:x))}>−</button><b>{row.quantity}</b><button type="button" onClick={()=>setPosCart(v=>v.map(x=>x.product.id===row.product.id?{...x,quantity:Math.min(Number(x.product.quantity),x.quantity+1)}:x))} disabled={row.quantity>=Number(row.product.quantity)}>+</button><button type="button" className="danger-text" onClick={()=>setPosCart(v=>v.filter(x=>x.product.id!==row.product.id))}>×</button></div>
            </div>)}
            <div className="pos-total"><span>Jami</span><strong>{money(posCart.reduce((sum,row)=>sum+Number(row.product.sale_price)*row.quantity,0))}</strong></div>
            <form className="stack" onSubmit={completePosSale}>
              <label>Kassa<select required value={selectedRegisterId} onChange={e=>setSelectedRegisterId(e.target.value)}><option value="">Kassani tanlang</option>{cashRegisters.filter(r=>r.is_active).map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
              <label>Mijoz (nasiya uchun majburiy)<select value={posClientId} onChange={e=>setPosClientId(e.target.value)}><option value="">Naqd / karta savdosi</option>{clients.map(cl=><option key={cl.id} value={cl.id}>{cl.name} · {cl.phone||"telefon yo‘q"}</option>)}</select></label>
              <div className="pos-payment-grid"><label>Naqd<input type="number" min="0" step="0.01" value={posCashAmount} onChange={e=>setPosCashAmount(e.target.value)} placeholder="0" /></label><label>Karta<input type="number" min="0" step="0.01" value={posCardAmount} onChange={e=>setPosCardAmount(e.target.value)} placeholder="0" /></label><label>Nasiya<input type="number" min="0" step="0.01" value={posDebtAmount} onChange={e=>setPosDebtAmount(e.target.value)} placeholder="0" /></label></div>
              <button className="primary" disabled={busy || !posCart.length || !selectedRegisterId}>Savdoni yakunlash</button>
            </form>
            {lastReceipt && <div className="pos-receipt"><strong>Oxirgi chek: {lastReceipt}</strong><button className="mini-button" type="button" onClick={()=>window.print()}>Chekni chop etish</button></div>}
          </div>
        </div>
        <div className="pos-sales-history"><div className="panel-heading"><h3>Oxirgi savdolar</h3><button type="button" className="mini-button" onClick={loadPosSales} disabled={busy}>Yangilash</button></div>
          {posSales.slice(0,10).map(sale=><div className="history-row" key={sale.id}><span><b>{sale.receipt_no}</b><small>{new Date(sale.created_at).toLocaleString("uz-UZ")}</small></span><strong>{money(sale.total)}</strong></div>)}
        </div>
      </div>}
      {canManage(session.role) && <div className="panel" data-module="reports">
        <p className="eyebrow">MOLIYAVIY TAHLIL</p><h2>Hisobotlar va umumiy natijalar</h2>
        <div className="report-metrics">
          <Metric label="Jami mijozlar" value={String(summary?.clients_count ?? "—")} detail="Faol mijozlar" />
          <Metric label="Jami qarz" value={money(summary?.total_debt ?? 0)} detail="Barcha qarz yozuvlari" />
          <Metric label="Jami to‘lov" value={money(summary?.total_payments ?? 0)} detail="Qabul qilingan to‘lovlar" />
          <Metric label="Qoldiq qarz" value={money(summary?.outstanding_balance ?? 0)} detail="Qarz minus to‘lov" />
        </div>
        <div className="currency-summary report-currency"><strong>Valyutalar bo‘yicha hisob</strong><div>{(summary?.currency_totals ?? []).map(t=><span key={t.currency}>{t.currency}: qarz <b>{currencyMoney(t.total_debt,t.currency)}</b> · to‘lov <b>{currencyMoney(t.total_payments,t.currency)}</b> · qoldiq <b>{currencyMoney(t.outstanding_balance,t.currency)}</b></span>)}</div></div>
      </div>}
      <div className="side-stack">
        {canTakePayments(session.role) && <div className="panel" data-module="debts"><p className="eyebrow">QARZ DAFTARI</p><h2>Qarz / to‘lov yozish</h2>
          <form className="stack" onSubmit={addTransaction}>
            <label>Mijoz<select required value={transactionClient} onChange={e=>setTransactionClient(e.target.value)}><option value="">Mijozni tanlang</option>{clients.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
            <div className="segmented"><button type="button" className={transactionKind==="payment"?"selected":""} onClick={()=>setTransactionKind("payment")}>To‘lov</button>{canManage(session.role) && <button type="button" className={transactionKind==="debt"?"selected":""} onClick={()=>setTransactionKind("debt")}>Yangi qarz</button>}</div>
            <label>Miqdor<input required type="number" min="0.01" step="0.01" value={transactionAmount} onChange={e=>setTransactionAmount(e.target.value)} placeholder="150000" /></label>
            <button className="primary" disabled={busy || !clients.length}>Saqlash</button>
          </form>
        </div>}
        {canUseCash(session.role) && <div className="panel" data-module="cash"><p className="eyebrow">KASSA</p><h2>Kirim / chiqim</h2>
          <label>Faol kassa<select value={selectedRegisterId} onChange={async e=>{ const id=e.target.value; setSelectedRegisterId(id); if(session && id) setCash(await api.cash(session.access_token,id)); }}>
            <option value="">Kassani tanlang</option>{cashRegisters.filter(r=>r.is_active).map(r=><option key={r.id} value={r.id}>{r.name}{r.is_default?" · Asosiy":""}</option>)}
          </select></label>
          {session.role === "owner" && <form className="inline-form" onSubmit={addCashRegister}>
            <input required minLength={2} value={newRegisterName} onChange={e=>setNewRegisterName(e.target.value)} placeholder="Yangi kassa nomi" />
            <button className="primary" disabled={busy}>Kassa qo‘shish</button>
          </form>}
          <div className="history-list">{cashRegisters.map(r=><div className="history-row" key={r.id}>
            <span>{r.name}{r.is_default?" · Asosiy":""}{!r.is_active?" · Faol emas":""}</span>
            {session.role==="owner" && !r.is_default && <button className="mini-button" disabled={busy} onClick={()=>toggleCashRegister(r)}>{r.is_active?"Yopish":"Faollashtirish"}</button>}
          </div>)}</div>
          <form className="stack" onSubmit={addCash}>
            <div className="segmented"><button type="button" className={cashDirection==="in"?"selected":""} onClick={()=>setCashDirection("in")}>Kirim</button><button type="button" className={cashDirection==="out"?"selected":""} onClick={()=>setCashDirection("out")}>Chiqim</button></div>
            <label>Miqdor<input required type="number" min="0.01" step="0.01" value={cashAmount} onChange={e=>setCashAmount(e.target.value)} placeholder="100000" /></label>
            <label>Izoh / kategoriya<input required value={cashCategory} onChange={e=>setCashCategory(e.target.value)} /></label>
            <button className="primary" disabled={busy}>Amaliyotni saqlash</button>
          </form>
          {(cash?.currency_totals ?? []).map(t=><div className="cash-line" key={t.currency}><span>{t.currency} qoldiq</span><strong>{currencyMoney(t.balance,t.currency)}</strong></div>)}
          <div className="cash-line"><span>Jami kirim</span><strong>{money(cash?.total_in ?? 0)}</strong></div><div className="cash-line"><span>Jami chiqim</span><strong>{money(cash?.total_out ?? 0)}</strong></div>
        </div>}
        {canUseCash(session.role) && <div className="panel" data-module="cash">
          <p className="eyebrow">KASSA JURNALI</p><h2>Oxirgi kirim-chiqimlar</h2>
          <div className="history-list">{cashEntries.length===0?<p className="empty">Kassa yozuvlari mavjud emas.</p>:cashEntries.slice(0,12).map(entry=><div className="history-row" key={entry.id}><span>{entry.category} · {entry.currency}</span><b className={entry.direction==="in"?"payment":"debt"}>{entry.direction==="in"?"+":"−"} {currencyMoney(entry.amount,entry.currency)}</b></div>)}</div>
        </div>}
        {session.role === "owner" && <div className="panel" data-module="sms">
          <p className="eyebrow">SMS NAZORATI</p><h2>Asosiy telefon va SMS navbati</h2>
          <div className="cash-line"><span>Asosiy telefon</span><strong>{smsGatewayActive === null ? "Tekshirilmoqda" : smsGatewayActive ? "Ulangan" : "Ulanmagan"}</strong></div>
          <div className="cash-line"><span>Navbatdagi / jarayondagi</span><strong>{smsOutbox.filter(x=>x.status==="queued" || x.status==="processing").length}</strong></div>
          <div className="cash-line"><span>Yuborilgan</span><strong>{smsOutbox.filter(x=>x.status==="sent").length}</strong></div>
          <div className="history-list">{smsOutbox.length === 0 ? <p className="empty">SMS tarixi hozircha bo‘sh.</p> : smsOutbox.slice(0,12).map(item=><div className="history-row" key={item.id}>
            <div><strong>{item.phone} · {item.status==="sent"?"Yuborildi":item.status==="failed"?"Xatolik":item.status==="processing"?"Jarayonda":"Navbatda"}</strong><small>{item.message}</small>{item.last_error && <small className="error">{item.last_error}</small>}</div>
            {(item.status==="failed" || (item.status==="processing" && item.locked_at !== null && Date.now() - Date.parse(item.locked_at) > 5 * 60 * 1000)) && <button className="mini-button" disabled={busy} onClick={()=>retrySms(item.id)}>Qayta yuborish</button>}
          </div>)}</div>
          <button className="ghost" disabled={busy} onClick={()=>loadDashboard(session)}>SMS holatini yangilash</button>
        </div>}
        {canManage(session.role) && <div className="panel" data-module="team">
          <p className="eyebrow">JAMOA</p><h2>Xodimlar boshqaruvi</h2>
          <form className="stack" onSubmit={addMember}>
            <label>F.I.Sh<input required minLength={2} value={memberName} onChange={e=>setMemberName(e.target.value)} placeholder="Xodim ismi" /></label>
            <label>Telefon<input required value={memberPhone} onChange={e=>setMemberPhone(e.target.value)} placeholder="+998..." /></label>
            <label>Vaqtinchalik parol<input required type="password" minLength={10} value={memberPassword} onChange={e=>setMemberPassword(e.target.value)} placeholder="Kamida 10 belgi" /></label>
            <label>Lavozim<select value={memberRole} onChange={e=>setMemberRole(e.target.value)}><option value="cashier">Kassir</option><option value="manager">Menejer</option><option value="employee">Xodim</option></select></label>
            <p className="muted">Boshlang‘ich ruxsatlar (ixtiyoriy):</p>
            <div className="permission-grid">{permissionOptions.map(([key,label])=><label className="permission-option" key={key}><input type="checkbox" checked={memberPermissions[key]===true} onChange={e=>setMemberPermissions(v=>({...v,[key]:e.target.checked}))} />{label}</label>)}</div>
            <button className="primary" disabled={busy}>Xodim qo‘shish</button>
          </form>
          <div className="client-list">{members.length===0?<p className="empty">Xodimlar topilmadi.</p>:members.map(member=><div className="client-entry" key={member.id}>
            <div className="client-row"><div className="client-main"><strong>{member.full_name}</strong><small>{member.phone} · {member.role} · {member.is_blocked?"Bloklangan":"Faol"}</small></div></div>
            <div className="client-actions"><button className="mini-button" onClick={()=>selectMemberForPermissions(member)}>Ruxsatlar</button><button className="mini-button danger" disabled={busy || member.role==="owner"} onClick={()=>toggleMemberBlock(member)}>{member.is_blocked?"Faollashtirish":"Bloklash"}</button></div>
          </div>)}</div>
          {selectedMemberId && <div className="permission-editor"><strong>Xodim ruxsatlari</strong><div className="permission-grid">{permissionOptions.map(([key,label])=><label className="permission-option" key={key}><input type="checkbox" checked={memberPermissions[key]===true} onChange={e=>setMemberPermissions(v=>({...v,[key]:e.target.checked}))} />{label}</label>)}</div><button className="primary" disabled={busy} onClick={saveMemberPermissions}>Ruxsatlarni saqlash</button></div>}
        </div>}
        {canManage(session.role) && <div className="panel" data-module="stock">
          <p className="eyebrow">OMBOR</p><h2>Mahsulotlar</h2>
          <form className="stack" onSubmit={addProduct}>
            <label>Mahsulot nomi<input required minLength={2} value={productName} onChange={e=>setProductName(e.target.value)} placeholder="Masalan: Un 1 kg" /></label>
            <label>SKU / kod<input value={productSku} onChange={e=>setProductSku(e.target.value)} placeholder="Ixtiyoriy kod" /></label>
            <label>Shtrix-kod<input value={productBarcode} onChange={e=>setProductBarcode(e.target.value)} placeholder="EAN / UPC / skaner kodi" /></label>
            <div className="inline-form"><label>Birlik<input value={productUnit} onChange={e=>setProductUnit(e.target.value)} /></label><label>Boshlang‘ich miqdor<input type="number" min="0" step="0.001" value={productQuantity} onChange={e=>setProductQuantity(e.target.value)} /></label></div>
            <label>Sotuv narxi<input type="number" min="0" step="0.01" value={productPrice} onChange={e=>setProductPrice(e.target.value)} /></label>
            <button className="primary" disabled={busy}>Mahsulot qo‘shish</button>
          </form>
          <div className="client-list">{products.length===0?<p className="empty">Omborda mahsulot yo‘q.</p>:products.map(product=><div className="client-entry" key={product.id}>
            <div className="client-main"><strong>{product.name}</strong><small>{product.sku || "Kod yo‘q"} · {product.sale_price} so‘m</small><div className="client-balances"><span>Qoldiq: <b>{product.quantity} {product.unit}</b></span></div></div>
            <div className="inline-form"><input type="number" step="0.001" value={stockDelta[product.id] || ""} onChange={e=>setStockDelta(v=>({...v,[product.id]:e.target.value}))} placeholder="+/- miqdor" /><input value={stockReason[product.id] || ""} onChange={e=>setStockReason(v=>({...v,[product.id]:e.target.value}))} placeholder="O‘zgartirish sababi" /><button className="mini-button" disabled={busy} onClick={()=>adjustProduct(product)}>Yangilash</button></div>
          </div>)}</div>
        </div>}
      </div>
    </section>
    <footer>QarzFy V25 · Hisoblar do‘kon ma’lumotlari bilan ajratilgan.</footer>
  </main>;
}

function Metric({label,value,detail}:{label:string;value:string;detail:string}) {
  return <article className="metric"><span>{label}</span><strong>{value}</strong><small>{detail}</small></article>;
}