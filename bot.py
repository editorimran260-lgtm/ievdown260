
import os
import re
import asyncio
import logging
import tempfile
from pathlib import Path

import telebot
import edge_tts

from telebot import types


# ==========================================
# 1. CONFIGURATION
# ==========================================

BOT_TOKEN = os.getenv("BOT_TOKEN")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN missing! Add it to GitHub Secrets.")

bot = telebot.TeleBot(BOT_TOKEN, threaded=True)

BOT_NAME = "Imran Editz AI Voice"

MAX_TEXT_LENGTH = 10000

DEFAULT_SPEED = "+0%"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)


# ==========================================
# 2. VOICE SETTINGS
# ==========================================

VOICES = {
    "bn_male": {
        "name": "বাংলা Male",
        "voice": "bn-BD-PradeepNeural",
        "language": "bn"
    },

    "bn_female": {
        "name": "বাংলা Female",
        "voice": "bn-BD-NabanitaNeural",
        "language": "bn"
    },

    "en_male": {
        "name": "English Male",
        "voice": "en-US-GuyNeural",
        "language": "en"
    },

    "en_female": {
        "name": "English Female",
        "voice": "en-US-JennyNeural",
        "language": "en"
    }
}


# ==========================================
# 3. USER SETTINGS
# ==========================================

user_settings = {}


def get_settings(user_id):

    if user_id not in user_settings:

        user_settings[user_id] = {
            "voice": "auto",
            "speed": "+0%"
        }

    return user_settings[user_id]


# ==========================================
# 4. LANGUAGE DETECTION
# ==========================================

def detect_language(text):

    bangla_count = len(
        re.findall(r"[\u0980-\u09FF]", text)
    )

    english_count = len(
        re.findall(r"[A-Za-z]", text)
    )

    if bangla_count > english_count:
        return "bn"

    return "en"


def split_text(text):

    """
    বাংলা ও English বাক্য আলাদা করে।
    """

    sentences = re.split(
        r"(?<=[.!?।])\s+",
        text.strip()
    )

    result = []

    for sentence in sentences:

        sentence = sentence.strip()

        if not sentence:
            continue

        language = detect_language(sentence)

        result.append((sentence, language))

    return result


# ==========================================
# 5. VOICE SELECTION
# ==========================================

def select_voice(user_id, language):

    settings = get_settings(user_id)

    selected = settings["voice"]

    if selected == "auto":

        if language == "bn":
            return VOICES["bn_female"]["voice"]

        return VOICES["en_female"]["voice"]

    if selected in VOICES:

        return VOICES[selected]["voice"]

    return VOICES["en_female"]["voice"]


# ==========================================
# 6. SPEED CONVERSION
# ==========================================

def get_speed(value):

    try:

        speed = int(value)

        speed = max(-50, min(50, speed))

        return f"{speed:+d}%"

    except ValueError:

        return "+0%"


# ==========================================
# 7. TEXT TO SPEECH
# ==========================================

async def generate_voice(
    text,
    user_id,
    output_file
):

    settings = get_settings(user_id)

    speed = settings["speed"]

    parts = split_text(text)

    if not parts:
        raise ValueError("No valid text found.")

    audio_files = []

    try:

        for index, (sentence, language) in enumerate(parts):

            voice = select_voice(user_id, language)

            temp_file = (
                Path(tempfile.gettempdir())
                / f"voice_{user_id}_{index}.mp3"
            )

            communicate = edge_tts.Communicate(
                text=sentence,
                voice=voice,
                rate=speed
            )

            await communicate.save(str(temp_file))

            audio_files.append(temp_file)

        # Combine MP3 chunks using ffmpeg
        import subprocess

        list_file = (
            Path(tempfile.gettempdir())
            / f"voice_list_{user_id}.txt"
        )

        with open(list_file, "w", encoding="utf-8") as f:

            for audio in audio_files:

                safe_path = str(audio).replace("'", "'\\''")

                f.write(f"file '{safe_path}'\n")

        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", str(list_file),
                "-c", "copy",
                str(output_file)
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE
        )

        list_file.unlink(missing_ok=True)

    finally:

        for audio in audio_files:

            if audio.exists():
                audio.unlink()


# ==========================================
# 8. START COMMAND
# ==========================================

@bot.message_handler(commands=["start"])
def start(message):

    keyboard = types.InlineKeyboardMarkup()

    keyboard.row(
        types.InlineKeyboardButton(
            "🎙️ Voice Settings",
            callback_data="settings"
        )
    )

    keyboard.row(
        types.InlineKeyboardButton(
            "ℹ️ Help",
            callback_data="help"
        )
    )

    bot.reply_to(
        message,
        (
            "🎙️ Welcome to Imran Editz AI Voice!\n\n"
            "আমি তোমার Text-কে Natural AI Voice-এ "
            "রূপান্তর করে MP3 তৈরি করতে পারি।\n\n"
            "বাংলা অথবা English Text পাঠাও।"
        ),
        reply_markup=keyboard
    )


# ==========================================
# 9. HELP COMMAND
# ==========================================

@bot.message_handler(commands=["help"])
def help_command(message):

    bot.reply_to(
        message,
        (
            "📚 AI Voice Bot Help\n\n"
            "1. আমাকে যেকোনো Text পাঠাও।\n"
            "2. আমি ভাষা শনাক্ত করব।\n"
            "3. AI Voice তৈরি করব।\n"
            "4. MP3 পাঠিয়ে দেব।\n\n"
            "Commands:\n"
            "/start - Start Bot\n"
            "/help - Help\n"
            "/voices - Voice List\n"
            "/speed - Speed Settings\n\n"
            "Maximum text: 10000 characters"
        )
    )


# ==========================================
# 10. VOICE LIST
# ==========================================

@bot.message_handler(commands=["voices"])
def voice_command(message):

    keyboard = types.InlineKeyboardMarkup()

    keyboard.row(
        types.InlineKeyboardButton(
            "🇧🇩 বাংলা Male",
            callback_data="voice_bn_male"
        ),
        types.InlineKeyboardButton(
            "🇧🇩 বাংলা Female",
            callback_data="voice_bn_female"
        )
    )

    keyboard.row(
        types.InlineKeyboardButton(
            "🇺🇸 English Male",
            callback_data="voice_en_male"
        ),
        types.InlineKeyboardButton(
            "🇺🇸 English Female",
            callback_data="voice_en_female"
        )
    )

    keyboard.row(
        types.InlineKeyboardButton(
            "🤖 Auto Detect",
            callback_data="voice_auto"
        )
    )

    bot.reply_to(
        message,
        "🎙️ Select Your AI Voice:",
        reply_markup=keyboard
    )


# ==========================================
# 11. SPEED COMMAND
# ==========================================

@bot.message_handler(commands=["speed"])
def speed_command(message):

    keyboard = types.InlineKeyboardMarkup()

    speeds = [
        ("Slow -20%", "-20"),
        ("Normal 0%", "0"),
        ("Fast +20%", "20")
    ]

    for name, value in speeds:

        keyboard.add(
            types.InlineKeyboardButton(
                name,
                callback_data=f"speed_{value}"
            )
        )

    bot.reply_to(
        message,
        "⚡ Select Voice Speed:",
        reply_markup=keyboard
    )


# ==========================================
# 12. CALLBACK HANDLER
# ==========================================

@bot.callback_query_handler(func=lambda call: True)
def callback_handler(call):

    user_id = call.from_user.id

    settings = get_settings(user_id)

    data = call.data

    if data == "settings":

        bot.answer_callback_query(call.id)

        bot.send_message(
            call.message.chat.id,
            "🎙️ Voice: /voices\n⚡ Speed: /speed"
        )

        return

    if data == "help":

        bot.answer_callback_query(call.id)

        bot.send_message(
            call.message.chat.id,
            "টেক্সট পাঠাও, আমি MP3 তৈরি করে দেব।"
        )

        return

    if data.startswith("voice_"):

        selected = data.replace("voice_", "")

        if selected == "auto" or selected in VOICES:

            settings["voice"] = selected

            bot.answer_callback_query(
                call.id,
                "Voice updated successfully!"
            )

            bot.send_message(
                call.message.chat.id,
                f"🎙️ Selected Voice: {selected}"
            )

        return

    if data.startswith("speed_"):

        speed = data.replace("speed_", "")

        settings["speed"] = get_speed(speed)

        bot.answer_callback_query(
            call.id,
            "Speed updated!"
        )

        bot.send_message(
            call.message.chat.id,
            f"⚡ New Speed: {settings['speed']}"
        )


# ==========================================
# 13. TEXT HANDLER
# ==========================================

@bot.message_handler(
    content_types=["text"],
    func=lambda message: not message.text.startswith("/")
)
def text_handler(message):

    user_id = message.from_user.id

    text = message.text.strip()

    if not text:
        return

    if len(text) > MAX_TEXT_LENGTH:

        bot.reply_to(
            message,
            f"❌ Maximum {MAX_TEXT_LENGTH} characters allowed."
        )

        return

    status = bot.reply_to(
        message,
        "⏳ AI Voice তৈরি হচ্ছে...\nPlease wait."
    )

    try:

        with tempfile.TemporaryDirectory() as temp_dir:

            output_file = Path(temp_dir) / "imran_ai_voice.mp3"

            asyncio.run(
                generate_voice(
                    text,
                    user_id,
                    output_file
                )
            )

            with open(output_file, "rb") as audio:

                bot.send_audio(
                    message.chat.id,
                    audio,
                    title="Imran Editz AI Voice",
                    performer="Imran Editz",
                    reply_to_message_id=message.message_id,
                    timeout=120
                )

        bot.delete_message(
            message.chat.id,
            status.message_id
        )

    except Exception as error:

        logging.exception("TTS generation failed")

        bot.edit_message_text(
            (
                "❌ Voice তৈরি করা যায়নি।\n\n"
                "সম্ভাব্য কারণ:\n"
                "• Internet connection সমস্যা\n"
                "• Voice service unavailable\n"
                "• FFmpeg পাওয়া যায়নি\n\n"
                "Error: " + str(error)[:300]
            ),
            message.chat.id,
            status.message_id
        )


# ==========================================
# 14. BOT RUN
# ==========================================

if __name__ == "__main__":

    logging.info("%s started!", BOT_NAME)

    print("=" * 40)
    print(" IMRAN EDITZ AI VOICE BOT ")
    print("=" * 40)

    bot.infinity_polling(
        skip_pending=True,
        timeout=30,
        long_polling_timeout=30
    )
