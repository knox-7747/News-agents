import html
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Dict, List, Tuple
from urllib.parse import quote_plus

import feedparser
import requests
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

SENT_LINKS_FILE = Path(__file__).resolve().parent / "sent_links.json"
MAX_SENT_LINKS = 1000
REQUEST_TIMEOUT = 20
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

DIRECT_RSS_FEEDS: List[Tuple[str, str]] = [
    ("Tuổi Trẻ Giáo dục", "https://tuoitre.vn/rss/giao-duc.rss"),
    ("VnExpress Giáo dục", "https://vnexpress.net/rss/giao-duc.rss"),
    ("Thanh Niên Giáo dục", "https://thanhnien.vn/rss/giao-duc.rss"),
    ("Dân Trí Giáo dục", "https://dantri.com.vn/rss/giao-duc.rss"),
    ("VietnamNet Giáo dục", "https://vietnamnet.vn/rss/giao-duc.rss"),
]

GOOGLE_NEWS_QUERIES: List[Tuple[str, str]] = [
    (
        "Google News (ĐGNL)",
        '("đánh giá năng lực" OR "ĐGNL" OR "HSA" OR "V-ACT" OR "đánh giá tư duy" '
        'OR "TSA" OR "V-SAT" OR "VSAT" OR "đánh giá năng lực chuyên biệt" OR "SPT") when:1d',
    ),
    (
        "Google News (Tuyển sinh)",
        '("đề án tuyển sinh" OR "phương án tuyển sinh" OR "tuyển sinh đại học" '
        'OR "xét tuyển sớm" OR "xét tuyển đại học" OR "chỉ tiêu tuyển sinh") when:1d',
    ),
    (
        "Google News (Lịch thi & Điểm chuẩn)",
        '("lịch thi đánh giá năng lực" OR "lịch thi tốt nghiệp THPT" '
        'OR "điểm chuẩn đại học" OR "điểm sàn" OR "quy đổi điểm" '
        'OR "mở cổng đăng ký thi") when:1d',
    ),
]

KEYWORDS: List[str] = [
    "đánh giá năng lực",
    "đgnl",
    "hsa",
    "đhqg hà nội",
    "đhqghn",
    "v-act",
    "vact",
    "đhqg tp.hcm",
    "đhqg-hcm",
    "đánh giá tư duy",
    "tsa",
    "bách khoa hà nội",
    "v-sat",
    "vsat",
    "đánh giá năng lực chuyên biệt",
    "spt",
    "đề án tuyển sinh",
    "phương án tuyển sinh",
    "tuyển sinh đại học",
    "xét tuyển",
    "xét tuyển sớm",
    "học bạ",
    "lịch thi",
    "đăng ký thi",
    "điểm chuẩn",
    "điểm sàn",
    "nguyện vọng",
    "tốt nghiệp thpt",
    "chỉ tiêu",
    "lệ phí thi",
    "cấu trúc đề thi",
    "đề minh họa",
]

HTML_TAG_RE = re.compile(r"<[^>]+>")


def build_google_news_url(query: str) -> str:
    encoded_query = quote_plus(query)
    return f"https://news.google.com/rss/search?q={encoded_query}&hl=vi&gl=VN&ceid=VN:vi"


def load_sent_links() -> List[str]:
    if not SENT_LINKS_FILE.exists():
        return []
    try:
        data = json.loads(SENT_LINKS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(item) for item in data]
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Không đọc được %s (%s), khởi tạo danh sách rỗng.", SENT_LINKS_FILE, exc)
    return []


def save_sent_links(links: List[str]) -> None:
    trimmed = links[-MAX_SENT_LINKS:]
    SENT_LINKS_FILE.write_text(
        json.dumps(trimmed, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def clean_text(raw_html: str) -> str:
    unescaped = html.unescape(raw_html or "")
    return HTML_TAG_RE.sub(" ", unescaped).strip()


def matches_keywords(title: str, summary: str) -> bool:
    haystack = f"{clean_text(title)} {clean_text(summary)}".lower()
    return any(kw in haystack for kw in KEYWORDS)


def fetch_rss_entries(source_name: str, url: str) -> List[Dict[str, str]]:
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.error("Lỗi tải RSS [%s]: %s", source_name, exc)
        return []

    feed = feedparser.parse(resp.content)
    items: List[Dict[str, str]] = []
    for entry in feed.entries:
        title = (entry.get("title") or "").strip()
        link = (entry.get("link") or "").strip()
        summary = entry.get("summary") or entry.get("description") or ""
        if not title or not link:
            continue

        entry_source = source_name
        if hasattr(entry, "source") and isinstance(entry.source, dict):
            pub_title = (entry.source.get("title") or "").strip()
            if pub_title:
                entry_source = f"{source_name} - {pub_title}"

        items.append(
            {
                "title": title,
                "link": link,
                "summary": summary,
                "source": entry_source,
            }
        )
    return items


def format_telegram_message(item: Dict[str, str]) -> str:
    safe_title = html.escape(item["title"])
    safe_source = html.escape(item["source"])
    safe_link = html.escape(item["link"], quote=True)
    return (
        f"🎓 <b>{safe_title}</b>\n"
        f"📰 Nguồn: {safe_source}\n"
        f'🔗 <a href="{safe_link}">Đọc bài viết</a>'
    )


def send_telegram_message(bot_token: str, chat_id: str, text: str) -> bool:
    api_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }
    try:
        resp = requests.post(api_url, json=payload, timeout=REQUEST_TIMEOUT)
        if resp.status_code == 429:
            retry_after = resp.json().get("parameters", {}).get("retry_after", 5)
            logger.warning("Telegram rate limit, chờ %ss...", retry_after)
            time.sleep(float(retry_after))
            resp = requests.post(api_url, json=payload, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        return True
    except requests.RequestException as exc:
        logger.error("Gửi Telegram thất bại: %s", exc)
        return False


def collect_all_feeds() -> List[Tuple[str, str]]:
    feeds = list(DIRECT_RSS_FEEDS)
    for label, query in GOOGLE_NEWS_QUERIES:
        feeds.append((label, build_google_news_url(query)))
    return feeds


def main() -> int:
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    if not bot_token or not chat_id:
        logger.error("Thiếu TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID trong biến môi trường / .env")
        return 1

    sent_links = load_sent_links()
    sent_set = set(sent_links)
    new_count = 0

    for source_name, url in collect_all_feeds():
        logger.info("Đang quét: %s", source_name)
        entries = fetch_rss_entries(source_name, url)
        for item in entries:
            link = item["link"]
            if link in sent_set:
                continue
            if not matches_keywords(item["title"], item["summary"]):
                continue

            message = format_telegram_message(item)
            if send_telegram_message(bot_token, chat_id, message):
                sent_links.append(link)
                sent_set.add(link)
                new_count += 1
                logger.info("Đã gửi: %s (%s)", item["title"], item["source"])
                time.sleep(0.5)

    if new_count > 0:
        save_sent_links(sent_links)
        logger.info("Hoàn tất. Đã gửi %d tin mới và cập nhật %s.", new_count, SENT_LINKS_FILE.name)
    else:
        logger.info("Hoàn tất. Không có tin mới phù hợp.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
