"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, User } from "@/lib/api";

type Execution = {
  execution_id: number;
  direction: "BUY" | "SELL";
  state: "QUEUED" | "EXECUTING" | "EXECUTED" | "PARTIALLY_EXECUTED" | "REJECTED" | "FAILED" | "UNKNOWN";
  created_at: string;
  execution_at: string | null;
  executed_volume: string | null;
  execution_price: string | null;
  mt5_order_ticket: number | null;
  mt5_deal_ticket: number | null;
  broker_retcode: number | null;
  rejection_reason: string | null;
};

export default function ExecutionActivityPage() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    apiRequest("/auth/me").then((value) => {
      const currentUser = value as User;
      if (currentUser.role !== "manager") {
        router.replace("/trade");
        return;
      }
      setUser(currentUser);
    }).catch(() => router.replace("/login"));
  }, [router]);

  useEffect(() => {
    if (!user) return;
    let active = true;
    const refresh = () => {
      apiRequest("/manager/executions").then((value) => {
        if (!active) return;
        setExecutions(value as Execution[]);
        setError("");
      }).catch((issue) => {
        if (!active) return;
        setError(issue instanceof Error ? issue.message : "Could not load execution activity.");
      }).finally(() => {
        if (active) setLoading(false);
      });
    };
    refresh();
    const timer = window.setInterval(refresh, 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, [user]);

  async function signOut() {
    try { await apiRequest("/auth/logout", { method: "POST" }); } finally { router.replace("/login"); }
  }

  if (!user) return <main className="auth-shell"><p className="loading-note">Checking your secure session...</p></main>;

  return <main className="manager-shell">
    <div className="manager-layout">
      <aside className="manager-sidebar" aria-label="Manager navigation">
        <Link href="/workspace" className="brand"><Image src="/logo.png" alt="TradeGuardian" width={38} height={38} className="small-brand-logo" /><span>TradeGuardian</span></Link>
        <span className="sidebar-caption">WORKSPACE</span>
        <nav className="manager-nav">
          <Link href="/workspace" className="manager-nav-link"><span aria-hidden="true">◉</span> Overview</Link>
          <Link href="/workspace#risk-management" className="manager-nav-link"><span aria-hidden="true">◇</span> Risk management</Link>
          <Link href="/workspace/executions" className="manager-nav-link active" aria-current="page"><span aria-hidden="true">↗</span> Execution activity</Link>
        </nav>
        <div className="sidebar-account"><span className="sidebar-avatar" aria-hidden="true">M</span><span><strong>Manager</strong><small>{user.email}</small></span></div>
      </aside>

      <div className="manager-main">
        <header className="manager-header">
          <span className="manager-role">MANAGER WORKSPACE</span>
          <div className="manager-user"><span className="manager-email">{user.email}</span><button className="signout" onClick={signOut}>Sign out</button></div>
        </header>
        <section className="manager-content">
          <div className="manager-title-row">
            <div><div className="eyebrow"><span className="eyebrow-line" /> ACTUAL EXNESS MT5 ORDERS</div><h1>Execution activity</h1><p>Review broker-confirmed fills, rejections, and unresolved orders.</p></div>
            <Link className="execution-activity-back" href="/workspace">Back to overview</Link>
          </div>
          <section className="settings-panel recent-executions-panel" aria-label="Recent actual Exness executions">
            <div className="settings-heading"><div><div className="eyebrow"><span className="eyebrow-line" /> MT5 ORDER HISTORY</div><h2>Recent executions</h2></div><span className="activity-label">Refreshing live</span></div>
            {error && <p className="dashboard-error" role="alert">{error}</p>}
            {executions.length ? <div className="execution-table-wrap"><table className="execution-table">
              <thead><tr><th>Direction</th><th>Volume</th><th>Execution price</th><th>Order / deal</th><th>Status</th><th>Time</th></tr></thead>
              <tbody>{executions.map((execution) => <tr key={execution.execution_id}>
                <td><strong className={execution.direction === "BUY" ? "paper-buy" : "paper-sell"}>{execution.direction}</strong><small>XAUUSD · #{execution.execution_id}</small></td>
                <td className="numeric-value">{execution.executed_volume ? `${execution.executed_volume} lot` : "—"}</td>
                <td className="numeric-value">{execution.execution_price ?? "—"}</td>
                <td className="numeric-value">{execution.mt5_order_ticket ?? "—"}<small>Deal {execution.mt5_deal_ticket ?? "—"}</small></td>
                <td><span className={`execution-state execution-${execution.state.toLowerCase()}`}>{execution.state.replace(/_/g, " ")}</span>
                  {execution.rejection_reason && <small className="execution-reason-cell">{execution.rejection_reason}</small>}
                  {execution.state === "UNKNOWN" && <small className="execution-reason-cell">Unresolved · do not retry</small>}
                  {execution.broker_retcode != null && <small>Broker code {execution.broker_retcode}</small>}
                </td>
                <td>{new Date(execution.execution_at ?? execution.created_at).toLocaleString()}</td>
              </tr>)}</tbody>
            </table></div> : <p className="paper-empty">{loading ? "Loading execution records..." : "No actual Exness execution records yet."}</p>}
          </section>
        </section>
        <footer className="manager-footer">EXNESS MT5 | XAUUSD | EXECUTION OUTCOMES REQUIRE MT5 CONFIRMATION</footer>
      </div>
    </div>
  </main>;
}
