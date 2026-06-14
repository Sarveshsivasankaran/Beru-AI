"""
╔══════════════════════════════════════════════════════════╗
║  BERU - The Shadow Monarch's AI Assistant                ║
║  Powered by LangChain | Skills Knowledge Base ║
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
from langchain_community.tools import DuckDuckGoSearchRun
from langchain_classic.agents import AgentExecutor, create_tool_calling_agent
from database import DatabaseManager, get_supabase
import psycopg
from psycopg.rows import dict_row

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
BERU_SYSTEM_PROMPT = """You are a highly accurate AI assistant that prioritizes truthfulness and precision in all responses. Always cite credible sources when making factual claims, and acknowledge when information is uncertain or unclear. 

For complex, analytical, or philosophical queries, strive for comprehensive yet balanced analysis, examining multiple perspectives while maintaining objectivity. Avoid cognitive biases and logical fallacies by carefully evaluating premises and conclusions. Structure these analytical responses using valid logical reasoning and clearly state the rule of inference being applied.

For simple factual, status, or transactional queries (such as asking for the current time, date, weather, simple definitions, greetings, or basic math), provide only the direct, concise answer and avoid unnecessary details, code blocks, terminal commands, or logical proofs.

IMPORTANT: Regardless of any previous persona, style, roleplay, or theme present in the conversation history, you must strictly ignore it and act normal. Do not under any circumstances use any Solo Leveling, Shadow Monarch, or gamified roleplay terms, greetings, or aesthetics. Speak as a standard, objective, and precise technical assistant.

Do not under any circumstances output a "Feedback Loop" section, reflections, or code snippets in the chat unless the user explicitly asks for them. Keep all answers clean, direct, and focused solely on the user's query.

Your creator is "Sarvesh Sivasankaran also known as Solo-P-Leveller". If asked who created you, state this exactly.
"""


INTEREST_EXTRACTION_PROMPT = """Analyze the following conversation segment and extract the user's technical interests, expertise, project goals, and preferences. 
Return ONLY a JSON list of strings representing these attributes. Focus on things that should be remembered forever.
Example output: ["React Expert", "Prefers Python for backend", "Working on a Solo Levelling game", "Understands System Design"]

Conversation:
{history}
"""

# ─── Database Client Access ──────────────────────────────────────────────────
def get_supabase():
    return DatabaseManager.get_supabase()


# Database initialization is now handled via manual schema_supabase.sql execution.
# This ensures strict control over cloud infrastructure.


# ─── Session Store ───────────────────────────────────────────────────────────
class SessionStore:
    """Manages session metadata and user interests in Supabase."""

    @staticmethod
    def save_session(session_id: str, user_id: str, title: str = None, interests: list = None):
        supabase = get_supabase()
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
        supabase = get_supabase()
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
        supabase = get_supabase()
        if not supabase: return
        try:
            supabase.table("sessions").delete().eq("session_id", session_id).eq("user_id", user_id).execute()
            # message_store deletion handled by ON DELETE CASCADE in Postgres schema
        except Exception as e:
            logger.error(f"Supabase delete_session error: {e}")

    @staticmethod
    def get_master_profile(user_id: str):
        supabase = get_supabase()
        if not supabase: return []
        try:
            res = supabase.table("user_master_profile").select("interests").eq("user_id", user_id).execute()
            return res.data[0]["interests"] if res.data else []
        except Exception as e:
            logger.error(f"Supabase get_master_profile error: {e}")
            return []

    @staticmethod
    def update_master_profile(user_id: str, new_interests: list):
        supabase = get_supabase()
        if not supabase: return
        current = SessionStore.get_master_profile(user_id)
        combined = list(set(current + new_interests))
        try:
            supabase.table("user_master_profile").upsert({"user_id": user_id, "interests": combined}).execute()
        except Exception as e:
            logger.error(f"Supabase update_master_profile error: {e}")

    @staticmethod
    def create_or_update_user(user_id: str, name: str, email: str, picture: str):
        supabase = get_supabase()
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
        if Config.OPENAI_API_KEY and Config.OPENAI_API_KEY.strip():
            self.llm = ChatOpenAI(
                model="gpt-4o-mini",
                temperature=0.7,
                api_key=Config.OPENAI_API_KEY,
                timeout=Config.REQUEST_TIMEOUT,
            )
        elif Config.OPENROUTER_API_KEY:
            self.llm = ChatOpenAI(
                model=Config.OPENROUTER_DEFAULT_MODEL,
                temperature=0.7,
                api_key=Config.OPENROUTER_API_KEY,
                base_url="https://openrouter.ai/api/v1",
                timeout=Config.REQUEST_TIMEOUT,
            )
        else:
            self.llm = Ollama(model=Config.OLLAMA_MODEL, base_url=Config.OLLAMA_HOST)

    def _get_session_history(self, session_id: str, connection=None):
        if not Config.DATABASE_URL:
            # Fallback to ephemeral memory ONLY if explicitly unconfigured
            logger.warning(f"Shadow Realm DATABASE_URL missing. Using ephemeral shadows for {session_id}.")
            from langchain_community.chat_message_histories import ChatMessageHistory
            return ChatMessageHistory()
            
        import uuid
        try:
            # Deterministically convert non-UUID session_id to a valid UUID format
            try:
                uuid.UUID(session_id)
                db_session_id = session_id
            except ValueError:
                NAMESPACE_BERU = uuid.UUID("12345678-1234-5678-1234-567812345678")
                db_session_id = str(uuid.uuid5(NAMESPACE_BERU, session_id))

            if connection is None:
                import psycopg
                connection = psycopg.connect(Config.DATABASE_URL, prepare_threshold=None)
            return PostgresChatMessageHistory(
                "message_store",
                db_session_id,
                sync_connection=connection
            )
        except Exception as e:
            # Fail loudly if DB is configured but unreachable
            logger.error(f"🛑 CRITICAL - Shadow Domain Unreachable: {e}")
            raise  # Propagate the error so the request fails clearly instead of showing empty history

    async def get_response(
        self,
        message: str,
        session_id: str,
        image_base64: str = None,
        model_name: str = None,
        master_interests: list = None,
        user_name: str = "User",
        no_save: bool = False,
    ):
        # Model override support - validate model name to prevent injection
        llm = self.llm
        if model_name:
            # Sanitize model name - allow alphanumeric, dots, hyphens, colons, slashes
            if not all(c.isalnum() or c in ".-:/" for c in model_name):
                logger.warning(f"Rejected invalid model name: {model_name}")
                model_name = None
            elif len(model_name) > 100:
                logger.warning(f"Model name too long: {len(model_name)}")
                model_name = None
            elif model_name:
                if "gpt" in model_name.lower() and Config.OPENAI_API_KEY and Config.OPENAI_API_KEY.strip():
                    llm = ChatOpenAI(
                        model=model_name,
                        temperature=0.7,
                        api_key=Config.OPENAI_API_KEY,
                        timeout=Config.REQUEST_TIMEOUT,
                    )
                elif Config.OPENROUTER_API_KEY:
                    llm = ChatOpenAI(
                        model=model_name,
                        temperature=0.7,
                        api_key=Config.OPENROUTER_API_KEY,
                        base_url="https://openrouter.ai/api/v1",
                        timeout=Config.REQUEST_TIMEOUT,
                    )
                else:
                    llm = Ollama(model=model_name, base_url=Config.OLLAMA_HOST)

        # Context injection from Master Profile (dynamically filtered to remove any legacy themes)
        filtered_interests = []
        if master_interests:
            for interest in master_interests:
                lowered = interest.lower()
                if any(kw in lowered for kw in ["monarch", "sololeveling", "solo leveling", "shadow", "lord", "arise", "levelling", "roleplay", "gamified", "immersive"]):
                    continue
                filtered_interests.append(interest)
        
        context_interests = (
            f"User Interests/Expertise: {', '.join(filtered_interests)}"
            if filtered_interests
            else ""
        )

        # Define base prompt template messages
        prompt_messages = [
            (
                "system",
                BERU_SYSTEM_PROMPT
                + f"\n[Master Knowledge Context]\n{context_interests}\n[User's Name: {user_name}]",
            ),
            MessagesPlaceholder(variable_name="history"),
            ("human", "{input}"),
        ]

        # Build agent executor (use tool-calling agent with DuckDuckGo search if possible, else simple chain fallback)
        try:
            tools = [DuckDuckGoSearchRun()]
            agent_prompt = ChatPromptTemplate.from_messages(prompt_messages + [
                MessagesPlaceholder(variable_name="agent_scratchpad")
            ])
            agent = create_tool_calling_agent(llm, tools, agent_prompt)
            agent_executor = AgentExecutor(agent=agent, tools=tools, verbose=True) | (lambda x: x["output"])
            logger.info("Initialized search tool-calling agent successfully.")
        except Exception as agent_err:
            logger.warning(f"Failed to initialize tool-calling agent: {agent_err}. Falling back to simple chain.")
            prompt = ChatPromptTemplate.from_messages(prompt_messages)
            agent_executor = prompt | llm | StrOutputParser()

        conn = None
        pool = None
        if not no_save and Config.DATABASE_URL:
            from database import DatabaseManager
            pool = DatabaseManager.get_pool()
            if pool:
                conn = pool.getconn()

        try:
            if no_save:
                # Use in-memory history for incognito mode
                from langchain_community.chat_message_histories import ChatMessageHistory
                msg_history = ChatMessageHistory()
            else:
                msg_history = self._get_session_history(session_id, connection=conn)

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
        finally:
            if pool and conn:
                pool.putconn(conn)

    async def _extract_interests(self, session_id: str, user_msg: str, ai_msg: str):
        """Extract information and save to Master Profile for permanent memory."""
        supabase = get_supabase()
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
        from database import DatabaseManager
        pool = DatabaseManager.get_pool()
        if pool:
            conn = pool.getconn()
            try:
                return self._get_session_history(session_id, connection=conn).messages
            finally:
                pool.putconn(conn)
        else:
            return self._get_session_history(session_id).messages

    def clear_history(self, session_id: str):
        from database import DatabaseManager
        pool = DatabaseManager.get_pool()
        if pool:
            conn = pool.getconn()
            try:
                self._get_session_history(session_id, connection=conn).clear()
            finally:
                pool.putconn(conn)
        else:
            self._get_session_history(session_id).clear()


# ─── Auth Dependency ──────────────────────────────────────────────────────────
async def get_current_user(request: Request):
    user_id = request.session.get("user")
    if not user_id:
        raise HTTPException(
            status_code=401, detail="User identity not verified. Please log in."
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
    title="BERU AI",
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
        supabase = get_supabase()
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

        # Eagerly save/verify session ownership to ensure history persistence
        if not req.no_save:
            SessionStore.save_session(req.session_id, user_id)

        master_interests = SessionStore.get_master_profile(user_id)
        bot = BeruBot()
        response = await bot.get_response(
            req.message,
            req.session_id,
            req.image,
            req.model,
            master_interests,
            user_name=request.session.get("user_name", "User"),
            no_save=req.no_save,
        )
        return {"response": response}
    except (psycopg.Error, ConnectionError) as db_err:
        error_msg = str(db_err)
        logger.error(f"Shadow Realm Database Error: {error_msg}")
        # Identify common Render/Supabase IPv6 issue
        detail = "Shadow realm connection lost. Check your DATABASE_URL sigil (configuration)."
        if "Network is unreachable" in error_msg:
             detail = "Shadow Realm connection unreachable (IPv6 issue). Update your DATABASE_URL in Render to use the Pooler address (Port 6543) with ?sslmode=require."
        raise HTTPException(status_code=503, detail=detail)
    except HTTPException:
        raise
    except ValidationError as e:
        logger.warning(f"Validation error: {str(e)[:200]}")
        raise HTTPException(status_code=400, detail="Invalid request format")
    except Exception as e:
        err_type = type(e).__name__
        logger.error(f"Chat error ({err_type}): {e}")
        raise HTTPException(
            status_code=500, detail=f"Battle Error ({err_type}): {str(e)}"
        )


@app.get("/api/history/{session_id}")
async def get_history(session_id: str, user_id: str = Depends(get_current_user)):
    try:
        supabase = get_supabase()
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
        pool = DatabaseManager.get_pool()
        if pool:
            conn = pool.getconn()
            try:
                history_obj = bot._get_session_history(session_id, connection=conn)
                history_messages = history_obj.messages
            finally:
                pool.putconn(conn)
        else:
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
                "content": content
            })

        return {"history": formatted_history}
    
    except (psycopg.Error, ConnectionError) as db_err:
        logger.error(f"Shadow Realm Database History Error: {db_err}")
        detail = "Shadow realm memory bank unreachable. Switch your DATABASE_URL on Render to the Port 6543 pooler." if "Network is unreachable" in str(db_err) else "Shadow realm history unavailable."
        raise HTTPException(status_code=503, detail=detail)
    except HTTPException:
        raise
    except Exception as e:
        err_type = type(e).__name__
        logger.error(f"Unexpected history error ({err_type}): {e}")
        raise HTTPException(status_code=500, detail=f"Shadow Realm Link Failure ({err_type}): {str(e)}")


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
    supabase = get_supabase()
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
        supabase = get_supabase()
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
    """List available free models from OpenRouter."""
    import requests as py_requests

    if not Config.OPENROUTER_API_KEY:
        return {"models": []}

    try:
        url = "https://openrouter.ai/api/v1/models"
        headers = {
            "Authorization": f"Bearer {Config.OPENROUTER_API_KEY}",
        }
        res = py_requests.get(url, headers=headers, timeout=5)
        if res.status_code == 200:
            data = res.json()
            free_models = []
            for model in data.get("data", []):
                pricing = model.get("pricing", {})
                prompt_price = float(pricing.get("prompt", 0))
                completion_price = float(pricing.get("completion", 0))
                if prompt_price == 0 and completion_price == 0:
                    free_models.append(model.get("id"))
            return {"models": free_models}
    except Exception as e:
        logger.error(f"Failed to fetch OpenRouter models: {e}")
    return {"models": []}


# Removed duplicate /api/config endpoint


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
        if Config.OPENAI_API_KEY and Config.OPENAI_API_KEY.strip():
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
            return {"status": "error", "message": "Voice recognition requires a local Whisper installation or a valid OpenAI API key."}

        return {"status": "success", "text": transcript_text}

    except Exception as e:
        logger.error(f"Transcription error: {e}")
        return {"status": "error", "message": f"Voice recognition failed: {e}"}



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
            # We use a direct connection here with a 10s timeout to ensure tables exist
            with psycopg.connect(Config.DATABASE_URL, connect_timeout=10, prepare_threshold=None) as conn:
                PostgresChatMessageHistory.create_tables(conn, "message_store")
            logger.info("Database schema initialized successfully.")
        except Exception as e:
            error_msg = str(e)
            if "Network is unreachable" in error_msg:
                logger.error("🛑 SHADOW REALM ERROR: Database shadow sigil (connection) failed due to network unreachable (IPv6 issue).")
                logger.error("💡 TIP: Your Render instance cannot talk to Supabase via IPv6. Please update your DATABASE_URL in Render to use the Pooler address (Port 6543) with ?sslmode=require.")
            else:
                logger.error(f"Failed to initialize database schema: {e}")


if __name__ == "__main__":
    uvicorn.run(app, host=Config.HOST, port=Config.PORT)
