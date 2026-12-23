import asyncio
import os
import re
import sqlite3
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    Message, ChatPermissions, ChatMemberUpdated, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
)
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN не найден в переменных окружения Railway")

VERSION = "0.7.1"
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# На Railway для сохранения базы данных между перезапусками подключи Volume
# и укажи DB_PATH=/data/opentg.db. Без Volume база может сбрасываться.
DB_PATH = os.getenv("DB_PATH", "opentg.db")
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.execute("PRAGMA journal_mode=WAL")

db.executescript("""
CREATE TABLE IF NOT EXISTS group_settings (
    chat_id INTEGER PRIMARY KEY,
    language TEXT NOT NULL DEFAULT 'ru'
);
CREATE TABLE IF NOT EXISTS warnings (
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS modlog (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL,
    target_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS opentg_settings (
    chat_id INTEGER PRIMARY KEY,
    welcome_enabled INTEGER NOT NULL DEFAULT 1,
    links_enabled INTEGER NOT NULL DEFAULT 1,
    antiraid_enabled INTEGER NOT NULL DEFAULT 1,
    antispam_limit INTEGER NOT NULL DEFAULT 5
);
CREATE TABLE IF NOT EXISTS banned_users (
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    reason TEXT DEFAULT 'Блокировка модератором',
    created_at INTEGER,
    PRIMARY KEY (chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS allowed_links (
    chat_id INTEGER NOT NULL,
    domain TEXT NOT NULL,
    PRIMARY KEY (chat_id, domain)
);
""")
db.commit()

spam_messages = defaultdict(deque)
raid_joins = defaultdict(deque)
SPAM_SECONDS = 8
LINK_MUTE_SECONDS = 300
RAID_WINDOW = 10
RAID_LIMIT = 5

TEXTS = {
    "ru": {
        "admin": "Эта команда доступна только администраторам.",
        "reply": "Ответь на сообщение участника.",
        "warn": "⚠️ Предупреждение выдано. Всего: {count}/3",
        "autoban": "🚫 3 предупреждения. Блокировка на 24 часа.",
        "warns": "Количество предупреждений: {count}/3",
        "clear": "Предупреждения сброшены.",
        "no_warns": "У участника нет предупреждений.",
        "kick": "Участник исключён.",
        "ban": "Участник заблокирован.",
        "mute": "Участник заглушён на {seconds} секунд.",
        "unmute": "Участник снова может писать.",
        "unban": "Блокировка снята.",
        "welcome": "👋 Добро пожаловать, {name}!",
        "link": "🚫 Ссылка запрещена. Мут на 5 минут.",
        "raid": "🛡️ Обнаружено массовое вступление участников!",
        "enabled": "Включено",
        "disabled": "Выключено",
        "changed": "Настройка обновлена.",
        "bad_setting": "Используй on или off.",
        "bad_limit": "Укажи число от 2 до 20.",
        "log_empty": "Журнал пока пуст.",
        "no_bans": "Заблокированных пользователей нет.",
        "no_links": "Разрешённых ссылок нет.",
        "link_added": "Домен добавлен в белый список: {domain}",
        "link_removed": "Домен удалён из белого списка.",
        "bad_domain": "Укажи домен, например: example.com",
        "settings": (
            "⚙️ Настройки OpenTG:\n"
            "Приветствие: {welcome}\nАнтиссылки: {links}\n"
            "Антирейд: {raid}\nАнтиспам: {spam}"
        ),
        "help": (
            f"OpenTG v{VERSION}\n\nМодерация:\n"
            "/warn — предупреждение (ответом на сообщение)\n"
            "/warns — посмотреть предупреждения\n"
            "/clearwarns — сбросить предупреждения\n"
            "/kick — исключить\n/ban — заблокировать\n"
            "/unban — разблокировать\n/mute 60 — мут\n"
            "/unmute — снять мут\n/modlog — журнал\n/banlist — список блокировок\n\n"
            "Настройки:\n/panel — панель управления\n/settings — настройки\n"
            "/welcome on/off — приветствие\n/links on/off — антиссылки\n"
            "/antiraid on/off — антирейд\n/antispam 5 — лимит сообщений\n"
            "/allowlink example.com — разрешить домен\n"
            "/dellink example.com — удалить домен\n"
            "/linklist — список разрешённых доменов\n/lang ru или /lang uz — язык\n"
            "/version — версия бота"
        ),
    },
    "uz": {
        "admin": "Bu buyruq faqat administratorlar uchun.",
        "reply": "Ishtirokchining xabariga javob bering.",
        "warn": "⚠️ Ogohlantirish berildi. Jami: {count}/3",
        "autoban": "🚫 3 ta ogohlantirish. 24 soatga bloklandi.",
        "warns": "Ogohlantirishlar soni: {count}/3",
        "clear": "Ogohlantirishlar tozalandi.",
        "no_warns": "Ogohlantirishlar mavjud emas.",
        "kick": "Ishtirokchi chiqarildi.",
        "ban": "Ishtirokchi bloklandi.",
        "mute": "Ishtirokchi {seconds} soniyaga ovozsiz qilindi.",
        "unmute": "Yozish huquqi tiklandi.",
        "unban": "Blokdan chiqarildi.",
        "welcome": "👋 Xush kelibsiz, {name}!",
        "link": "🚫 Havola taqiqlangan. 5 daqiqaga ovozsiz qilindi.",
        "raid": "🛡️ Ko'p sonli a'zolar kirishi aniqlandi!",
        "enabled": "Yoqilgan",
        "disabled": "O'chirilgan",
        "changed": "Sozlama yangilandi.",
        "bad_setting": "on yoki off yozing.",
        "bad_limit": "2 dan 20 gacha son kiriting.",
        "log_empty": "Jurnal hozircha bo'sh.",
        "no_bans": "Bloklangan foydalanuvchilar yo'q.",
        "no_links": "Ruxsat etilgan havolalar yo'q.",
        "link_added": "Domen ro'yxatga qo'shildi: {domain}",
        "link_removed": "Domen ro'yxatdan o'chirildi.",
        "bad_domain": "Domen kiriting, masalan: example.com",
        "settings": (
            "⚙️ OpenTG sozlamalari:\nSalomlashish: {welcome}\n"
            "Havolalar: {links}\nAntireyd: {raid}\nAntispam: {spam}"
        ),
        "help": (
            f"OpenTG v{VERSION}\n\nModeratsiya:\n"
            "/warn — ogohlantirish (xabarга javob)\n/warns — ogohlantirishlar\n"
            "/clearwarns — tozalash\n/kick — chiqarish\n/ban — bloklash\n"
            "/unban — blokdan chiqarish\n/mute 60 — ovozsiz qilish\n"
            "/unmute — ovozni tiklash\n/modlog — jurnal\n/banlist — bloklanganlar\n\n"
            "Sozlamalar:\n/panel — boshqaruv paneli\n/settings — sozlamalar\n"
            "/welcome on/off — salomlashish\n/links on/off — havolalar\n"
            "/antiraid on/off — antireyd\n/antispam 5 — spam limiti\n"
            "/allowlink example.com — domenni ruxsat berish\n"
            "/dellink example.com — domenni o'chirish\n/linklist — domenlar\n"
            "/lang ru yoki /lang uz — til\n/version — versiya"
        ),
    },
}

def get_lang(chat_id):
    row = db.execute("SELECT language FROM group_settings WHERE chat_id=?", (chat_id,)).fetchone()
    return row[0] if row else "ru"

def tr(chat_id, key, **kwargs):
    return TEXTS[get_lang(chat_id)].get(key, TEXTS["ru"][key]).format(**kwargs)

def get_settings(chat_id):
    db.execute("INSERT OR IGNORE INTO opentg_settings (chat_id) VALUES (?)", (chat_id,))
    db.commit()
    return db.execute(
        "SELECT welcome_enabled, links_enabled, antiraid_enabled, antispam_limit "
        "FROM opentg_settings WHERE chat_id=?", (chat_id,)
    ).fetchone()

def save_log(chat_id, moderator_id, target_id, action):
    db.execute(
        "INSERT INTO modlog (chat_id, moderator_id, target_id, action, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (chat_id, moderator_id, target_id, action, int(time.time()))
    )
    db.commit()

def moderator_id(message):
    return message.from_user.id if message.from_user else 0

async def is_admin(message):
    # Анонимный администратор отправляет сообщение от имени самой группы.
    if message.sender_chat and message.sender_chat.id == message.chat.id:
        return True
    if not message.from_user:
        return False
    try:
        member = await bot.get_chat_member(message.chat.id, message.from_user.id)
        return member.status in ("creator", "administrator")
    except (TelegramBadRequest, TelegramForbiddenError):
        return False

async def get_target(message):
    if not message.reply_to_message or not message.reply_to_message.from_user:
        return None
    return message.reply_to_message.from_user

async def can_moderate(message, target):
    if not await is_admin(message):
        await message.reply(tr(message.chat.id, "admin"))
        return False
    if not target:
        await message.reply(tr(message.chat.id, "reply"))
        return False
    if target.id == bot.id:
        await message.reply("Нельзя модерировать самого бота.")
        return False
    try:
        member = await bot.get_chat_member(message.chat.id, target.id)
        if member.status in ("creator", "administrator"):
            await message.reply("Нельзя модерировать администратора.")
            return False
    except (TelegramBadRequest, TelegramForbiddenError):
        await message.reply("Не удалось проверить участника.")
        return False
    return True

async def set_mute(chat_id, user_id, seconds):
    await bot.restrict_chat_member(
        chat_id, user_id,
        permissions=ChatPermissions(can_send_messages=False),
        until_date=int(time.time()) + seconds
    )

def normalize_domain(value):
    value = value.strip().lower()
    if not value:
        return None
    if "://" not in value:
        value = "https://" + value
    parsed = urlparse(value)
    domain = (parsed.hostname or "").lower()
    if not domain or "." not in domain or not re.fullmatch(r"[a-z0-9.-]+", domain):
        return None
    return domain.removeprefix("www.")

def extract_domains(message):
    content = message.text or message.caption or ""
    entities = list(message.entities or []) + list(message.caption_entities or [])
    found = set()
    pattern = r"(?:https?://|www\.)[^\s]+|\b(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s]*)?"
    for match in re.findall(pattern, content, re.IGNORECASE):
        domain = normalize_domain(match.rstrip(".,!?;:)]}"))
        if domain:
            found.add(domain)
    for entity in entities:
        if entity.type == "text_link" and entity.url:
            domain = normalize_domain(entity.url)
            if domain:
                found.add(domain)
    return found

def is_allowed_domain(chat_id, domain):
    rows = db.execute("SELECT domain FROM allowed_links WHERE chat_id=?", (chat_id,)).fetchall()
    return any(domain == row[0] or domain.endswith("." + row[0]) for row in rows)

def panel_keyboard(chat_id):
    welcome, links, raid, spam = get_settings(chat_id)
    def state(value):
        return "ON" if value else "OFF"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"👋 Welcome: {state(welcome)}", callback_data="toggle:welcome")],
        [InlineKeyboardButton(text=f"🔗 Links: {state(links)}", callback_data="toggle:links")],
        [InlineKeyboardButton(text=f"🛡️ Anti-raid: {state(raid)}", callback_data="toggle:raid")],
        [InlineKeyboardButton(text=f"🔄 Anti-spam: {spam}", callback_data="spam:next")],
        [InlineKeyboardButton(text="🔄 Обновить", callback_data="panel:refresh")],
    ])

async def require_callback_admin(callback):
    if not callback.message:
        await callback.answer()
        return False
    try:
        member = await bot.get_chat_member(callback.message.chat.id, callback.from_user.id)
        if member.status not in ("creator", "administrator"):
            await callback.answer("Только администраторы могут менять настройки.", show_alert=True)
            return False
        return True
    except (TelegramBadRequest, TelegramForbiddenError):
        await callback.answer("Не удалось проверить права.", show_alert=True)
        return False

@dp.callback_query(F.data.startswith("toggle:"))
async def panel_toggle(callback: CallbackQuery):
    if not callback.message or not await require_callback_admin(callback):
        return
    chat_id = callback.message.chat.id
    columns = {"welcome": "welcome_enabled", "links": "links_enabled", "raid": "antiraid_enabled"}
    column = columns.get(callback.data.split(":", 1)[1])
    if not column:
        await callback.answer()
        return
    indexes = {"welcome_enabled": 0, "links_enabled": 1, "antiraid_enabled": 2}
    current = get_settings(chat_id)
    value = 0 if current[indexes[column]] else 1
    db.execute(f"UPDATE opentg_settings SET {column}=? WHERE chat_id=?", (value, chat_id))
    db.commit()
    await callback.message.edit_reply_markup(reply_markup=panel_keyboard(chat_id))
    await callback.answer("Настройка обновлена.")

@dp.callback_query(F.data == "spam:next")
async def panel_spam(callback: CallbackQuery):
    if not callback.message or not await require_callback_admin(callback):
        return
    chat_id = callback.message.chat.id
    current = get_settings(chat_id)[3]
    value = current + 1 if current < 20 else 2
    db.execute("UPDATE opentg_settings SET antispam_limit=? WHERE chat_id=?", (value, chat_id))
    db.commit()
    await callback.message.edit_reply_markup(reply_markup=panel_keyboard(chat_id))
    await callback.answer(f"Лимит: {value}")

@dp.callback_query(F.data == "panel:refresh")
async def panel_refresh(callback: CallbackQuery):
    if not callback.message or not await require_callback_admin(callback):
        return
    await callback.message.edit_reply_markup(reply_markup=panel_keyboard(callback.message.chat.id))
    await callback.answer("Панель обновлена.")

@dp.message(Command("start"))
async def start(message: Message):
    await message.answer(f"Привет! Я OpenTG v{VERSION}.\nИспользуй /help для списка команд.")

@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer(tr(message.chat.id, "help"))

@dp.message(Command("about"))
async def about(message: Message):
    await message.answer(f"OpenTG v{VERSION}\nTelegram moderation bot.\nPython + aiogram 3 + SQLite.")

@dp.message(Command("version"))
async def version(message: Message):
    await message.answer(f"🏷 OpenTG v{VERSION}\nСтатус: рабочая версия\nБаза данных: SQLite\nЯзыки: RU / UZ")

@dp.message(Command("panel"))
async def panel(message: Message):
    if not await is_admin(message):
        await message.reply(tr(message.chat.id, "admin"))
        return
    await message.answer("⚙️ OpenTG — панель управления:", reply_markup=panel_keyboard(message.chat.id))

@dp.message(Command("settings"))
async def settings_command(message: Message):
    if not await is_admin(message):
        await message.reply(tr(message.chat.id, "admin"))
        return
    welcome, links, raid, spam = get_settings(message.chat.id)
    lang = get_lang(message.chat.id)
    await message.answer(tr(
        message.chat.id, "settings",
        welcome=TEXTS[lang]["enabled" if welcome else "disabled"],
        links=TEXTS[lang]["enabled" if links else "disabled"],
        raid=TEXTS[lang]["enabled" if raid else "disabled"],
        spam=spam
    ))

async def change_setting(message, column):
    if not await is_admin(message):
        await message.reply(tr(message.chat.id, "admin"))
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or parts[1].lower() not in ("on", "off"):
        await message.reply(tr(message.chat.id, "bad_setting"))
        return
    get_settings(message.chat.id)
    value = 1 if parts[1].lower() == "on" else 0
    db.execute(f"UPDATE opentg_settings SET {column}=? WHERE chat_id=?", (value, message.chat.id))
    db.commit()
    await message.reply(tr(message.chat.id, "changed"))

@dp.message(Command("welcome"))
async def welcome_setting(message): await change_setting(message, "welcome_enabled")

@dp.message(Command("links"))
async def links_setting(message): await change_setting(message, "links_enabled")

@dp.message(Command("antiraid"))
async def raid_setting(message): await change_setting(message, "antiraid_enabled")

@dp.message(Command("antispam"))
async def spam_setting(message):
    if not await is_admin(message):
        await message.reply(tr(message.chat.id, "admin"))
        return
    parts = (message.text or "").split()
    try:
        limit = int(parts[1])
        if not 2 <= limit <= 20:
            raise ValueError
    except (ValueError, IndexError):
        await message.reply(tr(message.chat.id, "bad_limit"))
        return
    get_settings(message.chat.id)
    db.execute("UPDATE opentg_settings SET antispam_limit=? WHERE chat_id=?", (limit, message.chat.id))
    db.commit()
    await message.reply(tr(message.chat.id, "changed"))

@dp.message(Command("lang"))
async def lang_command(message):
    if not await is_admin(message):
        await message.reply(tr(message.chat.id, "admin"))
        return
    parts = (message.text or "").split()
    if len(parts) != 2 or parts[1].lower() not in ("ru", "uz"):
        await message.reply("Используй /lang ru или /lang uz.")
        return
    db.execute("INSERT OR REPLACE INTO group_settings (chat_id, language) VALUES (?, ?)",
               (message.chat.id, parts[1].lower()))
    db.commit()
    await message.reply("Язык изменён." if parts[1].lower() == "ru" else "Til o'zgartirildi.")

@dp.message(Command("allowlink"))
async def allowlink(message):
    if not await is_admin(message):
        await message.reply(tr(message.chat.id, "admin")); return
    parts = (message.text or "").split(maxsplit=1)
    domain = normalize_domain(parts[1]) if len(parts) > 1 else None
    if not domain:
        await message.reply(tr(message.chat.id, "bad_domain")); return
    db.execute("INSERT OR IGNORE INTO allowed_links VALUES (?, ?)", (message.chat.id, domain))
    db.commit()
    await message.reply(tr(message.chat.id, "link_added", domain=domain))

@dp.message(Command("dellink"))
async def dellink(message):
    if not await is_admin(message):
        await message.reply(tr(message.chat.id, "admin")); return
    parts = (message.text or "").split(maxsplit=1)
    domain = normalize_domain(parts[1]) if len(parts) > 1 else None
    if not domain:
        await message.reply(tr(message.chat.id, "bad_domain")); return
    db.execute("DELETE FROM allowed_links WHERE chat_id=? AND domain=?", (message.chat.id, domain))
    db.commit()
    await message.reply(tr(message.chat.id, "link_removed"))

@dp.message(Command("linklist"))
async def linklist(message):
    if not await is_admin(message):
        await message.reply(tr(message.chat.id, "admin")); return
    rows = db.execute("SELECT domain FROM allowed_links WHERE chat_id=? ORDER BY domain", (message.chat.id,)).fetchall()
    if not rows:
        await message.reply(tr(message.chat.id, "no_links")); return
    await message.reply("🔗 Разрешённые домены:\n" + "\n".join("• " + row[0] for row in rows))

@dp.message(Command("banlist"))
async def banlist(message):
    if not await is_admin(message):
        await message.reply(tr(message.chat.id, "admin")); return
    rows = db.execute("SELECT user_id, reason FROM banned_users WHERE chat_id=? ORDER BY created_at DESC LIMIT 30", (message.chat.id,)).fetchall()
    if not rows:
        await message.reply(tr(message.chat.id, "no_bans")); return
    await message.reply("🚫 Заблокированные пользователи:\n" + "\n".join(f"ID: {uid} — {reason}" for uid, reason in rows))

@dp.message(Command("warn"))
async def warn(message):
    target = await get_target(message)
    if not await can_moderate(message, target): return
    row = db.execute("SELECT count FROM warnings WHERE chat_id=? AND user_id=?", (message.chat.id, target.id)).fetchone()
    count = (row[0] if row else 0) + 1
    db.execute("INSERT OR REPLACE INTO warnings VALUES (?, ?, ?)", (message.chat.id, target.id, count))
    db.commit()
    save_log(message.chat.id, moderator_id(message), target.id, "WARN")
    if count >= 3:
        try:
            await bot.ban_chat_member(message.chat.id, target.id, until_date=int(time.time()) + 86400)
            db.execute("INSERT OR REPLACE INTO banned_users VALUES (?, ?, ?, ?)",
                       (message.chat.id, target.id, "3 предупреждения", int(time.time())))
            db.commit()
            await message.reply(tr(message.chat.id, "autoban"))
            save_log(message.chat.id, moderator_id(message), target.id, "AUTO_BAN_24H")
        except TelegramBadRequest:
            await message.reply("Не удалось заблокировать участника.")
    else:
        await message.reply(tr(message.chat.id, "warn", count=count))

@dp.message(Command("warns"))
async def warns(message):
    target = await get_target(message)
    if not await can_moderate(message, target): return
    row = db.execute("SELECT count FROM warnings WHERE chat_id=? AND user_id=?", (message.chat.id, target.id)).fetchone()
    count = row[0] if row else 0
    await message.reply(tr(message.chat.id, "no_warns") if count == 0 else tr(message.chat.id, "warns", count=count))

@dp.message(Command("clearwarns"))
async def clearwarns(message):
    target = await get_target(message)
    if not await can_moderate(message, target): return
    db.execute("DELETE FROM warnings WHERE chat_id=? AND user_id=?", (message.chat.id, target.id))
    db.commit()
    save_log(message.chat.id, moderator_id(message), target.id, "CLEAR_WARNS")
    await message.reply(tr(message.chat.id, "clear"))

@dp.message(Command("kick"))
async def kick(message):
    target = await get_target(message)
    if not await can_moderate(message, target): return
    try:
        await bot.ban_chat_member(message.chat.id, target.id)
        await bot.unban_chat_member(message.chat.id, target.id)
        save_log(message.chat.id, moderator_id(message), target.id, "KICK")
        await message.reply(tr(message.chat.id, "kick"))
    except TelegramBadRequest:
        await message.reply("Не удалось исключить участника. Проверь права бота.")

@dp.message(Command("ban"))
async def ban(message):
    target = await get_target(message)
    if not await can_moderate(message, target): return
    try:
        await bot.ban_chat_member(message.chat.id, target.id)
        db.execute("INSERT OR REPLACE INTO banned_users VALUES (?, ?, ?, ?)",
                   (message.chat.id, target.id, "Блокировка модератором", int(time.time())))
        db.commit()
        save_log(message.chat.id, moderator_id(message), target.id, "BAN")
        await message.reply(tr(message.chat.id, "ban"))
    except TelegramBadRequest:
        await message.reply("Не удалось заблокировать участника. Проверь права бота.")

@dp.message(Command("unban"))
async def unban(message):
    if not await is_admin(message):
        await message.reply(tr(message.chat.id, "admin")); return
    target = await get_target(message)
    if not target:
        await message.reply(tr(message.chat.id, "reply")); return
    try:
        await bot.unban_chat_member(message.chat.id, target.id)
        db.execute("DELETE FROM banned_users WHERE chat_id=? AND user_id=?", (message.chat.id, target.id))
        db.commit()
        save_log(message.chat.id, moderator_id(message), target.id, "UNBAN")
        await message.reply(tr(message.chat.id, "unban"))
    except TelegramBadRequest:
        await message.reply("Не удалось снять блокировку.")

@dp.message(Command("mute"))
async def mute(message):
    target = await get_target(message)
    if not await can_moderate(message, target): return
    parts = (message.text or "").split()
    try:
        seconds = max(1, min(int(parts[1]), 2592000))
    except (ValueError, IndexError):
        seconds = 300
    try:
        await set_mute(message.chat.id, target.id, seconds)
        save_log(message.chat.id, moderator_id(message), target.id, "MUTE")
        await message.reply(tr(message.chat.id, "mute", seconds=seconds))
    except TelegramBadRequest:
        await message.reply("Не удалось выдать мут. Проверь права бота.")

@dp.message(Command("unmute"))
async def unmute(message):
    target = await get_target(message)
    if not await can_moderate(message, target): return
    try:
        await bot.restrict_chat_member(
            message.chat.id, target.id,
            permissions=ChatPermissions(
                can_send_messages=True, can_send_audios=True,
                can_send_documents=True, can_send_photos=True,
                can_send_videos=True, can_send_video_notes=True,
                can_send_voice_notes=True, can_send_polls=True,
                can_send_other_messages=True, can_add_web_page_previews=True
            )
        )
        save_log(message.chat.id, moderator_id(message), target.id, "UNMUTE")
        await message.reply(tr(message.chat.id, "unmute"))
    except TelegramBadRequest:
        await message.reply("Не удалось снять мут.")

@dp.message(Command("modlog"))
async def modlog(message):
    if not await is_admin(message):
        await message.reply(tr(message.chat.id, "admin")); return
    rows = db.execute(
        "SELECT moderator_id, target_id, action, created_at FROM modlog "
        "WHERE chat_id=? ORDER BY id DESC LIMIT 10", (message.chat.id,)
    ).fetchall()
    if not rows:
        await message.reply(tr(message.chat.id, "log_empty")); return
    lines = ["📋 Последние действия модерации:"]
    for moderator, target, action, created in rows:
        date = time.strftime("%d.%m %H:%M", time.localtime(created))
        lines.append(f"{date} | {action} | модератор {moderator} | участник {target}")
    await message.reply("\n".join(lines))

@dp.chat_member()
async def welcome_new_member(event: ChatMemberUpdated):
    if event.chat.type not in ("group", "supergroup"):
        return
    old_status = event.old_chat_member.status
    new_status = event.new_chat_member.status
    if new_status not in ("member", "restricted") or old_status not in ("left", "kicked"):
        return
    welcome, links, raid, spam = get_settings(event.chat.id)
    if welcome:
        try:
            await bot.send_message(event.chat.id, tr(event.chat.id, "welcome", name=event.new_chat_member.user.full_name))
        except TelegramBadRequest:
            pass
    if raid:
        now = time.time()
        history = raid_joins[event.chat.id]
        history.append(now)
        while history and now - history[0] > RAID_WINDOW:
            history.popleft()
        if len(history) >= RAID_LIMIT:
            await bot.send_message(event.chat.id, tr(event.chat.id, "raid"))
            history.clear()

@dp.message()
async def message_protection(message: Message):
    if message.chat.type not in ("group", "supergroup") or not message.from_user or message.from_user.is_bot:
        return
    try:
        member = await bot.get_chat_member(message.chat.id, message.from_user.id)
        if member.status in ("creator", "administrator"):
            return
        welcome, links, raid, spam_limit = get_settings(message.chat.id)

        if links:
            forbidden = [d for d in extract_domains(message) if not is_allowed_domain(message.chat.id, d)]
            if forbidden:
                await message.delete()
                await set_mute(message.chat.id, message.from_user.id, LINK_MUTE_SECONDS)
                await message.answer(tr(message.chat.id, "link"))
                save_log(message.chat.id, 0, message.from_user.id, "LINK_MUTE_5M")
                return

        now = time.time()
        history = spam_messages[(message.chat.id, message.from_user.id)]
        history.append(now)
        while history and now - history[0] > SPAM_SECONDS:
            history.popleft()
        if len(history) > spam_limit:
            await set_mute(message.chat.id, message.from_user.id, 60)
            history.clear()
            await message.answer("🚫 Антиспам: мут на 60 секунд.")
            save_log(message.chat.id, 0, message.from_user.id, "ANTISPAM_MUTE")
    except (TelegramBadRequest, TelegramForbiddenError):
        # Обычно это означает, что у бота недостаточно прав или сообщение уже недоступно.
        return

async def main():
    print(f"OpenTG v{VERSION}: бот запускается")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        db.close()
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())
