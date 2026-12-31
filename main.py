import os
import json
import hashlib
import requests
import feedparser
from bs4 import BeautifulSoup
from datetime import datetime
import pytz

# Automatically fetched from GitHub Secrets (Do NOT hardcode tokens here)
BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID")
HISTORY_FILE = "data/history.json"
CHANNEL_USERNAME = "@NEPSESMARTUPDATES"

# Nepal Standard Time (NPT)
nepal_tz = pytz.timezone("Asia/Kathmandu")
now = datetime.now(nepal_tz)
current_time_str = now.strftime("%Y-%m-%d %I:%M %p")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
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
        json.dump(history[-500:], f, ensure_ascii=False, indent=2)


def get_hash(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def send_telegram_post(text):
    if not BOT_TOKEN or not ADMIN_CHAT_ID:
        print("ERROR: TELEGRAM_BOT_TOKEN or ADMIN_CHAT_ID missing in GitHub Secrets.")
        return False

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": ADMIN_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        res = requests.post(url, json=payload, timeout=20)
        if res.status_code != 200:
            print(f"Telegram API Error: {res.text}")
        return res.status_code == 200
    except Exception as e:
        print(f"Telegram Connection Error: {e}")
        return False


# 1. Live Market Summary (NEPSE Index, Turnover, Top Gainers & Losers)
def scrape_live_market():
    try:
        from nepse_scraper import Nepse_scraper

        scraper = Nepse_scraper()
        summary = scraper.get_market_summary()
        gainers = scraper.get_top_gainers()[:4]
        losers = scraper.get_top_losers()[:4]

        if summary and gainers:
            msg = f"📊 <b>NEPSE LIVE MARKET PULSE</b>\n🕒 <i>{current_time_str}</i>\n\n"
            msg += f"📈 <b>NEPSE Index:</b> {summary.get('NEPSE Index', 'N/A')}\n"
            msg += f"💰 <b>Turnover:</b> Rs. {summary.get('Total Turnover Rs:', 'N/A')}\n\n"
            msg += "🚀 <b>Top Gainers:</b>\n"
            for g in gainers:
                msg += f"• <b>{g.get('symbol')}</b>: Rs. {g.get('ltp')} (+{g.get('percentageChange')}%)\n"
            msg += "\n🔻 <b>Top Losers:</b>\n"
            for l in losers:
                msg += f"• <b>{l.get('symbol')}</b>: Rs. {l.get('ltp')} ({l.get('percentageChange')}%)\n"
            msg += f"\n🔔 Join for daily NEPSE updates:\n👉 {CHANNEL_USERNAME}"
            return msg
    except Exception as e:
        print(f"Primary market scraper skipped: {e}")

    # Fallback: Direct HTML Scrape from ShareSansar
    try:
        res = requests.get("https://www.sharesansar.com/market", headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        index_box = soup.find("div", class_="mu-price")
        nepse_val = index_box.text.strip() if index_box else "Live Update"
        tables = soup.find_all("table")
        if tables:
            msg = f"📊 <b>NEPSE MARKET SNAPSHOT</b>\n🕒 <i>{current_time_str}</i>\n"
            msg += f"📈 <b>Index:</b> {nepse_val}\n\n🚀 <b>Top Movers:</b>\n"
            for r in tables[0].find_all("tr")[1:5]:
                cols = [c.text.strip() for c in r.find_all("td")]
                if len(cols) >= 4:
                    msg += f"• <b>{cols[0]}</b>: Rs. {cols[1]} ({cols[3]}%)\n"
            msg += f"\n🔔 Join for daily NEPSE updates:\n👉 {CHANNEL_USERNAME}"
            return msg
    except Exception as e:
        print(f"Fallback market scraper error: {e}")
    return None


# 2. Proposed Dividends (Bonus & Cash)
def scrape_proposed_dividends(history):
    url = "https://www.sharesansar.com/proposed-dividend"
    new_dividends = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        table = soup.find("table")
        if not table:
            return []
        for r in table.find_all("tr")[1:8]:
            cols = [c.text.strip() for c in r.find_all("td")]
            if len(cols) >= 6:
                symbol, company, bonus, cash, total = cols[1], cols[2], cols[3], cols[4], cols[5]
                fy = cols[6] if len(cols) > 6 else ""
                key = get_hash(f"DIV_{symbol}_{total}_{fy}")
                if key not in history:
                    history.append(key)
                    new_dividends.append(
                        f"🎁 <b>{symbol}</b> — {company}\n"
                        f"   • Bonus: <b>{bonus}%</b> | Cash: <b>{cash}%</b> | Total: <b>{total}%</b> ({fy})"
                    )
    except Exception as e:
        print(f"Dividend scrape error: {e}")
    return new_dividends


# 3. Open IPO / FPO / Right Shares
def scrape_open_issues(history):
    url = "https://www.sharesansar.com/existing-issues"
    open_list = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        table = soup.find("table")
        if not table:
            return []
        for r in table.find_all("tr")[1:8]:
            cols = [c.text.strip() for c in r.find_all("td")]
            if len(cols) >= 6:
                symbol, company, units = cols[1], cols[2], cols[3]
                close_date = cols[6] if len(cols) > 6 else "N/A"
                status = cols[-1] if cols else ""
                if "open" in status.lower():
                    key = get_hash(f"IPO_{symbol}_{close_date}")
                    if key not in history:
                        history.append(key)
                        open_list.append(
                            f"📌 <b>{symbol}</b> — {company}\n"
                            f"   • Units: {units} | Closing Date: <b>{close_date}</b>"
                        )
    except Exception as e:
        print(f"IPO scrape error: {e}")
    return open_list


# 4. Book Closure & AGM Alerts
def scrape_agm_book_close(history):
    url = "https://www.sharesansar.com/agm-list"
    alerts = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        table = soup.find("table")
        if not table:
            return []
        for r in table.find_all("tr")[1:6]:
            cols = [c.text.strip() for c in r.find_all("td")]
            if len(cols) >= 5:
                symbol, company, agm_date, book_close = cols[1], cols[2], cols[3], cols[4]
                key = get_hash(f"AGM_{symbol}_{book_close}")
                if key not in history:
                    history.append(key)
                    alerts.append(
                        f"📅 <b>{symbol}</b> — {company}\n"
                        f"   • Book Close: <b>{book_close}</b> | AGM Date: <b>{agm_date}</b>"
                    )
    except Exception as e:
        print(f"AGM scrape error: {e}")
    return alerts


# 5. All-in-One NEPSE, SEBON, NRB, IPO Result & Economy News
def scrape_all_news(history):
    feeds = [
        "https://arthasarokar.com/feed",
        "https://bizshala.com/feed",
        "https://www.arthapath.com/feed",
        "https://clickmandu.com/feed",
        "https://news.google.com/rss/search?q=NEPSE+OR+IPO+Nepal+OR+SEBON+OR+Dividend+Nepal&hl=en-NP&gl=NP&ceid=NP:en",
        "https://news.google.com/rss/search?q=नेप्से+OR+आईपीओ+OR+लाभांश+OR+सेबोन&hl=ne&gl=NP&ceid=NP:ne",
    ]
    keywords = [
        "ipo", "fpo", "dividend", "bonus", "right", "book close", "agm", "result", "allotment",
        "nepse", "sebon", "nrb", "monetary", "interest", "merger", "profit", "quarterly", "eps",
        "लाभांश", "बोनस", "हकप्रद", "आईपीओ", "नतिजा", "बाँडफाँड", "नेप्से", "सेबोन", "मौद्रिक", "ब्याजदर", "नाफा", "वित्तीय",
    ]
    collected = []
    for feed_url in feeds:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries[:10]:
                title = entry.get("title", "").strip()
                link = entry.get("link", "").strip()
                if not link:
                    continue
                h = get_hash(link)
                if h in history:
                    continue
                if any(k in title.lower() for k in keywords):
                    history.append(h)
                    collected.append(f"🔹 <a href='{link}'>{title}</a>")
                    if len(collected) >= 7:
                        return collected
        except Exception as e:
            print(f"Feed error ({feed_url}): {e}")
    return collected


def main():
    history = load_history()
    weekday = now.weekday()  # Sun=6, Mon=0, Tue=1, Wed=2, Thu=3
    is_market_day = weekday in [6, 0, 1, 2, 3]
    hour, minute = now.hour, now.minute

    # 1. Live Market Update during trading hours (11:00 AM - 3:15 PM NPT)
    if is_market_day and (11 <= hour <= 15):
        if minute < 15 or (30 <= minute < 45):
            market_msg = scrape_live_market()
            if market_msg:
                send_telegram_post(market_msg)

    # 2. New Dividend Alert
    dividends = scrape_proposed_dividends(history)
    if dividends:
        div_msg = "🚨 <b>NEW DIVIDEND ANNOUNCEMENT</b>\n\n"
        div_msg += "\n\n".join(dividends)
        div_msg += f"\n\n🔔 Join for instant alerts:\n👉 {CHANNEL_USERNAME}"
        send_telegram_post(div_msg)

    # 3. Open IPO / Right Share Alert
    open_issues = scrape_open_issues(history)
    if open_issues:
        ipo_msg = "📢 <b>OPEN IPO / SHARE ISSUE ALERT</b>\n\n"
        ipo_msg += "\n\n".join(open_issues)
        ipo_msg += f"\n\n🔔 Don't miss any IPO:\n👉 {CHANNEL_USERNAME}"
        send_telegram_post(ipo_msg)

    # 4. Book Closure & AGM Alert
    agm_alerts = scrape_agm_book_close(history)
    if agm_alerts:
        agm_msg = "🗓 <b>BOOK CLOSURE & AGM ALERT</b>\n\n"
        agm_msg += "\n\n".join(agm_alerts)
        agm_msg += f"\n\n🔔 Stay updated:\n👉 {CHANNEL_USERNAME}"
        send_telegram_post(agm_msg)

    # 5. Curated NEPSE, IPO Result & Economy News
    news_items = scrape_all_news(history)
    if news_items:
        news_msg = f"📰 <b>NEPSE & SHARE MARKET DIGEST</b>\n🕒 <i>{current_time_str}</i>\n\n"
        news_msg += "\n\n".join(news_items)
        news_msg += f"\n\n🔔 Forward & Share with investors:\n👉 {CHANNEL_USERNAME}"
        send_telegram_post(news_msg)

    save_history(history)


if __name__ == "__main__":
    main()
