import telebot
import os
import yt_dlp

BOT_TOKEN = os.environ.get('BOT_TOKEN')
bot = telebot.TeleBot(BOT_TOKEN)

@bot.message_handler(commands=['start'])
def start(message):
    bot.reply_to(message, "স্বাগতম ভাই! 🔥\nলিংক পাঠাও, আমি ভিডিও পাঠায়ে দিবো।\nলিমিট: ৫০MB পর্যন্ত।")

@bot.message_handler(func=lambda m: 'http' in m.text)
def download(message):
    url = message.text
    msg = bot.reply_to(message, "ডাউনলোড করতেছি... ⏳")
    try:
        ydl_opts = {
            'format': 'best[filesize<50M]/best',
            'outtmpl': 'video.%(ext)s',
            'max_filesize': 50 * 1024 * 1024,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
        
        size_mb = os.path.getsize(filename) / (1024*1024)
        if size_mb > 50:
            bot.reply_to(message, f"ভিডিওটা {size_mb:.1f} MB, বেশি বড়।\nলিংক থেকে ডাউনলোড করো 👇\n\n{url}")
        else:
            with open(filename, 'rb') as video:
                bot.send_video(message.chat.id, video, caption="তোমার ভিডিও রেডি! 🔥")
        os.remove(filename)
        bot.delete_message(message.chat.id, msg.message_id)
    except:
        bot.reply_to(message, f"৫০MB এর বেশি তাই ফাইল পাঠানো গেল না।\nলিংক থেকে নাও 👇\n\n{url}")

bot.infinity_polling(skip_pending=True)
