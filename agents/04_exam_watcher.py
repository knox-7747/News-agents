import html
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import feedparser
import requests
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from tools.telegram_hitl import send_news_alert

SOURCES_CONFIG_PATH = PROJECT_ROOT / "config" / "sources.json"
SEEN_NEWS_PATH = PROJECT_ROOT / "data" / "seen_news.json"
PENDING_NEWS_PATH = PROJECT_ROOT / "data" / "pending_news.json"

REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    )
}

EXCLUDE_KEYWORDS = [
    "du học",
    "mầm non",
    "tiểu học",
    "bạo lực học đường",
    "lớp 1",
    "lớp 6",
]


class ExamNewsItem(BaseModel):
    source: str = Field(description="Tên nguồn báo hoặc trường đại học")
    source_url: str = Field(description="Link bài báo gốc")
    headline: str = Field(description="Tiêu đề ngắn gọn dưới 12 chữ")
    bullet_points: list[str] = Field(
        description="3 gạch đầu dòng tóm tắt nội dung cốt lõi, mỗi ý dưới 20 chữ",
        min_length=1,
        max_length=3,
    )


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return default
    return json.loads(raw)


def _save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _clean_html_text(raw_html: str) -> str:
    soup = BeautifulSoup(html.unescape(raw_html), "html.parser")
    return " ".join(soup.get_text(" ", strip=True).split())


def _truncate_words(text: str, max_words: int) -> str:
    words = text.split()
    if len(words) <= max_words:
        return text
    return " ".join(words[:max_words]).rstrip(",;:") + "..."


def _fetch_article_excerpt(url: str) -> str:
    try:
        resp = requests.get(url, headers=REQUEST_HEADERS, timeout=12)
        resp.raise_for_status()
    except requests.RequestException:
        return ""

    soup = BeautifulSoup(resp.text, "html.parser")
    parts: list[str] = []

    meta_desc = soup.find("meta", attrs={"name": "description"})
    if meta_desc and meta_desc.get("content"):
        parts.append(str(meta_desc["content"]).strip())

    for p in soup.find_all("p"):
        text = " ".join(p.get_text(" ", strip=True).split())
        if len(text) >= 40:
            parts.append(text)
        if len(" ".join(parts)) >= 900:
            break

    return " ".join(parts)[:1000]


def _scan_rss_source(source: dict[str, Any]) -> list[dict[str, str]]:
    resp = requests.get(source["url"], headers=REQUEST_HEADERS, timeout=15)
    resp.raise_for_status()
    feed = feedparser.parse(resp.content)

    articles: list[dict[str, str]] = []
    for entry in feed.entries:
        link = str(entry.get("link", "")).strip()
        title = _clean_html_text(str(entry.get("title", "")))
        summary = _clean_html_text(
            str(entry.get("summary", "") or entry.get("description", ""))
        )
        if link and title:
            articles.append(
                {
                    "source": source["name"],
                    "title": title,
                    "summary": summary,
                    "source_url": link,
                }
            )
    return articles


def _scan_html_source(source: dict[str, Any]) -> list[dict[str, str]]:
    resp = requests.get(source["url"], headers=REQUEST_HEADERS, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    articles: list[dict[str, str]] = []
    seen_links: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        title = " ".join(anchor.get_text(" ", strip=True).split())
        href = str(anchor["href"]).strip()
        if len(title) < 25 or href.startswith(("#", "javascript:", "mailto:")):
            continue
        full_url = urljoin(source["url"], href)
        if full_url in seen_links:
            continue
        seen_links.add(full_url)
        articles.append(
            {
                "source": source["name"],
                "title": title,
                "summary": "",
                "source_url": full_url,
            }
        )
    return articles


def _matches_keywords(article: dict[str, str], keywords: list[str]) -> bool:
    haystack = f"{article['title']} {article['summary']}".lower()
    if any(ex in haystack for ex in EXCLUDE_KEYWORDS):
        return False
    return any(kw.lower() in haystack for kw in keywords)


def _extract_bullet_points(article: dict[str, str]) -> list[str]:
    combined = " ".join(
        part for part in [article.get("summary", ""), article.get("excerpt", "")] if part
    )
    raw_sentences = re.split(r"(?<=[.!?])\s+", combined)

    bullets: list[str] = []
    seen_prefixes: set[str] = set()
    for sentence in raw_sentences:
        clean = sentence.strip()
        if len(clean) < 20:
            continue
        prefix = clean[:35].lower()
        if prefix in seen_prefixes:
            continue
        seen_prefixes.add(prefix)
        bullets.append(_truncate_words(clean, 20))
        if len(bullets) == 3:
            break

    if not bullets:
        bullets.append(_truncate_words(article["title"], 20))

    return bullets


def build_exam_news_items(candidates: list[dict[str, str]]) -> list[ExamNewsItem]:
    """Lọc và chuẩn hóa danh sách tin kỳ thi thuần Python (không dùng Gemini API)."""
    items: list[ExamNewsItem] = []
    for article in candidates:
        items.append(
            ExamNewsItem(
                source=article["source"],
                source_url=article["source_url"],
                headline=_truncate_words(article["title"], 12),
                bullet_points=_extract_bullet_points(article),
            )
        )
    return items


def run_exam_watcher() -> list[dict[str, Any]]:
    """Quét tin mới từ config/sources.json, chống trùng lặp, tóm tắt và gửi Telegram."""
    config = _load_json(SOURCES_CONFIG_PATH, {})
    sources: list[dict[str, Any]] = config.get("sources", [])
    keywords: list[str] = config.get("keywords", [])

    seen_urls_list: list[str] = _load_json(SEEN_NEWS_PATH, [])
    seen_urls: set[str] = set(seen_urls_list)

    raw_articles: list[dict[str, str]] = []
    for source in sources:
        source_type = source.get("type", "rss")
        try:
            if source_type == "rss":
                raw_articles.extend(_scan_rss_source(source))
            elif source_type == "html":
                raw_articles.extend(_scan_html_source(source))
        except requests.RequestException as exc:
            print(f"[Cảnh báo] Không thể quét nguồn {source.get('name')}: {exc}")

    unseen_articles: list[dict[str, str]] = []
    for article in raw_articles:
        url = article["source_url"]
        if url in seen_urls:
            continue
        seen_urls.add(url)
        seen_urls_list.append(url)
        unseen_articles.append(article)

    matched_candidates: list[dict[str, str]] = []
    for article in unseen_articles:
        if keywords and not _matches_keywords(article, keywords):
            continue
        excerpt = _fetch_article_excerpt(article["source_url"])
        if excerpt:
            article["excerpt"] = excerpt
        matched_candidates.append(article)

    print(
        f"Đã quét {len(raw_articles)} bài, {len(unseen_articles)} bài mới chưa từng thấy, "
        f"{len(matched_candidates)} bài khớp từ khóa."
    )

    items = build_exam_news_items(matched_candidates)
    pending_items = [item.model_dump() for item in items]

    _save_json(PENDING_NEWS_PATH, pending_items)
    _save_json(SEEN_NEWS_PATH, seen_urls_list)

    print(f"Đã lưu {len(pending_items)} tin đạt chuẩn vào {PENDING_NEWS_PATH}.")

    if pending_items:
        send_news_alert(pending_items)
        print("Đã gửi thông báo duyệt tin qua Telegram.")
    else:
        print("Không có tin kỳ thi mới cần gửi Telegram.")

    return pending_items


if __name__ == "__main__":
    run_exam_watcher()
