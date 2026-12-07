import os
import time
import random
import threading
import urllib.parse
import requests
from flask import Flask
import telebot
from telebot import types

BOT_TOKEN = os.environ.get("BOT_TOKEN")
bot = telebot.TeleBot(BOT_TOKEN)

chat_histories = {}
users_db = {}
admin_sessions = set()
broadcast_wait = set()

SYSTEM_PROMPT = (
    "Sen foydalanuvchilarga yordam beruvchi aqlli, samimiy va bilimdon AI yordamchisan. "
    "Barcha savollarga faqat o'zbek tilida (lotin alifbosida), aniq, tushunarli va ravon javob ber."
)

app = Flask(__name__)

@app.route('/')
def home():
    return "AI Assistant Bot 24/7 online ishlayapti!"

def run_web():
    port = int(os.environ.get("PORT", 80))
    app.run(host="0.0.0.0", port=port)

def register_user(message):
    user = message.from_user
    if user.id not in users_db:
        users_db[user.id] = {
            "name": user.first_name or "Noma'lum",
            "username": f"@{user.username}" if user.username else "Yo'q"
        }

def get_admin_keyboard():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    btn1 = types.KeyboardButton("📊 Statistika")
    btn2 = types.KeyboardButton("👥 Foydalanuvchilar")
    btn3 = types.KeyboardButton("📢 Xabar tarqatish")
    btn4 = types.KeyboardButton("❌ Panelni yopish")
    markup.add(btn1, btn2, btn3, btn4)
    return markup

def ask_free_ai(messages, user_text):
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    }
    host = "text." + "pollinations.ai"
    last_error = ""
    
    # 1-usul: Asosiy POST endpointi (2 marta urinish bilan)
    post_url = f"https://{host}/openai"
    for model_name in ["openai", "openai-fast", "llama", "mistral"]:
        try:
            payload = {
                "model": model_name,
                "messages": messages,
                "seed": random.randint(1, 999999),
                "private": True
            }
            resp = requests.post(post_url, json=payload, headers=headers, timeout=25)
            if resp.status_code == 200:
                data = resp.json()
                reply = data.get("choices", [{}])[0].get("message", {}).get("content")
                if reply and "rate limit" not in reply.lower():
                    return reply, None
            else:
                last_error = f"POST {resp.status_code}"
                time.sleep(1.5)
        except Exception as e:
            last_error = str(e)[:50]
            time.sleep(1.5)
            continue

    # 2-usul: Zaxira GET endpointi (URL buzilmasligi uchun tozalangan matn bilan)
    clean_text = user_text.replace("\n", " ").replace("/", " ").strip()
    short_prompt = f"O'zbek tilida javob ber: {clean_text}"
    encoded_prompt = urllib.parse.quote(short_prompt, safe="")
    
    for model_name in ["openai", "llama"]:
        try:
            seed = random.randint(1, 999999)
            get_url = f"https://{host}/{encoded_prompt}?model={model_name}&seed={seed}"
            resp = requests.get(get_url, headers=headers, timeout=25)
            if resp.status_code == 200 and resp.text.strip():
                return resp.text.strip(), None
            else:
                last_error = f"GET {resp.status_code}"
        except Exception as e:
            last_error = str(e)[:50]
            continue

    return None, last_error

@bot.message_handler(commands=['start'])
def send_welcome(message):
    register_user(message)
    chat_histories[message.chat.id] = []
    bot.reply_to(
        message,
        "Assalomu alaykum! Men sizning shaxsiy AI yordamchingizman.\n\n"
        "Menga istalgan savolingizni yozing — suhbat davomida oldingi gaplarimizni ham eslab qolaman.\n"
        "Xotirani tozalash uchun /clear buyrug'ini bosing."
    )

@bot.message_handler(commands=['clear'])
def clear_history(message):
    chat_histories[message.chat.id] = []
    bot.reply_to(message, "🧹 Suhbat xotirasi tozalandi!")

@bot.message_handler(func=lambda message: True)
def handle_all_messages(message):
    register_user(message)
    chat_id = message.chat.id
    user_id = message.from_user.id
    text = message.text or ""

    if text.strip() == "Aliboss":
        admin_sessions.add(user_id)
        bot.send_message(
            chat_id,
            "👑 Admin panelga xush kelibsiz! Kerakli bo'limni tanlang:",
            reply_markup=get_admin_keyboard()
        )
        return

    if user_id in admin_sessions:
        if text == "❌ Panelni yopish":
            admin_sessions.remove(user_id)
            broadcast_wait.discard(user_id)
            bot.send_message(
                chat_id,
                "Admin panel yopildi. Oddiy AI rejimidasiz.",
                reply_markup=types.ReplyKeyboardRemove()
            )
            return

        elif text == "📊 Statistika":
            bot.send_message(
                chat_id,
                f"📊 **Bot statistikasi:**\n\n"
                f"👤 Jami foydalanuvchilar: {len(users_db)} ta\n"
                f"💬 Faol suhbatlar: {len(chat_histories)} ta",
                parse_mode="Markdown"
            )
            return

        elif text == "👥 Foydalanuvchilar":
            if not users_db:
                bot.send_message(chat_id, "Hozircha foydalanuvchilar yo'q.")
                return
            user_list = "👥 **Foydalanuvchilar ro'yxati:**\n\n"
            for idx, (uid, info) in enumerate(list(users_db.items())[-30:], 1):
                user_list += f"{idx}. {info['name']} ({info['username']}) — ID: `{uid}`\n"
            bot.send_message(chat_id, user_list, parse_mode="Markdown")
            return

        elif text == "📢 Xabar tarqatish":
            broadcast_wait.add(user_id)
            bot.send_message(chat_id, "✍️ Barcha foydalanuvchilarga yuboriladigan xabar matnini yozing:")
            return

        elif user_id in broadcast_wait:
            broadcast_wait.remove(user_id)
            sent_count = 0
            for uid in list(users_db.keys()):
                try:
                    bot.send_message(uid, f"📢 **Admin xabari:**\n\n{text}", parse_mode="Markdown")
                    sent_count += 1
                except Exception:
                    pass
            bot.send_message(chat_id, f"✅ Xabar {sent_count} ta foydalanuvchiga yuborildi!")
            return

    if not text:
        bot.reply_to(message, "Iltimos, menga matn ko'rinishida savol yozing.")
        return

    bot.send_chat_action(chat_id, 'typing')

    if chat_id not in chat_histories:
        chat_histories[chat_id] = []

    chat_histories[chat_id].append({"role": "user", "content": text})

    if len(chat_histories[chat_id]) > 8:
        chat_histories[chat_id] = chat_histories[chat_id][-8:]

    messages_to_send = [{"role": "system", "content": SYSTEM_PROMPT}] + chat_histories[chat_id]

    ai_reply, err = ask_free_ai(messages_to_send, text)

    if ai_reply:
        chat_histories[chat_id].append({"role": "assistant", "content": ai_reply})
        for i in range(0, len(ai_reply), 4000):
            bot.reply_to(message, ai_reply[i:i+4000])
    else:
        chat_histories[chat_id].pop()
        bot.reply_to(message, f"⚠️ Xatolik: {err}")

if __name__ == "__main__":
    threading.Thread(target=run_web, daemon=True).start()
    while True:
        try:
            bot.polling(none_stop=True, interval=0, timeout=20)
        except Exception as e:
            print(f"Qayta ulanish: {e}")
            time.sleep(5)
