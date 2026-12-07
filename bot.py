import os
import json
import urllib.request

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")

if not TOKEN:
    raise ValueError("Telegram token is missing!")

API = f"https://api.telegram.org/bot{TOKEN}/"

def telegram(method, data=None):
    request = urllib.request.Request(
        API + method,
        data=json.dumps(data or {}).encode(),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read())

def main():
    print("GLOBAL HUNTER AI STARTED")

    updates = telegram("getUpdates")

    for update in updates.get("result", []):
        message = update.get("message", {})
        text = message.get("text", "")
        chat_id = message.get("chat", {}).get("id")

        if text == "/start" and chat_id:
            telegram("sendMessage", {
                "chat_id": chat_id,
                "text": (
                    "🔥 GLOBAL HUNTER AI\n\n"
                    "Welcome!\n\n"
                    "🎮 PlayStation Hunter\n"
                    "🕹️ Free Games Hunter\n"
                    "💰 Money Hunter\n"
                    "🎁 Giveaways Hunter\n\n"
                    "Your global hunting agent is initializing!"
                )
            })

    print("BOT FINISHED")

if __name__ == "__main__":
    main()
