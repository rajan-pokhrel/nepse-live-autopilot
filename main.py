import os
import json
import hashlib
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


def send_telegram_post(text):
    if not BOT_TOKEN or not ADMIN_CHAT_ID:
        print("CRITICAL: TELEGRAM_BOT_TOKEN or ADMIN_CHAT_ID missing in GitHub Secrets.")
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


# 1. Live Market Pulse & Closing Master Summary (with Sector & Momentum)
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
            title = "🏁 <b>NEPSE MARKET CLOSING SUMMARY</b>" if is_closing else "📊 <b>NEPSE LIVE MARKET PULSE</b>"
            msg = f"{title}\n🕒 <i>{current_time_str}</i>\n\n"
            msg += f"📈 <b>NEPSE Index:</b> {summary.get('NEPSE Index', 'N/A')}\n"
            msg += f"💰 <b>Total Turnover:</b> Rs. {summary.get('Total Turnover Rs:', 'N/A')}\n"
            msg += f"🔄 <b>Traded Shares:</b> {summary.get('Total Traded Shares', 'N/A')}\n\n"

            if is_closing and sub_indices:
                msg += "🏛 <b>Sector Performance:</b>\n"
                for sec in sub_indices[:6]:
                    sec_name = sec.get("index", "Sector")
                    sec_chg = sec.get("percentageChange", 0)
                    icon = "🟢" if float(sec_chg) >= 0 else "🔴"
                    msg += f"{icon} {sec_name}: <b>{sec_chg}%</b>\n"
                msg += "\n"

            msg += "🚀 <b>Top Gainers (Momentum):</b>\n"
            for g in gainers:
                msg += f"• <b>{g.get('symbol')}</b>: Rs. {g.get('ltp')} (+{g.get('percentageChange')}%)\n"

            msg += "\n🔻 <b>Top Losers:</b>\n"
            for l in losers:
                msg += f"• <b>{l.get('symbol')}</b>: Rs. {l.get('ltp')} ({l.get('percentageChange')}%)\n"

            msg += f"\n🔔 Daily NEPSE Alerts & Analysis:\n👉 {CHANNEL_USERNAME}"
            return msg, None
    except Exception as e:
        primary_err = str(e)
    else:
        primary_err = None

    # Fallback Source: Direct HTML Scrape from ShareSansar
    try:
        res = requests.get("https://www.sharesansar.com/market", headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        index_box = soup.find("div", class_="mu-price")
        nepse_val = index_box.text.strip() if index_box else "Market Update"
        tables = soup.find_all("table")
        if tables:
            title = "🏁 <b>NEPSE CLOSING SNAPSHOT</b>" if is_closing else "📊 <b>NEPSE MARKET SNAPSHOT</b>"
            msg = f"{title}\n🕒 <i>{current_time_str}</i>\n"
            msg += f"📈 <b>Index:</b> {nepse_val}\n\n🚀 <b>Top Movers:</b>\n"
            for r in tables[0].find_all("tr")[1:6]:
                cols = [c.text.strip() for c in r.find_all("td")]
                if len(cols) >= 4:
                    msg += f"• <b>{cols[0]}</b>: Rs. {cols[1]} ({cols[3]}%)\n"
            msg += f"\n🔔 Daily NEPSE Alerts:\n👉 {CHANNEL_USERNAME}"
            return msg, None
    except Exception as e:
        return None, f"Market Scraper Error (Primary: {primary_err} | Fallback: {e})"

    return None, None


# 2. Proposed Dividends (Bonus & Cash)
def scrape_proposed_dividends(history):
    url = "https://www.sharesansar.com/proposed-dividend"
    new_dividends = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        table = soup.find("table")
        if not table:
            return [], "Dividend table structure changed on ShareSansar."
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
        return new_dividends, None
    except Exception as e:
        return [], f"Dividend Scraper Error: {e}"


# 3. Open IPO / FPO / Right Shares
def scrape_open_issues(history):
    url = "https://www.sharesansar.com/existing-issues"
    open_list = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        table = soup.find("table")
        if not table:
            return [], None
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
        return open_list, None
    except Exception as e:
        return [], f"IPO Scraper Error: {e}"


# 4. Book Closure & AGM Alerts
def scrape_agm_book_close(history):
    url = "https://www.sharesansar.com/agm-list"
    alerts = []
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        table = soup.find("table")
        if not table:
            return [], None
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
        return alerts, None
    except Exception as e:
        return [], f"AGM Scraper Error: {e}"


# 5. Curated NEPSE, IPO Result, SEBON, NRB & Economy News
def scrape_all_news(history):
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

    general_news = []
    ipo_results = []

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

                title_lower = title.lower()
                if any(k in title_lower for k in keywords):
                    history.append(h)
                    # Separate high-viral IPO Result news
                    if ("ipo" in title_lower or "आईपीओ" in title_lower) and any(rk in title_lower for rk in result_keywords):
                        ipo_results.append(f"🎉 <a href='{link}'>{title}</a>")
                    else:
                        if len(general_news) < 7:
                            general_news.append(f"🔹 <a href='{link}'>{title}</a>")
        except Exception as e:
            print(f"Feed error ({feed_url}): {e}")

    return ipo_results, general_news


def main():
    history = load_history()
    errors = []

    weekday = now.weekday()  # Sun=6, Mon=0, Tue=1, Wed=2, Thu=3
    is_market_day = weekday in [6, 0, 1, 2, 3]
    hour, minute = now.hour, now.minute

    # 1. Live Market Update (Every 30 mins) & Closing Master Summary (3:15 PM - 3:30 PM NPT)
    if is_market_day:
        if hour == 15 and (15 <= minute < 30):
            closing_msg, err = scrape_market_data(is_closing=True)
            if closing_msg:
                send_telegram_post(closing_msg)
            if err:
                errors.append(err)
        elif (11 <= hour <= 14) and (minute < 15 or (30 <= minute < 45)):
            live_msg, err = scrape_market_data(is_closing=False)
            if live_msg:
                send_telegram_post(live_msg)
            if err:
                errors.append(err)

    # 2. New Dividend Alert
    dividends, err = scrape_proposed_dividends(history)
    if err:
        errors.append(err)
    if dividends:
        div_msg = "🚨 <b>NEW DIVIDEND ANNOUNCEMENT</b>\n\n"
        div_msg += "\n\n".join(dividends)
        div_msg += f"\n\n🔔 Join for instant NEPSE alerts:\n👉 {CHANNEL_USERNAME}"
        send_telegram_post(div_msg)

    # 3. Open IPO / Right Share Alert
    open_issues, err = scrape_open_issues(history)
    if err:
        errors.append(err)
    if open_issues:
        ipo_msg = "📢 <b>OPEN IPO / SHARE ISSUE ALERT</b>\n\n"
        ipo_msg += "\n\n".join(open_issues)
        ipo_msg += f"\n\n🔔 Never miss an IPO:\n👉 {CHANNEL_USERNAME}"
        send_telegram_post(ipo_msg)

    # 4. Book Closure & AGM Alert
    agm_alerts, err = scrape_agm_book_close(history)
    if err:
        errors.append(err)
    if agm_alerts:
        agm_msg = "🗓 <b>BOOK CLOSURE & AGM ALERT</b>\n\n"
        agm_msg += "\n\n".join(agm_alerts)
        agm_msg += f"\n\n🔔 Stay ahead in the market:\n👉 {CHANNEL_USERNAME}"
        send_telegram_post(agm_msg)

    # 5. Viral IPO Result Alert (with Direct CDSC Check Link)
    ipo_results, general_news = scrape_all_news(history)
    if ipo_results:
        res_msg = "🎊 <b>IPO RESULT / ALLOTMENT PUBLISHED!</b>\n\n"
        res_msg += "\n\n".join(ipo_results)
        res_msg += "\n\n🔗 <b>Check Result Directly:</b> https://iporesult.cdsc.com.np"
        res_msg += f"\n\n👉 {CHANNEL_USERNAME}"
        send_telegram_post(res_msg)

    # 6. Curated NEPSE, SEBON, NRB & Economy News Digest
    if general_news:
        news_msg = f"📰 <b>NEPSE & SHARE MARKET DIGEST</b>\n🕒 <i>{current_time_str}</i>\n\n"
        news_msg += "\n\n".join(general_news)
        news_msg += f"\n\n🔔 Forward & Share with fellow investors:\n👉 {CHANNEL_USERNAME}"
        send_telegram_post(news_msg)

    # 7. Self-Healing Diagnostic Alert (Only notifies you if a scraper breaks)
    if errors:
        health_key = get_hash(f"ERR_{now.strftime('%Y-%m-%d')}_{errors[0][:25]}")
        if health_key not in history:
            history.append(health_key)
            err_msg = "⚠️ <b>BOT HEALTH WARNING</b>\n\n" + "\n".join(f"• {e}" for e in errors)
            send_telegram_post(err_msg)

    save_history(history)


if __name__ == "__main__":
    main()
