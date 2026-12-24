"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError, API_URL, Conversation } from "@/lib/api";
import { useAuth } from "@/lib/auth";

// ---- markdown-lite (bold, inline code, code blocks, links, paragraphs) ----
function esc(s: string) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function fmt(text: string): string {
  const parts = String(text).split("```");
  let out = "";
  parts.forEach((part, i) => {
    if (i % 2 === 1) {
      out += "<pre><code>" + esc(part) + "</code></pre>";
      return;
    }
    let seg = esc(part);
    seg = seg.split("`").map((x, j) => (j % 2 ? "<code>" + x + "</code>" : x)).join("");
    seg = seg.split("**").map((x, j) => (j % 2 ? "<strong>" + x + "</strong>" : x)).join("");
    seg = seg
      .split(" ")
      .map((w) =>
        w.startsWith("http://") || w.startsWith("https://")
          ? `<a href="${w}" target="_blank" rel="noreferrer">${w}</a>`
          : w
      )
      .join(" ");
    seg = seg.split("\n\n").map((p) => "<p>" + p.split("\n").join("<br/>") + "</p>").join("");
    out += seg;
  });
  return out;
}

const STEP_PREFIX: Record<string, string> = {
  tool_call: "→ ",
  tool_result: "← ",
  memory: "◆ ",
  assistant_text: "… ",
  stop: "! ",
};

const STARTERS = [
  ["Reason & compute", "What is 15% of 2,480, then compound it at 8% for 3 years?"],
  ["Search the web", "What are the latest developments in local LLM tooling?"],
  ["Teach me", "Explain Postgres SKIP LOCKED and when to use it."],
  ["Use my notes", "According to my documents, summarize my project."],
];

interface Item {
  id: number;
  role: "user" | "assistant" | "error";
  text: string;
  steps: string[];
  done: boolean;
}
const HIRO_LOGO = "/hiro-logo.svg";

export default function ChatPage() {
  const { token, session, ready, setSession, logout } = useAuth();
  const router = useRouter();

  const [email, setEmail] = useState("");
  const [convs, setConvs] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [toasts, setToasts] = useState<{ id: number; msg: string }[]>([]);
  const idc = useRef(0);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const taRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    if (ready && !token) router.replace("/login");
  }, [ready, token, router]);

  const authed = useCallback(
    async <T,>(fn: (t: string) => Promise<T>): Promise<{ result: T; token: string }> => {
      const t = token!;
      try {
        return { result: await fn(t), token: t };
      } catch (e) {
        if (e instanceof ApiError && e.status === 401 && session?.refresh) {
          try {
            const nt = await api.refresh(session.refresh);
            setSession({ access: nt.access_token, refresh: nt.refresh_token });
            return { result: await fn(nt.access_token), token: nt.access_token };
          } catch {
            logout();
            router.replace("/login");
          }
        }
        throw e;
      }
    },
    [token, session, setSession, logout, router]
  );

  const loadConvs = useCallback(async () => {
    if (!token) return;
    setConvs((await authed((t) => api.listConversations(t))).result);
  }, [token, authed]);

  useEffect(() => {
    if (!token) return;
    loadConvs();
    authed((t) => api.me(t)).then(({ result }) => setEmail(result.email)).catch(() => {});
  }, [token, loadConvs, authed]);

  useEffect(() => bottomRef.current?.scrollIntoView({ behavior: "smooth" }), [items]);

  function toast(msg: string) {
    const id = ++idc.current;
    setToasts((p) => [...p, { id, msg }]);
    setTimeout(() => setToasts((p) => p.filter((t) => t.id !== id)), 4200);
  }
  const push = (role: Item["role"], text: string) => {
    const id = ++idc.current;
    setItems((p) => [...p, { id, role, text, steps: [], done: role !== "assistant" }]);
    return id;
  };
  const patch = (id: number, p: Partial<Item>) =>
    setItems((prev) => prev.map((m) => (m.id === id ? { ...m, ...p } : m)));
  const addStep = (id: number, s: string) =>
    setItems((prev) => prev.map((m) => (m.id === id ? { ...m, steps: [...m.steps, s] } : m)));

  async function openConv(id: string) {
    setActiveId(id);
    const { result } = await authed((t) => api.listMessages(t, id));
    setItems(
      result.map((m) => ({
        id: ++idc.current,
        role: m.role === "user" ? "user" : "assistant",
        text: m.content,
        steps: [],
        done: true,
      }))
    );
  }
  async function newConv() {
    const { result } = await authed((t) => api.createConversation(t, "New chat"));
    await loadConvs();
    setActiveId(result.id);
    setItems([]);
  }

  function grow() {
    const t = taRef.current;
    if (t) {
      t.style.height = "auto";
      t.style.height = Math.min(t.scrollHeight, 180) + "px";
    }
  }

  function send(text?: string) {
    const q = (text ?? input).trim();
    if (!activeId || !q || busy) return;
    setInput("");
    setTimeout(grow, 0);
    push("user", q);
    const aid = push("assistant", "");
    setBusy(true);
    authed((t) => api.sendMessage(t, activeId, q))
      .then(({ result, token: tok }) => {
        const es = new EventSource(api.streamUrl(result.run_id, tok));
        es.onmessage = (ev) => {
          const { type, text: tx } = JSON.parse(ev.data) as { type: string; text: string };
          if (type === "final") {
            patch(aid, { text: tx, done: true });
            es.close();
            setBusy(false);
          } else if (type === "error") {
            patch(aid, { role: "error", text: tx, done: true });
            es.close();
            setBusy(false);
          } else {
            addStep(aid, (STEP_PREFIX[type] || "") + tx);
          }
        };
        es.onerror = () => {
          es.close();
          setBusy(false);
        };
      })
      .catch((e) => {
        patch(aid, { role: "error", text: String(e?.message || e), done: true });
        setBusy(false);
      });
  }

  async function teach() {
    if (!activeId) return;
    const note = window.prompt("What was wrong, or what did you actually want? (optional)") || "";
    const { result } = await authed((t) => api.feedback(t, activeId, note));
    toast(result.stored ? `HIRO learned a lesson: ${result.lesson}` : "No lesson extracted this time.");
  }

  if (!ready || !token) return <main className="p-8 text-stone-500">Loading…</main>;

  return (
    <main className="mx-auto grid h-screen max-w-6xl grid-cols-[264px_1fr]">
      {/* sidebar */}
      <aside className="flex min-h-0 flex-col border-r border-white/10 bg-black/15">
        <div className="flex items-center gap-2 px-4 pb-2 pt-4">
          <img src={HIRO_LOGO} alt="" className="h-7 w-7" />
          <b className="text-sm">
            HI<span className="text-violet-400">RO</span>
          </b>
        </div>
        <button
          onClick={newConv}
          className="press mx-3 mb-2 rounded-xl bg-gradient-to-b from-violet-500 to-violet-700 px-3 py-2.5 text-sm font-medium text-white shadow-lg shadow-violet-900/40"
        >
          + New chat
        </button>
        <div className="flex-1 space-y-1 overflow-y-auto px-2.5">
          {convs.map((c) => (
            <button
              key={c.id}
              onClick={() => openConv(c.id)}
              className={`press block w-full truncate rounded-lg border px-3 py-2 text-left text-[13px] ${
                c.id === activeId
                  ? "border-violet-500/30 bg-violet-500/[0.14] text-white"
                  : "border-transparent text-stone-300 hover:bg-white/5"
              }`}
            >
              {c.title}
            </button>
          ))}
        </div>
        <div className="flex flex-col gap-1.5 border-t border-white/10 p-3">
          {email && <div className="truncate px-0.5 text-[11.5px] text-stone-500">{email}</div>}
          <div className="flex gap-1.5">
            <a
              href={`${API_URL}/brain/view?token=${encodeURIComponent(token)}`}
              target="_blank"
              rel="noreferrer"
              className="press flex-1 rounded-lg border border-white/10 bg-white/[0.03] py-2 text-center text-[12.5px] text-stone-200 hover:border-violet-500"
            >
              🧠 Brain
            </a>
            <button
              onClick={logout}
              className="press flex-1 rounded-lg border border-white/10 bg-white/[0.03] py-2 text-[12.5px] text-stone-300"
            >
              Log out
            </button>
          </div>
        </div>
      </aside>

      {/* main */}
      <section className="flex min-h-0 min-w-0 flex-col">
        <div className="flex items-center gap-2.5 border-b border-white/10 px-6 py-3.5">
          <div className="flex-1 truncate text-sm font-semibold">
            {convs.find((c) => c.id === activeId)?.title || "New chat"}
          </div>
          <div className="rounded-full border border-violet-500/25 bg-violet-500/[0.12] px-2.5 py-1 text-[11px] text-violet-300">
            local
          </div>
        </div>

        <div className="flex-1 overflow-y-auto">
          <div className="mx-auto flex max-w-3xl flex-col gap-4 px-6 pb-2 pt-6">
            {items.length === 0 && (
              <div className="mx-auto mt-[8vh] max-w-2xl text-center">
                <img src={HIRO_LOGO} alt="" className="mx-auto h-14 w-14" />
                <h3 className="mt-3.5 text-[22px] font-semibold">How can I help?</h3>
                <p className="mb-5 text-sm text-stone-400">
                  I run on your machine, remember what matters, and learn on my own.
                </p>
                <div className="grid grid-cols-1 gap-2.5 text-left sm:grid-cols-2">
                  {STARTERS.map(([t, p]) => (
                    <button
                      key={t}
                      onClick={() => send(p)}
                      disabled={!activeId}
                      className="press rounded-2xl border border-white/10 bg-white/[0.03] p-3.5 text-[13px] leading-snug disabled:opacity-50"
                    >
                      <b className="mb-1 block text-[11px] uppercase tracking-wide text-violet-300">{t}</b>
                      {p}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {items.map((it) =>
              it.role === "user" ? (
                <div key={it.id} className="anim-msg flex flex-row-reverse gap-3">
                  <div className="flex h-8 w-8 flex-none items-center justify-center rounded-lg bg-gradient-to-b from-slate-700 to-slate-800 text-xs font-bold text-stone-300">
                    You
                  </div>
                  <div className="max-w-[80%] rounded-2xl bg-violet-600/90 px-3.5 py-2.5 text-sm text-white shadow-lg shadow-violet-900/25">
                    {it.text}
                  </div>
                </div>
              ) : (
                <div key={it.id} className="anim-msg flex gap-3">
                  <img src={HIRO_LOGO} alt="" className="h-8 w-8 flex-none rounded-lg border border-violet-500/30 bg-violet-500/10 p-0.5" />
                  <div className="min-w-0">
                    {it.steps.length > 0 && (
                      <details open={!it.done} className="mb-2 text-xs text-stone-400">
                        <summary className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.03] px-3 py-1">
                          🧠 Reasoning
                        </summary>
                        <div className="mt-2 flex flex-col gap-1">
                          {it.steps.map((s, i) => (
                            <div
                              key={i}
                              className="anim-step overflow-hidden text-ellipsis whitespace-nowrap rounded-lg border border-white/5 bg-white/[0.03] px-2.5 py-1.5 font-mono text-[11.5px] text-cyan-300/80"
                            >
                              {s}
                            </div>
                          ))}
                        </div>
                      </details>
                    )}
                    <div
                      className={
                        it.role === "error"
                          ? "rounded-2xl border border-red-500/30 bg-red-500/10 px-3.5 py-2.5 text-sm text-red-300"
                          : "rounded-2xl border border-white/10 bg-white/[0.05] px-3.5 py-2.5 text-sm leading-relaxed text-stone-100 backdrop-blur-sm"
                      }
                    >
                      {!it.done && !it.text ? (
                        <span className="thinking text-stone-400">
                          Thinking<span /><span /><span />
                        </span>
                      ) : it.role === "error" ? (
                        "Error: " + it.text
                      ) : (
                        <div className="hiro-md" dangerouslySetInnerHTML={{ __html: fmt(it.text) }} />
                      )}
                    </div>
                    {it.done && it.role === "assistant" && (
                      <div className="mt-2 flex gap-3 text-[11.5px] text-stone-500">
                        <button
                          className="hover:text-violet-400"
                          onClick={() => {
                            navigator.clipboard.writeText(it.text);
                            toast("Copied to clipboard.");
                          }}
                        >
                          Copy
                        </button>
                        <button className="hover:text-violet-400" onClick={teach}>
                          👎 Teach
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              )
            )}
            <div ref={bottomRef} />
          </div>
        </div>

        {/* composer */}
        <div className="mx-auto w-full max-w-3xl px-6 pb-5 pt-3">
          <div className="flex items-end gap-2.5 rounded-[18px] border border-white/10 bg-white/[0.03] py-2.5 pl-4 pr-2.5 focus-within:border-violet-500/50">
            <textarea
              ref={taRef}
              rows={1}
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
                grow();
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  send();
                }
              }}
              placeholder="Message HIRO…"
              disabled={!activeId}
              className="max-h-[180px] flex-1 resize-none border-0 bg-transparent py-1 text-sm leading-relaxed outline-none"
            />
            <button
              onClick={() => send()}
              disabled={busy || !activeId}
              className="press flex h-9 w-9 flex-none items-center justify-center rounded-xl bg-gradient-to-b from-violet-500 to-violet-700 text-white disabled:opacity-40"
            >
              ↑
            </button>
          </div>
          <div className="mt-2 text-center text-[11px] text-stone-500 opacity-70">
            HIRO runs locally and learns from every chat · Enter to send, Shift+Enter for a new line.
          </div>
        </div>
      </section>

      {/* toasts */}
      <div className="pointer-events-none fixed bottom-6 left-1/2 flex -translate-x-1/2 flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            className="anim-pop max-w-md rounded-xl border border-white/10 bg-[#140f20]/95 px-4 py-2.5 text-[13px] shadow-2xl shadow-black/50"
          >
            {t.msg}
          </div>
        ))}
      </div>
    </main>
  );
}
