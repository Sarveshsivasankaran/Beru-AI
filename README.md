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
- **🎤 Voice Command (Whisper)**: Native voice input with dual-engine transcription. Uses OpenAI Whisper API for speed or a local Whisper model (`base`/`tiny`) for privacy.
- **💓 Shadow Presence**: Real-time heartbeat monitor that indicates "Shadow Realm Online/Offline" with dynamic visual feedback.
- **⏹️ Stop Response**: Instantly interrupt Beru's processing with a dedicated stop command during long generations.
- **🧠 Master Profile (Permanent Memory)**: Automatically extracts and remembers your technical interests, expertise, and project goals across sessions.
- **🖼️ Multi-modal Mastery**: Native support for image analysis and vision-based technical tasks.
- **🔌 Model Agnostic**: Seamlessly switch between local models via **Ollama** and cloud models like **OpenAI GPT-4o**.
- **🔒 Secure Auth**: Integrated with Google OAuth and session-based security hardening.

---

## 🏛️ Tech Stack

- **Backend**: Python 3.11, [FastAPI](https://fastapi.tiangolo.com/)
- **Orchestration**: [LangChain](https://www.langchain.com/)
- **Transcription**: [OpenAI Whisper](https://github.com/openai/whisper) (API & Local)
- **Database**: SQLite (SQLAlchemy)
- **Frontend**: Vanilla JS, Modern CSS (Solo Leveling Aesthetic)
- **Communications**: [python-telegram-bot](https://python-telegram-bot.org/)

---

## 📂 Repository Structure

```text
├── beru_bot.py        # Core Engine: FastAPI, Telegram & LangChain logic
├── config.py          # Configuration management (.env loader)
├── .env.example       # Template for environment variables
├── requirements.txt   # Python dependencies
├── index.html         # Main Web Interface (SPA)
├── login.html         # Authorization gateway
├── beru.db            # SQLite Persistence (Auto-generated)
└── images/            # Static assets and UI icons
```

---

## 🚀 Getting Started

### 1. Prerequisites
- **Python**: 3.11 or higher
- **FFmpeg**: Required for local voice transcription.
- **Ollama**: (Optional for local models) [ollama.com](https://ollama.com)
- **OpenAI Key**: (Optional) For GPT-4o and Whisper API.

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

# Transcription Settings
WHISPER_MODEL=base  # Options: tiny, base, small, medium

# Security
SECRET_KEY=your-secure-secret-key
ALLOWED_ORIGINS=http://localhost:8000,http://127.0.0.1:5500
```

### 4. Arise!
Start the engine:
```bash
python beru_bot.py
```
- **Web UI**: Access at `http://localhost:8000`
- **Telegram**: Talk to your configured bot directly.

---

## 🛡️ License

This project is licensed under the **MIT License**.

---

*“Even if my physical body is destroyed, my loyalty to the Shadow Monarch will never falter.”*
