import json
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

sys.path.append(str(Path(__file__).resolve().parent.parent))
from tools.scraper import (
    scrape_facebook_group,
    scrape_threads_long_chains,
    scrape_threads_post_chain,
    scrape_threads_search,
)

load_dotenv()


class PsychologicalInsight(BaseModel):
    target_audience: str = Field(description="Đối tượng mục tiêu cụ thể")
    core_pain_point: str = Field(description="Nỗi đau hoặc vấn đề cốt lõi")
    hidden_fear: str = Field(description="Nỗi sợ tâm lý sâu kín đằng sau vấn đề đó")
    authentic_keywords: list[str] = Field(description="Các từ lóng, cụm từ tự nhiên đối tượng sử dụng")
    content_angle: str = Field(description="Góc tiếp cận bài viết để giải quyết tâm lý này")


class ViralFormula(BaseModel):
    hook_pattern: str = Field(description="Công thức viết câu mở đầu gây chú ý")
    structure_flow: list[str] = Field(description="Các bước triển khai mạch bài từ đầu đến cuối")
    tone_and_style: str = Field(description="Giọng văn, nhịp điệu câu chữ và cách dùng từ")
    cta_mechanism: str = Field(description="Cách kêu gọi hành động tự nhiên ở cuối bài")


class ResearchOutput(BaseModel):
    insights: list[PsychologicalInsight]
    viral_formulas: list[ViralFormula]


def scrape_raw_data(
    group_urls: list[str] | None = None,
    threads_urls: list[str] | None = None,
    threads_queries: list[str] | None = None,
) -> dict[str, list]:
    """Quét dữ liệu thô từ Facebook groups và Threads (theo link hoặc từ khóa)."""
    group_discussions = []
    for url in group_urls or []:
        group_discussions.extend(scrape_facebook_group(url, scroll_times=3))

    viral_posts = []
    for url in threads_urls or []:
        full_chain = scrape_threads_post_chain(url)
        if full_chain:
            viral_posts.append(full_chain)

    threads_scan_posts = []
    for query in threads_queries or []:
        posts = scrape_threads_search(query, scroll_times=3, max_posts=15)
        threads_scan_posts.append({"query": query, "posts": posts})

    return {
        "group_discussions": group_discussions,
        "viral_posts": viral_posts,
        "threads_scan_posts": threads_scan_posts,
    }


def analyze_raw_data(raw_data: dict[str, list]) -> ResearchOutput:
    """Phân tích dữ liệu thô bằng Gemini để trích xuất insight và công thức viral."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("Thiếu GEMINI_API_KEY trong biến môi trường hoặc file .env")
    client = genai.Client(api_key=api_key)

    group_discussions = raw_data.get("group_discussions", [])
    viral_posts = raw_data.get("viral_posts", [])
    threads_scan_posts = raw_data.get("threads_scan_posts", [])

    system_instruction = (
        "Bạn là Chuyên gia Nghiên cứu Tâm lý Hành vi Khách hàng và Phân tích Nội dung Viral "
        "trong lĩnh vực Giáo dục, Luyện thi Đánh giá Năng lực (VACT/HSA) và THPTQG. "
        "Hãy phân tích dữ liệu thô từ mạng xã hội để trích xuất insight tâm lý sâu sắc "
        "và giải mã công thức viết bài thu hút tương tác cao."
    )

    prompt = (
        "Hãy phân tích dữ liệu thảo luận và các chuỗi bài viết viral dưới đây:\n\n"
        f"1. THẢO LUẬN TRONG HỘI NHÓM:\n{json.dumps(group_discussions, ensure_ascii=False, indent=2)}\n\n"
        f"2. CHUỖI BÀI VIẾT VIRAL MẪU:\n{json.dumps(viral_posts, ensure_ascii=False, indent=2)}\n\n"
        f"3. BÀI VIẾT QUÉT TỪ NỀN TẢNG THREADS:\n{json.dumps(threads_scan_posts, ensure_ascii=False, indent=2)}"
    )

    response = client.models.generate_content(
        model="gemini-3.8-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=ResearchOutput,
            temperature=0.3,
        ),
    )

    return ResearchOutput.model_validate_json(response.text)


def run_insight_researcher(
    group_urls: list[str] | None = None,
    threads_urls: list[str] | None = None,
    threads_queries: list[str] | None = None,
) -> ResearchOutput:
    raw_data = scrape_raw_data(
        group_urls=group_urls,
        threads_urls=threads_urls,
        threads_queries=threads_queries,
    )
    return analyze_raw_data(raw_data)


if __name__ == "__main__":
    language_queries = [
        "cách học ielts",
        "tự học ielts",
        "cách học hsk",
        "tự học tiếng trung",
        "cách học tiếng anh hiệu quả",
        "kinh nghiệm thi ielts hsk",
    ]

    chains_by_query = []
    for query in language_queries:
        posts = scrape_threads_long_chains(
            query=query,
            scroll_times=3,
            max_posts=6,
            min_length=300,
        )
        chains_by_query.append({"query": query, "posts": posts})

    raw_path = Path("data/raw_threads_languages.json")
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_text(
        json.dumps({"threads_long_chains": chains_by_query}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    total_posts = sum(len(item["posts"]) for item in chains_by_query)
    print(f"Hoan thanh quet {total_posts} chuoi bai viet dai (khong dung API) va luu tai: {raw_path}")