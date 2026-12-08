"use client";

import Link from "next/link";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { apiRequest, User } from "@/lib/api";

type MarketStatus = {
  account_mode?: "DEMO" | "CONTEST" | "REAL" | "UNKNOWN" | null;
  connection_status: "CONNECTED" | "DISCONNECTED";
  quote_status: "LIVE" | "STALE" | "UNAVAILABLE";
  broker_symbol: string | null;
  quote_unavailable_reason: string | null;
  symbol: "XAUUSD";
  bid: string | null;
  ask: string | null;
  reference_price: string | null;
  quote_at: string | null;
  direction: "UP" | "DOWN" | "UNCHANGED" | null;
  trading_enabled: boolean;
  settings_configured: boolean;
  can_submit_intent: boolean;
  unavailable_reason: string | null;
  emergency_stop: boolean;
  account_currency: string | null;
  open_positions: OpenPosition[];
};

type OpenPosition = {
  ticket: string;
  symbol: string;
  direction: "BUY" | "SELL";
  volume: string;
  entry_price: string;
  stop_loss_price: string | null;
  take_profit_price: string | null;
  net_pnl: string;
};

type CloseCommand = {
  command_id: number;
  position_ticket: string;
  action: "CLOSE" | "BREAK_EVEN" | "SET_TP";
  target_profit_usd: string | null;
  state: "QUEUED" | "EXECUTING" | "EXECUTED" | "REJECTED" | "FAILED" | "UNKNOWN";
  rejection_reason: string | null;
};

type Execution = {
  execution_id: number;
  intent_id: number;
  symbol: "XAUUSD";
  direction: "BUY" | "SELL";
  lot_size: string;
  state: "QUEUED" | "EXECUTING" | "EXECUTED" | "PARTIALLY_EXECUTED" | "REJECTED" | "FAILED" | "UNKNOWN";
  created_at: string;
  execution_at: string | null;
  mt5_order_ticket: number | null;
  mt5_deal_ticket: number | null;
  executed_volume: string | null;
  execution_price: string | null;
  stop_loss_price: string | null;
  broker_retcode: number | null;
  rejection_reason: string | null;
};

export default function TradePage() {
  const router = useRouter();
  const [market, setMarket] = useState<MarketStatus | null>(null);
  const [execution, setExecution] = useState<Execution | null>(null);
  const [closeCommand, setCloseCommand] = useState<CloseCommand | null>(null);
  const [closingTicket, setClosingTicket] = useState<string | null>(null);
  const [tpTargets, setTpTargets] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [busyDirection, setBusyDirection] = useState<"BUY" | "SELL" | null>(null);
  const pendingRequestKey = useRef<string | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const executionId = execution?.execution_id;
  const executionState = execution?.state;
  const closeCommandId = closeCommand?.command_id;
  const accountLabel = market?.account_mode === "REAL" ? "REAL" : "DEMO";

  const refresh = useCallback(async () => {
    try {
      const marketResult = await apiRequest("/trader/market-status");
      setMarket(marketResult as MarketStatus);
      setError("");
    } catch (issue) {
      const text = issue instanceof Error ? issue.message : "Unable to load the XAUUSD quote.";
      if (/authentication required/i.test(text)) router.replace("/login");
      else setError(text);
    } finally {
      setLoading(false);
    }
  }, [router]);

  useEffect(() => {
    apiRequest("/auth/me").then((value) => {
      const user = value as User;
      if (user.role === "manager") router.replace("/workspace");
      else void refresh();
    }).catch(() => router.replace("/login"));
  }, [refresh, router]);

  useEffect(() => {
    const timer = window.setInterval(() => void refresh(), 3000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  useEffect(() => {
    if (!executionId || !executionState || !["QUEUED", "EXECUTING", "UNKNOWN"].includes(executionState)) return;
    let active = true;
    const checkExecution = async () => {
      try {
        const current = await apiRequest(`/trader/executions/${executionId}`) as Execution;
        if (!active) return;
        setExecution(current);
        if (current.state === "EXECUTED") {
          setError("");
          setMessage(`EXNESS ${accountLabel} ${current.direction} filled: ${current.executed_volume} lot at ${current.execution_price}. MT5 order ${current.mt5_order_ticket ?? "—"}, deal ${current.mt5_deal_ticket ?? "—"}.`);
          void refresh();
        } else if (current.state === "PARTIALLY_EXECUTED") {
          setError("");
          setMessage(`EXNESS ${accountLabel} ${current.direction} partially filled: ${current.executed_volume} lot at ${current.execution_price}. MT5 order ${current.mt5_order_ticket ?? "—"}, deal ${current.mt5_deal_ticket ?? "—"}.`);
          void refresh();
        } else if (current.state === "REJECTED" || current.state === "FAILED") {
          setError(`Exness ${accountLabel} order ${current.state.toLowerCase()}: ${current.rejection_reason ?? "MT5 did not execute the order."}`);
          setMessage("");
        } else if (current.state === "UNKNOWN") {
          setError(`Exness ${accountLabel} execution outcome is UNKNOWN. MT5 history reconciliation is pending. Do not retry this order.`);
        }
      } catch {
        if (active) setError("Could not refresh this execution status. Do not resubmit; the Manager can check recent execution records.");
      }
    };
    void checkExecution();
    const timer = window.setInterval(() => void checkExecution(), 1500);
    return () => { active = false; window.clearInterval(timer); };
  }, [accountLabel, executionId, executionState, refresh]);

  useEffect(() => {
    if (!closeCommandId || !["QUEUED", "EXECUTING"].includes(closeCommand?.state ?? "")) return;
    let active = true;
    const pollClose = async () => {
      try {
        const current = await apiRequest(`/trader/position-commands/${closeCommandId}`) as CloseCommand;
        if (!active) return;
        setCloseCommand(current);
        if (current.state === "EXECUTED") {
          setMessage(current.action === "BREAK_EVEN"
            ? (current.rejection_reason ?? `Stop-loss moved to entry for MT5 position #${current.position_ticket}.`)
            : current.action === "SET_TP"
              ? `Take-profit set for about $${Number(current.target_profit_usd).toFixed(2)} gross profit on position #${current.position_ticket}.`
              : `Take profit completed for MT5 position #${current.position_ticket}.`);
          setError("");
          void refresh();
        } else if (current.state === "FAILED" || current.state === "REJECTED") {
          setError(`${current.action === "BREAK_EVEN" ? "Break-even failed" : current.action === "SET_TP" ? "Dollar take-profit failed" : "Take profit failed"}: ${current.rejection_reason ?? "MT5 could not complete this position action."}`);
        } else if (current.state === "UNKNOWN") {
          setError(`${current.action === "BREAK_EVEN" ? "Break-even" : "Take-profit"} result is unknown. Check the open position in MT5 before retrying.`);
        }
      } catch {
        if (active) setError("Could not refresh the take-profit result. Check MT5 before retrying.");
      }
    };
    void pollClose();
    const timer = window.setInterval(() => void pollClose(), 1500);
    return () => { active = false; window.clearInterval(timer); };
  }, [closeCommandId, closeCommand?.state, refresh]);

  async function signOut() {
    try { await apiRequest("/auth/logout", { method: "POST" }); } finally { router.replace("/login"); }
  }

  async function submitOrder(direction: "BUY" | "SELL") {
    setBusyDirection(direction);
    setMessage("");
    setError("");
    setExecution(null);
    try {
      const requestKey = pendingRequestKey.current ?? crypto.randomUUID();
      pendingRequestKey.current = requestKey;
      const accepted = await apiRequest("/trader/intents", {
        method: "POST",
        headers: { "Idempotency-Key": requestKey },
        body: JSON.stringify({ symbol: "XAUUSD", direction }),
      }) as Execution;
      pendingRequestKey.current = null;
      setExecution(accepted);
      if (accepted.state === "EXECUTED") {
        setMessage(`EXNESS ${accountLabel} ${direction} filled: ${accepted.executed_volume} lot at ${accepted.execution_price}. MT5 order ${accepted.mt5_order_ticket ?? "—"}, deal ${accepted.mt5_deal_ticket ?? "—"}.`);
      } else if (accepted.state === "PARTIALLY_EXECUTED") {
        setMessage(`EXNESS ${accountLabel} ${direction} partially filled: ${accepted.executed_volume} lot at ${accepted.execution_price}. MT5 order ${accepted.mt5_order_ticket ?? "—"}, deal ${accepted.mt5_deal_ticket ?? "—"}.`);
      } else if (accepted.state === "REJECTED" || accepted.state === "FAILED") {
        setError(`Exness ${accountLabel} order ${accepted.state.toLowerCase()}: ${accepted.rejection_reason ?? "MT5 did not execute the order."}`);
      } else if (accepted.state === "UNKNOWN") {
        setError(`Exness ${accountLabel} execution outcome is UNKNOWN. MT5 history reconciliation is pending. Do not retry this order.`);
      } else {
        setMessage(`Exness ${accountLabel} ${direction} accepted by TradeGuardian. Waiting for an MT5 broker result; this is not a fill confirmation.`);
      }
      await refresh();
    } catch (issue) {
      if (!(issue instanceof TypeError)) pendingRequestKey.current = null;
      setError(issue instanceof Error
        ? `${issue.message} If submission may have reached the server, check execution history and do not resubmit until reconciled.`
        : "Execution result could not be confirmed. Check execution history; do not resubmit until reconciled.");
      await refresh();
    } finally {
      setBusyDirection(null);
    }
  }

  async function takeProfit(position: OpenPosition) {
    setClosingTicket(position.ticket);
    setMessage("");
    setError("");
    try {
      const accepted = await apiRequest(`/trader/positions/${position.ticket}/take-profit`, { method: "POST", body: "{}" }) as CloseCommand;
      setCloseCommand(accepted);
      setMessage(`Take-profit request sent for ${position.symbol} position #${position.ticket}. Waiting for MT5 confirmation.`);
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : "Could not send take-profit request.");
    } finally {
      setClosingTicket(null);
    }
  }

  async function moveToBreakEven(position: OpenPosition) {
    setClosingTicket(position.ticket);
    setMessage("");
    setError("");
    try {
      const accepted = await apiRequest(`/trader/positions/${position.ticket}/break-even`, { method: "POST", body: "{}" }) as CloseCommand;
      setCloseCommand(accepted);
      setMessage(`Break-even request sent for ${position.symbol} position #${position.ticket}. Waiting for MT5 confirmation.`);
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : "Could not send break-even request.");
    } finally {
      setClosingTicket(null);
    }
  }

  async function setDollarTakeProfit(position: OpenPosition) {
    const target = Math.round(Number(tpTargets[position.ticket]) * 100) / 100;
    if (!Number.isFinite(target) || target <= 0) {
      setError("Enter a dollar take-profit amount greater than zero.");
      return;
    }
    if (market?.account_currency !== "USD") {
      setError("Dollar take-profit targets require an MT5 account denominated in USD.");
      return;
    }
    setClosingTicket(position.ticket);
    setMessage("");
    setError("");
    try {
      const accepted = await apiRequest(`/trader/positions/${position.ticket}/set-take-profit`, {
        method: "POST",
        body: JSON.stringify({ target_profit_usd: target.toFixed(2) }),
      }) as CloseCommand;
      setCloseCommand(accepted);
      setMessage(`Dollar take-profit request sent for position #${position.ticket}. Waiting for MT5 confirmation.`);
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : "Could not set the dollar take-profit.");
    } finally {
      setClosingTicket(null);
    }
  }

  const live = market?.quote_status === "LIVE" && market.connection_status === "CONNECTED";
  const canSubmit = Boolean(live && market?.can_submit_intent);
  const executionPending = Boolean(execution && ["QUEUED", "EXECUTING", "UNKNOWN"].includes(execution.state));
  const blockedReason = market?.unavailable_reason;
  const directionGlyph = market?.direction === "UP" ? "↑" : market?.direction === "DOWN" ? "↓" : "·";
  const directionLabel = market?.direction === "UP" ? "RISING" : market?.direction === "DOWN" ? "FALLING" : "NO CHANGE";
  const openPositions = market?.open_positions ?? [];

  return <main className="trader-shell">
    <header className="trader-header">
      <Link href="/trade" className="brand"><Image src="/logo.png" alt="TradeGuardian" width={40} height={40} className="trader-logo" priority /><span>TradeGuardian</span></Link>
      <button className="signout" onClick={signOut}>Sign out</button>
    </header>
    <section className="trader-content" aria-label="Exness XAUUSD trading screen">
      <div className="trader-heading"><div className="eyebrow"><span className="eyebrow-line" /> TRADER WORKSPACE</div><h1>Gold <span>(XAUUSD)</span></h1><p>Live Exness MT5 market quote · {market?.account_mode ?? "account mode unavailable"}</p></div>
      <section className="live-positions live-positions-prominent" aria-label="Open Exness XAUUSD trades">
        <div className="live-positions-heading"><span>OPEN GOLD TRADES</span><strong>{openPositions.length}</strong></div>
        {!openPositions.length ? <p className="no-live-positions">No open XAUUSD trades.</p> : openPositions.map((position) => {
          const pnl = Number(position.net_pnl);
          const commandPending = closeCommand?.position_ticket === position.ticket && ["QUEUED", "EXECUTING", "UNKNOWN"].includes(closeCommand.state);
          return <article className="live-position" key={position.ticket}>
            <div className="live-position-title"><strong>{position.direction} {position.symbol}</strong><span>#{position.ticket}</span></div>
            <div className="live-position-details">
              <div><small>VOLUME</small><strong>{position.volume} lot</strong></div>
              <div><small>ENTRY</small><strong>{Number(position.entry_price).toFixed(2)}</strong></div>
              <div><small>STOP LOSS</small><strong>{position.stop_loss_price ? `$${Number(position.stop_loss_price).toFixed(2)}` : "Not set"}</strong></div>
              <div><small>TAKE PROFIT</small><strong>{position.take_profit_price ? `$${Number(position.take_profit_price).toFixed(2)}` : "Not set"}</strong></div>
              <div><small>NET P/L</small><strong className={pnl >= 0 ? "position-pnl-positive" : "position-pnl-negative"}>{market?.account_currency ?? ""} {pnl >= 0 ? "+" : ""}{pnl.toFixed(2)}</strong></div>
            </div>
            <div className="position-actions">
              <button className="break-even-button" disabled={!live || closingTicket !== null || commandPending} onClick={() => void moveToBreakEven(position)}>
                {((closingTicket === position.ticket && closeCommand?.action === "BREAK_EVEN") || (commandPending && closeCommand?.action === "BREAK_EVEN")) ? "MOVING STOP..." : "BE · MOVE SL TO ENTRY"}
              </button>
              <button className="take-profit-button" disabled={!live || closingTicket !== null || commandPending} onClick={() => void takeProfit(position)}>
                {((closingTicket === position.ticket && closeCommand?.action === "CLOSE") || (commandPending && closeCommand?.action === "CLOSE")) ? "CLOSING..." : "TAKE PROFIT · CLOSE TRADE"}
              </button>
              <div className="dollar-tp-control">
                <label>
                  <span>GROSS PROFIT TARGET · USD</span>
                  <input type="number" min="0.01" max="1000000" step="0.01" inputMode="decimal" placeholder="e.g. 25.00" value={tpTargets[position.ticket] ?? ""} disabled={!live || market?.account_currency !== "USD" || closingTicket !== null || commandPending} onChange={(event) => setTpTargets((previous) => ({ ...previous, [position.ticket]: event.target.value }))} />
                </label>
                <button className="set-tp-button" disabled={!live || market?.account_currency !== "USD" || closingTicket !== null || commandPending || !(Number(tpTargets[position.ticket]) > 0)} onClick={() => void setDollarTakeProfit(position)}>
                  {((closingTicket === position.ticket && closeCommand?.action === "SET_TP") || (commandPending && closeCommand?.action === "SET_TP")) ? "SETTING..." : "SET TP"}
                </button>
              </div>
              <small className="tp-help">USD accounts only · gross target before commission and swap.</small>
            </div>
          </article>;
        })}
      </section>
      <section className="quote-card" aria-live="polite">
        <div className="quote-status-row">
          <span className={`quote-state ${market?.connection_status === "CONNECTED" ? "is-connected" : "is-disconnected"}`}><i />{market?.connection_status ?? (loading ? "CONNECTING" : "DISCONNECTED")}</span>
          <span className={`quote-freshness ${market?.quote_status === "LIVE" ? "is-live" : "is-stale"}`}>{market?.quote_status ?? "UNAVAILABLE"}</span>
        </div>
        <div className="reference-label">MIDPOINT REFERENCE PRICE <span>{market?.broker_symbol ?? "XAUUSD"} · USD / OZ</span></div>
        <div className="reference-price-row">
          <strong className="reference-price">{live && market?.reference_price ? `$${Number(market.reference_price).toFixed(2)}` : "Unavailable"}</strong>
          <span className={`price-direction ${market?.direction === "UP" ? "rising" : market?.direction === "DOWN" ? "falling" : "unchanged"}`} aria-label={directionLabel}>{live ? directionGlyph : "—"}</span>
        </div>
        <div className="quote-direction-label">{live ? directionLabel : "WAITING FOR A FRESH MT5 QUOTE"}</div>
        <div className="bid-ask-row" aria-label="Live XAUUSD bid and ask">
          <div><span>BID</span><strong>{live && market?.bid ? `$${Number(market.bid).toFixed(2)}` : "Unavailable"}</strong></div>
          <div><span>ASK</span><strong>{live && market?.ask ? `$${Number(market.ask).toFixed(2)}` : "Unavailable"}</strong></div>
        </div>
        <p className="quote-time">{live && market?.quote_at ? `MT5 quote · ${new Date(market.quote_at).toLocaleTimeString()}` : (market?.quote_unavailable_reason ?? "Waiting for Exness account data.")}</p>
      </section>

      {blockedReason && <p className="trade-block-reason" role="status">{blockedReason}</p>}
      {error && <p className="trade-error" role="alert">{error}</p>}
      {message && <p className="trade-success" role="status">{message}</p>}
      <p className="demo-order-caption">Actual Exness MT5 market orders · fixed stop: 100 pips ($10 XAUUSD price move)</p>
      <div className="trade-buttons" aria-label="Actual Exness MT5 market orders">
        <button className="trade-button buy-button" aria-label="Buy XAUUSD on the connected Exness account" disabled={!canSubmit || executionPending || busyDirection !== null || loading} onClick={() => void submitOrder("BUY")}>
          {busyDirection === "BUY" || (executionPending && execution?.direction === "BUY") ? "PROCESSING…" : "BUY"}
        </button>
        <button className="trade-button sell-button" aria-label="Sell XAUUSD on the connected Exness account" disabled={!canSubmit || executionPending || busyDirection !== null || loading} onClick={() => void submitOrder("SELL")}>
          {busyDirection === "SELL" || (executionPending && execution?.direction === "SELL") ? "PROCESSING…" : "SELL"}
        </button>
      </div>
      {execution && <article className="trader-execution" aria-live="polite">
        <div><span>EXNESS {accountLabel} EXECUTION #{execution.execution_id}</span><strong className={`execution-state execution-${execution.state.toLowerCase()}`}>{execution.state}</strong></div>
        <p>{execution.state === "UNKNOWN" ? "Outcome unresolved. Do not retry; checking MT5 history." : execution.rejection_reason ?? "Broker-confirmed values appear only after an MT5 fill."}</p>
        <dl><div><dt>FILLED VOLUME</dt><dd>{execution.executed_volume ?? "—"}</dd></div><div><dt>FILL PRICE</dt><dd>{execution.execution_price ?? "—"}</dd></div><div><dt>100-PIP STOP PRICE</dt><dd>{execution.stop_loss_price ?? "Unavailable"}</dd></div><div><dt>ORDER TICKET</dt><dd>{execution.mt5_order_ticket ?? "—"}</dd></div><div><dt>DEAL TICKET</dt><dd>{execution.mt5_deal_ticket ?? "—"}</dd></div></dl>
      </article>}



    </section>
  </main>;
}
