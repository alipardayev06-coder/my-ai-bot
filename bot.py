import os
import time
import threading
from flask import Flask
import telebot
from telebot import types
from google import genai
from google.genai import types as genai_types

# Server sozlamalaridan kalitlarni olish
BOT_TOKEN = os.environ.get("BOT_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

bot = telebot.TeleBot(BOT_TOKEN)
client = genai.Client(api_key=GEMINI_API_KEY)

# Xotira va foydalanuvchilar bazasi
chat_histories = {}      # Har bir foydalanuvchi uchun suhbat xotirasi
users_db = {}            # Foydalanuvchilar ro'yxati: {user_id: {"name": ..., "username": ...}}
admin_sessions = set()   # Admin rejimiga kirganlar ID si
broadcast_wait = set()   # Xabar tarqatishni kutayotgan adminlar

# AI uchun asosiy ko'rsatma (Faqat o'zbek tilida aqlli javob berish)
SYSTEM_PROMPT = (
    "Sen foydalanuvchilarga yordam beruvchi aqlli, samimiy va bilimdon AI yordamchisan. "
    "Barcha savollarga faqat o'zbek tilida (lotin alifbosida), aniq, tushunarli va ravon javob ber. "
    "Agar foydalanuvchi boshqa tilda matn tarjima qilishni so'rasa, yordam ber, lekin tushuntirishni o'zbek tilida olib bor."
)

# 24/7 ishlashi uchun Flask veb-serveri
app = Flask(__name__)

@app.route('/')
def home():
    return "AI Assistant Bot 24/7 online ishlayapti!"

def run_web():
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)

# Foydalanuvchini ro'yxatga olish funksiyasi
def register_user(message):
    user = message.from_user
    if user.id not in users_db:
        users_db[user.id] = {
            "name": user.first_name or "Noma'lum",
            "username": f"@{user.username}" if user.username else "Yo'q"
        }

# Pastki admin tugmalarini yaratish
def get_admin_keyboard():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    btn1 = types.KeyboardButton("📊 Statistika")
    btn2 = types.KeyboardButton("👥 Foydalanuvchilar")
    btn3 = types.KeyboardButton("📢 Xabar tarqatish")
    btn4 = types.KeyboardButton("❌ Panelni yopish")
    markup.add(btn1, btn2, btn3, btn4)
    return markup

# /start buyrug'i
@bot.message_handler(commands=['start'])
def send_welcome(message):
    register_user(message)
    chat_histories[message.chat.id] = []
    bot.reply_to(
        message,
        "Assalomu alaykum! Men sizning shaxsiy AI yordamchingizman.\n\n"
        "Menga istalgan savolingizni yozing — men suhbat davomida oldingi gaplarimizni ham eslab qolaman.\n"
        "Suhbat xotirasini tozalash uchun /clear buyrug'ini bosing."
    )

# /clear buyrug'i (xotirani tozalash)
@bot.message_handler(commands=['clear'])
def clear_history(message):
    chat_histories[message.chat.id] = []
    bot.reply_to(message, "🧹 Suhbat xotirasi tozalandi! Yangi mavzuda gaplashishimiz mumkin.")

# Asosiy xabarlarni qayta ishlash
@bot.message_handler(func=lambda message: True)
def handle_all_messages(message):
    register_user(message)
    chat_id = message.chat.id
    user_id = message.from_user.id
    text = message.text or ""

    # 1. Admin panelga kirish (Maxfiy so'z: Aliboss)
    if text.strip() == "Aliboss":
        admin_sessions.add(user_id)
        bot.send_message(
            chat_id,
            "👑 Admin panelga xush kelibsiz! Kerakli bo'limni pastdan tanlang:",
            reply_markup=get_admin_keyboard()
        )
        return

    # 2. Admin panel tugmalari bilan ishlash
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
            total_users = len(users_db)
            active_chats = len(chat_histories)
            bot.send_message(
                chat_id,
                f"📊 **Bot statistikasi:**\n\n"
                f"👤 Jami foydalanuvchilar: {total_users} ta\n"
                f"💬 Faol suhbatlar: {active_chats} ta",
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
            bot.send_message(chat_id, f"✅ Xabar {sent_count} ta foydalanuvchiga muvaffaqiyatli yuborildi!")
            return

    # 3. Oddiy AI suhbati (Suhbat xotirasi bilan)
    if not text:
        bot.reply_to(message, "Iltimos, menga matn ko'rinishida savol yozing.")
        return

    try:
        bot.send_chat_action(chat_id, 'typing')

        # Foydalanuvchi xotirasini tekshirish
        if chat_id not in chat_histories:
            chat_histories[chat_id] = []

        # Yangi xabarni xotiraga qo'shish
        chat_histories[chat_id].append(
            genai_types.Content(role="user", parts=[genai_types.Part.from_text(text=text)])
        )

        # Xotira juda kattalashib ketmasligi uchun oxirgi 10 ta xabarni saqlash
        if len(chat_histories[chat_id]) > 10:
            chat_histories[chat_id] = chat_histories[chat_id][-10:]

        # Gemini AI ga so'rov yuborish
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=chat_histories[chat_id],
            config=genai_types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.7
            )
        )

        ai_reply = response.text
        if ai_reply:
            # AI javobini ham xotiraga saqlash
            chat_histories[chat_id].append(
                genai_types.Content(role="model", parts=[genai_types.Part.from_text(text=ai_reply)])
            )
            # Telegram xabar limiti (4096 belgi) dan oshsa bo'lib yuborish
            for i in range(0, len(ai_reply), 4000):
                bot.reply_to(message, ai_reply[i:i+4000])
        else:
            bot.reply_to(message, "Kechirasiz, javob shakllantirib bo'lmadi.")

    except Exception as e:
        # Xatolik yuz bersa, oxirgi xabarni xotiradan olib tashlash (xotira buzilmasligi uchun)
        if chat_histories.get(chat_id):
            chat_histories[chat_id].pop()
        bot.reply_to(message, f"⚠️ Texnik xatolik yuz berdi: {str(e)}")

if __name__ == "__main__":
    threading.Thread(target=run_web, daemon=True).start()
    while True:
        try:
            bot.polling(none_stop=True, interval=0, timeout=20)
        except Exception as e:
            print(f"Qayta ulanish: {e}")
            time.sleep(5)
