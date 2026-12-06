
import os
import re
import glob
import uuid
import time
import shutil
import logging
import tempfile
import threading

import telebot
import yt_dlp

from pathlib import Path
from urllib.parse import urlparse


# ==========================================
# 1. CONFIGURATION
# ==========================================

BOT_TOKEN = os.environ.get("BOT_TOKEN")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable missing!")

bot = telebot.TeleBot(
    BOT_TOKEN,
    threaded=True,
    num_threads=4
)

DOWNLOAD_DIR = Path("downloads")

DOWNLOAD_DIR.mkdir(
    parents=True,
    exist_ok=True
)

# Telegram upload safety limit
MAX_SIZE = 49 * 1024 * 1024

MAX_HEIGHT = 720

DOWNLOAD_TIMEOUT = 180

MAX_RETRIES = 5


# ==========================================
# 2. LOGGING
# ==========================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

logger = logging.getLogger("VideoBot")


# ==========================================
# 3. USER LOCKS
# ==========================================

user_locks = {}
lock_manager = threading.Lock()


def get_user_lock(user_id):

    with lock_manager:

        if user_id not in user_locks:
            user_locks[user_id] = threading.Lock()

        return user_locks[user_id]


# ==========================================
# 4. URL VALIDATION
# ==========================================

def valid_url(url):

    try:

        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            return False

        if not parsed.netloc:
            return False

        return True

    except Exception:
        return False


# ==========================================
# 5. FILE CLEANUP
# ==========================================

def cleanup(folder):

    try:

        if folder and os.path.exists(folder):
            shutil.rmtree(folder, ignore_errors=True)

    except Exception:

        logger.exception("Cleanup failed")


# ==========================================
# 6. FORMAT SIZE
# ==========================================

def format_size(size):

    return f"{size / (1024 * 1024):.2f} MB"


# ==========================================
# 7. GET VIDEO FORMATS
# ==========================================

def get_video_formats(url):

    options = {

        "quiet": True,
        "no_warnings": True,

        "noplaylist": True,

        "socket_timeout": 30,

        "retries": 3,

        "fragment_retries": 3,

        "cachedir": False,

        "skip_download": True,
    }

    with yt_dlp.YoutubeDL(options) as ydl:

        info = ydl.extract_info(
            url,
            download=False
        )

    if not info:
        raise Exception("ভিডিওর তথ্য পাওয়া যায়নি!")

    formats = info.get("formats", [])

    candidates = []

    for item in formats:

        video_codec = item.get("vcodec", "none")
        audio_codec = item.get("acodec", "none")

        # Separate video/audio streams বাদ
        if video_codec == "none":
            continue

        if audio_codec == "none":
            continue

        format_id = item.get("format_id")

        if not format_id:
            continue

        height = item.get("height") or 0

        if height > MAX_HEIGHT:
            continue

        file_size = (
            item.get("filesize")
            or item.get("filesize_approx")
        )

        # জানা সাইজ 49 MB-এর বেশি হলে বাদ
        if file_size and file_size > MAX_SIZE:
            continue

        candidates.append(item)

    # MP4 এবং ভালো রেজোলিউশন অগ্রাধিকার
    candidates.sort(
        key=lambda x: (
            x.get("height") or 0,
            x.get("ext") == "mp4",
            x.get("filesize") or
            x.get("filesize_approx") or 0
        ),
        reverse=True
    )

    if not candidates:

        raise Exception(
            "৫০ MB-এর মধ্যে উপযুক্ত ভিডিও ফরম্যাট পাওয়া যায়নি।"
        )

    return candidates


# ==========================================
# 8. DOWNLOAD VIDEO
# ==========================================

def download_video(url, folder):

    candidates = get_video_formats(url)

    last_error = None

    # প্রতিটি ফরম্যাট পরীক্ষা
    for attempt, item in enumerate(
        candidates[:MAX_RETRIES],
        start=1
    ):

        format_id = item["format_id"]

        logger.info(
            "Trying format %s | Height %s",
            format_id,
            item.get("height")
        )

        # আগের attempt-এর ফাইল পরিষ্কার
        for old_file in folder.glob("*"):

            if old_file.is_file():

                try:
                    old_file.unlink()
                except OSError:
                    pass

        options = {

            "format": format_id,

            "outtmpl": str(
                folder / "video.%(ext)s"
            ),

            "quiet": True,

            "no_warnings": True,

            "noplaylist": True,

            "socket_timeout": 30,

            "retries": 3,

            "fragment_retries": 3,

            "overwrites": True,

            "continuedl": False,

            "cachedir": False,

            "nopart": True,

            "ignoreerrors": False,

            "no_color": True,
        }

        try:

            with yt_dlp.YoutubeDL(options) as ydl:

                ydl.download([url])

            files = [

                f for f in folder.glob("*")

                if f.is_file()

                and not f.name.endswith(
                    (".part", ".ytdl")
                )
            ]

            if not files:

                raise Exception(
                    "ডাউনলোড করা ফাইল পাওয়া যায়নি!"
                )

            filename = max(
                files,
                key=lambda f: f.stat().st_size
            )

            actual_size = filename.stat().st_size

            if actual_size <= 0:

                raise Exception(
                    "ভিডিও ফাইল খালি!"
                )

            logger.info(
                "Downloaded size: %s",
                format_size(actual_size)
            )

            if actual_size <= MAX_SIZE:

                return filename, actual_size

            logger.warning(
                "File too large: %s",
                format_size(actual_size)
            )

            last_error = Exception(
                "ফাইল ৪৯ MB-এর বেশি!"
            )

        except Exception as error:

            last_error = error

            logger.warning(
                "Attempt %s failed: %s",
                attempt,
                str(error)[:300]
            )

    raise Exception(
        "ছোট ভিডিও ফরম্যাট পাওয়া যায়নি। "
        + str(last_error)[:250]
    )


# ==========================================
# 9. START COMMAND
# ==========================================

@bot.message_handler(commands=["start"])
def start(message):

    text = (
        "স্বাগতম! 🔥\n\n"
        "আমার কাছে ভিডিও লিংক পাঠাও।\n\n"
        "আমি সমর্থিত লিংক থেকে ভিডিও ডাউনলোড "
        "করে পাঠানোর চেষ্টা করব।\n\n"
        "সর্বোচ্চ আপলোড সাইজ: 49 MB"
    )

    bot.reply_to(
        message,
        text
    )


# ==========================================
# 10. HELP COMMAND
# ==========================================

@bot.message_handler(commands=["help"])
def help_command(message):

    bot.reply_to(
        message,
        "ভিডিও ডাউনলোড করতে একটি সমর্থিত "
        "ভিডিও লিংক পাঠাও।\n\n"
        "সর্বোচ্চ রেজোলিউশন: 720p\n"
        "সর্বোচ্চ ফাইল সাইজ: 49 MB"
    )


# ==========================================
# 11. DOWNLOAD HANDLER
# ==========================================

@bot.message_handler(
    func=lambda message: (
        bool(message.text)
        and message.text.strip().startswith(
            ("http://", "https://")
        )
    )
)
def download_handler(message):

    user_id = message.from_user.id

    lock = get_user_lock(user_id)

    if not lock.acquire(blocking=False):

        bot.reply_to(
            message,
            "তোমার আগের ডাউনলোডটি চলছে। "
            "সেটি শেষ হলে আবার চেষ্টা করো।"
        )

        return

    status = None

    temp_folder = None

    try:

        url = message.text.strip()

        if not valid_url(url):

            bot.reply_to(
                message,
                "সঠিক লিংক পাঠাও!"
            )

            return

        status = bot.reply_to(
            message,
            "ভিডিওর তথ্য যাচাই হচ্ছে... 🔎"
        )

        # আলাদা Temporary Folder
        temp_folder = Path(
            tempfile.mkdtemp(
                prefix="video_",
                dir=str(DOWNLOAD_DIR)
            )
        )

        # ডাউনলোড
        bot.edit_message_text(
            "ভিডিও ডাউনলোড হচ্ছে... ⏳",
            message.chat.id,
            status.message_id
        )

        filename, size = download_video(
            url,
            temp_folder
        )

        # সাইজ পুনরায় যাচাই
        if size > MAX_SIZE:

            raise Exception(
                "ভিডিওর সাইজ আপলোড সীমার বেশি!"
            )

        bot.edit_message_text(
            "ভিডিও প্রস্তুত! Telegram-এ পাঠানো হচ্ছে... 🚀",
            message.chat.id,
            status.message_id
        )

        # ভিডিও পাঠানো
        with open(filename, "rb") as video:

            bot.send_video(
                chat_id=message.chat.id,
                video=video,
                caption=(
                    "তোমার ভিডিও রেডি! 🔥\n\n"
                    f"ফাইল সাইজ: {format_size(size)}"
                ),
                supports_streaming=True,
                timeout=DOWNLOAD_TIMEOUT
            )

        logger.info(
            "Video sent successfully to user %s",
            user_id
        )

    except Exception as error:

        logger.exception(
            "Video processing failed"
        )

        try:

            bot.reply_to(
                message,
                "ভিডিও পাঠানো যায়নি! ❌\n\n"
                f"কারণ: {str(error)[:350]}"
            )

        except Exception:

            logger.exception(
                "Could not send error message"
            )

    finally:

        # Temporary files delete
        if temp_folder:

            cleanup(temp_folder)

        # Status message delete
        if status:

            try:

                bot.delete_message(
                    message.chat.id,
                    status.message_id
                )

            except Exception:
                pass

        lock.release()


# ==========================================
# 12. OTHER TEXT HANDLER
# ==========================================

@bot.message_handler(
    content_types=["text"]
)
def other_messages(message):

    bot.reply_to(
        message,
        "একটি ভিডিও লিংক পাঠাও। "
        "ডাউনলোড করতে /start ব্যবহার করো।"
    )


# ==========================================
# 13. BOT START
# ==========================================

def main():

    logger.info(
        "Video Downloader Bot is starting..."
    )

    while True:

        try:

            bot.infinity_polling(
                skip_pending=True,
                timeout=30,
                long_polling_timeout=30
            )

        except Exception:

            logger.exception(
                "Polling connection failed"
            )

            time.sleep(5)


if __name__ == "__main__":

    main()
