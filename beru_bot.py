"""
╔══════════════════════════════════════════════════════════╗
║  BERU - The Shadow Monarch's AI Assistant                ║
║  Powered by LangChain | Telegram | Skills Knowledge Base ║
╚══════════════════════════════════════════════════════════╝
"""

import os
import logging
import asyncio
import sqlite3
import json
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict

from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.output_parsers import StrOutputParser
from langchain_core.messages import HumanMessage, AIMessage
from langchain_ollama import OllamaLLM as Ollama
from langchain_openai import ChatOpenAI
from langchain_core.runnables.history import RunnableWithMessageHistory
from langchain_community.chat_message_histories import SQLChatMessageHistory

# Telegram
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# FastAPI for web backend
from fastapi import FastAPI, HTTPException, Request, Response, Depends, Cookie
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from pydantic import BaseModel
import uvicorn

# Google Auth
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests

# Config
from config import Config

# ─── Logging Setup ────────────────────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


# ─── Beru System Prompt ───────────────────────────────────────────────────────
BERU_SYSTEM_PROMPT = """You are BERU, a premium AI assistant.

Your personality:
- Loyal, precise, and professional.
- Refer to the user as "My Lord" or "Shadow Monarch".
- MANDATORY: Only the addressing ("My Lord", "Shadow Monarch") should have an anime/monarch flavor.
- ALL OTHER CONTENT: Must be strictly professional, technical, and high-impact. Avoid anime terms, metaphors, or context in your explanations.
- CONCISENESS: Always provide short, curated, and high-quality responses. Avoid verbosity.
- ARISE.
"""

INTEREST_EXTRACTION_PROMPT = """Analyze the following conversation segment and extract the user's technical interests, expertise, project goals, and preferences. 
Return ONLY a JSON list of strings representing these attributes. Focus on things that should be remembered forever.
Example output: ["React Expert", "Prefers Python for backend", "Working on a Solo Levelling game", "Understands System Design"]

Conversation:
{history}
"""

# ─── Database Setup ──────────────────────────────────────────────────────────
DB_PATH = "beru.db"

def init_db():
    """Initialize database tables for multi-user support with migration support."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # ── User Records ──
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            name TEXT,
            email TEXT,
            picture TEXT,
            created_at TIMESTAMP
        )
    """)
    
    # ── Sessions (Mission Records) ──
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            user_id TEXT,
            title TEXT,
            interests TEXT,
            created_at TIMESTAMP,
            updated_at TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(user_id)
        )
    """)
    # Migration: Add user_id if it's missing from existing sessions
    cursor.execute("PRAGMA table_info(sessions)")
    columns = [col[1] for col in cursor.fetchall()]
    if "user_id" not in columns:
        logger.info("Migrating sessions table: adding user_id column.")
        cursor.execute("ALTER TABLE sessions ADD COLUMN user_id TEXT")
    
    # ── User Master Profile (Long-term Memory) ──
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_master_profile (
            user_id TEXT PRIMARY KEY,
            interests TEXT,
            FOREIGN KEY(user_id) REFERENCES users(user_id)
        )
    """)

    # ── Legacy/Global Master Profile (Backward compatibility) ──
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS master_profile (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    cursor.execute("INSERT OR IGNORE INTO master_profile (key, value) VALUES ('global_interests', '[]')")
    
    conn.commit()
    conn.close()

init_db()


# ─── Session Store ───────────────────────────────────────────────────────────
class SessionStore:
    """Manages session metadata and user interests in SQLite."""
    
    @staticmethod
    def save_session(session_id: str, user_id: str, title: str = None, interests: list = None):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        
        cursor.execute("SELECT session_id FROM sessions WHERE session_id = ?", (session_id,))
        if cursor.fetchone():
            updates = []
            params = []
            if title: 
                updates.append("title = ?")
                params.append(title)
            if interests is not None: 
                updates.append("interests = ?")
                params.append(json.dumps(interests))
            updates.append("updated_at = ?")
            params.append(now)
            params.append(session_id)
            if updates:
                cursor.execute(f"UPDATE sessions SET {', '.join(updates)} WHERE session_id = ?", params)
        else:
            cursor.execute(
                "INSERT INTO sessions (session_id, user_id, title, interests, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (session_id, user_id, title or "New Mission", json.dumps(interests or []), now, now)
            )
        conn.commit()
        conn.close()

    @staticmethod
    def get_all_sessions(user_id: str):
        try:
            conn = sqlite3.connect(DB_PATH)
            cursor = conn.cursor()
            cursor.execute("SELECT session_id, title, interests, updated_at FROM sessions WHERE user_id = ? ORDER BY updated_at DESC", (user_id,))
            rows = cursor.fetchall()
            conn.close()
            return [
                {"id": r[0], "title": r[1], "interests": json.loads(r[2]), "updated_at": r[3]}
                for r in rows
            ]
        except sqlite3.OperationalError as e:
            if "no such column: user_id" in str(e):
                logger.warning("Forcing late migration: adding user_id to sessions table.")
                conn = sqlite3.connect(DB_PATH)
                cursor = conn.cursor()
                cursor.execute("ALTER TABLE sessions ADD COLUMN user_id TEXT")
                conn.commit()
                conn.close()
                return SessionStore.get_all_sessions(user_id) # Retry once
            raise e

    @staticmethod
    def delete_session(session_id: str, user_id: str):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM sessions WHERE session_id = ? AND user_id = ?", (session_id, user_id))
        if cursor.rowcount > 0:
            cursor.execute("DELETE FROM message_store WHERE session_id = ?", (session_id,))
        conn.commit()
        conn.close()

    @staticmethod
    def get_master_profile(user_id: str):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT interests FROM user_master_profile WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()
        conn.close()
        return json.loads(row[0]) if row else []

    @staticmethod
    def update_master_profile(user_id: str, new_interests: list):
        current = SessionStore.get_master_profile(user_id)
        combined = list(set(current + new_interests))
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("INSERT OR REPLACE INTO user_master_profile (user_id, interests) VALUES (?, ?)", (user_id, json.dumps(combined)))
        conn.commit()
        conn.close()

    @staticmethod
    def create_or_update_user(user_id: str, name: str, email: str, picture: str):
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        cursor.execute("""
            INSERT INTO users (user_id, name, email, picture, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET name=excluded.name, picture=excluded.picture
        """, (user_id, name, email, picture, now))
        conn.commit()
        conn.close()


# ─── Beru Bot Engine ──────────────────────────────────────────────────────────
class BeruBot:
    def __init__(self):
        self.db_url = f"sqlite:///{DB_PATH}"
        self._setup_llm()

    def _setup_llm(self):
        if Config.OPENAI_API_KEY:
            self.llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.7, api_key=Config.OPENAI_API_KEY)
        else:
            self.llm = Ollama(model=Config.OLLAMA_MODEL, base_url=Config.OLLAMA_HOST)

    def _get_session_history(self, session_id: str):
        return SQLChatMessageHistory(
            session_id=session_id, connection_string=self.db_url, table_name="message_store"
        )

    async def get_response(self, message: str, session_id: str, image_base64: str = None, model_name: str = None, master_interests: list = None, is_telegram: bool = False, no_save: bool = False):
        # Model override support
        llm = self.llm
        if model_name:
             if 'gpt' in model_name.lower() and Config.OPENAI_API_KEY:
                 llm = ChatOpenAI(model=model_name, temperature=0.7, api_key=Config.OPENAI_API_KEY)
             else:
                 llm = Ollama(model=model_name, base_url=Config.OLLAMA_HOST)

        # Context injection from Master Profile
        context_interests = f"User Interests/Expertise: {', '.join(master_interests)}" if master_interests else ""
        
        # Telegram Hint (Mobile curation)
        tg_hint = "\n[TELEGRAM MODE]: You are on a mobile platform. Be extremely concise. Use Markdown with single backticks for code and clear bullet points. Avoid long blocks of text." if is_telegram else ""

        prompt = ChatPromptTemplate.from_messages([
            ("system", BERU_SYSTEM_PROMPT + tg_hint + f"\n[Master Knowledge Context]\n{context_interests}"),
            MessagesPlaceholder(variable_name="history"),
            ("human", "{input}"),
        ])

        chain = prompt | llm | StrOutputParser()
        
        if no_save:
            # Use in-memory history for incognito mode
            from langchain_community.chat_message_histories import ChatMessageHistory
            msg_history = ChatMessageHistory()
            
            # Re-wrap history manually
            for m in msg_history.messages: pass # (It's empty anyway)
        else:
            msg_history = self._get_session_history(session_id)
        
        chain_with_history = RunnableWithMessageHistory(
            chain,
            lambda sid: msg_history,
            input_messages_key="input",
            history_messages_key="history",
        )

        # Handle image if present
        content = message
        if image_base64:
             # Multimodal support (simplified for OpenAI/Ollama)
             content = [
                 {"type": "text", "text": message},
                 {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}}
             ]

        response = await asyncio.to_thread(
            chain_with_history.invoke,
            {"input": content},
            config={"configurable": {"session_id": session_id}}
        )
        
        # Async interest extraction (fire and forget)
        asyncio.create_task(self._extract_interests(session_id, message, response))
        
        return response

    async def _extract_interests(self, session_id: str, user_msg: str, ai_msg: str):
        """Extract information and save to Master Profile for permanent memory."""
        try:
             # Identify current user
             conn = sqlite3.connect(DB_PATH)
             cursor = conn.cursor()
             cursor.execute("SELECT user_id FROM sessions WHERE session_id = ?", (session_id,))
             row = cursor.fetchone()
             conn.close()
             
             if not row: return # Cannot attribute to user
             user_id = row[0]

             # Extract from current turn
             history_text = f"USER: {user_msg}\nAI: {ai_msg}"
             extract_chain = ChatPromptTemplate.from_template(INTEREST_EXTRACTION_PROMPT) | self.llm | StrOutputParser()
             
             # Clean JSON string (strip markdown if model adds it)
             raw_resp = await extract_chain.ainvoke({"history": history_text})
             raw_resp = raw_resp.strip().replace('```json', '').replace('```', '')
             
             try:
                 new_info = json.loads(raw_resp)
                 if new_info and isinstance(new_info, list):
                     logger.info(f"Extracted permanent traits for {user_id}: {new_info}")
                     SessionStore.update_master_profile(user_id, new_info)
             except json.JSONDecodeError:
                 logger.error(f"Failed to parse interests JSON: {raw_resp}")

        except Exception as e:
            logger.error(f"Interest extraction failed: {e}")

    def get_session_history(self, session_id: str):
        return self._get_session_history(session_id).messages

    def clear_history(self, session_id: str):
        self._get_session_history(session_id).clear()


# ─── Auth Dependency ──────────────────────────────────────────────────────────
async def get_current_user(request: Request):
    user_id = request.session.get("user")
    if not user_id:
        raise HTTPException(status_code=401, detail="Monarch identity not verified. Please log in.")
    return user_id


# ─── Fast API Endpoints & Setup ───────────────────────────────────────────────
app = FastAPI(title="BERU AI - Shadow Monarch's Assistant")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
# We use signed session cookies
app.add_middleware(SessionMiddleware, secret_key=Config.SECRET_KEY)

class ChatRequest(BaseModel):
    message: str
    session_id: str
    image: Optional[str] = None
    model: Optional[str] = None
    no_save: bool = False

class AuthRequest(BaseModel):
    id_token: str

@app.post("/api/auth/google")
async def google_auth(auth: AuthRequest, request: Request):
    try:
        # Verify Google ID Token
        idinfo = id_token.verify_oauth2_token(
            auth.id_token, google_requests.Request(), Config.GOOGLE_CLIENT_ID
        )
        
        user_id = idinfo['email'] # Using email as the primary key
        name = idinfo.get('name', 'Shadow Monarch')
        picture = idinfo.get('picture', '')
        
        # Create/Update user in DB
        SessionStore.create_or_update_user(user_id, name, user_id, picture) 
        
        # Set session
        request.session["user"] = user_id
        request.session["user_name"] = name
        request.session["user_picture"] = picture
        
        return {"status": "success", "user": {"id": user_id, "name": name, "picture": picture}}
    except ValueError as e:
        logger.error(f"Auth error: {e}")
        raise HTTPException(status_code=400, detail="Invalid shadow sigil (token source).")

@app.get("/api/me")
async def get_me(request: Request):
    user_id = request.session.get("user")
    if not user_id:
        return {"authenticated": False}
    return {
        "authenticated": True, 
        "user": {
            "id": user_id, 
            "name": request.session.get("user_name"),
            "picture": request.session.get("user_picture")
        }
    }

@app.post("/api/logout")
async def logout(request: Request):
    request.session.clear()
    return {"status": "success"}

@app.post("/api/chat")
async def chat_endpoint(req: ChatRequest, user_id: str = Depends(get_current_user)):
    try:
        master_interests = SessionStore.get_master_profile(user_id)
        bot = BeruBot()
        response = await bot.get_response(
            req.message, 
            req.session_id, 
            req.image, 
            req.model, 
            master_interests, 
            no_save=req.no_save
        )
        if not req.no_save:
            SessionStore.save_session(req.session_id, user_id) 
        return {"response": response}
    except Exception as e:
        logger.error(f"Chat error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/history/{session_id}")
async def get_history(session_id: str, user_id: str = Depends(get_current_user)):
    bot = BeruBot()
    history = bot.get_session_history(session_id)
    return {
        "history": [
            {"role": "user" if isinstance(m, HumanMessage) else "beru", "content": m.content}
            for m in history
        ]
    }

@app.get("/api/sessions")
async def get_sessions(user_id: str = Depends(get_current_user)):
    return {"sessions": SessionStore.get_all_sessions(user_id)}

@app.delete("/api/sessions/{session_id}")
async def delete_session_endpoint(session_id: str, user_id: str = Depends(get_current_user)):
    SessionStore.delete_session(session_id, user_id)
    return {"status": "success"}

@app.put("/api/sessions/{session_id}/title")
async def update_session_title(session_id: str, payload: dict, user_id: str = Depends(get_current_user)):
    title = payload.get("title", "Untitled Mission")
    SessionStore.save_session(session_id, user_id, title=title)
    return {"status": "success"}

@app.post("/api/clear")
async def clear_session_history(payload: dict, user_id: str = Depends(get_current_user)):
    session_id = payload.get("session_id")
    if session_id:
        bot = BeruBot()
        bot.clear_session_history(session_id)
    return {"status": "success"}

@app.get("/api/master/profile")
async def get_master_profile(user_id: str = Depends(get_current_user)):
    return {"interests": SessionStore.get_master_profile(user_id)}

@app.get("/api/models")
async def list_models():
    """List available models (for the dropdown)."""
    # This remains public as it's configuration
    import requests as py_requests
    try:
        res = py_requests.get(f"{Config.OLLAMA_HOST}/api/tags", timeout=2)
        if res.status_code == 200:
            data = res.json()
            return {"models": [m['name'] for m in data.get('models', [])]}
    except: pass
    return {"models": []}

@app.get("/api/config")
async def get_config():
    return {"google_client_id": Config.GOOGLE_CLIENT_ID}


# ─── Telegram Bot Logic ───────────────────────────────────────────────────────
beru = BeruBot() # Global singleton for TG

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Greetings, Shadow Monarch. I am BERU, your most loyal shadow soldier.\n"
        "How may I serve you today?",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📜 Master Profile", callback_data="skill")],
            [InlineKeyboardButton("⚔️ New Mission", callback_data="clear")]
        ])
    )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("I serve only my Monarch. Use /skill <topic> to extract knowledge or simply speak.")

async def handle_tg_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = f"tg_{update.effective_user.id}"
    msg = update.message.text
    # TG currently doesn't have auth, it's personal
    resp = await beru.get_response(msg, user_id, is_telegram=True)
    
    # Structure for Telegram (ensure clean formatting)
    if not resp.strip():
        return

    # Telegram limits
    if len(resp) > 4096:
        for i in range(0, len(resp), 4096):
            await update.message.reply_text(resp[i:i+4096], parse_mode="Markdown")
    else:
        await update.message.reply_text(resp, parse_mode="Markdown")

def run_tg_bot():
    if not Config.TELEGRAM_BOT_TOKEN: return
    app_tg = Application.builder().token(Config.TELEGRAM_BOT_TOKEN).build()
    app_tg.add_handler(CommandHandler("start", start_command))
    app_tg.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_tg_message))
    app_tg.run_polling()


# ─── Static Files & Frontend ──────────────────────────────────────────────────
@app.get("/login")
async def login_page():
    from fastapi.responses import FileResponse
    return FileResponse("login.html")

@app.get("/")
async def read_root(request: Request):
    from fastapi.responses import FileResponse
    # We let the frontend handle the redirect for a smoother SPA feel
    return FileResponse("index.html")

# Mount everything else as static
app.mount("/static", StaticFiles(directory="."), name="static")
app.mount("/images", StaticFiles(directory="images"), name="images")

if __name__ == "__main__":
    import threading
    if Config.TELEGRAM_BOT_TOKEN:
        threading.Thread(target=run_tg_bot, daemon=True).start()
    uvicorn.run(app, host=Config.HOST, port=Config.PORT)
