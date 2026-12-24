"use client";

// JWT session: keeps BOTH the access and refresh tokens (the "session") in
// localStorage so it survives reloads, and exposes them so callers can silently
// refresh the short-lived access token when it expires.
import { createContext, useContext, useEffect, useState } from "react";

export interface Session {
  access: string;
  refresh: string;
}

interface AuthState {
  session: Session | null;
  token: string | null; // convenience: session?.access
  ready: boolean;
  setSession: (s: Session | null) => void;
  logout: () => void;
}

const AuthContext = createContext<AuthState>({
  session: null,
  token: null,
  ready: false,
  setSession: () => {},
  logout: () => {},
});

const KEY = "hiro_session";
const LEGACY_KEY = "hiro_token"; // also mirrored so the /brain view deep-link works

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [session, setSessionState] = useState<Session | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(KEY);
      if (raw) setSessionState(JSON.parse(raw));
    } catch {}
    setReady(true);
  }, []);

  const setSession = (s: Session | null) => {
    if (s) {
      localStorage.setItem(KEY, JSON.stringify(s));
      localStorage.setItem(LEGACY_KEY, s.access);
    } else {
      localStorage.removeItem(KEY);
      localStorage.removeItem(LEGACY_KEY);
    }
    setSessionState(s);
  };

  return (
    <AuthContext.Provider
      value={{
        session,
        token: session?.access ?? null,
        ready,
        setSession,
        logout: () => setSession(null),
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);
