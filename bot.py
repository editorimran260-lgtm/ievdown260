import telebot
import os
import yt_dlp

BOT_TOKEN = os.environ.get('BOT_TOKEN')
bot = telebot.TeleBot(BOT_TOKEN)

@bot.message_handler(commands=['start'])
def start(message):
    bot.reply_to(message, "স্বাগতম ভাই! 🔥\nলিংক পাঠাও, আমি ভিডিও পাঠায়ে দিবো।")

@bot.message_handler(func=lambda m: m.text and 'http' in m.text)
def download(message):
    url = message.text.strip()
    msg = bot.reply_to(message, "ডাউনলোড করতেছি... ⏳")
    filename = None
    try:
        ydl_opts = {
            'format': 'best[height<=720][ext=mp4]/best[ext=mp4]/best',
            'outtmpl': 'video.%(ext)s',
            'max_filesize': 50 * 1024 * 1024,
            'quiet': True,
            'no_warnings': True,
            # ইউটিউবের ব্লক এড়ানোর জন্য
            'extractor_args': {'youtube': {'player_client': ['android', 'web']}},
            'user_agent': 'Mozilla/5.0 (Linux; Android 11) AppleWebKit/537.36',
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)

        size_mb = os.path.getsize(filename) / (1024*1024)
        if size_mb > 50:
            bot.reply_to(message, f"ভিডিওটা {size_mb:.1f} MB, বেশি বড়।\nলিংক থেকে নাও 👇\n\n{url}")
        else:
            with open(filename, 'rb') as video:
                bot.send_video(message.chat.id, video, caption="তোমার ভিডিও রেডি! 🔥")
    except Exception as e:
        # আসল এররটা এখন দেখাবে
        bot.reply_to(message, f"ডাউনলোড ফেইল করছে ভাই।\nএরর: {str(e)[:300]}")
    finally:
        if filename and os.path.exists(filename):
            os.remove(filename)
        try:
            bot.delete_message(message.chat.id, msg.message_id)
        except:
            pass

bot.infinity_polling(skip_pending=True)
