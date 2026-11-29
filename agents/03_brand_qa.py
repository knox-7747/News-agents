import json
import os
import re
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, Field

load_dotenv()

DRAFT_POST_PATH = Path("data/draft_post.json")
KNOWLEDGE_BASE_PATH = Path("data/knowledge_base.json")
BRAND_GUIDELINES_PATH = Path("config/brand_guidelines.md")
QA_REPORT_PATH = Path("data/qa_report.json")


class QAReviewResult(BaseModel):
    is_approved: bool = Field(
        description="True nếu đạt >= 8 điểm và không vi phạm lỗi cấm kỵ, False nếu cần viết lại"
    )
    overall_score: int = Field(
        ge=1,
        le=10,
        description="Thang điểm 1 đến 10",
    )
    seeding_naturalness_check: str = Field(
        description="Đánh giá xem bài có giữ đúng vai anh/chị đi trước chia sẻ thật hay bị lộ mùi quảng cáo thương hiệu ở 90% đầu bài"
    )
    seo_and_insight_check: str = Field(
        description="Đánh giá mức độ giải quyết đúng insight tâm lý và cách lồng ghép từ khóa SEO"
    )
    format_check: str = Field(
        description="Kiểm tra độ dài từng đoạn trong threads_chain có dưới 450 ký tự không, bố cục Facebook có chia đoạn ngắn, đánh số và hạn chế emoji không"
    )
    feedback_for_rewrite: str = Field(
        description="Nếu is_approved là False, ghi rõ từng điểm cần sửa để Agent 2 viết lại; nếu True thì để trống"
    )


def _build_objective_metrics(draft_post: dict[str, Any]) -> dict[str, Any]:
    """Tính toán các chỉ số định lượng khách quan để hỗ trợ QA chấm điểm chính xác."""
    fb_post = str(draft_post.get("facebook_post", ""))
    threads_chain = draft_post.get("threads_chain", [])
    if not isinstance(threads_chain, list):
        threads_chain = []

    threads_lengths = [
        {"index": idx + 1, "char_count": len(str(seg)), "under_450": len(str(seg)) < 450}
        for idx, seg in enumerate(threads_chain)
    ]

    first_90_len = int(len(fb_post) * 0.9)
    first_90_text = fb_post[:first_90_len].lower()
    brand_terms = ["cpen", "cpenteam", "cpen.vn"]
    brand_in_first_90 = [term for term in brand_terms if term in first_90_text]

    forbidden_pronouns = ["chúng tôi", "trung tâm", "đội ngũ"]
    found_forbidden_fb = [p for p in forbidden_pronouns if p in fb_post.lower()]
    threads_joined = "\n".join(str(seg) for seg in threads_chain).lower()
    found_forbidden_threads = [p for p in forbidden_pronouns if p in threads_joined]

    emoji_pattern = re.compile(
        "[\U0001F300-\U0001F9FF\U00002600-\U000027BF\U0001FA70-\U0001FAFF]+",
        flags=re.UNICODE,
    )
    fb_emoji_count = len(emoji_pattern.findall(fb_post))
    numbered_steps = re.findall(r"(?m)^\s*\d+\.\s+", fb_post)
    paragraphs = [p.strip() for p in fb_post.split("\n\n") if p.strip()]
    long_paragraphs = [i + 1 for i, p in enumerate(paragraphs) if len(p) > 320]

    return {
        "facebook_char_count": len(fb_post),
        "facebook_paragraph_count": len(paragraphs),
        "facebook_long_paragraphs": long_paragraphs,
        "facebook_numbered_steps_count": len(numbered_steps),
        "facebook_emoji_count": fb_emoji_count,
        "threads_segment_count": len(threads_chain),
        "threads_lengths": threads_lengths,
        "all_threads_under_450": all(item["under_450"] for item in threads_lengths)
        and 3 <= len(threads_lengths) <= 5,
        "brand_terms_in_first_90_percent_facebook": brand_in_first_90,
        "forbidden_pronouns_in_facebook": found_forbidden_fb,
        "forbidden_pronouns_in_threads": found_forbidden_threads,
    }


def _run_local_qa(
    draft_post: dict[str, Any],
    knowledge_base: dict[str, Any],
    metrics: dict[str, Any],
) -> QAReviewResult:
    """Đánh giá QA cục bộ theo 4 tiêu chí khắt khe khi không sử dụng GEMINI_API_KEY."""
    fb_post = str(draft_post.get("facebook_post", ""))
    fb_lower = fb_post.lower()
    threads_joined = "\n".join(str(s) for s in draft_post.get("threads_chain", [])).lower()
    combined_lower = f"{fb_lower}\n{threads_joined}"

    feedback_items: list[str] = []
    score = 10

    # 1. Tính tự nhiên của Seeding (90/10 & Ngôi kể)
    persona_markers = ["mình", "anh/chị", "mấy đứa", "2k9"]
    has_persona = any(m in fb_lower for m in persona_markers)
    forbidden_fb = metrics["forbidden_pronouns_in_facebook"]
    forbidden_th = metrics["forbidden_pronouns_in_threads"]
    brand_early = metrics["brand_terms_in_first_90_percent_facebook"]

    seeding_notes: list[str] = []
    if has_persona:
        seeding_notes.append("Giữ đúng vai anh/chị đi trước ('mình', 'mấy đứa', '2k9').")
    else:
        score -= 2
        seeding_notes.append("Chưa thể hiện rõ ngôi kể anh/chị đi trước.")
        feedback_items.append("Bổ sung cách xưng hô gần gũi kiểu anh/chị đi trước ('mình - các bạn/mấy đứa 2k9').")

    if forbidden_fb or forbidden_th:
        score -= 3
        found = sorted(set(forbidden_fb + forbidden_th))
        seeding_notes.append(f"VI PHẠM: Xuất hiện đại từ quảng cáo/trung tâm: {', '.join(found)}.")
        feedback_items.append(f"Xóa bỏ các cụm từ mang tính quảng cáo/trung tâm: {', '.join(found)}.")

    if brand_early:
        score -= 2
        seeding_notes.append(
            f"Cảnh báo 90/10: Từ khóa thương hiệu ({', '.join(brand_early)}) xuất hiện trước mốc 90% độ dài bài Facebook."
        )
        feedback_items.append(
            "Đẩy phần nhắc tên thương hiệu Cpen Team (cpen.vn) xuống hẳn 10% cuối bài để không bị lộ mùi seeding sớm."
        )
    else:
        seeding_notes.append("Đạt quy tắc 90/10: 90% đầu bài không nhắc thương hiệu, 10% cuối gợi ý tự nhiên.")

    # 2. SEO & Insight tâm lý
    seo_keywords = draft_post.get("seo_keywords_used", []) or []
    matched_seo = [kw for kw in seo_keywords if str(kw).lower() in combined_lower]
    insights = knowledge_base.get("insights", []) or []
    authentic_kws: list[str] = []
    for ins in insights:
        authentic_kws.extend(ins.get("authentic_keywords", []) or [])
    matched_authentic = [kw for kw in set(authentic_kws) if str(kw).lower() in combined_lower]

    seo_notes: list[str] = [
        f"Lồng ghép tự nhiên {len(matched_seo)}/{len(seo_keywords)} từ khóa SEO khai báo.",
        f"Khớp {len(matched_authentic)} từ khóa tâm lý/ngôn ngữ đời thường từ insights ({', '.join(matched_authentic[:5])}).",
    ]
    if len(matched_seo) < max(3, len(seo_keywords) // 2):
        score -= 1
        feedback_items.append("Lồng ghép thêm từ khóa SEO mục tiêu một cách tự nhiên vào thân bài.")
    if len(matched_authentic) < 2:
        score -= 1
        feedback_items.append("Bổ sung thêm từ ngữ/nỗi đau sát insight 2k9 từ knowledge_base.")

    # 3 & 4. Quy chuẩn định dạng Facebook & Threads
    format_notes: list[str] = []
    if metrics["all_threads_under_450"]:
        lengths_str = ", ".join(
            f"Đoạn {t['index']}: {t['char_count']} ký tự" for t in metrics["threads_lengths"]
        )
        format_notes.append(f"Threads đạt chuẩn 3–5 đoạn và đều < 450 ký tự ({lengths_str}).")
    else:
        score -= 2
        bad = [
            f"Đoạn {t['index']} ({t['char_count']} ký tự)"
            for t in metrics["threads_lengths"]
            if not t["under_450"]
        ]
        format_notes.append(f"Threads chưa đạt chuẩn độ dài (< 450 ký tự, 3–5 đoạn): {', '.join(bad) or 'sai số lượng đoạn'}.")
        feedback_items.append("Rút gọn các đoạn trong threads_chain xuống dưới 450 ký tự và đảm bảo đủ 3–5 đoạn.")

    if metrics["facebook_numbered_steps_count"] >= 3:
        format_notes.append(
            f"Facebook có danh sách đánh số rõ ràng ({metrics['facebook_numbered_steps_count']} mục)."
        )
    else:
        score -= 1
        format_notes.append("Facebook thiếu danh sách đánh số (1., 2., 3...) cho các bước giải pháp.")
        feedback_items.append("Chia các bước giải pháp trên Facebook thành danh sách đánh số 1., 2., 3....")

    if metrics["facebook_emoji_count"] <= 2:
        format_notes.append(f"Hạn chế emoji tốt ({metrics['facebook_emoji_count']} emoji).")
    else:
        score -= 1
        format_notes.append(f"Dùng hơi nhiều emoji ({metrics['facebook_emoji_count']} emoji).")
        feedback_items.append("Giảm bớt emoji trên bài Facebook để giữ cảm giác chia sẻ chân thật.")

    if metrics["facebook_long_paragraphs"]:
        score -= 1
        format_notes.append(
            f"Một số đoạn Facebook hơi dài (> 320 ký tự) tại đoạn: {metrics['facebook_long_paragraphs']}."
        )
        feedback_items.append("Ngắt các đoạn văn dài thành 2–3 dòng ngắn dễ đọc trên điện thoại.")
    else:
        format_notes.append("Các đoạn Facebook chia ngắn gọn, dễ đọc trên điện thoại.")

    score = max(1, min(10, score))
    has_hard_violation = (
        not metrics["all_threads_under_450"]
        or bool(brand_early)
        or bool(forbidden_fb)
        or bool(forbidden_th)
    )
    is_approved = score >= 8 and not has_hard_violation

    return QAReviewResult(
        is_approved=is_approved,
        overall_score=score,
        seeding_naturalness_check=" ".join(seeding_notes),
        seo_and_insight_check=" ".join(seo_notes),
        format_check=" ".join(format_notes),
        feedback_for_rewrite="" if is_approved else " ".join(feedback_items),
    )


def run_brand_qa(
    draft_post: dict[str, Any],
    knowledge_base: dict[str, Any],
    brand_guidelines: str,
) -> QAReviewResult:
    """Chấm điểm và kiểm duyệt bản nháp bài viết trên 4 tiêu chí QA khắt khe."""
    metrics = _build_objective_metrics(draft_post)
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return _run_local_qa(draft_post, knowledge_base, metrics)

    client = genai.Client(api_key=api_key)

    system_instruction = (
        "Bạn là Trưởng nhóm Kiểm duyệt Nội dung (Brand QA Reviewer) cực kỳ khắt khe của Cpen Team.\n"
        "Nhiệm vụ của bạn là kiểm duyệt bản nháp bài viết (gồm Facebook và Threads) trước khi trình lên Quản lý duyệt.\n\n"
        "BẮT BUỘC CHẤM ĐIỂM KHẮT KHE TRÊN 4 TIÊU CHÍ:\n"
        "1. Tính tự nhiên của Seeding (Quy tắc 90/10 & Ngôi kể):\n"
        "   - Đóng đúng vai anh/chị sinh viên đi trước chia sẻ thật ('mình - các bạn', 'anh/chị - mấy đứa/2k9').\n"
        "   - LỖI CẤM KỴ: Xưng 'chúng tôi', 'trung tâm', 'đội ngũ', giọng quảng cáo/thông báo, hoặc nhắc tên thương hiệu "
        "(Cpen Team, @cpenteam, cpen.vn) trong 90% nội dung đầu bài.\n"
        "2. Độ khớp Insight & Văn phong Viral:\n"
        "   - Giải quyết đúng nỗi đau, nỗi sợ thầm kín trong knowledge_base.insights.\n"
        "   - Kế thừa đúng cấu trúc hook, nhịp điệu câu ngắn, số liệu thực tế và văn phong gần gũi từ knowledge_base.viral_formulas.\n"
        "3. Từ khóa SEO:\n"
        "   - Lồng ghép tự nhiên, không gượng gạo các từ khóa tìm kiếm của học sinh/phụ huynh.\n"
        "4. Quy chuẩn Định dạng:\n"
        "   - Bài Facebook: Có hook đánh trúng tâm lý, chia đoạn ngắn 2-3 dòng dễ đọc trên điện thoại, "
        "dùng danh sách đánh số (1., 2., 3...) cho các bước giải pháp, hạn chế tối đa emoji.\n"
        "   - Chuỗi Threads (threads_chain): Gồm 3 đến 5 đoạn ngắn nối tiếp, MỖI ĐOẠN BẮT BUỘC dưới 450 ký tự.\n\n"
        "QUY TẮC QUYẾT ĐỊNH DUYỆT:\n"
        "- overall_score: Chấm thang điểm nguyên từ 1 đến 10.\n"
        "- is_approved = True CHỈ KHI overall_score >= 8 VÀ KHÔNG vi phạm bất kỳ lỗi cấm kỵ nào "
        "(không xưng 'chúng tôi'/'trung tâm'/'đội ngũ', không lộ thương hiệu ở 90% đầu bài, "
        "tất cả đoạn threads_chain đều < 450 ký tự).\n"
        "- Nếu is_approved = False: feedback_for_rewrite PHẢI liệt kê rõ ràng, cụ thể từng điểm cần sửa để Agent 2 viết lại.\n"
        "- Nếu is_approved = True: feedback_for_rewrite BẮT BUỘC để chuỗi rỗng \"\"."
    )

    prompt = (
        "Hãy kiểm duyệt bản nháp bài viết sau dựa trên Brand Guidelines, Knowledge Base và các chỉ số đo lường thực tế:\n\n"
        f"1. QUY CHUẨN THƯƠNG HIỆU (BRAND GUIDELINES):\n{brand_guidelines}\n\n"
        f"2. KNOWLEDGE BASE (INSIGHTS & VIRAL FORMULAS):\n{json.dumps(knowledge_base, ensure_ascii=False, indent=2)}\n\n"
        f"3. CHỈ SỐ ĐO LƯỜNG KỸ THUẬT TỰ ĐỘNG:\n{json.dumps(metrics, ensure_ascii=False, indent=2)}\n\n"
        f"4. BẢN NHÁP CẦN KIỂM DUYỆT (DRAFT POST):\n{json.dumps(draft_post, ensure_ascii=False, indent=2)}"
    )

    try:
        response = client.models.generate_content(
            model="gemini-3.8-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                response_schema=QAReviewResult,
                temperature=0.2,
            ),
        )
    except errors.ServerError as exc:
        print(f"Cảnh báo: Gemini API tạm thời quá tải ({exc}). Chuyển sang bộ chấm QA cục bộ.")
        return _run_local_qa(draft_post, knowledge_base, metrics)

    result = QAReviewResult.model_validate_json(response.text)

    # Bảo đảm tính nhất quán giữa overall_score, lỗi cấm kỵ và is_approved / feedback_for_rewrite
    has_hard_violation = (
        not metrics["all_threads_under_450"]
        or bool(metrics["brand_terms_in_first_90_percent_facebook"])
        or bool(metrics["forbidden_pronouns_in_facebook"])
        or bool(metrics["forbidden_pronouns_in_threads"])
    )
    if result.overall_score < 8 or has_hard_violation:
        result.is_approved = False
        if not result.feedback_for_rewrite.strip():
            result.feedback_for_rewrite = (
                "Cần chỉnh sửa lại các điểm chưa đạt ngưỡng >= 8 hoặc vi phạm quy chuẩn định dạng/seeding đã nêu trong báo cáo."
            )
    elif result.is_approved:
        result.feedback_for_rewrite = ""

    return result


def load_inputs(
    draft_path: Path = DRAFT_POST_PATH,
    kb_path: Path = KNOWLEDGE_BASE_PATH,
    guidelines_path: Path = BRAND_GUIDELINES_PATH,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    if not draft_path.exists():
        raise FileNotFoundError(
            f"Không tìm thấy {draft_path}. Hãy chạy Agent 2 (02_copywriter.py) trước."
        )
    if not kb_path.exists():
        raise FileNotFoundError(
            f"Không tìm thấy {kb_path}. Hãy chạy Agent 1 (01_insight_researcher.py) trước."
        )
    if not guidelines_path.exists():
        raise FileNotFoundError(f"Không tìm thấy {guidelines_path}.")

    draft_post = json.loads(draft_path.read_text(encoding="utf-8"))
    knowledge_base = json.loads(kb_path.read_text(encoding="utf-8"))
    brand_guidelines = guidelines_path.read_text(encoding="utf-8")
    return draft_post, knowledge_base, brand_guidelines


if __name__ == "__main__":
    draft, kb, guidelines = load_inputs()
    qa_result = run_brand_qa(draft, kb, guidelines)

    QA_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    QA_REPORT_PATH.write_text(
        json.dumps(qa_result.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    status_label = "APPROVED (ĐẠT)" if qa_result.is_approved else "REJECTED (CẦN VIẾT LẠI)"
    print(f"=== KẾT QUẢ KIỂM DUYỆT BRAND QA ===")
    print(f"Điểm tổng quan : {qa_result.overall_score}/10")
    print(f"Trạng thái duyệt: {status_label}")
    print(f"Đã lưu báo cáo tại: {QA_REPORT_PATH}")
