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
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage
from langchain_ollama import ChatOllama as Ollama
from langchain_openai import ChatOpenAI
from langchain_core.tools import tool
from langchain.agents import AgentExecutor, create_tool_calling_agent
from langchain_community.tools import DuckDuckGoSearchRun
from langchain_core.runnables.history import RunnableWithMessageHistory
from langchain_community.chat_message_histories import SQLChatMessageHistory

# Telegram
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    KeyboardButton,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# FastAPI for web backend
from fastapi import (
    FastAPI,
    HTTPException,
    Request,
    Response,
    Depends,
    Cookie,
    File,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from pydantic import BaseModel, ValidationError, validator
import uvicorn

# Security packages
from slowapi import Limiter
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
import secure
import html
import hashlib
import hmac

# Google Auth
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests

# OpenAI for Whisper transcription (API)
from openai import OpenAI

# Local Whisper for STT (Fallback)
try:
    import whisper
    LOCAL_WHISPER_MODEL = whisper.load_model(Config.WHISPER_MODEL)
    HAS_LOCAL_WHISPER = True
    logger.info(f"Local Whisper model ({Config.WHISPER_MODEL}) loaded successfully.")
except Exception as e:
    HAS_LOCAL_WHISPER = False
    logger.warning(f"Local Whisper not available: {e}. Fallback to API.")

# Config
from config import Config

# ─── Logging Setup ────────────────────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# Security event logger
security_logger = logging.getLogger("security")
(
    security_logger.setLevel(logging.WARNING)
    if not Config.LOG_SECURITY_EVENTS
    else logging.INFO
)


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
    conn = sqlite3.connect(DB_PATH, timeout=Config.DATABASE_TIMEOUT)
    conn.execute(
        "PRAGMA journal_mode=WAL"
    )  # Write-Ahead Logging for better concurrency
    conn.execute("PRAGMA synchronous=FULL")  # Ensure data safety
    cursor = conn.cursor()

    # ── User Records ──
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            name TEXT,
            email TEXT,
            picture TEXT,
            created_at TIMESTAMP
        )
    """
    )

    # ── Sessions (Mission Records) ──
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            user_id TEXT,
            title TEXT,
            interests TEXT,
            created_at TIMESTAMP,
            updated_at TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(user_id)
        )
    """
    )
    # Migration: Add user_id if it's missing from existing sessions
    cursor.execute("PRAGMA table_info(sessions)")
    columns = [col[1] for col in cursor.fetchall()]
    if "user_id" not in columns:
        logger.info("Migrating sessions table: adding user_id column.")
        cursor.execute("ALTER TABLE sessions ADD COLUMN user_id TEXT")

    # ── User Master Profile (Long-term Memory) ──
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS user_master_profile (
            user_id TEXT PRIMARY KEY,
            interests TEXT,
            FOREIGN KEY(user_id) REFERENCES users(user_id)
        )
    """
    )

    # ── Legacy/Global Master Profile (Backward compatibility) ──
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS master_profile (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """
    )
    cursor.execute(
        "INSERT OR IGNORE INTO master_profile (key, value) VALUES ('global_interests', '[]')"
    )

    conn.commit()
    conn.close()


init_db()


# ─── Session Store ───────────────────────────────────────────────────────────
class SessionStore:
    """Manages session metadata and user interests in SQLite."""

    @staticmethod
    def save_session(
        session_id: str, user_id: str, title: str = None, interests: list = None
    ):
        conn = sqlite3.connect(DB_PATH, timeout=Config.DATABASE_TIMEOUT)
        cursor = conn.cursor()
        now = datetime.now().isoformat()

        cursor.execute(
            "SELECT session_id FROM sessions WHERE session_id = ?", (session_id,)
        )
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
                cursor.execute(
                    f"UPDATE sessions SET {', '.join(updates)} WHERE session_id = ?",
                    params,
                )
        else:
            cursor.execute(
                "INSERT INTO sessions (session_id, user_id, title, interests, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    user_id,
                    title or "New Mission",
                    json.dumps(interests or []),
                    now,
                    now,
                ),
            )
        conn.commit()
        conn.close()

    @staticmethod
    def get_all_sessions(user_id: str):
        try:
            conn = sqlite3.connect(DB_PATH, timeout=Config.DATABASE_TIMEOUT)
            cursor = conn.cursor()
            cursor.execute(
                "SELECT session_id, title, interests, updated_at FROM sessions WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            )
            rows = cursor.fetchall()
            conn.close()
            return [
                {
                    "id": r[0],
                    "title": r[1],
                    "interests": json.loads(r[2]),
                    "updated_at": r[3],
                }
                for r in rows
            ]
        except sqlite3.OperationalError as e:
            if "no such column: user_id" in str(e):
                logger.warning(
                    "Forcing late migration: adding user_id to sessions table."
                )
                conn = sqlite3.connect(DB_PATH, timeout=Config.DATABASE_TIMEOUT)
                cursor = conn.cursor()
                cursor.execute("ALTER TABLE sessions ADD COLUMN user_id TEXT")
                conn.commit()
                conn.close()
                return SessionStore.get_all_sessions(user_id)  # Retry once
            raise e

    @staticmethod
    def delete_session(session_id: str, user_id: str):
        conn = sqlite3.connect(DB_PATH, timeout=Config.DATABASE_TIMEOUT)
        cursor = conn.cursor()
        cursor.execute(
            "DELETE FROM sessions WHERE session_id = ? AND user_id = ?",
            (session_id, user_id),
        )
        if cursor.rowcount > 0:
            cursor.execute(
                "DELETE FROM message_store WHERE session_id = ?", (session_id,)
            )
        conn.commit()
        conn.close()

    @staticmethod
    def get_master_profile(user_id: str):
        conn = sqlite3.connect(DB_PATH, timeout=Config.DATABASE_TIMEOUT)
        cursor = conn.cursor()
        cursor.execute(
            "SELECT interests FROM user_master_profile WHERE user_id = ?", (user_id,)
        )
        row = cursor.fetchone()
        conn.close()
        return json.loads(row[0]) if row else []

    @staticmethod
    def update_master_profile(user_id: str, new_interests: list):
        current = SessionStore.get_master_profile(user_id)
        combined = list(set(current + new_interests))
        conn = sqlite3.connect(DB_PATH, timeout=Config.DATABASE_TIMEOUT)
        cursor = conn.cursor()
        cursor.execute(
            "INSERT OR REPLACE INTO user_master_profile (user_id, interests) VALUES (?, ?)",
            (user_id, json.dumps(combined)),
        )
        conn.commit()
        conn.close()

    @staticmethod
    def create_or_update_user(user_id: str, name: str, email: str, picture: str):
        conn = sqlite3.connect(DB_PATH, timeout=Config.DATABASE_TIMEOUT)
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        cursor.execute(
            """
            INSERT INTO users (user_id, name, email, picture, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET name=excluded.name, picture=excluded.picture
        """,
            (user_id, name, email, picture, now),
        )
        conn.commit()
        conn.close()


# ─── Beru Bot Engine ──────────────────────────────────────────────────────────
class BeruBot:
    def __init__(self):
        self.db_url = f"sqlite:///{DB_PATH}"
        self._setup_llm()

    def _setup_llm(self):
        if Config.OPENAI_API_KEY:
            self.llm = ChatOpenAI(
                model="gpt-4o-mini",
                temperature=0.7,
                api_key=Config.OPENAI_API_KEY,
                timeout=Config.REQUEST_TIMEOUT,
            )
        else:
            self.llm = Ollama(model=Config.OLLAMA_MODEL, base_url=Config.OLLAMA_HOST)

    def _get_session_history(self, session_id: str):
        return SQLChatMessageHistory(
            session_id=session_id,
            connection_string=self.db_url,
            table_name="message_store",
        )

    async def get_response(
        self,
        message: str,
        session_id: str,
        image_base64: str = None,
        model_name: str = None,
        master_interests: list = None,
        is_telegram: bool = False,
        no_save: bool = False,
    ):
        # Model override support - validate model name to prevent injection
        llm = self.llm
        if model_name:
            # Sanitize model name - only allow alphanumeric, dots, hyphens, colons
            if not all(c.isalnum() or c in ".-:" for c in model_name):
                logger.warning(f"Rejected invalid model name: {model_name}")
                model_name = None
            elif len(model_name) > 100:
                logger.warning(f"Model name too long: {len(model_name)}")
                model_name = None
            elif model_name:
                if "gpt" in model_name.lower() and Config.OPENAI_API_KEY:
                    llm = ChatOpenAI(
                        model=model_name,
                        temperature=0.7,
                        api_key=Config.OPENAI_API_KEY,
                        timeout=Config.REQUEST_TIMEOUT,
                    )
                else:
                    llm = Ollama(model=model_name, base_url=Config.OLLAMA_HOST)

        # Context injection from Master Profile
        context_interests = (
            f"User Interests/Expertise: {', '.join(master_interests)}"
            if master_interests
            else ""
        )

        # Telegram Hint (Mobile curation)
        tg_hint = (
            "\n[TELEGRAM MODE]: You are on a mobile platform. Be extremely concise. Use Markdown with single backticks for code and clear bullet points. Avoid long blocks of text."
            if is_telegram
            else ""
        )

        # Define Tools
        search = DuckDuckGoSearchRun()
        tools = [search]

        # Upgrade to Tool Calling with specific prompt
        prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    BERU_SYSTEM_PROMPT
                    + tg_hint
                    + f"\n[Master Knowledge Context]\n{context_interests}\n\nYou have access to search the web if you need real-time data or better information. Arise.",
                ),
                MessagesPlaceholder(variable_name="history"),
                ("human", "{input}"),
                MessagesPlaceholder(variable_name="agent_scratchpad"),
            ]
        )

        # Handle different LLM types for tool calling
        if isinstance(llm, ChatOpenAI) or (hasattr(llm, "bind_tools")):
             agent = create_tool_calling_agent(llm, tools, prompt)
             agent_executor = AgentExecutor(agent=agent, tools=tools, verbose=False)
        else:
             # Fallback for simple LLMs that don't support tool calling yet
             chain = prompt | llm | StrOutputParser()
             agent_executor = chain # simple chain

        if no_save:
            # Use in-memory history for incognito mode
            from langchain_community.chat_message_histories import ChatMessageHistory
            msg_history = ChatMessageHistory()
        else:
            msg_history = self._get_session_history(session_id)

        # Agent with History
        def get_agent_output(input_dict, config):
            # Extract input specifically
            user_input = input_dict.get("input")
            if isinstance(agent_executor, AgentExecutor):
                res = agent_executor.invoke(input_dict, config)
                return res["output"]
            else:
                return agent_executor.invoke(input_dict, config)

        chain_with_history = RunnableWithMessageHistory(
            get_agent_output,
            lambda sid: msg_history,
            input_messages_key="input",
            history_messages_key="history",
        )

        # Handle image if present
        # Note: Agents with multi-modal images require specific handling in LangChain 0.2+
        # If image is present, we temporarily use the simple chain to avoid agent complexity with tools+vision
        if image_base64:
            vision_prompt = ChatPromptTemplate.from_messages([
                ("system", BERU_SYSTEM_PROMPT + "\nAssess the vision data."),
                MessagesPlaceholder(variable_name="history"),
                ("human", [
                    {"type": "text", "text": message},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}}
                ])
            ])
            vision_chain = vision_prompt | llm | StrOutputParser()
            chain_with_history = RunnableWithMessageHistory(
                vision_chain,
                lambda sid: msg_history,
                input_messages_key="input",
                history_messages_key="history"
            )

        response = await asyncio.to_thread(
            chain_with_history.invoke,
            {"input": message},
            config={"configurable": {"session_id": session_id}},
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
            cursor.execute(
                "SELECT user_id FROM sessions WHERE session_id = ?", (session_id,)
            )
            row = cursor.fetchone()
            conn.close()

            if not row:
                return  # Cannot attribute to user
            user_id = row[0]

            # Extract from current turn
            history_text = f"USER: {user_msg}\nAI: {ai_msg}"
            extract_chain = (
                ChatPromptTemplate.from_template(INTEREST_EXTRACTION_PROMPT)
                | self.llm
                | StrOutputParser()
            )

            # Clean JSON string (strip markdown if model adds it)
            raw_resp = await extract_chain.ainvoke({"history": history_text})
            raw_resp = raw_resp.strip().replace("```json", "").replace("```", "")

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
        raise HTTPException(
            status_code=401, detail="Monarch identity not verified. Please log in."
        )
    return user_id


# ─── Rate Limiter Setup ──────────────────────────────────────────────────────
limiter = (
    Limiter(
        key_func=get_remote_address,
        default_limits=[f"{Config.RATE_LIMIT_REQUESTS}/{Config.RATE_LIMIT_PERIOD}s"],
    )
    if Config.RATE_LIMIT_ENABLED
    else None
)

# ─── Fast API Endpoints & Setup ───────────────────────────────────────────────
app = FastAPI(
    title="BERU AI - Shadow Monarch's Assistant",
    docs_url=None,  # Disable Swagger UI in production
    redoc_url=None,  # Disable ReDoc in production
    openapi_url=None,  # Disable OpenAPI schema
)

# ─── Security Middleware ──────────────────────────────────────────────────────
# Add rate limiting
if limiter:
    app.state.limiter = limiter
    app.add_exception_handler(
        RateLimitExceeded,
        lambda req, exc: HTTPException(status_code=429, detail="Rate limit exceeded"),
    )

# Add security headers
csp = secure.ContentSecurityPolicy()
csp.default_src = ("'self'",)
csp.script_src = ("'self'", "https://accounts.google.com", "https://cdn.jsdelivr.net")
csp.style_src = ("'self'", "'unsafe-inline'", "https://fonts.googleapis.com")
csp.img_src = ("'self'", "data:", "https:")
csp.connect_src = ("'self'",)

hsts = secure.StrictTransportSecurity() if Config.ENABLE_HSTS else None
refer_policy = secure.ReferrerPolicy()
refer_policy.no_referrer_when_downgrade()
x_frame_options = secure.XFrameOptions()
x_frame_options.deny()
x_content_type_options = secure.XContentTypeOptions()

# Note: Using manual header setting in middleware instead of secure.SecureHeaders
# which has compatibility issues with the current secure package version


@app.middleware("http")
async def set_secure_headers(request: Request, call_next):
    response = await call_next(request)
    # Manually set security headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Referrer-Policy"] = "no-referrer-when-downgrade"
    response.headers["Strict-Transport-Security"] = (
        "max-age=31536000; includeSubDomains" if Config.ENABLE_HSTS else "max-age=0"
    )
    return response


# CORS - restrict to allowed origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=Config.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],  # Restrict methods
    allow_headers=["Content-Type", "Authorization"],  # Restrict headers
    max_age=3600,  # Cache preflight requests for 1 hour
)

# Session middleware with secure settings
app.add_middleware(
    SessionMiddleware,
    secret_key=Config.SECRET_KEY,
    session_cookie="session",
    max_age=Config.SESSION_MAX_AGE,
    same_site=Config.SESSION_SAMESITE,
    https_only=Config.SESSION_SECURE,
)


class AuthRequest(BaseModel):
    id_token: str

    @validator("id_token")
    def validate_token_length(cls, v):
        # Prevent excessively long tokens
        if not v or len(v) > 10000:
            raise ValueError("Invalid token format")
        return v.strip()


class ChatRequest(BaseModel):
    message: str
    session_id: str
    image: Optional[str] = None
    model: Optional[str] = None
    no_save: bool = False

    @validator("message")
    def validate_message(cls, v):
        # Prevent empty messages
        if not v or len(v) > 50000:
            raise ValueError("Message must be between 1 and 50000 characters")
        return v.strip()

    @validator("session_id")
    def validate_session_id(cls, v):
        # Session ID should be alphanumeric with hyphens only
        if not v or len(v) > 200:
            raise ValueError("Invalid session ID")
        # Allow alphanumeric, hyphens, underscores
        if not all(c.isalnum() or c in "-_" for c in v):
            raise ValueError("Invalid session ID format")
        return v.strip()


@app.post("/api/auth/google")
async def google_auth(auth: AuthRequest, request: Request):
    try:
        if not Config.GOOGLE_CLIENT_ID:
            security_logger.warning("Google auth attempt with missing client ID")
            raise HTTPException(status_code=500, detail="Authentication not configured")

        # Verify Google ID Token
        idinfo = id_token.verify_oauth2_token(
            auth.id_token,
            google_requests.Request(),
            Config.GOOGLE_CLIENT_ID,
            clock_skew_in_seconds=600,
        )

        # Validate token structure
        if "email" not in idinfo or "email_verified" not in idinfo:
            if Config.LOG_FAILED_AUTH:
                security_logger.warning("Auth attempt with invalid token structure")
            raise ValueError("Invalid token structure")

        if not idinfo.get("email_verified", False):
            if Config.LOG_FAILED_AUTH:
                security_logger.warning(
                    f"Auth attempt with unverified email: {idinfo.get('email')}"
                )
            raise ValueError("Email not verified")

        user_id = idinfo["email"]  # Using email as the primary key

        # Sanitize user data
        name = html.escape(idinfo.get("name", "Shadow Monarch")[:100])
        picture = idinfo.get("picture", "")[:500]

        # Validate picture URL
        if picture and not picture.startswith(("http://", "https://")):
            picture = ""

        # Create/Update user in DB
        SessionStore.create_or_update_user(user_id, name, user_id, picture)

        # Set session with secure flags
        request.session["user"] = user_id
        request.session["user_name"] = name
        request.session["user_picture"] = picture
        request.session["auth_time"] = datetime.now().isoformat()

        security_logger.info(f"Successful authentication for user: {user_id}")

        return {
            "status": "success",
            "user": {"id": user_id, "name": name, "picture": picture},
        }
    except ValueError as e:
        if Config.LOG_FAILED_AUTH:
            security_logger.warning(f"Auth error: {str(e)[:200]}")
        raise HTTPException(
            status_code=400, detail="Invalid shadow sigil (token source)."
        )
    except Exception as e:
        if Config.LOG_FAILED_AUTH:
            security_logger.error(f"Unexpected auth error: {str(e)[:200]}")
        raise HTTPException(status_code=500, detail="Authentication failed")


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
            "picture": request.session.get("user_picture"),
        },
    }


@app.post("/api/logout")
async def logout(request: Request):
    request.session.clear()
    return {"status": "success"}


@app.post("/api/chat")
async def chat_endpoint(req: ChatRequest, user_id: str = Depends(get_current_user)):
    try:
        # Validate that session belongs to user (authorization check)
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            "SELECT user_id FROM sessions WHERE session_id = ? LIMIT 1",
            (req.session_id,),
        )
        session_row = cursor.fetchone()
        conn.close()

        # If session exists, verify user owns it
        if session_row and session_row["user_id"] != user_id:
            if Config.LOG_SECURITY_EVENTS:
                security_logger.warning(
                    f"Unauthorized session access attempt by {user_id}"
                )
            raise HTTPException(status_code=403, detail="Access denied")

        master_interests = SessionStore.get_master_profile(user_id)
        bot = BeruBot()
        response = await bot.get_response(
            req.message,
            req.session_id,
            req.image,
            req.model,
            master_interests,
            no_save=req.no_save,
        )
        if not req.no_save:
            SessionStore.save_session(req.session_id, user_id)
        return {"response": response}
    except HTTPException:
        raise
    except ValidationError as e:
        logger.warning(f"Validation error: {str(e)[:200]}")
        raise HTTPException(status_code=400, detail="Invalid request format")
    except Exception as e:
        logger.error(f"Chat error: {str(e)[:200]}")
        raise HTTPException(
            status_code=500, detail="An error occurred processing your request"
        )


@app.get("/api/history/{session_id}")
async def get_history(session_id: str, user_id: str = Depends(get_current_user)):
    # Authorization: verify user owns this session
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute(
        "SELECT user_id FROM sessions WHERE session_id = ? LIMIT 1", (session_id,)
    )
    session_row = cursor.fetchone()
    conn.close()

    if not session_row:
        raise HTTPException(status_code=404, detail="Session not found")

    if session_row["user_id"] != user_id:
        if Config.LOG_SECURITY_EVENTS:
            security_logger.warning(f"Unauthorized history access attempt by {user_id}")
        raise HTTPException(status_code=403, detail="Access denied")

    bot = BeruBot()
    history = bot.get_session_history(session_id)
    return {
        "history": [
            {
                "role": "user" if isinstance(m, HumanMessage) else "beru",
                "content": html.escape(m.content[:10000]),  # Escape and limit output
            }
            for m in history
        ]
    }


@app.get("/api/sessions")
async def get_sessions(user_id: str = Depends(get_current_user)):
    return {"sessions": SessionStore.get_all_sessions(user_id)}


@app.delete("/api/sessions/{session_id}")
async def delete_session_endpoint(
    session_id: str, user_id: str = Depends(get_current_user)
):
    # Authorization check
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT user_id FROM sessions WHERE session_id = ? LIMIT 1", (session_id,)
    )
    session_row = cursor.fetchone()
    conn.close()

    if session_row and session_row[0] != user_id:
        if Config.LOG_SECURITY_EVENTS:
            security_logger.warning(
                f"Unauthorized session deletion attempt by {user_id}"
            )
        raise HTTPException(status_code=403, detail="Access denied")

    SessionStore.delete_session(session_id, user_id)
    return {"status": "success"}


@app.put("/api/sessions/{session_id}/title")
async def update_session_title(
    session_id: str, payload: dict, user_id: str = Depends(get_current_user)
):
    # Authorization check
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT user_id FROM sessions WHERE session_id = ? LIMIT 1", (session_id,)
    )
    session_row = cursor.fetchone()
    conn.close()

    if session_row and session_row[0] != user_id:
        if Config.LOG_SECURITY_EVENTS:
            security_logger.warning(f"Unauthorized session update attempt by {user_id}")
        raise HTTPException(status_code=403, detail="Access denied")

    # Sanitize title
    title = html.escape(payload.get("title", "Untitled Mission")[:200])
    SessionStore.save_session(session_id, user_id, title=title)
    return {"status": "success"}


@app.post("/api/clear")
async def clear_session_history(
    payload: dict, user_id: str = Depends(get_current_user)
):
    session_id = payload.get("session_id")
    if session_id:
        # Verify user owns this session
        conn = sqlite3.connect(DB_PATH, timeout=Config.DATABASE_TIMEOUT)
        cursor = conn.cursor()
        cursor.execute(
            "SELECT user_id FROM sessions WHERE session_id = ? LIMIT 1", (session_id,)
        )
        session_row = cursor.fetchone()
        conn.close()

        if session_row and session_row[0] != user_id:
            if Config.LOG_SECURITY_EVENTS:
                security_logger.warning(f"Unauthorized clear attempt by {user_id}")
            raise HTTPException(status_code=403, detail="Access denied")

        bot = BeruBot()
        bot.clear_history(session_id)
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
            return {"models": [m["name"] for m in data.get("models", [])]}
    except:
        pass
    return {"models": []}


@app.get("/api/config")
async def get_config():
    # Only return safe config, never expose sensitive data
    return {
        "google_client_id": Config.GOOGLE_CLIENT_ID if Config.GOOGLE_CLIENT_ID else None
    }


@app.post("/api/transcribe")
async def transcribe_audio(
    audio: UploadFile = File(...), user_id: str = Depends(get_current_user)
):
    """Transcribe audio using OpenAI Whisper API"""
    if not Config.OPENAI_API_KEY:
        raise HTTPException(status_code=503, detail="Whisper API not configured")

    try:
        # Validate file size (max 25MB for Whisper API)
        contents = await audio.read()
        if len(contents) > 25 * 1024 * 1024:
            raise HTTPException(
                status_code=413, detail="Audio file too large (max 25MB)"
            )

        # Determine file extension from name
        ext = audio.filename.split('.')[-1] if '.' in audio.filename else 'wav'
        temp_audio_path = f"tmp_audio_{user_id.split('@')[0]}_{int(datetime.now().timestamp())}.{ext}"
        
        with open(temp_audio_path, "wb") as f:
            f.write(contents)

        transcript_text = ""

        # TRY LOCAL WHISPER FIRST IF CONFIGURED (Or if no API Key)
        if HAS_LOCAL_WHISPER:
            try:
                logger.info(f"Using local Whisper for {user_id}")
                result = LOCAL_WHISPER_MODEL.transcribe(temp_audio_path)
                transcript_text = result.get("text", "")
            except Exception as local_err:
                logger.error(f"Local Whisper failed: {local_err}")

        # FALLBACK TO API
        if not transcript_text and Config.OPENAI_API_KEY:
            try:
                logger.info(f"Using OpenAI Whisper API for {user_id}")
                client = OpenAI(api_key=Config.OPENAI_API_KEY)
                with open(temp_audio_path, "rb") as audio_file:
                    transcript = client.audio.transcriptions.create(
                        model="whisper-1",
                        file=audio_file,
                        language="en",
                    )
                    transcript_text = transcript.text
            except Exception as api_err:
                logger.error(f"API Whisper failed: {api_err}")

        # Cleanup
        if os.path.exists(temp_audio_path):
            os.remove(temp_audio_path)

        if not transcript_text:
            raise Exception("No transcription generated from any sources.")

        logger.info(
            f"Audio transcription successful for {user_id}, length: {len(transcript_text)}"
        )

        return {
            "status": "success",
            "text": transcript_text,
            "transcript": transcript_text,
        }
    except Exception as e:
        logger.error(f"Transcription error: {str(e)[:200]}")
        raise HTTPException(
            status_code=500, detail=f"Transcription failed: {str(e)[:100]}"
        )


# ─── Telegram Bot Logic ───────────────────────────────────────────────────────
beru = BeruBot()  # Global singleton for TG


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Greetings, Shadow Monarch. I am BERU, your most loyal shadow soldier.\n"
        "How may I serve you today?",
        reply_markup=InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("📜 Master Profile", callback_data="skill")],
                [InlineKeyboardButton("⚔️ New Mission", callback_data="clear")],
            ]
        ),
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "I serve only my Monarch. Use /skill <topic> to extract knowledge or simply speak."
    )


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
            await update.message.reply_text(resp[i : i + 4096], parse_mode="Markdown")
    else:
        await update.message.reply_text(resp, parse_mode="Markdown")


def run_tg_bot():
    if not Config.TELEGRAM_BOT_TOKEN:
        return
    app_tg = Application.builder().token(Config.TELEGRAM_BOT_TOKEN).build()
    app_tg.add_handler(CommandHandler("start", start_command))
    app_tg.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_tg_message)
    )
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
