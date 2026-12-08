"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { apiRequest } from "@/lib/api";

export default function RegisterTraderPage() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [complete, setComplete] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    const form = new FormData(event.currentTarget);
    try {
      await apiRequest("/auth/register-trader", { method: "POST", body: JSON.stringify({ invitation_token: form.get("invitation_token"), email: form.get("email"), password: form.get("password") }) });
      setComplete(true);
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : "Unable to register.");
    } finally {
      setBusy(false);
    }
  }

  if (complete) return <main className="auth-shell"><header className="auth-nav"><Link href="/" className="brand"><span className="brand-mark">T<span>G</span></span><span>TradeGuardian</span></Link><span className="nav-note"><i /> INVITATION ONLY</span></header><section className="auth-card"><div className="eyebrow"><span className="eyebrow-line" /> REGISTRATION COMPLETE</div><div className="role-badge trader">TRADER</div><h1>Account created.</h1><p className="auth-subtitle">Your Trader account is ready. Sign in to continue.</p><Link className="form-submit auth-continue" href="/login">Continue to sign in <span>↗</span></Link></section><footer className="auth-bottom">TRADER ROLE IS ASSIGNED BY THE SERVER</footer></main>;

  return <main className="auth-shell"><header className="auth-nav"><Link href="/" className="brand"><span className="brand-mark">T<span>G</span></span><span>TradeGuardian</span></Link><span className="nav-note"><i /> INVITATION ONLY</span></header><section className="auth-card"><div className="eyebrow"><span className="eyebrow-line" /> TRADER REGISTRATION</div><h1>Join the workspace</h1><p className="auth-subtitle">Use the one-time invitation from your Manager to create a Trader account.</p>
    <form onSubmit={submit} className="auth-form">
      <label>Invitation token<input name="invitation_token" autoComplete="off" required minLength={32} maxLength={128} /></label>
      <label>Email address<input name="email" type="email" autoComplete="email" required maxLength={320} /></label>
      <label>Password <span className="label-note">12 characters minimum</span><input name="password" type="password" autoComplete="new-password" required minLength={12} maxLength={256} /></label>
      {error && <p className="form-error" role="alert">{error}</p>}
      <button className="form-submit" disabled={busy}>{busy ? "Creating account…" : "Create Trader account"}<span>↗</span></button>
    </form><p className="auth-foot">Already registered? <Link href="/login">Sign in</Link></p><p className="auth-security">This invitation can be used once and expires automatically.</p></section><footer className="auth-bottom">TRADER ROLE IS ASSIGNED BY THE SERVER</footer></main>;
}
