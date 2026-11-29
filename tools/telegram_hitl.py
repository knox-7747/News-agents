import html
import os
import time
from typing import Any

import requests
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_API_BASE = "https://api.telegram.org"
TELEGRAM_MAX_MESSAGE_LENGTH = 4096

ACTION_APPROVE_COPY = "approve_copy"
ACTION_APPROVE_NEWS_IMAGE = "approve_news_image"
ACTION_REWRITE_COPY = "rewrite_copy"
ACTION_SKIP = "skip"

VALID_DECISIONS = {
    ACTION_APPROVE_COPY,
    ACTION_APPROVE_NEWS_IMAGE,
    ACTION_REWRITE_COPY,
    ACTION_SKIP,
}

DECISION_LABELS = {
    ACTION_APPROVE_COPY: "✅ Duyệt Bài Copywriting",
    ACTION_APPROVE_NEWS_IMAGE: "🎨 Duyệt Xuất Ảnh News 9:16",
    ACTION_REWRITE_COPY: "🔄 Viết Lại Bài Copywriting",
    ACTION_SKIP: "❌ Bỏ Qua Đợt Này",
}


def _get_telegram_credentials() -> tuple[str, str]:
    load_dotenv()
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not bot_token or not chat_id:
        raise ValueError(
            "Thiếu TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID trong biến môi trường hoặc file .env."
        )
    return bot_token, chat_id


def _format_news_block(index: int, item: dict[str, Any]) -> str:
    source = html.escape(str(item.get("source", "Không rõ nguồn")))
    headline = html.escape(str(item.get("headline", "")))
    source_url = html.escape(str(item.get("source_url", "")), quote=True)
    bullets = item.get("bullet_points", [])

    lines = [
        f"<b>{index}. [{source}]</b>",
        f"🔥 <b>{headline}</b>",
    ]
    for bullet in bullets:
        lines.append(f"• {html.escape(str(bullet))}")
    if source_url:
        lines.append(f'🔗 <a href="{source_url}">Đọc bài gốc</a>')
    return "\n".join(lines)


def _split_into_chunks(blocks: list[str], header: str, footer: str) -> list[str]:
    chunks: list[str] = []
    current_blocks: list[str] = []
    current_len = len(header) + len(footer) + 4

    for block in blocks:
        block_len = len(block) + 2
        if current_blocks and current_len + block_len > TELEGRAM_MAX_MESSAGE_LENGTH:
            chunks.append("\n\n".join([header, *current_blocks]))
            current_blocks = [block]
            current_len = len(block) + len(footer) + 2
        else:
            current_blocks.append(block)
            current_len += block_len

    if current_blocks:
        parts = [header, *current_blocks, footer] if not chunks else [*current_blocks, footer]
        chunks.append("\n\n".join(parts))

    return chunks


def _split_text_safely(text: str, max_len: int = TELEGRAM_MAX_MESSAGE_LENGTH) -> list[str]:
    """Chia văn bản dài thành các đoạn không vượt quá giới hạn ký tự của Telegram."""
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_len:
        split_at = remaining.rfind("\n\n", 0, max_len)
        if split_at == -1:
            split_at = remaining.rfind("\n", 0, max_len)
        if split_at == -1:
            split_at = remaining.rfind(" ", 0, max_len)
        if split_at <= 0:
            split_at = max_len

        chunks.append(remaining[:split_at].strip())
        remaining = remaining[split_at:].strip()

    if remaining:
        chunks.append(remaining)
    return chunks


def send_news_alert(news_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Gửi danh sách tin kỳ thi/tuyển sinh định dạng HTML qua Telegram để Quản lý duyệt."""
    if not news_items:
        return []

    bot_token, chat_id = _get_telegram_credentials()

    header = f"📢 <b>TIN KỲ THI &amp; TUYỂN SINH MỚI ({len(news_items)} tin)</b>"
    footer = (
        "👉 <i>Quản lý vui lòng phản hồi mã số tin muốn xuất ảnh "
        "(ví dụ:</i> <code>Reply số [1, 2] để duyệt xuất ảnh</code><i>).</i>"
    )
    blocks = [_format_news_block(idx, item) for idx, item in enumerate(news_items, start=1)]
    messages = _split_into_chunks(blocks, header, footer)

    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
    responses: list[dict[str, Any]] = []
    for text in messages:
        payload = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        resp = requests.post(url, json=payload, timeout=20)
        resp.raise_for_status()
        responses.append(resp.json())

    return responses


def _build_master_review_sections(
    draft_post: dict[str, Any],
    qa_report: dict[str, Any],
    latest_news: list[dict[str, Any]],
) -> list[str]:
    score = qa_report.get("overall_score", "?")
    is_approved = qa_report.get("is_approved", False)
    qa_badge = "✅ ĐẠT CHUẨN" if is_approved else "⚠️ CHƯA ĐẠT (CẦN LƯU Ý)"

    insight_summary = html.escape(
        str(draft_post.get("selected_insight_summary", "Không có tóm tắt insight."))
    )
    seo_keywords = draft_post.get("seo_keywords_used", []) or []
    seo_text = (
        ", ".join(f"<code>{html.escape(str(kw))}</code>" for kw in seo_keywords)
        if seo_keywords
        else "<i>Không có</i>"
    )
    facebook_post = html.escape(str(draft_post.get("facebook_post", "")))
    threads_chain = draft_post.get("threads_chain", []) or []

    threads_lines = [
        f"<b>[{idx}/{len(threads_chain)}]</b> {html.escape(str(seg))}"
        for idx, seg in enumerate(threads_chain, start=1)
    ]
    threads_block = "\n\n".join(threads_lines) if threads_lines else "<i>Không có chuỗi Threads.</i>"

    part1_blocks = [
        "🎛️ <b>TRẠM KIỂM DUYỆT TỔNG HỢP (MANAGER CONSOLE)</b>",
        (
            "━━━━━━━━━━━━━━━━━━━━\n"
            "📝 <b>PHẦN 1: LUỒNG COPYWRITING</b>\n"
            f"• <b>Điểm QA (Agent 3):</b> {score}/10 — {qa_badge}\n"
            f"• <b>Insight đã dùng:</b> {insight_summary}\n"
            f"• <b>Từ khóa SEO:</b> {seo_text}"
        ),
        f"📘 <b>BÀI FACEBOOK HOÀN CHỈNH:</b>\n\n{facebook_post}",
        f"🧵 <b>CHUỖI BÀI THREADS ({len(threads_chain)} đoạn):</b>\n\n{threads_block}",
    ]

    if latest_news:
        news_blocks = [_format_news_block(idx, item) for idx, item in enumerate(latest_news, start=1)]
        part2_text = (
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"📰 <b>PHẦN 2: LUỒNG TIN KỲ THI ({len(latest_news)} tin mới)</b>\n\n"
            + "\n\n".join(news_blocks)
        )
    else:
        part2_text = (
            "━━━━━━━━━━━━━━━━━━━━\n"
            "📰 <b>PHẦN 2: LUỒNG TIN KỲ THI</b>\n"
            "<i>Không có tin kỳ thi mới nào trong đợt quét này.</i>"
        )

    part1_text = "\n\n".join(part1_blocks)
    combined = f"{part1_text}\n\n{part2_text}\n\n👇 <i>Chọn hành động điều phối bên dưới:</i>"

    if len(combined) <= TELEGRAM_MAX_MESSAGE_LENGTH:
        return [combined]

    messages: list[str] = []
    messages.extend(_split_text_safely(part1_text))
    messages.extend(
        _split_text_safely(f"{part2_text}\n\n👇 <i>Chọn hành động điều phối bên dưới:</i>")
    )
    return messages


def _build_manager_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {
                    "text": DECISION_LABELS[ACTION_APPROVE_COPY],
                    "callback_data": ACTION_APPROVE_COPY,
                }
            ],
            [
                {
                    "text": DECISION_LABELS[ACTION_APPROVE_NEWS_IMAGE],
                    "callback_data": ACTION_APPROVE_NEWS_IMAGE,
                }
            ],
            [
                {
                    "text": DECISION_LABELS[ACTION_REWRITE_COPY],
                    "callback_data": ACTION_REWRITE_COPY,
                }
            ],
            [
                {
                    "text": DECISION_LABELS[ACTION_SKIP],
                    "callback_data": ACTION_SKIP,
                }
            ],
        ]
    }


def send_master_review(
    draft_post: dict[str, Any],
    qa_report: dict[str, Any],
    latest_news: list[dict[str, Any]],
) -> dict[str, Any]:
    """Gửi bản báo cáo tổng hợp gồm Copywriting + Tin kỳ thi kèm nút bấm duyệt lên Telegram."""
    bot_token, chat_id = _get_telegram_credentials()
    messages = _build_master_review_sections(draft_post, qa_report, latest_news)
    keyboard = _build_manager_keyboard()

    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
    responses: list[dict[str, Any]] = []

    for idx, text in enumerate(messages):
        is_last = idx == len(messages) - 1
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if is_last:
            payload["reply_markup"] = keyboard

        resp = requests.post(url, json=payload, timeout=20)
        resp.raise_for_status()
        responses.append(resp.json())

    last_result = responses[-1].get("result", {}) if responses else {}
    return {
        "message_id": last_result.get("message_id"),
        "responses": responses,
    }


def _answer_callback_query(bot_token: str, callback_query_id: str, text: str) -> None:
    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/answerCallbackQuery"
    requests.post(
        url,
        json={"callback_query_id": callback_query_id, "text": text},
        timeout=15,
    )


def wait_for_manager_decision(
    target_message_id: int | None = None,
    poll_timeout: int = 30,
    max_wait_seconds: int = 3600,
) -> str:
    """Tạm dừng hệ thống, lắng nghe nút bấm InlineKeyboard trên Telegram và trả về hành động."""
    bot_token, chat_id = _get_telegram_credentials()
    updates_url = f"{TELEGRAM_API_BASE}/bot{bot_token}/getUpdates"

    offset: int | None = None
    deadline = time.monotonic() + max_wait_seconds

    while time.monotonic() < deadline:
        params: dict[str, Any] = {
            "timeout": poll_timeout,
            "allowed_updates": ["callback_query"],
        }
        if offset is not None:
            params["offset"] = offset

        resp = requests.get(updates_url, params=params, timeout=poll_timeout + 10)
        resp.raise_for_status()
        updates = resp.json().get("result", [])

        for update in updates:
            update_id = update.get("update_id")
            if isinstance(update_id, int):
                offset = update_id + 1

            callback_query = update.get("callback_query")
            if not callback_query:
                continue

            msg = callback_query.get("message", {})
            msg_chat_id = str(msg.get("chat", {}).get("id", ""))
            msg_id = msg.get("message_id")
            data = str(callback_query.get("data", ""))

            if msg_chat_id != str(chat_id):
                continue
            if target_message_id is not None and msg_id != target_message_id:
                continue
            if data not in VALID_DECISIONS:
                continue

            _answer_callback_query(
                bot_token,
                str(callback_query["id"]),
                f"Đã chọn: {DECISION_LABELS[data]}",
            )
            # Xác nhận đã đọc update với Telegram để không lặp lại ở lần chạy sau
            requests.get(
                updates_url,
                params={"offset": offset, "timeout": 0},
                timeout=10,
            )
            return data

    raise TimeoutError(
        f"Hết thời gian chờ ({max_wait_seconds}s) phản hồi từ Quản lý trên Telegram."
    )
