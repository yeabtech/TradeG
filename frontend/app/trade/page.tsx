import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import TraderScreen from "./trader-screen";

export const dynamic = "force-dynamic";

export default async function TradePage() {
  const session = (await cookies()).get("tradeguardian_session");
  if (!session) redirect("/login");

  let role: "manager" | "trader" | null = null;
  const requestHeaders = await headers();
  const forwardedHost = requestHeaders.get("x-forwarded-host") ?? requestHeaders.get("host");
  const forwardedProto = requestHeaders.get("x-forwarded-proto") ?? "https";
  const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL ?? (process.env.VERCEL && forwardedHost
    ? `${forwardedProto}://${forwardedHost}/api`
    : "http://localhost:8000")).replace(/\/$/, "");
  try {
    const response = await fetch(`${apiBase}/auth/me`, {
      headers: { Cookie: `tradeguardian_session=${session.value}` },
      cache: "no-store",
    });
    if (response.ok) {
      const user = await response.json() as { role?: "manager" | "trader" };
      role = user.role ?? null;
    }
  } catch {
    role = null;
  }

  if (!role) redirect("/login");
  if (role === "manager") redirect("/workspace");
  return <TraderScreen />;
}
