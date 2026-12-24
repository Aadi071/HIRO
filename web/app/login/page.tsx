"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function LoginPage() {
  const { setSession } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(kind: "login" | "signup") {
    setBusy(true);
    setError("");
    try {
      const res =
        kind === "signup" ? await api.signup(email, password) : await api.login(email, password);
      setSession({ access: res.access_token, refresh: res.refresh_token });
      router.replace("/chat");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto mt-28 max-w-sm px-6">
      <div className="mb-6 flex items-center gap-3">
        <div className="h-9 w-9 rounded-full bg-[radial-gradient(circle_at_35%_30%,#c084fc,#7c3aed_60%,#4c1d95)] shadow-[0_0_22px_#a855f7aa]" />
        <div>
          <h1 className="text-xl font-bold tracking-tight">
            HIRO <span className="text-violet-400">· Second Brain</span>
          </h1>
          <p className="text-xs text-stone-400">Sign in to your local agent.</p>
        </div>
      </div>

      <div className="anim-pop space-y-3 rounded-2xl border border-white/10 bg-white/[0.03] p-5 shadow-2xl shadow-black/40 backdrop-blur-sm">
        <input
          className="w-full rounded-lg border border-white/15 bg-black/30 px-3 py-2.5 text-sm text-stone-100 outline-none focus:border-violet-500"
          placeholder="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <input
          className="w-full rounded-lg border border-white/15 bg-black/30 px-3 py-2.5 text-sm text-stone-100 outline-none focus:border-violet-500"
          placeholder="password (8+ characters)"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && submit("login")}
        />
        {error && <p className="text-sm text-red-400">{error}</p>}
        <div className="flex gap-2 pt-1">
          <button
            disabled={busy}
            onClick={() => submit("signup")}
            className="press rounded-lg bg-gradient-to-b from-violet-500 to-violet-700 px-4 py-2.5 text-sm font-medium text-white shadow-lg shadow-violet-900/40 disabled:opacity-50"
          >
            Sign up
          </button>
          <button
            disabled={busy}
            onClick={() => submit("login")}
            className="press rounded-lg border border-white/15 bg-white/[0.04] px-4 py-2.5 text-sm font-medium text-stone-100 disabled:opacity-50"
          >
            Log in
          </button>
        </div>
      </div>
    </main>
  );
}
