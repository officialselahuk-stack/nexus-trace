from fastapi import FastAPI, HTTPException, Header, Depends
from pydantic import BaseModel
import os
import sqlite3
import uuid
from datetime import datetime
from mapper import ProvenanceMapper

app = FastAPI(title="Nexus Trace API")
DB_FILE = os.getenv("NEXUS_DB_PATH", "nexus.db")
API_KEY = os.getenv("NEXUS_API_KEY", "")

def verify_api_key(x_api_key: str = Header(default="")):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")

def init_db():
    os.makedirs(os.path.dirname(DB_FILE) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT,
                    agent_id TEXT,
                    project_id TEXT,
                    initial_intent TEXT,
                    created_at TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS traces (
                    trace_id TEXT PRIMARY KEY,
                    session_id TEXT,
                    prompt TEXT,
                    model TEXT,
                    output_diff TEXT,
                    status TEXT,
                    created_at TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS commits (
                    commit_hash TEXT PRIMARY KEY,
                    session_id TEXT,
                    final_trace_id TEXT,
                    bound_at TEXT
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS line_provenance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trace_id TEXT,
                    file_path TEXT,
                    line_number INTEGER
                )''')
    conn.commit()
    conn.close()

init_db()

class SessionStart(BaseModel):
    user_id: str
    agent_id: str
    project_id: str
    initial_intent: str

class TraceData(BaseModel):
    prompt: str
    model: str
    output_diff: str
    status: str

class CommitBind(BaseModel):
    commit_hash: str
    final_trace_id: str

@app.get("/health")
async def health():
    return {"status": "ok", "db": DB_FILE}

@app.post("/sessions/start", dependencies=[Depends(verify_api_key)])
async def start_session(data: SessionStart):
    session_id = str(uuid.uuid4())
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?)",
        (session_id, data.user_id, data.agent_id, data.project_id, data.initial_intent, datetime.utcnow().isoformat())
    )
    conn.commit()
    conn.close()
    return {"session_id": session_id}

@app.post("/sessions/{session_id}/traces", dependencies=[Depends(verify_api_key)])
async def add_trace(session_id: str, data: TraceData):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT 1 FROM sessions WHERE session_id = ?", (session_id,))
    if not c.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Session not found")

    trace_id = str(uuid.uuid4())
    c.execute(
        "INSERT INTO traces VALUES (?, ?, ?, ?, ?, ?, ?)",
        (trace_id, session_id, data.prompt, data.model, data.output_diff, data.status, datetime.utcnow().isoformat())
    )

    mapper = ProvenanceMapper()
    mapped_lines = mapper.parse_diff(data.output_diff, trace_id)
    for file_path, lines in mapped_lines.items():
        for line_no in lines.keys():
            c.execute(
                "INSERT INTO line_provenance (trace_id, file_path, line_number) VALUES (?, ?, ?)",
                (trace_id, file_path, line_no)
            )

    conn.commit()
    conn.close()
    return {"trace_id": trace_id, "mapped_files": list(mapped_lines.keys())}

@app.post("/sessions/{session_id}/commit", dependencies=[Depends(verify_api_key)])
async def bind_commit(session_id: str, data: CommitBind):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "INSERT OR REPLACE INTO commits VALUES (?, ?, ?, ?)",
        (data.commit_hash, session_id, data.final_trace_id, datetime.utcnow().isoformat())
    )
    conn.commit()
    conn.close()
    return {"status": "bound", "commit_hash": data.commit_hash}
@app.get("/commits", dependencies=[Depends(verify_api_key)])
async def list_commits():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("""
        SELECT c.commit_hash, c.bound_at, t.prompt, t.model, t.output_diff, t.trace_id
        FROM commits c
        LEFT JOIN traces t ON c.final_trace_id = t.trace_id
        ORDER BY c.bound_at DESC
    """)
    commits = [dict(r) for r in c.fetchall()]
    for item in commits:
        c.execute(
            "SELECT file_path, line_number FROM line_provenance WHERE trace_id = ?",
            (item["trace_id"],),
        )
        item["provenance"] = [dict(r) for r in c.fetchall()]
    conn.close()
    return commits

@app.get("/commits/{commit_hash}", dependencies=[Depends(verify_api_key)])
async def inspect_commit(commit_hash: str):
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("SELECT * FROM commits WHERE commit_hash = ?", (commit_hash,))
    commit = c.fetchone()
    if not commit:
        conn.close()
        raise HTTPException(status_code=404, detail="Commit not found")

    c.execute("SELECT * FROM traces WHERE trace_id = ?", (commit["final_trace_id"],))
    trace = c.fetchone()

    c.execute("SELECT file_path, line_number FROM line_provenance WHERE trace_id = ?", (commit["final_trace_id"],))
    lines = [dict(row) for row in c.fetchall()]
    conn.close()
    return {
        "commit": dict(commit),
        "trace": dict(trace) if trace else None,
        "provenance": lines
    }

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
