import os
import telebot
import requests
import yt_dlp
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

TOKEN = os.environ.get("BOT_TOKEN")
bot = telebot.TeleBot(TOKEN, threaded=True)

# ফ্রি Cobalt সার্ভার লিস্ট - একটা বন্ধ থাকলে আরেকটা চলবে
COBALT_SERVERS = [
    "https://api.cobalt.tools",
    "https://cobalt-api.kwiatekmiki.com",
    "https://co.wuk.sh",
]

# একই লিংক বার বার আসলে আবার বের করবে না, মেমোরি থেকে দিবে - 5000 রিকোয়েস্ট সামলানোর জন্য
CACHE = {}

def get_from_cobalt(video_url):
    for server in COBALT_SERVERS:
        try:
            r = requests.post(
                f"{server}/api/json",
                json={"url": video_url},
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                timeout=15
            )
            data = r.json()
            if data.get("status") in ["redirect", "stream", "success"]:
                return data.get("url"), data.get("filename", "video")
            if data.get("status") == "picker":
                # একাধিক ভিডিও থাকলে প্রথমটা নিবে
                if data.get("picker"):
                    return data["picker"][0].get("url"), "video"
        except:
            continue
    return None, None

def get_from_ytdlp(video_url):
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'skip_download': True,
        'noplaylist': True,
        'format': 'best[ext=mp4]/best',
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(video_url, download=False)
        if 'entries' in info and info['entries']:
            info = info['entries'][0]
        return info.get('url'), info.get('title', 'Video')[:80], info.get('thumbnail')

@bot.message_handler(commands=['start'])
def start(msg):
    bot.reply_to(msg, "লিংক পাঠাও ভাই! 🎬\n\nYouTube / TikTok / FB / Insta\n\nআমি ভিডিও পাঠাবো না, শুধু ডাউনলোড লিংক পাঠাবো। লিংকে ক্লিক করলেই ব্রাউজারে ডাউনলোড হবে।\n\nকোনো সাইজ লিমিট নাই।")

@bot.message_handler(func=lambda m: True)
def handle(msg):
    url = msg.text.strip()
    if "http" not in url:
        bot.reply_to(msg, "সঠিক ভিডিও লিংক পাঠাও ভাই।")
        return

    # ক্যাশে থাকলে সেখান থেকে দিবে
    if url in CACHE:
        direct, title, thumb = CACHE[url]
        send_link(msg, direct, title, thumb)
        return

    status = bot.reply_to(msg, "লিংক বানাচ্ছি... ⏳")

    direct = None
    title = "Video"
    thumb = None

    # ১. প্রথমে yt-dlp দিয়ে ট্রাই করবে (TikTok / FB / Insta এর জন্য বেস্ট)
    try:
        direct, title, thumb = get_from_ytdlp(url)
    except:
        direct = None

    # ২. yt-dlp ফেইল করলে (YouTube ব্লক করলে) Cobalt দিয়ে ট্রাই করবে
    if not direct:
        try:
            c_url, c_name = get_from_cobalt(url)
            if c_url:
                direct = c_url
                title = c_name
        except:
            pass

    try:
        bot.delete_message(msg.chat.id, status.message_id)
    except:
        pass

    if not direct:
        bot.reply_to(msg, "দুঃখিত ভাই, এই লিংকের ডাউনলোড লিংক বানানো গেলো না।\nআরেকটা লিংক দিয়ে ট্রাই করো।")
        return

    # ক্যাশে সেভ করে রাখলাম
    CACHE[url] = (direct, title, thumb)
    # ক্যাশ বেশি বড় হলে পুরানটা ডিলিট করবে
    if len(CACHE) > 500:
        CACHE.pop(list(CACHE.keys())[0])

    send_link(msg, direct, title, thumb)

def send_link(msg, direct, title, thumb):
    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton(text="⬇️ ব্রাউজারে ডাউনলোড করো", url=direct))
    
    caption = f"✅ তোমার ভিডিও রেডি!\n\n🎬 {title}\n\nনিচের বাটনে ক্লিক করলেই ব্রাউজারে ডাউনলোড শুরু হবে।"

    try:
        if thumb:
            bot.send_photo(msg.chat.id, thumb, caption=caption, reply_markup=markup)
        else:
            bot.send_message(msg.chat.id, caption, reply_markup=markup)
    except:
        bot.send_message(msg.chat.id, caption + f"\n\n🔗 লিংক: {direct}")

print("Bot Started - Link Mode Only - No Limit")
bot.infinity_polling()
