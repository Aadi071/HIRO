"""HIRO API — stateless FastAPI service (Phase 2).

Responsibilities: authenticate users, own conversation/message data, enqueue turns
onto Redis, and stream a run's events back to the browser. It never runs the agent
loop itself — that happens in the worker — so any number of API replicas can run
behind a load balancer, and streaming still works because the events live in Redis.

Run:  python -m src.api    (or: uvicorn src.api:app --reload)
Also run a worker:  python -m src.worker
"""
import json
import logging
import time
import uuid

import jwt
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from sqlalchemy import text

from .db.base import engine

logging.basicConfig(
    level=logging.INFO,
    format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}',
)
log = logging.getLogger("hiro.api")

from . import bus, config
from .auth import security
from .auth.service import AuthError, authenticate, signup
from .deps import get_current_user, get_db, rate_limiter
from .db.repositories import (
    CollectionRepository,
    ConversationRepository,
    DocumentRepository,
    MessageRepository,
    UserRepository,
)
from .knowledge.extract import extract_text, source_type_for
from .memory.contradiction import check_contradiction
from .memory.imaginal import encode_diagram, encode_narrative, extract_triples
from .memory.reflection import build_lesson
from .memory.store import get_memory
from .model_router import ModelRouter
from .schemas import (
    CollectionOut,
    ConversationOut,
    CreateCollectionIn,
    CreateConversationIn,
    DocumentOut,
    FeedbackIn,
    FeedbackOut,
    LoginIn,
    MeOut,
    MessageIn,
    MessageOut,
    RefreshIn,
    RunOut,
    SignupIn,
    TeachIn,
    TeachOut,
    TokenOut,
    UploadDocumentIn,
)

app = FastAPI(title="HIRO API")

# Permissive CORS for local dev so a separate frontend (Phase 3) can call the API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Structured access log with timing — one line per request, easy to ship/parse."""
    start = time.monotonic()
    response = await call_next(request)
    dur_ms = int((time.monotonic() - start) * 1000)
    log.info(f"{request.method} {request.url.path} -> {response.status_code} ({dur_ms}ms)")
    return response


# --------------------------- health --------------------------
@app.get("/health")
def health():
    """Liveness: the process is up. Cheap; used by load balancers / k8s."""
    return {"status": "ok"}


@app.get("/config")
def app_config():
    """Front-end config — tells the UI whether login is required."""
    return {"local_mode": config.LOCAL_MODE}


@app.get("/health/ready")
def health_ready():
    """Readiness: dependencies (DB + Redis) are reachable. 503 if not."""
    checks = {"db": False, "redis": False}
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["db"] = True
    except Exception:
        pass
    try:
        checks["redis"] = bool(bus.get_redis().ping())
    except Exception:
        pass
    ok = all(checks.values())
    return JSONResponse(
        {"status": "ok" if ok else "degraded", "checks": checks},
        status_code=200 if ok else 503,
    )


# --------------------------- auth ---------------------------
def _tokens_for(user_id) -> TokenOut:
    return TokenOut(
        access_token=security.create_access_token(user_id),
        refresh_token=security.create_refresh_token(user_id),
    )


@app.post("/auth/signup", response_model=TokenOut)
def auth_signup(body: SignupIn, db=Depends(get_db)):
    try:
        user = signup(db, body.email, body.password)
        db.commit()  # persist before issuing tokens
    except AuthError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    return _tokens_for(user.id)


@app.post("/auth/login", response_model=TokenOut)
def auth_login(body: LoginIn, db=Depends(get_db)):
    try:
        user = authenticate(db, body.email, body.password)
    except AuthError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(e))
    return _tokens_for(user.id)


@app.post("/auth/refresh", response_model=TokenOut)
def auth_refresh(body: RefreshIn, db=Depends(get_db)):
    """Exchange a valid refresh token for a fresh access + refresh pair.

    This is what keeps a session alive: the client silently refreshes when the
    short-lived access token expires, so the user stays logged in.
    """
    try:
        payload = security.decode_token(body.refresh_token)
        if payload.get("type") != "refresh":
            raise jwt.InvalidTokenError("not a refresh token")
        user_id = uuid.UUID(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired refresh token")
    if UserRepository(db).get(user_id) is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
    return _tokens_for(user_id)


@app.get("/auth/me", response_model=MeOut)
def auth_me(user=Depends(get_current_user)):
    return MeOut(id=user.id, email=user.email)


# ----------------------- conversations ----------------------
@app.post("/conversations", response_model=ConversationOut)
def create_conversation(body: CreateConversationIn, user=Depends(get_current_user), db=Depends(get_db)):
    conv = ConversationRepository(db).create(user.id, body.title)
    return ConversationOut(id=conv.id, title=conv.title, updated_at=conv.updated_at)


@app.get("/conversations", response_model=list[ConversationOut])
def list_conversations(user=Depends(get_current_user), db=Depends(get_db)):
    convs = ConversationRepository(db).list_for_user(user.id)
    return [ConversationOut(id=c.id, title=c.title, updated_at=c.updated_at) for c in convs]


@app.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
def list_messages(conversation_id: uuid.UUID, user=Depends(get_current_user), db=Depends(get_db)):
    conv = ConversationRepository(db).get_for_user(conversation_id, user.id)
    if conv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    msgs = MessageRepository(db).list_for_conversation(conversation_id)
    return [
        MessageOut(id=m.id, role=m.role, content=m.content, created_at=m.created_at) for m in msgs
    ]


@app.post("/conversations/{conversation_id}/messages", response_model=RunOut)
def post_message(
    conversation_id: uuid.UUID,
    body: MessageIn,
    user=Depends(rate_limiter("msg", config.RL_MESSAGE_PER_MIN)),
    db=Depends(get_db),
):
    """Persist the user's message, enqueue a turn, and return a run_id to stream."""
    conv = ConversationRepository(db).get_for_user(conversation_id, user.id)
    if conv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")

    MessageRepository(db).add(conversation_id, "user", body.content)
    db.commit()  # commit BEFORE enqueue so the worker sees the new message

    run_id = str(uuid.uuid4())
    r = bus.get_redis()
    bus.set_run_owner(r, run_id, str(user.id))
    bus.enqueue_turn(
        r,
        {"run_id": run_id, "conversation_id": str(conversation_id), "user_id": str(user.id)},
    )
    return RunOut(run_id=run_id)


# ------------------------- knowledge -------------------------
@app.post("/collections", response_model=CollectionOut)
def create_collection(body: CreateCollectionIn, user=Depends(get_current_user), db=Depends(get_db)):
    col = CollectionRepository(db).create(user.id, body.name, body.shared)
    return CollectionOut(id=col.id, name=col.name, shared=col.shared)


@app.get("/collections", response_model=list[CollectionOut])
def list_collections(user=Depends(get_current_user), db=Depends(get_db)):
    cols = CollectionRepository(db).list_for_user(user.id)
    return [CollectionOut(id=c.id, name=c.name, shared=c.shared) for c in cols]


@app.get("/collections/{collection_id}/documents", response_model=list[DocumentOut])
def list_documents(collection_id: uuid.UUID, user=Depends(get_current_user), db=Depends(get_db)):
    col = CollectionRepository(db).get_for_user(collection_id, user.id)
    if col is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Collection not found")
    docs = DocumentRepository(db).list_for_collection(collection_id)
    return [DocumentOut(id=d.id, title=d.title, status=d.status, created_at=d.created_at) for d in docs]


@app.post("/collections/{collection_id}/documents", response_model=DocumentOut)
def upload_document(
    collection_id: uuid.UUID,
    body: UploadDocumentIn,
    user=Depends(rate_limiter("upload", config.RL_UPLOAD_PER_MIN)),
    db=Depends(get_db),
):
    """Store a text document and enqueue it for ingestion (chunk + embed)."""
    col = CollectionRepository(db).get_for_user(collection_id, user.id)
    if col is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Collection not found")
    if not body.text.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Document text is empty")

    doc = DocumentRepository(db).create(collection_id, body.title, body.text, body.source_type)
    db.commit()  # persist before the worker reads it

    bus.enqueue_ingest(
        bus.get_redis(),
        {"document_id": str(doc.id), "collection_id": str(collection_id), "user_id": str(user.id)},
    )
    return DocumentOut(id=doc.id, title=doc.title, status=doc.status, created_at=doc.created_at)


# File upload needs python-multipart. Register the route only if it's installed, so
# the whole API doesn't fail to boot just because this optional dep is missing.
try:
    import multipart  # noqa: F401  (provided by python-multipart)

    _HAS_MULTIPART = True
except Exception:
    _HAS_MULTIPART = False
    log.warning("File upload disabled — run 'pip install python-multipart' to enable it.")

if _HAS_MULTIPART:

    @app.post("/collections/{collection_id}/documents/file", response_model=DocumentOut)
    async def upload_document_file(
        collection_id: uuid.UUID,
        file: UploadFile = File(...),
        user=Depends(rate_limiter("upload", config.RL_UPLOAD_PER_MIN)),
        db=Depends(get_db),
    ):
        """Upload a real file (PDF or text/markdown), extract its text, and ingest it."""
        col = CollectionRepository(db).get_for_user(collection_id, user.id)
        if col is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Collection not found")

        data = await file.read()
        text = extract_text(file.filename, data)
        if not text.strip():
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "No extractable text in file")

        doc = DocumentRepository(db).create(
            collection_id, file.filename or "Untitled", text, source_type_for(file.filename)
        )
        db.commit()
        bus.enqueue_ingest(
            bus.get_redis(),
            {"document_id": str(doc.id), "collection_id": str(collection_id), "user_id": str(user.id)},
        )
        return DocumentOut(id=doc.id, title=doc.title, status=doc.status, created_at=doc.created_at)


# -------------------------- feedback -------------------------
@app.post("/conversations/{conversation_id}/feedback", response_model=FeedbackOut)
def give_feedback(
    conversation_id: uuid.UUID,
    body: FeedbackIn,
    user=Depends(rate_limiter("feedback", config.RL_FEEDBACK_PER_MIN)),
    db=Depends(get_db),
):
    """Flag the last answer as unhelpful; HIRO reflects and stores a lesson.

    This is the 'learn from mistakes' signal: the reflection runs against the last
    user/assistant exchange, and any lesson is saved as a per-user procedural memory
    recalled before similar future tasks.
    """
    conv = ConversationRepository(db).get_for_user(conversation_id, user.id)
    if conv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")

    msgs = MessageRepository(db).list_for_conversation(conversation_id)
    goal = next((m.content for m in reversed(msgs) if m.role == "user"), "")
    answer = next((m.content for m in reversed(msgs) if m.role == "assistant"), "")
    if not goal:
        return FeedbackOut(stored=False, lesson=None)

    note = f" User's note on what they wanted: {body.note}" if body.note else ""
    outcome = f"The user marked this answer unhelpful.{note} The answer was: {answer}"

    client, model = ModelRouter().for_task("heavy")
    lesson = build_lesson(client, model, goal, outcome)
    stored = False
    if lesson:
        mem = get_memory()
        if mem:
            stored = mem.store_lesson(lesson, str(user.id))
    return FeedbackOut(stored=stored, lesson=lesson)


# ---------------------------- brain --------------------------
@app.get("/brain")
def brain(user=Depends(get_current_user), db=Depends(get_db)):
    """A snapshot of everything HIRO has learned and stored for this user."""
    mem = get_memory()
    if mem is None:
        return {"available": False}
    uid = str(user.id)

    collections = []
    for col in CollectionRepository(db).list_for_user(user.id):
        docs = DocumentRepository(db).list_for_collection(col.id)
        collections.append(
            {
                "name": col.name,
                "shared": col.shared,
                "documents": [{"title": d.title, "status": d.status} for d in docs],
            }
        )

    return {
        "available": True,
        "counts": mem.tier_counts(uid),
        "storage": mem.storage_stats(uid),
        "facts": mem.list_by_tier(uid, "semantic"),
        "lessons": mem.list_by_tier(uid, "procedural"),
        "episodes": mem.list_by_tier(uid, "episodic", limit=40),
        "edges": [
            {"src": s, "relation": r, "dst": d, "weight": w}
            for (s, r, d, w) in mem.all_edges(uid)
        ],
        "collections": collections,
    }


@app.post("/brain/teach", response_model=TeachOut)
def brain_teach(
    body: TeachIn,
    user=Depends(rate_limiter("teach", config.RL_MESSAGE_PER_MIN)),
):
    """Curate knowledge directly into HIRO's second brain.

    The 'second-brain method': a note you write becomes a high-importance memory,
    gets a dual-coded analogy, and its concepts are wired into the graph — so the
    web map grows the moment you teach it.
    """
    mem = get_memory()
    if mem is None or not body.text.strip():
        return TeachOut(stored=False)
    uid = str(user.id)
    client, model = ModelRouter().for_task("heavy")

    text = body.text.strip()
    # Contradiction check: does this clash with something HIRO already believes?
    conflict = None
    try:
        near = mem.nearest_fact(mem.embed(text), uid)
        if near and near[1] <= 0.35 and check_contradiction(client, model, text, near[0]):
            conflict = near[0]
    except Exception:
        pass

    narrative = encode_narrative(client, model, text) if config.ENABLE_NARRATIVE else None
    diagram = encode_diagram(client, model, text) if config.ENABLE_NARRATIVE else None
    stored = mem.write(
        text, uid, tier="semantic", importance=2.0, narrative=narrative,
        source="user", confidence=1.0, diagram=diagram,
    )

    edges = 0
    try:
        triples = extract_triples(client, model, body.text)
        if triples:
            edges = mem.add_edges(uid, triples)
    except Exception:
        pass
    return TeachOut(stored=stored, edges=edges, narrative=narrative, conflict=conflict)


@app.post("/brain/learn")
def brain_learn(user=Depends(rate_limiter("learn", 6))):
    """Kick off a self-learning cycle (runs on a worker). HIRO deep-dives topics
    on its own and files what it learns into memory + the concept graph."""
    bus.enqueue_curiosity(
        bus.get_redis(),
        {"user_id": str(user.id), "n": config.LEARN_TOPICS_PER_CYCLE},
    )
    return {"queued": True, "topics": config.LEARN_TOPICS_PER_CYCLE}


@app.get("/brain/journal")
def brain_journal(user=Depends(get_current_user)):
    """The learning journal: what HIRO knows, where it came from, how trusted —
    so you can review and prune what it taught itself."""
    mem = get_memory()
    if mem is None:
        return {"available": False, "items": []}
    return {"available": True, "items": mem.list_for_review(str(user.id))}


@app.delete("/brain/memory/{mem_id}")
def brain_delete_memory(mem_id: int, user=Depends(get_current_user)):
    """Prune a memory the user rejects (quality control for autonomous learning)."""
    mem = get_memory()
    if mem is None:
        return {"deleted": False}
    return {"deleted": mem.delete_memory(mem_id, str(user.id))}


@app.get("/brain/view", response_class=HTMLResponse)
def brain_view() -> str:
    return BRAIN_HTML


# --------------------------- stream --------------------------
@app.get("/runs/{run_id}/stream")
def stream_run(run_id: str, access_token: str = Query(None)):
    """SSE stream of a run's events. EventSource can't send headers, so the access
    token comes as a query param; we verify it and that the caller owns the run.
    In LOCAL_MODE there's no auth, so any run may be streamed."""
    r = bus.get_redis()
    if not config.LOCAL_MODE:
        try:
            payload = security.decode_token(access_token or "")
            user_id = payload["sub"]
        except (jwt.InvalidTokenError, KeyError):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
        owner = bus.get_run_owner(r, run_id)
        if owner is not None and owner != user_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not your run")

    def event_stream():
        import time

        deadline = time.time() + 600  # hard cap: 10 min per run
        while time.time() < deadline:
            # Short blocking reads: a quiet gap (or redis-py's socket-timeout race)
            # returns None, so we send an SSE comment heartbeat and keep waiting
            # instead of ending the stream mid-run.
            event = bus.pop_event(r, run_id, timeout=2)
            if event is None:
                yield ": keepalive\n\n"
                continue
            yield f"data: {json.dumps(event)}\n\n"
            if event.get("type") in ("final", "error"):
                return

    return StreamingResponse(event_stream(), media_type="text/event-stream")


LOGO_SVG = (
    '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg">'
    '<defs><radialGradient id="hg" cx="35%" cy="28%" r="80%">'
    '<stop offset="0%" stop-color="#c9a5ff"/><stop offset="55%" stop-color="#7c3aed"/>'
    '<stop offset="100%" stop-color="#3b0f78"/></radialGradient></defs>'
    '<line x1="32" y1="9" x2="32" y2="20" stroke="#22d3ee" stroke-width="2.5"/>'
    '<circle cx="32" cy="7" r="3.4" fill="#22d3ee"/>'
    '<circle cx="32" cy="34" r="24" fill="url(#hg)"/>'
    '<circle cx="24" cy="32" r="3" fill="#fff"/><circle cx="40" cy="32" r="3" fill="#fff"/></svg>'
)


@app.get("/favicon.svg")
def favicon():
    return Response(LOGO_SVG, media_type="image/svg+xml")


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return TESTER_HTML


TESTER_HTML = """
<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1"><title>HIRO · Second Brain</title>
<link rel=icon type=image/svg+xml href=/favicon.svg>
<style>
 :root{--pur:#a855f7;--pur2:#7c3aed;--cyan:#22d3ee;--ink:#e7e7ef;--dim:#8b8ba7;
   --panel:rgba(255,255,255,.03);--line:rgba(255,255,255,.08);
   --ease-out:cubic-bezier(0.23,1,0.32,1);--dur:220ms;--dur-fast:140ms}
 *{box-sizing:border-box}
 html,body{margin:0;height:100%}
 body{color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;
   background:radial-gradient(1200px 700px at 50% -12%,#1b1530 0%,#0b0910 55%,#070509 100%) fixed;overflow:hidden}
 button{font:inherit;cursor:pointer;border:0;border-radius:10px;color:#fff;
   background:linear-gradient(180deg,var(--pur),var(--pur2));box-shadow:0 4px 16px rgba(124,58,237,.35)}
 button.sec{background:var(--panel);border:1px solid var(--line);color:var(--ink);box-shadow:none}
 button.ghost{background:none;box-shadow:none;color:var(--dim)}
 .press{transition:transform var(--dur-fast) var(--ease-out)} .press:active{transform:scale(.97)}
 input,textarea{font:inherit;color:var(--ink);background:rgba(0,0,0,.28);border:1px solid rgba(255,255,255,.14);
   border-radius:12px;outline:none;transition:border-color var(--dur-fast) var(--ease-out)}
 input:focus,textarea:focus{border-color:var(--pur)}
 ::-webkit-scrollbar{width:9px}::-webkit-scrollbar-thumb{background:rgba(255,255,255,.1);border-radius:99px}
 ::-webkit-scrollbar-thumb:hover{background:rgba(255,255,255,.18)}

 /* ---------- LANDING ---------- */
 #landing{height:100%;overflow:auto;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:6vh 20px}
 .logo{width:92px;height:92px;filter:drop-shadow(0 0 34px rgba(168,85,247,.55))}
 .title{font-size:48px;font-weight:800;letter-spacing:-.02em;margin:16px 0 8px}
 .title span{background:linear-gradient(90deg,#c4b5fd,#67e8f9);-webkit-background-clip:text;background-clip:text;color:transparent}
 .tag{font-size:18px;color:#d7d7e6} .subtag{color:var(--dim);font-size:14px;margin-top:8px;max-width:600px;line-height:1.5}
 .cta{margin-top:26px;font-size:15px;padding:13px 30px;border-radius:12px}
 .feats{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-top:44px;max-width:860px;width:100%}
 @media(max-width:760px){.feats{grid-template-columns:1fr 1fr}}
 .feat{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:15px;text-align:left}
 .feat b{display:block;font-size:13px;margin-bottom:5px} .feat p{margin:0;font-size:12px;color:var(--dim);line-height:1.45}

 /* ---------- AUTH ---------- */
 #auth{height:100%;display:none;flex-direction:column;align-items:center;justify-content:center;padding:20px}
 .authcard{width:100%;max-width:380px;background:var(--panel);border:1px solid var(--line);border-radius:20px;padding:24px;backdrop-filter:blur(8px);box-shadow:0 20px 60px rgba(0,0,0,.45)}
 .authcard h2{margin:0 0 4px;font-size:20px} .authcard .sub{color:var(--dim);font-size:13px;margin-bottom:16px}
 .authcard input{width:100%;padding:11px 14px;margin-bottom:10px}
 .authrow{display:flex;gap:8px;margin-top:4px} .authrow button{flex:1;padding:11px}

 /* ---------- APP ---------- */
 #app{display:none;height:100%;grid-template-columns:264px 1fr}
 #app.on{display:grid}
 .side{border-right:1px solid var(--line);display:flex;flex-direction:column;min-height:0;background:rgba(0,0,0,.15)}
 .side .top{display:flex;align-items:center;gap:9px;padding:16px 16px 10px}
 .side .top .mk{width:26px;height:26px}
 .side .top b{font-size:15px} .side .top b span{color:#a78bfa}
 .newbtn{margin:4px 12px 8px;padding:10px;border-radius:11px;font-size:13.5px;font-weight:500;display:flex;align-items:center;justify-content:center;gap:6px}
 .convs{flex:1;overflow-y:auto;padding:4px 10px;display:flex;flex-direction:column;gap:3px}
 .conv{padding:9px 11px;border-radius:10px;font-size:13px;color:#c3c3d4;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;border:1px solid transparent}
 .conv.active{background:rgba(168,85,247,.14);color:#fff;border-color:rgba(168,85,247,.25)}
 @media(hover:hover) and (pointer:fine){.conv{transition:background var(--dur-fast) var(--ease-out)}.conv:hover{background:rgba(255,255,255,.05)}}
 .side .foot{border-top:1px solid var(--line);padding:10px 12px;display:flex;flex-direction:column;gap:6px}
 .side .foot .who{font-size:11.5px;color:var(--dim);padding:0 2px;overflow:hidden;text-overflow:ellipsis}
 .side .foot .fr{display:flex;gap:6px} .side .foot .fr button{flex:1;padding:8px;font-size:12.5px;border-radius:9px}

 .main{display:flex;flex-direction:column;min-width:0;min-height:0}
 .topbar{display:flex;align-items:center;gap:10px;padding:14px 22px;border-bottom:1px solid var(--line)}
 .topbar .ttl{font-size:14px;font-weight:600;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 .badge{font-size:11px;color:#c4b5fd;background:rgba(168,85,247,.12);border:1px solid rgba(168,85,247,.25);border-radius:99px;padding:3px 10px}
 .scroll{flex:1;overflow-y:auto;min-height:0}
 .thread{max-width:760px;margin:0 auto;padding:24px 22px 8px;display:flex;flex-direction:column;gap:18px}

 .empty{max-width:640px;margin:8vh auto 0;text-align:center;padding:0 20px}
 .empty .mk{width:56px;height:56px;filter:drop-shadow(0 0 22px rgba(168,85,247,.5))}
 .empty h3{font-size:22px;margin:14px 0 6px} .empty p{color:var(--dim);font-size:14px;margin:0 0 22px}
 .starters{display:grid;grid-template-columns:1fr 1fr;gap:10px}
 @media(max-width:620px){.starters{grid-template-columns:1fr}}
 .starter{text-align:left;background:var(--panel);border:1px solid var(--line);color:var(--ink);border-radius:14px;padding:13px 15px;font-size:13px;line-height:1.4;box-shadow:none}
 .starter b{display:block;color:#c4b5fd;font-size:11px;letter-spacing:.04em;text-transform:uppercase;margin-bottom:3px}

 .row{display:flex;gap:12px;animation:rise var(--dur) var(--ease-out) both}
 .row.user{flex-direction:row-reverse}
 .av{width:30px;height:30px;flex:none;border-radius:9px;display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:700}
 .av.hiro{padding:3px;background:rgba(124,58,237,.15);border:1px solid rgba(168,85,247,.3)}
 .av.me{background:linear-gradient(180deg,#334155,#1e293b);color:#cbd5e1}
 .bub{max-width:82%;border-radius:16px;padding:11px 15px;font-size:14.5px;line-height:1.6;overflow-wrap:anywhere}
 .row.user .bub{background:linear-gradient(180deg,rgba(124,58,237,.92),rgba(109,40,217,.92));color:#fff;box-shadow:0 6px 18px rgba(124,58,237,.28)}
 .row.hiro .bub{background:var(--panel);border:1px solid var(--line);backdrop-filter:blur(4px)}
 .row.err .bub{background:rgba(239,68,68,.1);border:1px solid rgba(239,68,68,.3);color:#fca5a5}
 .bub p{margin:0 0 9px} .bub p:last-child{margin:0}
 .bub code{background:rgba(255,255,255,.09);padding:1.5px 5px;border-radius:6px;font-family:ui-monospace,Menlo,monospace;font-size:12.5px}
 .bub pre{background:rgba(0,0,0,.4);border:1px solid var(--line);border-radius:10px;padding:11px 13px;overflow:auto;margin:8px 0}
 .bub pre code{background:none;padding:0;font-size:12.5px;color:#d7e3ff}
 .bub a{color:#7dd3fc}
 .msgtools{display:flex;gap:12px;margin-top:8px}
 .msgtools button{font-size:11.5px;color:var(--dim);padding:0}
 .msgtools button:hover{color:#a78bfa}

 .trace{margin-bottom:8px;font-size:12px;color:var(--dim)}
 .trace summary{cursor:pointer;list-style:none;display:inline-flex;align-items:center;gap:6px;user-select:none;
   background:var(--panel);border:1px solid var(--line);border-radius:99px;padding:5px 12px}
 .trace summary::-webkit-details-marker{display:none}
 .trace .steps{margin-top:8px;display:flex;flex-direction:column;gap:5px;padding-left:2px}
 .trace .st{font-family:ui-monospace,Menlo,monospace;font-size:11.5px;color:rgba(34,211,238,.85);
   background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.05);border-radius:8px;padding:5px 9px;
   animation:fade var(--dur-fast) var(--ease-out) both;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 .thinking{display:inline-flex;align-items:center;gap:2px;color:var(--dim);font-size:12.5px}
 .thinking i{width:5px;height:5px;border-radius:50%;background:currentColor;opacity:.35;margin-left:3px;animation:blink .9s ease-in-out infinite alternate}
 .thinking i:nth-child(2){animation-delay:.15s} .thinking i:nth-child(3){animation-delay:.3s}

 .composer{max-width:760px;margin:0 auto;width:100%;padding:12px 22px 20px}
 .cbox{display:flex;gap:10px;align-items:flex-end;background:var(--panel);border:1px solid var(--line);border-radius:18px;padding:9px 9px 9px 15px;transition:border-color var(--dur-fast) var(--ease-out)}
 .cbox:focus-within{border-color:rgba(168,85,247,.5)}
 .cbox textarea{flex:1;border:0;background:none;resize:none;max-height:180px;padding:6px 0;font-size:14.5px;line-height:1.5}
 .cbox textarea:focus{border:0}
 .sendb{width:38px;height:38px;flex:none;border-radius:12px;display:flex;align-items:center;justify-content:center;font-size:16px}
 .sendb:disabled{opacity:.4}
 .hint{text-align:center;color:var(--dim);font-size:11px;margin-top:8px;opacity:.7}

 #toast{position:fixed;left:50%;bottom:26px;transform:translateX(-50%);display:flex;flex-direction:column;gap:8px;z-index:50;pointer-events:none}
 .toast{background:rgba(20,16,32,.96);border:1px solid var(--line);border-radius:12px;padding:11px 16px;font-size:13px;
   box-shadow:0 12px 40px rgba(0,0,0,.5);animation:pop var(--dur) var(--ease-out) both;max-width:420px}
 .toast b{color:#c4b5fd}

 @keyframes rise{from{opacity:0;transform:translateY(9px)}to{opacity:1;transform:none}}
 @keyframes fade{from{opacity:0}to{opacity:1}}
 @keyframes pop{from{opacity:0;transform:translateY(8px) scale(.98)}to{opacity:1;transform:none}}
 @keyframes blink{to{opacity:1}}
 @media (prefers-reduced-motion:reduce){.row,.trace .st,.toast,.authcard{animation:fade 120ms ease both}.press,.conv,.cbox{transition:none}.thinking i{animation:none;opacity:.5}}
</style></head><body>

<div id=landing>
 <div class=logo><svg viewBox="0 0 64 64" style="width:100%;height:100%" xmlns="http://www.w3.org/2000/svg"><defs><radialGradient id="hg" cx="35%" cy="28%" r="80%"><stop offset="0%" stop-color="#c9a5ff"/><stop offset="55%" stop-color="#7c3aed"/><stop offset="100%" stop-color="#3b0f78"/></radialGradient></defs><line x1="32" y1="9" x2="32" y2="20" stroke="#22d3ee" stroke-width="2.5"/><circle cx="32" cy="7" r="3.4" fill="#22d3ee"/><circle cx="32" cy="34" r="24" fill="url(#hg)"/><circle cx="24" cy="32" r="3" fill="#fff"/><circle cx="40" cy="32" r="3" fill="#fff"/></svg></div>
 <h1 class=title>HI<span>RO</span></h1>
 <div class=tag>Your private second brain that learns on its own.</div>
 <div class=subtag>A local AI agent that runs entirely on your machine. It remembers you, gets curious and studies on its own, consolidates its memory like sleep, and grounds answers in your own documents. No cloud.</div>
 <button class="cta press" onclick=showAuth()>Launch HIRO &rarr;</button>
 <div class=feats>
  <div class=feat><b>&#128274; Fully local</b><p>Runs on Ollama on your machine. Private and free.</p></div>
  <div class=feat><b>&#129504; Remembers you</b><p>Tiered memory and a living concept graph.</p></div>
  <div class=feat><b>&#10024; Self-propelled</b><p>Gets curious, learns and consolidates on its own.</p></div>
  <div class=feat><b>&#128218; Your knowledge</b><p>Upload docs; grounded answers with citations.</p></div>
 </div>
</div>

<div id=auth>
 <div class=authcard>
  <h2>Welcome to HIRO</h2>
  <div class=sub>Sign up or log in to your local second brain.</div>
  <input id=email placeholder=email autocomplete=username>
  <input id=pw type=password placeholder="password (8+ characters)" autocomplete=current-password onkeydown="if(event.key==='Enter')go('login')">
  <div id=autherr style=color:#fca5a5;font-size:12.5px;min-height:16px></div>
  <div class=authrow><button class=press onclick=go('signup')>Sign up</button><button class="sec press" onclick=go('login')>Log in</button></div>
 </div>
</div>

<div id=app>
 <aside class=side>
  <div class=top><div class=mk><svg viewBox="0 0 64 64" style="width:100%;height:100%" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="34" r="26" fill="#7c3aed"/><circle cx="32" cy="9" r="3.4" fill="#22d3ee"/><circle cx="23" cy="32" r="3" fill="#fff"/><circle cx="41" cy="32" r="3" fill="#fff"/></svg></div><b>HI<span>RO</span></b></div>
  <button class="newbtn press" onclick=newConv()>+ New chat</button>
  <div class=convs id=convs></div>
  <div class=foot>
   <div class=who id=who></div>
   <div class=fr><a href="/brain/view" target=_blank style=text-decoration:none;flex:1><button class="sec press" type=button style=width:100%;padding:8px;font-size:12.5px;border-radius:9px>&#129504; Brain</button></a><button class="sec press" onclick=logout()>Log out</button></div>
  </div>
 </aside>
 <div class=main>
  <div class=topbar><div class=ttl id=ttl>New chat</div><div class=badge id=modelbadge>local</div></div>
  <div class=scroll id=scroll><div class=thread id=thread></div></div>
  <div class=composer>
   <div class=cbox>
    <textarea id=q rows=1 placeholder="Message HIRO&hellip;" oninput=grow(this) onkeydown=keydn(event)></textarea>
    <button class="sendb press" id=send onclick=send()>&uarr;</button>
   </div>
   <div class=hint>HIRO runs locally and learns from every chat. Enter to send &middot; Shift+Enter for a new line.</div>
  </div>
 </div>
</div>

<div id=toast></div>

<script>
let token=null, convId=null;
const API='';
const NL=String.fromCharCode(10);
function h(){const x={'Content-Type':'application/json'};if(token)x['Authorization']='Bearer '+token;return x}
const $=id=>document.getElementById(id);
const thread=()=>$('thread'), scroller=()=>$('scroll');
function toBottom(){const s=scroller();if(s)s.scrollTop=s.scrollHeight}

function toast(msg){const t=document.createElement('div');t.className='toast';t.innerHTML=msg;$('toast').appendChild(t);setTimeout(()=>t.remove(),4200)}
function esc(s){const d=document.createElement('div');d.textContent=s;return d.innerHTML}

/* lightweight markdown: code blocks, inline code, bold, links, paragraphs */
function fmt(text){
 const parts=String(text).split('```'); let out='';
 for(let i=0;i<parts.length;i++){
  if(i%2===1){out+='<pre><code>'+esc(parts[i])+'</code></pre>';continue}
  let seg=esc(parts[i]);
  seg=seg.split('`').map((x,j)=>j%2? '<code>'+x+'</code>':x).join('');
  seg=seg.split('**').map((x,j)=>j%2? '<strong>'+x+'</strong>':x).join('');
  seg=seg.split(' ').map(w=>{const u=w.startsWith('http://')||w.startsWith('https://');return u? '<a href="'+w+'" target=_blank rel=noreferrer>'+w+'</a>':w}).join(' ');
  seg=seg.split(NL+NL).map(p=>'<p>'+p.split(NL).join('<br>')+'</p>').join('');
  out+=seg;
 }
 return out;
}

async function go(kind){
 const email=$('email').value.trim(), pw=$('pw').value;
 const res=await fetch(API+'/auth/'+kind,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email,password:pw})});
 if(!res.ok){$('autherr').textContent=(await res.json()).detail;return}
 token=(await res.json()).access_token; localStorage.setItem('hiro_token',token);
 $('landing').style.display='none'; $('auth').style.display='none'; $('app').classList.add('on');
 try{const me=await (await fetch(API+'/auth/me',{headers:h()})).json(); $('who').textContent=me.email}catch(e){}
 loadConvs();
}
function showAuth(){$('landing').style.display='none';$('auth').style.display='flex';$('email').focus()}
function logout(){token=null;convId=null;localStorage.removeItem('hiro_token');location.reload()}

async function loadConvs(){
 const cs=await (await fetch(API+'/conversations',{headers:h()})).json();
 const el=$('convs'); el.innerHTML='';
 cs.forEach(c=>{const d=document.createElement('div');d.className='conv'+(c.id===convId?' active':'');d.textContent=c.title;d.title=c.title;d.onclick=()=>openConv(c.id,c.title);el.appendChild(d)});
}
async function newConv(){
 const c=await (await fetch(API+'/conversations',{method:'POST',headers:h(),body:JSON.stringify({title:'New chat'})})).json();
 await loadConvs(); openConv(c.id,c.title);
}
function starters(){
 thread().innerHTML=
  '<div class=empty><div class=mk><svg viewBox="0 0 64 64" style="width:100%;height:100%" xmlns="http://www.w3.org/2000/svg"><defs><radialGradient id="e" cx="35%" cy="28%" r="80%"><stop offset="0%" stop-color="#c9a5ff"/><stop offset="55%" stop-color="#7c3aed"/><stop offset="100%" stop-color="#3b0f78"/></radialGradient></defs><line x1="32" y1="9" x2="32" y2="20" stroke="#22d3ee" stroke-width="2.5"/><circle cx="32" cy="7" r="3.4" fill="#22d3ee"/><circle cx="32" cy="34" r="24" fill="url(#e)"/><circle cx="24" cy="32" r="3" fill="#fff"/><circle cx="40" cy="32" r="3" fill="#fff"/></svg></div>'+
  '<h3>How can I help?</h3><p>I run on your machine, remember what matters, and learn on my own.</p>'+
  '<div class=starters>'+
  starter('Reason & compute','What is 15% of 2,480, then compound it at 8% for 3 years?')+
  starter('Search the web','What are the latest developments in local LLM tooling?')+
  starter('Teach me something','Explain Postgres SKIP LOCKED and when to use it.')+
  starter('Use my notes','According to my documents, summarize my project.')+
  '</div></div>';
}
function starter(t,p){return '<button class="starter press" onclick="pick(this)" data-p="'+esc(p)+'"><b>'+t+'</b>'+esc(p)+'</button>'}
function pick(el){$('q').value=el.getAttribute('data-p');grow($('q'));send()}

async function openConv(id,title){
 convId=id; if(title)$('ttl').textContent=title;
 await loadConvs();
 const msgs=await (await fetch(API+'/conversations/'+id+'/messages',{headers:h()})).json();
 thread().innerHTML='';
 if(!msgs.length){starters();return}
 msgs.forEach(m=> m.role==='user'? addUser(m.content): addHiro().fill(m.content) );
 toBottom();
}

function row(kind){const r=document.createElement('div');r.className='row '+kind;thread().appendChild(r);return r}
function addUser(text){
 const r=row('user');
 r.innerHTML='<div class="av me">You</div>';
 const b=document.createElement('div');b.className='bub';b.textContent=text;r.appendChild(b);
 toBottom();
}
const HIRO_AV='<div class="av hiro"><svg viewBox="0 0 64 64" style="width:100%;height:100%" xmlns="http://www.w3.org/2000/svg"><circle cx="32" cy="34" r="26" fill="#7c3aed"/><circle cx="32" cy="9" r="3.4" fill="#22d3ee"/><circle cx="23" cy="32" r="3" fill="#fff"/><circle cx="41" cy="32" r="3" fill="#fff"/></svg></div>';
function addHiro(){
 const r=row('hiro'); r.innerHTML=HIRO_AV;
 const wrap=document.createElement('div');wrap.style.minWidth='0';r.appendChild(wrap);
 const bub=document.createElement('div');bub.className='bub';wrap.appendChild(bub);
 let det=null,steps=null;
 return {
  bub, wrap,
  thinking(){bub.innerHTML='<span class=thinking>Thinking<i></i><i></i><i></i></span>';toBottom()},
  step(text){
   if(!det){det=document.createElement('details');det.className='trace';det.open=true;
     det.innerHTML='<summary>&#129504; Reasoning</summary><div class=steps></div>';
     wrap.insertBefore(det,bub);steps=det.querySelector('.steps')}
   const s=document.createElement('div');s.className='st';s.textContent=text;steps.appendChild(s);toBottom();
  },
  fill(text){
   bub.innerHTML=fmt(text);
   if(det)det.open=false;
   const tools=document.createElement('div');tools.className='msgtools';
   const cp=document.createElement('button');cp.className='ghost press';cp.textContent='Copy';
   cp.onclick=()=>{navigator.clipboard.writeText(text);cp.textContent='Copied';setTimeout(()=>cp.textContent='Copy',1200)};
   const tb=document.createElement('button');tb.className='ghost press';tb.textContent='&#128078; Teach';tb.innerHTML='&#128078; Teach';tb.onclick=teach;
   tools.appendChild(cp);tools.appendChild(tb);wrap.appendChild(tools);toBottom();
  },
  error(text){bub.parentElement.parentElement.className='row err';bub.textContent='Error: '+text}
 };
}

function grow(t){t.style.height='auto';t.style.height=Math.min(t.scrollHeight,180)+'px'}
function keydn(e){if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();send()}}

async function teach(){
 const note=prompt('What was wrong, or what did you actually want? (optional)')||'';
 try{const j=await (await fetch(API+'/conversations/'+convId+'/feedback',{method:'POST',headers:h(),body:JSON.stringify({note})})).json();
  toast(j.stored? '<b>HIRO learned a lesson.</b><br>'+esc(j.lesson):'No lesson extracted this time.');}
 catch(e){toast('Could not send feedback.')}
}

async function send(){
 if(!convId){await newConv()}
 const q=$('q').value.trim(); if(!q)return;
 const em=thread().querySelector('.empty'); if(em)em.remove();
 $('q').value=''; grow($('q')); $('send').disabled=true;
 addUser(q);
 const msg=addHiro(); msg.thinking();
 let first=true;
 try{
  const {run_id}=await (await fetch(API+'/conversations/'+convId+'/messages',{method:'POST',headers:h(),body:JSON.stringify({content:q})})).json();
  const streamUrl=API+'/runs/'+run_id+'/stream'+(token?('?access_token='+encodeURIComponent(token)):'');
  const src=new EventSource(streamUrl);
  src.onmessage=(e)=>{const {type,text}=JSON.parse(e.data);
   if(type==='final'){msg.fill(text);src.close();$('send').disabled=false;
     if($('ttl').textContent==='New chat'){$('ttl').textContent=q.slice(0,48);renameConv(q.slice(0,48))}}
   else if(type==='error'){msg.error(text);src.close();$('send').disabled=false}
   else{if(first){first=false;msg.bub.innerHTML='<span class=thinking>Working<i></i><i></i><i></i></span>'}
     const label=type==='tool_call'?'-> ':type==='tool_result'?'<- ':type==='memory'?'* ':'... ';
     msg.step(label+text)}
  };
  src.onerror=()=>{src.close();$('send').disabled=false};
 }catch(e){msg.error(String(e));$('send').disabled=false}
}
async function renameConv(){/* title is derived client-side; server keeps its own */}

/* Local single-user mode: no login — drop straight into the app. */
function enterLocal(){
 $('landing').style.display='none'; $('auth').style.display='none';
 $('app').classList.add('on'); $('who').textContent='Local mode'; loadConvs();
}
(async()=>{ try{ const cfg=await (await fetch('/config')).json(); if(cfg.local_mode){ enterLocal() } }catch(e){} })();
</script></body></html>
"""


BRAIN_HTML = """
<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1"><title>HIRO · Second Brain</title>
<link rel=icon type=image/svg+xml href=/favicon.svg>
<script src="https://unpkg.com/vis-network/standalone/umd/vis-network.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<style>
 :root{--pur:#a855f7;--cyan:#22d3ee;--pink:#f472b6;--amber:#fbbf24;}
 *{box-sizing:border-box}
 body{font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;margin:0;
   color:#e5e7eb;background:radial-gradient(1200px 700px at 50% -10%,#1b1530 0%,#0b0910 55%,#070509 100%);min-height:100vh}
 .wrap{max-width:1180px;margin:0 auto;padding:26px 22px 60px}
 .brand{display:flex;align-items:center;gap:12px}
 .orb{width:34px;height:34px;border-radius:50%;background:radial-gradient(circle at 35% 30%,#c084fc,#7c3aed 60%,#4c1d95);
   box-shadow:0 0 22px #a855f7aa,0 0 44px #7c3aed55}
 h1{font-size:21px;font-weight:700;margin:0;letter-spacing:-.01em}
 h1 span{color:#a78bfa}
 .sub{color:#9ca3af;font-size:13px;margin:3px 0 18px}
 .chips{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:18px}
 .chip{background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.08);border-radius:12px;
   padding:8px 14px;font-size:12px;color:#cbd5e1;backdrop-filter:blur(6px)}
 .chip b{font-size:16px;display:block;color:#fff;line-height:1.1}
 .chip.pur b{color:#c4b5fd} .chip.cyan b{color:#67e8f9} .chip.pink b{color:#f9a8d4} .chip.amber b{color:#fcd34d}
 .lbl{font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:#8b8ba7;margin:0 0 8px}
 #graph{height:480px;border-radius:18px;margin-bottom:22px;position:relative;
   background:radial-gradient(600px 300px at 50% 40%,rgba(124,58,237,.10),transparent 70%),rgba(255,255,255,.02);
   border:1px solid rgba(168,85,247,.18);box-shadow:inset 0 0 60px rgba(124,58,237,.08)}
 .cols{display:grid;grid-template-columns:1fr 1fr;gap:16px}
 @media(max-width:820px){.cols{grid-template-columns:1fr}}
 .card{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.08);border-radius:16px;
   padding:16px 18px;position:relative;overflow:hidden}
 .card::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px}
 .card.facts::before{background:var(--cyan)} .card.lessons::before{background:var(--pink)}
 .card.know::before{background:var(--amber)} .card.epi::before{background:var(--pur)}
 .card h2{font-size:14px;margin:0 0 12px;display:flex;align-items:center;gap:8px}
 .tag{font-size:9px;letter-spacing:.12em;text-transform:uppercase;color:#8b8ba7;border:1px solid rgba(255,255,255,.12);
   border-radius:99px;padding:2px 8px}
 .item{border-top:1px solid rgba(255,255,255,.06);padding:10px 0;font-size:13px;line-height:1.5;color:#d1d5db}
 .item:first-of-type{border-top:0}
 .analogy{color:#67e8f9;font-style:italic;font-size:12.5px;margin-top:5px;opacity:.9}
 .badge{display:inline-block;font-size:10px;color:#a5b4c3;background:rgba(255,255,255,.06);
   border-radius:99px;padding:1px 8px;margin-left:6px}
 .scroll{max-height:280px;overflow-y:auto}
 .teach{display:flex;gap:8px;margin-bottom:2px}
 .teach input{flex:1;font:inherit;padding:11px 14px;border:1px solid rgba(168,85,247,.3);border-radius:12px;
   background:rgba(124,58,237,.08);color:#e5e7eb;outline:none}
 .teach input:focus{border-color:var(--pur);box-shadow:0 0 0 3px rgba(168,85,247,.15)}
 .teach button{font:inherit;padding:11px 18px;border:0;border-radius:12px;color:#fff;cursor:pointer;white-space:nowrap;
   background:linear-gradient(180deg,#a855f7,#7c3aed);box-shadow:0 4px 16px rgba(124,58,237,.4)}
 #login{background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.1);border-radius:18px;padding:22px;max-width:360px;margin-top:20px}
 input{font:inherit;padding:10px 13px;border:1px solid rgba(255,255,255,.14);border-radius:10px;background:rgba(0,0,0,.3);color:#e5e7eb;outline:none}
 input:focus{border-color:var(--pur)}
 button{font:inherit;padding:10px 16px;border:0;border-radius:10px;color:#fff;cursor:pointer;
   background:linear-gradient(180deg,#a855f7,#7c3aed);box-shadow:0 4px 16px rgba(124,58,237,.4)}
 .muted{color:#6b7280;font-size:13px}
</style></head><body><div class=wrap>
 <div class=brand><div class=orb></div><h1>HIRO <span>· Second Brain</span></h1></div>
 <div class=sub>Your knowledge, connected — everything HIRO remembers and how it links together.</div>

 <div id=login>
  <div class=muted style=margin-bottom:10px>Log in to view your brain.</div>
  <div style=display:flex;gap:8px;flex-wrap:wrap>
   <input id=email placeholder=email><input id=pw type=password placeholder=password>
   <button onclick=login()>Enter</button>
  </div>
  <div id=err class=muted style=margin-top:8px></div>
 </div>

 <div id=app style=display:none>
  <div class=chips id=chips></div>
  <div class=teach>
   <input id=teachInput placeholder="Teach HIRO something — a fact, a preference, how your project works…" onkeydown="if(event.key==='Enter')teach()">
   <button onclick=teach()>+ Teach</button>
   <button onclick=learn() title="HIRO deep-dives topics on its own">🔍 Learn now</button>
  </div>
  <div id=teachMsg class=muted style=margin:6px 0 12px></div>
  <div class=lbl>Neural map · how your ideas connect</div>
  <div id=graph></div>
  <div class=cols>
   <div class="card facts"><h2>💡 Facts <span class=tag>semantic</span></h2><div class=scroll id=facts></div></div>
   <div class="card lessons"><h2>📘 Lessons <span class=tag>procedural</span></h2><div class=scroll id=lessons></div></div>
   <div class="card know"><h2>📚 Knowledge <span class=tag>documents</span></h2><div class=scroll id=collections></div></div>
   <div class="card epi"><h2>🎞️ Episodes <span class=tag>episodic</span></h2><div class=scroll id=episodes></div></div>
  </div>
  <div class=card style="margin-top:16px;border-left:3px solid #a855f7"><h2>🗓️ Learning journal <span class=tag>provenance · review &amp; prune</span></h2><div class=scroll id=journal></div></div>
 </div>
</div>
<script>
let token=new URLSearchParams(location.search).get('token')||localStorage.getItem('hiro_token');
if(token) localStorage.setItem('hiro_token',token);
function esc(s){const d=document.createElement('div');d.textContent=s;return d.innerHTML}
const SRC_COLOR={user:'#c4b5fd',conversation:'#67e8f9',reflection:'#f9a8d4',consolidation:'#fcd34d',self_learn:'#fca5a5'};
async function loadJournal(){
 const box=document.getElementById('journal');
 const j=await (await fetch('/brain/journal',{headers:{'Authorization':'Bearer '+token}})).json();
 if(!j.items||!j.items.length){box.innerHTML='<div class=muted>Nothing to review yet.</div>';return}
 box.innerHTML='';
 j.items.forEach(it=>{
  const col=SRC_COLOR[it.source]||'#9ca3af';
  box.innerHTML+=`<div class=item style=display:flex;justify-content:space-between;gap:8px>`+
   `<div><span style="color:${col};font-size:10px;letter-spacing:.06em;text-transform:uppercase">${it.source}</span>`+
   `<span class=badge>conf ${it.confidence.toFixed(1)}</span> ${esc(it.content)}</div>`+
   `<button onclick="pruneMem(${it.id})" title="Reject / prune" style="background:none;border:0;color:#fca5a5;cursor:pointer;font-size:15px">✕</button></div>`;
 });
}
async function pruneMem(id){
 await fetch('/brain/memory/'+id,{method:'DELETE',headers:{'Authorization':'Bearer '+token}});
 loadJournal(); load();
}
async function teach(){
 const inp=document.getElementById('teachInput'),msg=document.getElementById('teachMsg');
 const text=inp.value.trim(); if(!text)return;
 msg.textContent='Teaching…'; inp.disabled=true;
 try{
  const r=await fetch('/brain/teach',{method:'POST',headers:{'Authorization':'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify({text})});
  const j=await r.json();
  msg.textContent=(j.conflict?('⚠ Conflicts with: "'+j.conflict+'" (kept both — review in journal). '):'')+(j.stored?('✓ Learned'+(j.edges?` · added ${j.edges} link(s) to the map`:'')+(j.narrative?` · “${j.narrative}”`:'')):'Already knew that.');
  inp.value='';
  load();  // refresh the map + panels so it grows live
 }catch(e){msg.textContent='Could not teach right now.'}
 inp.disabled=false; inp.focus();
}
async function learn(){
 const msg=document.getElementById('teachMsg');
 msg.textContent='🔍 HIRO is going down a rabbit hole — deep-diving topics on its own. Reload in a minute to see what it learned.';
 try{await fetch('/brain/learn',{method:'POST',headers:{'Authorization':'Bearer '+token}});}
 catch(e){msg.textContent='Could not start a learning cycle right now.'}
}
async function login(){
 const email=document.getElementById('email').value,pw=document.getElementById('pw').value;
 const r=await fetch('/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email,password:pw})});
 if(!r.ok){document.getElementById('err').textContent=(await r.json()).detail;return}
 token=(await r.json()).access_token; localStorage.setItem('hiro_token',token); load();
}
async function load(){
 const r=await fetch('/brain',{headers:{'Authorization':'Bearer '+token}});
 if(!r.ok){token=null;localStorage.removeItem('hiro_token');return}
 const b=await r.json();
 if(!b.available){document.getElementById('err').textContent='Memory DB not available.';return}
 document.getElementById('login').style.display='none';
 document.getElementById('app').style.display='block';

 const c=b.counts||{};
 let kb=0; Object.values(b.storage||{}).forEach(s=>kb+=s.kb||0);
 document.getElementById('chips').innerHTML=
   `<div class="chip cyan"><b>${c.semantic||0}</b>facts</div>`+
   `<div class="chip pink"><b>${c.procedural||0}</b>lessons</div>`+
   `<div class="chip pur"><b>${c.episodic||0}</b>episodes</div>`+
   `<div class="chip"><b>${b.edges.length}</b>connections</div>`+
   `<div class="chip amber"><b>${b.collections.length}</b>collections</div>`+
   `<div class="chip"><b>${kb<1024?kb+' KB':(kb/1024).toFixed(1)+' MB'}</b>memory (bounded)</div>`;

 const fBox=document.getElementById('facts');
 fBox.innerHTML=b.facts.length?'':'<div class=muted>Nothing yet — chat, then run consolidation.</div>';
 b.facts.forEach(f=>{fBox.innerHTML+=`<div class=item>${esc(f.content)}<span class=badge>imp ${f.importance.toFixed(1)}</span><span class=badge>${f.uses}× recalled</span>`+(f.narrative?`<div class=analogy>“${esc(f.narrative)}”</div>`:'')+(f.diagram?`<pre class=mermaid style="background:rgba(0,0,0,.3);border-radius:8px;padding:8px;margin-top:6px;font-size:11px">${esc(f.diagram)}</pre>`:'')+`</div>`});
 try{mermaid.initialize({startOnLoad:false,theme:'dark',securityLevel:'strict'});mermaid.run({querySelector:'#facts .mermaid'})}catch(e){}

 const lBox=document.getElementById('lessons');
 lBox.innerHTML=b.lessons.length?'':'<div class=muted>No lessons yet — use 👎 Teach HIRO.</div>';
 b.lessons.forEach(l=>{lBox.innerHTML+=`<div class=item>${esc(l.content)}<span class=badge>${l.uses}× recalled</span></div>`});

 const eBox=document.getElementById('episodes');
 eBox.innerHTML=b.episodes.length?'':'<div class=muted>No episodes yet.</div>';
 b.episodes.slice(0,20).forEach(e=>{eBox.innerHTML+=`<div class=item>${esc(e.content)}</div>`});

 const cBox=document.getElementById('collections');
 cBox.innerHTML=b.collections.length?'':'<div class=muted>No documents uploaded.</div>';
 b.collections.forEach(col=>{cBox.innerHTML+=`<div class=item><b style=color:#fcd34d>${esc(col.name)}</b>`+col.documents.map(d=>` <span class=badge>${esc(d.title)} · ${d.status}</span>`).join('')+`</div>`});

 loadJournal();

 // neural map
 const g=document.getElementById('graph');
 if(!b.edges.length){g.innerHTML='<div style="padding:26px" class=muted>No connections yet. Chat, then run: python -m scripts.consolidate</div>';return}
 const deg={}; b.edges.forEach(e=>{deg[e.src]=(deg[e.src]||0)+1;deg[e.dst]=(deg[e.dst]||0)+1});
 const nodes=new vis.DataSet(),edges=new vis.DataSet(),seen=new Set();
 b.edges.forEach((e,i)=>{[e.src,e.dst].forEach(n=>{if(!seen.has(n)){seen.add(n);nodes.add({id:n,label:n,value:deg[n]||1})}});edges.add({id:i,from:e.src,to:e.dst,label:e.relation,value:e.weight})});
 new vis.Network(g,{nodes,edges},{
   nodes:{shape:'dot',scaling:{min:8,max:34},
     color:{background:'#7c3aed',border:'#c4b5fd',highlight:{background:'#a855f7',border:'#e9d5ff'}},
     shadow:{enabled:true,color:'rgba(168,85,247,0.7)',size:26,x:0,y:0},
     font:{size:13,color:'#e5e7eb',strokeWidth:0}},
   edges:{color:{color:'rgba(34,211,238,0.35)',highlight:'#22d3ee'},width:1.2,
     shadow:{enabled:true,color:'rgba(34,211,238,0.4)',size:8,x:0,y:0},
     arrows:{to:{enabled:true,scaleFactor:.5}},
     font:{size:10,color:'#94a3b8',strokeWidth:0,align:'middle'},smooth:{type:'continuous'}},
   physics:{stabilization:true,barnesHut:{springLength:150,gravitationalConstant:-9000}},
   interaction:{hover:true,tooltipDelay:100}
 });
}
if(token){load();}
</script></body></html>
"""


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
