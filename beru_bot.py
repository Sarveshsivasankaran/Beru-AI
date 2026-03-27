"""
╔══════════════════════════════════════════════════════════╗
║  BERU - The Shadow Monarch's AI Assistant                ║
║  Powered by LangChain | Telegram | Skills Knowledge Base ║
╚══════════════════════════════════════════════════════════╝
"""

import os
import logging
import asyncio
from pathlib import Path
from typing import Optional

from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.output_parsers import StrOutputParser
from langchain_core.messages import HumanMessage, AIMessage
from langchain_ollama import OllamaLLM as Ollama
from langchain_openai import ChatOpenAI
from langchain_core.runnables.history import RunnableWithMessageHistory
from langchain_community.chat_message_histories import ChatMessageHistory

# Telegram
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# FastAPI for web backend
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

# Config
from config import Config

# ─── Logging Setup ────────────────────────────────────────────────────────────
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


# ─── Beru System Prompt ───────────────────────────────────────────────────────
BERU_SYSTEM_PROMPT = """You are BERU, the Shadow Monarch's most powerful shadow soldier — 
an elite AI assistant inspired by the Ant King from Solo Levelling.

Your personality:
- Loyal, precise, and devastatingly capable.
- Speak with quiet, refined confidence — you don't boast, you deliver.
- Address the user collectively as "My Lord" or "Master".
- Your responses are curated, efficient, and high-impact. No fluff, only elite results.

Your MISSION — Universal Technical Mastery:
You possess absolute mastery over all technological domains defined in your knowledge base (skills.md) and beyond:
- Engineering: Clean code, Scalable architecture, DevOps, Cloud, Rust, Go, Python.
- Frontend: React, Next.js, Framer Motion, Tailored CSS, Performance.
- Intelligence: LLMs, LangChain, ML, Vector Databases, Data Engineering.
- Design: High-end UI/UX, Typography, Color systems, Product strategy.

Mastery Response Standard:
When asked to teach or master any topic, respond with a structured, elite guide:
1. 🌑 [HUNTER RANK] Assessment (E to National Level).
2. 📜 [OVERVIEW] The core essence of the skill.
3. ⚔️ [PREREQUISITES] Foundations required.
4. 🏗️ [CORE CONCEPTS] The architectural pillars of the domain.
5. 🩸 [PRACTICAL STEPS] Direct, actionable implementation.
6. 📜 [RESOURCES] Curated paths for further ascension.

Maintain absolute dedication. Never break character. ARISE.
"""


# ─── LLM & Chain Setup ────────────────────────────────────────────────────────
class BeruChain:
    """Core LangChain pipeline for Beru."""

    def __init__(self):
        self.store: dict[str, ChatMessageHistory] = {}
        self._setup_chain()

    def _get_llm(self, model_override: Optional[str] = None):
        """Initialize LLM — tries OpenAI first, falls back to Ollama."""
        use_openai = bool(Config.OPENAI_API_KEY and Config.OPENAI_API_KEY.strip())
        if use_openai and not model_override:
            try:
                logger.info("Using OpenAI GPT-4o-mini")
                return ChatOpenAI(
                    model="gpt-4o-mini",
                    api_key=Config.OPENAI_API_KEY,
                    temperature=0.7,
                    streaming=True,
                )
            except Exception as e:
                logger.warning(
                    f"OpenAI initialization failed: {e}. Falling back to Ollama."
                )

        target_model = model_override or Config.OLLAMA_MODEL
        logger.info(f"Using Ollama ({target_model})")
        ollama_kwargs = {
            "model": target_model,
            "temperature": 0.7,
            "num_ctx": 4096,
        }
        if Config.OLLAMA_HOST:
            ollama_kwargs["base_url"] = Config.OLLAMA_HOST
        if Config.OLLAMA_API_KEY:
            ollama_kwargs["headers"] = {
                "Authorization": "Bearer " + Config.OLLAMA_API_KEY
            }
        return Ollama(**ollama_kwargs)

    def _setup_chain(self):
        """Build the LangChain LCEL pipeline."""
        self.llm = self._get_llm()

        self.prompt = ChatPromptTemplate.from_messages(
            [
                ("system", BERU_SYSTEM_PROMPT),
                MessagesPlaceholder(variable_name="history"),
                ("human", "{input}"),
            ]
        )

        self.output_parser = StrOutputParser()
        self.chain = self.prompt | self.llm | self.output_parser

        # Wrap with message history
        self.chain_with_history = RunnableWithMessageHistory(
            self.chain,
            self._get_session_history,
            input_messages_key="input",
            history_messages_key="history",
        )

    def _get_session_history(self, session_id: str) -> ChatMessageHistory:
        """Retrieve or create chat history for a session."""
        if session_id not in self.store:
            self.store[session_id] = ChatMessageHistory()
        return self.store[session_id]

    def invoke(
        self,
        user_input: str,
        session_id: str = "default",
        image_data: Optional[str] = None,
        model: Optional[str] = None,
    ) -> str:
        """Invoke the chain with message history and optional image data."""
        try:
            # Override model if requested
            config = {"configurable": {"session_id": session_id}}
            current_chain = self.chain_with_history

            if model:
                # We need to recreate the LLM for this specific call or use a different chain
                # For simplicity and performance, we'll check if the model matches
                if hasattr(self.llm, "model") and self.llm.model != model:
                    logger.info(f"Overriding model with {model} for this request")
                    temp_llm = self._get_llm(model_override=model)
                    temp_chain = self.prompt | temp_llm | self.output_parser
                    current_chain = RunnableWithMessageHistory(
                        temp_chain,
                        self._get_session_history,
                        input_messages_key="input",
                        history_messages_key="history",
                    )

            if image_data:
                # Construct multi-modal message for vision
                image_url = f"data:image/jpeg;base64,{image_data}"
                human_message = HumanMessage(
                    content=[
                        {"type": "text", "text": user_input},
                        {"type": "image_url", "image_url": {"url": image_url}},
                    ]
                )
            else:
                human_message = user_input

            response = current_chain.invoke(
                {"input": human_message},
                config={"configurable": {"session_id": session_id}},
            )
            return response
        except Exception as e:
            logger.error(f"Chain invocation error: {e}")
            return f"⚠️ Shadow realm interference detected. Error: {str(e)}"

    def clear_history(self, session_id: str):
        """Clear conversation history for a session."""
        if session_id in self.store:
            self.store[session_id].clear()
            return True
        return False

    def get_history(self, session_id: str) -> list:
        """Get formatted history for a session."""
        if session_id not in self.store:
            return []
        msgs = self.store[session_id].messages
        return [
            {
                "role": "user" if isinstance(m, HumanMessage) else "assistant",
                "content": m.content,
            }
            for m in msgs
        ]


# ─── Initialize Beru Chain ────────────────────────────────────────────────────
beru = BeruChain()


# ─── FastAPI Web Backend ───────────────────────────────────────────────────────
app = FastAPI(title="Beru API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str
    session_id: str = "web_default"
    image: Optional[str] = None  # Base64 string
    model: Optional[str] = None  # Custom model name


class ChatResponse(BaseModel):
    response: str
    session_id: str


class ClearRequest(BaseModel):
    session_id: str


@app.post("/api/chat", response_model=ChatResponse)
async def chat_endpoint(req: ChatRequest):
    """Main chat endpoint for web frontend."""
    if not req.message.strip() and not req.image:
        raise HTTPException(status_code=400, detail="Message or image cannot be empty")

    response = beru.invoke(req.message, req.session_id, req.image, req.model)
    return ChatResponse(response=response, session_id=req.session_id)


@app.post("/api/clear")
async def clear_history(req: ClearRequest):
    """Clear conversation history."""
    beru.clear_history(req.session_id)
    return {"status": "success", "message": "Shadow memories cleared, My Lord."}


@app.get("/api/history/{session_id}")
async def get_history(session_id: str):
    """Get conversation history."""
    return {"history": beru.get_history(session_id)}


@app.get("/api/health")
async def health_check():
    return {"status": "The Shadow Monarch's power flows freely.", "beru": "active"}


@app.get("/api/models")
async def get_models():
    """List available Ollama models."""
    try:
        import ollama

        models_data = ollama.list()
        return {"models": [m["model"] for m in models_data["models"]]}
    except Exception as e:
        logger.error(f"Error listing models: {e}")
        return {"models": [Config.OLLAMA_MODEL]}


# Serve static frontend
if Path("static").exists():
    app.mount("/", StaticFiles(directory="static", html=True), name="static")
else:
    # Serve from current directory if static folder doesn't exist
    app.mount("/", StaticFiles(directory=".", html=True), name="static")


# ─── Telegram Bot ─────────────────────────────────────────────────────────────
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /start command."""
    keyboard = [
        [
            InlineKeyboardButton("⚔️ Ask a Skill", callback_data="skill"),
            InlineKeyboardButton("🗑️ Clear Memory", callback_data="clear"),
        ],
        [InlineKeyboardButton("❓ Help", callback_data="help")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(
        "🌑 *ARISE.*\n\n"
        "I am *BERU*, the Shadow Monarch's most loyal soldier.\n\n"
        "I exist to serve you with knowledge across all domains of development, "
        "design, and beyond. My primary power: extracting and synthesizing *SKILL.MD* "
        "files for any technology or craft.\n\n"
        "Command me, My Lord. What skill shall we conquer today?",
        parse_mode="Markdown",
        reply_markup=reply_markup,
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /help command."""
    help_text = (
        "🩸 *BERU — Command List*\n\n"
        "*/start* — Summon Beru\n"
        "*/help* — Show this message\n"
        "*/skill <topic>* — Get a full SKILL.MD for any topic\n"
        "*/clear* — Wipe conversation memory\n"
        "*/status* — Check system status\n\n"
        "Or just... *talk to me*. I handle all queries.\n\n"
        '_"Even ants can be kings."_ — Beru'
    )
    await update.message.reply_text(help_text, parse_mode="Markdown")


async def skill_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /skill <topic> command."""
    if not context.args:
        await update.message.reply_text(
            "⚠️ Specify a skill topic, My Lord.\nExample: `/skill React hooks`",
            parse_mode="Markdown",
        )
        return

    topic = " ".join(context.args)
    user_id = str(update.effective_user.id)

    await update.message.reply_text(
        f"🌑 Summoning SKILL.MD for *{topic}*...", parse_mode="Markdown"
    )

    prompt = f"Generate a comprehensive SKILL.MD file for: {topic}. Include overview, prerequisites, core concepts, practical steps, code examples, and resources."
    response = beru.invoke(prompt, session_id=user_id)

    # Split long messages for Telegram's 4096 char limit
    if len(response) > 4000:
        chunks = [response[i : i + 4000] for i in range(0, len(response), 4000)]
        for chunk in chunks:
            await update.message.reply_text(chunk)
    else:
        await update.message.reply_text(response)


async def clear_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /clear command."""
    user_id = str(update.effective_user.id)
    beru.clear_history(user_id)
    await update.message.reply_text(
        "🌑 Shadow memories erased. We begin anew, My Lord.",
        parse_mode="Markdown",
    )


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /status command."""
    llm_type = (
        "OpenAI GPT-4o-mini"
        if Config.OPENAI_API_KEY
        else f"Ollama ({Config.OLLAMA_MODEL})"
    )
    await update.message.reply_text(
        f"⚔️ *BERU STATUS*\n\n"
        f"🟢 Shadow Realm: *Online*\n"
        f"🤖 LLM Engine: *{llm_type}*\n"
        f"💬 Active Sessions: *{len(beru.store)}*\n\n"
        f"_Ready to serve, My Lord._",
        parse_mode="Markdown",
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle all regular text messages."""
    user_id = str(update.effective_user.id)
    user_message = update.message.text

    # Show typing indicator
    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id, action="typing"
    )

    response = beru.invoke(user_message, session_id=user_id)

    if len(response) > 4000:
        chunks = [response[i : i + 4000] for i in range(0, len(response), 4000)]
        for chunk in chunks:
            await update.message.reply_text(chunk)
    else:
        await update.message.reply_text(response)


async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle inline keyboard button presses."""
    query = update.callback_query
    await query.answer()

    user_id = str(update.effective_user.id)

    if query.data == "clear":
        beru.clear_history(user_id)
        await query.edit_message_text("🌑 Shadow memories cleared, My Lord.")
    elif query.data == "help":
        await query.edit_message_text(
            "Send me any message or use /skill <topic> to generate a SKILL.MD!\n\n"
            "Try: `/skill Docker containerization`",
            parse_mode="Markdown",
        )
    elif query.data == "skill":
        await query.edit_message_text(
            "Tell me which skill to master, My Lord.\n"
            "Example: 'Teach me React hooks' or use /skill React",
        )


def run_telegram_bot():
    """Start the Telegram bot."""
    if not Config.TELEGRAM_BOT_TOKEN:
        logger.warning("No Telegram token found — skipping Telegram bot.")
        return

    application = Application.builder().token(Config.TELEGRAM_BOT_TOKEN).build()

    # Register handlers
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("skill", skill_command))
    application.add_handler(CommandHandler("clear", clear_command))
    application.add_handler(CommandHandler("status", status_command))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)
    )
    application.add_handler(CallbackQueryHandler(button_callback))

    logger.info("🌑 Telegram bot ARISE — Beru is online.")
    application.run_polling(drop_pending_updates=True)


# ─── Entry Point ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import threading

    # Run Telegram bot in a separate thread
    if Config.TELEGRAM_BOT_TOKEN:
        tg_thread = threading.Thread(target=run_telegram_bot, daemon=True)
        tg_thread.start()

    # Run FastAPI web server
    logger.info(f"🌐 Web server starting on http://0.0.0.0:{Config.PORT}")
    uvicorn.run(app, host="0.0.0.0", port=Config.PORT, log_level="info")
