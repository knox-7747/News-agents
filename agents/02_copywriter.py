import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, Field

load_dotenv()

KNOWLEDGE_BASE_PATH = Path("data/knowledge_base.json")
BRAND_GUIDELINES_PATH = Path("config/brand_guidelines.md")
DRAFT_POST_PATH = Path("data/draft_post.json")


class CopywritingDraft(BaseModel):
    selected_insight_summary: str = Field(
        description="Tóm tắt ngắn gọn insight tâm lý đã chọn để triển khai bài viết"
    )
    applied_viral_formula: str = Field(
        description="Tóm tắt công thức viral (hook, cấu trúc, nhịp điệu, CTA) được áp dụng"
    )
    seo_keywords_used: list[str] = Field(
        description="Danh sách các từ khóa SEO đã được lồng ghép tự nhiên trong bài viết"
    )
    seeding_angle: str = Field(
        description="Mô tả cách cài cắm seeding tự nhiên ở 10% cuối bài dưới góc nhìn trải nghiệm cá nhân"
    )
    facebook_post: str = Field(
        description="Bài viết hoàn chỉnh dành cho Facebook theo giọng anh/chị đi trước chia sẻ kinh nghiệm"
    )
    threads_chain: list[str] = Field(
        description="Mảng gồm 3 đến 5 đoạn ngắn (mỗi đoạn dưới 450 ký tự) nối tiếp mạch kể chuyện trên Threads"
    )
    hashtags: list[str] = Field(
        description="Danh sách hashtag phù hợp cho bài viết"
    )


def _select_item(items: list[Any], index: int, label: str) -> Any:
    if not items:
        raise ValueError(f"Danh sách '{label}' trong knowledge_base đang rỗng.")
    if index < 0 or index >= len(items):
        raise IndexError(
            f"{label}_index={index} nằm ngoài phạm vi hợp lệ (0..{len(items) - 1})."
        )
    return items[index]


def run_copywriter(
    knowledge_base: dict[str, Any],
    brand_guidelines: str,
    insight_index: int = 0,
    formula_index: int = 0,
    feedback: str = "",
) -> CopywritingDraft:
    """Sinh bản nháp bài viết Seeding/Chia sẻ kinh nghiệm cho Facebook và Threads."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("Thiếu GEMINI_API_KEY trong biến môi trường hoặc file .env")

    selected_insight = _select_item(
        knowledge_base.get("insights", []), insight_index, "insight"
    )
    selected_formula = _select_item(
        knowledge_base.get("viral_formulas", []), formula_index, "formula"
    )

    client = genai.Client(api_key=api_key)

    system_instruction = (
        "Bạn là một anh/chị sinh viên đi trước (ví dụ sinh viên Bách Khoa hoặc ĐHQG TP.HCM "
        "từng thi ĐGNL đạt điểm cao), đang viết bài chia sẻ kinh nghiệm xương máu và góc nhìn "
        "thực tế cho các em 2k9 luyện thi ĐGNL VACT/HSA và THPTQG.\n\n"
        "TUÂN THỦ TUYỆT ĐỐI 5 NGUYÊN TẮC SAU:\n"
        "1. Ngôi kể & Vai vế: Xưng 'mình - các bạn' hoặc 'anh/chị - mấy đứa/2k9'. Tuyệt đối KHÔNG "
        "xưng 'chúng tôi', 'trung tâm', 'đội ngũ', không viết giọng thông báo hay quảng cáo thương hiệu.\n"
        "2. Ngôn ngữ & Nhịp điệu: Kế thừa trực tiếp cách dùng từ, nhịp điệu câu chữ, cấu trúc từ "
        "viral_formulas được cung cấp; văn phong gần gũi, đời thường, thẳng thắn, đồng cảm sâu sắc "
        "với nỗi đau trong insight.\n"
        "3. Tối ưu từ khóa SEO: Lồng ghép tự nhiên, mật độ cao các từ khóa tìm kiếm của học sinh "
        "và phụ huynh (như luyện thi ĐGNL ĐHQG TP.HCM, ôn thi Đánh giá năng lực 2k9, cấu trúc đề thi "
        "ĐGNL, lộ trình ôn thi THPTQG, kinh nghiệm luyện đề VACT, tài liệu ôn thi ĐGNL...).\n"
        "4. Kỹ thuật Seeding 90/10: 90% nội dung đầu bài chỉ tập trung chia sẻ giá trị thực tế, "
        "số liệu và kinh nghiệm giải quyết trọn vẹn insight (không nhắc tên thương hiệu). Chỉ ở 10% "
        "cuối bài mới cài cắm seeding cực kỳ tự nhiên như gợi ý nguồn tài liệu/lộ trình bên Cpen Team "
        "(@cpenteam, cpen.vn) từ trải nghiệm cá nhân từng dùng thấy hiệu quả.\n"
        "5. Định dạng: Mở đầu bằng Hook đánh trúng tâm lý; chia đoạn ngắn 2-3 dòng dễ đọc trên điện thoại; "
        "dùng danh sách đánh số (1, 2, 3...) cho các bước giải pháp; hạn chế tối đa emoji.\n"
        "Với threads_chain: gồm 3 đến 5 đoạn ngắn nối tiếp giữ nguyên mạch kể chuyện của anh/chị đi trước, "
        "mỗi đoạn BẮT BUỘC dưới 450 ký tự."
    )

    feedback_section = (
        f"\n\n4. FEEDBACK CHỈNH SỬA BẮT BUỘC ÁP DỤNG:\n{feedback.strip()}"
        if feedback and feedback.strip()
        else ""
    )

    prompt = (
        "Hãy viết 1 bộ bài nháp Seeding & Chia sẻ kinh nghiệm cá nhân gồm bài Facebook hoàn chỉnh "
        "và chuỗi bài Threads dựa trên các dữ liệu sau:\n\n"
        f"1. QUY CHUẨN VIẾT BÀI (BRAND GUIDELINES):\n{brand_guidelines}\n\n"
        f"2. INSIGHT TÂM LÝ ĐƯỢC CHỌN:\n{json.dumps(selected_insight, ensure_ascii=False, indent=2)}\n\n"
        f"3. CÔNG THỨC VIRAL ĐƯỢC CHỌN (KẾ THỪA CẤU TRÚC & NHỊP ĐIỆU):\n"
        f"{json.dumps(selected_formula, ensure_ascii=False, indent=2)}"
        f"{feedback_section}"
    )

    try:
        response = client.models.generate_content(
            model="gemini-3.8-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                response_schema=CopywritingDraft,
                temperature=0.7,
            ),
        )
    except errors.ServerError as exc:
        print(f"Cảnh báo: gemini-3.8-flash tạm thời quá tải ({exc}). Chuyển sang gemini-2.5-flash...")
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                response_schema=CopywritingDraft,
                temperature=0.7,
            ),
        )

    return CopywritingDraft.model_validate_json(response.text)


def load_inputs(
    kb_path: Path = KNOWLEDGE_BASE_PATH,
    guidelines_path: Path = BRAND_GUIDELINES_PATH,
) -> tuple[dict[str, Any], str]:
    if not kb_path.exists():
        raise FileNotFoundError(
            f"Không tìm thấy {kb_path}. Hãy chạy Agent 1 (01_insight_researcher.py) để tạo dữ liệu trước."
        )
    if not guidelines_path.exists():
        raise FileNotFoundError(f"Không tìm thấy {guidelines_path}.")

    knowledge_base = json.loads(kb_path.read_text(encoding="utf-8"))
    brand_guidelines = guidelines_path.read_text(encoding="utf-8")
    return knowledge_base, brand_guidelines


if __name__ == "__main__":
    kb, guidelines = load_inputs()
    draft = run_copywriter(kb, guidelines, insight_index=0, formula_index=0)

    DRAFT_POST_PATH.parent.mkdir(parents=True, exist_ok=True)
    DRAFT_POST_PATH.write_text(
        json.dumps(draft.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Đã xuất bản nháp thành công tại: {DRAFT_POST_PATH}")
