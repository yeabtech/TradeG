"use client";

import Link from "next/link";
import Image from "next/image";
import { FormEvent, useEffect, useState } from "react";
import { apiRequest, User } from "@/lib/api";

type Settings = {
  fixed_lot_size: string | number | null;
  maximum_daily_loss: string | number | null;
  maximum_open_positions: number | null;
  trading_enabled: boolean;
  trading_override_until: string | null;
  is_configured: boolean;
};

type MT5Status = {
  connected: boolean;
  account_server: string | null;
  account_currency: string | null;
  account_mode: "DEMO" | "CONTEST" | "REAL" | "UNKNOWN" | null;
  stop_loss_pips: number | null;
  demo_account_confirmed: boolean | null;
  exness_account_confirmed: boolean | null;
  terminal_connected: boolean | null;
  balance: string | null;
  equity: string | null;
  xauusd_available: boolean | null;
  xauusd_symbol: string | null;
  daily_pnl: string | null;
  open_positions_count: number | null;
  broker_trading_day: string | null;
  risk_day_basis: "BROKER_SERVER" | "UTC_FALLBACK" | null;
  risk_data_available: boolean;
  trading_enabled: boolean;
  daily_loss_breached: boolean;
  last_heartbeat_at: string | null;
  execution_bridge_status: "ONLINE" | "OFFLINE";
  last_execution_poll_at: string | null;
  local_development_test: boolean;
};

const blankSettings: Settings = {
  fixed_lot_size: null,
  maximum_daily_loss: null,
  maximum_open_positions: null,
  trading_enabled: false,
  trading_override_until: null,
  is_configured: false,
};

export default function ManagerDashboard({ user, signOut }: { user: User; signOut: () => Promise<void> }) {
  const [settings, setSettings] = useState<Settings>(blankSettings);
  const [mt5Status, setMt5Status] = useState<MT5Status | null>(null);
  const [mt5StatusError, setMt5StatusError] = useState("");
  const [emergencyStop, setEmergencyStop] = useState(true);
  const [lotSize, setLotSize] = useState("");
  const [dailyLoss, setDailyLoss] = useState("");
  const [maxPositions, setMaxPositions] = useState("");
  const [tradingEnabled, setTradingEnabled] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savingStop, setSavingStop] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [confirmStop, setConfirmStop] = useState(false);

  useEffect(() => {
    apiRequest("/manager/settings")
      .then((value) => {
        const loaded = value as Settings;
        setSettings(loaded);
        setLotSize(loaded.fixed_lot_size?.toString() ?? "");
        setDailyLoss(loaded.maximum_daily_loss?.toString() ?? "");
        setMaxPositions(loaded.maximum_open_positions?.toString() ?? "");
        setTradingEnabled(loaded.trading_enabled);
      })
      .catch((issue) => setError(issue instanceof Error ? issue.message : "Could not load settings."))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (!settings.trading_enabled || !settings.trading_override_until) return;
    const expiry = Date.parse(settings.trading_override_until);
    if (!Number.isFinite(expiry)) return;
    const expireOverride = () => {
      setSettings((previous) => ({ ...previous, trading_enabled: false }));
      setTradingEnabled(false);
    };
    const delay = expiry - Date.now();
    if (delay <= 0) {
      expireOverride();
      return;
    }
    const timer = window.setTimeout(expireOverride, delay);
    return () => window.clearTimeout(timer);
  }, [settings.trading_enabled, settings.trading_override_until]);

  useEffect(() => {
    if (!saved) return;
    const timer = window.setTimeout(() => setSaved(false), 3500);
    return () => window.clearTimeout(timer);
  }, [saved]);

  useEffect(() => {
    let active = true;
    const refreshStatus = () => {
      Promise.all([
        apiRequest("/manager/mt5-status"),
        apiRequest("/manager/execution-control"),
      ]).then(([statusValue, controlValue]) => {
        if (!active) return;
        const current = statusValue as MT5Status;
        setMt5Status(current);
        setEmergencyStop((controlValue as { emergency_stop: boolean }).emergency_stop);
        if (current.daily_loss_breached) {
          setSettings((previous) => ({ ...previous, trading_enabled: false }));
          setTradingEnabled(false);
        }
        setMt5StatusError("");
      })
        .catch(() => {
          if (!active) return;
          setMt5StatusError("Could not refresh local MT5 status or execution control.");
        });
    };
    refreshStatus();
    const timer = window.setInterval(refreshStatus, 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);

  async function toggleEmergencyStop() {
    setSavingStop(true);
    setError("");
    try {
      const updated = await apiRequest("/manager/execution-control", {
        method: "PUT",
        body: JSON.stringify({ emergency_stop: !emergencyStop }),
      }) as { emergency_stop: boolean };
      setEmergencyStop(updated.emergency_stop);
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : "Could not change the emergency execution stop.");
    } finally {
      setSavingStop(false);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSaved(false);
    setSaving(true);
    try {
      const updated = await apiRequest("/manager/settings", {
        method: "PUT",
        body: JSON.stringify({
          fixed_lot_size: lotSize,
          maximum_daily_loss: dailyLoss,
          maximum_open_positions: Number(maxPositions),
          trading_enabled: tradingEnabled,
        }),
      }) as Settings;
      setSettings(updated);
      setSaved(true);
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : "Could not save settings.");
    } finally {
      setSaving(false);
    }
  }

  const connected = mt5Status?.connected === true;
  const moneyValue = (value: string | null | undefined) => value == null ? "Unavailable" : `${value} ${mt5Status?.account_currency ?? ""}`.trim();
  const timeValue = mt5Status?.last_heartbeat_at ? new Date(mt5Status.last_heartbeat_at).toLocaleString() : "Unavailable";
  const reported = (value: boolean | null | undefined, yes: string, no: string) => value == null ? "Unavailable" : value ? yes : no;

  return (
    <main className="manager-shell">
      {saved && <div className="settings-saved-toast" role="status" aria-live="polite"><span aria-hidden="true">✓</span> Manager settings saved.</div>}
      <div className="manager-layout">
        <aside className="manager-sidebar" aria-label="Manager navigation">
          <Link href="/workspace" className="brand"><Image src="/logo.png" alt="" width={38} height={38} className="small-brand-logo" /><span>TradeGuardian</span></Link>
          <span className="sidebar-caption">WORKSPACE</span>
          <nav className="manager-nav">
            <a href="#overview" className="manager-nav-link active"><span aria-hidden="true">◫</span> Overview</a>
            <a href="#risk-management" className="manager-nav-link"><span aria-hidden="true">◇</span> Risk management</a>
            <Link href="/workspace/executions" className="manager-nav-link"><span aria-hidden="true">↗</span> Execution activity</Link>
          </nav>
          <div className="sidebar-account"><span className="sidebar-avatar" aria-hidden="true">M</span><span><strong>Manager</strong><small>{user.email}</small></span></div>
        </aside>

        <div className="manager-main">
          <header className="manager-header">
            <span className="manager-role">MANAGER WORKSPACE</span>
            <div className="manager-user"><span className="manager-email">{user.email}</span><button className="signout" onClick={signOut}>Sign out</button></div>
          </header>

          <section className="manager-content">
        <div className="manager-title-row" id="overview"><div><div className="eyebrow"><span className="eyebrow-line" /> ACCOUNT CONTROL</div><h1>Manager Dashboard</h1><p>Monitor account health and manage trading risk.</p></div><span className="environment-tag">EXNESS MT5</span></div>

        <section className="account-status" aria-label="MT5 connection status">
          <div className={`connection-indicator ${connected ? "connected" : "disconnected"}`}><span /> {connected ? "CONNECTED" : "DISCONNECTED"}</div>
          <div className="connection-summary"><h2>{connected ? `Exness ${mt5Status?.account_mode ?? "MT5"} account connected` : "Exness MT5 account not connected"}</h2><p>Only Exness MT5 server groups are accepted. Demo and real account modes are supported.</p>{mt5StatusError && <p className="dashboard-error" role="alert">{mt5StatusError}</p>}</div>
          <div className="heartbeat-time"><span>LAST HEARTBEAT</span><strong>{timeValue}</strong><small>Connection expires after 30 seconds without a heartbeat.</small></div>
        </section>

        <section className="account-metrics" aria-label="Account status overview">
          <article className="account-metric"><span className="metric-icon" aria-hidden="true">◎</span><span>MT5 CONNECTION</span><strong className={connected ? "metric-positive" : "metric-muted"}>{connected ? "Connected" : "Not connected"}</strong><small>{mt5Status?.account_mode ?? "Account mode unavailable"}</small></article>
          <article className="account-metric"><span className="metric-icon" aria-hidden="true">$</span><span>ACCOUNT BALANCE</span><strong>{moneyValue(connected ? mt5Status?.balance : null)}</strong><small>{connected ? `Latest ${mt5Status?.account_mode ?? "MT5"} heartbeat` : "Unavailable while disconnected"}</small></article>
          <article className="account-metric"><span className="metric-icon" aria-hidden="true">⌁</span><span>ACCOUNT EQUITY</span><strong>{moneyValue(connected ? mt5Status?.equity : null)}</strong><small>{connected ? `Latest ${mt5Status?.account_mode ?? "MT5"} heartbeat` : "Unavailable while disconnected"}</small></article>
          <article className="account-metric"><span className="metric-icon" aria-hidden="true">↕</span><span>DAILY P/L</span><strong>{moneyValue(connected && mt5Status?.risk_data_available ? mt5Status.daily_pnl : null)}</strong><small>{connected && mt5Status?.risk_data_available ? `${mt5Status.broker_trading_day ?? "Trading day"} · ${mt5Status.risk_day_basis === "BROKER_SERVER" ? "Broker server day" : "UTC fallback"} · realized + floating` : "Unavailable until fresh risk data arrives"}</small></article>
          <article className="account-metric"><span className="metric-icon" aria-hidden="true">▤</span><span>OPEN POSITIONS</span><strong>{connected && mt5Status?.risk_data_available ? mt5Status.open_positions_count : "Unavailable"}</strong><small>{mt5Status?.risk_data_available ? `Maximum ${settings.maximum_open_positions ?? "not configured"}` : "Waiting for fresh risk data"}</small></article>
          <article className="account-metric"><span className="metric-icon" aria-hidden="true">⌘</span><span>EXECUTION BRIDGE</span><strong className={mt5Status?.execution_bridge_status === "ONLINE" ? "metric-positive" : "metric-muted"}>{mt5Status?.execution_bridge_status === "ONLINE" ? "Online" : "Offline"}</strong><small>{mt5Status?.last_execution_poll_at ? `Last poll ${new Date(mt5Status.last_execution_poll_at).toLocaleTimeString()}` : "No recent EA poll"}</small></article>
        </section>
        {mt5Status?.daily_loss_breached && <p className="dashboard-error" role="alert">Maximum daily loss reached. Trading permission is OFF and close requests are being sent for all open MT5 positions. Pending orders are not canceled.</p>}
        {settings.trading_enabled && connected && !mt5Status?.risk_data_available && <p className="settings-unconfigured" role="status">Risk telemetry is unavailable. New Trader intents are blocked until MT5 reports fresh daily P/L and open-position data.</p>}

        <section className="mt5-details" aria-label="Exness MT5 account details">
          <div><span>ACCOUNT SERVER</span><strong>{mt5Status?.account_server ?? "Unavailable"}</strong></div>
          <div><span>ACCOUNT CURRENCY</span><strong>{mt5Status?.account_currency ?? "Unavailable"}</strong></div>
          <div><span>ACCOUNT MODE</span><strong>{mt5Status?.account_mode ?? "Unavailable"}</strong></div>
          <div><span>TRADE STOP LOSS</span><strong>{mt5Status?.stop_loss_pips != null ? `${mt5Status.stop_loss_pips} pips` : "Unavailable"}</strong></div>
          <div><span>EXNESS GOLD SYMBOL</span><strong>{mt5Status?.xauusd_symbol ?? "Not found"}</strong></div>
          <div><span>EXNESS ACCOUNT</span><strong>{reported(mt5Status?.exness_account_confirmed, "Confirmed", "Not confirmed")}</strong></div>
          <div><span>TERMINAL STATUS</span><strong>{reported(mt5Status?.terminal_connected, "Connected", "Disconnected")}</strong></div>
          <div><span>XAUUSD AVAILABILITY</span><strong>{reported(mt5Status?.xauusd_available, "Available", "Not available")}</strong></div>
          <div><span>OPEN POSITIONS</span><strong>{connected && mt5Status?.risk_data_available ? mt5Status.open_positions_count : "Unavailable"}</strong></div>
        </section>

        <section className="settings-panel execution-control-panel" aria-label="Exness execution controls">
          <div className="settings-heading"><div><div className="eyebrow"><span className="eyebrow-line" /> LOCAL MT5 BRIDGE</div><h2>Execution safety</h2></div><span className={`permission-pill ${emergencyStop ? "permission-off" : "permission-on"}`}><i /> EMERGENCY STOP {emergencyStop ? "ON" : "OFF"}</span></div>
          <p className="settings-intro">The emergency stop blocks new orders and rejects jobs that have not been claimed. An order already sent to MT5 may still fill.</p>
          <Link className="execution-activity-link" href="/workspace/executions">Open execution activity <span aria-hidden="true">→</span></Link>
          <p className="bridge-health">EXECUTION BRIDGE <strong className={mt5Status?.execution_bridge_status === "ONLINE" ? "bridge-online" : "bridge-offline"}>{mt5Status?.execution_bridge_status ?? "OFFLINE"}</strong><span>Last EA poll: {mt5Status?.last_execution_poll_at ? new Date(mt5Status.last_execution_poll_at).toLocaleTimeString() : "Unavailable"}</span></p>
          <div className="trading-permission">
            <div><span className="permission-label">Emergency execution stop</span><span className="field-help">ON blocks execution; OFF permits orders only when Trading is ON and all risk checks pass.</span></div>
            <button type="button" className={`permission-pill ${emergencyStop ? "permission-off" : "permission-on"}`} onClick={() => setConfirmStop(true)} disabled={savingStop}>
              {savingStop ? "UPDATING…" : emergencyStop ? "TURN STOP OFF" : "TURN STOP ON"}
            </button>
          </div>
        </section>



        <section className="settings-panel risk-settings-panel" id="risk-management">
          <div className="settings-heading"><div><div className="eyebrow"><span className="eyebrow-line" /> MANAGER ONLY</div><h2>Risk Management</h2></div><span className={`permission-pill ${settings.trading_enabled && mt5Status?.trading_enabled ? "permission-on" : "permission-off"}`}><i /> TRADING {settings.trading_enabled && mt5Status?.trading_enabled ? "ON" : "OFF"}</span></div>
          <p className="settings-intro">Trading is allowed automatically from 07:30 to 21:00 Africa/Addis_Ababa time. Turning the Manager permission ON also allows trading outside those hours. During scheduled hours, turning this switch OFF does not block trades; use the emergency execution stop to block trading immediately. Risk limits still apply.</p>

          <form onSubmit={save} className="settings-form">
            <div className="settings-fields">
              <label>Fixed Lot Size<span className="field-help">Manager-approved order size · 0.01 to 100.00 lots</span><input type="number" name="fixed_lot_size" min="0.01" max="100" step="0.01" value={lotSize} onChange={(event) => setLotSize(event.target.value)} required disabled={loading || saving} /></label>
              <label>Maximum Daily Loss (USD)<span className="field-help">Trading permission turns off when this limit is reached</span><input type="number" name="maximum_daily_loss" min="0.01" max="1000000" step="0.01" value={dailyLoss} onChange={(event) => setDailyLoss(event.target.value)} required disabled={loading || saving} /></label>
              <label>Maximum Open Positions<span className="field-help">Limit total positions · 1 to 100</span><input type="number" name="maximum_open_positions" min="1" max="100" step="1" value={maxPositions} onChange={(event) => setMaxPositions(event.target.value)} required disabled={loading || saving} /></label>
            </div>

            <div className="trading-permission">
              <div><span className="permission-label">Manager Permission Override</span><span className="field-help">ON allows trading outside the scheduled 07:30–21:00 Africa/Addis_Ababa window and turns OFF automatically when the scheduled window opens at 07:30.</span></div>
              <label className="permission-switch"><span>{tradingEnabled ? "ON" : "OFF"}</span><input type="checkbox" role="switch" aria-label={`Trading permission ${tradingEnabled ? "on" : "off"}`} checked={tradingEnabled} onChange={(event) => setTradingEnabled(event.target.checked)} disabled={loading || saving} /><i /></label>
            </div>

            {error && <p className="dashboard-error" role="alert">{error}</p>}
            {!settings.is_configured && !loading && <p className="settings-unconfigured">Risk values are not configured. Trading permission remains OFF until you save settings.</p>}
            <div className="settings-actions"><button className="form-submit save-settings" disabled={loading || saving}>{loading ? "Loading settings..." : saving ? "Saving..." : "Save settings"}<span>&gt;</span></button><span>Changes are stored on this server.</span></div>
          </form>
        </section>

        <footer className="manager-footer">EXNESS MT5 | XAUUSD | EXECUTION OUTCOMES REQUIRE MT5 CONFIRMATION</footer>
          </section>
        </div>
      </div>
      {confirmStop && <div className="dialog-backdrop" onKeyDown={(event) => { if (event.key === "Escape") setConfirmStop(false); }}>
        <section className="confirmation-dialog" role="alertdialog" aria-modal="true" aria-labelledby="stop-dialog-title" aria-describedby="stop-dialog-description">
          <span className="dialog-icon" aria-hidden="true">!</span>
          <h2 id="stop-dialog-title">{emergencyStop ? "Turn off the emergency stop?" : "Activate the emergency stop?"}</h2>
          <p id="stop-dialog-description">{emergencyStop
            ? mt5Status?.account_mode === "REAL"
              ? "This Exness account is REAL. Turning off the stop and enabling Trading Permission can submit live XAUUSD orders using real funds. Confirm you intend to enable live execution."
              : "New orders on the connected Exness demo account may be submitted if Trading Permission is ON and all risk checks pass. Confirm the account is ready."
            : "This blocks new orders and rejects jobs that have not been claimed. Orders already sent to MT5 may still fill."}</p>
          <div className="dialog-actions">
            <button type="button" className="dialog-cancel" onClick={() => setConfirmStop(false)} disabled={savingStop} autoFocus>Cancel</button>
            <button type="button" className={emergencyStop ? "dialog-confirm danger-action" : "dialog-confirm"} onClick={() => { setConfirmStop(false); void toggleEmergencyStop(); }} disabled={savingStop}>
              {savingStop ? "Updating…" : emergencyStop ? "Turn stop off" : "Turn stop on"}
            </button>
          </div>
        </section>
      </div>}
    </main>
  );
}
