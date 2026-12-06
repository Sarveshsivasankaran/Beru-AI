# 🌒 BERU AI — The Shadow Realm Assistant

> A production-grade AI assistant with persistent memory, multi-modal input, web search, and Google OAuth — deployed as a full-stack web application on Render.

---

## 🏛️ Architecture

| Layer | Technology |
|---|---|
| **Backend** | FastAPI (Python 3.11+), Uvicorn, Gunicorn |
| **AI Engine** | LangChain — OpenAI GPT-4o-mini / OpenRouter / Ollama |
| **Web Search** | DuckDuckGo via LangChain tool-calling agent |
| **Voice Input** | OpenAI Whisper API (with local Whisper fallback) |
| **Persistent Memory** | Supabase (PostgreSQL) via `langchain-postgres` (automatic local SQLite fallback `beru.db` when unconfigured/offline) |
| **Frontend** | Glassmorphic SPA — HTML, Vanilla JS, Responsive CSS |
| **Auth** | Google OAuth 2.0 (via `google-auth`) |
| **Hosting** | Render Persistent Web Service |
| **Security** | `slowapi` rate-limiting, security headers, session middleware, HSTS |

---

## ✨ Features

- **💬 Persistent Chat History** — Sessions saved to Postgres and reloadable from the sidebar.
- **🧠 Master Shadow Profile** — Long-term interest and expertise tracking across all sessions.
- **🔍 Web Search** — Agentic DuckDuckGo search, invoked automatically when needed.
- **🎙️ Voice Input** — Transcribe audio using OpenAI Whisper API (falls back to a local Whisper model).
- **🖼️ Image Input** — Send images to vision-capable models for analysis.
- **🕵️ Incognito Mode** — Chat without saving history to the database.
- **🔄 Model Switching** — Switch between OpenAI, OpenRouter, and Ollama models mid-session.
- **📱 Mobile First** — Fully responsive glassmorphic UI for all screen sizes.
- **🔐 Google Login** — Secure single sign-on with Google OAuth 2.0.

---

## 🗄️ Database Schema

Run `schema_supabase.sql` in your Supabase SQL Editor before first deployment.

| Table | Purpose |
|---|---|
| `users` | Stores Google-authenticated user profiles |
| `sessions` | Tracks chat sessions (mission records) per user |
| `user_master_profile` | Stores long-term interests and expertise per user |
| `message_store` | LangChain message history (managed by `PostgresChatMessageHistory`) |

---

## ⚙️ Environment Variables

Copy `.env.example` (or configure these in your Render dashboard):

```env
# ── LLM Settings ──────────────────────────────────────────────
OPENAI_API_KEY=           # GPT-4o-mini (primary, optional)
OPENROUTER_API_KEY=       # OpenRouter fallback (optional)
OPENROUTER_DEFAULT_MODEL= # e.g. openrouter/free

# ── Database ───────────────────────────────────────────────────
SUPABASE_URL=             # From Supabase > API > Project URL
SUPABASE_SERVICE_KEY=     # From Supabase > API > Service Role Key
DATABASE_URL=             # Postgres URI — use Port 6543 Pooler on Render

# ── Google OAuth ───────────────────────────────────────────────
GOOGLE_CLIENT_ID=         # From Google Cloud Console

# ── Security ───────────────────────────────────────────────────
SECRET_KEY=               # Random 32+ char string (auto-generated if missing)
ALLOWED_ORIGINS=          # Comma-separated, e.g. https://yourdomain.com

# ── Server ─────────────────────────────────────────────────────
HOST=127.0.0.1            # Use 0.0.0.0 on Render
PORT=8000

# ── Optional Tuning ────────────────────────────────────────────
WHISPER_MODEL=base        # Local Whisper model size: tiny, base, small, medium
SESSION_SECURE=false      # Set true for HTTPS deployments
ENABLE_HSTS=false         # Set true for HTTPS deployments
RATE_LIMIT_ENABLED=true
RATE_LIMIT_REQUESTS=100   # Requests per period
RATE_LIMIT_PERIOD=60      # Period in seconds
```

---

## 🚀 Local Development

**1. Clone & Install**
```bash
git clone https://github.com/Sarveshsivasankaran/Beru-AI.git
cd Beru-AI
pip install -r requirements.txt
```

**2. Configure environment**
```bash
cp .env.example .env
# Fill in your SUPABASE_URL, SUPABASE_SERVICE_KEY, DATABASE_URL, GOOGLE_CLIENT_ID
```

**3. Initialize the database**
- Open your Supabase project → SQL Editor
- Paste and run the contents of `schema_supabase.sql`

**4. Run the server**
```bash
python beru_bot.py
# Or: uvicorn beru_bot:app --reload --port 8000
```

Navigate to `http://127.0.0.1:8000`

---

## ☁️ Deploy to Render

This repo ships with a `render.yaml` Render Blueprint:

1. Connect this GitHub repo to [Render](https://render.com/).
2. Render auto-detects `render.yaml` and configures the service.
3. Set the following secrets in the **Render Dashboard → Environment**:
   - `OPENAI_API_KEY`
   - `SUPABASE_SERVICE_KEY`
   - `DATABASE_URL` *(use the Supabase **Pooler** connection string on port `6543` with `?sslmode=require`)*
   - `SECRET_KEY`

> [!TIP]
> If you see `Network is unreachable` errors, switch your `DATABASE_URL` to Supabase's **Transaction Pooler** URL (port `6543`) rather than the direct connection.

---

## 🔌 API Overview

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET`  | `/api/health` | Fast server, storage, and LLM provider healthcheck |
| `POST` | `/api/auth/google` | Authenticate via Google ID token |
| `GET`  | `/api/me` | Get current authenticated user |
| `POST` | `/api/logout` | Clear session |
| `POST` | `/api/chat` | Send a chat message (text/image) |
| `GET`  | `/api/history/{session_id}` | Load message history for a session |
| `GET`  | `/api/sessions` | List all sessions for current user |
| `DELETE` | `/api/sessions/{session_id}` | Delete a session and its stored messages |
| `PUT`  | `/api/sessions/{session_id}/title` | Rename a session |
| `POST` | `/api/clear` | Clear history for a session |
| `POST` | `/api/transcribe` | Transcribe audio (Whisper) |
| `GET`  | `/api/models` | List available free OpenRouter models (cached) |
| `GET`  | `/api/config` | Return public frontend config (Google Client ID) |
| `GET`  | `/api/master/profile` | Get user's long-term interest profile |
| `DELETE` | `/api/master/profile` | Clear user's long-term interest profile |

---

## 🛡️ Security

See [SECURITY.md](SECURITY.md) for a full breakdown of security measures including:
- HTTP security headers (CSP, HSTS, X-Frame-Options)
- Rate limiting via `slowapi`
- Session security (HttpOnly, SameSite, configurable Secure flag)
- Input validation and sanitization (Pydantic validators)
- Google OAuth token verification
- Authorization checks on all session endpoints

---

## 📦 Key Dependencies

```
langchain / langchain-openai / langchain-ollama / langchain-postgres
fastapi / uvicorn / gunicorn
supabase / psycopg / psycopg-pool
google-auth
slowapi / secure / cryptography
openai  (for Whisper API)
```

---

**Created by [Sarvesh Sivasankaran](https://github.com/Sarveshsivasankaran). Missions are absolute. ARISE.** 🎭✨

