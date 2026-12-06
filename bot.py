
import telebot
import os
import yt_dlp
import glob
import uuid

BOT_TOKEN = os.environ.get('BOT_TOKEN')
bot = telebot.TeleBot(BOT_TOKEN)

DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

@bot.message_handler(commands=['start'])
def start(message):
    bot.reply_to(
        message,
        "স্বাগতম ভাই! 🔥\n\n"
        "যেকোনো সমর্থিত ভিডিও লিংক পাঠাও।\n"
        "আমি ডাউনলোড করে তোমাকে ভিডিও পাঠিয়ে দেব।"
    )

@bot.message_handler(
    func=lambda m: m.text and m.text.strip().startswith(('http://', 'https://'))
)
def download(message):
    url = message.text.strip()
    msg = bot.reply_to(message, "ভিডিও ডাউনলোড হচ্ছে... ⏳")

    filename = None
    prefix = str(uuid.uuid4())

    try:
        ydl_opts = {
            'format': 'best[height<=720][ext=mp4]/best[ext=mp4]/best',
            'outtmpl': f'{DOWNLOAD_DIR}/{prefix}.%(ext)s',
            'max_filesize': 50 * 1024 * 1024,
            'quiet': True,
            'no_warnings': True,
            'noplaylist': True,
            'merge_output_format': 'mp4',
            'socket_timeout': 30,
            'retries': 3,
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)

        # মার্জ করা হলে MP4 ফাইল খুঁজে নেওয়া
        if not os.path.exists(filename):
            mp4_file = filename.rsplit('.', 1)[0] + '.mp4'
            if os.path.exists(mp4_file):
                filename = mp4_file

        if not os.path.exists(filename):
            raise Exception("ভিডিও ফাইল পাওয়া যায়নি!")

        size = os.path.getsize(filename)

        if size > 50 * 1024 * 1024:
            bot.reply_to(message, "ভিডিওটি ৫০ MB-এর বেশি। অন্য কোয়ালিটি চেষ্টা করো।")
        else:
            with open(filename, 'rb') as video:
                bot.send_video(
                    message.chat.id,
                    video,
                    caption="তোমার ভিডিও রেডি! 🔥"
                )

    except Exception as e:
        bot.reply_to(
            message,
            f"ডাউনলোড ফেইল করেছে!\nকারণ: {str(e)[:300]}"
        )

    finally:
        for file in glob.glob(f'{DOWNLOAD_DIR}/{prefix}.*'):
            try:
                os.remove(file)
            except OSError:
                pass

        try:
            bot.delete_message(message.chat.id, msg.message_id)
        except Exception:
            pass


print("Bot is running...")
bot.infinity_polling(skip_pending=True)
