import os, sqlite3, uuid, pathlib, re, subprocess, sys, threading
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
    """Run only a trained local checkpoint. No remote AI service is used."""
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

def local_reply(message, history, docs, memories):
    """Transparent deterministic assistant while the from-scratch model is untrained."""
    q = message.strip()
    low = q.lower()
    if docs:
        excerpts = "\\n\\n".join(
            f"Documentul «{d['filename']}»: {d['excerpt'][:900]}" for d in docs
        )
        return ("Am găsit informații relevante în documentele încărcate. Iată fragmentele potrivite:\\n\\n"
                + excerpts + "\\n\\nDacă vrei, întreabă-mă despre un anumit fragment.")
    if re.search(r"\\b(salut|bună|buna|hei|hello|ceau)\\b", low):
        return "Salut! Sunt SquareStack AI. Sunt încă în dezvoltare, dar pot răspunde la întrebări simple și pot căuta în documentele încărcate. Ce vrei să facem?"
    if any(x in low for x in ["cine ești", "cine esti", "ce ești", "ce esti", "numele tău", "numele tau"]):
        return "Sunt SquareStack AI, un asistent experimental independent. Nu folosesc OpenAI. Motorul meu Transformer a fost construit de la zero, dar încă trebuie antrenat cu un set mare de date."
    if any(x in low for x in ["ce poți face", "ce poti face", "ajutor", "help"]):
        return "Momentan pot:\\n• păstra istoricul conversației;\\n• salva notițe în memoria locală;\\n• căuta fragmente relevante în fișiere TXT, MD și CSV încărcate;\\n• răspunde la câteva întrebări simple.\\n\\nModelul Transformer propriu este încă neantrenat."
    if re.search(r"\\b(ora|data de azi|ce zi este)\\b", low):
        return "Nu am încă acces la un ceas sau calendar live în această versiune. Pot însă să te ajut cu alte întrebări."
    # Safely handle basic arithmetic expressions without eval().
    match = re.fullmatch(r"\\s*(?:cât face\\s+|cat face\\s+)?(-?\\d+(?:[.,]\\d+)?)\\s*([+*/x])\\s*(-?\\d+(?:[.,]\\d+)?)\\s*\\??\\s*", low)
    if match:
        a = float(match.group(1).replace(",", "."))
        b = float(match.group(3).replace(",", "."))
        op = match.group(2)
        if op == "/" and b == 0:
            return "Nu se poate împărți la zero."
        result = a+b if op == "+" else a-b if op == "-" else a*b if op in ("*", "x") else a/b
        return f"Rezultatul este {result:g}."
    if any(x in low for x in ["mulțumesc", "multumesc", "mersi"]):
        return "Cu plăcere! Mai ai vreo întrebare?"
    if any(x in low for x in ["de ce", "cum", "explică", "explica", "ce înseamnă", "ce inseamna"]):
        previous = [r["content"] for r in history[-4:] if r["role"] == "user"]
        context = (" Am și mesajele anterioare din această conversație." if len(previous) > 1 else "")
        return ("Aș vrea să-ți dau o explicație corectă, dar modelul meu lingvistic încă nu a fost antrenat suficient. "
                "În acest moment nu pot inventa un răspuns sigur. Poți încărca un document cu informații despre subiect, "
                "iar eu voi căuta în el." + context)
    if memories:
        saved = "\\n".join("• " + m["note"] for m in memories[:4])
        return ("Am primit mesajul tău: «" + q + "».\\n\\n"
                "Am și aceste notițe salvate pentru conversația noastră:\\n" + saved +
                "\\n\\nMotorul Transformer este încă în etapa de antrenare; răspunsurile mele sunt momentan limitate.")
    return ("Am înțeles mesajul tău: «" + q + "».\\n\\n"
            "Încă nu am un model lingvistic antrenat suficient pentru a genera răspunsuri libere. "
            "Acum pot procesa întrebări simple și căuta informații în documentele tale. "
            "Pentru a deveni un asistent conversațional adevărat, trebuie să antrenăm Transformer-ul cu un corpus mare de texte.")


# Document-to-training pipeline. PyTorch must be installed for this to run.
TRAIN_LOCK = threading.Lock()
TRAIN_STATE = {"running": False, "status": "idle", "message": "Antrenarea nu a fost pornită.", "step": 0, "steps": 0, "loss": None}
TRAIN_LOG = DATA_DIR / "training.log"

def run_training(steps):
    try:
        with db() as c:
            rows = c.execute("SELECT filename,content FROM documents ORDER BY created_at").fetchall()
        if not rows:
            raise RuntimeError("Nu există documente încărcate pentru antrenare.")
        corpus = "\\n\\n".join(f"### {r['filename']}\\n{r['content']}" for r in rows)
        corpus_path = DATA_DIR / "uploaded-corpus.txt"
        corpus_path.write_text(corpus, encoding="utf-8")
        if len(corpus.encode("utf-8")) < 2000:
            raise RuntimeError("Corpusul este prea mic. Încarcă mai mult text variat.")
        command = [sys.executable, str(ROOT / "train.py"), "--data", str(corpus_path),
                   "--steps", str(steps), "--out", str(MODEL_PATH)]
        TRAIN_STATE.update({"status":"running", "message":"Antrenarea Transformerului a început.",
                            "step":0, "steps":steps, "loss":None})
        with open(TRAIN_LOG, "w", encoding="utf-8") as log:
            proc = subprocess.Popen(command, cwd=str(ROOT), stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, bufsize=1)
            for line in proc.stdout:
                log.write(line); log.flush()
                m = re.search(r"pas (\\d+)/(\\d+) - loss ([0-9.]+)", line)
                if m:
                    TRAIN_STATE.update({"step":int(m.group(1)), "steps":int(m.group(2)),
                                        "loss":float(m.group(3)), "message":line.strip()})
            code = proc.wait()
        if code != 0:
            tail = TRAIN_LOG.read_text(encoding="utf-8", errors="replace")[-1500:]
            raise RuntimeError(tail or f"Antrenarea a eșuat (cod {code}).")
        TRAIN_STATE.update({"running":False, "status":"completed",
                            "message":"Antrenarea s-a încheiat. Modelul a fost salvat.",
                            "step":steps, "steps":steps, "model_exists":MODEL_PATH.exists()})
    except Exception as exc:
        TRAIN_STATE.update({"running":False, "status":"error", "message":str(exc),
                            "model_exists":MODEL_PATH.exists()})
    finally:
        TRAIN_LOCK.release()

@app.post("/api/train")
def start_training(payload: dict = None):
    payload = payload or {}
    try:
        steps = int(payload.get("steps", 3000))
    except (TypeError, ValueError):
        raise HTTPException(400, "Număr de pași invalid.")
    if not 10 <= steps <= 5000:
        raise HTTPException(400, "Alege între 10 și 5000 de pași.")
    if not TRAIN_LOCK.acquire(blocking=False):
        return {"status":"running", "message":"Antrenarea este deja în curs."}
    TRAIN_STATE.update({"running":True, "status":"starting", "message":"Pornesc antrenarea.",
                        "step":0, "steps":steps, "loss":None})
    threading.Thread(target=run_training, args=(steps,), daemon=True).start()
    return {"status":"started", "message":"Antrenarea a pornit.", "steps":steps}

@app.get("/api/train/status")
def training_status():
    return {**TRAIN_STATE, "model_exists":MODEL_PATH.exists(),
            "corpus_exists":(DATA_DIR / "uploaded-corpus.txt").exists()}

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
    if not msg or len(msg) > 8000:
        raise HTTPException(400, "Mesaj invalid sau prea lung.")
    cid = req.conversation_id or str(uuid.uuid4())
    with db() as c:
        exists = c.execute("SELECT id FROM conversations WHERE id=?", (cid,)).fetchone()
        if not exists:
            c.execute("INSERT INTO conversations VALUES(?,?,?)", (cid, msg[:60], now()))
        c.execute("INSERT INTO messages(conversation_id,role,content,created_at) VALUES(?,?,?,?)",
                  (cid, "user", msg, now()))
        history = c.execute(
            "SELECT role,content FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT 12",
            (cid,)
        ).fetchall()
        memories = c.execute(
            "SELECT note FROM memory WHERE conversation_id=? ORDER BY id DESC LIMIT 8",
            (cid,)
        ).fetchall()
    history = list(reversed(history))
    docs = relevant_docs(msg)
    # Use the trained local Transformer only when a checkpoint exists.
    prompt_parts = ["Asistent SquareStack AI în limba română."]
    if memories:
        prompt_parts.append("Notițe salvate: " + " | ".join(m["note"] for m in memories))
    prompt_parts.extend(f"{r['role']}: {r['content']}" for r in history)
    generated = model_reply("\\n".join(prompt_parts))
    if generated and len(generated.strip()) > 2:
        answer = generated.strip()
        engine = "local-transformer"
    else:
        answer = local_reply(msg, history, docs, memories)
        engine = "local-rules-and-retrieval"
    with db() as c:
        c.execute("INSERT INTO messages(conversation_id,role,content,created_at) VALUES(?,?,?,?)",
                  (cid, "assistant", answer, now()))
    return {
        "conversation_id": cid,
        "answer": answer,
        "model_trained": MODEL_PATH.exists(),
        "engine": engine,
        "documents_used": [d["filename"] for d in docs]
    }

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
