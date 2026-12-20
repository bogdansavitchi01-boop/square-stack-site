import os, sqlite3, uuid, pathlib, re
from datetime import datetime, timezone
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = pathlib.Path(__file__).parent
DATA_DIR = pathlib.Path(os.getenv("DATA_DIR", str(ROOT / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "squarestack.db"
MODEL_PATH = DATA_DIR / "squarestack-medium.pt"
app = FastAPI(title="SquareStack AI", version="0.1.0")

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS conversations(
            id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT NOT NULL,
            role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS documents(
            id TEXT PRIMARY KEY, filename TEXT NOT NULL, content TEXT NOT NULL,
            created_at TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS memory(
            id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT NOT NULL,
            note TEXT NOT NULL, created_at TEXT NOT NULL)""")
init_db()

def now():
    return datetime.now(timezone.utc).isoformat()

class ChatRequest(BaseModel):
    message: str
    conversation_id: str | None = None

def relevant_docs(query, limit=3):
    terms = [w.lower() for w in re.findall(r"[\wăâîșț]+", query) if len(w) > 2]
    if not terms: return []
    with db() as c:
        rows = c.execute("SELECT filename,content FROM documents").fetchall()
    scored = []
    for row in rows:
        low = row["content"].lower()
        score = sum(low.count(t) for t in terms)
        if score: scored.append((score, row["filename"], row["content"]))
    scored.sort(reverse=True)
    return [{"filename": n, "excerpt": text[:1200]} for _, n, text in scored[:limit]]

def model_reply(prompt):
    if not MODEL_PATH.exists():
        return None
    try:
        import torch
        from model import ModelConfig, SquareStackTransformer, encode, decode
        ckpt = torch.load(MODEL_PATH, map_location="cpu", weights_only=False)
        cfg = ModelConfig(**ckpt["config"])
        net = SquareStackTransformer(cfg)
        net.load_state_dict(ckpt["state_dict"])
        net.eval()
        ids = torch.tensor([encode(prompt)[-cfg.block_size:]], dtype=torch.long)
        out = net.generate(ids, max_new_tokens=120, temperature=0.7)
        return decode(out[0].tolist()[ids.shape[1]:]).strip()
    except Exception as exc:
        return f"Modelul local nu a putut fi încărcat: {type(exc).__name__}."

@app.get("/health")
def health():
    return {"status":"ok", "service":"squarestack-ai", "model_trained":MODEL_PATH.exists(),
            "memory":"sqlite-local", "openai":False}

@app.get("/", response_class=HTMLResponse)
def home():
    return (ROOT / "static" / "index.html").read_text(encoding="utf-8")

@app.get("/api/conversations")
def conversations():
    with db() as c:
        rows = c.execute("SELECT id,title,created_at FROM conversations ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]

@app.post("/api/conversations")
def new_conversation():
    cid = str(uuid.uuid4())
    with db() as c:
        c.execute("INSERT INTO conversations VALUES(?,?,?)", (cid, "Conversație nouă", now()))
    return {"id":cid}

@app.get("/api/conversations/{cid}/messages")
def messages(cid: str):
    with db() as c:
        rows = c.execute("SELECT role,content,created_at FROM messages WHERE conversation_id=? ORDER BY id", (cid,)).fetchall()
    return [dict(r) for r in rows]

@app.post("/api/chat")
def chat(req: ChatRequest):
    msg = req.message.strip()
    if not msg or len(msg) > 8000: raise HTTPException(400, "Mesaj invalid sau prea lung.")
    cid = req.conversation_id or str(uuid.uuid4())
    with db() as c:
        exists = c.execute("SELECT id FROM conversations WHERE id=?", (cid,)).fetchone()
        if not exists: c.execute("INSERT INTO conversations VALUES(?,?,?)", (cid, msg[:60], now()))
        c.execute("INSERT INTO messages(conversation_id,role,content,created_at) VALUES(?,?,?,?)",
                  (cid, "user", msg, now()))
        history = c.execute("SELECT role,content FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT 8", (cid,)).fetchall()
    docs = relevant_docs(msg)
    mem = []
    with db() as c:
        mem = c.execute("SELECT note FROM memory WHERE conversation_id=? ORDER BY id DESC LIMIT 8", (cid,)).fetchall()
    prompt = "Asistent SquareStack AI în limba română.\n" + "\n".join(f"{r['role']}: {r['content']}" for r in reversed(history))
    generated = model_reply(prompt)
    if generated:
        answer = generated
    elif docs:
        answer = "Am găsit informații în documentele tale, dar modelul Transformer propriu nu este încă antrenat.\n\n" + "\n\n".join(f"Din {d['filename']}: {d['excerpt'][:700]}" for d in docs)
    else:
        answer = ("Sunt SquareStack AI, în versiune experimentală. Modelul meu Transformer este creat, "
                  "dar încă nu a fost antrenat suficient pentru conversații inteligente. "
                  "Poți adăuga documente și putem pregăti corpusul de antrenare. "
                  "Nu folosesc OpenAI.")
    with db() as c:
        c.execute("INSERT INTO messages(conversation_id,role,content,created_at) VALUES(?,?,?,?)",
                  (cid, "assistant", answer, now()))
    return {"conversation_id":cid, "answer":answer, "model_trained":MODEL_PATH.exists(),
            "documents_used":[d["filename"] for d in docs]}

@app.post("/api/documents")
async def upload_document(file: UploadFile = File(...)):
    name = pathlib.Path(file.filename or "document.txt").name
    if pathlib.Path(name).suffix.lower() not in {".txt",".md",".csv"}:
        raise HTTPException(415, "Momentan accept .txt, .md și .csv.")
    raw = await file.read()
    if len(raw) > 2_000_000: raise HTTPException(413, "Documentul depășește 2 MB.")
    content = raw.decode("utf-8", errors="replace")
    did = str(uuid.uuid4())
    with db() as c:
        c.execute("INSERT INTO documents VALUES(?,?,?,?)", (did,name,content,now()))
    return {"id":did, "filename":name, "characters":len(content)}

@app.get("/api/documents")
def documents():
    with db() as c:
        rows = c.execute("SELECT id,filename,created_at FROM documents ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]

@app.post("/api/memory")
def save_memory(payload: dict):
    cid, note = str(payload.get("conversation_id","")), str(payload.get("note","")).strip()
    if not cid or not note or len(note) > 1000: raise HTTPException(400, "Date invalide.")
    with db() as c:
        c.execute("INSERT INTO memory(conversation_id,note,created_at) VALUES(?,?,?)", (cid,note,now()))
    return {"saved":True}

@app.get("/api/memory/{cid}")
def get_memory(cid: str):
    with db() as c:
        rows = c.execute("SELECT note,created_at FROM memory WHERE conversation_id=? ORDER BY id DESC", (cid,)).fetchall()
    return [dict(r) for r in rows]

app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
