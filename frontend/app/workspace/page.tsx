"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiRequest, User } from "@/lib/api";
import ManagerDashboard from "./manager-dashboard";

export default function WorkspacePage() {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    apiRequest("/auth/me").then((value) => {
      const authenticatedUser = value as User;
      if (authenticatedUser.role === "trader") router.replace("/trade");
      else setUser(authenticatedUser);
    }).catch(() => router.replace("/login"));
  }, [router]);

  async function signOut() {
    try { await apiRequest("/auth/logout", { method: "POST" }); } finally { router.replace("/login"); }
  }

  if (!user) return <main className="auth-shell"><p className="loading-note">Checking your secure session...</p><Link className="back-link" href="/login">Return to sign in</Link></main>;
  if (user.role === "manager") return <ManagerDashboard user={user} signOut={signOut} />;

  return <main className="auth-shell"><p className="loading-note">Opening your Trader screen...</p></main>;
}
