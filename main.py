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
    "Accept-Language": "en-US,en;q=0.9,ne;q=0.8",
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
        json.dump(history[-1200:], f, ensure_ascii=False, indent=2)


def get_hash(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def is_within_recent_hours(entry, hours=14):
    """Keep fresh news from the last 14 hours so every 2-hour cycle has rich content."""
    parsed_time = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed_time:
        return True
    try:
        pub_dt = datetime.fromtimestamp(calendar.timegm(parsed_time), tz=timezone.utc).astimezone(nepal_tz)
        return (now - pub_dt) <= timedelta(hours=hours)
    except Exception:
        return True


def is_strictly_nepali_market_news(title, body):
    """Strictly allow ONLY Nepal / NEPSE related news and block all Indian / foreign / generic SEO spam."""
    combined = f"{title} {body}".lower()

    blocked_terms = [
        "india", "indian", "rbi", "reserve bank of india", "mumbai", "delhi", "kolkata",
        "chennai", "bengaluru", "sensex", "nifty", "bse", "nse india", "sebi", "rupee",
        "inr", "dcb bank", "hdfc", "icici", "sbi bank", "axis bank", "kotak", "yes bank",
        "pakistan", "bangladesh", "dhaka", "karachi", "sri lanka", "wall street", "nasdaq",
        "free nepse stock research", "year by year", "top companies by market cap",
        "भारत", "भारतीय", "मुम्बई", "दिल्ली", "सेन्सेक्स", "निफ्टी"
    ]
    if any(b in combined for b in blocked_terms):
        return False

    nepal_markers = [
        "nepal", "nepse", "kathmandu", "sebon", "nrb", "rastra bank", "meroshare", "cdsc",
        "lalitpur", "pokhara", "biratnagar", "chitwan", "hydropower", "rupees", "npr", "crore", "arab",
        "nabil", "global ime", "nicasia", "nic asia", "nmb", "sanima", "prabhu", "siddhartha",
        "everest bank", "standard chartered", "himalayan bank", "kumari", "laxmi sunrise",
        "machhapuchchhre", "citizens bank", "prime commercial", "agricultural development bank",
        "nepal bank", "rastriya banijya", "muktinath", "garima", "shine resunga", "jyoti bikas",
        "shangrila", "kamana", "mahalaxmi", "lumbini", "chhimek", "nirdhan", "sana kisan",
        "deprosc", "swabalamban", "forward microfinance", "nepal life", "national life",
        "lic nepal", "asian life", "surya jyoti", "himalayan everest", "sagarmatha lumbini",
        "shikhar insurance", "neco", "siddhartha premier", "igi prudential", "nlgi",
        "upper tamakoshi", "chilime", "butwal power", "arun valley", "sanima mai", "api power",
        "ngadi", "radhi", "rasuwagadhi", "sanjjen", "madhya bhotekoshi", "sahash urja",
        "mandakini", "super madi", "dordi", "singati", "mountain energy", "green ventures",
        "नेपाल", "नेप्से", "काठमाडौँ", "काठमाडौं", "सेबोन", "राष्ट्र बैंक", "मेरोसेयर",
        "ललितपुर", "पोखरा", "विराटनगर", "चितवन", "हाइड्रोपावर", "ब्रोकर", "आईपीओ", "लाभांश", "बोनस", "कारोबार"
    ]
    return any(m in combined for m in nepal_markers)


def extract_clean_sentences(raw_html, title="", source_name="", max_chars=1800, is_body=False):
    """Extract clean, uncut sentences and completely strip WordPress RSS boilerplate."""
    soup = BeautifulSoup(raw_html, "html.parser")
    text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()

    # Strip WordPress RSS feed footers & bracketed ellipses
    text = re.sub(r"Continue reading\s*[\"“].*?[\"”].*$", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"Continue reading.*$", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"The post\s+.*?\s+appeared first on\s+.*$", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"Read more.*$", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"\[\s*(?:\.\.\.|…)\s*\]", "", text).strip()

    for sep in [" - ", " | ", " – "]:
        if sep in text:
            parts = text.rsplit(sep, 1)
            if len(parts[1]) < 45:
                text = parts[0].strip()

    if title and text.lower().startswith(title.lower()):
        text = text[len(title):].lstrip(" :-–|")

    if source_name and text.lower().endswith(source_name.lower()):
        text = text[:-len(source_name)].rstrip(" :-–|")

    if not is_body:
        return text[:max_chars].strip()

    # For body text: keep only complete sentences ending with proper punctuation
    sentences = re.split(r"(?<=[।.!?])\s+", text)
    selected = []
    char_count = 0
    for s in sentences:
        s = s.strip()
        if len(s) < 20:
            continue
        if not s.endswith(("।", ".", "!", "?")):
            continue
        if any(junk in s.lower() for junk in ["continue reading", "appeared first on", "read more", "click here"]):
            continue
        if char_count + len(s) <= max_chars:
            selected.append(s)
            char_count += len(s)
        else:
            break

    return " ".join(selected).strip()


def publish_message(text, reply_markup=None):
    """Send message to Admin Private Bot AND Auto-Publish to Public Channel (Max 4096 chars)."""
    if not BOT_TOKEN:
        print("CRITICAL: TELEGRAM_BOT_TOKEN missing in GitHub Secrets.")
        return False

    if len(text) > 4000:
        text = text[:3990].rsplit(" ", 1)[0]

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


# 1. Market Pulse, Sector Rotation, Top Movers & Smart Money / Volume Indicators
def build_market_and_indicator_posts(is_closing=False):
    posts = []
    try:
        from nepse_scraper import Nepse_scraper

        scraper = Nepse_scraper()
        summary = scraper.get_market_summary()
        gainers = scraper.get_top_gainers()[:7]
        losers = scraper.get_top_losers()[:7]
        sub_indices = scraper.get_sub_indices()
        turnover_stocks = scraper.get_top_turnover()[:7]
        volume_stocks = scraper.get_top_volume()[:5] if hasattr(scraper, "get_top_volume") else []

        if summary and gainers:
            title = "🏁 NEPSE MARKET CLOSING REPORT" if is_closing else "📊 NEPSE LIVE MARKET & SECTOR PULSE"
            msg = f"{title}\n🕒 {current_time_str}\n\n"
            msg += f"📈 NEPSE Index: {summary.get('NEPSE Index', 'N/A')}\n"
            msg += f"💰 Total Turnover: Rs. {summary.get('Total Turnover Rs:', 'N/A')}\n"
            msg += f"🔄 Traded Shares: {summary.get('Total Traded Shares', 'N/A')}\n"
            msg += f"🧾 Total Transactions: {summary.get('Total Transactions', 'N/A')}\n\n"

            if sub_indices:
                msg += "🏛 Sector Rotation (Sub-Indices):\n"
                for sec in sub_indices[:10]:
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

            msg += f"\n📡 Source: Nepal Stock Exchange (NEPSE)\n👉 {CHANNEL_USERNAME}"
            posts.append((msg, None))

            if turnover_stocks:
                ind_msg = f"📡 SMART MONEY, TURNOVER & VOLUME RADAR\n🕒 {current_time_str}\n\n"
                ind_msg += "💎 Top High-Turnover Stocks (Institutional Activity):\n"
                for t in turnover_stocks:
                    sym = t.get("symbol", "")
                    ltp = t.get("ltp", "")
                    turn = t.get("turnover", "")
                    ind_msg += f"• {sym} — LTP: Rs. {ltp} | Turnover: Rs. {turn}\n"

                if volume_stocks:
                    ind_msg += "\n📦 Top High-Volume Traded Shares:\n"
                    for v in volume_stocks:
                        ind_msg += f"• {v.get('symbol', '')}: {v.get('shareTraded', '')} Kitta (LTP: Rs. {v.get('ltp', '')})\n"

                ind_msg += "\n📊 Technical & Trading Note:\n"
                ind_msg += "• High turnover paired with green closing signals strong institutional accumulation.\n"
                ind_msg += "• Check 14-day RSI, MACD crossover, and key support zones before taking entries.\n"
                ind_msg += f"\n📡 Source: NEPSE Live Floor & Market Data\n👉 {CHANNEL_USERNAME}"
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
            for r in tables[0].find_all("tr")[1:8]:
                cols = [c.text.strip() for c in r.find_all("td")]
                if len(cols) >= 4:
                    msg += f"• {cols[0]}: Rs. {cols[1]} ({cols[3]}%)\n"
            msg += f"\n📡 Source: ShareSansar / NEPSE\n👉 {CHANNEL_USERNAME}"
            posts.append((msg, None))
            return posts, None
        return [], "ShareSansar market table unavailable."
    except Exception as e:
        return [], f"Market Scraper Error | Primary: {primary_err} | Fallback: {e}"


# 2. Proposed Dividends (Bonus + Cash)
def scrape_proposed_dividends(history):
    url = "https://www.sharesansar.com/proposed-dividend"
    posts = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        table = soup.find("table")
        if not table:
            return [], "Dividend table not found on ShareSansar."
        for r in table.find_all("tr")[1:10]:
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
                        f"📡 Source: ShareSansar / NEPSE Notice\n"
                        f"👉 {CHANNEL_USERNAME}"
                    )
                    posts.append((post, None))
        return posts, None
    except Exception as e:
        return [], f"Dividend Scraper Error: {e}"


# 3. Open IPO / FPO / Right Share with Direct MeroShare Application Form Button
def scrape_open_issues(history):
    url = "https://www.sharesansar.com/existing-issues"
    posts = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        table = soup.find("table")
        if not table:
            return [], "Existing issues table not found on ShareSansar."
        for r in table.find_all("tr")[1:10]:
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
                            f"📡 Source: CDSC / ShareSansar Issue Portal\n"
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
        for r in table.find_all("tr")[1:8]:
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
                        f"📡 Source: NEPSE Corporate Disclosure / ShareSansar\n"
                        f"👉 {CHANNEL_USERNAME}"
                    )
                    posts.append((post, None))
        return posts, None
    except Exception as e:
        return [], f"AGM Scraper Error: {e}"


# 5. Direct Nepali Business & Share Market Portals (Full Detailed Summaries Only - Zero Empty Titles)
def scrape_curated_business_news(history):
    feeds = [
        ("Arthasarokar", "https://arthasarokar.com/feed"),
        ("Bizshala", "https://bizshala.com/feed"),
        ("Arthapath", "https://www.arthapath.com/feed"),
        ("Clickmandu", "https://clickmandu.com/feed"),
        ("MeroLagani", "https://merolagani.com/handlers/rss.ashx"),
        ("BikashNews", "https://www.bikashnews.com/feed"),
        ("Arthadabali", "https://arthadabali.com/feed"),
        ("Karobar Daily", "https://www.karobardaily.com/feed"),
        ("NepseAlpha", "https://nepsealpha.com/feed"),
        ("ShareSansar", "https://www.sharesansar.com/rss"),
    ]
    keywords = [
        "ipo", "fpo", "dividend", "bonus", "right", "book close", "agm", "result", "allotment",
        "nepse", "sebon", "nrb", "monetary", "interest", "merger", "profit", "quarterly", "eps",
        "hydro", "hydropower", "bank", "broker", "microfinance", "insurance", "liquidity", "cd ratio",
        "लाभांश", "बोनस", "हकप्रद", "आईपीओ", "नतिजा", "बाँडफाँड", "नेप्से", "सेबोन", "मौद्रिक",
        "ब्याजदर", "नाफा", "वित्तीय", "बैंक", "हाइड्रोपावर", "ब्रोकर", "लगानीकर्ता", "पुँजीबजार", "कारोबार",
    ]
    result_keywords = ["result", "allotment", "नतिजा", "बाँडफाँड"]

    individual_posts = []
    feed_errors = []

    for source_name, feed_url in feeds:
        try:
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                continue
            for entry in feed.entries[:10]:
                if not is_within_recent_hours(entry, hours=14):
                    continue

                raw_title = entry.get("title", "").strip()
                raw_summary = entry.get("summary", "") or entry.get("description", "")

                title = extract_clean_sentences(raw_title, source_name=source_name, max_chars=300, is_body=False)
                if not title or len(title) < 15:
                    continue

                clean_body = extract_clean_sentences(raw_summary, title=title, source_name=source_name, max_chars=1800, is_body=True)

                # Strictly reject any post without a rich, full body paragraph (minimum 90 chars)
                if not clean_body or len(clean_body) < 90:
                    continue

                if not is_strictly_nepali_market_news(title, clean_body):
                    continue

                h = get_hash(title.lower())
                if h in history:
                    continue

                title_lower = title.lower()
                if any(k in title_lower for k in keywords):
                    history.append(h)

                    is_ipo_result = ("ipo" in title_lower or "आईपीओ" in title_lower) and any(
                        rk in title_lower for rk in result_keywords
                    )

                    if is_ipo_result:
                        post = (
                            f"🎊 IPO RESULT / ALLOTMENT PUBLISHED\n\n"
                            f"📌 {title}\n\n"
                            f"📝 {clean_body}\n\n"
                            f"📡 Source: {source_name}\n"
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
                            f"📌 {title}\n\n"
                            f"📝 {clean_body}\n\n"
                            f"📡 Source: {source_name}\n"
                            f"👉 {CHANNEL_USERNAME}"
                        )
                        individual_posts.append((post, None))

                    if len(individual_posts) >= 8:
                        return individual_posts, feed_errors
        except Exception as e:
            feed_errors.append(f"Feed Error ({source_name}): {e}")

    return individual_posts, feed_errors


def main():
    history = load_history()
    errors = []
    post_queue = []

    weekday = now.weekday()  # Sun=6, Mon=0, Tue=1, Wed=2, Thu=3
    is_market_day = weekday in [6, 0, 1, 2, 3]
    hour = now.hour

    # Live Market & Volume Radar during market hours (11 AM - 4 PM)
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

    # Always ensure at least Market Closing Summary & Smart Money Radar is posted if queue is empty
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
