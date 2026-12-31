import os
import json
import hashlib
import time
import requests
import feedparser
from bs4 import BeautifulSoup
from datetime import datetime
import pytz

# Credentials fetched automatically from GitHub Secrets
BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID")
HISTORY_FILE = "data/history.json"
CHANNEL_USERNAME = "@NEPSESMARTUPDATES"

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
        json.dump(history[-600:], f, ensure_ascii=False, indent=2)


def get_hash(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def clean_text(raw_text):
    """Remove HTML tags and source suffixes so only clean plain text remains."""
    soup = BeautifulSoup(raw_text, "html.parser")
    text = soup.get_text(" ", strip=True)
    # Remove trailing portal names like ' - ShareSansar' or ' | Arthasarokar'
    for sep in [" - ", " | ", " – "]:
        if sep in text:
            parts = text.rsplit(sep, 1)
            if len(parts[1]) < 35:
                text = parts[0].strip()
    return text


def send_telegram_post(text):
    if not BOT_TOKEN or not ADMIN_CHAT_ID:
        print("CRITICAL: TELEGRAM_BOT_TOKEN or ADMIN_CHAT_ID missing in GitHub Secrets.")
        return False

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": ADMIN_CHAT_ID,
        "text": text,
        "disable_web_page_preview": True,
    }
    try:
        res = requests.post(url, json=payload, timeout=20)
        if res.status_code != 200:
            print(f"Telegram API Error: {res.text}")
        time.sleep(1.5)  # Prevent Telegram rate limit when sending individual posts
        return res.status_code == 200
    except Exception as e:
        print(f"Telegram Connection Error: {e}")
        return False


# 1. Live Market Summary (Clean Plain Text)
def scrape_market_data(is_closing=False):
    # Primary Source: nepse-scraper
    try:
        from nepse_scraper import Nepse_scraper

        scraper = Nepse_scraper()
        summary = scraper.get_market_summary()
        gainers = scraper.get_top_gainers()[:5]
        losers = scraper.get_top_losers()[:5]
        sub_indices = scraper.get_sub_indices()

        if summary and gainers:
            title = "🏁 NEPSE MARKET CLOSING SUMMARY" if is_closing else "📊 NEPSE LIVE MARKET UPDATE"
            msg = f"{title}\n🕒 {current_time_str}\n\n"
            msg += f"📈 NEPSE Index: {summary.get('NEPSE Index', 'N/A')}\n"
            msg += f"💰 Total Turnover: Rs. {summary.get('Total Turnover Rs:', 'N/A')}\n"
            msg += f"🔄 Traded Shares: {summary.get('Total Traded Shares', 'N/A')}\n\n"

            if is_closing and sub_indices:
                msg += "🏛 Sector Performance:\n"
                for sec in sub_indices[:6]:
                    sec_name = sec.get("index", "Sector")
                    sec_chg = sec.get("percentageChange", 0)
                    icon = "🟢" if float(sec_chg) >= 0 else "🔴"
                    msg += f"{icon} {sec_name}: {sec_chg}%\n"
                msg += "\n"

            msg += "🚀 Top Gainers:\n"
            for g in gainers:
                msg += f"• {g.get('symbol')}: Rs. {g.get('ltp')} (+{g.get('percentageChange')}%)\n"

            msg += "\n🔻 Top Losers:\n"
            for l in losers:
                msg += f"• {l.get('symbol')}: Rs. {l.get('ltp')} ({l.get('percentageChange')}%)\n"

            msg += f"\n🔔 Join for daily NEPSE updates:\n👉 {CHANNEL_USERNAME}"
            return msg, None
    except Exception as e:
        primary_err = str(e)
    else:
        primary_err = None

    # Fallback Source: ShareSansar HTML Scrape
    try:
        res = requests.get("https://www.sharesansar.com/market", headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        index_box = soup.find("div", class_="mu-price")
        nepse_val = index_box.text.strip() if index_box else "Market Update"
        tables = soup.find_all("table")
        if tables:
            title = "🏁 NEPSE CLOSING SNAPSHOT" if is_closing else "📊 NEPSE MARKET SNAPSHOT"
            msg = f"{title}\n🕒 {current_time_str}\n"
            msg += f"📈 Index: {nepse_val}\n\n🚀 Top Movers:\n"
            for r in tables[0].find_all("tr")[1:6]:
                cols = [c.text.strip() for c in r.find_all("td")]
                if len(cols) >= 4:
                    msg += f"• {cols[0]}: Rs. {cols[1]} ({cols[3]}%)\n"
            msg += f"\n🔔 Join for daily NEPSE updates:\n👉 {CHANNEL_USERNAME}"
            return msg, None
        return None, "ShareSansar market table not found."
    except Exception as e:
        return None, f"Market Scraper Failed | Primary: {primary_err} | Fallback: {e}"


# 2. Proposed Dividends (Individual Clean Posts)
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
                    posts.append(post)
        return posts, None
    except Exception as e:
        return [], f"Dividend Scraper Error: {e}"


# 3. Open IPO / FPO / Right Shares (Individual Clean Posts)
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
                            f"🔔 Never miss an IPO:\n👉 {CHANNEL_USERNAME}"
                        )
                        posts.append(post)
        return posts, None
    except Exception as e:
        return [], f"IPO Scraper Error: {e}"


# 4. Book Closure & AGM Alerts (Individual Clean Posts)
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
                    posts.append(post)
        return posts, None
    except Exception as e:
        return [], f"AGM Scraper Error: {e}"


# 5. Individual Clean Plain-Text News Posts (No Links)
def scrape_individual_news(history):
    feeds = [
        "https://arthasarokar.com/feed",
        "https://bizshala.com/feed",
        "https://www.arthapath.com/feed",
        "https://clickmandu.com/feed",
        "https://news.google.com/rss/search?q=NEPSE+OR+IPO+Nepal+OR+SEBON+OR+Dividend+Nepal&hl=en-NP&gl=NP&ceid=NP:en",
        "https://news.google.com/rss/search?q=नेप्से+OR+आईपीओ+OR+लाभांश+OR+सेबोन+OR+बाँडफाँड&hl=ne&gl=NP&ceid=NP:ne",
    ]
    keywords = [
        "ipo", "fpo", "dividend", "bonus", "right", "book close", "agm", "result", "allotment",
        "nepse", "sebon", "nrb", "monetary", "interest", "merger", "profit", "quarterly", "eps",
        "लाभांश", "बोनस", "हकप्रद", "आईपीओ", "नतिजा", "बाँडफाँड", "नेप्से", "सेबोन", "मौद्रिक", "ब्याजदर", "नाफा", "वित्तीय",
    ]
    result_keywords = ["result", "allotment", "नतिजा", "बाँडफाँड"]

    individual_posts = []
    feed_errors = []

    for feed_url in feeds:
        try:
            feed = feedparser.parse(feed_url)
            if not feed.entries:
                continue
            for entry in feed.entries[:8]:
                raw_title = entry.get("title", "").strip()
                raw_summary = entry.get("summary", "") or entry.get("description", "")

                title = clean_text(raw_title)
                summary = clean_text(raw_summary)

                if not title or len(title) < 12:
                    continue

                h = get_hash(title.lower())
                if h in history:
                    continue

                title_lower = title.lower()
                if any(k in title_lower for k in keywords):
                    history.append(h)

                    # Clean short summary without links
                    short_detail = ""
                    if summary and summary.lower() != title_lower and len(summary) > 25:
                        trimmed = summary[:240].rsplit(" ", 1)[0]
                        short_detail = f"\n\n📝 {trimmed}..."

                    is_ipo_result = ("ipo" in title_lower or "आईपीओ" in title_lower) and any(
                        rk in title_lower for rk in result_keywords
                    )

                    if is_ipo_result:
                        post = (
                            f"🎊 IPO RESULT / ALLOTMENT UPDATE\n\n"
                            f"📌 {title}{short_detail}\n\n"
                            f"ℹ️ Check your result on CDSC MeroShare IPO Result portal.\n"
                            f"👉 {CHANNEL_USERNAME}"
                        )
                    else:
                        post = (
                            f"📰 NEPSE & MARKET UPDATE\n\n"
                            f"📌 {title}{short_detail}\n\n"
                            f"🔔 Join for clean & fast updates:\n👉 {CHANNEL_USERNAME}"
                        )

                    individual_posts.append(post)
                    if len(individual_posts) >= 5:
                        return individual_posts, feed_errors
        except Exception as e:
            feed_errors.append(f"RSS Feed Error ({feed_url}): {e}")

    return individual_posts, feed_errors


def main():
    history = load_history()
    errors = []
    sent_count = 0

    weekday = now.weekday()  # Sun=6, Mon=0, Tue=1, Wed=2, Thu=3
    is_market_day = weekday in [6, 0, 1, 2, 3]
    hour = now.hour

    # 1. Market Update (During Market Hours 11 AM - 3 PM & Closing Summary at 3 PM - 4 PM)
    if is_market_day and (11 <= hour <= 16):
        is_closing = hour >= 15
        market_msg, err = scrape_market_data(is_closing=is_closing)
        if market_msg and send_telegram_post(market_msg):
            sent_count += 1
        if err:
            errors.append(err)

    # 2. Individual Dividend Posts
    div_posts, err = scrape_proposed_dividends(history)
    if err:
        errors.append(err)
    for post in div_posts:
        if send_telegram_post(post):
            sent_count += 1

    # 3. Individual Open IPO / Share Issue Posts
    ipo_posts, err = scrape_open_issues(history)
    if err:
        errors.append(err)
    for post in ipo_posts:
        if send_telegram_post(post):
            sent_count += 1

    # 4. Individual Book Closure & AGM Posts
    agm_posts, err = scrape_agm_book_close(history)
    if err:
        errors.append(err)
    for post in agm_posts:
        if send_telegram_post(post):
            sent_count += 1

    # 5. Individual Clean Plain-Text News Posts (1 by 1, zero links)
    news_posts, feed_errs = scrape_individual_news(history)
    errors.extend(feed_errs)
    for post in news_posts:
        if send_telegram_post(post):
            sent_count += 1

    # 6. Fallback so no 2-hour cycle is completely empty
    if sent_count == 0:
        market_msg, err = scrape_market_data(is_closing=True)
        if market_msg:
            send_telegram_post(market_msg)
        elif err:
            errors.append(err)

    # 7. Detailed Error Report to Admin if any scraper fails
    if errors:
        error_report = "⚠️ SCRAPER DIAGNOSTIC REPORT\n"
        error_report += f"🕒 {current_time_str}\n\n"
        error_report += "\n".join(f"• {e}" for e in errors)
        send_telegram_post(error_report)

    save_history(history)


if __name__ == "__main__":
    main()
