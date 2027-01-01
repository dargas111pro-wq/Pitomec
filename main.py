#!/usr/bin/env python3
"""Бот-питомец для Telegram Business + закрытый Mini App для просмотра переписок."""
import datetime
import hashlib
import hmac
import html
import json
import logging
import os
import random
import sqlite3
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

log = logging.getLogger("pet")

DB_PATH = os.getenv("PET_DB") or ("/app/data/pets.db" if os.path.isdir("/app/data") else "pets.db")
IMAGE_KEY = os.getenv("IMAGE_API_KEY", "").strip()
APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.dirname(os.path.abspath(DB_PATH))
AVATAR_DIR = os.path.join(DATA_DIR, "avatars")
MEDIA_DIR = os.path.join(DATA_DIR, "media")
OWNER_ID = int(os.getenv("OWNER_ID", "7795597586") or "0")

_avatar_lock = threading.Lock()
_avatar_mem = {}

ADMIN_BIZ_COMMANDS = ("/mut", "/unmut", "/spam")
WHERE_COMMANDS = ("/where", "/чаты", "/chats")
SORA_COMMANDS = ("/сора", "/sora", "/sora_analysis")


def picture_path(name):
    path = os.path.join(APP_DIR, "img", f"{name}.jpg")
    return path if os.path.isfile(path) else os.path.join(APP_DIR, f"{name}.jpg")


PICTURE_OF = {"cat": "kitten", "dog": "puppy", "dragon": "baby dragon", "hamster": "hamster"}
DECAY_PER_HOUR = {"food": 6, "joy": 4, "clean": 3}
TZ_HOURS = int(os.getenv("TZ_HOURS", "3"))
NAG_EVERY = 4 * 3600
NAG_HOURS = range(9, 23)
SPECIES = {"cat": "kitten"}

ACTIONS = {
    "feed": ({"food": 30, "clean": -5}, 60, "Ммм, вкусно! Спасибо, {who}!"),
    "play": ({"joy": 25, "food": -8, "clean": -8}, 60, "{who}, давай ещё!"),
    "wash": ({"clean": 40, "joy": -5}, 60, "{who}, я теперь блестю!"),
    "pet":  ({"joy": 12}, 30, "Мур. Как приятно, {who}!"),
}

COMMANDS = {
    "/pet": "show", "/питомец": "show", "/start": "show",
    "/покормить": "feed", "/feed": "feed",
    "/погладить": "pet", "/stroke": "pet",
    "/поиграть": "play", "/play": "play",
    "/помыть": "wash", "/wash": "wash",
    "/фото": "redraw", "/photo": "redraw",
    "/тихо": "quiet", "/quiet": "quiet",
    "/отпустить": "release", "/release": "release",
    "/помощь": "help", "/help": "help",
    "/серия": "streak", "/streak": "streak",
    "/предсказание": "predict", "/predict": "predict",
}
NEW_COMMANDS = ("/завести", "/new")
BROWSER_COMMANDS = ("/browser", "/переписки", "/messages")

STREAK_WINDOW_DAYS = 9
STREAK_WARN_HOUR = 22
PREDICT_COOLDOWN = 20 * 3600
SORA_GAP = 3 * 3600
PREDICTIONS = [
    "Сегодня получится то, что давно откладывали — просто возьмитесь вдвоём.",
    "Нежданный звонок или сообщение принесёт хорошую новость.",
    "Вечер лучше провести без телефонов — будет что вспомнить.",
    "Маленькая ссора сегодня ничего не значит, а вот разговор после неё — многое.",
    "Кто-то из вас сегодня удивит другого. Будьте начеку.",
    "Хороший день для того, чтобы сказать вслух то, что давно думали.",
    "Сладкое сегодня можно: звёзды не против.",
    "День принесёт повод для смеха, даже если начнётся не очень.",
    "Прогулка вдвоём сегодня пойдёт на пользу больше, чем кажется.",
    "Кто-то забудет ответить вовремя — не придавайте значения.",
    "Сегодня стоит довериться случаю, а не плану.",
    "Маленький подарок без повода сделает день лучше обоим.",
    "День хорош для того, чтобы помириться, если есть с чем.",
    "Будет минута тишины вдвоём — и это именно то, что нужно.",
    "Сегодня один из вас прав чуть больше, чем обычно. Определять — не боту.",
    "Хороший вечер для старого фильма и чего-нибудь вкусного.",
    "То, что казалось проблемой утром, к вечеру решится само.",
    "Сегодня стоит спросить прямо, а не гадать.",
]

HELP = ("🐾 <b>Команды</b>\n"
        ".серия — счётчик дней, когда пишете оба\n"
        ".предсказание — предсказание на сегодня (нажать должны оба)\n"
        ".сора — разбор соры: выбрать последнюю или прошлую\n"
        ".питомец — позвать (если его нет, появится яйцо)\n"
        ".питомец Имя — яйцо с этим именем\n"
        ".имя Имя — предложить новое имя\n"
        ".ник Имя — как питомцу звать собеседника\n"
        ".покормить .погладить .поиграть .помыть\n"
        ".фото — новый портрет\n"
        ".тихо — выключить или включить сообщения от питомца\n"
        ".отпустить — попрощаться")


class TelegramError(Exception):
    def __init__(self, code, description):
        super().__init__(f"{code}: {description}")
        self.code = code
        self.description = description


class Telegram:
    def __init__(self, token):
        self.token = token
        self.base = f"https://api.telegram.org/bot{token}/"

    def call(self, method, **params):
        data = json.dumps({k: v for k, v in params.items() if v is not None}).encode()
        req = urllib.request.Request(self.base + method, data,
                                     {"Content-Type": "application/json"})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=70) as resp:
                    return json.load(resp)["result"]
            except urllib.error.HTTPError as e:
                body = json.load(e)
                wait = body.get("parameters", {}).get("retry_after")
                if wait and attempt < 2:
                    time.sleep(wait)
                    continue
                raise TelegramError(e.code, body.get("description", "")) from None

    def upload_file(self, path, method, field, **params):
        boundary = uuid.uuid4().hex
        body = b""
        for key, value in params.items():
            if value is None:
                continue
            if isinstance(value, dict):
                value = json.dumps(value)
            body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                     f'name="{key}"\r\n\r\n{value}\r\n').encode()
        filename = os.path.basename(path)
        with open(path, "rb") as f:
            file_bytes = f.read()
        body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                 f'name="{field}"; filename="{filename}"\r\n'
                 "Content-Type: application/octet-stream\r\n\r\n").encode()
        body += file_bytes + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            self.base + method, body,
            {"Content-Type": f"multipart/form-data; boundary={boundary}"})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.load(resp)["result"]
        except urllib.error.HTTPError as e:
            raise TelegramError(e.code, json.load(e).get("description", "")) from None

    def upload_photo(self, photo, method="sendPhoto", field="photo", **params):
        boundary = uuid.uuid4().hex
        body = b""
        for key, value in params.items():
            if value is None:
                continue
            if isinstance(value, dict):
                value = json.dumps(value)
            body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                     f'name="{key}"\r\n\r\n{value}\r\n').encode()
        body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                 f'name="{field}"; filename="pet.jpg"\r\n'
                 "Content-Type: image/jpeg\r\n\r\n").encode()
        body += photo + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            self.base + method, body,
            {"Content-Type": f"multipart/form-data; boundary={boundary}"})
        try:
            with urllib.request.urlopen(req, timeout=70) as resp:
                return json.load(resp)["result"]
        except urllib.error.HTTPError as e:
            raise TelegramError(e.code, json.load(e).get("description", "")) from None


def draw_pet(species):
    image = ai_picture(species)
    if image:
        return image
    try:
        with open(picture_path(species), "rb") as f:
            return f.read()
    except OSError as e:
        log.warning("Нет готовой картинки: %s", e)
        return None


def ai_picture(species):
    ai_picture.error = "не задан IMAGE_API_KEY"
    if not IMAGE_KEY:
        return None
    subject = ("a pale speckled egg wrapped in a blue scarf on a round blue cushion" if species == "egg"
               else f"a cute {SPECIES[species]} with a blue neckerchief sitting on a round blue cushion")
    prompt = f"{subject}, pastel blue background, soap bubbles, soft 3d cartoon style, no text"
    url = ("https://gen.pollinations.ai/image/" + urllib.parse.quote(prompt)
           + f"?width=1024&height=768&seed={uuid.uuid4().int % 1000000}")
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {IMAGE_KEY}", "User-Agent": "pet-bot/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            if resp.headers.get_content_maintype() != "image":
                ai_picture.error = "генератор вернул не картинку"
                log.warning("Картинка не получилась: %s", ai_picture.error)
                return None
            data = resp.read()
            ai_picture.error = None
            return data
    except OSError as e:
        ai_picture.error = str(e)
        log.warning("Картинка не получилась: %s", e)
        return None


ai_picture.error = None


def pair_key(first, second):
    low, high = sorted((int(first), int(second)))
    return f"pair:{low}:{high}"


def is_owner(store, user_id):
    if not user_id:
        return False
    if OWNER_ID:
        return int(user_id) == OWNER_ID
    try:
        return int(user_id) in store.owner_ids()
    except Exception:
        return False


def human_duration(seconds):
    if seconds >= 86400:
        return f"{seconds // 86400} д"
    if seconds >= 3600:
        return f"{seconds // 3600} ч"
    if seconds >= 60:
        return f"{seconds // 60} мин"
    return f"{seconds} сек"


def parse_duration(arg):
    arg = (arg or "").strip().lower()
    if not arg:
        return -1
    try:
        if arg.endswith("d"):
            return int(arg[:-1]) * 86400
        if arg.endswith("h"):
            return int(arg[:-1]) * 3600
        if arg.endswith("m"):
            return int(arg[:-1]) * 60
        if arg.endswith("s"):
            return int(arg[:-1])
        return int(arg) * 60
    except ValueError:
        return None


def ru_plural(n, one, few, many):
    n = abs(int(n))
    if 11 <= n % 100 <= 14:
        return many
    tail = n % 10
    if tail == 1:
        return one
    if 2 <= tail <= 4:
        return few
    return many


def streak_key(scope):
    return "streak:" + scope


def predict_key(scope):
    return "predict:" + scope


def new_streak():
    return {"days": {}, "streak": 0}


def day_label(day_index):
    dt = datetime.datetime.utcfromtimestamp(day_index * 86400 - TZ_HOURS * 3600)
    return ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"][dt.weekday()]


def touch_streak(streak, day, sender_id, owner_id, partner_id):
    days = streak.setdefault("days", {})
    ids = days.setdefault(str(day), [])
    if sender_id not in ids:
        ids.append(sender_id)
    for key in [k for k in days if int(k) < day - STREAK_WINDOW_DAYS]:
        del days[key]
    both_today = owner_id in ids and partner_id in ids
    count, d = 0, day if both_today else day - 1
    while owner_id in days.get(str(d), ()) and partner_id in days.get(str(d), ()):
        count += 1
        d -= 1
    streak["streak"] = count
    return both_today


def streak_card(streak, day, owner, partner):
    days = streak.get("days", {})
    week = list(range(day - 6, day + 1))
    names = [day_label(d) for d in week]

    def cell(d):
        o = owner["id"] in days.get(str(d), ())
        p = partner["id"] in days.get(str(d), ())
        if o and p:
            return "🔥"
        if o or p:
            return "🟡"
        return "▫️"

    cells = [cell(d) for d in week]
    today_ids = days.get(str(day), [])
    waiting = [html.escape(p["first_name"]) for p in (owner, partner)
               if p["id"] not in today_ids]

    if not waiting:
        status = "Сегодня оба на месте — серия в безопасности ✅"
    elif len(waiting) == 1:
        status = f"Сегодня ещё не написал(а): {waiting[0]}"
    else:
        status = "Сегодня ещё никто не написал 👀"

    n = streak.get("streak", 0)
    word = ru_plural(n, "день", "дня", "дней")

    header = "  ".join(f"<code>{html.escape(x)}</code>" for x in names)
    row = "   ".join(cells)
    return (f"🔥 <b>Серия — {n} {word}</b>\n"
            f"<blockquote>{status}</blockquote>\n"
            f"{header}\n"
            f"{row}\n"
            f"<i>🔥 оба писали · 🟡 писал один · ▫️ никто</i>")


def _media_type(msg):
    if msg.get("text"):
        return "text"
    if msg.get("photo"):
        return "photo"
    if msg.get("video"):
        return "video"
    if msg.get("document"):
        return "document"
    if msg.get("audio"):
        return "audio"
    if msg.get("voice"):
        return "voice"
    if msg.get("video_note"):
        return "video_note"
    if msg.get("sticker"):
        return "sticker"
    if msg.get("animation"):
        return "animation"
    return "other"


def _file_id(msg):
    for key in ("photo", "document", "video", "audio", "voice",
                "sticker", "animation", "video_note"):
        val = msg.get(key)
        if val:
            if isinstance(val, list):
                return val[-1]["file_id"]
            return val.get("file_id")
    return None


def download_file_by_id(api, file_id, chat_id, message_id, media_type=""):
    if not file_id:
        return None
    for attempt in range(2):
        try:
            info = api.call("getFile", file_id=file_id)
            file_path = (info or {}).get("file_path")
            if not file_path:
                return None
            size = (info or {}).get("file_size") or 0
            if size and size > 20 * 1024 * 1024:
                log.warning("Файл больше 20 МБ: chat=%s msg=%s size=%s", chat_id, message_id, size)
                return None
            url = f"https://api.telegram.org/file/bot{api.token}/{file_path}"
            with urllib.request.urlopen(url, timeout=60) as resp:
                data = resp.read()
            os.makedirs(MEDIA_DIR, exist_ok=True)
            ext = os.path.splitext(file_path)[1]
            if not ext:
                ext = {"photo": ".jpg", "video": ".mp4", "video_note": ".mp4",
                       "animation": ".mp4", "voice": ".ogg", "audio": ".mp3"}.get(media_type, ".bin")
            local = os.path.join(MEDIA_DIR, f"{chat_id}_{message_id}{ext}")
            with open(local, "wb") as f:
                f.write(data)
            return local
        except Exception as e:
            log.info("download_file_by_id %s/%s attempt %s: %s",
                     chat_id, message_id, attempt, e)
            if attempt == 0:
                time.sleep(1)
    return None


def download_media(api, msg, chat_id, message_id):
    file_id = _file_id(msg)
    if not file_id:
        return None
    return download_file_by_id(api, file_id, chat_id, message_id, _media_type(msg))


def fetch_avatar(api, uid):
    os.makedirs(AVATAR_DIR, exist_ok=True)
    path = os.path.join(AVATAR_DIR, f"{uid}.jpg")
    none_path = os.path.join(AVATAR_DIR, f"{uid}.none")
    now = time.time()
    if os.path.isfile(path) and now - os.path.getmtime(path) < 12 * 3600:
        try:
            with open(path, "rb") as f:
                return f.read()
        except OSError:
            pass
    if os.path.isfile(none_path) and now - os.path.getmtime(none_path) < 1800:
        return None
    try:
        res = api.call("getUserProfilePhotos", user_id=int(uid), limit=1)
        photos = (res or {}).get("photos") or []
        if not photos or not photos[0]:
            with open(none_path, "wb") as f:
                f.write(b"")
            return None
        file_id = photos[0][-1]["file_id"]
        info = api.call("getFile", file_id=file_id)
        file_path = (info or {}).get("file_path")
        if not file_path:
            return None
        url = f"https://api.telegram.org/file/bot{api.token}/{file_path}"
        with urllib.request.urlopen(url, timeout=30) as resp:
            data = resp.read()
        with open(path, "wb") as f:
            f.write(data)
        return data
    except Exception as e:
        log.info("avatar %s: %s", uid, e)
        return None


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.lock = threading.RLock()
        self.db.execute("CREATE TABLE IF NOT EXISTS pets "
                        "(scope TEXT PRIMARY KEY, data TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS aliases "
                        "(viewer INTEGER, target INTEGER, name TEXT, "
                        "PRIMARY KEY (viewer, target))")
        self._init_biz()
        self.migrate()

    def _init_biz(self):
        with self.lock:
            self.db.execute("""CREATE TABLE IF NOT EXISTS biz_chats (
                chat_id INTEGER PRIMARY KEY,
                conn_id TEXT,
                owner_id INTEGER,
                owner_name TEXT,
                owner_username TEXT,
                partner_name TEXT,
                partner_username TEXT,
                last_seen INTEGER,
                muted_until INTEGER DEFAULT 0
            )""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS biz_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                from_id INTEGER,
                from_name TEXT,
                from_username TEXT,
                text TEXT,
                media_type TEXT,
                file_id TEXT,
                local_file TEXT,
                date INTEGER,
                deleted INTEGER DEFAULT 0,
                edited INTEGER DEFAULT 0,
                original_text TEXT,
                deleted_at INTEGER,
                edited_at INTEGER,
                view_once INTEGER DEFAULT 0,
                UNIQUE(chat_id, message_id)
            )""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS biz_connections (
                conn_id TEXT PRIMARY KEY,
                user_id INTEGER,
                name TEXT,
                username TEXT,
                is_enabled INTEGER,
                updated INTEGER
            )""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS biz_message_edits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER,
                message_id INTEGER,
                old_text TEXT,
                old_media_type TEXT,
                old_file_id TEXT,
                old_local_file TEXT,
                edited_at INTEGER
            )""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS biz_settings (
                owner_id INTEGER PRIMARY KEY,
                mute_deleted INTEGER DEFAULT 0,
                mute_edited INTEGER DEFAULT 0
            )""")
            for table, col, ctype in (
                ("biz_chats", "partner_username", "TEXT"),
                ("biz_chats", "owner_username", "TEXT"),
                ("biz_chats", "muted_until", "INTEGER DEFAULT 0"),
                ("biz_messages", "from_username", "TEXT"),
                ("biz_messages", "local_file", "TEXT"),
                ("biz_messages", "deleted", "INTEGER DEFAULT 0"),
                ("biz_messages", "edited", "INTEGER DEFAULT 0"),
                ("biz_messages", "original_text", "TEXT"),
                ("biz_messages", "deleted_at", "INTEGER"),
                ("biz_messages", "edited_at", "INTEGER"),
                ("biz_messages", "view_once", "INTEGER DEFAULT 0"),
            ):
                cols = [r[1] for r in self.db.execute(f"PRAGMA table_info({table})")]
                if col not in cols:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ctype}")
            self.db.execute("CREATE INDEX IF NOT EXISTS idx_biz_chat_date "
                            "ON biz_messages(chat_id, date)")
            self.db.execute("CREATE INDEX IF NOT EXISTS idx_biz_owner "
                            "ON biz_chats(owner_id, last_seen)")
            self.db.commit()

    def save_connection(self, conn):
        user = conn.get("user") or {}
        uid = user.get("id")
        if not uid:
            return
        name = " ".join(filter(None, (user.get("first_name"), user.get("last_name")))) or "Я"
        username = (user.get("username") or "").strip()
        with self.lock, self.db:
            self.db.execute("""INSERT INTO biz_connections
                (conn_id, user_id, name, username, is_enabled, updated)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(conn_id) DO UPDATE SET
                    user_id=excluded.user_id,
                    name=excluded.name,
                    username=CASE WHEN excluded.username != '' THEN excluded.username
                        ELSE biz_connections.username END,
                    is_enabled=excluded.is_enabled,
                    updated=excluded.updated""",
                (conn.get("id"), int(uid), name, username,
                 1 if conn.get("is_enabled") else 0, int(time.time())))

    def save_biz_message(self, msg, conn_id, owner_id, owner_name, owner_username=""):
        chat_id = msg["chat"]["id"]
        chat = msg["chat"]
        partner_name = " ".join(filter(None, (chat.get("first_name"), chat.get("last_name")))) or "Друг"
        partner_username = (chat.get("username") or "").strip()
        sender = msg.get("from", {})
        from_id = sender.get("id")
        from_name = " ".join(filter(None, (sender.get("first_name"), sender.get("last_name")))) or "?"
        from_username = (sender.get("username") or "").strip()
        if not partner_username and from_id == chat_id and from_username:
            partner_username = from_username
        text = msg.get("text") or msg.get("caption") or ""
        media = _media_type(msg)
        file_id = _file_id(msg)
        now = msg.get("date") or int(time.time())
        with self.lock, self.db:
            self.db.execute("""INSERT INTO biz_chats
                (chat_id, conn_id, owner_id, owner_name, owner_username,
                 partner_name, partner_username, last_seen)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    conn_id=excluded.conn_id,
                    owner_id=excluded.owner_id,
                    owner_name=excluded.owner_name,
                    owner_username=CASE WHEN excluded.owner_username != ''
                        THEN excluded.owner_username ELSE biz_chats.owner_username END,
                    partner_name=excluded.partner_name,
                    partner_username=CASE WHEN excluded.partner_username != ''
                        THEN excluded.partner_username ELSE biz_chats.partner_username END,
                    last_seen=excluded.last_seen""",
                (chat_id, conn_id, owner_id, owner_name, owner_username,
                 partner_name, partner_username, now))
            self.db.execute("""INSERT INTO biz_messages
                (chat_id, message_id, from_id, from_name, from_username,
                 text, media_type, file_id, date)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id, message_id) DO UPDATE SET
                    from_username=CASE WHEN excluded.from_username != ''
                        THEN excluded.from_username ELSE biz_messages.from_username END""",
                (chat_id, msg.get("message_id"), from_id, from_name, from_username,
                 text, media, file_id, now))

    def get_biz_message(self, chat_id, message_id):
        with self.lock:
            row = self.db.execute("""SELECT chat_id, message_id, from_id, from_name, from_username,
                text, media_type, file_id, local_file, date, deleted, edited, original_text, view_once
                FROM biz_messages WHERE chat_id=? AND message_id=?""", (chat_id, message_id)).fetchone()
        if not row:
            return None
        keys = ("chat_id", "message_id", "from_id", "from_name", "from_username", "text",
                "media_type", "file_id", "local_file", "date", "deleted", "edited",
                "original_text", "view_once")
        return dict(zip(keys, row))

    def set_local_file(self, chat_id, message_id, local_file):
        with self.lock, self.db:
            self.db.execute("UPDATE biz_messages SET local_file=? WHERE chat_id=? AND message_id=?",
                            (local_file, chat_id, message_id))

    def update_biz_message_edit(self, chat_id, message_id, new_text, new_media, new_file_id, local_file, now):
        old = self.get_biz_message(chat_id, message_id)
        if not old:
            return None
        with self.lock, self.db:
            self.db.execute("""INSERT INTO biz_message_edits
                (chat_id, message_id, old_text, old_media_type, old_file_id, old_local_file, edited_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (chat_id, message_id, old["text"], old["media_type"], old["file_id"],
                 old["local_file"], now))
            self.db.execute("""UPDATE biz_messages SET text=?, media_type=?, file_id=?,
                local_file=COALESCE(?, local_file), edited=1, edited_at=?, original_text=?
                WHERE chat_id=? AND message_id=?""",
                (new_text, new_media, new_file_id,
                 local_file if local_file else old["local_file"], now, old["text"],
                 chat_id, message_id))
        return old

    def mark_deleted(self, chat_id, message_id, now):
        with self.lock, self.db:
            self.db.execute("UPDATE biz_messages SET deleted=1, deleted_at=? "
                            "WHERE chat_id=? AND message_id=?", (now, chat_id, message_id))

    def get_biz_chat(self, chat_id):
        with self.lock:
            row = self.db.execute("""SELECT chat_id, conn_id, owner_id, owner_name,
                owner_username, partner_name, partner_username, last_seen, muted_until
                FROM biz_chats WHERE chat_id=?""", (chat_id,)).fetchone()
        if not row:
            return None
        keys = ("chat_id", "conn_id", "owner_id", "owner_name", "owner_username",
                "partner_name", "partner_username", "last_seen", "muted_until")
        return dict(zip(keys, row))

    def set_chat_mute(self, chat_id, until):
        with self.lock, self.db:
            self.db.execute("UPDATE biz_chats SET muted_until=? WHERE chat_id=?",
                            (int(until), chat_id))

    def is_partner_muted(self, chat_id, now=None):
        now = now or int(time.time())
        with self.lock:
            row = self.db.execute("SELECT muted_until FROM biz_chats WHERE chat_id=?",
                                  (chat_id,)).fetchone()
        if not row or not row[0]:
            return False
        until = row[0]
        if until == -1 or now < until:
            return True
        with self.lock, self.db:
            self.db.execute("UPDATE biz_chats SET muted_until=0 WHERE chat_id=?", (chat_id,))
        return False

    def is_muted(self, owner_id, kind):
        with self.lock:
            row = self.db.execute("SELECT mute_deleted, mute_edited FROM biz_settings WHERE owner_id=?",
                                  (owner_id,)).fetchone()
        if not row:
            return False
        return bool(row[0]) if kind == "deleted" else bool(row[1])

    def set_mute(self, owner_id, kind, value=1):
        col = "mute_deleted" if kind == "deleted" else "mute_edited"
        with self.lock, self.db:
            self.db.execute("INSERT OR IGNORE INTO biz_settings(owner_id) VALUES(?)", (owner_id,))
            self.db.execute(f"UPDATE biz_settings SET {col}=? WHERE owner_id=?",
                            (1 if value else 0, owner_id))

    def list_owners(self):
        with self.lock:
            return self.db.execute("""
                SELECT
                    o.user_id,
                    COALESCE(
                        (SELECT name FROM biz_connections WHERE user_id = o.user_id
                         ORDER BY updated DESC LIMIT 1),
                        (SELECT owner_name FROM biz_chats WHERE owner_id = o.user_id
                         AND owner_name != '' LIMIT 1),
                        'Владелец'
                    ) AS name,
                    COALESCE(
                        (SELECT username FROM biz_connections WHERE user_id = o.user_id
                         AND username != '' ORDER BY updated DESC LIMIT 1),
                        (SELECT owner_username FROM biz_chats WHERE owner_id = o.user_id
                         AND owner_username != '' LIMIT 1),
                        ''
                    ) AS username,
                    (SELECT COUNT(*) FROM biz_chats WHERE owner_id = o.user_id) AS chats,
                    (SELECT COUNT(*) FROM biz_messages m
                     JOIN biz_chats c ON c.chat_id = m.chat_id
                     WHERE c.owner_id = o.user_id) AS messages,
                    COALESCE((SELECT MAX(last_seen) FROM biz_chats
                              WHERE owner_id = o.user_id), 0) AS last_seen
                FROM (
                    SELECT user_id FROM biz_connections WHERE user_id IS NOT NULL
                    UNION
                    SELECT owner_id FROM biz_chats WHERE owner_id IS NOT NULL
                ) o
                ORDER BY last_seen DESC
            """).fetchall()

    def list_biz_chats(self, owner_id):
        with self.lock:
            return self.db.execute("""
                SELECT chat_id, partner_name, partner_username, last_seen,
                    (SELECT COUNT(*) FROM biz_messages WHERE chat_id = biz_chats.chat_id),
                    (SELECT text FROM biz_messages WHERE chat_id = biz_chats.chat_id
                     ORDER BY date DESC, message_id DESC LIMIT 1),
                    (SELECT from_name FROM biz_messages WHERE chat_id = biz_chats.chat_id
                     ORDER BY date DESC, message_id DESC LIMIT 1),
                    (SELECT from_username FROM biz_messages WHERE chat_id = biz_chats.chat_id
                     ORDER BY date DESC, message_id DESC LIMIT 1)
                FROM biz_chats
                WHERE owner_id = ?
                ORDER BY last_seen DESC
            """, (owner_id,)).fetchall()

    def list_biz_chats_detailed(self, owner_id=None):
        with self.lock:
            sql = """
                SELECT c.chat_id, c.owner_id, c.owner_name, c.owner_username,
                       c.partner_name, c.partner_username, c.last_seen, c.muted_until,
                       (SELECT COUNT(*) FROM biz_messages WHERE chat_id = c.chat_id),
                       (SELECT text FROM biz_messages WHERE chat_id = c.chat_id
                        ORDER BY date DESC, message_id DESC LIMIT 1),
                       (SELECT from_name FROM biz_messages WHERE chat_id = c.chat_id
                        ORDER BY date DESC, message_id DESC LIMIT 1),
                       (SELECT from_username FROM biz_messages WHERE chat_id = c.chat_id
                        ORDER BY date DESC, message_id DESC LIMIT 1),
                       (SELECT date FROM biz_messages WHERE chat_id = c.chat_id
                        ORDER BY date DESC, message_id DESC LIMIT 1)
                FROM biz_chats c
            """
            params = ()
            if owner_id is not None:
                sql += " WHERE c.owner_id = ?"
                params = (owner_id,)
            sql += " ORDER BY c.last_seen DESC"
            return self.db.execute(sql, params).fetchall()

    def list_biz_messages(self, chat_id, owner_id, limit=500, offset=0, admin=False):
        with self.lock:
            if not admin:
                row = self.db.execute("SELECT owner_id FROM biz_chats WHERE chat_id=?",
                                      (chat_id,)).fetchone()
                if not row or row[0] != owner_id:
                    return None
            return self.db.execute("""
                SELECT message_id, from_id, from_name, from_username, text,
                       media_type, file_id, date, deleted, edited, original_text,
                       local_file, view_once
                FROM biz_messages WHERE chat_id=?
                ORDER BY date DESC, message_id DESC
                LIMIT ? OFFSET ?
            """, (chat_id, limit, offset)).fetchall()

    def list_recent_text_messages(self, chat_id, limit=200):
        with self.lock:
            return self.db.execute("""
                SELECT from_id, from_name, text, date
                FROM biz_messages
                WHERE chat_id=? AND text IS NOT NULL AND text != ''
                ORDER BY date DESC, message_id DESC
                LIMIT ?
            """, (chat_id, limit)).fetchall()

    def owner_ids(self):
        with self.lock:
            return [r[0] for r in self.db.execute(
                "SELECT DISTINCT owner_id FROM biz_chats WHERE owner_id IS NOT NULL")]

    def set_alias(self, viewer, target, name):
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO aliases VALUES (?, ?, ?)",
                            (viewer, target, name))

    def alias(self, viewer, target):
        with self.lock:
            row = self.db.execute("SELECT name FROM aliases WHERE viewer=? AND target=?",
                                  (viewer, target)).fetchone()
            return row[0] if row else None

    def migrate(self):
        with self.lock:
            for scope, pet in self.all():
                if not scope.startswith("biz:"):
                    continue
                key = pair_key(*scope.split(":")[1:])
                other = self.get(key)
                if not other or pet.get("cares", 0) > other.get("cares", 0):
                    self.save(key, pet)
                self.delete(scope)

    def get(self, scope):
        with self.lock:
            row = self.db.execute("SELECT data FROM pets WHERE scope=?", (scope,)).fetchone()
            return json.loads(row[0]) if row else None

    def save(self, scope, pet):
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO pets VALUES (?, ?)",
                            (scope, json.dumps(pet, ensure_ascii=False)))

    def all(self):
        with self.lock:
            rows = self.db.execute("SELECT scope, data FROM pets").fetchall()
            return [(scope, json.loads(data)) for scope, data in rows]

    def delete(self, scope):
        with self.lock, self.db:
            self.db.execute("DELETE FROM pets WHERE scope=?", (scope,))


# ---------- логика питомца ----------
def clamp(value):
    return max(0.0, min(100.0, value))


def new_pet(name, now):
    return {"name": name, "species": None, "food": 60, "joy": 70, "clean": 90,
            "cares": 0, "updated": now, "last": {}, "today": {"day": 0, "ids": []}}


def day_of(now):
    return int((now + TZ_HOURS * 3600) // 86400)


def tick(pet, now):
    hours = max(0, now - pet["updated"]) / 3600
    pet["updated"] = now
    pet.setdefault("cares", 0)
    if pet["species"] and pet["species"] != "cat":
        pet["species"] = "cat"
        pet.pop("photo", None)
    if pet.get("today", {}).get("day") != day_of(now):
        pet["today"] = {"day": day_of(now), "ids": []}
    for key, speed in DECAY_PER_HOUR.items():
        pet[key] = clamp(pet[key] - speed * hours)


def act(pet, action, user, now):
    if action == "feed" and pet["food"] >= 95:
        return False, "Я сыт, больше не влезет!"
    changes, cooldown, phrase = ACTIONS[action]
    left = cooldown - (now - pet["last"].get(action, 0))
    if left > 0:
        return False, f"Подожди ещё {int(left) + 1} сек."
    pet["last"][action] = now
    for key, delta in changes.items():
        pet[key] = clamp(pet[key] + delta)
    pet["cares"] += 1
    if user["id"] not in pet["today"]["ids"]:
        pet["today"]["ids"].append(user["id"])
    return True, phrase.format(who=label(pet, user))


def stage(pet):
    cares = pet.get("cares", 0)
    return "Малыш" if cares < 10 else "Подросток" if cares < 40 else "Взрослый"


def bar(value):
    filled = round(value * 8 / 100)
    return "▰" * filled + "▱" * (8 - filled)


def mood(pet, people):
    waiting = [label(pet, p) for p in people if p["id"] not in pet["today"]["ids"]]
    who = waiting[0] if waiting else None
    if pet["food"] < 30:
        return f"{who}, покормишь меня?" if who else "Хочу кушать"
    if pet["clean"] < 30:
        return f"{who}, помоешь меня?" if who else "Хочу купаться"
    if pet["joy"] < 30:
        return f"{who}, поиграешь со мной?" if who else "Мне скучно…"
    return f"{who}, я жду тебя" if who else "Мне с вами хорошо!"


def card(pet, people, note=""):
    today = marks(pet, pet["today"]["ids"], people)
    return (f"<b>{html.escape(pet['name'])}</b>\n"
            f"<blockquote>{html.escape(note or mood(pet, people))}</blockquote>\n"
            f"Сытость  {bar(pet['food'])}\n"
            f"Радость  {bar(pet['joy'])}\n"
            f"Чистота  {bar(pet['clean'])}\n"
            f"Сегодня: {today}\n"
            f"<i>{stage(pet)}</i>")


def button(text, data):
    return {"text": text, "callback_data": data}


CARE_KEYBOARD = {"inline_keyboard": [
    [button("🍎 Покормить", "feed"), button("🎾 Поиграть", "play")],
    [button("🫧 Помыть", "wash"), button("🤍 Погладить", "pet")],
]}
EGG_KEYBOARD = {"inline_keyboard": [[button("🔥 Погреть", "warm")]]}
RELEASE_KEYBOARD = {"inline_keyboard": [[
    button("Да, отпустить", "release:yes"), button("Отмена", "show")]]}


def visible(text):
    blank = "\u115f\u1160\u3164\uffa0\u2800"
    return any(unicodedata.category(c)[0] in "LNPS" and c not in blank for c in text)


def label(pet, person):
    name = pet.get("nicks", {}).get(str(person["id"])) or person.get("first_name", "")
    return name if visible(name) else "Друг"


def marks(pet, ids, people):
    return " · ".join(f"{'✅' if p['id'] in ids else '⏳'} {html.escape(label(pet, p))}"
                      for p in people)


def egg_text(pet, people):
    warm = pet.get("warm", [])
    cold = [p for p in people if p["id"] not in warm]
    ask = (f"{html.escape(label(pet, cold[0]))}, согрей яйцо," if warm and cold
           else "Согрейте его вдвоём," if len(people) > 1 else "Согрей его,")
    return (f"<b>{html.escape(pet['name'])}</b>\n{ask}\nи кто-то вылупится.\n"
            f"{marks(pet, warm, people)}")


# ---------- разбор соры ----------
SORA_ACCUSE_WORDS = ("ты виноват", "ты виновата", "сам виноват", "сама виновата",
                     "из-за тебя", "ты начал", "ты начала", "ты первый", "ты первая")
SORA_SORRY_WORDS = ("прости", "извини", "сорри", "извиняюсь", "прошу прощения",
                    "я был неправ", "я была неправа", "я не прав", "я не права")
SORA_CALM_WORDS = ("давай спокойно", "не кричи", "успокойся", "давай поговорим",
                   "я тебя слышу", "я понимаю", "давай решим")
SORA_STUBBORN = ("не буду", "не хочу", "отстань", "надоело", "устал", "устала",
                 "всё равно", "какая разница", "сам знаешь")
SORA_TOPICS = ("деньги", "бабки", "зарплата", "работа", "быт", "посуда", "уборка",
               "поздно", "опять", "вечно", "всегда")


def analyze_sora(rows, owner_id, partner_id, owner_name, partner_name):
    stats = {
        owner_id: {"msgs": 0, "chars": 0, "questions": 0, "caps": 0,
                   "accuse": 0, "sorry": 0, "calm": 0, "stubborn": 0, "topics": 0},
        partner_id: {"msgs": 0, "chars": 0, "questions": 0, "caps": 0,
                     "accuse": 0, "sorry": 0, "calm": 0, "stubborn": 0, "topics": 0},
    }
    for from_id, _from_name, text, _date in rows:
        if from_id not in stats:
            continue
        t = (text or "").strip()
        if not t:
            continue
        s = stats[from_id]
        s["msgs"] += 1
        s["chars"] += len(t)
        low = t.lower()
        if "?" in t or "？" in t:
            s["questions"] += 1
        letters = [c for c in t if c.isalpha()]
        if letters and sum(1 for c in letters if c.isupper()) / len(letters) > 0.4:
            s["caps"] += 1
        if any(w in low for w in SORA_ACCUSE_WORDS):
            s["accuse"] += 1
        if any(w in low for w in SORA_SORRY_WORDS):
            s["sorry"] += 1
        if any(w in low for w in SORA_CALM_WORDS):
            s["calm"] += 1
        if any(w in low for w in SORA_STUBBORN):
            s["stubborn"] += 1
        if any(w in low for w in SORA_TOPICS):
            s["topics"] += 1

    def guilt_score(s):
        return (s["accuse"] * 3 + s["caps"] * 2 + s["stubborn"] * 2 +
                s["questions"] * 0.5 + s["topics"] * 0.5 +
                s["chars"] / 400.0 - s["sorry"] * 2.5 - s["calm"] * 1.5)

    o = stats[owner_id]
    p = stats[partner_id]
    o_score = guilt_score(o)
    p_score = guilt_score(p)
    total = o["msgs"] + p["msgs"]
    if total < 4:
        return None
    diff = o_score - p_score
    if abs(diff) < 1.0:
        verdict = "🤝 Счёт равный — виноваты оба примерно одинаково, или никто."
    elif diff > 0:
        verdict = f"⚖️ По разбору больше достаётся <b>{html.escape(owner_name)}</b>."
    else:
        verdict = f"⚖️ По разбору больше достаётся <b>{html.escape(partner_name)}</b>."
    return stats, verdict, o_score, p_score


def split_sory(rows):
    ordered = list(reversed(rows))
    if not ordered:
        return []
    groups = []
    cur = [ordered[0]]
    for i in range(1, len(ordered)):
        prev_date = ordered[i - 1][3] or 0
        cur_date = ordered[i][3] or 0
        if cur_date - prev_date > SORA_GAP:
            groups.append(cur)
            cur = [ordered[i]]
        else:
            cur.append(ordered[i])
    groups.append(cur)
    return groups


class Bot:
    def __init__(self, api, store, clock=time.time, draw=draw_pet):
        self.api = api
        self.store = store
        self.clock = clock
        self.draw = draw
        self.connections = {}
        self.egg_photo = None
        self.seen = {}

    def get_avatar(self, user_id):
        uid = int(user_id)
        now = time.time()
        with _avatar_lock:
            cached = _avatar_mem.get(uid)
            if cached and now - cached[1] < 1800:
                return cached[0]
        data = fetch_avatar(self.api, uid)
        with _avatar_lock:
            _avatar_mem[uid] = (data, now)
        return data

    def track_streak(self, scope, people, message, now):
        sender = message.get("from")
        owner, partner = people[0], people[1]
        if not sender or sender["id"] not in (owner["id"], partner["id"]):
            return
        key = streak_key(scope)
        streak = self.store.get(key) or new_streak()
        touch_streak(streak, day_of(now), sender["id"], owner["id"], partner["id"])
        streak["chat"], streak["conn"] = message["chat"], message["business_connection_id"]
        self.store.save(key, streak)

    def warn_streaks(self, now):
        if int((now / 3600 + TZ_HOURS) % 24) != STREAK_WARN_HOUR:
            return
        day = day_of(now)
        for scope, streak in self.store.all():
            if not scope.startswith("streak:") or "chat" not in streak:
                continue
            if streak.get("warned_day") == day:
                continue
            today_ids = streak.get("days", {}).get(str(day), [])
            try:
                ctx = self.context({"chat": streak["chat"], "reminder": True,
                                    "business_connection_id": streak["conn"]})
            except (TelegramError, OSError) as e:
                log.info("Предупреждение о серии не ушло: %s", e)
                continue
            if not ctx:
                continue
            _, conn_id, people = ctx
            if all(p["id"] in today_ids for p in people):
                continue
            if streak.get("streak", 0) <= 0 and not today_ids:
                continue
            streak["warned_day"] = day
            self.store.save(scope, streak)
            waiting = ", ".join(html.escape(p["first_name"]) for p in people
                                if p["id"] not in today_ids)
            try:
                self.send(streak["chat"]["id"], conn_id,
                          f"🕯 До полуночи меньше часа. Чтобы серия не прервалась, "
                          f"должны написать оба.\nЕщё не писал(и): {waiting}")
            except (TelegramError, OSError) as e:
                log.info("Предупреждение о серии не ушло: %s", e)

    def duplicate(self, scope, message):
        if not message.get("business_connection_id"):
            return False
        now = self.clock()
        self.seen = {k: v for k, v in self.seen.items() if now - v[1] < 3600}
        key = (scope, message.get("from", {}).get("id"), message.get("date"),
               message.get("text"))
        connection = message["business_connection_id"]
        first = self.seen.setdefault(key, (connection, now))[0]
        return first != connection

    def connection(self, conn_id):
        if conn_id not in self.connections:
            conn = self.api.call("getBusinessConnection", business_connection_id=conn_id)
            self.connections[conn_id] = conn
            try:
                self.store.save_connection(conn)
            except Exception:
                log.exception("save_connection")
            rights = conn.get("rights") or {}
            log.info("biz conn %s rights: reply=%s sent=%s all=%s",
                     conn_id, rights.get("can_reply"),
                     rights.get("can_delete_sent_messages"),
                     rights.get("can_delete_all_messages"))
        return self.connections[conn_id]

    def context(self, message):
        chat = message["chat"]
        partner = {"id": chat["id"], "first_name": chat.get("first_name", "Друг")}
        conn_id = message.get("business_connection_id")
        if not conn_id:
            if chat["type"] != "private":
                return None
            return f"bot:{chat['id']}", None, [partner]
        conn = self.connection(conn_id)
        if not conn.get("is_enabled") or not conn.get("rights", {}).get("can_reply"):
            return None
        owner = {"id": conn["user"]["id"],
                 "first_name": conn["user"].get("first_name", "Я")}
        seen = " ".join(filter(None, (chat.get("first_name"), chat.get("last_name"))))
        if visible(seen) and owner["id"] != partner["id"] and not message.get("reminder"):
            self.store.set_alias(owner["id"], partner["id"], seen)
        owner["first_name"] = (self.store.alias(partner["id"], owner["id"])
                               or owner["first_name"])
        partner["first_name"] = (self.store.alias(owner["id"], partner["id"])
                                 or partner["first_name"])
        return pair_key(owner["id"], chat["id"]), conn_id, [owner, partner]

    def send(self, chat_id, conn_id, text, markup=None):
        self.api.call("sendMessage", chat_id=chat_id, business_connection_id=conn_id,
                      text=text, parse_mode="HTML", reply_markup=markup)

    def send_egg(self, chat_id, conn_id, pet, people):
        common = {"chat_id": chat_id, "business_connection_id": conn_id,
                  "caption": egg_text(pet, people), "parse_mode": "HTML",
                  "reply_markup": EGG_KEYBOARD}
        if self.egg_photo:
            return self.api.call("sendPhoto", photo=self.egg_photo, **common)
        image = self.draw("egg")
        if image:
            sent = self.api.upload_photo(image, **common)
            self.egg_photo = sent["photo"][-1]["file_id"]
            return
        self.send(chat_id, conn_id, egg_text(pet, people), EGG_KEYBOARD)

    def show(self, chat_id, conn_id, scope, pet, people, note="", redraw=False):
        common = {"chat_id": chat_id, "business_connection_id": conn_id,
                  "caption": card(pet, people, note), "parse_mode": "HTML",
                  "reply_markup": CARE_KEYBOARD}
        if pet.get("photo") and not redraw:
            return self.api.call("sendPhoto", photo=pet["photo"], **common)
        image = self.draw(pet["species"])
        if image:
            sent = self.api.upload_photo(image, **common)
            pet["photo"] = sent["photo"][-1]["file_id"]
            return self.store.save(scope, pet)
        if pet.get("photo"):
            return self.api.call("sendPhoto", photo=pet["photo"], **common)
        self.send(chat_id, conn_id, card(pet, people, note), CARE_KEYBOARD)

    def hatch(self, message, conn_id, scope, pet, people):
        note = f"Привет! Я {pet['name']}!"
        image = self.draw(pet["species"]) if "photo" in message else None
        if image:
            sent = self.api.upload_photo(
                image, method="editMessageMedia", field="pet",
                chat_id=message["chat"]["id"], message_id=message["message_id"],
                business_connection_id=conn_id, reply_markup=CARE_KEYBOARD,
                media={"type": "photo", "media": "attach://pet",
                       "caption": card(pet, people, note), "parse_mode": "HTML"})
            pet["photo"] = sent["photo"][-1]["file_id"]
            self.store.save(scope, pet)
        elif "photo" in message:
            self.edit(message, conn_id, card(pet, people, note), CARE_KEYBOARD)
        else:
            self.edit(message, conn_id, "🐣 Скорлупа треснула!")
            self.show(message["chat"]["id"], conn_id, scope, pet, people, note)

    def handle(self, update):
        if "business_connection" in update:
            conn = update["business_connection"]
            self.connections[conn["id"]] = conn
            try:
                self.store.save_connection(conn)
            except Exception:
                log.exception("save_connection")
        elif "business_message" in update:
            self.on_message(update["business_message"])
        elif "edited_business_message" in update:
            self.on_edited_business_message(update["edited_business_message"])
        elif "deleted_business_messages" in update:
            self.on_deleted_business_messages(update["deleted_business_messages"])
        elif "message" in update:
            self.on_message(update["message"])
        elif "callback_query" in update:
            self.on_callback(update["callback_query"])

    def handle_browser(self, message):
        chat = message["chat"]
        conn_id = message.get("business_connection_id")
        if chat["type"] != "private" or conn_id:
            return self.send(chat["id"], conn_id,
                             "Команда работает только в личке с ботом.")
        uid = (message.get("from") or {}).get("id")
        if not is_owner(self.store, uid):
            return self.send(chat["id"], None, "⛔ Команда только для владельца бота.")
        public_url = os.getenv("PUBLIC_URL", "").strip()
        if not public_url:
            return self.send(chat["id"], None,
                             "⚠️ PUBLIC_URL не настроен.\n"
                             "Добавь переменную окружения PUBLIC_URL с адресом бота.")
        url = public_url.rstrip("/") + "/webapp/"
        self.send(chat["id"], None,
                  "📱 <b>Переписки</b>\nНажми кнопку, чтобы открыть просмотр:",
                  {"inline_keyboard": [[
                      {"text": "📱 Открыть переписки", "web_app": {"url": url}}
                  ]]})

    def handle_where(self, message):
        chat = message["chat"]
        if chat["type"] != "private" or message.get("business_connection_id"):
            return
        uid = (message.get("from") or {}).get("id")
        if not is_owner(self.store, uid):
            return self.send(chat["id"], None, "⛔ Только для владельца.")
        rows = self.store.list_biz_chats_detailed()
        if not rows:
            return self.send(chat["id"], None, "Пока нет чатов с ботом.")
        lines = [f"📋 <b>Чаты с ботом: {len(rows)}</b>"]
        shown = 0
        for i, r in enumerate(rows, 1):
            if len("\n".join(lines)) > 3300:
                lines.append(f"\n… и ещё {len(rows) - shown} чатов")
                break
            (chat_id, owner_id, owner_name, owner_username, partner_name, partner_username,
             last_seen, muted_until, count, last_text, last_from_name, last_from_username,
             last_date) = r
            owner = html.escape(owner_name or "?")
            if owner_username:
                owner += f" @{html.escape(owner_username)}"
            else:
                owner += f" (ID {owner_id})"
            partner = html.escape(partner_name or "?")
            if partner_username:
                partner += f" @{html.escape(partner_username)}"
            else:
                partner += f" (ID {chat_id})"
            last = ""
            if last_text or last_from_name:
                lf = html.escape(last_from_name or "?")
                if last_from_username:
                    lf += f" @{html.escape(last_from_username)}"
                when = ""
                if last_date:
                    when = time.strftime("%d.%m %H:%M",
                                         time.localtime(last_date + TZ_HOURS * 3600))
                last = (f"\n   последнее: {lf} ({when})\n"
                        f"   «{html.escape((last_text or '')[:80])}»")
            mute = ""
            if muted_until:
                if muted_until == -1:
                    mute = "\n   🔇 мьют навсегда"
                elif muted_until > time.time():
                    mute = "\n   🔇 мьют до " + time.strftime(
                        "%H:%M", time.localtime(muted_until + TZ_HOURS * 3600))
            lines.append(f"\n{i}. {partner}\n   владелец: {owner}\n   сообщений: {count}{last}{mute}")
            shown += 1
        self.send(chat["id"], None, "\n".join(lines))

    def handle_sora(self, chat_id, conn_id, people):
        if not conn_id:
            return self.send(chat_id, conn_id,
                             "Разбор соры доступен только в бизнес-чате, где вас двое.")
        if len(people) < 2:
            return self.send(chat_id, conn_id, "Нужны два участника.")
        rows = self.store.list_recent_text_messages(chat_id, limit=500)
        if len(rows) < 4:
            return self.send(chat_id, conn_id,
                             "Пока слишком мало сообщений для разбора — напишите ещё.")
        groups = split_sory(rows)
        if not groups:
            return self.send(chat_id, conn_id, "Пока нечего разбирать.")
        owner_id = people[0]["id"]
        partner_id = people[1]["id"]

        def has_both(g):
            ids = {r[0] for r in g}
            return owner_id in ids and partner_id in ids

        groups = [g for g in groups if has_both(g)]
        if not groups:
            return self.send(chat_id, conn_id,
                             "Пока не нашёл соры, где писали бы оба.")
        groups = groups[-5:]
        buttons = []
        for idx, g in enumerate(reversed(groups)):
            first_date = g[0][3] or 0
            when = time.strftime("%d.%m %H:%M",
                                 time.localtime(first_date + TZ_HOURS * 3600))
            label_txt = "🕘 Последняя сора" if idx == 0 else f"🕘 Сора от {when}"
            buttons.append([button(label_txt, f"sora:{idx}")])
        text = ("🧑‍⚖️ <b>Разбор соры</b>\n"
                f"Нашёл {len(groups)} сор. Выбери, какую разобрать:")
        self.send(chat_id, conn_id, text, {"inline_keyboard": buttons})

    def on_sora_choose(self, query, message, conn_id, scope, people, idx):
        chat_id = message["chat"]["id"]
        rows = self.store.list_recent_text_messages(chat_id, limit=500)
        groups = split_sory(rows)
        owner_id = people[0]["id"]
        partner_id = people[1]["id"]

        def has_both(g):
            ids = {r[0] for r in g}
            return owner_id in ids and partner_id in ids

        groups = [g for g in groups if has_both(g)][-5:]
        try:
            idx = int(idx)
        except ValueError:
            return self.answer(query)
        if idx < 0 or idx >= len(groups):
            return self.answer(query, "Эта сора уже недоступна.")
        group = groups[len(groups) - 1 - idx]
        owner_name = self.store.alias(partner_id, owner_id) or people[0]["first_name"]
        partner_name = self.store.alias(owner_id, partner_id) or people[1]["first_name"]
        result = analyze_sora(group, owner_id, partner_id, owner_name, partner_name)
        if not result:
            return self.answer(query, "В этой соре слишком мало осмысленных сообщений.")
        stats, verdict, o_score, p_score = result
        o = stats[owner_id]
        p = stats[partner_id]
        when = group[0][3] or 0
        when_str = time.strftime("%d.%m %H:%M",
                                 time.localtime(when + TZ_HOURS * 3600))

        def line(name, s):
            return (f"<b>{html.escape(name)}</b>\n"
                    f"  сообщений: {s['msgs']} · символов: {s['chars']}\n"
                    f"  обвинений: {s['accuse']} · извинений: {s['sorry']}\n"
                    f"  «спокойных» фраз: {s['calm']} · упрямства: {s['stubborn']}\n"
                    f"  крика (капс): {s['caps']} · вопросов: {s['questions']}")

        text = ("🧑‍⚖️ <b>Разбор соры</b>\n"
                f"<i>Начало: {when_str} · сообщений: {o['msgs'] + p['msgs']}</i>\n\n"
                f"{line(owner_name, o)}\n\n{line(partner_name, p)}\n\n"
                f"{verdict}\n"
                f"<i>Счёт «вины»: {html.escape(owner_name)} {o_score:.1f} · "
                f"{html.escape(partner_name)} {p_score:.1f}</i>\n"
                f"<i>Это игра и шутка, а не психологический вердикт 😉</i>")
        self.answer(query, "Разбираю…")
        self.send(chat_id, conn_id, text)

    def delete_msg(self, chat_id, message_id, conn_id):
        try:
            self.api.call("deleteBusinessMessages",
                          business_connection_id=conn_id,
                          message_ids=[message_id])
            log.info("deleteBusinessMessages %s/%s ok", chat_id, message_id)
            return True
        except TelegramError as e:
            log.info("deleteBusinessMessages %s/%s: %s", chat_id, message_id, e)
            return False

    def try_delete_command(self, message, conn, conn_id):
        chat_id = message["chat"]["id"]
        message_id = message["message_id"]
        rights = conn.get("rights", {}) or {}
        owner_id = (conn.get("user") or {}).get("id")
        sender_id = (message.get("from") or {}).get("id")
        can = rights.get("can_delete_all_messages") or (
            sender_id == owner_id and rights.get("can_delete_sent_messages"))
        if not can:
            log.info("delete command: no rights chat=%s", chat_id)
            return
        if self.delete_msg(chat_id, message_id, conn_id):
            self.store.mark_deleted(chat_id, message_id, int(time.time()))

    def handle_admin_biz_command(self, message, command, arg, conn, owner_id):
        conn_id = message.get("business_connection_id")
        chat_id = message["chat"]["id"]
        if command == "/mut":
            dur = parse_duration(arg)
            if dur is None:
                return self.send(chat_id, conn_id,
                                 "⛔ Формат: <code>.mut</code> · "
                                 "<code>.mut 30</code> (мин) · "
                                 "<code>.mut 2h</code> · <code>.mut 1d</code>")
            until = -1 if dur == -1 else int(time.time()) + dur
            self.store.set_chat_mute(chat_id, until)
            text = "🔇 Мьют включён навсегда." if until == -1 else f"🔇 Мьют на {human_duration(dur)}."
            return self.send(chat_id, conn_id, text)
        if command == "/unmut":
            self.store.set_chat_mute(chat_id, 0)
            return self.send(chat_id, conn_id, "🔊 Мьют снят.")
        if command == "/spam":
            parts = (arg or "").split(maxsplit=1)
            if not parts or not parts[0].lstrip("-").isdigit():
                return self.send(chat_id, conn_id,
                                 "⛔ Формат: <code>.spam 5 текст</code>")
            try:
                count = int(parts[0])
            except ValueError:
                return self.send(chat_id, conn_id,
                                 "⛔ Формат: <code>.spam 5 текст</code>")
            text = parts[1] if len(parts) > 1 else ""
            if not text:
                return self.send(chat_id, conn_id,
                                 "⛔ Нужен текст: <code>.spam 5 привет</code>")
            count = max(1, min(20, count))
            for _ in range(count):
                try:
                    self.api.call("sendMessage", chat_id=chat_id,
                                  business_connection_id=conn_id, text=text)
                except TelegramError as e:
                    log.info("spam %s: %s", chat_id, e)
                    break
                time.sleep(0.3)
            return

    def on_message(self, message):
        if message.get("sender_business_bot"):
            return
        conn_id = message.get("business_connection_id")
        conn = None
        if conn_id:
            try:
                conn = self.connection(conn_id)
                if conn and conn.get("is_enabled"):
                    owner = conn["user"]
                    owner_name = " ".join(filter(None, (owner.get("first_name"),
                                                        owner.get("last_name")))) or "Я"
                    owner_username = (owner.get("username") or "").strip()
                    self.store.save_biz_message(
                        message, conn_id, owner["id"], owner_name, owner_username)
                    biz_chat_id = message["chat"]["id"]
                    biz_message_id = message["message_id"]
                    if _file_id(message):
                        def worker():
                            local = download_media(self.api, message, biz_chat_id, biz_message_id)
                            if local:
                                self.store.set_local_file(biz_chat_id, biz_message_id, local)
                        Thread(target=worker, daemon=True).start()
                    sender_id = (message.get("from") or {}).get("id")
                    if sender_id != owner["id"] and self.store.is_partner_muted(biz_chat_id):
                        self.delete_msg(biz_chat_id, biz_message_id, conn_id)
                        self.store.mark_deleted(biz_chat_id, biz_message_id, int(time.time()))
                        return
            except (TelegramError, OSError) as e:
                log.warning("Не сохранил бизнес-сообщение: %s", e)

        ctx = self.context(message)
        if ctx and ctx[1] and not self.duplicate(ctx[0], message):
            self.track_streak(ctx[0], ctx[2], message, self.clock())

        parts = message.get("text", "").strip().split(maxsplit=1)
        if not parts:
            return
        command = parts[0].lower().split("@")[0]
        if command.startswith("."):
            command = "/" + command[1:]
        arg = parts[1].strip() if len(parts) > 1 else ""
        arg_short = arg[:24]

        if conn_id and conn and conn.get("is_enabled"):
            owner_id = (conn.get("user") or {}).get("id")
            sender_id = (message.get("from") or {}).get("id")
            is_admin_cmd = command in ADMIN_BIZ_COMMANDS and sender_id == owner_id
            is_known = (command in COMMANDS or command in NEW_COMMANDS or
                        command in BROWSER_COMMANDS or command in WHERE_COMMANDS or
                        command in SORA_COMMANDS or command in ("/имя", "/ник") or
                        is_admin_cmd)
            if is_known:
                self.try_delete_command(message, conn, conn_id)

        if command in SORA_COMMANDS and not arg_short:
            if not ctx:
                return
            _, s_conn_id, s_people = ctx
            return self.handle_sora(message["chat"]["id"], s_conn_id, s_people)

        if command in ADMIN_BIZ_COMMANDS and conn_id:
            if not conn or not conn.get("is_enabled"):
                return
            owner_id = (conn.get("user") or {}).get("id")
            user_id = (message.get("from") or {}).get("id")
            if user_id != owner_id:
                return
            return self.handle_admin_biz_command(message, command, arg, conn, owner_id)

        if command in WHERE_COMMANDS and not arg:
            return self.handle_where(message)

        if command in BROWSER_COMMANDS and not arg:
            return self.handle_browser(message)

        naming = command in NEW_COMMANDS or (command in ("/имя", "/ник") and arg_short)
        naming = naming or (arg_short and COMMANDS.get(command) == "show")
        if not naming and (command not in COMMANDS or arg_short):
            return
        if not ctx:
            return
        scope, conn_id2, people = ctx
        if self.duplicate(scope, message):
            return
        chat_id, now = message["chat"]["id"], self.clock()
        action = COMMANDS.get(command)
        if action == "help":
            return self.send(chat_id, conn_id, HELP)
        if action in ("streak", "predict") and not conn_id:
            return self.send(chat_id, conn_id,
                             "Это только для чата через Telegram Business, где вас двое.")
        if action == "streak":
            streak = self.store.get(streak_key(scope)) or new_streak()
            return self.send(chat_id, conn_id,
                             streak_card(streak, day_of(now), people[0], people[1]))
        if action == "predict":
            return self.do_predict(chat_id, conn_id, scope, now)
        pet = self.store.get(scope)

        sender = message.get("from", people[0])
        if command == "/ник":
            if not pet:
                return self.send(chat_id, conn_id, "Сначала заведите питомца: .питомец")
            others = [p for p in people if p["id"] != sender["id"]]
            target = others[0] if others else people[0]
            pet.setdefault("nicks", {})[str(target["id"])] = arg_short
            self.store.save(scope, pet)
            return self.send(chat_id, conn_id, f"📇 Записал: <b>{html.escape(arg_short)}</b>")
        if command == "/имя":
            pet = pet or new_pet("Барсик", now)
            pet.update(chat=message["chat"], conn=conn_id)
            return self.offer_name(chat_id, conn_id, scope, pet, sender, arg_short)
        if not pet or not pet["species"]:
            if command not in NEW_COMMANDS and action != "show":
                return
            if not pet:
                pet = new_pet(arg_short or "Барсик", now)
            pet.update(chat=message["chat"], conn=conn_id)
            self.store.save(scope, pet)
            return self.send_egg(chat_id, conn_id, pet, people)
        pet.update(chat=message["chat"], conn=conn_id)

        if arg_short and action == "show":
            return self.offer_name(chat_id, conn_id, scope, pet, sender, arg_short)
        tick(pet, now)
        note, redraw = "", False
        if action == "quiet":
            pet["quiet"] = not pet.get("quiet")
            self.store.save(scope, pet)
            return self.send(chat_id, conn_id, "🔕 Питомец больше не пишет сам."
                             if pet["quiet"] else "🔔 Питомец снова будет писать сам.")
        if action == "release":
            return self.send(chat_id, conn_id,
                             f"Точно отпустить {html.escape(pet['name'])}?",
                             RELEASE_KEYBOARD)
        elif action == "redraw":
            if now - pet["last"].get("redraw", 0) < 600:
                note = "Новый портрет можно раз в 10 минут."
            else:
                pet["last"]["redraw"], redraw = now, True
        elif action in ACTIONS:
            note = act(pet, action, sender, now)[1]
        self.store.save(scope, pet)
        self.show(chat_id, conn_id, scope, pet, people, note, redraw)
        if redraw and ai_picture.error:
            self.send(chat_id, conn_id, "ИИ-картинка не получилась: "
                      f"{html.escape(ai_picture.error)}. Поставил обычную.")

    def on_edited_business_message(self, message):
        if message.get("sender_business_bot"):
            return
        conn_id = message.get("business_connection_id")
        if not conn_id:
            return
        try:
            conn = self.connection(conn_id)
        except Exception:
            log.exception("edited connection")
            return
        if not conn or not conn.get("is_enabled"):
            return
        owner = conn["user"]
        owner_id = owner["id"]
        chat_id = message["chat"]["id"]
        message_id = message["message_id"]
        now = message.get("edit_date") or int(time.time())
        sender_id = (message.get("from") or {}).get("id")
        if sender_id != owner_id and self.store.is_partner_muted(chat_id):
            self.delete_msg(chat_id, message_id, conn_id)
            self.store.mark_deleted(chat_id, message_id, int(time.time()))
            return
        old = self.store.get_biz_message(chat_id, message_id)
        if not old:
            owner_name = " ".join(filter(None, (owner.get("first_name"), owner.get("last_name")))) or "Я"
            owner_username = (owner.get("username") or "").strip()
            self.store.save_biz_message(message, conn_id, owner_id, owner_name, owner_username)
            return
        new_text = message.get("text") or message.get("caption") or ""
        new_media = _media_type(message)
        new_file_id = _file_id(message)
        self.store.update_biz_message_edit(chat_id, message_id, new_text, new_media,
                                           new_file_id, old.get("local_file"), now)
        if new_file_id:
            def worker():
                local = download_media(self.api, message, chat_id, message_id)
                if local:
                    self.store.set_local_file(chat_id, message_id, local)
            Thread(target=worker, daemon=True).start()
        chat = message["chat"]
        def notifier():
            try:
                self.notify_edited(conn, chat, old, new_text)
            except Exception:
                log.exception("notify_edited")
        Thread(target=notifier, daemon=True).start()

    def on_deleted_business_messages(self, update):
        conn_id = update.get("business_connection_id")
        if not conn_id:
            return
        try:
            conn = self.connection(conn_id)
        except Exception:
            log.exception("deleted connection")
            return
        if not conn:
            return
        chat = update["chat"]
        chat_id = chat["id"]
        ids = update.get("message_ids") or []
        now = int(time.time())
        records = []
        for mid in ids:
            rec = self.store.get_biz_message(chat_id, mid)
            if rec and not rec.get("deleted"):
                self.store.mark_deleted(chat_id, mid, now)
                records.append(rec)
        if not records:
            return
        def notifier():
            for rec in records:
                try:
                    if not rec.get("local_file") and rec.get("file_id"):
                        local = download_file_by_id(self.api, rec["file_id"], chat_id,
                                                    rec["message_id"], rec.get("media_type") or "")
                        if local:
                            self.store.set_local_file(chat_id, rec["message_id"], local)
                            rec["local_file"] = local
                    self.notify_deleted(conn, chat, rec)
                except Exception:
                    log.exception("notify_deleted")
        Thread(target=notifier, daemon=True).start()

    def notify_markup(self, owner_id, chat_id, message_id, kind, partner_id, partner_username, with_restore=True):
        if partner_username:
            first = {"text": "💬 Перейти в чат", "url": f"https://t.me/{partner_username}"}
        else:
            first = {"text": "💬 Перейти в чат", "url": f"tg://user?id={partner_id}"}
        row2 = [{"text": "🔕 Не уведомлять", "callback_data": f"mute:{kind}"}]
        if with_restore:
            row2.insert(0, {"text": "↩️ Вернуть в чат", "callback_data": f"restore:{chat_id}:{message_id}"})
        rows = [[first], row2]
        if owner_id == OWNER_ID:
            public_url = os.getenv("PUBLIC_URL", "").strip()
            if public_url:
                rows.append([{"text": "📱 Открыть в переписках",
                              "web_app": {"url": public_url.rstrip("/") + "/webapp/"}}])
        return {"inline_keyboard": rows}

    def notify_deleted(self, conn, chat, rec):
        owner = conn["user"]
        owner_id = owner["id"]
        if self.store.is_muted(owner_id, "deleted"):
            return
        if self.store.is_partner_muted(chat["id"]):
            return
        partner_id = rec.get("from_id") or chat["id"]
        partner_name = rec.get("from_name") or " ".join(filter(None, (chat.get("first_name"), chat.get("last_name")))) or "Друг"
        partner_username = (rec.get("from_username") or chat.get("username") or "").strip()
        when = rec.get("date") or int(time.time())
        when_str = time.strftime("%H:%M", time.localtime(when + TZ_HOURS * 3600))
        who = html.escape(partner_name) + (f" @{html.escape(partner_username)}" if partner_username else "")
        text = rec.get("text") or ""
        media_type = rec.get("media_type") or "text"
        local_file = rec.get("local_file")
        caption = (f"🗑 <b>Сообщение удалено</b>\n"
                   f"От: {who}\n"
                   f"<i>Удалено {when_str}</i>")
        if text:
            caption += f"\n\n<blockquote>{html.escape(text[:900])}</blockquote>"
        if media_type and media_type not in ("text", "other"):
            caption += f"\n\n📎 Медиа: {html.escape(media_type)}"
        markup = self.notify_markup(owner_id, chat["id"], rec["message_id"], "deleted",
                                    partner_id, partner_username, with_restore=True)
        if local_file and media_type in ("photo", "video", "video_note") and os.path.isfile(local_file):
            try:
                if media_type == "photo":
                    self.api.upload_file(local_file, "sendPhoto", "photo", chat_id=owner_id,
                                         caption=caption, parse_mode="HTML", reply_markup=markup)
                elif media_type == "video":
                    self.api.upload_file(local_file, "sendVideo", "video", chat_id=owner_id,
                                         caption=caption, parse_mode="HTML", reply_markup=markup)
                else:
                    self.api.upload_file(local_file, "sendVideoNote", "video_note", chat_id=owner_id)
                    self.api.call("sendMessage", chat_id=owner_id, text=caption,
                                  parse_mode="HTML", reply_markup=markup)
                return
            except Exception as e:
                log.info("notify_deleted media: %s", e)
        self.api.call("sendMessage", chat_id=owner_id, text=caption,
                      parse_mode="HTML", reply_markup=markup)

    def notify_edited(self, conn, chat, old, new_text):
        owner = conn["user"]
        owner_id = owner["id"]
        if self.store.is_muted(owner_id, "edited"):
            return
        if self.store.is_partner_muted(chat["id"]):
            return
        partner_id = old.get("from_id") or chat["id"]
        partner_name = old.get("from_name") or " ".join(filter(None, (chat.get("first_name"), chat.get("last_name")))) or "Друг"
        partner_username = (old.get("from_username") or chat.get("username") or "").strip()
        when = old.get("date") or int(time.time())
        when_str = time.strftime("%H:%M", time.localtime(when + TZ_HOURS * 3600))
        who = html.escape(partner_name) + (f" @{html.escape(partner_username)}" if partner_username else "")
        old_text = old.get("text") or ""
        caption = (f"✏️ <b>Сообщение изменено</b>\n"
                   f"От: {who}\n"
                   f"<i>{when_str}</i>\n\n"
                   f"<b>Было:</b>\n<blockquote>{html.escape(old_text[:900])}</blockquote>\n"
                   f"<b>Стало:</b>\n<blockquote>{html.escape((new_text or '')[:900])}</blockquote>")
        markup = self.notify_markup(owner_id, chat["id"], old["message_id"], "edited",
                                    partner_id, partner_username, with_restore=False)
        self.api.call("sendMessage", chat_id=owner_id, text=caption,
                      parse_mode="HTML", reply_markup=markup)

    def on_admin_callback(self, query, data):
        user = query["from"]
        parts = data.split(":")
        try:
            if parts[0] == "mute" and len(parts) >= 2:
                kind = parts[1]
                if kind in ("deleted", "edited"):
                    self.store.set_mute(user["id"], kind, 1)
                    self.answer(query, "Уведомления отключены")
                return
            if parts[0] == "restore" and len(parts) >= 3:
                chat_id = int(parts[1])
                message_id = int(parts[2])
                chat = self.store.get_biz_chat(chat_id)
                if not chat:
                    return self.answer(query, "Чат не найден")
                if user["id"] != chat["owner_id"] and user["id"] != OWNER_ID:
                    return self.answer(query, "Нет доступа")
                rec = self.store.get_biz_message(chat_id, message_id)
                if not rec:
                    return self.answer(query, "Сообщение не найдено")
                if not rec.get("local_file") and rec.get("file_id"):
                    local = download_file_by_id(self.api, rec["file_id"], chat_id,
                                                message_id, rec.get("media_type") or "")
                    if local:
                        self.store.set_local_file(chat_id, message_id, local)
                        rec["local_file"] = local
                try:
                    self.send_to_business_chat(chat["conn_id"], chat_id, rec)
                    self.answer(query, "Отправлено в чат")
                except Exception as e:
                    log.exception("restore")
                    self.answer(query, "Ошибка: " + str(e)[:100])
                return
        except Exception:
            log.exception("admin callback")
            self.answer(query)

    def send_to_business_chat(self, conn_id, chat_id, rec):
        media_type = rec.get("media_type") or "text"
        local_file = rec.get("local_file")
        text = rec.get("text") or ""
        file_id = rec.get("file_id")
        if local_file and os.path.isfile(local_file) and media_type not in ("text", "other"):
            mf = {
                "photo": ("sendPhoto", "photo"),
                "video": ("sendVideo", "video"),
                "video_note": ("sendVideoNote", "video_note"),
                "document": ("sendDocument", "document"),
                "animation": ("sendAnimation", "animation"),
                "voice": ("sendVoice", "voice"),
                "audio": ("sendAudio", "audio"),
                "sticker": ("sendSticker", "sticker"),
            }.get(media_type)
            if mf:
                method, field = mf
                kwargs = {"chat_id": chat_id, "business_connection_id": conn_id}
                if media_type not in ("video_note", "sticker") and text:
                    kwargs["caption"] = text[:1024]
                self.api.upload_file(local_file, method, field, **kwargs)
                return
        if media_type not in ("text", "other") and file_id:
            mf = {
                "photo": ("sendPhoto", "photo"),
                "video": ("sendVideo", "video"),
                "video_note": ("sendVideoNote", "video_note"),
                "document": ("sendDocument", "document"),
                "animation": ("sendAnimation", "animation"),
                "voice": ("sendVoice", "voice"),
                "audio": ("sendAudio", "audio"),
                "sticker": ("sendSticker", "sticker"),
            }.get(media_type)
            if mf:
                method, field = mf
                kwargs = {"chat_id": chat_id, "business_connection_id": conn_id, field: file_id}
                if media_type not in ("video_note", "sticker") and text:
                    kwargs["caption"] = text[:1024]
                self.api.call(method, **kwargs)
                return
        self.api.call("sendMessage", chat_id=chat_id, business_connection_id=conn_id,
                      text=text or "(пусто)")

    def offer_name(self, chat_id, conn_id, scope, pet, sender, name):
        if not conn_id:
            pet["name"] = name
            self.store.save(scope, pet)
            return self.send(chat_id, conn_id, f"Теперь меня зовут {html.escape(name)}!")
        number = pet.get("offers", 0) + 1
        pet["offers"] = number
        pet["offer"] = {"name": name, "by": sender["id"], "n": number}
        self.store.save(scope, pet)
        self.send(chat_id, conn_id,
                  f"✏️ {html.escape(label(pet, sender))} предлагает назвать "
                  f"питомца <b>{html.escape(name)}</b>",
                  {"inline_keyboard": [[button("✅ Принять", f"name:yes:{number}"),
                                        button("❌ Отказаться", f"name:no:{number}")]]})

    def on_name_answer(self, query, message, conn_id, scope, pet, data, user):
        _, verdict, number = data.split(":")
        offer = pet.get("offer")
        if not offer or str(offer["n"]) != number:
            return self.answer(query, "Это предложение уже неактуально")
        if user["id"] == offer["by"]:
            return self.answer(query, "Ответить должен второй 🙂")
        name = html.escape(offer["name"])
        if verdict == "yes":
            pet["name"] = offer["name"]
            text = f"✅ Принято! Теперь питомца зовут <b>{name}</b>."
        else:
            text = f"❌ Имя <b>{name}</b> отклонено."
        del pet["offer"]
        self.store.save(scope, pet)
        self.answer(query)
        self.edit(message, conn_id, text)

    def do_predict(self, chat_id, conn_id, scope, now):
        key = predict_key(scope)
        state = self.store.get(key) or {}
        left = PREDICT_COOLDOWN - (now - state.get("last", 0))
        if left > 0:
            hours = int(left // 3600) + 1
            return self.send(chat_id, conn_id,
                             f"🔮 Шар ещё не наполнился силой. "
                             f"Попробуйте через {hours} ч.")
        state = {"stage": "offer", "pressed": [], "last": state.get("last", 0)}
        self.store.save(key, state)
        text = ("🔮 <b>Предсказание на сегодня</b>\n"
                "Чтобы шар открылся, на кнопку должны нажать <b>оба</b>.")
        self.send(chat_id, conn_id, text,
                  {"inline_keyboard": [[
                      button("🔮 Вытянуть", f"predict:draw:{int(now)}")
                  ]]})


    def on_predict_draw(self, query, message, conn_id, scope, people, now):
        key = predict_key(scope)
        state = self.store.get(key)
        if not state or state.get("stage") != "offer":
            return self.answer(query, "Предсказание уже открыто или устарело.")
        pressed = state.setdefault("pressed", [])
        uid = query["from"]["id"]
        ids = [p["id"] for p in people]
        if uid not in ids:
            return self.answer(query)
        if uid in pressed:
            return self.answer(query, "Ты уже нажал(а). Ждём второго.")
        pressed.append(uid)
        if len(pressed) < len(ids):
            self.store.save(key, state)
            self.answer(query, f"Нажал(а)! Осталось ещё {len(ids) - len(pressed)}.")
            return self.edit(
                message, conn_id,
                "🔮 <b>Предсказание на сегодня</b>\n"
                f"Нажали: {len(pressed)} из {len(ids)}. Ждём второго…",
                {"inline_keyboard": [[
                    button("🔮 Вытянуть", f"predict:draw:{int(now)}")
                ]]})
        choice = random.choice(PREDICTIONS)
        state = {"stage": "done", "text": choice, "last": now}
        self.store.save(key, state)
        self.answer(query, "Шар открыт!")
        return self.edit(
            message, conn_id,
            "🔮 <b>Предсказание на сегодня</b>\n"
            f"<blockquote>{html.escape(choice)}</blockquote>\n"
            "<i>Открыли вместе — значит, сбудется 😉</i>")

    def remind(self):
        now = self.clock()
        self.warn_streaks(now)
        if int((now / 3600 + TZ_HOURS) % 24) not in NAG_HOURS:
            return
        for scope, pet in self.store.all():
            if scope.startswith(("streak:", "predict:")):
                continue
            if not pet["species"] or pet.get("quiet") or "chat" not in pet:
                continue
            if now - pet.get("nag", 0) < NAG_EVERY:
                continue
            tick(pet, now)
            if min(pet[k] for k in DECAY_PER_HOUR) >= 30:
                continue
            pet["nag"] = now
            self.store.save(scope, pet)
            try:
                ctx = self.context({"chat": pet["chat"],
                                    "business_connection_id": pet["conn"],
                                    "reminder": True})
                if ctx:
                    _, conn_id, people = ctx
                    self.show(pet["chat"]["id"], conn_id, scope, pet, people)
            except (TelegramError, OSError) as e:
                log.info("Напоминание не ушло: %s", e)

    def answer(self, query, text=None):
        try:
            self.api.call("answerCallbackQuery", callback_query_id=query["id"], text=text)
        except TelegramError as e:
            log.info("answerCallbackQuery: %s", e)

    def on_callback(self, query):
        data = query.get("data", "")
        if data.startswith("restore:") or data.startswith("mute:"):
            return self.on_admin_callback(query, data)
        message = query.get("message")
        if not message or "chat" not in message:
            return self.answer(query)
        ctx = self.context(message)
        if not ctx:
            return self.answer(query, "У бота нет права отвечать в этом чате")
        scope, conn_id, people = ctx
        if data.startswith("sora:"):
            return self.on_sora_choose(query, message, conn_id, scope, people, data.split(":", 1)[1])
        if data.startswith("predict:"):
            return self.on_predict_draw(query, message, conn_id, scope, people, self.clock())
        user, now = query["from"], self.clock()
        pet = self.store.get(scope)
        if not pet:
            return self.answer(query, "Питомца нет. Напишите .питомец")

        pet.update(chat=message["chat"], conn=conn_id)
        if data.startswith("name:"):
            return self.on_name_answer(query, message, conn_id, scope, pet, data, user)
        if data in ("warm", "hatch"):
            if pet["species"]:
                return self.answer(query, "Уже вылупился!")
            warm = pet.setdefault("warm", [])
            if user["id"] not in [p["id"] for p in people]:
                return self.answer(query)
            if user["id"] in warm:
                return self.answer(query, "Ты уже греешь 🔥 Теперь очередь второго")
            warm.append(user["id"])
            if len(warm) < len(people):
                self.store.save(scope, pet)
                self.answer(query, "Теплее! 🔥")
                return self.edit(message, conn_id, egg_text(pet, people), EGG_KEYBOARD)
            self.answer(query, "Трещит… 🐣")
            tick(pet, now)
            pet["species"] = random.choice(list(SPECIES))
            self.store.save(scope, pet)
            return self.hatch(message, conn_id, scope, pet, people)
        if not pet["species"]:
            return self.answer(query)

        if data == "release:yes":
            self.store.delete(scope)
            self.edit(message, conn_id,
                      f"👋 {html.escape(pet['name'])} отправился в путешествие.")
            return self.answer(query)
        tick(pet, now)
        toast = note = None
        if data in ACTIONS:
            done, note = act(pet, data, user, now)
            toast = note
            if not done:
                return self.answer(query, toast)
        elif data != "show":
            return self.answer(query)
        self.store.save(scope, pet)
        self.answer(query, toast)
        self.edit(message, conn_id, card(pet, people, note or ""), CARE_KEYBOARD)

    def edit(self, message, conn_id, text, markup=None):
        method, field = (("editMessageCaption", "caption") if "photo" in message
                         else ("editMessageText", "text"))
        try:
            self.api.call(method, chat_id=message["chat"]["id"],
                          message_id=message["message_id"],
                          business_connection_id=conn_id, parse_mode="HTML",
                          reply_markup=markup, **{field: text})
        except TelegramError as e:
            if "not modified" not in e.description:
                raise


# ==================== HTTP API + статика Mini App ====================
def verify_init_data(init_data: str, bot_token: str):
    try:
        params = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
        hash_val = (params.pop("hash", None) or "").lower()
        if len(hash_val) != 64:
            return None
        secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()

        def check(p):
            s = "\n".join(f"{k}={v}" for k, v in sorted(p.items()))
            exp = hmac.new(secret, s.encode(), hashlib.sha256).hexdigest()
            return hmac.compare_digest(exp, hash_val)

        if check(params):
            return json.loads(params.get("user", "{}"))
        params2 = dict(params)
        params2.pop("signature", None)
        if check(params2):
            return json.loads(params.get("user", "{}"))
        return None
    except Exception:
        return None


class ApiHandler(BaseHTTPRequestHandler):
    bot_ref = None

    def log_message(self, fmt, *args):
        log.debug("HTTP: " + fmt, *args)

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "X-Telegram-Init-Data")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "X-Telegram-Init-Data")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        if path in ("/", "/health"):
            return self._send_json({"ok": True})
        if path.startswith("/webapp/"):
            return self._serve_static(path[len("/webapp/"):] or "index.html")
        if path == "/api/owners":
            return self._api_owners(query)
        if path == "/api/chats":
            return self._api_chats(query)
        if path == "/api/messages":
            return self._api_messages(query)
        if path == "/api/avatar":
            return self._api_avatar(query)
        if path == "/api/media":
            return self._api_media(query)
        self._send_json({"error": "not found"}, 404)

    def _auth_user(self, query=None):
        init_data = self.headers.get("X-Telegram-Init-Data", "")
        if not init_data and query:
            init_data = (query.get("init_data") or [""])[0]
        if not init_data:
            log.warning("auth: initData empty")
            self._send_json({"error": "unauthorized"}, 401)
            return None
        user = verify_init_data(init_data, self.bot_ref.api.token)
        if not user:
            log.warning("auth: invalid initData len=%s head=%s", len(init_data), init_data[:120])
            self._send_json({"error": "invalid initData"}, 401)
            return None
        if not is_owner(self.bot_ref.store, user.get("id")):
            self._send_json({"error": "forbidden"}, 403)
            return None
        return user

    def _api_owners(self, query):
        user = self._auth_user(query)
        if not user:
            return
        rows = self.bot_ref.store.list_owners()
        self._send_json({"owners": [
            {"owner_id": r[0], "name": r[1], "username": r[2],
             "chats": r[3], "messages": r[4], "last_seen": r[5]}
            for r in rows
        ]})

    def _api_chats(self, query):
        user = self._auth_user(query)
        if not user:
            return
        try:
            owner_id = int(query.get("owner_id", ["0"])[0])
        except ValueError:
            return self._send_json({"error": "bad args"}, 400)
        if not owner_id:
            return self._send_json({"error": "owner_id required"}, 400)
        rows = self.bot_ref.store.list_biz_chats(owner_id)
        self._send_json({"chats": [
            {"chat_id": r[0], "partner_name": r[1], "partner_username": r[2],
             "last_seen": r[3], "count": r[4], "last_text": r[5],
             "last_from_name": r[6], "last_from_username": r[7]}
            for r in rows
        ]})

    def _api_messages(self, query):
        user = self._auth_user(query)
        if not user:
            return
        try:
            chat_id = int(query.get("chat_id", ["0"])[0])
            limit = min(500, int(query.get("limit", ["200"])[0]))
            offset = int(query.get("offset", ["0"])[0])
        except ValueError:
            return self._send_json({"error": "bad args"}, 400)
        if not chat_id:
            return self._send_json({"error": "chat_id required"}, 400)
        rows = self.bot_ref.store.list_biz_messages(
            chat_id, user["id"], limit, offset, admin=True)
        if rows is None:
            return self._send_json({"error": "forbidden"}, 403)
        self._send_json({"messages": [
            {"message_id": r[0], "from_id": r[1], "from_name": r[2],
             "from_username": r[3], "text": r[4], "media_type": r[5],
             "file_id": r[6], "date": r[7], "deleted": bool(r[8]),
             "edited": bool(r[9]), "original_text": r[10],
             "has_media": bool(r[11]), "view_once": bool(r[12])}
            for r in rows
        ]})

    def _api_avatar(self, query):
        user = self._auth_user(query)
        if not user:
            return
        try:
            uid = int(query.get("user_id", ["0"])[0])
        except (ValueError, TypeError):
            return self._send_json({"error": "bad args"}, 400)
        if not uid:
            return self._send_json({"error": "user_id required"}, 400)
        data = self.bot_ref.get_avatar(uid)
        if not data:
            return self._send_json({"error": "no avatar"}, 404)
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Cache-Control", "public, max-age=3600")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _api_media(self, query):
        user = self._auth_user(query)
        if not user:
            return
        try:
            chat_id = int(query.get("chat_id", ["0"])[0])
            message_id = int(query.get("message_id", ["0"])[0])
        except ValueError:
            return self._send_json({"error": "bad args"}, 400)
        if not chat_id or not message_id:
            return self._send_json({"error": "bad args"}, 400)
        rec = self.bot_ref.store.get_biz_message(chat_id, message_id)
        if not rec:
            return self._send_json({"error": "not found"}, 404)
        path = rec.get("local_file")
        if not path or not os.path.isfile(path):
            path = download_file_by_id(self.bot_ref.api, rec.get("file_id"),
                                       chat_id, message_id, rec.get("media_type") or "")
            if path:
                self.bot_ref.store.set_local_file(chat_id, message_id, path)
        if not path or not os.path.isfile(path):
            return self._send_json({"error": "media unavailable"}, 404)
        with open(path, "rb") as f:
            content = f.read()
        ext = os.path.splitext(path)[1].lower()
        media_type = rec.get("media_type") or ""
        ctype = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                 ".webp": "image/webp", ".mp4": "video/mp4", ".webm": "video/webm",
                 ".gif": "image/gif", ".mov": "video/quicktime", ".ogg": "audio/ogg",
                 ".mp3": "audio/mpeg"}.get(ext)
        if not ctype:
            ctype = {"photo": "image/jpeg", "video": "video/mp4",
                     "video_note": "video/mp4", "animation": "video/mp4",
                     "voice": "audio/ogg", "audio": "audio/mpeg"}.get(media_type, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "public, max-age=3600")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _serve_static(self, rel_path):
        if ".." in rel_path or rel_path.startswith("/"):
            return self._send_json({"error": "bad path"}, 400)
        base = os.path.join(APP_DIR, "webapp")
        full = os.path.normpath(os.path.join(base, rel_path))
        if os.path.commonpath([base, full]) != base or not os.path.isfile(full):
            return self._send_json({"error": "not found"}, 404)
        with open(full, "rb") as f:
            content = f.read()
        ext = os.path.splitext(full)[1].lower()
        ctype = {".html": "text/html; charset=utf-8",
                 ".js": "application/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8",
                 ".json": "application/json",
                 ".png": "image/png",
                 ".jpg": "image/jpeg",
                 ".svg": "image/svg+xml"}.get(ext, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


def start_http_server(bot, port):
    ApiHandler.bot_ref = bot
    server = HTTPServer(("0.0.0.0", port), ApiHandler)
    Thread(target=server.serve_forever, daemon=True).start()
    return server


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    os.makedirs(AVATAR_DIR, exist_ok=True)
    os.makedirs(MEDIA_DIR, exist_ok=True)
    log.info("Ключ картинок: %s", "задан" if IMAGE_KEY else "не задан")
    missing = [n for n in ("egg", *SPECIES) if not os.path.isfile(picture_path(n))]
    if missing:
        log.warning("Не хватает картинок: %s", ", ".join(missing))
    token = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("Задайте переменную окружения BOT_TOKEN (токен из @BotFather)")
    token = token.strip()

    api = Telegram(token)
    store = Store(DB_PATH)
    bot = Bot(api, store)
    me = api.call("getMe")
    log.info("Запущен @%s", me["username"])
    log.info("OWNER_ID: %s", OWNER_ID or "авто по biz_chats")
    if not me.get("can_connect_to_business"):
        log.warning("Включите Business Mode (Secretary Mode) у бота в @BotFather")

    port = int(os.getenv("PORT", "3000"))
    if port > 0:
        start_http_server(bot, port)
        log.info("HTTP сервер слушает :%d", port)
    else:
        log.warning("PORT не задан — мини-приложение недоступно")

    try:
        api.call("setMyCommands", commands=[
            {"command": "pet", "description": "🐾 Показать питомца"},
            {"command": "help", "description": "❓ Помощь"},
        ])
        api.call("setChatMenuButton", menu_button={"type": "commands"})
        if OWNER_ID:
            api.call("setMyCommands", commands=[
                {"command": "browser", "description": "📱 Переписки"},
                {"command": "where", "description": "📋 Чаты с ботом"},
                {"command": "pet", "description": "🐾 Показать питомца"},
                {"command": "help", "description": "❓ Помощь"},
            ], scope={"type": "chat", "chat_id": OWNER_ID})
            api.call("setChatMenuButton", chat_id=OWNER_ID, menu_button={"type": "commands"})
    except (TelegramError, OSError) as e:
        log.warning("setMyCommands: %s", e)

    offset = None
    while True:
        try:
            updates = api.call("getUpdates", offset=offset, timeout=50, allowed_updates=[
                "message", "callback_query", "business_connection", "business_message",
                "edited_business_message", "deleted_business_messages"])
        except Exception as e:
            log.error("getUpdates: %s", e)
            time.sleep(5)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            try:
                bot.handle(update)
            except Exception:
                log.exception("Ошибка в обновлении %s", update["update_id"])
        try:
            bot.remind()
        except Exception:
            log.exception("Ошибка в напоминаниях")


if __name__ == "__main__":
    main()
