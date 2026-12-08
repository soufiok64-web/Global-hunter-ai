import os
import sys
import threading
import time

import requests

import bot  # نفس ملف bot.py (لازم يكون جنبه في الريبو)

HUNT_EVERY = 300  # ثواني بين كل مسح للأكواد الجديدة
lock = threading.Lock()


def hunter_loop(state):
    while True:
        try:
            with lock:
                if state["owner"]:
                    bot.hunt(state, state["owner"])
                    bot.save_state(state)
        except Exception as ex:
            print("[hunt error]", ex, file=sys.stderr)
        time.sleep(HUNT_EVERY)


def main():
    state = bot.load_state()
    if os.environ.get("OWNER_ID"):
        state["owner"] = int(os.environ["OWNER_ID"])
    threading.Thread(target=hunter_loop, args=(state,), daemon=True).start()
    print("Bot is live...", flush=True)
    while True:
        try:
            r = requests.post(f"{bot.API}/getUpdates",
                              data={"offset": state["offset"], "timeout": 50},
                              timeout=60).json()
            for upd in r.get("result", []):
                with lock:
                    state["offset"] = upd["update_id"] + 1
                    if "message" in upd:
                        try:
                            bot.handle(state, upd["message"])
                        except Exception as ex:
                            print("[handle error]", ex, file=sys.stderr)
                    bot.save_state(state)
        except Exception as ex:
            print("[poll error]", ex, file=sys.stderr)
            time.sleep(5)


if __name__ == "__main__":
    main()
