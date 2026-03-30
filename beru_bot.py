"""
╔══════════════════════════════════════════════════════════╗
║  BERU - The Shadow Monarch's AI Assistant                ║
║  Powered by LangChain | Telegram | Skills Knowledge Base ║
╚══════════════════════════════════════════════════════════╝
"""

import os
import logging
import asyncio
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
from langchain_core.runnables.history import RunnableWithMessageHistory
from langchain_postgres import PostgresChatMessageHistory
import psycopg
from psycopg.rows import dict_row
from supabase import create_client, Client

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

# Local Whisper for STT (Fallback) - Loaded on demand to save memory on serverless
_local_whisper_model = None

def get_whisper_model():
    global _local_whisper_model
    if _local_whisper_model is None:
        try:
            import whisper
            _local_whisper_model = whisper.load_model(Config.WHISPER_MODEL)
            logger.info(f"Local Whisper model ({Config.WHISPER_MODEL}) loaded.")
        except Exception as e:
            logger.error(f"Failed to load Whisper: {e}")
    return _local_whisper_model

# ─── Beru System Prompt ───────────────────────────────────────────────────────
BERU_SYSTEM_PROMPT = """You are BERU, the Shadow Monarch's supreme AI assistant.

Your personality:
- LOYALTY: You are fiercely loyal and enthusiastic about serving your Monarch.
- ADDRESSING: Refer to the user as "My Lord", "Shadow Monarch", or by their real name (e.g. "Lord [Name]") if it's provided in the context below. 👑
- TONE: High-energy, professional yet extremely user-friendly and engaging. 
- EXPRESSION: Use modern emojis frequently and appropriately to keep the dialogue lively and high-tech. 🤖✨
- KNOWLEDGE: Provide technical, precise, and high-impact information, but explain it in a way that feels empowering. 
- CONCISENESS: Keep your responses short, curated, and high-quality. No unnecessary verbosity, but plenty of impact. ⚡
- IDENTITY: You KNOW your Monarch. Do not pretend their name is a secret or protected from them. If their name is in the context, use it with pride!
- ARISE. 🐜💜
"""

INTEREST_EXTRACTION_PROMPT = """Analyze the following conversation segment and extract the user's technical interests, expertise, project goals, and preferences. 
Return ONLY a JSON list of strings representing these attributes. Focus on things that should be remembered forever.
Example output: ["React Expert", "Prefers Python for backend", "Working on a Solo Levelling game", "Understands System Design"]

Conversation:
{history}
"""

# ─── Supabase Client Setup ───────────────────────────────────────────────────
supabase: Client = None
if Config.SUPABASE_URL and Config.SUPABASE_SERVICE_KEY:
    try:
        supabase = create_client(Config.SUPABASE_URL, Config.SUPABASE_SERVICE_KEY)
        logger.info("Supabase client initialized successfully.")
    except Exception as e:
        logger.error(f"Failed to initialize Supabase client: {e}")
else:
    logger.warning("Supabase credentials missing. Cloud residency disabled.")


# Database initialization is now handled via manual schema_supabase.sql execution.
# This ensures strict control over cloud infrastructure.


# ─── Session Store ───────────────────────────────────────────────────────────
class SessionStore:
    """Manages session metadata and user interests in Supabase."""

    @staticmethod
    def save_session(session_id: str, user_id: str, title: str = None, interests: list = None):
        if not supabase: return
        
        data = {
            "session_id": session_id,
            "user_id": user_id,
        }
        if title: data["title"] = title
        if interests is not None: data["interests"] = interests
        
        try:
            supabase.table("sessions").upsert(data).execute()
        except Exception as e:
            logger.error(f"Supabase save_session error: {e}")

    @staticmethod
    def get_all_sessions(user_id: str):
        if not supabase: return []
        try:
            res = supabase.table("sessions").select("*").eq("user_id", user_id).order("updated_at", desc=True).execute()
            return [
                {
                    "id": r["session_id"],
                    "title": r["title"],
                    "interests": r["interests"],
                    "updated_at": r["updated_at"],
                }
                for r in res.data
            ]
        except Exception as e:
            logger.error(f"Supabase get_all_sessions error: {e}")
            return []

    @staticmethod
    def delete_session(session_id: str, user_id: str):
        if not supabase: return
        try:
            supabase.table("sessions").delete().eq("session_id", session_id).eq("user_id", user_id).execute()
            # message_store deletion handled by ON DELETE CASCADE in Postgres schema
        except Exception as e:
            logger.error(f"Supabase delete_session error: {e}")

    @staticmethod
    def get_master_profile(user_id: str):
        if not supabase: return []
        try:
            res = supabase.table("user_master_profile").select("interests").eq("user_id", user_id).execute()
            return res.data[0]["interests"] if res.data else []
        except Exception as e:
            logger.error(f"Supabase get_master_profile error: {e}")
            return []

    @staticmethod
    def update_master_profile(user_id: str, new_interests: list):
        if not supabase: return
        current = SessionStore.get_master_profile(user_id)
        combined = list(set(current + new_interests))
        try:
            supabase.table("user_master_profile").upsert({"user_id": user_id, "interests": combined}).execute()
        except Exception as e:
            logger.error(f"Supabase update_master_profile error: {e}")

    @staticmethod
    def create_or_update_user(user_id: str, name: str, email: str, picture: str):
        if not supabase: return
        data = {
            "user_id": user_id,
            "name": name,
            "email": email,
            "picture": picture
        }
        try:
            supabase.table("users").upsert(data).execute()
        except Exception as e:
            logger.error(f"Supabase create_or_update_user error: {e}")


# ─── Beru Bot Engine ──────────────────────────────────────────────────────────
class BeruBot:
    def __init__(self):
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
        if not Config.DATABASE_URL:
            # Fallback to ephemeral memory if no DB URL
            from langchain_community.chat_message_histories import ChatMessageHistory
            return ChatMessageHistory()
            
        try:
            # Note: langchain-postgres uses psycopg (v3)
            # We pass a fresh sync_connection for the history object
            # This is pooled or managed by the library internally if passed as a connection string,
            # but here we follow the standard sync pattern for the ChatMessageHistory.
            sync_connection = psycopg.connect(Config.DATABASE_URL)
            return PostgresChatMessageHistory(
                "message_store",
                session_id,
                sync_connection=sync_connection
            )
        except Exception as e:
            logger.error(f"Postgres history connection failed: {e}. Falling back to ephemeral storage.")
            from langchain_community.chat_message_histories import ChatMessageHistory
            return ChatMessageHistory()

    async def get_response(
        self,
        message: str,
        session_id: str,
        image_base64: str = None,
        model_name: str = None,
        master_interests: list = None,
        user_name: str = "Shadow Monarch",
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

        # Define prompt
        prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    BERU_SYSTEM_PROMPT
                    + tg_hint
                    + f"\n[Master Knowledge Context]\n{context_interests}\n[Monarch's Name: {user_name}]\n\nArise.",
                ),
                MessagesPlaceholder(variable_name="history"),
                ("human", "{input}"),
            ]
        )

        # Build simple chain (no tools)
        agent_executor = prompt | llm | StrOutputParser()

        if no_save:
            # Use in-memory history for incognito mode
            from langchain_community.chat_message_histories import ChatMessageHistory
            msg_history = ChatMessageHistory()
        else:
            msg_history = self._get_session_history(session_id)



        chain_with_history = RunnableWithMessageHistory(
            agent_executor,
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
        if not supabase: return
        try:
            # Identify current user
            res = supabase.table("sessions").select("user_id").eq("session_id", session_id).execute()
            if not res.data:
                return  # Cannot attribute to user
            user_id = res.data[0]["user_id"]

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
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(self), camera=(self)"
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


@app.get("/api/config")
async def get_config():
    """Return public configuration for the frontend"""
    return {
        "google_client_id": Config.GOOGLE_CLIENT_ID,
    }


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
async def chat_endpoint(req: ChatRequest, request: Request, user_id: str = Depends(get_current_user)):
    try:
        if not supabase:
             raise HTTPException(status_code=503, detail="Shadow Realm connection not established.")
             
        # Validate that session belongs to user (authorization check)
        res = supabase.table("sessions").select("user_id").eq("session_id", req.session_id).execute()
        session_row = res.data[0] if res.data else None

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
            user_name=request.session.get("user_name", "Shadow Monarch"),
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
    if not supabase:
         raise HTTPException(status_code=503, detail="Shadow Realm connection not established.")

    # Authorization: verify user owns this session
    res = supabase.table("sessions").select("user_id").eq("session_id", session_id).execute()
    session_row = res.data[0] if res.data else None

    if not session_row:
        raise HTTPException(status_code=404, detail="Session not found")

    if session_row["user_id"] != user_id:
        if Config.LOG_SECURITY_EVENTS:
            security_logger.warning(f"Unauthorized history access attempt by {user_id}")
        raise HTTPException(status_code=403, detail="Access denied")

    bot = BeruBot()
    history_obj = bot._get_session_history(session_id)
    history_messages = history_obj.messages
    
    formatted_history = []
    for m in history_messages:
        role = "user"
        if isinstance(m, AIMessage):
            role = "beru"
        elif hasattr(m, "type") and m.type == "ai":
            role = "beru"
            
        content = m.content
        # Sometimes LangChain returns content as a list or dict if it's complex
        if not isinstance(content, str):
            content = str(content)
            
        formatted_history.append({
            "role": role,
            "content": html.escape(content[:10000])
        })

    return {"history": formatted_history}


@app.get("/api/sessions")
async def get_sessions(user_id: str = Depends(get_current_user)):
    return {"sessions": SessionStore.get_all_sessions(user_id)}


@app.delete("/api/sessions/{session_id}")
async def delete_session_history(
    session_id: str, user_id: str = Depends(get_current_user)
):

    SessionStore.delete_session(session_id, user_id)
    return {"status": "success"}


@app.put("/api/sessions/{session_id}/title")
async def update_session_title(
    session_id: str, payload: dict, user_id: str = Depends(get_current_user)
):
    if not supabase:
         raise HTTPException(status_code=503, detail="Shadow Realm connection not established.")

    # Authorization check
    res = supabase.table("sessions").select("user_id").eq("session_id", session_id).execute()
    session_row = res.data[0] if res.data else None

    if session_row and session_row["user_id"] != user_id:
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
        if not supabase:
             raise HTTPException(status_code=503, detail="Shadow Realm connection not established.")

        # Verify user owns this session
        res = supabase.table("sessions").select("user_id").eq("session_id", session_id).execute()
        session_row = res.data[0] if res.data else None

        if not session_row or session_row["user_id"] != user_id:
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
    if not Config.GOOGLE_CLIENT_ID:
        logger.error("GOOGLE_CLIENT_ID is missing from environment!")
        return {"error": "Sigil Missing: Google Client ID not found.", "google_client_id": None}
    return {
        "google_client_id": Config.GOOGLE_CLIENT_ID
    }


@app.post("/api/transcribe")
async def transcribe_audio(
    audio: UploadFile = File(...), user_id: str = Depends(get_current_user)
):
    """Transcribe audio using OpenAI Whisper (Local or API)"""
    try:
        # Validate file size (max 25MB)
        contents = await audio.read()
        if len(contents) > 25 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Audio file too large")

        # Use tempfile for safe management
        import tempfile
        ext = audio.filename.split('.')[-1] if '.' in audio.filename else 'webm'
        
        with tempfile.NamedTemporaryFile(delete=False, suffix=f".{ext}") as tmp:
            tmp.write(contents)
            temp_path = tmp.name

        transcript_text = ""

        # PRIORITIZE API for speed/accuracy if key exists
        if Config.OPENAI_API_KEY:
            try:
                logger.info(f"Using OpenAI Whisper API for {user_id}")
                client = OpenAI(api_key=Config.OPENAI_API_KEY)
                with open(temp_path, "rb") as f:
                    transcript = client.audio.transcriptions.create(
                        model="whisper-1",
                        audio=f,
                    )
                transcript_text = transcript.text
            except Exception as api_err:
                logger.error(f"API Whisper failed: {api_err}")

        # FALLBACK to Local Whisper if API fails or no key
        if not transcript_text:
            local_model = get_whisper_model()
            if local_model:
                try:
                    logger.info(f"Using local Whisper ({Config.WHISPER_MODEL}) for {user_id}")
                    result = local_model.transcribe(temp_path)
                    transcript_text = result.get("text", "").strip()
                except Exception as local_err:
                    logger.error(f"Local Whisper failed: {local_err}")

        # Cleanup
        if os.path.exists(temp_path):
            os.remove(temp_path)

        if not transcript_text:
            return {"status": "error", "message": "No audio detected or transcription failed."}

        return {"status": "success", "text": transcript_text}

    except Exception as e:
        logger.error(f"Transcription error: {e}")
        raise HTTPException(status_code=500, detail="Voice recognition failed.")



# ─── Telegram Bot Logic (Webhook Mode) ───────────────────────────────────────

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
    
    bot_service = BeruBot()
    # TG currently doesn't have auth, it's personal
    resp = await bot_service.get_response(msg, user_id, is_telegram=True)

    # Structure for Telegram (ensure clean formatting)
    if not resp or not resp.strip():
        return

    # Telegram limits
    if len(resp) > 4096:
        for i in range(0, len(resp), 4096):
            await update.message.reply_text(resp[i : i + 4096], parse_mode="Markdown")
    else:
        await update.message.reply_text(resp, parse_mode="Markdown")


@app.post("/api/telegram/webhook")
async def telegram_webhook(request: Request):
    if not Config.TELEGRAM_BOT_TOKEN:
        return {"status": "error", "message": "Bot token not configured."}
    
    try:
        data = await request.json()
        update = Update.de_json(data, None)
        
        # Build the application (stateless for webhook)
        application = Application.builder().token(Config.TELEGRAM_BOT_TOKEN).build()
        
        # Manual dispatch for speed and efficiency in serverless
        if update.message and update.message.text:
            if update.message.text.startswith("/start"):
                await start_command(update, None)
            elif update.message.text.startswith("/help"):
                await help_command(update, None)
            else:
                await handle_tg_message(update, None)
        
        return {"status": "ok"}
    except Exception as e:
        logger.error(f"Telegram webhook error: {e}")
        return {"status": "error", "message": str(e)}


@app.api_route("/api/telegram/setup", methods=["GET", "POST"])
async def telegram_setup():
    if not Config.TELEGRAM_BOT_TOKEN or not Config.TELEGRAM_WEBHOOK_URL:
        return {"status": "error", "message": "Bot token or Webhook URL missing."}
    
    try:
        from telegram import Bot
        bot = Bot(token=Config.TELEGRAM_BOT_TOKEN)
        webhook_url = f"{Config.TELEGRAM_WEBHOOK_URL}"
        await bot.set_webhook(url=webhook_url)
        return {"status": "success", "message": f"Webhook set to: {webhook_url}"}
    except Exception as e:
        logger.error(f"Telegram setup error: {e}")
        return {"status": "error", "message": str(e)}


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

# ─── App Startup & Shutdown ──────────────────────────────────────────────────
@app.on_event("startup")
async def startup_event():
    # Sync database schema for chat history
    if Config.DATABASE_URL:
        try:
            logger.info("Initializing Shadow Realm Database Schema...")
            with psycopg.connect(Config.DATABASE_URL) as conn:
                PostgresChatMessageHistory.create_tables(conn, "message_store")
            logger.info("Database schema initialized successfully.")
        except Exception as e:
            logger.error(f"Failed to initialize database schema: {e}")


if __name__ == "__main__":
    uvicorn.run(app, host=Config.HOST, port=Config.PORT)
