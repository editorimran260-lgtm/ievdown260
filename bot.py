
import os
import re
import time
import uuid
import html
import logging
import threading
from collections import OrderedDict
from urllib.parse import urlparse

import requests
import telebot
import yt_dlp

from telebot import types


# ==================================================
# 1. CONFIGURATION
# ==================================================

BOT_TOKEN = os.getenv("BOT_TOKEN")
COBALT_API_URL = os.getenv("COBALT_API_URL", "").strip()

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is missing!")

bot = telebot.TeleBot(
    BOT_TOKEN,
    threaded=True,
    num_threads=12
)

BOT_NAME = "Imran Editz Downloader"
VERSION = "3.0"

REQUEST_COOLDOWN = 8
CACHE_TTL = 45
MAX_CACHE = 300
MAX_CONCURRENT = 6
MAX_JOBS = 1000

SUPPORTED_DOMAINS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "music.youtube.com",

    "tiktok.com",
    "www.tiktok.com",
    "vm.tiktok.com",
    "vt.tiktok.com",

    "facebook.com",
    "www.facebook.com",
    "m.facebook.com",
    "fb.watch",

    "instagram.com",
    "www.instagram.com",
}


# ==================================================
# 2. LOGGING
# ==================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger("ImranEditz")


# ==================================================
# 3. GLOBAL STORAGE
# ==================================================

LOCK = threading.RLock()

CACHE = OrderedDict()
JOBS = OrderedDict()
USER_COOLDOWN = {}

ACTIVE_REQUESTS = threading.BoundedSemaphore(
    MAX_CONCURRENT
)

STATS = {
    "requests": 0,
    "success": 0,
    "failed": 0
}


# ==================================================
# 4. HTTP SESSION
# ==================================================

session = requests.Session()

session.headers.update({
    "User-Agent": "ImranEditzDownloader/3.0",
    "Accept": "application/json"
})


# ==================================================
# 5. URL VALIDATION
# ==================================================

def validate_url(url):

    try:

        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            return False

        host = (parsed.hostname or "").lower()

        if host not in SUPPORTED_DOMAINS:
            return False

        if parsed.username or parsed.password:
            return False

        return True

    except Exception:

        return False


def detect_platform(url):

    host = (urlparse(url).hostname or "").lower()

    if "youtube" in host or host == "youtu.be":
        return "YouTube"

    if "tiktok" in host:
        return "TikTok"

    if "facebook" in host or host == "fb.watch":
        return "Facebook"

    if "instagram" in host:
        return "Instagram"

    return "Unknown"


# ==================================================
# 6. CACHE SYSTEM
# ==================================================

def get_cache(url):

    with LOCK:

        item = CACHE.get(url)

        if not item:
            return None

        data, created = item

        if time.time() - created > CACHE_TTL:

            CACHE.pop(url, None)

            return None

        CACHE.move_to_end(url)

        return data


def set_cache(url, data):

    with LOCK:

        CACHE[url] = (
            data,
            time.time()
        )

        CACHE.move_to_end(url)

        while len(CACHE) > MAX_CACHE:

            CACHE.popitem(last=False)


# ==================================================
# 7. RATE LIMIT
# ==================================================

def check_cooldown(user_id):

    now = time.time()

    with LOCK:

        previous = USER_COOLDOWN.get(
            user_id,
            0
        )

        remaining = REQUEST_COOLDOWN - (
            now - previous
        )

        if remaining > 0:

            return False, int(remaining) + 1

        USER_COOLDOWN[user_id] = now

        return True, 0


# ==================================================
# 8. COBALT EXTRACTION
# ==================================================

def get_from_cobalt(video_url):

    if not COBALT_API_URL:
        return None

    endpoint = COBALT_API_URL.rstrip("/") + "/"

    payload = {
        "url": video_url,
        "videoQuality": "1080",
        "downloadMode": "auto",
        "filenameStyle": "pretty",
        "localProcessing": "disabled"
    }

    try:

        response = session.post(
            endpoint,
            json=payload,
            timeout=(8, 35)
        )

        response.raise_for_status()

        data = response.json()

        status = data.get("status")

        if status in ("redirect", "tunnel"):

            direct = data.get("url", "")

            if direct.startswith("https://"):

                return {
                    "url": direct,
                    "title": data.get(
                        "filename",
                        "Video"
                    ),
                    "thumbnail": None,
                    "duration": None,
                    "formats": [],
                    "provider": "Cobalt"
                }

        if status == "picker":

            picker = data.get("picker", [])

            videos = [
                item for item in picker
                if item.get("type") in ("video", "gif")
                and item.get("url", "").startswith("https://")
            ]

            if videos:

                item = videos[0]

                return {
                    "url": item["url"],
                    "title": "Video",
                    "thumbnail": item.get("thumb"),
                    "duration": None,
                    "formats": [],
                    "provider": "Cobalt"
                }

        if status == "error":

            error = data.get("error", {})

            logger.warning(
                "Cobalt error: %s",
                error.get("code", "unknown")
            )

    except Exception as e:

        logger.warning(
            "Cobalt failed: %s",
            str(e)[:200]
        )

    return None


# ==================================================
# 9. YT-DLP EXTRACTION
# ==================================================

def get_from_ytdlp(video_url):

    platform = detect_platform(video_url)

    # YouTube access restrictions are respected.
    if platform == "YouTube":

        return None, "YOUTUBE_RESTRICTED"

    options = {

        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,

        "format": "best[ext=mp4]/best",

        "socket_timeout": 20,
        "retries": 2,
        "extractor_retries": 2,

        "ignoreerrors": False
    }

    try:

        with yt_dlp.YoutubeDL(options) as ydl:

            info = ydl.extract_info(
                video_url,
                download=False
            )

            if not info:

                return None, "NO_INFO"

            if "entries" in info:

                info = next(
                    (
                        item
                        for item in info["entries"]
                        if item
                    ),
                    None
                )

            if not info:

                return None, "NO_INFO"

            direct = info.get("url")

            if not direct:

                return None, "NO_URL"

            formats = []

            for item in info.get("formats", []):

                if item.get("vcodec") == "none":
                    continue

                formats.append({

                    "format_id": item.get("format_id"),

                    "quality": item.get(
                        "height"
                    ),

                    "ext": item.get(
                        "ext"
                    ),

                    "filesize": item.get(
                        "filesize"
                    )

                })

            return {

                "url": direct,

                "title": info.get(
                    "title",
                    "Video"
                )[:100],

                "thumbnail": info.get(
                    "thumbnail"
                ),

                "duration": info.get(
                    "duration"
                ),

                "formats": formats,

                "provider": "yt-dlp"

            }, None

    except Exception as e:

        error = str(e).lower()

        if (
            "sign in to confirm" in error
            or "not a bot" in error
        ):

            return None, "YOUTUBE_RESTRICTED"

        logger.exception(
            "yt-dlp extraction failed"
        )

        return None, "EXTRACTION_FAILED"


# ==================================================
# 10. MAIN EXTRACTION ENGINE
# ==================================================

def extract_video(url):

    platform = detect_platform(url)

    # YouTube: only explicitly configured
    # authorized Cobalt access is attempted.
    if platform == "YouTube":

        if not COBALT_API_URL:

            return None, "YOUTUBE_RESTRICTED"

        result = get_from_cobalt(url)

        if result:
            return result, None

        return None, "YOUTUBE_RESTRICTED"

    # Other supported platforms
    result = get_from_cobalt(url)

    if result:
        return result, None

    result, error = get_from_ytdlp(url)

    if result:
        return result, None

    return None, error


# ==================================================
# 11. FORMAT HELPERS
# ==================================================

def format_duration(seconds):

    if not seconds:
        return "Unknown"

    seconds = int(seconds)

    minutes, sec = divmod(seconds, 60)

    hours, minutes = divmod(minutes, 60)

    if hours:
        return f"{hours}:{minutes:02}:{sec:02}"

    return f"{minutes}:{sec:02}"


def format_size(size):

    if not size:
        return "Unknown"

    size = float(size)

    if size >= 1024 ** 3:
        return f"{size / (1024 ** 3):.2f} GB"

    if size >= 1024 ** 2:
        return f"{size / (1024 ** 2):.2f} MB"

    return f"{size / 1024:.2f} KB"


# ==================================================
# 12. JOB MANAGEMENT
# ==================================================

def create_job(url, user_id):

    job_id = uuid.uuid4().hex[:12]

    with LOCK:

        JOBS[job_id] = {

            "url": url,

            "user_id": user_id,

            "created": time.time()

        }

        while len(JOBS) > MAX_JOBS:

            JOBS.popitem(last=False)

    return job_id


# ==================================================
# 13. KEYBOARD
# ==================================================

def create_keyboard(job_id, direct, original):

    keyboard = types.InlineKeyboardMarkup(
        row_width=1
    )

    keyboard.add(

        types.InlineKeyboardButton(
            "⬇️ Download Video",
            url=direct
        )

    )

    keyboard.add(

        types.InlineKeyboardButton(
            "🌐 Original Video",
            url=original
        )

    )

    keyboard.add(

        types.InlineKeyboardButton(
            "🔄 Refresh Download Link",
            callback_data=f"refresh:{job_id}"
        )

    )

    keyboard.add(

        types.InlineKeyboardButton(
            "ℹ️ Help",
            callback_data="help"
        )

    )

    return keyboard


# ==================================================
# 14. SEND VIDEO RESULT
# ==================================================

def send_result(message, result, original, owner_id):

    title = html.escape(
        str(result.get("title", "Video"))[:100]
    )

    direct = result["url"]

    thumbnail = result.get("thumbnail")

    duration = format_duration(
        result.get("duration")
    )

    platform = detect_platform(original)

    provider = html.escape(
        str(result.get("provider", "Unknown"))
    )

    job_id = create_job(
        original,
        owner_id
    )

    caption = (

        "✅ <b>YOUR VIDEO IS READY!</b>\n\n"

        f"🎬 <b>{title}</b>\n\n"

        f"🌐 Platform: {platform}\n"

        f"⏱ Duration: {duration}\n"

        f"⚙️ Engine: {provider}\n\n"

        "👇 নিচের বাটনে চাপ দিয়ে ডাউনলোড করো।"

    )

    keyboard = create_keyboard(
        job_id,
        direct,
        original
    )

    if thumbnail:

        try:

            bot.send_photo(

                message.chat.id,

                thumbnail,

                caption=caption,

                reply_markup=keyboard,

                parse_mode="HTML"

            )

            return

        except Exception:

            logger.warning(
                "Thumbnail unavailable"
            )

    bot.send_message(

        message.chat.id,

        caption,

        reply_markup=keyboard,

        parse_mode="HTML"

    )


# ==================================================
# 15. ERROR MESSAGES
# ==================================================

def get_error_message(error):

    errors = {

        "YOUTUBE_RESTRICTED": (
            "⚠️ YouTube এই request অনুমোদন করেনি।\n\n"
            "ভিডিওর তথ্য পাওয়া যাচ্ছে না। "
            "অনুমোদিত access ছাড়া এই ভিডিও extract করা সম্ভব নয়।"
        ),

        "NO_INFO": (
            "❌ ভিডিওর তথ্য পাওয়া যায়নি।"
        ),

        "NO_URL": (
            "❌ Download URL পাওয়া যায়নি।"
        ),

        "EXTRACTION_FAILED": (
            "❌ ভিডিও extract করা যায়নি।\n"
            "ভিডিও private, unavailable অথবা unsupported হতে পারে।"
        )

    }

    return errors.get(
        error,
        "❌ Download Link তৈরি করা যায়নি। পরে আবার চেষ্টা করো।"
    )


# ==================================================
# 16. START COMMAND
# ==================================================

@bot.message_handler(commands=["start"])
def start(message):

    text = (

        "👋 <b>Welcome to Imran Editz Downloader!</b>\n\n"

        "🎬 <b>Supported Platforms</b>\n"

        "• YouTube\n"
        "• TikTok\n"
        "• Facebook\n"
        "• Instagram\n\n"

        "🔗 শুধু ভিডিও লিংক পাঠাও।\n\n"

        "✨ <b>Features</b>\n"

        "• Download Link\n"
        "• Thumbnail Preview\n"
        "• Video Information\n"
        "• Refresh Link\n"
        "• Automatic Cache\n"
        "• Fast Processing\n\n"

        "⚡ Version 3.0 Premium"

    )

    bot.reply_to(
        message,
        text,
        parse_mode="HTML"
    )


# ==================================================
# 17. HELP COMMAND
# ==================================================

@bot.message_handler(commands=["help"])
def help_command(message):

    text = (

        "📖 <b>HOW TO USE</b>\n\n"

        "1. ভিডিওর লিংক কপি করো।\n"

        "2. বটে পাঠাও।\n"

        "3. Processing শেষ হওয়া পর্যন্ত অপেক্ষা করো।\n"

        "4. Download Video বাটনে চাপ দাও।\n\n"

        "🔄 Link কাজ না করলে Refresh ব্যবহার করো।\n\n"

        "⚠️ Platform restrictions প্রযোজ্য।"

    )

    bot.reply_to(
        message,
        text,
        parse_mode="HTML"
    )


# ==================================================
# 18. ABOUT COMMAND
# ==================================================

@bot.message_handler(commands=["about"])
def about(message):

    bot.reply_to(

        message,

        f"✨ <b>{BOT_NAME}</b>\n\n"
        f"Version: {VERSION}\n"
        "Mode: Link Only\n"
        "Engine: Cobalt + yt-dlp\n"
        "Interface: Telegram Inline Keyboard\n\n"
        "Developed by Imran Editz.",

        parse_mode="HTML"

    )


# ==================================================
# 19. STATUS COMMAND
# ==================================================

@bot.message_handler(commands=["status"])
def status_command(message):

    with LOCK:

        requests_count = STATS["requests"]

        success = STATS["success"]

        failed = STATS["failed"]

        cache_count = len(CACHE)

    text = (

        "📊 <b>BOT STATUS</b>\n\n"

        "🟢 Bot: Online\n"

        f"📨 Requests: {requests_count}\n"

        f"✅ Success: {success}\n"

        f"❌ Failed: {failed}\n"

        f"💾 Cache: {cache_count}\n"

        f"⚙️ Concurrent Limit: {MAX_CONCURRENT}"

    )

    bot.reply_to(
        message,
        text,
        parse_mode="HTML"
    )


# ==================================================
# 20. CALLBACK HANDLER
# ==================================================

@bot.callback_query_handler(
    func=lambda call: True
)
def callback_handler(call):

    if call.data == "help":

        bot.answer_callback_query(
            call.id,
            "ভিডিও লিংক পাঠিয়ে Download শুরু করো।"
        )

        return

    if not call.data.startswith("refresh:"):
        return

    job_id = call.data.split(":", 1)[1]

    with LOCK:

        job = JOBS.get(job_id)

    if not job:

        bot.answer_callback_query(

            call.id,

            "Session expired. নতুন লিংক পাঠাও।",

            show_alert=True

        )

        return

    if job["user_id"] != call.from_user.id:

        bot.answer_callback_query(

            call.id,

            "এই বাটনটি অন্য ইউজারের জন্য।",

            show_alert=True

        )

        return

    if time.time() - job["created"] > 1800:

        bot.answer_callback_query(

            call.id,

            "Session expired. নতুন লিংক পাঠাও।",

            show_alert=True

        )

        return

    bot.answer_callback_query(
        call.id,
        "নতুন লিংক তৈরি হচ্ছে..."
    )

    try:

        process_url(

            call.message,

            job["url"],

            force_refresh=True,

            requester_id=call.from_user.id

        )

    except Exception:

        logger.exception(
            "Refresh failed"
        )


# ==================================================
# 21. MAIN PROCESSOR
# ==================================================

def process_url(
    message,
    url,
    force_refresh=False,
    requester_id=None
):

    if not validate_url(url):

        bot.reply_to(

            message,

            "❌ সঠিক ও সমর্থিত ভিডিও লিংক পাঠাও।"

        )

        return

    user_id = requester_id or message.from_user.id

    allowed, remaining = check_cooldown(
        user_id
    )

    if not allowed:

        bot.reply_to(

            message,

            f"⏳ {remaining} সেকেন্ড অপেক্ষা করো।"

        )

        return

    with LOCK:

        STATS["requests"] += 1

    status = bot.reply_to(

        message,

        "⏳ <b>Processing Your Video...</b>\n\n"
        "🔍 Checking video source...",

        parse_mode="HTML"

    )

    acquired = ACTIVE_REQUESTS.acquire(
        timeout=3
    )

    if not acquired:

        bot.edit_message_text(

            "⚠️ Server busy. পরে আবার চেষ্টা করো।",

            message.chat.id,

            status.message_id

        )

        return

    try:

        cached = (
            None
            if force_refresh
            else get_cache(url)
        )

        if cached:

            result = cached

            logger.info("Cache hit")

        else:

            bot.edit_message_text(

                "⚙️ Extracting video information...",

                message.chat.id,

                status.message_id

            )

            result, error = extract_video(url)

            if not result:

                with LOCK:

                    STATS["failed"] += 1

                bot.edit_message_text(

                    get_error_message(error),

                    message.chat.id,

                    status.message_id

                )

                return

            set_cache(
                url,
                result
            )

        bot.delete_message(

            message.chat.id,

            status.message_id

        )

        with LOCK:

            STATS["success"] += 1

        send_result(

            message,

            result,

            url,

            user_id

        )

    except Exception:

        logger.exception(
            "Processing error"
        )

        with LOCK:

            STATS["failed"] += 1

        try:

            bot.edit_message_text(

                "❌ Server error হয়েছে। পরে আবার চেষ্টা করো।",

                message.chat.id,

                status.message_id

            )

        except Exception:

            pass

    finally:

        ACTIVE_REQUESTS.release()


# ==================================================
# 22. MESSAGE HANDLER
# ==================================================

@bot.message_handler(
    content_types=["text"]
)
def handle_message(message):

    text = (message.text or "").strip()

    if not text:
        return

    match = re.search(
        r"https?://[^\s]+",
        text
    )

    if not match:

        bot.reply_to(
            message,
            "🔗 একটি ভিডিও URL পাঠাও।"
        )

        return

    url = match.group(0).rstrip(
        ".,!?)\"]'"
    )

    process_url(
        message,
        url
    )


# ==================================================
# 23. START BOT
# ==================================================

if __name__ == "__main__":

    logger.info(
        "%s v%s starting...",
        BOT_NAME,
        VERSION
    )

    logger.info(
        "Cobalt: %s",
        "Enabled" if COBALT_API_URL else "Disabled"
    )

    try:

        bot.infinity_polling(

            skip_pending=True,

            timeout=30,

            long_polling_timeout=30

        )

    except KeyboardInterrupt:

        logger.info(
            "Bot stopped manually."
        )

    except Exception:

        logger.exception(
            "Bot crashed."
        )

        raise
