from __future__ import annotations

import asyncio
import html
import logging
import os
import random
from typing import Final

from dotenv import load_dotenv
from telegram import BotCommand, BotCommandScopeChat, BotCommandScopeDefault, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from db import SantaDB


logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("santa-bot")


STATE_NAME: Final[int] = 1
STATE_WISHES: Final[int] = 2


def get_env_int(name: str) -> int | None:
    v = os.getenv(name)
    if not v:
        return None
    try:
        return int(v)
    except ValueError:
        raise RuntimeError(f"Env {name} must be int, got: {v!r}")


def is_admin(user_id: int | None, admin_id: int | None) -> bool:
    return bool(user_id is not None and admin_id is not None and user_id == admin_id)

async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    admin_id = context.bot_data.get("ADMIN_ID")
    uid = update.effective_user.id if update.effective_user else None
    text = (
        f"Твой user_id: {uid}\n"
        f"ADMIN_ID в настройках: {admin_id}\n"
        f"Ты админ: {'да' if is_admin(uid, admin_id) else 'нет'}"
    )
    await update.effective_message.reply_text(text)


def format_profile(name: str, wishes: str) -> str:
    name_esc = html.escape(name)
    wishes_esc = html.escape(wishes)
    return (
        "<b>Твой профиль</b>\n"
        f"Имя: <b>{name_esc}</b>\n"
        f"Пожелания: {wishes_esc}\n"
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    admin_id = context.bot_data.get("ADMIN_ID")
    uid = update.effective_user.id if update.effective_user else None
    admin_note = "\n\n<b>Админ-команды</b>: /list, /draw, /reset" if is_admin(uid, admin_id) else ""
    text = (
        "<b>Тайный Санта</b>\n"
        "Команды:\n"
        "- /start — регистрация\n"
        "- /profile — посмотреть данные\n"
        "- /edit — изменить имя/пожелания\n"
        "- /cancel — отменить текущий ввод\n"
        + admin_note
    )
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    db: SantaDB = context.bot_data["DB"]
    user = update.effective_user
    if not user:
        return ConversationHandler.END

    p = db.get_participant(user.id)
    if p:
        await update.effective_message.reply_text(
            "Ты уже зарегистрирован(а).\n\n"
            + format_profile(p.name, p.wishes)
            + "\nЕсли хочешь изменить — команда /edit.",
            parse_mode=ParseMode.HTML,
        )
        return ConversationHandler.END

    context.user_data.clear()
    await update.effective_message.reply_text("Привет! Напиши своё имя (как тебя показывать в жеребьёвке).")
    return STATE_NAME


async def cmd_edit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    db: SantaDB = context.bot_data["DB"]
    user = update.effective_user
    if not user:
        return ConversationHandler.END

    p = db.get_participant(user.id)
    if not p:
        await update.effective_message.reply_text("Ты ещё не зарегистрирован(а). Начни с /start.")
        return ConversationHandler.END

    context.user_data.clear()
    await update.effective_message.reply_text(
        "Ок, давай обновим данные.\nНапиши своё имя (или новое имя)."
    )
    return STATE_NAME


async def cmd_profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db: SantaDB = context.bot_data["DB"]
    user = update.effective_user
    if not user:
        return
    p = db.get_participant(user.id)
    if not p:
        await update.effective_message.reply_text("Ты ещё не зарегистрирован(а). Начни с /start.")
        return
    await update.effective_message.reply_text(format_profile(p.name, p.wishes), parse_mode=ParseMode.HTML)


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.effective_message.reply_text("Ок, отменил. Если нужно — /start или /edit.")
    return ConversationHandler.END


def normalize_text(s: str) -> str:
    return " ".join(s.strip().split())


async def on_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.effective_message.text if update.effective_message else ""
    name = normalize_text(text)
    if len(name) < 2:
        await update.effective_message.reply_text("Имя слишком короткое. Напиши, пожалуйста, ещё раз.")
        return STATE_NAME
    if len(name) > 64:
        await update.effective_message.reply_text("Имя слишком длинное. Укороти, пожалуйста, до 64 символов.")
        return STATE_NAME

    context.user_data["name"] = name
    await update.effective_message.reply_text(
        "Отлично. Теперь напиши пожелания (что хотелось бы получить, ограничения, размеры и т.п.)."
    )
    return STATE_WISHES


async def on_wishes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    db: SantaDB = context.bot_data["DB"]
    user = update.effective_user
    if not user:
        return ConversationHandler.END

    text = update.effective_message.text if update.effective_message else ""
    wishes = normalize_text(text)
    if len(wishes) < 3:
        await update.effective_message.reply_text("Пожелания слишком короткие. Напиши, пожалуйста, чуть подробнее.")
        return STATE_WISHES
    if len(wishes) > 1000:
        await update.effective_message.reply_text("Слишком длинно (лимит 1000 символов). Укороти, пожалуйста.")
        return STATE_WISHES

    name = context.user_data.get("name")
    if not isinstance(name, str) or not name:
        await update.effective_message.reply_text("Что-то пошло не так. Давай заново: /start")
        return ConversationHandler.END

    db.upsert_participant(
        tg_id=user.id,
        username=user.username,
        name=name,
        wishes=wishes,
    )
    context.user_data.clear()

    await update.effective_message.reply_text(
        "Готово! Ты зарегистрирован(а).\n\n" + format_profile(name, wishes) + "\nЖди жеребьёвку!",
        parse_mode=ParseMode.HTML,
    )
    return ConversationHandler.END


def build_derangement(ids: list[int], *, max_tries: int = 2000) -> list[int] | None:
    """
    Возвращает перестановку ids (receiver order) без совпадений по позиции.
    Для n=1/2 возвращает None.
    """
    n = len(ids)
    if n < 3:
        return None

    receivers = ids[:]
    for _ in range(max_tries):
        random.shuffle(receivers)
        if all(g != r for g, r in zip(ids, receivers)):
            return receivers
    return None


async def cmd_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    admin_id = context.bot_data.get("ADMIN_ID")
    uid = update.effective_user.id if update.effective_user else None
    if not is_admin(uid, admin_id):
        await update.effective_message.reply_text("Эта команда доступна только администратору.")
        return

    db: SantaDB = context.bot_data["DB"]
    ps = db.list_participants()
    if not ps:
        await update.effective_message.reply_text("Пока нет зарегистрированных участников.")
        return

    lines = [f"Всего участников: {len(ps)}", ""]
    for i, p in enumerate(ps, start=1):
        uname = f"@{p.username}" if p.username else "(no username)"
        lines.append(f"{i}. {p.name} — {uname} — id={p.tg_id}")
    await update.effective_message.reply_text("\n".join(lines))


async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    admin_id = context.bot_data.get("ADMIN_ID")
    uid = update.effective_user.id if update.effective_user else None
    if not is_admin(uid, admin_id):
        await update.effective_message.reply_text("Эта команда доступна только администратору.")
        return

    args = context.args or []
    if not args or args[0].upper() != "YES":
        await update.effective_message.reply_text(
            "Осторожно: это удалит всех участников и историю жеребьёвок.\n"
            "Для подтверждения напиши: /reset YES"
        )
        return

    db: SantaDB = context.bot_data["DB"]
    db.delete_all()
    await update.effective_message.reply_text("Готово: база очищена.")


async def cmd_draw(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    admin_id = context.bot_data.get("ADMIN_ID")
    uid = update.effective_user.id if update.effective_user else None
    if not is_admin(uid, admin_id):
        await update.effective_message.reply_text("Эта команда доступна только администратору.")
        return

    db: SantaDB = context.bot_data["DB"]
    ps = db.list_participants()
    n = len(ps)
    if n < 3:
        await update.effective_message.reply_text(
            f"Недостаточно участников для жеребьёвки: сейчас {n}. Нужно минимум 3."
        )
        return

    ids = [p.tg_id for p in ps]
    receivers = build_derangement(ids)
    if receivers is None:
        await update.effective_message.reply_text("Не смог построить жеребьёвку. Попробуй ещё раз.")
        return

    pairs = list(zip(ids, receivers))
    draw_id = db.create_draw(pairs)

    by_id = {p.tg_id: p for p in ps}

    await update.effective_message.reply_text(
        f"Жеребьёвка создана (draw_id={draw_id}). Начинаю рассылку участникам..."
    )

    sent = 0
    failed: list[int] = []
    for giver_id, receiver_id in pairs:
        giver = by_id[giver_id]
        receiver = by_id[receiver_id]
        receiver_name = html.escape(receiver.name)
        receiver_wishes = html.escape(receiver.wishes)
        msg = (
            "<b>Тайный Санта</b>\n"
            f"Ты даришь: <b>{receiver_name}</b>\n\n"
            f"<b>Пожелания</b>:\n{receiver_wishes}\n\n"
            "Пожалуйста, никому не показывай это сообщение."
        )
        try:
            await context.bot.send_message(chat_id=giver.tg_id, text=msg, parse_mode=ParseMode.HTML)
            sent += 1
            await asyncio.sleep(0.05)
        except Exception:
            logger.exception("Failed sending draw message to %s", giver_id)
            failed.append(giver_id)

    summary = f"Готово. Отправлено: {sent}/{n}."
    if failed:
        summary += "\nНе удалось отправить этим id:\n" + "\n".join(str(x) for x in failed)
    await update.effective_message.reply_text(summary)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Unhandled error: %s", context.error)

async def register_bot_commands(app: Application) -> None:
    default_cmds = [
        BotCommand("start", "Регистрация"),
        BotCommand("help", "Помощь"),
        BotCommand("id", "Показать мой user_id"),
        BotCommand("profile", "Мой профиль"),
        BotCommand("edit", "Изменить имя/пожелания"),
        BotCommand("cancel", "Отменить ввод"),
    ]
    await app.bot.set_my_commands(default_cmds, scope=BotCommandScopeDefault())

    admin_id = app.bot_data.get("ADMIN_ID")
    if isinstance(admin_id, int) and admin_id > 0:
        admin_cmds = default_cmds + [
            BotCommand("list", "Список участников"),
            BotCommand("draw", "Жеребьёвка и рассылка"),
            BotCommand("reset", "Очистить базу (с подтверждением)"),
        ]
        await app.bot.set_my_commands(admin_cmds, scope=BotCommandScopeChat(chat_id=admin_id))


async def post_init(app: Application) -> None:
    await register_bot_commands(app)


def build_app() -> Application:
    load_dotenv()

    token = os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT_TOKEN is required (create .env or set env var BOT_TOKEN)")

    admin_id = get_env_int("ADMIN_ID")
    db_path = os.getenv("DB_PATH", "santa.sqlite3")
    db = SantaDB(db_path)

    app = ApplicationBuilder().token(token).post_init(post_init).build()
    app.bot_data["DB"] = db
    app.bot_data["ADMIN_ID"] = admin_id

    conv = ConversationHandler(
        entry_points=[CommandHandler("start", cmd_start), CommandHandler("edit", cmd_edit)],
        states={
            STATE_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, on_name)],
            STATE_WISHES: [MessageHandler(filters.TEXT & ~filters.COMMAND, on_wishes)],
        },
        fallbacks=[CommandHandler("cancel", cmd_cancel)],
        allow_reentry=True,
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("profile", cmd_profile))

    app.add_handler(CommandHandler("list", cmd_list))
    app.add_handler(CommandHandler("draw", cmd_draw))
    app.add_handler(CommandHandler("reset", cmd_reset))

    app.add_error_handler(on_error)
    return app


def main() -> None:
    app = build_app()
    logger.info("Bot started")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()


