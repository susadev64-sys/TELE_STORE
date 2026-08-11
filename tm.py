import os
import logging
import sqlite3
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, 
    PreCheckoutQueryHandler, MessageHandler, ContextTypes, ConversationHandler, filters
)

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.getenv("BOT_TOKEN")  # BotFather Token එක මෙතැනට දමන්න

# Conversation States
(WAITING_FOR_COVER, WAITING_FOR_FILE, WAITING_FOR_ABOUT, WAITING_FOR_PRICE, 
 EDIT_CHOICE, EDIT_NEW_COVER, EDIT_NEW_FILE, EDIT_NEW_ABOUT, EDIT_NEW_PRICE) = range(9)

# --- DATABASE SETUP ---
def init_db():
    conn = sqlite3.connect("file_store.db")
    cursor = conn.cursor()
    
    # Assets Table (Cover ID එක සමඟ)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS assets (
            asset_id INTEGER PRIMARY KEY AUTOINCREMENT,
            seller_id INTEGER,
            file_id TEXT,
            cover_id TEXT,
            file_type TEXT,
            about TEXT,
            price_stars INTEGER
        )
    """)
    
    # Seller Wallets Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS balances (
            seller_id INTEGER PRIMARY KEY,
            earned_stars INTEGER DEFAULT 0
        )
    """)
    
    conn.commit()
    conn.close()

init_db()

# Helper: Owner ගේ Assets පිළිවෙළට ගැනීම
def get_numbered_assets(seller_id):
    conn = sqlite3.connect("file_store.db")
    cursor = conn.cursor()
    cursor.execute("SELECT asset_id, file_id, cover_id, file_type, about, price_stars FROM assets WHERE seller_id = ?", (seller_id,))
    rows = cursor.fetchall()
    conn.close()
    return rows

# Helper: Telegram File Type සහ ID එක අල්ලා ගැනීම
def extract_file_data(msg):
    if msg.document:
        return msg.document.file_id, "document"
    elif msg.photo:
        return msg.photo[-1].file_id, "photo"
    elif msg.video:
        return msg.video.file_id, "video"
    elif msg.audio:
        return msg.audio.file_id, "audio"
    elif msg.voice:
        return msg.voice.file_id, "voice"
    return None, None

# 1. /start Command
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    bot_username = (await context.bot.get_me()).username
    args = context.args

    # BUYER VIEW
    if args and args[0].startswith("store_"):
        seller_id = int(args[0].split("_")[1])
        items = get_numbered_assets(seller_id)

        if not items:
            await update.message.reply_text("🛒 මෙම Store එකෙහි දැනට කිසිදු Asset එකක් නොමැත.")
            return

        keyboard = []
        for index, item in enumerate(items, start=1):
            a_id, f_id, c_id, f_type, about, price = item
            display_name = about[:20] + "..." if len(about) > 20 else about
            keyboard.append([InlineKeyboardButton(f"{index}. 📦 {display_name} ({price} ⭐)", callback_data=f"buy_{a_id}")])

        await update.message.reply_text(
            "🛍️ **Digital Store එකට සාදරයෙන් පිළිගනිමු!**\n\n"
            "ඔබට ලබාගැනීමට අවශ්‍ය Asset එක පහතින් තෝරන්න:",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
        return

    # OWNER / SELLER DASHBOARD
    my_store_link = f"https://t.me/{bot_username}?start=store_{user_id}"
    keyboard = [
        [InlineKeyboardButton("➕ Add New Asset (Any File)", callback_data="start_add_file")],
        [InlineKeyboardButton("⚙️ Manage & Edit Assets", callback_data="manage_assets")],
        [InlineKeyboardButton("💰 My Wallet & Earnings", callback_data="my_wallet")]
    ]

    await update.message.reply_text(
        f"👋 **සාදරයෙන් පිළිගනිමු!**\n\n"
        f"ඔබගේ Universal Digital Store එක සූදානම්.\n\n"
        f"🔗 **ඔබගේ Store Link එක:**\n`{my_store_link}`\n\n"
        f"ඕනෑම File එකක් එකතු කර Stars වලට විකුණන්න!",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown"
    )

# --- ADD NEW ASSET CONVERSATION ---

async def start_add_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("📸 **Step 1:** මේ Asset එක සඳහා Preview ලෙස පෙන්වීමට **Cover Photo එකක්** Send කරන්න.")
    return WAITING_FOR_COVER

async def receive_cover(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.photo:
        await update.message.reply_text("⚠️ කරුණාකර Cover Photo එකක් (Image/Photo) පමණක් එවන්න.")
        return WAITING_FOR_COVER

    context.user_data['cover_id'] = update.message.photo[-1].file_id
    await update.message.reply_text("📂 **Step 2:** දැන් විකුණන්න අවශ්‍ය **සැබෑ File එක** (PDF, ZIP, EXE, Video, Code, Audio) මෙතැනට Send කරන්න.")
    return WAITING_FOR_FILE

async def receive_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    file_id, file_type = extract_file_data(update.message)
    
    if not file_id:
        await update.message.reply_text("⚠️ කරුණාකර වලංගු File එකක් එවන්න.")
        return WAITING_FOR_FILE

    context.user_data['file_id'] = file_id
    context.user_data['file_type'] = file_type

    await update.message.reply_text("📝 **Step 3:** මේ Asset එක ගැන පොඩි විස්තරයක් (About / Description) Type කරලා එවන්න.")
    return WAITING_FOR_ABOUT

async def receive_about(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['about'] = update.message.text
    await update.message.reply_text("⭐ **Step 4:** අයකරන **Stars ගණන** (Price) ඉලක්කමෙන් එවන්න. (උදා: 50)")
    return WAITING_FOR_PRICE

async def receive_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        price = int(update.message.text)
        user_id = update.effective_user.id
        
        cover_id = context.user_data['cover_id']
        file_id = context.user_data['file_id']
        file_type = context.user_data['file_type']
        about = context.user_data['about']

        conn = sqlite3.connect("file_store.db")
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO assets (seller_id, file_id, cover_id, file_type, about, price_stars) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, file_id, cover_id, file_type, about, price)
        )
        conn.commit()
        conn.close()

        await update.message.reply_text("✅ **Asset එක සාර්ථකව Store එකට එකතු විය!**")
        return ConversationHandler.END
    except ValueError:
        await update.message.reply_text("⚠️ කරුණාකර ඉලක්කමක් පමණක් එවන්න (උදා: 50).")
        return WAITING_FOR_PRICE

# --- EDIT EXISTING ASSET CONVERSATION ---

async def start_edit_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    parts = query.data.split("_")
    action = parts[1]
    asset_id = parts[2]
    context.user_data['edit_asset_id'] = asset_id

    if action == "delete":
        user_id = query.from_user.id
        conn = sqlite3.connect("file_store.db")
        cursor = conn.cursor()
        cursor.execute("DELETE FROM assets WHERE asset_id = ? AND seller_id = ?", (asset_id, user_id))
        conn.commit()
        conn.close()
        await query.edit_message_text("🗑️ **Asset එක Store එකෙන් සාර්ථකව ඉවත් කරන ලදී.**")
        return ConversationHandler.END

    kb = [
        [InlineKeyboardButton("📸 Change Cover Photo", callback_data="ch_cover")],
        [InlineKeyboardButton("🔄 Change File (Any Format)", callback_data="ch_file")],
        [InlineKeyboardButton("📝 Change About", callback_data="ch_about")],
        [InlineKeyboardButton("⭐ Change Price", callback_data="ch_price")]
    ]
    await query.edit_message_text("✏️ **වෙනස් කිරීමට අවශ්‍ය දේ තෝරන්න:**", reply_markup=InlineKeyboardMarkup(kb))
    return EDIT_CHOICE

async def handle_edit_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "ch_cover":
        await query.edit_message_text("📸 **අලුත් Cover Photo එක** මෙතැනට Send කරන්න:")
        return EDIT_NEW_COVER
    elif query.data == "ch_file":
        await query.edit_message_text("📂 **අලුත් File එක** මෙතැනට Send කරන්න:")
        return EDIT_NEW_FILE
    elif query.data == "ch_about":
        await query.edit_message_text("📝 **අලුත් About / Description එක** Type කර එවන්න:")
        return EDIT_NEW_ABOUT
    elif query.data == "ch_price":
        await query.edit_message_text("⭐ **අලුත් Stars ගණන** (Price) ඉලක්කමෙන් එවන්න:")
        return EDIT_NEW_PRICE

async def save_new_cover(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.photo:
        await update.message.reply_text("⚠️ කරුණාකර Photo එකක් එවන්න.")
        return EDIT_NEW_COVER

    cover_id = update.message.photo[-1].file_id
    asset_id = context.user_data['edit_asset_id']

    conn = sqlite3.connect("file_store.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE assets SET cover_id = ? WHERE asset_id = ?", (cover_id, asset_id))
    conn.commit()
    conn.close()

    await update.message.reply_text("✅ **Cover Photo එක සාර්ථකව වෙනස් විය!**")
    return ConversationHandler.END

async def save_new_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    file_id, file_type = extract_file_data(update.message)
    asset_id = context.user_data['edit_asset_id']
    
    if not file_id:
        await update.message.reply_text("⚠️ කරුණාකර Valid File එකක් එවන්න.")
        return EDIT_NEW_FILE

    conn = sqlite3.connect("file_store.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE assets SET file_id = ?, file_type = ? WHERE asset_id = ?", (file_id, file_type, asset_id))
    conn.commit()
    conn.close()

    await update.message.reply_text("✅ **File එක සාර්ථකව Replace විය!**")
    return ConversationHandler.END

async def save_new_about(update: Update, context: ContextTypes.DEFAULT_TYPE):
    new_about = update.message.text
    asset_id = context.user_data['edit_asset_id']

    conn = sqlite3.connect("file_store.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE assets SET about = ? WHERE asset_id = ?", (new_about, asset_id))
    conn.commit()
    conn.close()

    await update.message.reply_text("✅ **About විස්තරය වෙනස් විය!**")
    return ConversationHandler.END

async def save_new_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        new_price = int(update.message.text)
        asset_id = context.user_data['edit_asset_id']

        conn = sqlite3.connect("file_store.db")
        cursor = conn.cursor()
        cursor.execute("UPDATE assets SET price_stars = ? WHERE asset_id = ?", (new_price, asset_id))
        conn.commit()
        conn.close()

        await update.message.reply_text(f"✅ **මිල වෙනස් විය!** අලුත් මිල: {new_price} ⭐ Stars")
        return ConversationHandler.END
    except ValueError:
        await update.message.reply_text("⚠️ කරුණාකර ඉලක්කමක් පමණක් එවන්න.")
        return EDIT_NEW_PRICE

async def cancel_flow(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("❌ ක්‍රියාවලිය අවලංගු විය.")
    return ConversationHandler.END

# --- MANAGE ASSETS, PREVIEW & PAYMENT ---

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id

    # 1. SHOW BLURRED PREVIEW TO BUYER (FOR ANY FILE TYPE)
    if query.data.startswith("buy_"):
        asset_id = query.data.split("_")[1]
        conn = sqlite3.connect("file_store.db")
        cursor = conn.cursor()
        cursor.execute("SELECT cover_id, file_type, about, price_stars FROM assets WHERE asset_id = ?", (asset_id,))
        row = cursor.fetchone()
        conn.close()

        if row:
            cover_id, f_type, about, price = row
            kb = [[InlineKeyboardButton(f"⭐ Pay {price} Stars to Unlock", callback_data=f"pay_invoice_{asset_id}")]]
            caption = (
                f"📦 **Asset Preview** [{f_type.upper()}]\n\n"
                f"📝 **About:** {about}\n\n"
                f"💰 **මිල:** {price} ⭐ Stars\n"
                f"🔒 *(ගෙවීමෙන් පසු මුල් File එක Unlock වේ)*"
            )

            # ඕනෑම File එකක් සඳහා Cover Photo එක Blur (Spoiler) කර පෙන්වයි
            await context.bot.send_photo(
                chat_id=user_id, 
                photo=cover_id, 
                caption=caption, 
                reply_markup=InlineKeyboardMarkup(kb), 
                parse_mode="Markdown", 
                has_spoiler=True
            )

    # 2. TRIGGER INVOICE
    elif query.data.startswith("pay_invoice_"):
        asset_id = query.data.split("_")[2]
        conn = sqlite3.connect("file_store.db")
        cursor = conn.cursor()
        cursor.execute("SELECT about, price_stars FROM assets WHERE asset_id = ?", (asset_id,))
        about, price = cursor.fetchone()
        conn.close()

        await context.bot.send_invoice(
            chat_id=user_id,
            title="Digital Asset Purchase",
            description=about[:200],
            payload=f"pay_{asset_id}",
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice("Digital Asset", price)]
        )

    # 3. MANAGE ASSETS
    elif query.data == "manage_assets":
        items = get_numbered_assets(user_id)

        if not items:
            await query.edit_message_text("📦 ඔබගේ Store එකෙහි දැනට කිසිදු File එකක් නොමැත.")
            return

        await query.edit_message_text("⚙️ **ඔබගේ Assets පාලනය කරන්න:**")
        
        for index, item in enumerate(items, start=1):
            a_id, f_id, c_id, f_type, about, price = item
            kb = [
                [InlineKeyboardButton("✏️ Edit Asset", callback_data=f"act_edit_{a_id}"),
                 InlineKeyboardButton("🗑️ Delete", callback_data=f"act_delete_{a_id}")]
            ]
            await query.message.reply_text(
                f"🔢 **Asset #{index}** [{f_type.upper()}]\n"
                f"📝 **About:** {about}\n"
                f"💰 **Price:** {price} ⭐ Stars",
                reply_markup=InlineKeyboardMarkup(kb)
            )

    # 4. MY WALLET
    elif query.data == "my_wallet":
        conn = sqlite3.connect("file_store.db")
        cursor = conn.cursor()
        cursor.execute("SELECT earned_stars FROM balances WHERE seller_id = ?", (user_id,))
        row = cursor.fetchone()
        conn.close()

        earned = row[0] if row else 0
        await query.edit_message_text(
            f"💰 **ඔබගේ Wallet ශේෂය:**\n\n"
            f"⭐ එකතු වූ Stars ප්‍රමාණය: **{earned} Stars**\n"
            f"(සටහන: සෑම අලෙවියකින්ම 80% ක් ඔබට හිමිවන අතර 20% ක් Platform Commission ලෙස වෙන් වේ.)",
            parse_mode="Markdown"
        )

async def precheckout_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.pre_checkout_query.answer(ok=True)

async def successful_payment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    payload = update.message.successful_payment.invoice_payload
    asset_id = payload.split("_")[1]

    conn = sqlite3.connect("file_store.db")
    cursor = conn.cursor()
    
    cursor.execute("SELECT file_id, file_type, about, seller_id, price_stars FROM assets WHERE asset_id = ?", (asset_id,))
    result = cursor.fetchone()
    if not result:
        conn.close()
        return
        
    file_id, file_type, about, seller_id, price_stars = result

    # Commission Split (80% Seller / 20% Platform)
    seller_share = int(price_stars * 0.80)
    
    cursor.execute("""
        INSERT INTO balances (seller_id, earned_stars) VALUES (?, ?)
        ON CONFLICT(seller_id) DO UPDATE SET earned_stars = earned_stars + ?
    """, (seller_id, seller_share, seller_share))
    
    conn.commit()
    conn.close()

    await update.message.reply_text("🎉 **ගෙවීම සාර්ථකයි! මෙන්න ඔබගේ Asset එක:**")

    # ගෙවීමෙන් පසු සැබෑ File එක සාර්ථකව Delivery කිරීම
    if file_type == "photo":
        await update.message.reply_photo(photo=file_id, caption=f"📝 {about}")
    elif file_type == "video":
        await update.message.reply_video(video=file_id, caption=f"📝 {about}")
    elif file_type == "audio":
        await update.message.reply_audio(audio=file_id, caption=f"📝 {about}")
    elif file_type == "voice":
        await update.message.reply_voice(voice=file_id, caption=f"📝 {about}")
    else:  # PDF, ZIP, EXE, Source Code Files
        await update.message.reply_document(document=file_id, caption=f"📝 {about}")

    # Seller ට Notification යැවීම
    try:
        await context.bot.send_message(
            chat_id=seller_id, 
            text=f"💵 **ඔබගේ Asset එකක් අලෙවි විය!**\n\n"
                 f"📝 Item: {about[:30]}...\n"
                 f"⭐ ඔබට එකතු වූ ප්‍රමාණය: +{seller_share} Stars (80%)"
        )
    except Exception:
        pass

# --- MAIN EXECUTION ---
def main():
    app = Application.builder().token(BOT_TOKEN).build()

    all_attachments = filters.ATTACHMENT | filters.Document.ALL | filters.PHOTO | filters.VIDEO | filters.AUDIO | filters.VOICE

    add_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(start_add_file, pattern="^start_add_file$")],
        states={
            WAITING_FOR_COVER: [MessageHandler(filters.PHOTO, receive_cover)],
            WAITING_FOR_FILE: [MessageHandler(all_attachments, receive_file)],
            WAITING_FOR_ABOUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_about)],
            WAITING_FOR_PRICE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_price)],
        },
        fallbacks=[CommandHandler("cancel", cancel_flow)]
    )

    edit_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(start_edit_choice, pattern="^act_")],
        states={
            EDIT_CHOICE: [CallbackQueryHandler(handle_edit_choice)],
            EDIT_NEW_COVER: [MessageHandler(filters.PHOTO, save_new_cover)],
            EDIT_NEW_FILE: [MessageHandler(all_attachments, save_new_file)],
            EDIT_NEW_ABOUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, save_new_about)],
            EDIT_NEW_PRICE: [MessageHandler(filters.TEXT & ~filters.COMMAND, save_new_price)],
        },
        fallbacks=[CommandHandler("cancel", cancel_flow)]
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(add_handler)
    app.add_handler(edit_handler)
    app.add_handler(CallbackQueryHandler(button_callback))
    app.add_handler(PreCheckoutQueryHandler(precheckout_callback))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment))

    print("🚀 Universal Store Bot with Universal Blur Preview Active!")
    app.run_polling()

if __name__ == "__main__":
    main()
