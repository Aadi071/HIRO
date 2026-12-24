"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";

const FEATURES = [
  ["🔒 Fully local", "Runs on Ollama on your machine. Private and free."],
  ["🧠 Remembers you", "Tiered memory and a living concept graph."],
  ["✨ Self-propelled", "Gets curious, learns and consolidates on its own."],
  ["📚 Your knowledge", "Upload docs; grounded answers with citations."],
];

export default function Home() {
  const { token, ready } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (ready && token) router.replace("/chat");
  }, [ready, token, router]);

  return (
    <main className="mx-auto flex min-h-screen max-w-4xl flex-col items-center justify-center px-6 text-center">
      <img src="/hiro-logo.svg" alt="HIRO" className="anim-pop h-24 w-24 drop-shadow-[0_0_34px_rgba(168,85,247,0.55)]" />
      <h1 className="anim-msg mt-4 text-5xl font-extrabold tracking-tight">
        HI<span className="bg-gradient-to-r from-violet-300 to-cyan-300 bg-clip-text text-transparent">RO</span>
      </h1>
      <p className="anim-msg mt-2 text-lg text-stone-200">Your private second brain that learns on its own.</p>
      <p className="anim-msg mt-2 max-w-xl text-sm leading-relaxed text-stone-400">
        A local AI agent that runs entirely on your machine. It remembers you, gets curious and studies on its own,
        consolidates its memory like sleep, and grounds answers in your own documents. No cloud.
      </p>
      <button
        onClick={() => router.push("/login")}
        className="press anim-msg mt-7 rounded-xl bg-gradient-to-b from-violet-500 to-violet-700 px-8 py-3.5 text-sm font-medium text-white shadow-lg shadow-violet-900/40"
      >
        Launch HIRO →
      </button>
      <div className="mt-11 grid w-full grid-cols-2 gap-3 md:grid-cols-4">
        {FEATURES.map(([t, d]) => (
          <div key={t} className="rounded-2xl border border-white/10 bg-white/[0.03] p-4 text-left">
            <b className="block text-[13px]">{t}</b>
            <p className="mt-1 text-xs leading-snug text-stone-400">{d}</p>
          </div>
        ))}
      </div>
    </main>
  );
}
