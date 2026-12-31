import os
import re
import json
import hashlib
import time
import calendar
import requests
import feedparser
from bs4 import BeautifulSoup
from datetime import datetime, timedelta, timezone
import pytz

# Credentials fetched automatically from GitHub Secrets
BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID")
CHANNEL_USERNAME = "@NEPSESMARTUPDATES"
BOT_USERNAME = "nepse_radar_alert_bot"
HISTORY_FILE = "data/history.json"

# Nepal Standard Time (NPT)
nepal_tz = pytz.timezone("Asia/Kathmandu")
now = datetime.now(nepal_tz)
current_time_str = now.strftime("%Y-%m-%d %I:%M %p")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}


def load_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def save_history(history):
    os.makedirs(os.path.dirname(HISTORY_FILE), exist_ok=True)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history[-800:], f, ensure_ascii=False, indent=2)


def get_hash(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def is_within_recent_hours(entry, hours=3):
    """Filter only fresh updates published within the last 2-3 hours."""
    parsed_time = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed_time:
        return True
    try:
        pub_dt = datetime.fromtimestamp(calendar.timegm(parsed_time), tz=timezone.utc).astimezone(nepal_tz)
        return (now - pub_dt) <= timedelta(hours=hours)
    except Exception:
        return True


def extract_clean_sentences(raw_html, title=""):
    """Clean HTML, remove duplicate titles, and keep only complete, uncut sentences."""
    soup = BeautifulSoup(raw_html, "html.parser")
    text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()

    for sep in [" - ", " | ", " – "]:
        if sep in text:
            parts = text.rsplit(sep, 1)
            if len(parts[1]) < 40:
                text = parts[0].strip()

    if title and text.lower().startswith(title.lower()):
        text = text[len(title):].lstrip(" :-–|")

    if text.endswith("...") or text.endswith("…"):
        sentences = re.split(r"(?<=[।.!?])\s+", text)
        complete = [s for s in sentences if not (s.endswith("...") or s.endswith("…"))]
        text = " ".join(complete).strip()

    sentences = re.split(r"(?<=[।.!?])\s+", text)
    selected = []
    char_count = 0
    for s in sentences:
        s = s.strip()
        if len(s) < 15:
            continue
        if char_count + len(s) <= 450:
            selected.append(s)
            char_count += len(s)
        else:
            break

    return " ".join(selected).strip()


def publish_message(text, reply_markup=None):
    """Send message to Admin Private Bot AND Auto-Publish to Public Channel."""
    if not BOT_TOKEN:
        print("CRITICAL: TELEGRAM_BOT_TOKEN missing in GitHub Secrets.")
        return False

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    targets = []
    if ADMIN_CHAT_ID:
        targets.append(ADMIN_CHAT_ID)
    if CHANNEL_USERNAME:
        targets.append(CHANNEL_USERNAME)

    success = False
    for chat_id in targets:
        payload = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup

        try:
            res = requests.post(url, json=payload, timeout=20)
            if res.status_code == 200:
                success = True
            else:
                print(f"Telegram API Error ({chat_id}): {res.text}")
        except Exception as e:
            print(f"Telegram Connection Error ({chat_id}): {e}")

    return success


# 1. Market Pulse, Sector Rotation & Smart Money / Volume Indicators
def build_market_and_indicator_posts(is_closing=False):
    posts = []
    try:
        from nepse_scraper import Nepse_scraper

        scraper = Nepse_scraper()
        summary = scraper.get_market_summary()
        gainers = scraper.get_top_gainers()[:5]
        losers = scraper.get_top_losers()[:5]
        sub_indices = scraper.get_sub_indices()
        turnover_stocks = scraper.get_top_turnover()[:5]

        if summary and gainers:
            title = "🏁 NEPSE MARKET CLOSING REPORT" if is_closing else "📊 NEPSE LIVE MARKET & SECTOR PULSE"
            msg = f"{title}\n🕒 {current_time_str}\n\n"
            msg += f"📈 NEPSE Index: {summary.get('NEPSE Index', 'N/A')}\n"
            msg += f"💰 Total Turnover: Rs. {summary.get('Total Turnover Rs:', 'N/A')}\n"
            msg += f"🔄 Traded Shares: {summary.get('Total Traded Shares', 'N/A')}\n\n"

            if sub_indices:
                msg += "🏛 Sector Rotation (Banking, Hydro & Others):\n"
                for sec in sub_indices[:7]:
                    sec_name = sec.get("index", "Sector")
                    sec_chg = float(sec.get("percentageChange", 0))
                    icon = "🟢" if sec_chg >= 0 else "🔴"
                    msg += f"{icon} {sec_name}: {sec_chg}%\n"
                msg += "\n"

            msg += "🚀 Top Gainers:\n"
            for g in gainers:
                msg += f"• {g.get('symbol')}: Rs. {g.get('ltp')} (+{g.get('percentageChange')}%)\n"

            msg += "\n🔻 Top Losers:\n"
            for l in losers:
                msg += f"• {l.get('symbol')}: Rs. {l.get('ltp')} ({l.get('percentageChange')}%)\n"

            msg += f"\n🔔 Daily NEPSE Analysis & Alerts:\n👉 {CHANNEL_USERNAME}"
            posts.append((msg, None))

            if turnover_stocks:
                ind_msg = f"📡 SMART MONEY & VOLUME INDICATOR\n🕒 {current_time_str}\n\n"
                ind_msg += "💎 Top Institutional / High-Turnover Stocks:\n"
                for t in turnover_stocks:
                    sym = t.get("symbol", "")
                    ltp = t.get("ltp", "")
                    turn = t.get("turnover", "")
                    ind_msg += f"• {sym} — LTP: Rs. {ltp} | Turnover: Rs. {turn}\n"

                ind_msg += "\n📊 Technical Signal Note:\n"
                ind_msg += "• Stocks leading in both turnover and positive price action indicate strong institutional accumulation.\n"
                ind_msg += "• Watch support/resistance levels and RSI momentum before entering.\n"
                ind_msg += f"\n👉 {CHANNEL_USERNAME}"
                posts.append((ind_msg, None))

            return posts, None
    except Exception as e:
        primary_err = str(e)
    else:
        primary_err = None

    try:
        res = requests.get("https://www.sharesansar.com/market", headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        index_box = soup.find("div", class_="mu-price")
        nepse_val = index_box.text.strip() if index_box else "Market Update"
        tables = soup.find_all("table")
        if tables:
            msg = f"📊 NEPSE MARKET SNAPSHOT\n🕒 {current_time_str}\n"
            msg += f"📈 Index: {nepse_val}\n\n🚀 Top Movers:\n"
            for r in tables[0].find_all("tr")[1:6]:
                cols = [c.text.strip() for c in r.find_all("td")]
                if len(cols) >= 4:
                    msg += f"• {cols[0]}: Rs. {cols[1]} ({cols[3]}%)\n"
            msg += f"\n🔔 Daily NEPSE Analysis & Alerts:\n👉 {CHANNEL_USERNAME}"
            posts.append((msg, None))
            return posts, None
        return [], "ShareSansar market table unavailable."
    except Exception as e:
        return [], f"Market Scraper Error | Primary: {primary_err} | Fallback: {e}"


# 2. Proposed Dividends
def scrape_proposed_dividends(history):
    url = "https://www.sharesansar.com/proposed-dividend"
    posts = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        table = soup.find("table")
        if not table:
            return [], "Dividend table not found on ShareSansar."
        for r in table.find_all("tr")[1:8]:
            cols = [c.text.strip() for c in r.find_all("td")]
            if len(cols) >= 6:
                symbol, company, bonus, cash, total = cols[1], cols[2], cols[3], cols[4], cols[5]
                fy = cols[6] if len(cols) > 6 else ""
                key = get_hash(f"DIV_{symbol}_{total}_{fy}")
                if key not in history:
                    history.append(key)
                    post = (
                        f"🚨 NEW DIVIDEND ANNOUNCEMENT\n\n"
                        f"🏢 Company: {company} ({symbol})\n"
                        f"🎁 Bonus Share: {bonus}%\n"
                        f"💵 Cash Dividend: {cash}%\n"
                        f"📊 Total Dividend: {total}%\n"
                        f"📅 Fiscal Year: {fy}\n\n"
                        f"🔔 Instant NEPSE Alerts:\n👉 {CHANNEL_USERNAME}"
                    )
                    posts.append((post, None))
        return posts, None
    except Exception as e:
        return [], f"Dividend Scraper Error: {e}"


# 3. Open IPO / FPO with Direct MeroShare Application Form Button
def scrape_open_issues(history):
    url = "https://www.sharesansar.com/existing-issues"
    posts = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        table = soup.find("table")
        if not table:
            return [], "Existing issues table not found on ShareSansar."
        for r in table.find_all("tr")[1:8]:
            cols = [c.text.strip() for c in r.find_all("td")]
            if len(cols) >= 6:
                symbol, company, units = cols[1], cols[2], cols[3]
                open_date = cols[5] if len(cols) > 5 else "N/A"
                close_date = cols[6] if len(cols) > 6 else "N/A"
                status = cols[-1] if cols else ""
                if "open" in status.lower():
                    key = get_hash(f"IPO_{symbol}_{close_date}")
                    if key not in history:
                        history.append(key)
                        post = (
                            f"📢 OPEN IPO / SHARE ISSUE ALERT\n\n"
                            f"🏢 Company: {company} ({symbol})\n"
                            f"📦 Total Units: {units}\n"
                            f"🟢 Opening Date: {open_date}\n"
                            f"🔴 Closing Date: {close_date}\n\n"
                            f"👇 Tap below to open MeroShare IPO Application Form:\n"
                            f"👉 {CHANNEL_USERNAME}"
                        )
                        apply_button = {
                            "inline_keyboard": [
                                [
                                    {
                                        "text": f"📝 Apply {symbol} IPO (MeroShare Form)",
                                        "url": "https://meroshare.cdsc.com.np/#/asba",
                                    }
                                ]
                            ]
                        }
                        posts.append((post, apply_button))
        return posts, None
    except Exception as e:
        return [], f"IPO Scraper Error: {e}"


# 4. Book Closure & AGM Alerts
def scrape_agm_book_close(history):
    url = "https://www.sharesansar.com/agm-list"
    posts = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        table = soup.find("table")
        if not table:
            return [], "AGM table not found on ShareSansar."
        for r in table.find_all("tr")[1:6]:
            cols = [c.text.strip() for c in r.find_all("td")]
            if len(cols) >= 5:
                symbol, company, agm_date, book_close = cols[1], cols[2], cols[3], cols[4]
                key = get_hash(f"AGM_{symbol}_{book_close}")
                if key not in history:
                    history.append(key)
                    post = (
                        f"🗓 BOOK CLOSURE & AGM ALERT\n\n"
                        f"🏢 Company: {company} ({symbol})\n"
                        f"📌 Book Close Date: {book_close}\n"
                        f"🏛 AGM Date: {agm_date}\n\n"
                        f"🔔 Stay updated on NEPSE:\n👉 {CHANNEL_USERNAME}"
                    )
                    posts.append((post, None))
        return posts, None
    except Exception as e:
        return [], f"AGM Scraper Error: {e}"


# 5. Curated Business, Bank, Hydro, Broker, Big-Player & IPO Result News
def scrape_curated_business_news(history):
    feeds = [
        "https://arthasarokar.com/feed",
        "https://bizshala.com/feed",
        "https://www.arthapath.com/feed",
        "https://clickmandu.com/feed",
        "https://merolagani.com/handlers/rss.ashx",
        "https://news.google.com/rss/search?q=NEPSE+OR+SEBON+OR+NRB+OR+Hydropower+Nepal+OR+Commercial+Bank+Nepal+when:1d&hl=en-NP&gl=NP&ceid=NP:en",
        "https://news.google.com/rss/search?q=नेप्से+OR+बैंक+OR+हाइड्रोपावर+OR+ब्रोकर+OR+सेबोन+OR+मौद्रिक+when:1d&hl=ne&gl=NP&ceid=NP:ne",
    ]
    keywords = [
        "ipo", "fpo", "dividend", "bonus", "right", "book close", "agm", "result", "allotment",
        "nepse", "sebon", "nrb", "monetary", "interest", "merger", "profit", "quarterly", "eps",
        "hydro", "hydropower", "bank", "broker", "microfinance", "insurance", "liquidity", "cd ratio",
        "लाभांश", "बोनस", "हकप्रद", "आईपीओ", "नतिजा", "बाँडफाँड", "नेप्से", "सेबोन", "मौद्रिक",
        "ब्याजदर", "नाफा", "वित्तीय", "बैंक", "हाइड्रोपावर", "ब्रोकर", "लगानीकर्ता", "पुँजीबजार",
    ]
    result_keywords = ["result", "allotment", "नतिजा", "बाँडफाँड"]

    individual_posts = []
    feed_errors = []

    for feed_url in feeds:
        try:
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                continue
            for entry in feed.entries[:10]:
                if not is_within_recent_hours(entry, hours=3):
                    continue

                raw_title = entry.get("title", "").strip()
                raw_summary = entry.get("summary", "") or entry.get("description", "")

                title = extract_clean_sentences(raw_title)
                if not title or len(title) < 15:
                    continue

                h = get_hash(title.lower())
                if h in history:
                    continue

                title_lower = title.lower()
                if any(k in title_lower for k in keywords):
                    history.append(h)

                    clean_body = extract_clean_sentences(raw_summary, title=title)
                    body_block = f"\n\n📝 {clean_body}" if clean_body else ""

                    is_ipo_result = ("ipo" in title_lower or "आईपीओ" in title_lower) and any(
                        rk in title_lower for rk in result_keywords
                    )

                    if is_ipo_result:
                        post = (
                            f"🎊 IPO RESULT / ALLOTMENT PUBLISHED\n\n"
                            f"📌 {title}{body_block}\n\n"
                            f"👇 Enter your 16-digit BOID in our Bot or CDSC Form to check your result:\n"
                            f"👉 {CHANNEL_USERNAME}"
                        )
                        result_buttons = {
                            "inline_keyboard": [
                                [
                                    {
                                        "text": "🤖 Check Result in Bot (Enter BOID)",
                                        "url": f"https://t.me/{BOT_USERNAME}?start=checkipo",
                                    }
                                ],
                                [
                                    {
                                        "text": "🏛 Official CDSC BOID Form",
                                        "url": "https://iporesult.cdsc.com.np/",
                                    }
                                ],
                            ]
                        }
                        individual_posts.append((post, result_buttons))
                    else:
                        post = (
                            f"📰 NEPSE & BUSINESS INTELLIGENCE\n\n"
                            f"📌 {title}{body_block}\n\n"
                            f"🔔 Clean & Fast Market Updates:\n👉 {CHANNEL_USERNAME}"
                        )
                        individual_posts.append((post, None))

                    if len(individual_posts) >= 6:
                        return individual_posts, feed_errors
        except Exception as e:
            feed_errors.append(f"Feed Error ({feed_url}): {e}")

    return individual_posts, feed_errors


def main():
    history = load_history()
    errors = []
    post_queue = []

    weekday = now.weekday()  # Sun=6, Mon=0, Tue=1, Wed=2, Thu=3
    is_market_day = weekday in [6, 0, 1, 2, 3]
    hour = now.hour

    if is_market_day and (11 <= hour <= 16):
        is_closing = hour >= 15
        market_posts, err = build_market_and_indicator_posts(is_closing=is_closing)
        post_queue.extend(market_posts)
        if err:
            errors.append(err)

    div_posts, err = scrape_proposed_dividends(history)
    post_queue.extend(div_posts)
    if err:
        errors.append(err)

    ipo_posts, err = scrape_open_issues(history)
    post_queue.extend(ipo_posts)
    if err:
        errors.append(err)

    agm_posts, err = scrape_agm_book_close(history)
    post_queue.extend(agm_posts)
    if err:
        errors.append(err)

    news_posts, feed_errs = scrape_curated_business_news(history)
    post_queue.extend(news_posts)
    errors.extend(feed_errs)

    if not post_queue:
        fallback_posts, err = build_market_and_indicator_posts(is_closing=True)
        post_queue.extend(fallback_posts)
        if err:
            errors.append(err)

    save_history(history)

    # Drip Delivery: Send 1 post every 3 minutes (180 seconds)
    total_posts = len(post_queue)
    for idx, (post_text, markup) in enumerate(post_queue):
        publish_message(post_text, reply_markup=markup)
        if idx < total_posts - 1:
            time.sleep(180)

    if errors and BOT_TOKEN and ADMIN_CHAT_ID:
        error_report = f"⚠️ SCRAPER DIAGNOSTIC REPORT\n🕒 {current_time_str}\n\n"
        error_report += "\n".join(f"• {e}" for e in errors)
        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": ADMIN_CHAT_ID, "text": error_report},
            timeout=15,
        )


if __name__ == "__main__":
    main()
