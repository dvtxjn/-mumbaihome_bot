"""
Cash Ledger Telegram Bot
-------------------------
Add this bot to a Telegram group with you and your house help.

Flow for him:
  - Tap the "Add Expense" button (always visible)
  - Bot asks: "What did you buy?"        -> he types e.g. "Milk"
  - Bot asks: "How much? (in Rs)"        -> he types e.g. "50"
  - Bot deducts it and posts the new balance in the group

Flow for you (owner):
  - /balance          -> shows current balance
  - /addmoney 5000     -> tops up the balance (owner-only)
  - /history            -> shows last 15 entries
  - Every entry is permanently visible in the group chat itself = audit trail

Setup:
  1. pip install -r requirements.txt
  2. Message @BotFather on Telegram -> /newbot -> get your BOT_TOKEN
  3. Find your own numeric Telegram user id: message @userinfobot, it replies with your id
  4. Set the two environment variables below (or edit the constants directly)
  5. Run: python bot.py
  6. Add the bot to your group, then send /start in the group once

Data is stored locally in ledger.json next to this script (auto-created).
For 24/7 uptime, deploy this on a free host (Render "Background Worker",
Railway free tier, or a small always-on VM) — see README.md.
"""

import json
import os
import logging
from datetime import datetime

from telegram import ReplyKeyboardMarkup, Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# ---------------- CONFIG ----------------
BOT_TOKEN = os.environ.get("BOT_TOKEN", "PUT_YOUR_BOT_TOKEN_HERE")
# Comma-separated Telegram numeric user IDs allowed to run owner-only commands
OWNER_IDS = {
    int(x) for x in os.environ.get("OWNER_IDS", "").split(",") if x.strip().isdigit()
}
DATA_FILE = os.path.join(os.path.dirname(__file__), "ledger.json")
STARTING_BALANCE = 10000  # used only the very first time ledger.json is created

# ---------------- STORAGE ----------------
def load_data():
    if not os.path.exists(DATA_FILE):
        data = {"balance": STARTING_BALANCE, "transactions": []}
        save_data(data)
        return data
    with open(DATA_FILE, "r") as f:
        return json.load(f)


def save_data(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2)


def fmt(n):
    return f"₹{n:,.0f}"


# ---------------- CONVERSATION STATES ----------------
NATURE, AMOUNT = range(2)

MAIN_KEYBOARD = ReplyKeyboardMarkup(
    [["➕ Add Expense"], ["📒 Balance"]],
    resize_keyboard=True,
    is_persistent=True,
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = load_data()
    await update.message.reply_text(
        f"Cash Ledger ready.\nCurrent balance: {fmt(data['balance'])}\n\n"
        "Tap '➕ Add Expense' any time to log a purchase.",
        reply_markup=MAIN_KEYBOARD,
    )


async def add_expense_entry(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("What did you buy?")
    return NATURE


async def got_nature(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["nature"] = update.message.text.strip()
    await update.message.reply_text("How much? (just the number, in Rs)")
    return AMOUNT


async def got_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip().replace(",", "").replace("₹", "")
    try:
        amount = float(text)
        if amount <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("That doesn't look like a valid amount. Please send just a number, e.g. 50")
        return AMOUNT

    data = load_data()
    nature = context.user_data.get("nature", "Unspecified")
    data["balance"] -= amount
    data["transactions"].append(
        {
            "type": "expense",
            "nature": nature,
            "amount": amount,
            "by": update.effective_user.first_name,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        }
    )
    save_data(data)

    await update.message.reply_text(
        f"✅ Logged: {nature} — {fmt(amount)}\nNew balance: {fmt(data['balance'])}",
        reply_markup=MAIN_KEYBOARD,
    )
    context.user_data.clear()
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("Cancelled.", reply_markup=MAIN_KEYBOARD)
    return ConversationHandler.END


async def balance_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = load_data()
    await update.message.reply_text(f"Balance: {fmt(data['balance'])}")


async def history_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = load_data()
    txns = data["transactions"][-15:]
    if not txns:
        await update.message.reply_text("No entries yet.")
        return
    lines = []
    for t in reversed(txns):
        sign = "+" if t["type"] == "topup" else "-"
        label = "Top-up" if t["type"] == "topup" else t.get("nature", "")
        when = t["timestamp"].replace("T", " ")
        lines.append(f"{when}  {label}  {sign}{fmt(t['amount'])}")
    await update.message.reply_text("\n".join(lines))


async def addmoney_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in OWNER_IDS:
        await update.message.reply_text("Only the owner can add money.")
        return
    if not context.args:
        await update.message.reply_text("Usage: /addmoney 5000")
        return
    try:
        amount = float(context.args[0])
        if amount <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("Usage: /addmoney 5000")
        return

    data = load_data()
    data["balance"] += amount
    data["transactions"].append(
        {
            "type": "topup",
            "nature": "Top-up",
            "amount": amount,
            "by": update.effective_user.first_name,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        }
    )
    save_data(data)
    await update.message.reply_text(f"💰 Added {fmt(amount)}. New balance: {fmt(data['balance'])}")


def main():
    if BOT_TOKEN == "PUT_YOUR_BOT_TOKEN_HERE":
        raise SystemExit("Set the BOT_TOKEN environment variable first (see top of file).")

    app = ApplicationBuilder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.Regex("^➕ Add Expense$"), add_expense_entry),
            CommandHandler("addexpense", add_expense_entry),
        ],
        states={
            NATURE: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_nature)],
            AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_amount)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(conv)
    app.add_handler(CommandHandler("balance", balance_cmd))
    app.add_handler(MessageHandler(filters.Regex("^📒 Balance$"), balance_cmd))
    app.add_handler(CommandHandler("history", history_cmd))
    app.add_handler(CommandHandler("addmoney", addmoney_cmd))

    log.info("Bot starting...")
    app.run_polling()


if __name__ == "__main__":
    main()
