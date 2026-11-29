import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PENDING_NEWS_PATH = PROJECT_ROOT / "data" / "pending_news.json"
CANVA_JOBS_DIR = PROJECT_ROOT / "data" / "canva_jobs"

DEFAULT_CANVA_TEMPLATE_ID = "DAHQZe-WMLs"
DEFAULT_CANVA_TEMPLATE_URL = "https://www.canva.com/d/pnlpAiYC8dkuvGN"
CANVA_API_BASE = "https://api.canva.com/rest/v1"


def _build_canva_job_payload(
    news_items: list[dict[str, Any]],
    template_id: str,
    template_url: str,
) -> dict[str, Any]:
    slides = []
    for idx, item in enumerate(news_items, start=1):
        slides.append(
            {
                "slide_index": idx,
                "source": str(item.get("source", "")),
                "headline": str(item.get("headline", "")),
                "bullet_points": list(item.get("bullet_points", []) or [])[:3],
                "source_url": str(item.get("source_url", "")),
            }
        )

    return {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "aspect_ratio": "9:16",
        "template_design_id": template_id,
        "template_edit_url": template_url,
        "total_items": len(slides),
        "slides": slides,
    }


def _create_canva_export_via_api(
    access_token: str,
    template_id: str,
    title: str,
) -> dict[str, Any]:
    """Tạo bản sao từ mẫu Canva có sẵn qua Canva Connect REST API (nếu có CANVA_ACCESS_TOKEN)."""
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    resp = requests.post(
        f"{CANVA_API_BASE}/designs/{template_id}/copy",
        headers=headers,
        json={"title": title},
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()


def run_canva_template_connector(
    news_items: list[dict[str, Any]],
    output_dir: Path = CANVA_JOBS_DIR,
) -> dict[str, Any]:
    """Kết nối mẫu Canva 9:16 có sẵn để chuẩn bị/đẩy dữ liệu tin tức mà không tự vẽ ảnh."""
    template_id = os.getenv("CANVA_NEWS_TEMPLATE_ID", DEFAULT_CANVA_TEMPLATE_ID)
    template_url = os.getenv("CANVA_NEWS_TEMPLATE_URL", DEFAULT_CANVA_TEMPLATE_URL)
    access_token = os.getenv("CANVA_ACCESS_TOKEN", "").strip()

    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    job_path = output_dir / f"canva_job_{timestamp}.json"

    payload = _build_canva_job_payload(news_items, template_id, template_url)

    if access_token:
        api_result = _create_canva_export_via_api(
            access_token=access_token,
            template_id=template_id,
            title=f"Cpen News 9:16 - {timestamp}",
        )
        payload["mode"] = "canva_rest_api"
        payload["canva_response"] = api_result
    else:
        payload["mode"] = "canva_mcp_handoff"

    job_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return {
        "job_path": str(job_path),
        "mode": payload["mode"],
        "template_design_id": template_id,
        "template_edit_url": template_url,
        "total_items": len(news_items),
    }


if __name__ == "__main__":
    if not PENDING_NEWS_PATH.exists():
        print(f"Không tìm thấy {PENDING_NEWS_PATH}.")
    else:
        items = json.loads(PENDING_NEWS_PATH.read_text(encoding="utf-8"))
        result = run_canva_template_connector(items)
        print(f"Đã tạo Canva Template Job ({result['mode']}) tại: {result['job_path']}")
        print(f"Mẫu Canva 9:16: {result['template_design_id']} ({result['template_edit_url']})")
