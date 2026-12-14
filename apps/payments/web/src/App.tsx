import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { Account, ApiError, api, FxRates, money, Quote, toCents, Transaction } from "./api";

export default function App() {
  // The login token lives only in memory: refreshing the page signs you out (nothing stored in the browser).
  const [token, setToken] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  return (
    <div className="page">
      <header className="topbar">
        <div className="brand">
          <span className="logo">★</span> Northstar Bank
        </div>
        <span className="badge">Demo · synthetic data only</span>
        {token && (
          <button className="link" onClick={() => setToken(null)}>
            Sign out
          </button>
        )}
      </header>
      {token ? (
        <Dashboard
          token={token}
          onExpired={() => {
            setToken(null);
            setNotice("Your session expired. Please sign in again.");
          }}
        />
      ) : (
        <Login
          notice={notice}
          onSignedIn={(t) => {
            setNotice(null);
            setToken(t);
          }}
        />
      )}
    </div>
  );
}

function Login({ notice, onSignedIn }: { notice: string | null; onSignedIn: (token: string) => void }) {
  const [email, setEmail] = useState("customer0001@northstar.test");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { data } = await api.login(email, password);
      onSignedIn(data.access_token);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Can't reach the bank right now. Is the API running?");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="center">
      <form className="card narrow" onSubmit={submit}>
        <h1>Sign in</h1>
        {notice && <p className="info">{notice}</p>}
        <label>
          Email
          <input value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
          />
        </label>
        {error && <p className="error">{error}</p>}
        <button className="primary" disabled={busy || !password}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
        <p className="hint">
          Demo customers: <code>customer0001@northstar.test</code> to <code>customer0300@northstar.test</code>.
          Every fourth customer (0004, 0008, …) holds a USD account; the rest hold CAD.
        </p>
      </form>
    </main>
  );
}

function Dashboard({ token, onExpired }: { token: string; onExpired: () => void }) {
  const [account, setAccount] = useState<Account | null>(null);
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [error, setError] = useState<string | null>(null);

  const handleError = useCallback(
    (e: unknown) => {
      if (e instanceof ApiError && e.status === 401) onExpired();
      else setError(e instanceof ApiError ? e.message : "Can't reach the bank right now.");
    },
    [onExpired],
  );

  const load = useCallback(async () => {
    try {
      const [a, t] = await Promise.all([api.account(token), api.transactions(token)]);
      setAccount(a.data);
      setTransactions(t.data);
      setError(null);
    } catch (e) {
      handleError(e);
    }
  }, [token, handleError]);

  useEffect(() => {
    load();
  }, [load]);

  // While any payment is still pending, check again every 5 seconds so you can watch it complete.
  const anyPending = transactions.some((t) => t.payment_status === "pending" || t.payment_status === "processing");
  useEffect(() => {
    if (!anyPending) return;
    const id = setInterval(load, 5000);
    return () => clearInterval(id);
  }, [anyPending, load]);

  return (
    <main className="grid">
      <section className="card balance">
        <h2>Your account</h2>
        {account ? (
          <>
            <p className="muted">Account number {account.account_number}</p>
            <p className="amount">{money(account.balance_cents, account.currency)}</p>
            <p className="muted">Available balance</p>
          </>
        ) : (
          <p className="muted">Loading…</p>
        )}
        {error && <p className="error">{error}</p>}
      </section>

      <SendMoney token={token} currency={account?.currency ?? "CAD"} onSent={load} onError={handleError} />

      <ExchangeRates token={token} />

      <section className="card wide">
        <div className="row">
          <h2>Recent activity</h2>
          <button className="link" onClick={load}>
            Refresh
          </button>
        </div>
        {transactions.length === 0 ? (
          <p className="muted">No payments yet.</p>
        ) : (
          <ul className="activity">
            {transactions.map((t) => (
              <li key={`${t.payment_id}-${t.direction}`}>
                <div>
                  <strong>{t.direction === "debit" ? "Sent to" : "Received from"}</strong>{" "}
                  {t.counterparty_account_number}
                  <div className="muted small">{new Date(t.created_at + "Z").toLocaleString()}</div>
                </div>
                <div className="right">
                  <span className={t.direction === "debit" ? "out" : "in"}>
                    {t.direction === "debit" ? "−" : "+"}
                    {money(t.amount_cents, t.currency)}
                  </span>
                  <span className={`status ${t.payment_status}`}>{t.payment_status}</span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </main>
  );
}

function ExchangeRates({ token }: { token: string }) {
  const [rates, setRates] = useState<FxRates | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [amount, setAmount] = useState("1000");
  const [target, setTarget] = useState("USD");

  useEffect(() => {
    api
      .rates(token)
      .then(({ data }) => {
        setRates(data);
        setProblem(null);
      })
      .catch((e) => setProblem(e instanceof ApiError ? e.message : "Exchange rates are unavailable right now."));
  }, [token]);

  const selected = rates?.rates.find((r) => r.currency === target) ?? rates?.rates[0];
  const cents = toCents(amount);
  const converted = selected && cents !== null ? (cents / 100) * Number(selected.rate) : null;

  return (
    <section className="card wide">
      <div className="row">
        <h2>Today's exchange rates</h2>
        <span className="badge">Markets team · synthetic rates</span>
      </div>
      {problem && <p className="error">{problem} Payments in your own currency still work.</p>}
      {!rates && !problem && <p className="muted">Loading…</p>}
      {rates && (
        <div className="fx">
          <table className="rates">
            <tbody>
              {rates.rates.map((r) => (
                <tr key={r.currency}>
                  <td>1 {rates.base}</td>
                  <td>=</td>
                  <td className="num">
                    {Number(r.rate).toFixed(4)} {r.currency}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="converter">
            <label>
              You send ({rates.base})
              <input value={amount} inputMode="decimal" onChange={(e) => setAmount(e.target.value)} />
            </label>
            <label>
              They receive
              <select value={selected?.currency} onChange={(e) => setTarget(e.target.value)}>
                {rates.rates.map((r) => (
                  <option key={r.currency}>{r.currency}</option>
                ))}
              </select>
            </label>
            <p className="amount small-amount">
              {converted === null || !selected
                ? "—"
                : converted.toLocaleString("en-CA", { style: "currency", currency: selected.currency })}
            </p>
            <p className="hint">Indicative. The rate is fixed when you send a payment.</p>
          </div>
        </div>
      )}
    </section>
  );
}

function SendMoney({
  token,
  currency,
  onSent,
  onError,
}: {
  token: string;
  currency: string;
  onSent: () => void;
  onError: (e: unknown) => void;
}) {
  const [to, setTo] = useState("");
  const [amount, setAmount] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // One key per "Send" action. Kept if the request fails, so retrying the SAME payment can't charge twice.
  const keyRef = useRef<string | null>(null);

  const [quote, setQuote] = useState<Quote | null>(null);
  const [quoteProblem, setQuoteProblem] = useState<string | null>(null);

  const cents = toCents(amount);
  const ready = to.trim().length > 0 && cents !== null && !busy;

  // Live preview of what the recipient receives, once the details stop changing for a moment.
  useEffect(() => {
    setQuote(null);
    setQuoteProblem(null);
    const recipient = to.trim();
    if (!recipient || cents === null) return;
    const id = setTimeout(() => {
      api
        .quote(token, recipient, cents)
        .then(({ data }) => setQuote(data))
        .catch((e) => {
          if (e instanceof ApiError && e.status !== 401) setQuoteProblem(e.message);
        });
    }, 400);
    return () => clearTimeout(id);
  }, [token, to, cents]);

  function edited(update: () => void) {
    keyRef.current = null; // different details = a different payment = a new key
    setMessage(null);
    setProblem(null);
    update();
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    if (!ready || cents === null) return;
    keyRef.current ??= crypto.randomUUID();
    setBusy(true);
    setProblem(null);
    try {
      const { data } = await api.pay(token, keyRef.current, to.trim(), cents);
      const received =
        data.receive_currency === data.currency
          ? ""
          : ` (they receive ${money(data.receive_amount_cents, data.receive_currency)} at ${data.fx_rate})`;
      setMessage(
        `${money(data.amount_cents, data.currency)} to ${data.to_account_number}${received} is ${data.status}.`,
      );
      keyRef.current = null;
      setTo("");
      setAmount("");
      onSent();
    } catch (e) {
      if (e instanceof ApiError && e.status !== 401) setProblem(e.message);
      else onError(e);
    } finally {
      setBusy(false);
    }
  }

  // Demo of guard #1: fire the SAME request twice at once, as a double-click or network retry would.
  async function sendTwice() {
    if (!ready || cents === null) return;
    const key = crypto.randomUUID();
    setBusy(true);
    setProblem(null);
    const results = await Promise.allSettled([
      api.pay(token, key, to.trim(), cents),
      api.pay(token, key, to.trim(), cents),
    ]);
    setBusy(false);
    const ok = results.filter((r) => r.status === "fulfilled");
    if (ok.length === 0) {
      const first = results[0];
      if (first.status === "rejected") {
        if (first.reason instanceof ApiError && first.reason.status !== 401) setProblem(first.reason.message);
        else onError(first.reason);
      }
      return;
    }
    const ids = new Set(ok.map((r) => (r as PromiseFulfilledResult<{ data: { payment_id: string } }>).value.data.payment_id));
    setMessage(`Sent the same request twice → ${ids.size} payment created, charged once.`);
    setTo("");
    setAmount("");
    onSent();
  }

  return (
    <form className="card" onSubmit={send}>
      <h2>Send money</h2>
      <label>
        Recipient account number
        <input value={to} placeholder="e.g. NS0000000002" onChange={(e) => edited(() => setTo(e.target.value))} />
      </label>
      <label>
        Amount ({currency})
        <input
          value={amount}
          inputMode="decimal"
          placeholder="250.00"
          onChange={(e) => edited(() => setAmount(e.target.value))}
        />
      </label>
      {amount && cents === null && <p className="error">Enter an amount like 250 or 250.00</p>}
      {quote && quote.rate && (
        <p className="info">
          They receive <strong>{money(quote.receive_amount_cents, quote.receive_currency)}</strong> at 1{" "}
          {quote.send_currency} = {quote.rate} {quote.receive_currency}
        </p>
      )}
      {quote && !quote.rate && (
        <p className="hint">Same currency: they receive {money(quote.receive_amount_cents, quote.receive_currency)}.</p>
      )}
      {quoteProblem && <p className="error">{quoteProblem}</p>}
      {problem && <p className="error">{problem}</p>}
      {message && <p className="success">{message}</p>}
      <button className="primary" disabled={!ready}>
        {busy ? "Sending…" : "Send"}
      </button>
      <button type="button" className="secondary" disabled={!ready} onClick={sendTwice}>
        Demo: double-click (send twice)
      </button>
    </form>
  );
}
