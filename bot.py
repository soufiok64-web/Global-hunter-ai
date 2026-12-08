import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus, urlparse, parse_qs, unquote

import requests

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
API = f"https://api.telegram.org/bot{TOKEN}"
STATE_FILE = "state.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"}

SUBREDDITS = ["FreeGameFindings", "GameDeals", "PlayStationPlus", "FreeGamesOnSteam",
              "GiftofGames", "RandomActsOfGaming"]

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

# عربي -> إنجليزي عشان أغلب المصادر إنجليزية
AR_EN = {"بلس": "ps plus", "بلاي ستيشن": "playstation", "بلايستيشن": "playstation",
         "بلي ستيشن": "playstation", "ستيم": "steam", "اكس بوكس": "xbox",
         "إكس بوكس": "xbox", "فورتنايت": "fortnite", "نينتندو": "nintendo",
         "ايبك": "epic games", "جيم باس": "game pass", "ببجي": "pubg"}
FILLER = set("""ابحث ابحثلي دور دورلي لي عن على اريد أريد ابي أبي ابغى ابغي عايز عاوز ودي
كود اكواد أكواد كودات كل شي شيء جيب جيبلي هات اعطني عطني لو سمحت ممكن تقدر
code codes key keys free مجاني مجانا مجاناً find search me for a the any of please""".split())
WATCH_WORDS = ("راقب", "تابع", "نبهني", "خبرني", "بلغني", "watch", "notify", "alert me")
UNWATCH_WORDS = ("وقف", "الغ", "ألغ", "unwatch", "stop watching")
LIST_WORDS = ("المراقبات", "قائمة", "list")
HELP_WORDS = ("مساعدة", "help", "start", "وش تسوي", "كيف")
CHANNEL_WORDS = ("ضيف قناة", "اضف قناة", "أضف قناة", "add channel", "addchannel")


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
    s.setdefault("channels", [])
    return s


def save_state(s):
    s["seen"] = s["seen"][-3000:]
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- telegram
def tg(method, **params):
    return requests.post(f"{API}/{method}", data=params, timeout=30).json()


def send(chat_id, text):
    tg("sendMessage", chat_id=chat_id, text=text[:4000], parse_mode="HTML",
       disable_web_page_preview="true")


# ---------------------------------------------------------------- helpers
def clean(text):
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text or "")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(text))).strip()


def parse_date(s):
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        pass
    try:
        d = parsedate_to_datetime(s)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def warn(where, ex):
    print(f"[warn] {where[:80]} -> {ex}", file=sys.stderr)


# ---------------------------------------------------------------- sources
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
        items.append({"title": clean(d.get("title")),
                      "body": clean(d.get("content") or d.get("summary")),
                      "link": d.get("link", ""), "date": parse_date(d.get("date"))})
    return items


def safe_feed(url):
    try:
        return fetch_feed(url)
    except Exception as ex:
        warn(url, ex)
        return []


def fetch_channel(name):
    """قنوات تيليجرام العامة عن طريق صفحة المعاينة t.me/s/"""
    try:
        r = requests.get(f"https://t.me/s/{name}", headers=UA, timeout=20)
        items = []
        for block in r.text.split("tgme_widget_message_wrap")[1:]:
            m_text = re.search(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', block, re.S)
            if not m_text:
                continue
            m_post = re.search(r'data-post="([^"]+)"', block)
            m_time = re.search(r'<time[^>]*datetime="([^"]+)"', block)
            text = clean(m_text.group(1))
            items.append({"title": text[:120], "body": text,
                          "link": f"https://t.me/{m_post.group(1)}" if m_post else "",
                          "date": parse_date(m_time.group(1)) if m_time else None})
        return items
    except Exception as ex:
        warn(name, ex)
        return []


def web_search(q, n=8):
    """بحث عام في الإنترنت المفتوح عن طريق DuckDuckGo"""
    try:
        r = requests.post("https://html.duckduckgo.com/html/", data={"q": q}, headers=UA, timeout=20)
        links = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', r.text, re.S)
        snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', r.text, re.S)
        out = []
        for i, (href, title) in enumerate(links[:n]):
            if "uddg=" in href:
                href = unquote(parse_qs(urlparse(href).query).get("uddg", [href])[0])
            elif href.startswith("//"):
                href = "https:" + href
            out.append({"title": clean(title), "body": clean(snippets[i]) if i < len(snippets) else "",
                        "link": href, "date": None})
        return out
    except Exception as ex:
        warn("duckduckgo", ex)
        return []


def enrich(item):
    """يفتح الصفحة نفسها ويدور فيها على الأكواد وتاريخ النشر"""
    if not item["link"] or item["link"].startswith("https://t.me"):
        return item
    try:
        r = requests.get(item["link"], headers=UA, timeout=8)
        if "text" not in r.headers.get("content-type", "text"):
            return item
        raw = r.text[:400000]
        item["body"] = (item["body"] + " " + clean(raw)[:30000]).strip()
        if not item["date"]:
            m = re.search(r'(?:datePublished"\s*:\s*"|article:published_time"\s*content="|'
                          r'<time[^>]*datetime=")([^"]+)', raw)
            item["date"] = parse_date(m.group(1)) if m else None
    except Exception as ex:
        warn(item["link"], ex)
    return item


# ---------------------------------------------------------------- analysis
def is_code(c):
    return any(ch.isdigit() for ch in c) and any(ch.isalpha() for ch in c)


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
        found = [c for c in pat.findall(upper) if is_code(c)]
        if found:
            codes = list(dict.fromkeys(found))[:5]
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


def format_item(item, a=None):
    a = a or analyze(item)
    lines = []
    if a["codes"]:
        lines.append("🔑 " + "\n🔑 ".join(f"<code>{c}</code>" for c in a["codes"]))
    lines.append(f"🎮 <b>{html.escape(item['title'][:150])}</b>")
    dt = item["date"].strftime("%Y-%m-%d %H:%M UTC") if item["date"] else "؟"
    lines += [f"🕒 نُشر: {dt} (قبل {age_text(item['date'])})",
              f"🖥 المنصة: {a['platform'] or 'غير محددة'}",
              f"🌍 الريجن: {a['region'] or 'غير محدد'}",
              f"📊 احتمال أنه لسا شغال: {a['chance']} (تقدير تقريبي مو تأكيد)"]
    if item["link"]:
        lines.append(f"🔗 {html.escape(item['link'])}")
    return "\n".join(lines)


# ---------------------------------------------------------------- search
def matches(item, query):
    words = [w for w in query.lower().split() if w]
    hay = f"{item['title']} {item['body']}".lower()
    return all(w in hay for w in words)


def to_english(q):
    q = q.lower()
    for ar, en in AR_EN.items():
        q = q.replace(ar, en)
    return q


def extract_query(text):
    q = to_english(re.sub(r"[^\w\s\-+]", " ", text))
    words = [w for w in q.split() if w not in FILLER]
    return " ".join(words).strip() or q.strip()


def search(query, state, deep=True):
    q = quote_plus(query)
    pool = []
    pool += web_search(f"{query} code free redeem")
    pool += web_search(f"{query} giveaway codes reddit")
    pool += safe_feed(f"https://www.reddit.com/search.rss?q={q}+code&sort=new")
    pool += safe_feed(f"https://news.google.com/rss/search?q={q}+code+free")
    for sub in SUBREDDITS:
        pool += [i for i in safe_feed(f"https://www.reddit.com/r/{sub}/new/.rss") if matches(i, query)]
    for ch in state.get("channels", []):
        pool += [i for i in fetch_channel(ch) if matches(i, query)]
    uniq = {}
    for i in pool:
        uniq.setdefault(i["link"] or i["title"], i)
    items = sorted(uniq.values(), key=lambda i: i["date"] or datetime.min.replace(tzinfo=timezone.utc),
                   reverse=True)[:14]
    results = []
    for item in items:
        a = analyze(item)
        if not a["codes"] and deep:
            item = enrich(item)
            a = analyze(item)
        results.append((item, a))
    return results


def hunt(state, chat_id):
    pool = []
    for sub in SUBREDDITS:
        pool += safe_feed(f"https://www.reddit.com/r/{sub}/new/.rss")
    for ch in state.get("channels", []):
        pool += fetch_channel(ch)
    scored = [(i, analyze(i)) for i in pool]
    for w in state["watches"]:
        scored += search(w, state)
    sent = 0
    for item, a in scored:
        if not a["codes"]:
            continue
        key = a["codes"][0]
        if key in state["seen"]:
            continue
        state["seen"].append(key)
        if sent < 8:
            send(chat_id, "🆕 " + format_item(item, a))
            sent += 1


# ---------------------------------------------------------------- commands
HELP = ("أهلاً! أنا Global Hunter AI 🎯\n\n"
        "اكتب لي عادي وأفهمك:\n"
        "• «أبي كود ps plus» أو «دور لي على فورتنايت»\n"
        "• «راقب ستيم» وأبلغك أول ما ينزل كود\n"
        "• «وقف ستيم» لإيقاف المراقبة\n"
        "• «المراقبات» لعرض القائمة\n"
        "• «ضيف قناة اسم_القناة» أضيف قناة تيليجرام عامة للمراقبة\n\n"
        "أدور في الويب المفتوح وReddit وقنوات تيليجرام العامة وأطلع لك الكود مباشرة.")


def detect_intent(text):
    low = text.lower().strip()
    if low.startswith("/search"):
        return "search", text.split(maxsplit=1)[1] if " " in text else ""
    for cmd, name in (("/watch", "watch"), ("/unwatch", "unwatch"), ("/list", "list"),
                      ("/help", "help"), ("/start", "help"), ("/addchannel", "channel")):
        if low.startswith(cmd):
            return name, text[len(cmd):].strip()
    for w in CHANNEL_WORDS:
        if low.startswith(w):
            return "channel", text[len(w):].strip()
    if any(low.startswith(w) for w in UNWATCH_WORDS):
        return "unwatch", re.sub(r"^\S+\s*", "", text)
    if any(low.startswith(w) for w in WATCH_WORDS):
        return "watch", re.sub(r"^\S+\s*", "", text)
    if any(low == w for w in LIST_WORDS):
        return "list", ""
    if any(low == w for w in HELP_WORDS):
        return "help", ""
    return "search", text


def handle(state, msg):
    chat_id = msg["chat"]["id"]
    text = (msg.get("text") or "").strip()
    if not text:
        return
    if state["owner"] is None and text.lower().startswith("/start"):
        state["owner"] = chat_id
    if chat_id != state["owner"]:
        return
    intent, arg = detect_intent(text)

    if intent == "help":
        send(chat_id, HELP)
    elif intent == "list":
        send(chat_id, "👀 المراقبات: " + (", ".join(state["watches"]) or "ما فيه") +
             "\n📡 القنوات: " + (", ".join(state["channels"]) or "ما فيه"))
    elif intent == "unwatch":
        q = extract_query(arg)
        state["watches"] = [w for w in state["watches"] if w != q]
        send(chat_id, f"✅ وقفت مراقبة: {html.escape(q)}")
    elif intent == "watch":
        q = extract_query(arg)
        if not q:
            send(chat_id, "وش تبي أراقب؟ مثال: راقب ps plus")
            return
        if q not in state["watches"]:
            state["watches"].append(q)
        send(chat_id, f"👀 تمام، براقب: {html.escape(q)}")
    elif intent == "channel":
        ch = arg.replace("https://t.me/", "").replace("@", "").strip("/ ").split("/")[0]
        if not ch:
            send(chat_id, "اكتب اسم القناة، مثال: ضيف قناة free_codes")
            return
        if ch not in state["channels"]:
            state["channels"].append(ch)
        send(chat_id, f"📡 أضفت القناة: {html.escape(ch)} (لازم تكون عامة)")
    else:
        q = extract_query(arg)
        if not q:
            send(chat_id, "اكتب وش تبي أدور عليه 🙂 مثال: كود ps plus")
            return
        send(chat_id, f"🔎 أدور في كل مكان على: {html.escape(q)} ... ثواني")
        results = search(q, state)
        with_codes = [(i, a) for i, a in results if a["codes"]]
        if with_codes:
            for item, a in with_codes[:5]:
                send(chat_id, format_item(item, a))
        else:
            send(chat_id, "ما لقيت كود مباشر حالياً 😕 هذي أقرب نتائج للمراجعة، "
                          "وتقدر تكتب «راقب " + html.escape(q) + "» وأبلغك أول ما ينزل.")
            for item, a in results[:3]:
                send(chat_id, f"🔗 {html.escape(item['title'][:120])}\n{html.escape(item['link'])}")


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
