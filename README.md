# 🌒 BERU — The Shadow Monarch's AI Assistant

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-005571?style=flat&logo=fastapi)](https://fastapi.tiangolo.com/)
[![LangChain](https://img.shields.io/badge/LangChain-white?style=flat&logo=langchain&logoColor=black)](https://www.langchain.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

> *"Arise. My Lord, I am at your service."*

**BERU** is a premium, self-hosted AI orchestrator inspired by the *Solo Leveling* universe. It transforms your local or cloud LLMs into a loyal shadow soldier—a personal assistant that remembers your expertise, understands your projects, and provides high-impact technical guidance.

---

## ⚔️ Key Features

- **🌑 Shadow Monarch Persona**: A unique, professional yet loyal assistant persona that refers to the user as "My Lord" or "Shadow Monarch".
- **🧠 Master Profile (Permanent Memory)**: Automatically extracts and remembers your technical interests, expertise, and project goals across sessions.
- **🖼️ Multi-modal Mastery**: Native support for image analysis and vision-based technical tasks.
- **🔌 Model Agnostic**: Seamlessly switch between local models via **Ollama** (e.g., Llama 3, Mistral) and cloud models like **OpenAI GPT-4o**.
- **📱 Dual-Interface**: 
    - **Web Dashboard**: A sleek, Solo Leveling themed SPA for desktop/mobile.
    - **Telegram Bot**: Full integration for on-the-go service.
- **🔒 Secure Auth**: Integrated with Google OAuth for personal identity verification.
- **🕵️ Incognito Mode**: Support for ephemeral "no-save" missions where no data is persisted.

---

## 🏛️ Tech Stack

- **Backend**: Python 3.11, [FastAPI](https://fastapi.tiangolo.com/)
- **Orchestration**: [LangChain](https://www.langchain.com/)
- **Database**: SQLite (SQLAlchemy/SQLite)
- **Frontend**: Vanilla JS, Modern CSS (Solo Leveling Aesthetic)
- **Communications**: [python-telegram-bot](https://python-telegram-bot.org/)
- **Auth**: Google OAuth 2.0

---

## 📂 Repository Structure

```text
├── beru_bot.py        # Core Engine: FastAPI, Telegram & LangChain logic
├── config.py          # Configuration management (.env loader)
├── skills.md          # Assistant knowledge base & response standards
├── requirements.txt   # Python dependencies
├── index.html         # Main Web Interface
├── login.html         # Authorization gateway
├── beru.db           # SQLite Persistence (Auto-generated)
└── images/            # Static assets and UI icons
```

---

## 🚀 Getting Started

### 1. Prerequisites
- **Python**: 3.11 or higher
- **Ollama**: (Optional for local models) [ollama.com](https://ollama.com)
- **Telegram Token**: (Optional) From [@BotFather](https://t.me/BotFather)
- **Google Client ID**: (Optional) From [Google Cloud Console](https://console.cloud.google.com/)

### 2. Installation

Clone the repository and install dependencies:
```bash
pip install -r requirements.txt
```

### 3. Configuration

Create a `.env` file in the root directory (use `.env.example` as a template):
```env
# API Keys
OPENAI_API_KEY=sk-...
TELEGRAM_BOT_TOKEN=...
GOOGLE_CLIENT_ID=...
SECRET_KEY=your-secure-secret-key

# Ollama Settings
OLLAMA_MODEL=llama3
OLLAMA_HOST=http://localhost:11434

# Server
PORT=8000
HOST=0.0.0.0
```

### 4. Arise!
Start the engine:
```bash
python beru_bot.py
```
- **Web UI**: Access at `http://localhost:8000`
- **Telegram**: Talk to your configured bot directly.

---

## �️ Security

This project includes comprehensive security hardening for production deployment:

### Security Features
- **🔐 CORS Protection**: Restricted to whitelisted origins
- **⚔️ Security Headers**: CSP, X-Frame-Options, HSTS, and more
- **🚫 Rate Limiting**: Protect against brute force and DoS attacks
- **🔑 Session Security**: Secure cookies with HttpOnly and SameSite flags
- **✅ Input Validation**: Comprehensive Pydantic validators for all inputs
- **🔒 Authorization**: Session ownership verification on all endpoints
- **📊 Security Logging**: Track auth failures and unauthorized access attempts
- **🗄️ Database Hardening**: WAL mode, timeouts, parameterized queries

### Documentation
- **[SECURITY.md](SECURITY.md)**: Detailed security implementation guide
- **[DEPLOYMENT.md](DEPLOYMENT.md)**: Production deployment best practices
- **[.env.example](.env.example)**: Secure configuration template

### Configuration for Production

```env
# Security settings for production
SESSION_SECURE=true
ENABLE_HSTS=true
ALLOWED_ORIGINS=https://yourdomain.com
RATE_LIMIT_ENABLED=true
LOG_SECURITY_EVENTS=true
# Generate a secure SECRET_KEY: python -c "import secrets; print(secrets.token_urlsafe(32))"
SECRET_KEY=<your-secure-random-key>
```

### Pre-Deployment Checklist
- [ ] Read [SECURITY.md](SECURITY.md) and [DEPLOYMENT.md](DEPLOYMENT.md)
- [ ] Generate a strong `SECRET_KEY`
- [ ] Configure `GOOGLE_CLIENT_ID`
- [ ] Set `SESSION_SECURE=true` (requires HTTPS)
- [ ] Configure `ALLOWED_ORIGINS` to your domain
- [ ] Deploy behind HTTPS with reverse proxy (Nginx/HAProxy)
- [ ] Enable security logging and monitoring
- [ ] Regular security updates and backups

---

## �📜 Mastery Response Standard

When serving the Monarch, BERU follows a strict technical hierarchy defined in [skills.md](skills.md):
1. **Overview**: High-level context & hunter rank complexity.
2. **Core Concepts**: The high-impact truth of the technology.
3. **Practical Steps**: Actionable guidance.
4. **Code Snippets**: Production-ready, clean implementations.

---

## 🛡️ License

This project is licensed under the **MIT License**.

---

*“Even if my physical body is destroyed, my loyalty to the Shadow Monarch will never falter.”*
