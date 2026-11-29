import time
from playwright.sync_api import sync_playwright


def scrape_facebook_group(target_url: str, scroll_times: int = 4) -> list[str]:
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://localhost:9222")
        context = browser.contexts[0]
        page = context.new_page()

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
        page.close()

    cleaned_posts = []
    for block in raw_blocks:
        text = " ".join(block.split())
        if len(text) > 80:
            cleaned_posts.append(text)

    return list(dict.fromkeys(cleaned_posts))


def scrape_threads_post_chain(post_url: str) -> str:
    author_handle = post_url.split("/@")[1].split("/")[0] if "/@" in post_url else ""

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp("http://localhost:9222")
        context = browser.contexts[0]
        page = context.new_page()

        page.goto(post_url, wait_until="domcontentloaded")
        time.sleep(4)

        for _ in range(3):
            page.mouse.wheel(0, 1500)
            time.sleep(1.5)

        blocks = page.locator("div[data-pressable-container='true']").all_inner_texts()
        page.close()

    chain_parts = []
    for block in blocks:
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        if author_handle and lines[0].lower() == author_handle.lower():
            content = "\n".join(lines[2:])
            if len(content) > 20 and content not in chain_parts:
                chain_parts.append(content)
        elif chain_parts:
            break

    return "\n\n---\n\n".join(chain_parts)