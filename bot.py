import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

import requests

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
API = f"https://api.telegram.org/bot{TOKEN}"
STATE_FILE = "state.json"
UA = {"User-Agent": "Mozilla/5.0 (compatible; GlobalHunterBot/1.0)"}

SUBREDDITS = ["FreeGameFindings", "GameDeals", "PlayStationPlus", "FreeGamesOnSteam"]

# ---------------------------------------------------------------- patterns
CODE_PATTERNS = [
    (re.compile(r"\b(?:[A-Z0-9]{5}-){4}[A-Z0-9]{5}\b"), "Xbox / Microsoft"),
    (re.compile(r"\b(?:[A-Z0-9]{5}-){2}[A-Z0-9]{5}\b"), "Steam"),
    (re.compile(r"\b(?:[A-Z0-9]{4}-){2}[A-Z0-9]{4}\b"), "PlayStation (PSN)"),
]
PLATFORM_WORDS = {
    "PlayStation (PSN)": ["ps plus", "psn", "playstation", "ps5", "ps4"],
    "Xbox / Microsoft": ["xbox", "game pass"],
    "Steam": ["steam"],
    "Nintendo": ["nintendo", "switch"],
    "Epic": ["epic games"],
}
REGIONS = {
    "US": ["us ", "usa", "united states", "us-only", "us only", "american"],
    "EU": [" eu ", "europe", "eu-only", "eu only"],
    "UK": [" uk ", "united kingdom"],
    "السعودية (KSA)": ["ksa", "saudi"],
    "الإمارات (UAE)": ["uae", "emirates"],
    "Global": ["global", "worldwide", "region free", "region-free"],
}
USED_WORDS = ["used", "redeemed", "claimed", "taken", "expired", "gone", "invalid", "dead"]


# ---------------------------------------------------------------- state
def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            s = json.load(f)
    except Exception:
        s = {}
    s.setdefault("offset", 0)
    s.setdefault("owner", None)
    s.setdefault("seen", [])
    s.setdefault("watches", [])
    return s


def save_state(s):
    s["seen"] = s["seen"][-3000:]
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- telegram
def tg(method, **params):
    r = requests.post(f"{API}/{method}", data=params, timeout=30)
    return r.json()


def send(chat_id, text):
    tg("sendMessage", chat_id=chat_id, text=text[:4000], parse_mode="HTML",
       disable_web_page_preview="true")


# ---------------------------------------------------------------- feeds
def clean(text):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(text or ""))).strip()


def parse_date(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        pass
    try:
        d = parsedate_to_datetime(s)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def fetch_feed(url):
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    items = []
    for e in root.iter():
        if e.tag.split("}")[-1] not in ("entry", "item"):
            continue
        d = {}
        for c in e:
            t = c.tag.split("}")[-1]
            if t == "link":
                d.setdefault("link", c.get("href") or (c.text or ""))
            elif t in ("title", "content", "description", "summary"):
                d[t if t != "description" else "summary"] = c.text or ""
            elif t in ("updated", "published", "pubDate"):
                d["date"] = c.text or ""
        body = clean(d.get("content") or d.get("summary"))
        items.append({
            "title": clean(d.get("title")),
            "body": body,
            "link": d.get("link", ""),
            "date": parse_date(d.get("date")),
        })
    return items


def safe_fetch(url):
    try:
        return fetch_feed(url)
    except Exception as ex:
        print(f"[warn] {url[:70]} -> {ex}", file=sys.stderr)
        return []


# ---------------------------------------------------------------- analysis
def age_text(dt):
    if not dt:
        return "غير معروف"
    secs = (datetime.now(timezone.utc) - dt).total_seconds()
    if secs < 3600:
        return f"{max(1, int(secs // 60))} دقيقة"
    if secs < 86400:
        return f"{int(secs // 3600)} ساعة"
    return f"{int(secs // 86400)} يوم"


def analyze(item):
    text = f"{item['title']} {item['body']}"
    low = f" {text.lower()} "
    codes, platform = [], None
    upper = text.upper()
    for pat, plat in CODE_PATTERNS:
        found = pat.findall(upper)
        if found:
            codes = list(dict.fromkeys(found))[:3]
            platform = plat
            break
    if not platform:
        for plat, words in PLATFORM_WORDS.items():
            if any(w in low for w in words):
                platform = plat
                break
    region = next((r for r, ws in REGIONS.items() if any(w in low for w in ws)), None)

    secs = (datetime.now(timezone.utc) - item["date"]).total_seconds() if item["date"] else None
    if any(f" {w} " in low for w in USED_WORDS):
        chance = "غالباً مستخدم أو منتهي ❌"
    elif secs is None:
        chance = "غير معروف"
    elif secs < 2 * 3600:
        chance = "عالية 🟢"
    elif secs < 24 * 3600:
        chance = "متوسطة 🟡"
    else:
        chance = "منخفضة 🔴"
    return {"codes": codes, "platform": platform, "region": region, "chance": chance}


def format_item(item):
    a = analyze(item)
    dt = item["date"].strftime("%Y-%m-%d %H:%M UTC") if item["date"] else "؟"
    lines = [f"🎮 <b>{html.escape(item['title'][:200])}</b>",
             f"🕒 نُشر: {dt} (قبل {age_text(item['date'])})",
             f"🖥 المنصة: {a['platform'] or 'غير محددة'}",
             f"🌍 الريجن: {a['region'] or 'غير محدد'}"]
    if a["codes"]:
        lines.append("🔑 الكود: " + " | ".join(f"<code>{c}</code>" for c in a["codes"]))
    lines.append(f"📊 احتمال أنه لسا شغال: {a['chance']} (تقدير تقريبي مو تأكيد)")
    if item["link"]:
        lines.append(f"🔗 {html.escape(item['link'])}")
    return "\n".join(lines)


# ---------------------------------------------------------------- search
def matches(item, query):
    words = [w for w in query.lower().split() if w]
    hay = f"{item['title']} {item['body']}".lower()
    return all(w in hay for w in words)


def search(query, limit=6):
    q = quote_plus(query)
    pool = []
    pool += safe_fetch(f"https://www.reddit.com/search.rss?q={q}+code&sort=new")
    pool += safe_fetch(f"https://news.google.com/rss/search?q={q}+code+free")
    for sub in SUBREDDITS:
        pool += [i for i in safe_fetch(f"https://www.reddit.com/r/{sub}/new/.rss") if matches(i, query)]
    uniq = {}
    for i in pool:
        uniq.setdefault(i["link"] or i["title"], i)
    items = sorted(uniq.values(), key=lambda i: i["date"] or datetime.min.replace(tzinfo=timezone.utc),
                   reverse=True)
    return items[:limit]


def hunt(state, chat_id):
    pool = []
    for sub in SUBREDDITS:
        pool += safe_fetch(f"https://www.reddit.com/r/{sub}/new/.rss")
    for w in state["watches"]:
        pool += search(w, limit=10)
    sent = 0
    for item in pool:
        key = item["link"] or item["title"]
        if key in state["seen"]:
            continue
        a = analyze(item)
        watched = any(matches(item, w) for w in state["watches"])
        if not (a["codes"] or watched):
            continue
        state["seen"].append(key)
        if sent < 8:
            send(chat_id, format_item(item))
            sent += 1


# ---------------------------------------------------------------- commands
HELP = ("أهلاً! أنا Global Hunter AI 🎯\n\n"
        "/search اسم اللعبة أو الكود — ابحث الحين\n"
        "/watch كلمة — راقب كلمة وأبلغك أول ما ينزل شيء\n"
        "/unwatch كلمة — إيقاف المراقبة\n"
        "/list — المراقبات الحالية\n\n"
        "تقدر بعد تكتب عادي: «ابحث عن ps plus» أو «راقب fortnite».\n"
        "ملاحظة: الردود تتأخر شوي (كل ~5 دقايق) لأني أشتغل على GitHub Actions.")


def handle(state, msg):
    chat_id = msg["chat"]["id"]
    text = (msg.get("text") or "").strip()
    if not text:
        return
    if state["owner"] is None and text.startswith("/start"):
        state["owner"] = chat_id
    if chat_id != state["owner"]:
        return
    low = text.lower()
    arg = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""

    if low.startswith(("/start", "/help")):
        send(chat_id, HELP)
    elif low.startswith("/list"):
        send(chat_id, "المراقبات: " + (", ".join(state["watches"]) or "ما فيه"))
    elif low.startswith("/unwatch"):
        state["watches"] = [w for w in state["watches"] if w.lower() != arg.lower()]
        send(chat_id, f"✅ وقفت مراقبة: {html.escape(arg)}")
    elif low.startswith("/watch") or low.startswith("راقب"):
        arg = arg or text.replace("راقب", "", 1).strip()
        if arg and arg not in state["watches"]:
            state["watches"].append(arg)
        send(chat_id, f"👀 تمام، براقب: {html.escape(arg)}")
    else:
        q = arg if low.startswith("/search") else re.sub(r"^(ابحث عن|دور على|دور|ابحث)\s*", "", text)
        if not q:
            send(chat_id, "اكتب وش تبي أدور عليه 🙂")
            return
        send(chat_id, f"🔎 أدور على: {html.escape(q)} ...")
        results = search(q)
        if not results:
            send(chat_id, "ما لقيت شيء حالياً. جرب /watch وأبلغك لو نزل.")
        for item in results:
            send(chat_id, format_item(item))


def main():
    state = load_state()
    res = tg("getUpdates", offset=state["offset"], timeout=0)
    for upd in res.get("result", []):
        state["offset"] = upd["update_id"] + 1
        if "message" in upd:
            try:
                handle(state, upd["message"])
            except Exception as ex:
                print("[error]", ex, file=sys.stderr)
    if state["owner"]:
        hunt(state, state["owner"])
    save_state(state)


if __name__ == "__main__":
    main()
