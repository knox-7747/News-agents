import json
import os
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field

load_dotenv()

DATA_DIR = Path("data")
PREFERRED_INPUT_PATH = DATA_DIR / "raw_social_data.json"
FALLBACK_INPUT_PATH = DATA_DIR / "raw_threads.json"
KNOWLEDGE_BASE_PATH = DATA_DIR / "knowledge_base.json"
PRIMARY_MODEL = "gemini-2.5-pro"
FALLBACK_MODEL = "gemini-3.8-flash"


class PsychologicalInsight(BaseModel):
    target_segment: str = Field(
        description=(
            "Phân khúc cụ thể (ví dụ: Học sinh 2k9 mất gốc Toán/Tư duy định lượng, "
            "Học sinh mục tiêu 850+ ĐGNL, Phụ huynh lo lắng điểm thi thử của con)."
        )
    )
    surface_problem: str = Field(description="Vấn đề cụ thể đang gặp phải.")
    hidden_psychological_fear: str = Field(
        description="Nỗi sợ tâm lý sâu kín đằng sau vấn đề đó."
    )
    blocking_beliefs: str = Field(
        description="Niềm tin giới hạn khiến họ trì hoãn hoặc ôn sai cách."
    )
    verbatim_slang_and_phrases: list[str] = Field(
        description=(
            "Trích xuất nguyên văn các cụm từ tự nhiên, từ lóng đặc trưng của đối tượng "
            "trong dữ liệu cào."
        )
    )
    seo_search_intents: list[str] = Field(
        description=(
            "Các cụm từ khóa họ sẽ gõ lên thanh tìm kiếm (ví dụ: cách phân bổ thời gian "
            "thi ĐGNL, lộ trình ôn thi VACT cho người mất gốc...)."
        )
    )
    storytelling_angle: str = Field(
        description=(
            "Góc chia sẻ kinh nghiệm thực tế dưới vai anh/chị sinh viên đi trước để giải quyết "
            "triệt để tâm lý này."
        )
    )


class ViralFormula(BaseModel):
    hook_type_and_template: str = Field(
        description="Phân loại Hook và công thức mẫu khái quát hóa từ bài viral."
    )
    pacing_and_formatting: str = Field(
        description=(
            "Phân tích độ dài câu, cách ngắt đoạn, cách dùng số liệu và nhịp điệu "
            "giữ chân người đọc."
        )
    )
    persuasion_mechanism: str = Field(
        description=(
            "Kỹ thuật tâm lý giúp bài viết tạo được sự tin tưởng (ví dụ: thừa nhận sai lầm cũ, "
            "đưa con số đối chứng, phá bỏ lầm tưởng)."
        )
    )
    natural_cta_pattern: str = Field(
        description="Cách dẫn dắt kêu gọi tương tác hoặc gợi ý tài liệu tự nhiên ở cuối bài."
    )


class PriorityCombination(BaseModel):
    rank: int = Field(description="Thứ hạng ưu tiên (1, 2, hoặc 3).")
    target_segment: str = Field(description="Phân khúc đối tượng của Insight được chọn.")
    hook_type_and_template: str = Field(
        description="Loại Hook và công thức Viral kết hợp."
    )
    execution_angle: str = Field(
        description="Góc triển khai nội dung cụ thể khi ghép Insight với Công thức Viral."
    )
    viral_rationale: str = Field(
        description="Lý do sự kết hợp này có tiềm năng viral và chuyển đổi cao nhất."
    )


class DeepAnalysisOutput(BaseModel):
    insights: list[PsychologicalInsight] = Field(
        description="Danh sách các insight tâm lý sâu sắc được trích xuất từ dữ liệu."
    )
    viral_formulas: list[ViralFormula] = Field(
        description="Danh sách các công thức nội dung viral giải mã từ dữ liệu."
    )
    top_priority_combinations: list[PriorityCombination] = Field(
        description="Top 3 sự kết hợp giữa Insight + Công thức Viral có tiềm năng viral cao nhất.",
        min_length=3,
        max_length=3,
    )


def resolve_input_file(data_dir: Path = DATA_DIR) -> Path:
    """Ưu tiên data/raw_social_data.json, nếu chưa có thì lấy data/raw_threads.json hoặc file raw_*.json mới nhất."""
    if PREFERRED_INPUT_PATH.exists():
        return PREFERRED_INPUT_PATH
    if FALLBACK_INPUT_PATH.exists():
        return FALLBACK_INPUT_PATH

    raw_candidates = sorted(
        data_dir.glob("raw_*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if raw_candidates:
        return raw_candidates[0]

    raise FileNotFoundError(
        f"Không tìm thấy file dữ liệu đầu vào trong '{data_dir}' "
        f"(đã kiểm tra '{PREFERRED_INPUT_PATH}' và '{FALLBACK_INPUT_PATH}')."
    )


def load_raw_social_data(input_path: Path) -> Any:
    """Đọc dữ liệu mạng xã hội thô từ file JSON UTF-8."""
    with input_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def run_insight_analyst(raw_data: Any) -> tuple[DeepAnalysisOutput, str]:
    """Chạy Agent 1B sử dụng Gemini Pro để phân tích tâm lý sâu và giải mã công thức viral."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("Thiếu GEMINI_API_KEY trong biến môi trường hoặc file .env")

    client = genai.Client(api_key=api_key)

    system_instruction = (
        "Bạn là Chuyên gia Nghiên cứu Tâm lý Hành vi Giáo dục & Chiến lược gia Nội dung Viral "
        "chuyên sâu về thị trường luyện thi Đánh giá Năng lực (V-ACT ĐHQG TP.HCM, HSA ĐHQG Hà Nội) "
        "và THPTQG tại Việt Nam.\n"
        "Nhiệm vụ của bạn:\n"
        "1. Đọc kỹ toàn bộ dữ liệu mạng xã hội thô (bài đăng, câu hỏi, bình luận, số liệu tương tác).\n"
        "2. Bóc tách từng phân khúc cụ thể (học sinh mất gốc, học sinh aim điểm cao 850+/1000+ VACT, "
        "110+ HSA, học sinh burn out xuất phát muộn, phụ huynh lo lắng...) để tìm ra nỗi sợ tâm lý sâu kín "
        "và niềm tin giới hạn thực sự.\n"
        "3. Trích xuất nguyên văn từ lóng, cách xưng hô, cụm từ tự nhiên xuất hiện trong dữ liệu cào "
        "(tuyệt đối bám sát dữ liệu thực tế, không bịa đặt).\n"
        "4. Giải mã các bài viết có tương tác cao (nghìn tim, hàng trăm lượt lưu/chia sẻ lại) thành "
        "công thức Viral có thể tái sử dụng.\n"
        "5. Đề xuất đúng Top 3 sự kết hợp (Insight + Công thức Viral) có khả năng viral và tạo niềm tin "
        "tự nhiên cao nhất dưới góc nhìn anh/chị sinh viên đi trước."
    )

    prompt = (
        "Hãy phân tích chuyên sâu toàn bộ dữ liệu mạng xã hội dưới đây và trả về kết quả đúng theo "
        "schema JSON đã quy định:\n\n"
        f"{json.dumps(raw_data, ensure_ascii=False, indent=2)}"
    )

    used_model = PRIMARY_MODEL
    try:
        response = client.models.generate_content(
            model=PRIMARY_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                response_schema=DeepAnalysisOutput,
                temperature=0.3,
            ),
        )
    except genai_errors.ClientError as err:
        if getattr(err, "code", None) == 404 or "NOT_FOUND" in str(err):
            used_model = FALLBACK_MODEL
            response = client.models.generate_content(
                model=FALLBACK_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    response_mime_type="application/json",
                    response_schema=DeepAnalysisOutput,
                    temperature=0.3,
                ),
            )
        else:
            raise

    if not response.text:
        raise RuntimeError("Mô hình không trả về nội dung JSON.")

    return DeepAnalysisOutput.model_validate_json(response.text), used_model


def save_knowledge_base(result: DeepAnalysisOutput, output_path: Path = KNOWLEDGE_BASE_PATH) -> None:
    """Lưu kết quả phân tích chuẩn JSON UTF-8."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(result.model_dump(), f, ensure_ascii=False, indent=2)


def print_summary(
    result: DeepAnalysisOutput, input_path: Path, output_path: Path, used_model: str
) -> None:
    """In tóm tắt kết quả phân tích ra Terminal."""
    print(f"=== AGENT 1B: DEEP INSIGHT ANALYST ({used_model}) ===")
    print(f"- Dữ liệu đầu vào : {input_path}")
    print(f"- File kết quả    : {output_path}")
    print(f"- Số lượng Insight: {len(result.insights)}")
    print(f"- Số Công thức Viral: {len(result.viral_formulas)}")
    print("\n=== TOP 3 GÓC TRIỂN KHAI TIỀM NĂNG NHẤT ===")
    for combo in result.top_priority_combinations:
        print(f"\n#{combo.rank} | Phân khúc: {combo.target_segment}")
        print(f"   + Hook & Công thức : {combo.hook_type_and_template}")
        print(f"   + Góc triển khai   : {combo.execution_angle}")
        print(f"   + Lý do tiềm năng  : {combo.viral_rationale}")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    input_path = resolve_input_file()
    raw_data = load_raw_social_data(input_path)
    result, used_model = run_insight_analyst(raw_data)
    save_knowledge_base(result, KNOWLEDGE_BASE_PATH)
    print_summary(result, input_path, KNOWLEDGE_BASE_PATH, used_model)


if __name__ == "__main__":
    main()
