
import os
import re
import time
import uuid
import logging
import threading
from urllib.parse import urlparse
from collections import OrderedDict

import requests
import telebot
import yt_dlp

from telebot import types


# ==========================================
# 1. CONFIGURATION
# ==========================================

BOT_TOKEN = os.getenv("BOT_TOKEN")

# নিজের অথবা অনুমোদিত Cobalt API instance
COBALT_API_URL = os.getenv("COBALT_API_URL", "").strip()

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable missing!")

bot = telebot.TeleBot(
    BOT_TOKEN,
    threaded=True,
    num_threads=12
)

APP_NAME = "Imran Editz Downloader"

REQUEST_COOLDOWN = 8
CACHE_TTL = 45
MAX_CACHE = 300
MAX_CONCURRENT = 8

# Supported domains
SUPPORTED_DOMAINS = {
    "youtube.com",
    "youtu.be",
    "m.youtube.com",
    "www.youtube.com",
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

# ==========================================
# 2. LOGGING
# ==========================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger("ImranDownloader")


# ==========================================
# 3. GLOBAL DATA
# ==========================================

CACHE = OrderedDict()
JOBS = {}
USER_COOLDOWN = {}

LOCK = threading.RLock()
REQUEST_SEMAPHORE = threading.BoundedSemaphore(
    MAX_CONCURRENT
)

STATS = {
    "requests": 0,
    "success": 0,
    "failed": 0
}


# ==========================================
# 4. HTTP SESSION
# ==========================================

session = requests.Session()

session.headers.update({
    "User-Agent": "ImranEditzDownloader/2.0",
    "Accept": "application/json"
})


# ==========================================
# 5. URL VALIDATION
# ==========================================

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

    host = urlparse(url).hostname or ""
    host = host.lower()

    if "youtube" in host or "youtu.be" in host:
        return "YouTube"

    if "tiktok" in host:
        return "TikTok"

    if "facebook" in host or "fb.watch" in host:
        return "Facebook"

    if "instagram" in host:
        return "Instagram"

    return "Unknown"


# ==========================================
# 6. CACHE SYSTEM
# ==========================================

def cache_get(url):

    with LOCK:

        item = CACHE.get(url)

        if not item:
            return None

        data, created = item

        if time.time() - created > CACHE_TTL:
            CACHE.pop(url, None)
            return None

        return data


def cache_set(url, data):

    with LOCK:

        CACHE[url] = (data, time.time())

        CACHE.move_to_end(url)

        while len(CACHE) > MAX_CACHE:
            CACHE.popitem(last=False)


# ==========================================
# 7. USER RATE LIMIT
# ==========================================

def check_cooldown(user_id):

    now = time.time()

    with LOCK:

        previous = USER_COOLDOWN.get(user_id, 0)

        remaining = REQUEST_COOLDOWN - (now - previous)

        if remaining > 0:
            return False, int(remaining) + 1

        USER_COOLDOWN[user_id] = now

        return True, 0


# ==========================================
# 8. COBALT API
# ==========================================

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

    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json"
    }

    try:

        response = session.post(
            endpoint,
            json=payload,
            headers=headers,
            timeout=(8, 35)
        )

        response.raise_for_status()

        data = response.json()

        status = data.get("status")

        if status in ("redirect", "tunnel"):

            direct = data.get("url")

            if direct and direct.startswith("https://"):
                return {
                    "url": direct,
                    "title": data.get("filename", "Video"),
                    "thumbnail": None,
                    "provider": "Cobalt"
                }

        elif status == "picker":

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
                    "provider": "Cobalt"
                }

        elif status == "error":

            error = data.get("error", {})

            logger.warning(
                "Cobalt error: %s",
                error.get("code", "unknown")
            )

    except Exception as e:

        logger.warning("Cobalt failed: %s", str(e)[:200])

    return None


# ==========================================
# 9. YT-DLP FALLBACK
# ==========================================

def get_from_ytdlp(video_url):

    platform = detect_platform(video_url)

    # YouTube verification bypass করা হবে না।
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
                    (x for x in info["entries"] if x),
                    None
                )

            if not info:
                return None, "NO_INFO"

            direct = info.get("url")

            if not direct:
                return None, "NO_URL"

            return {
                "url": direct,
                "title": info.get("title", "Video")[:100],
                "thumbnail": info.get("thumbnail"),
                "provider": "yt-dlp"
            }, None

    except Exception as e:

        error = str(e).lower()

        if "sign in to confirm" in error or "not a bot" in error:
            return None, "YOUTUBE_RESTRICTED"

        logger.exception("yt-dlp extraction failed")

        return None, "EXTRACTION_FAILED"


# ==========================================
# 10. MAIN EXTRACTOR
# ==========================================

def extract_video(url):

    # Cobalt first
    result = get_from_cobalt(url)

    if result:
        return result, None

    # yt-dlp fallback
    result, error = get_from_ytdlp(url)

    if result:
        return result, None

    return None, error


# ==========================================
# 11. KEYBOARD
# ==========================================

def create_keyboard(job_id, direct, original):

    keyboard = types.InlineKeyboardMarkup(row_width=1)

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


# ==========================================
# 12. SEND RESULT
# ==========================================

def send_result(message, result, original):

    title = result.get("title", "Video")
    direct = result["url"]
    thumb = result.get("thumbnail")

    job_id = uuid.uuid4().hex[:12]

    with LOCK:

        JOBS[job_id] = {
            "url": original,
            "user_id": message.from_user.id,
            "created": time.time()
        }

        if len(JOBS) > 1000:

            oldest = next(iter(JOBS))
            JOBS.pop(oldest, None)

    platform = detect_platform(original)

    caption = (
        "✅ <b>YOUR VIDEO IS READY!</b>\n\n"
        f"🎬 <b>{title}</b>\n"
        f"🌐 Platform: {platform}\n"
        f"⚙️ Engine: {result.get('provider', 'Unknown')}\n\n"
        "নিচের Download বাটনে চাপ দাও।"
    )

    keyboard = create_keyboard(
        job_id,
        direct,
        original
    )

    try:

        if thumb:

            bot.send_photo(
                message.chat.id,
                thumb,
                caption=caption,
                reply_markup=keyboard,
                parse_mode="HTML"
            )

        else:

            bot.send_message(
                message.chat.id,
                caption,
                reply_markup=keyboard,
                parse_mode="HTML"
            )

    except Exception:

        bot.send_message(
            message.chat.id,
            caption,
            reply_markup=keyboard,
            parse_mode="HTML"
        )


# ==========================================
# 13. START COMMAND
# ==========================================

@bot.message_handler(commands=["start"])
def start(message):

    text = (
        "👋 <b>Welcome to Imran Editz Downloader!</b>\n\n"
        "ভিডিও লিংক পাঠাও।\n\n"
        "🎬 Supported Platforms:\n"
        "• YouTube\n"
        "• TikTok\n"
        "• Facebook\n"
        "• Instagram\n\n"
        "⬇️ আমি সরাসরি ভিডিও পাঠাবো না।\n"
        "শুধু Download Link দেব।\n\n"
        "⚡ Fast Processing\n"
        "🔄 Refresh Link\n"
        "🛡️ Error Protection\n\n"
        "ব্যক্তিগত বা অনুমতিহীন কনটেন্ট সমর্থিত নয়।"
    )

    bot.reply_to(
        message,
        text,
        parse_mode="HTML"
    )


# ==========================================
# 14. HELP COMMAND
# ==========================================

@bot.message_handler(commands=["help"])
def help_command(message):

    text = (
        "📖 <b>HOW TO USE</b>\n\n"
        "1. Supported platform থেকে ভিডিও লিংক কপি করো।\n"
        "2. এখানে লিংক পাঠাও।\n"
        "3. Processing শেষ হওয়া পর্যন্ত অপেক্ষা করো।\n"
        "4. Download Video বাটনে চাপ দাও।\n\n"
        "🔄 পুরোনো লিংক কাজ না করলে Refresh চাপ দাও।\n\n"
        "⚠️ কিছু ভিডিওতে platform restriction থাকতে পারে।"
    )

    bot.reply_to(
        message,
        text,
        parse_mode="HTML"
    )


# ==========================================
# 15. ABOUT COMMAND
# ==========================================

@bot.message_handler(commands=["about"])
def about(message):

    bot.reply_to(
        message,
        "✨ <b>Imran Editz Downloader</b>\n\n"
        "Version: 2.0 Premium\n"
        "Mode: Link Only\n"
        "Engine: Cobalt + yt-dlp\n"
        "Interface: Telegram Inline Keyboard\n\n"
        "Developed for Imran Editz.",
        parse_mode="HTML"
    )


# ==========================================
# 16. STATUS COMMAND
# ==========================================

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
        f"✅ Successful: {success}\n"
        f"❌ Failed: {failed}\n"
        f"💾 Cache Entries: {cache_count}\n"
        f"⚙️ Max Concurrent: {MAX_CONCURRENT}"
    )

    bot.reply_to(
        message,
        text,
        parse_mode="HTML"
    )


# ==========================================
# 17. CALLBACK HANDLER
# ==========================================

@bot.callback_query_handler(
    func=lambda call: True
)
def callback_handler(call):

    if call.data == "help":

        bot.answer_callback_query(
            call.id,
            "লিংক পাঠিয়ে Download শুরু করো।"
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
            "Refresh session expired. নতুন লিংক পাঠাও।",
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

        bot.send_message(
            call.message.chat.id,
            "🔄 নতুন Download Link তৈরি করছি..."
        )

        process_url(
            call.message,
            job["url"],
            force_refresh=True
        )

    except Exception:

        logger.exception("Refresh failed")


# ==========================================
# 18. PROCESS URL
# ==========================================

def process_url(message, url, force_refresh=False):

    if not validate_url(url):

        bot.reply_to(
            message,
            "❌ সঠিক ও সমর্থিত ভিডিও লিংক পাঠাও।"
        )

        return

    user_id = message.from_user.id

    allowed, remaining = check_cooldown(user_id)

    if not allowed:

        bot.reply_to(
            message,
            f"⏳ একটু অপেক্ষা করো। {remaining} সেকেন্ড পর আবার চেষ্টা করো।"
        )

        return

    with LOCK:
        STATS["requests"] += 1

    status = bot.reply_to(
        message,
        "⏳ <b>Processing your video...</b>\n\n"
        "🔍 Checking video source...",
        parse_mode="HTML"
    )

    acquired = REQUEST_SEMAPHORE.acquire(
        timeout=3
    )

    if not acquired:

        bot.edit_message_text(
            "⚠️ Server busy. কিছুক্ষণ পরে আবার চেষ্টা করো।",
            message.chat.id,
            status.message_id
        )

        return

    try:

        cached = None if force_refresh else cache_get(url)

        if cached:

            result = cached

        else:

            bot.edit_message_text(
                "⚙️ Extracting download link...",
                message.chat.id,
                status.message_id
            )

            result, error = extract_video(url)

            if not result:

                with LOCK:
                    STATS["failed"] += 1

                if error == "YOUTUBE_RESTRICTED":

                    error_text = (
                        "⚠️ YouTube এই request-টি অনুমোদন করেনি।\n\n"
                        "এই ভিডিওর তথ্য পাওয়া যাচ্ছে না। "
                        "অন্য কোনো উন্মুক্ত ভিডিও লিংক চেষ্টা করো।"
                    )

                else:

                    error_text = (
                        "❌ Download Link তৈরি করা যায়নি।\n\n"
                        "ভিডিওটি unsupported, private, unavailable "
                        "অথবা source server সাময়িকভাবে unavailable হতে পারে।"
                    )

                bot.edit_message_text(
                    error_text,
                    message.chat.id,
                    status.message_id
                )

                return

            cache_set(url, result)

        bot.delete_message(
            message.chat.id,
            status.message_id
        )

        with LOCK:
            STATS["success"] += 1

        send_result(
            message,
            result,
            url
        )

    except Exception:

        logger.exception("Processing error")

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

        REQUEST_SEMAPHORE.release()


# ==========================================
# 19. MESSAGE HANDLER
# ==========================================

@bot.message_handler(
    content_types=["text"]
)
def handle_message(message):

    url = (message.text or "").strip()

    if not url:
        return

    # URL এর আগে বা পরে অতিরিক্ত লেখা থাকলে
    match = re.search(
        r"https?://\S+",
        url
    )

    if not match:

        bot.reply_to(
            message,
            "🔗 একটি ভিডিও URL পাঠাও।"
        )

        return

    url = match.group(0).rstrip(".,!?)\"]'")

    process_url(message, url)


# ==========================================
# 20. START BOT
# ==========================================

if __name__ == "__main__":

    logger.info(
        "%s is starting...",
        APP_NAME
    )

    if not COBALT_API_URL:

        logger.warning(
            "COBALT_API_URL missing. Cobalt engine disabled."
        )

    try:

        bot.infinity_polling(
            skip_pending=True,
            timeout=30,
            long_polling_timeout=30
        )

    except KeyboardInterrupt:

        logger.info("Bot stopped.")

    except Exception:

        logger.exception("Bot crashed.")
        raise
