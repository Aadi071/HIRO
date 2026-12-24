# HIRO Web (Next.js frontend)

A real chat UI for HIRO — auth, conversation sidebar, live token/step streaming,
and the "Teach HIRO" feedback button — talking to the FastAPI backend.

## Prerequisites
The HIRO backend must be running (API + worker + Postgres/Redis + Ollama):

```bash
# from ../ (the agent/ folder)
docker compose up -d
alembic upgrade head
python -m src.worker      # terminal A
python -m src.api         # terminal B  (http://localhost:8000)
```

## Run the frontend

```bash
cd web
npm install
cp .env.local.example .env.local     # points at http://localhost:8000
npm run dev                          # http://localhost:3000
```

Open http://localhost:3000, sign up, create a conversation, and chat. Tool calls
and memory events stream in live; click 👎 **Teach HIRO** on an answer to give a
correction that becomes a lesson.

## Structure
- `lib/api.ts` — typed API client (+ the SSE stream URL with the token as a query param)
- `lib/auth.tsx` — token context (localStorage)
- `app/login/page.tsx` — signup / login
- `app/chat/page.tsx` — sidebar + streaming thread + composer + teach button

The API has permissive CORS in dev, so `localhost:3000 → localhost:8000` works out of the box.
