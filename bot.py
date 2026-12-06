import os
import re
import time
import shutil
import logging
import tempfile
import threading

from pathlib import Path
from urllib.parse import urlparse

import telebot
from telebot import types, apihelper
import yt_dlp


# ==========================================
# 1. CONFIGURATION
# ==========================================

BOT_TOKEN = os.getenv("BOT_TOKEN")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN missing!")

bot = telebot.TeleBot(
    BOT_TOKEN,
    threaded=True,
    num_threads=4
)

DOWNLOAD_DIR = Path("downloads")
DOWNLOAD_DIR.mkdir(exist_ok=True)

MAX_SIZE = 2 * 1024 * 1024 * 1024
MAX_HEIGHT = 2160

# Telegram Cloud Bot API upload limit
TELEGRAM_MAX_SIZE = 49 * 1024 * 1024

DOWNLOAD_TIMEOUT = 180

pending_jobs = {}
user_locks = {}
manager_lock = threading.Lock()


# ==========================================
# 2. LOGGING
# ==========================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

logger = logging.getLogger("ImranEditzDownloader")


# ==========================================
# 3. USER LOCK
# ==========================================

def get_lock(user_id):

    with manager_lock:

        if user_id not in user_locks:
            user_locks[user_id] = threading.Lock()

        return user_locks[user_id]


# ==========================================
# 4. URL VALIDATION
# ==========================================

SUPPORTED_DOMAINS = (
    "youtube.com",
    "youtu.be",
    "youtube-nocookie.com",
    "facebook.com",
    "fb.watch",
    "tiktok.com"
)


def valid_url(url):

    try:

        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            return False

        host = (parsed.hostname or "").lower()

        return any(
            host == domain or host.endswith("." + domain)
            for domain in SUPPORTED_DOMAINS
        )

    except Exception:
        return False


# ==========================================
# 5. HELPERS
# ==========================================

def format_size(size):

    return f"{size / (1024 * 1024):.2f} MB"


def cleanup(folder):

    if folder and folder.exists():
        shutil.rmtree(folder, ignore_errors=True)


def get_files(folder):

    return [
        f for f in folder.iterdir()
        if f.is_file()
        and not f.name.endswith((".part", ".ytdl"))
    ]


# ==========================================
# 6. YT-DLP OPTIONS
# ==========================================

def get_info(url):

    options = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 3,
        "fragment_retries": 3,
        "cachedir": False,
        "ignoreerrors": False
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(
            url,
            download=False
        )


# ==========================================
# 7. QUALITY MENU
# ==========================================

QUALITIES = [
    (144, "144p"),
    (240, "240p"),
    (360, "360p"),
    (480, "480p"),
    (720, "720p"),
    (1080, "1080p"),
    (1440, "2K"),
    (2160, "4K")
]


def quality_keyboard(user_id):

    keyboard = types.InlineKeyboardMarkup(row_width=2)

    buttons = []

    for height, label in QUALITIES:

        buttons.append(
            types.InlineKeyboardButton(
                label,
                callback_data=f"video|{user_id}|{height}"
            )
        )

    keyboard.add(*buttons)

    keyboard.add(
        types.InlineKeyboardButton(
            "🎵 MP3 Audio",
            callback_data=f"audio|{user_id}|0"
        )
    )

    return keyboard


# ==========================================
# 8. START
# ==========================================

@bot.message_handler(commands=["start"])
def start(message):

    bot.reply_to(
        message,
        "🔥 IMRAN EDITZ DOWNLOADER\n\n"
        "YouTube, Facebook ও TikTok-এর "
        "সমর্থিত ভিডিও লিংক পাঠাও।\n\n"
        "ভিডিওর কোয়ালিটি এবং MP4 / MP3 "
        "নিজে নির্বাচন করতে পারবে।"
    )


# ==========================================
# 9. HELP
# ==========================================

@bot.message_handler(commands=["help"])
def help_command(message):

    bot.reply_to(
        message,
        "📌 SUPPORTED FEATURES\n\n"
        "Video: MP4\n"
        "Audio: MP3\n"
        "Quality: 144p - 4K\n"
        "Maximum download: 2 GB\n\n"
        "একটি সমর্থিত ভিডিও লিংক পাঠাও।"
    )


# ==========================================
# 10. LINK HANDLER
# ==========================================

@bot.message_handler(
    content_types=["text"],
    func=lambda m: bool(m.text)
    and m.text.strip().startswith(("http://", "https://"))
)
def link_handler(message):

    url = message.text.strip()
    user_id = message.from_user.id

    if not valid_url(url):

        bot.reply_to(
            message,
            "❌ Unsupported URL!"
        )
        return

    lock = get_lock(user_id)

    if lock.locked():

        bot.reply_to(
            message,
            "আগের ডাউনলোড শেষ হওয়ার অপেক্ষা করো।"
        )
        return

    status = bot.reply_to(
        message,
        "🔎 ভিডিওর তথ্য সংগ্রহ হচ্ছে..."
    )

    try:

        info = get_info(url)

        if not info:
            raise Exception("ভিডিওর তথ্য পাওয়া যায়নি।")

        title = info.get("title", "Unknown")
        duration = info.get("duration") or 0
        formats = info.get("formats", [])

        available_heights = sorted({
            f.get("height")
            for f in formats
            if f.get("height")
            and f.get("height") <= MAX_HEIGHT
            and f.get("vcodec") != "none"
        })

        if not available_heights:
            raise Exception("কোনো ভিডিও কোয়ালিটি পাওয়া যায়নি।")

        pending_jobs[user_id] = {
            "url": url,
            "title": title,
            "chat_id": message.chat.id,
            "message_id": status.message_id,
            "duration": duration,
            "heights": available_heights
        }

        minutes = int(duration // 60)
        seconds = int(duration % 60)

        text = (
            "🎬 VIDEO INFORMATION\n\n"
            f"📌 Title: {title[:150]}\n"
            f"⏱ Duration: {minutes}:{seconds:02d}\n"
            f"📺 Available: {', '.join(map(str, available_heights))}p\n\n"
            "👇 Select your download quality:"
        )

        bot.edit_message_text(
            text,
            message.chat.id,
            status.message_id,
            reply_markup=quality_keyboard(user_id)
        )

    except Exception as error:

        logger.exception("Information error")

        bot.edit_message_text(
            f"❌ ভিডিওর তথ্য পাওয়া যায়নি:\n{str(error)[:250]}",
            message.chat.id,
            status.message_id
        )


# ==========================================
# 11. DOWNLOAD FUNCTION
# ==========================================

def download_media(url, folder, mode, quality):

    output = str(folder / "media.%(ext)s")

    options = {
        "outtmpl": output,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 5,
        "fragment_retries": 5,
        "continuedl": True,
        "overwrites": True,
        "cachedir": False,
        "max_filesize": MAX_SIZE,
        "ignoreerrors": False
    }

    if mode == "video":

        options.update({
            "format": (
                f"bestvideo[height<={quality}]"
                f"+bestaudio/"
                f"best[height<={quality}]"
            ),
            "merge_output_format": "mp4"
        })

    elif mode == "audio":

        options.update({
            "format": "bestaudio/best",
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192"
                }
            ]
        })

    with yt_dlp.YoutubeDL(options) as ydl:
        ydl.download([url])

    files = get_files(folder)

    if not files:
        raise Exception("ডাউনলোড ফাইল পাওয়া যায়নি!")

    filename = max(
        files,
        key=lambda f: f.stat().st_size
    )

    size = filename.stat().st_size

    if size <= 0:
        raise Exception("Empty file!")

    if size > MAX_SIZE:
        raise Exception("ফাইল 2 GB-এর বেশি!")

    return filename, size


# ==========================================
# 12. CALLBACK HANDLER
# ==========================================

@bot.callback_query_handler(
    func=lambda call: call.data.startswith(("video|", "audio|"))
)
def download_callback(call):

    try:

        mode, owner, quality = call.data.split("|")

        owner = int(owner)
        quality = int(quality)

        user_id = call.from_user.id

        if user_id != owner:
            bot.answer_callback_query(
                call.id,
                "এটি অন্য ব্যবহারকারীর মেনু।",
                show_alert=True
            )
            return

        job = pending_jobs.get(user_id)

        if not job:
            bot.answer_callback_query(
                call.id,
                "এই মেনুর মেয়াদ শেষ হয়েছে।",
                show_alert=True
            )
            return

        if mode == "video":

            if quality not in job["heights"]:
                bot.answer_callback_query(
                    call.id,
                    "এই কোয়ালিটি উপলভ্য নয়।",
                    show_alert=True
                )
                return

        lock = get_lock(user_id)

        if not lock.acquire(blocking=False):

            bot.answer_callback_query(
                call.id,
                "আগের ডাউনলোড চলছে।"
            )
            return

        bot.answer_callback_query(
            call.id,
            "ডাউনলোড শুরু হচ্ছে..."
        )

        threading.Thread(
            target=process_download,
            args=(user_id, job.copy(), mode, quality, lock),
            daemon=True
        ).start()

    except Exception:

        logger.exception("Callback error")

        bot.answer_callback_query(
            call.id,
            "কাজটি সম্পন্ন করা যায়নি।",
            show_alert=True
        )


# ==========================================
# 13. PROCESS DOWNLOAD
# ==========================================

def process_download(user_id, job, mode, quality, lock):

    chat_id = job["chat_id"]

    folder = None

    try:

        folder = Path(
            tempfile.mkdtemp(
                prefix="download_",
                dir=str(DOWNLOAD_DIR)
            )
        )

        mode_name = "MP4 Video" if mode == "video" else "MP3 Audio"

        quality_name = (
            f"{quality}p" if mode == "video"
            else "192 kbps"
        )

        status = bot.send_message(
            chat_id,
            "⏳ Downloading...\n\n"
            f"Format: {mode_name}\n"
            f"Quality: {quality_name}"
        )

        filename, size = download_media(
            job["url"],
            folder,
            mode,
            quality
        )

        bot.edit_message_text(
            "✅ Download completed!\n"
            f"📦 Size: {format_size(size)}\n"
            "📤 Preparing Telegram upload...",
            chat_id,
            status.message_id
        )

        if size > TELEGRAM_MAX_SIZE:

            bot.send_message(
                chat_id,
                "⚠️ ভিডিও ডাউনলোড সম্পন্ন হয়েছে।\n\n"
                f"ফাইল সাইজ: {format_size(size)}\n\n"
                "কিন্তু Telegram Cloud Bot API-এর "
                "আপলোড সীমার কারণে এই ফাইল পাঠানো যাচ্ছে না। "
                "বড় ফাইল পাঠাতে Local Bot API Server প্রয়োজন।"
            )
            return

        with open(filename, "rb") as media:

            if mode == "video":

                bot.send_video(
                    chat_id,
                    media,
                    caption=(
                        f"🎬 {job['title'][:150]}\n"
                        f"📺 Quality: {quality_name}\n"
                        f"📦 Size: {format_size(size)}"
                    ),
                    supports_streaming=True,
                    timeout=DOWNLOAD_TIMEOUT
                )

            else:

                bot.send_audio(
                    chat_id,
                    media,
                    caption=(
                        f"🎵 {job['title'][:150]}\n"
                        f"📦 Size: {format_size(size)}"
                    ),
                    timeout=DOWNLOAD_TIMEOUT
                )

        bot.delete_message(
            chat_id,
            status.message_id
        )

        logger.info(
            "Download sent successfully: %s",
            user_id
        )

    except Exception as error:

        logger.exception("Download failed")

        bot.send_message(
            chat_id,
            "❌ Download failed!\n\n"
            f"Reason: {str(error)[:400]}"
        )

    finally:

        if folder:
            cleanup(folder)

        pending_jobs.pop(user_id, None)

        lock.release()


# ==========================================
# 14. OTHER TEXT
# ==========================================

@bot.message_handler(content_types=["text"])
def other_messages(message):

    bot.reply_to(
        message,
        "একটি সঠিক YouTube, Facebook অথবা "
        "TikTok ভিডিও লিংক পাঠাও।"
    )


# ==========================================
# 15. MAIN
# ==========================================

def main():

    logger.info("Imran Editz Downloader Started")

    while True:

        try:

            bot.infinity_polling(
                skip_pending=True,
                timeout=30,
                long_polling_timeout=30
            )

        except KeyboardInterrupt:
            break

        except Exception:

            logger.exception("Polling error")

            time.sleep(5)


if __name__ == "__main__":
    main()
