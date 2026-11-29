import time
from urllib.parse import quote_plus
from playwright.sync_api import Page, sync_playwright


def _scrape_post_chain_on_page(page: Page, post_url: str, max_scrolls: int = 12) -> list[str]:
    """Cuộn đến khi hết chuỗi thread con của tác giả (hỗ trợ bài dài 5-10+ thread con)."""
    author_handle = post_url.split("/@")[1].split("/")[0] if "/@" in post_url else ""
    page.goto(post_url, wait_until="domcontentloaded")
    time.sleep(4)

    chain_parts: list[str] = []
    stale_scrolls = 0

    for _ in range(max_scrolls):
        blocks = page.locator("div[data-pressable-container='true']").all_inner_texts()
        prev_count = len(chain_parts)
        reached_other_author = False

        for block in blocks:
            lines = [line.strip() for line in block.split("\n") if line.strip()]
            if not lines:
                continue
            if author_handle and lines[0].lower() == author_handle.lower():
                content = "\n".join(lines[2:])
                if len(content) > 20 and content not in chain_parts:
                    chain_parts.append(content)
            elif chain_parts:
                reached_other_author = True
                break

        if reached_other_author:
            break

        if len(chain_parts) == prev_count:
            stale_scrolls += 1
            if stale_scrolls >= 2:
                break
        else:
            stale_scrolls = 0

        page.mouse.wheel(0, 1800)
        time.sleep(1.5)

    return chain_parts


def scrape_facebook_group(target_url: str, scroll_times: int = 4) -> list[str]:
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://localhost:9222")
        context = browser.contexts[0]
        page = context.new_page()

        try:
            page.goto(target_url, wait_until="domcontentloaded")
            time.sleep(4)

            for _ in range(scroll_times):
                page.mouse.wheel(0, 2500)
                time.sleep(2.5)

            see_more_buttons = page.locator("div[role='button']:has-text('Xem thêm')").all()
            for btn in see_more_buttons[:15]:
                if btn.is_visible():
                    btn.click(timeout=1000)

            time.sleep(1)
            raw_blocks = page.locator("div[role='article']").all_inner_texts()
        finally:
            page.close()

    cleaned_posts = []
    for block in raw_blocks:
        text = " ".join(block.split())
        if len(text) > 80:
            cleaned_posts.append(text)

    return list(dict.fromkeys(cleaned_posts))


def scrape_threads_post_chain(post_url: str) -> str:
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://localhost:9222")
        context = browser.contexts[0]
        page = context.new_page()

        try:
            chain_parts = _scrape_post_chain_on_page(page, post_url)
        finally:
            page.close()

    return "\n\n---\n\n".join(chain_parts)


def scrape_threads_search(query: str, scroll_times: int = 3, max_posts: int = 15) -> list[str]:
    """Quét các bài viết trên nền tảng Threads theo từ khóa tìm kiếm."""
    search_url = f"https://www.threads.net/search?q={quote_plus(query)}&serp_type=default"

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://localhost:9222")
        context = browser.contexts[0]
        page = context.new_page()

        try:
            page.goto(search_url, wait_until="domcontentloaded")
            time.sleep(4)

            for _ in range(scroll_times):
                page.mouse.wheel(0, 2000)
                time.sleep(2)

            blocks = page.locator("div[data-pressable-container='true']").all_inner_texts()
        finally:
            page.close()

    posts = []
    for block in blocks:
        text = " ".join(block.split())
        if len(text) > 50:
            posts.append(text)
        if len(posts) >= max_posts:
            break

    return list(dict.fromkeys(posts))


def scrape_threads_long_chains(
    query: str,
    scroll_times: int = 3,
    max_posts: int = 8,
    min_length: int = 300,
) -> list[dict]:
    """Quét tìm kiếm Threads rồi mở từng bài để lấy trọn vẹn chuỗi thread con (bài viết dài)."""
    search_url = f"https://www.threads.net/search?q={quote_plus(query)}&serp_type=default"

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://localhost:9222")
        context = browser.contexts[0]
        page = context.new_page()

        try:
            page.goto(search_url, wait_until="domcontentloaded")
            time.sleep(4)

            for _ in range(scroll_times):
                page.mouse.wheel(0, 2000)
                time.sleep(2)

            hrefs = page.locator("a[href*='/post/']").evaluate_all(
                "els => els.map(e => e.getAttribute('href'))"
            )

            candidate_urls = []
            for href in hrefs:
                if not href or "/post/" not in href:
                    continue
                clean_path = href.split("?")[0]
                full_url = (
                    clean_path
                    if clean_path.startswith("http")
                    else f"https://www.threads.net{clean_path}"
                )
                if full_url not in candidate_urls:
                    candidate_urls.append(full_url)

            results = []
            for post_url in candidate_urls[: max_posts * 2]:
                chain_parts = _scrape_post_chain_on_page(page, post_url, max_scrolls=12)
                full_content = "\n\n---\n\n".join(chain_parts)
                if len(full_content) >= min_length or len(chain_parts) >= 2:
                    results.append(
                        {
                            "url": post_url,
                            "parts_count": len(chain_parts),
                            "length": len(full_content),
                            "content": full_content,
                        }
                    )
                if len(results) >= max_posts:
                    break
        finally:
            page.close()

    return results
