
import telebot
import os
import yt_dlp
import glob
import uuid
import logging

BOT_TOKEN = os.environ.get('BOT_TOKEN')

bot = telebot.TeleBot(BOT_TOKEN)

DOWNLOAD_DIR = "downloads"
MAX_SIZE = 50 * 1024 * 1024

os.makedirs(DOWNLOAD_DIR, exist_ok=True)

logging.basicConfig(level=logging.INFO)


@bot.message_handler(commands=['start'])
def start(message):
    bot.reply_to(
        message,
        "স্বাগতম! 🔥\n\n"
        "যেকোনো সমর্থিত ভিডিও লিংক পাঠাও।\n"
        "আমি ভিডিও ডাউনলোড করে পাঠিয়ে দেব।"
    )


@bot.message_handler(
    func=lambda m: m.text and
    m.text.strip().startswith(('http://', 'https://'))
)
def download(message):

    url = message.text.strip()

    msg = bot.reply_to(
        message,
        "ভিডিও ডাউনলোড হচ্ছে... ⏳"
    )

    prefix = str(uuid.uuid4())

    try:

        ydl_opts = {
            'format': 'best[height<=720]/best',

            'outtmpl': os.path.join(
                DOWNLOAD_DIR,
                prefix + '.%(ext)s'
            ),

            'quiet': True,
            'no_warnings': True,
            'noplaylist': True,

            'socket_timeout': 30,
            'retries': 3,
            'fragment_retries': 3,

            'overwrites': True,
        }

        # ভিডিও ডাউনলোড
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:

            info = ydl.extract_info(
                url,
                download=True
            )

            filename = ydl.prepare_filename(info)

        # ডাউনলোড করা ফাইল খুঁজে বের করা
        files = glob.glob(
            os.path.join(
                DOWNLOAD_DIR,
                prefix + '.*'
            )
        )

        files = [
            f for f in files
            if os.path.isfile(f)
            and not f.endswith(('.part', '.ytdl'))
        ]

        if not files:
            raise Exception("ডাউনলোড করা ভিডিও পাওয়া যায়নি!")

        # প্রকৃত ভিডিও ফাইল নির্বাচন
        filename = max(
            files,
            key=os.path.getsize
        )

        # প্রকৃত ফাইল সাইজ
        size = os.path.getsize(filename)

        if size == 0:
            raise Exception("ভিডিও ফাইল খালি!")

        if size > MAX_SIZE:

            bot.reply_to(
                message,
                f"ভিডিওটি ৫০ MB-এর বেশি!\n"
                f"ফাইল সাইজ: {size / (1024*1024):.2f} MB"
            )

        else:

            bot.edit_message_text(
                "ভিডিও প্রস্তুত! পাঠানো হচ্ছে... 🚀",
                message.chat.id,
                msg.message_id
            )

            with open(filename, 'rb') as video:

                bot.send_video(
                    message.chat.id,
                    video,
                    caption="তোমার ভিডিও রেডি! 🔥",
                    supports_streaming=True,
                    timeout=120
                )

    except Exception as e:

        logging.exception("Download error")

        bot.reply_to(
            message,
            "ডাউনলোড ব্যর্থ হয়েছে! ❌\n\n"
            f"কারণ: {str(e)[:500]}"
        )

    finally:

        for file in glob.glob(
            os.path.join(DOWNLOAD_DIR, prefix + '.*')
        ):
            try:
                os.remove(file)
            except OSError:
                pass

        try:
            bot.delete_message(
                message.chat.id,
                msg.message_id
            )
        except Exception:
            pass


print("Bot is running...")

bot.infinity_polling(
    skip_pending=True,
    timeout=30,
    long_polling_timeout=30
)
