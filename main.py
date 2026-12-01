import os
from datetime import datetime
import psycopg2
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from google import genai
from google.genai import types

app = FastAPI(title="J.A.R.V.I.S.")

GEMINI_API_KEY = os.environ.get("AQ.Ab8RN6Ikn3Mk2NcMFIRaw8OXGSEbcBGp0INWiJLnD2Wj3DUy3Q")
DATABASE_URL = os.environ.get("postgresql://neondb_owner:npg_KrzFJf50BqGO@ep-young-thunder-bi1bc89a-pooler.c-5.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require")

client = genai.Client(api_key=GEMINI_API_KEY)

# --- DATABASE SETUP ---
def get_conn():
    return psycopg2.connect(DATABASE_URL)

def init_db():
    if not DATABASE_URL:
        return
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS memories (
            id SERIAL PRIMARY KEY,
            fact TEXT UNIQUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS chat_history (
            id SERIAL PRIMARY KEY,
            role TEXT,
            content TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)
    conn.commit()
    cur.close()
    conn.close()

init_db()

# --- MEMORY TOOLS ---
def save_memory(fact: str) -> str:
    """Save an important permanent fact, preference, or detail about the user."""
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO memories (fact) VALUES (%s) ON CONFLICT (fact) DO NOTHING;",
        (fact.strip(),)
    )
    conn.commit()
    cur.close()
    conn.close()
    return f"Saved to permanent memory: {fact}"

def get_all_memories() -> list[str]:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT fact FROM memories ORDER BY id ASC;")
    rows = [r[0] for r in cur.fetchall()]
    cur.close()
    conn.close()
    return rows

def get_recent_history(limit: int = 12) -> list[dict]:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT role, content FROM chat_history ORDER BY id DESC LIMIT %s;", (limit,))
    rows = [{"role": r[0], "content": r[1]} for r in reversed(cur.fetchall())]
    cur.close()
    conn.close()
    return rows

def log_message(role: str, content: str):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO chat_history (role, content) VALUES (%s, %s);",
        (role, content)
    )
    conn.commit()
    cur.close()
    conn.close()

class ChatRequest(BaseModel):
    message: str

@app.get("/health")
async def health():
    return {"status": "online", "time": datetime.utcnow().isoformat()}

@app.post("/chat")
async def chat(req: ChatRequest):
    if not GEMINI_API_KEY or not DATABASE_URL:
        raise HTTPException(status_code=500, detail="Missing GEMINI_API_KEY or DATABASE_URL.")

    memories = get_all_memories()
    memory_block = "\n".join(f"- {m}" for m in memories) if memories else "No saved facts yet."

    system_instruction = f"""
You are JARVIS, a loyal, sharp, and highly capable personal AI assistant.
- Always address the user as "sir".
- Keep responses concise, natural for voice playback, and actionable unless asked for deep technical detail.
- When the user shares personal preferences, ongoing projects, schedules, or facts worth remembering long-term, call the `save_memory` tool immediately.

PERMANENT MEMORY ABOUT SIR:
{memory_block}
"""

    history = get_recent_history(limit=10)
    contents = [
        types.Content(role=m["role"], parts=[types.Part.from_text(text=m["content"])])
        for m in history
    ]
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=req.message)]))

    try:
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                tools=[save_memory],
                temperature=0.7,
            ),
        )
        reply_text = response.text or "Done, sir."
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    log_message("user", req.message)
    log_message("model", reply_text)

    return {"reply": reply_text, "memories_count": len(memories)}

@app.get("/", response_class=HTMLResponse)
async def web_ui():
    return """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>J.A.R.V.I.S.</title>
<style>
  body { background: #070b14; color: #38bdf8; font-family: 'Segoe UI', monospace; display: flex; flex-direction: column; height: 100vh; margin: 0; }
  header { padding: 16px; text-align: center; border-bottom: 1px solid #1e293b; letter-spacing: 4px; font-weight: bold; }
  #chat { flex: 1; overflow-y: auto; padding: 20px; display: flex; flex-direction: column; gap: 12px; }
  .msg { max-width: 80%; padding: 12px 16px; border-radius: 10px; line-height: 1.5; white-space: pre-wrap; }
  .user { align-self: flex-end; background: #0f172a; border: 1px solid #0284c7; color: #e0f2fe; }
  .jarvis { align-self: flex-start; background: #082f49; border: 1px solid #38bdf8; color: #f0f9ff; }
  #controls { display: flex; gap: 10px; padding: 16px; border-top: 1px solid #1e293b; background: #0b1120; }
  input { flex: 1; padding: 12px; border-radius: 8px; border: 1px solid #38bdf8; background: #0f172a; color: white; font-size: 16px; }
  button { padding: 12px 18px; border-radius: 8px; border: none; background: #0284c7; color: white; font-weight: bold; cursor: pointer; }
  button:hover { background: #0369a1; }
</style>
</head>
<body>
<header>J.A.R.V.I.S. // ONLINE</header>
<div id="chat"></div>
<div id="controls">
  <input id="input" type="text" placeholder="Speak or type a command, sir..." onkeydown="if(event.key==='Enter') sendMsg()">
  <button onclick="startVoice()">🎙️</button>
  <button onclick="sendMsg()">Send</button>
</div>
<script>
const chat = document.getElementById('chat');
const input = document.getElementById('input');

function appendMsg(text, cls) {
  const div = document.createElement('div');
  div.className = 'msg ' + cls;
  div.innerText = text;
  chat.appendChild(div);
  chat.scrollTop = chat.scrollHeight;
}

function speak(text) {
  if ('speechSynthesis' in window) {
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.rate = 1.05;
    window.speechSynthesis.speak(u);
  }
}

async function sendMsg() {
  const text = input.value.trim();
  if (!text) return;
  input.value = '';
  appendMsg(text, 'user');
  try {
    const res = await fetch('/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text })
    });
    const data = await res.json();
    appendMsg(data.reply || data.detail, 'jarvis');
    if (data.reply) speak(data.reply);
  } catch (e) {
    appendMsg('Connection error, sir.', 'jarvis');
  }
}

function startVoice() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) return alert('Voice recognition not supported in this browser.');
  const rec = new SpeechRecognition();
  rec.lang = 'en-IN';
  rec.onresult = (e) => {
    input.value = e.results[0][0].transcript;
    sendMsg();
  };
  rec.start();
}
</script>
</body>
</html>
"""
