import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import TraderScreen from "./trader-screen";

export const dynamic = "force-dynamic";

export default async function TradePage() {
  const session = (await cookies()).get("tradeguardian_session");
  if (!session) redirect("/login");

  let role: "manager" | "trader" | null = null;
  const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");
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
