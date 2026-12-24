// Typed client for the HIRO API. All calls take the access token explicitly so
// this stays a thin, stateless helper.
export const API_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export interface Conversation {
  id: string;
  title: string;
  updated_at: string;
}

export interface Message {
  id: string;
  role: string;
  content: string;
  created_at: string;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function req<T>(path: string, token: string | null, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new ApiError(res.status, detail.detail || `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export interface Tokens {
  access_token: string;
  refresh_token: string;
}

export const api = {
  signup: (email: string, password: string) =>
    req<Tokens>("/auth/signup", null, {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),

  login: (email: string, password: string) =>
    req<Tokens>("/auth/login", null, {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),

  refresh: (refreshToken: string) =>
    req<Tokens>("/auth/refresh", null, {
      method: "POST",
      body: JSON.stringify({ refresh_token: refreshToken }),
    }),

  me: (token: string) => req<{ id: string; email: string }>("/auth/me", token),

  listConversations: (token: string) => req<Conversation[]>("/conversations", token),

  createConversation: (token: string, title: string) =>
    req<Conversation>("/conversations", token, {
      method: "POST",
      body: JSON.stringify({ title }),
    }),

  listMessages: (token: string, convId: string) =>
    req<Message[]>(`/conversations/${convId}/messages`, token),

  sendMessage: (token: string, convId: string, content: string) =>
    req<{ run_id: string }>(`/conversations/${convId}/messages`, token, {
      method: "POST",
      body: JSON.stringify({ content }),
    }),

  feedback: (token: string, convId: string, note: string) =>
    req<{ stored: boolean; lesson: string | null }>(
      `/conversations/${convId}/feedback`,
      token,
      { method: "POST", body: JSON.stringify({ note }) }
    ),

  // EventSource can't set headers, so the token rides as a query param.
  streamUrl: (runId: string, token: string) =>
    `${API_URL}/runs/${runId}/stream?access_token=${encodeURIComponent(token)}`,
};
