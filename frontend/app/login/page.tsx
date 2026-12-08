"use client";

import Link from "next/link";
import Image from "next/image";
import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { apiRequest } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    const form = new FormData(event.currentTarget);
    try {
      const user = await apiRequest("/auth/login", { method: "POST", body: JSON.stringify({ email: form.get("email"), password: form.get("password") }) }) as { role: "manager" | "trader" };
      router.push(user.role === "trader" ? "/trade" : "/workspace");
    } catch (issue) {
      setError(issue instanceof Error ? issue.message : "Unable to sign in.");
    } finally {
      setBusy(false);
    }
  }

  return <AuthFrame title="Welcome back" subtitle="Sign in to your TradeGuardian account.">
    <form onSubmit={submit} className="auth-form">
      <label>Email address<input name="email" type="email" autoComplete="username" required maxLength={320} /></label>
      <label>Password<input name="password" type="password" autoComplete="current-password" required maxLength={256} /></label>
      {error && <p className="form-error" role="alert">{error}</p>}
      <button className="form-submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}<span>↗</span></button>
    </form>
    <p className="auth-foot">Have an invitation? <Link href="/register-trader">Create a Trader account</Link></p>
  </AuthFrame>;
}

function AuthFrame({ title, subtitle, children }: { title: string; subtitle: string; children: React.ReactNode }) {
  return <main className="auth-shell"><header className="auth-nav"><Link href="/" className="brand auth-brand"><span>TradeGuardian</span></Link><span className="nav-note"><i /> SECURE ACCESS</span></header><section className="auth-card"><div className="auth-logo-wrap"><Image src="/logo.png" alt="TradeGuardian guardian emblem" width={160} height={160} className="auth-logo" priority /><span>TRADEGUARDIAN</span></div><div className="eyebrow"><span className="eyebrow-line" /> ACCOUNT ACCESS</div><h1>{title}</h1><p className="auth-subtitle">{subtitle}</p>{children}<p className="auth-security">Protected with encrypted, server-managed sessions.</p></section><footer className="auth-bottom">ROLE ACCESS IS ENFORCED BY THE API</footer></main>;
}
