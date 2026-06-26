"""
Telegram бот: голосовое → документ → задача в Jira с датами.
"""

import os
import logging
from pathlib import Path
from io import BytesIO

from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

load_dotenv()

from brief_generator import process_voice_message
from pdf_maker import markdown_to_pdf
import jira_client
import notion_client

logging.basicConfig(
    format="%(asctime)s — %(name)s — %(levelname)s — %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

DOWNLOADS_DIR = Path("downloads")
DOWNLOADS_DIR.mkdir(exist_ok=True)

user_state = {}
pending_audio = {}
_epics_cache = None


def get_epics():
    global _epics_cache
    if _epics_cache is None:
        try:
            _epics_cache = jira_client.fetch_epics()
            logger.info(f"Загружено эпиков из Jira: {len(_epics_cache)}")
        except Exception as e:
            logger.error(f"Не смог загрузить эпики: {e}")
            _epics_cache = []
    return _epics_cache


ALLOWED_IDS = {int(x.strip()) for x in os.getenv("ALLOWED_USER_IDS", "").split(",") if x.strip()}


def is_allowed(user_id: int) -> bool:
    return not ALLOWED_IDS or user_id in ALLOWED_IDS


MODE_LABELS = {
    "design_brief": "🎨 Бриф дизайнеру",
    "task_for_me":  "📋 Задача в дизайн",
    "dev_ticket":   "🛠 Задача в разработку",
}

MODE_FILENAMES = {
    "design_brief": "brief_design",
    "task_for_me":  "task_design",
    "dev_ticket":   "task_dev",
}

# Режимы, для которых предлагаем создать задачу в трекере (Jira / Notion)
TRACKER_MODES = {"task_for_me", "dev_ticket"}


# ============================================================
# /start
# ============================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_allowed(update.message.from_user.id):
        await update.message.reply_text("🚫 Это приватный бот.")
        return
    await update.message.reply_text(
        "👋 Привет! Я — Voice to Task.\n\n"
        "Скинь мне голосовое или аудио — превращу его в структурированный документ."
    )


async def post_init(application: Application):
    await application.bot.set_my_commands([
        BotCommand("start", "Запустить бота"),
    ])


# ============================================================
# АУДИО → ВЫБОР РЕЖИМА
# ============================================================

async def handle_audio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    user_id = message.from_user.id

    if not is_allowed(user_id):
        await message.reply_text("🚫 Это приватный бот.")
        return

    audio = message.voice or message.audio
    if not audio:
        await message.reply_text("Не вижу аудио. Скинь голосовое или аудиофайл.")
        return

    status = await message.reply_text("⏳ Загружаю аудио...")

    file = await context.bot.get_file(audio.file_id)
    audio_path = DOWNLOADS_DIR / f"{user_id}_{audio.file_id}.ogg"
    await file.download_to_drive(audio_path)

    pending_audio[user_id] = str(audio_path)

    keyboard = [
        [InlineKeyboardButton("🎨 Бриф дизайнеру", callback_data="mode:design_brief")],
        [
            InlineKeyboardButton("📋 Задача в дизайн", callback_data="mode:task_for_me"),
            InlineKeyboardButton("🛠 Задача в разработку", callback_data="mode:dev_ticket"),
        ],
    ]
    await status.edit_text(
        "✅ Аудио получено.\n\nЧто делаем?",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


# ============================================================
# РЕЖИМ → ГЕНЕРАЦИЯ
# ============================================================

async def handle_mode_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    if not is_allowed(user_id):
        await query.edit_message_text("🚫 Это приватный бот.")
        return

    mode = query.data.split(":")[1]

    audio_path = pending_audio.get(user_id)
    if not audio_path:
        await query.edit_message_text("Не нашёл аудио. Скинь ещё раз 🙏")
        return

    mode_label = MODE_LABELS.get(mode, mode)
    filename_base = MODE_FILENAMES.get(mode, "document")

    await query.edit_message_text(
        f"{mode_label}\n\n⏳ Расшифровываю аудио...\n⏳ Генерирую документ..."
    )

    try:
        result = process_voice_message(audio_path, mode=mode)
        raw_brief = result["brief"]
        transcription = result["transcription"]

        # Извлекаем даты и чистим документ от служебного блока
        jira_meta = jira_client.parse_jira_meta(raw_brief)
        clean_brief = jira_client.remove_jira_meta(raw_brief)

        user_state[user_id] = {
            "brief": clean_brief,
            "transcription": transcription,
            "mode": mode,
            "mode_label": mode_label,
            "jira_meta": jira_meta,
        }

        # Отправляем документ (чистый, без jira_meta блока)
        if len(clean_brief) > 3800:
            await query.edit_message_text(f"{mode_label}\n\n✅ Готово!")
            for chunk in split_text(clean_brief, 3800):
                await context.bot.send_message(chat_id=query.message.chat_id, text=chunk)
        else:
            await query.edit_message_text(f"{mode_label}\n\n{clean_brief}")

        # PDF
        pdf_bytes = markdown_to_pdf(clean_brief)
        await context.bot.send_document(
            chat_id=query.message.chat_id,
            document=BytesIO(pdf_bytes),
            filename=f"{filename_base}.pdf",
            caption="📄 PDF-версия",
        )

        # Расшифровка
        await context.bot.send_document(
            chat_id=query.message.chat_id,
            document=BytesIO(transcription.encode("utf-8")),
            filename="transcription.txt",
            caption="📝 Полная расшифровка",
        )

        if mode in TRACKER_MODES:
            tracker_buttons = []
            if jira_client.is_configured():
                tracker_buttons.append(InlineKeyboardButton("📌 В Jira", callback_data="jira:start"))
            if notion_client.is_configured():
                tracker_buttons.append(InlineKeyboardButton("📝 В Notion", callback_data="notion:start"))

            if tracker_buttons:
                keyboard = [tracker_buttons, [InlineKeyboardButton("❌ Не надо", callback_data="jira:skip")]]
                await context.bot.send_message(
                    chat_id=query.message.chat_id,
                    text="Создать задачу в трекере?",
                    reply_markup=InlineKeyboardMarkup(keyboard),
                )

    except Exception as e:
        logger.exception("Ошибка обработки аудио")
        await query.edit_message_text(f"❌ Что-то пошло не так:\n{str(e)[:300]}")
    finally:
        try:
            os.remove(audio_path)
        except OSError:
            pass
        pending_audio.pop(user_id, None)


# ============================================================
# JIRA: СТАРТ → ЭПИК
# ============================================================

async def handle_jira_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    state = user_state.get(user_id)
    if not state:
        await query.edit_message_text("⚠️ Нет активной задачи.")
        return

    state["tracker"] = "jira"
    await query.edit_message_text("🔍 Ищу клиента в расшифровке...")

    epics = get_epics()
    if not epics:
        await query.edit_message_text(
            "⚠️ Не смог загрузить клиентов из Jira.\n"
            "Проверь JIRA_* переменные в .env и перезапусти бота."
        )
        return

    matched = jira_client.find_matching_epic(state["transcription"], epics)
    state["epics"] = epics

    if matched:
        keyboard = [
            [InlineKeyboardButton(f"✅ Да, {matched['name']}", callback_data=f"epic:{matched['key']}")],
            [InlineKeyboardButton("📋 Выбрать другого", callback_data="epic:list")],
            [InlineKeyboardButton("❌ Без клиента", callback_data="epic:none")],
        ]
        await query.edit_message_text(
            f"🎯 Нашёл клиента: *{matched['name']}* ({matched['key']})\n\nСоздаю под ним?",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown",
        )
    else:
        await show_epics_list(query, epics)


async def show_epics_list(query, epics):
    buttons = []
    for epic in epics[:10]:
        buttons.append([InlineKeyboardButton(
            f"{epic['name']} ({epic['key']})",
            callback_data=f"epic:{epic['key']}",
        )])
    buttons.append([InlineKeyboardButton("❌ Без клиента", callback_data="epic:none")])

    await query.edit_message_text(
        "Выбери клиента (эпик) для задачи:",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def handle_jira_skip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("Ок, задача осталась только как документ ✅")


async def handle_epic_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    state = user_state.get(user_id)
    if not state:
        await query.edit_message_text("⚠️ Нет активной задачи.")
        return

    choice = query.data.split(":", 1)[1]

    if choice == "list":
        await show_epics_list(query, state["epics"])
        return

    if choice == "none":
        state["epic_key"] = None
        state["epic_name"] = "без клиента"
    else:
        state["epic_key"] = choice
        state["epic_name"] = next(
            (e["name"] for e in state["epics"] if e["key"] == choice),
            choice,
        )

    # Статус
    is_urgent = jira_client.detect_urgency(state["transcription"])
    urgent_mark = " 🔥" if is_urgent else ""

    keyboard = [
        [InlineKeyboardButton("📦 В Backlog", callback_data="status:backlog")],
        [InlineKeyboardButton(f"🎨 В Design{urgent_mark}", callback_data="status:design")],
        [InlineKeyboardButton("👀 В In Review", callback_data="status:in_review")],
        [InlineKeyboardButton("❌ Отмена", callback_data="status:cancel")],
    ]

    hint = "\n\n⚡️ Похоже задача срочная" if is_urgent else ""

    await query.edit_message_text(
        f"Клиент: *{state['epic_name']}*\n\nВ какой статус?{hint}",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown",
    )


# ============================================================
# СТАТУС → ПРОВЕРКА ДАТ
# ============================================================

async def handle_status_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    state = user_state.get(user_id)
    if not state:
        await query.edit_message_text("⚠️ Нет активной задачи.")
        return

    status_choice = query.data.split(":", 1)[1]
    if status_choice == "cancel":
        await query.edit_message_text("Ок, отменил ❌")
        user_state.pop(user_id, None)
        return

    state["status"] = status_choice
    await proceed_to_dates(query, state)


async def proceed_to_dates(query, state):
    """Общий шаг для Jira и Notion: проверяем даты из голосового и идём к их выбору."""
    meta = state["jira_meta"]
    confidence = meta.get("confidence", "low")

    if confidence == "high":
        # Уверен в датах — показываем подтверждение
        keyboard = [
            [InlineKeyboardButton(
                f"✅ Да ({meta['start_date']} → {meta['due_date']})",
                callback_data="dates:auto",
            )],
            [InlineKeyboardButton("✏️ Выбрать вручную", callback_data="dates:manual")],
        ]
        await query.edit_message_text(
            f"📅 Нашёл даты в голосовом:\n"
            f"• Начало: *{meta['start_date']}*\n"
            f"• Срок: *{meta['due_date']}*\n\n"
            f"Создавать с ними?",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown",
        )
    else:
        # Сразу ручной выбор
        await show_start_date_options(query)


# ============================================================
# NOTION: СТАРТ → СТАТУС
# ============================================================

async def handle_notion_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    state = user_state.get(user_id)
    if not state:
        await query.edit_message_text("⚠️ Нет активной задачи.")
        return

    state["tracker"] = "notion"
    await query.edit_message_text("🔍 Читаю базу Notion...")

    try:
        statuses = notion_client.get_status_options()
    except Exception as e:
        logger.error(f"Не смог прочитать базу Notion: {e}")
        await query.edit_message_text(
            "⚠️ Не смог прочитать базу Notion.\n"
            "Проверь NOTION_API_KEY / NOTION_DATABASE_ID и что база расшарена на интеграцию."
        )
        return

    state["notion_statuses"] = statuses

    if statuses:
        buttons = [
            [InlineKeyboardButton(name, callback_data=f"nstatus:{i}")]
            for i, name in enumerate(statuses[:20])
        ]
        buttons.append([InlineKeyboardButton("⏭ Без статуса", callback_data="nstatus:none")])
        await query.edit_message_text(
            "В какой статус?",
            reply_markup=InlineKeyboardMarkup(buttons),
        )
    else:
        # В базе нет свойства статуса — сразу к датам
        state["status"] = None
        await proceed_to_dates(query, state)


async def handle_notion_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    state = user_state.get(user_id)
    if not state:
        await query.edit_message_text("⚠️ Нет активной задачи.")
        return

    choice = query.data.split(":", 1)[1]
    if choice == "none":
        state["status"] = None
    else:
        statuses = state.get("notion_statuses", [])
        idx = int(choice)
        state["status"] = statuses[idx] if idx < len(statuses) else None

    await proceed_to_dates(query, state)


# ============================================================
# ДАТЫ: ПОДТВЕРЖДЕНИЕ ИЛИ ВЫБОР
# ============================================================

async def handle_dates_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    state = user_state.get(user_id)
    if not state:
        await query.edit_message_text("⚠️ Нет активной задачи.")
        return

    choice = query.data.split(":")[1]

    if choice == "auto":
        meta = state["jira_meta"]
        state["start_date"] = meta["start_date"]
        state["due_date"] = meta["due_date"]
        await create_task(query, state, user_id)
    elif choice == "manual":
        await show_start_date_options(query)


async def show_start_date_options(query):
    options = jira_client.start_date_options()
    buttons = [
        [InlineKeyboardButton(label, callback_data=f"start:{iso}")]
        for label, iso in options
    ]
    await query.edit_message_text(
        "📅 Когда начинаем?",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def handle_start_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    state = user_state.get(user_id)
    if not state:
        await query.edit_message_text("⚠️ Нет активной задачи.")
        return

    start_iso = query.data.split(":", 1)[1]
    state["start_date"] = start_iso

    # Показываем опции срока
    options = jira_client.due_date_options(start_iso)
    buttons = [
        [InlineKeyboardButton(f"{label}  ({iso})", callback_data=f"due:{iso}")]
        for label, iso in options
    ]
    await query.edit_message_text(
        f"Начало: *{start_iso}*\n\n⏱ Срок выполнения:",
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode="Markdown",
    )


async def handle_due_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    state = user_state.get(user_id)
    if not state:
        await query.edit_message_text("⚠️ Нет активной задачи.")
        return

    due_iso = query.data.split(":", 1)[1]
    state["due_date"] = due_iso

    await create_task(query, state, user_id)


# ============================================================
# ФИНАЛ: СОЗДАЁМ ЗАДАЧУ
# ============================================================

async def create_task(query, state, user_id):
    """Диспетчер: создаём задачу в выбранном трекере."""
    if state.get("tracker") == "notion":
        await create_notion_task(query, state, user_id)
    else:
        await create_jira_task(query, state, user_id)


async def create_notion_task(query, state, user_id):
    await query.edit_message_text("⏳ Создаю страницу в Notion...")

    try:
        title, body = jira_client.extract_title_and_body(state["brief"])

        result = notion_client.create_page(
            title=title,
            body=body,
            status=state.get("status"),
            start_date=state.get("start_date"),
            due_date=state.get("due_date"),
        )

        status_line = f"Статус: {state['status']}\n" if state.get("status") else ""
        await query.edit_message_text(
            f"✅ Страница создана в Notion!\n\n"
            f"*{title}*\n"
            f"{status_line}"
            f"Начало: {state['start_date']}\n"
            f"Срок: {state['due_date']}\n\n"
            f"🔗 {result['url']}",
            parse_mode="Markdown",
        )
    except Exception as e:
        logger.exception("Ошибка создания страницы в Notion")
        await query.edit_message_text(
            f"❌ Не смог создать страницу:\n`{str(e)[:400]}`",
            parse_mode="Markdown",
        )
    finally:
        user_state.pop(user_id, None)


async def create_jira_task(query, state, user_id):
    await query.edit_message_text("⏳ Создаю задачу в Jira...")

    try:
        title, body = jira_client.extract_title_and_body(state["brief"])

        result = jira_client.create_issue(
            summary=title,
            description=body,
            status=state["status"],
            epic_key=state.get("epic_key"),
            start_date=state["start_date"],
            due_date=state["due_date"],
        )

        status_name = jira_client.STATUSES.get(state["status"], state["status"])
        await query.edit_message_text(
            f"✅ Задача создана!\n\n"
            f"*{result['key']}* — {title}\n"
            f"Клиент: {state.get('epic_name', 'без клиента')}\n"
            f"Статус: {status_name}\n"
            f"Начало: {state['start_date']}\n"
            f"Срок: {state['due_date']}\n\n"
            f"🔗 {result['url']}",
            parse_mode="Markdown",
        )
    except Exception as e:
        logger.exception("Ошибка создания Jira-задачи")
        await query.edit_message_text(
            f"❌ Не смог создать задачу:\n`{str(e)[:400]}`",
            parse_mode="Markdown",
        )
    finally:
        user_state.pop(user_id, None)


# ============================================================
# ХЕЛПЕРЫ
# ============================================================

def split_text(text: str, max_len: int):
    paragraphs = text.split("\n\n")
    chunks = []
    current = ""
    for p in paragraphs:
        if len(current) + len(p) + 2 > max_len:
            if current:
                chunks.append(current)
            current = p
        else:
            current = f"{current}\n\n{p}" if current else p
    if current:
        chunks.append(current)
    return chunks


# ============================================================
# ЗАПУСК
# ============================================================

def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN не найден в .env")

    app = (
        Application.builder()
        .token(token)
        .post_init(post_init)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_audio))
    app.add_handler(CallbackQueryHandler(handle_mode_choice, pattern="^mode:"))
    app.add_handler(CallbackQueryHandler(handle_jira_start, pattern="^jira:start$"))
    app.add_handler(CallbackQueryHandler(handle_jira_skip, pattern="^jira:skip$"))
    app.add_handler(CallbackQueryHandler(handle_notion_start, pattern="^notion:start$"))
    app.add_handler(CallbackQueryHandler(handle_notion_status, pattern="^nstatus:"))
    app.add_handler(CallbackQueryHandler(handle_epic_choice, pattern="^epic:"))
    app.add_handler(CallbackQueryHandler(handle_status_choice, pattern="^status:"))
    app.add_handler(CallbackQueryHandler(handle_dates_choice, pattern="^dates:"))
    app.add_handler(CallbackQueryHandler(handle_start_date, pattern="^start:"))
    app.add_handler(CallbackQueryHandler(handle_due_date, pattern="^due:"))

    logger.info("🤖 Бот запущен. Жду голосовых.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
