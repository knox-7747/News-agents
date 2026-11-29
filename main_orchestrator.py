import importlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, TypedDict

from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph

from tools.telegram_hitl import (
    ACTION_APPROVE_COPY,
    ACTION_APPROVE_NEWS_IMAGE,
    ACTION_REWRITE_COPY,
    ACTION_SKIP,
    send_master_review,
    wait_for_manager_decision,
)

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = PROJECT_ROOT / "config"
APPROVED_POSTS_DIR = DATA_DIR / "approved_posts"
BRAND_GUIDELINES_PATH = CONFIG_DIR / "brand_guidelines.md"
KNOWLEDGE_BASE_PATH = DATA_DIR / "knowledge_base.json"
DRAFT_POST_PATH = DATA_DIR / "draft_post.json"
QA_REPORT_PATH = DATA_DIR / "qa_report.json"
PENDING_NEWS_PATH = DATA_DIR / "pending_news.json"


class MasterState(TypedDict, total=False):
    knowledge_base: dict[str, Any]
    draft_post: dict[str, Any]
    qa_report: dict[str, Any]
    rewrite_count: int
    latest_news: list[dict[str, Any]]
    manager_decision: str


def _load_agent(module_name: str) -> Any:
    return importlib.import_module(f"agents.{module_name}")


def _save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_brand_guidelines() -> str:
    if not BRAND_GUIDELINES_PATH.exists():
        raise FileNotFoundError(f"Không tìm thấy {BRAND_GUIDELINES_PATH}.")
    return BRAND_GUIDELINES_PATH.read_text(encoding="utf-8")


def node_analyze_insight(state: MasterState) -> MasterState:
    """Node 1: Chạy Agent 1B nếu chưa có knowledge_base hoặc có dữ liệu cào mới."""
    print("\n[1/6] 🔍 Kiểm tra & phân tích Insight (Agent 1B)...")
    agent_01b = _load_agent("01b_insight_analyst")

    need_analysis = not KNOWLEDGE_BASE_PATH.exists()
    raw_input_path: Path | None = None
    try:
        raw_input_path = agent_01b.resolve_input_file(DATA_DIR)
        if KNOWLEDGE_BASE_PATH.exists():
            if raw_input_path.stat().st_mtime > KNOWLEDGE_BASE_PATH.stat().st_mtime:
                need_analysis = True
    except FileNotFoundError:
        if not KNOWLEDGE_BASE_PATH.exists():
            raise

    if need_analysis and raw_input_path is not None:
        print(f"   -> Phát hiện dữ liệu cào mới ({raw_input_path.name}). Đang chạy Agent 1B...")
        raw_data = agent_01b.load_raw_social_data(raw_input_path)
        result, used_model = agent_01b.run_insight_analyst(raw_data)
        agent_01b.save_knowledge_base(result, KNOWLEDGE_BASE_PATH)
        knowledge_base = result.model_dump()
        print(f"   -> Hoàn tất phân tích bằng {used_model}.")
    else:
        print(f"   -> Dùng knowledge_base hiện có tại {KNOWLEDGE_BASE_PATH}.")
        knowledge_base = json.loads(KNOWLEDGE_BASE_PATH.read_text(encoding="utf-8"))

    return {
        "knowledge_base": knowledge_base,
        "rewrite_count": state.get("rewrite_count", 0),
    }


def node_write_copy(state: MasterState) -> MasterState:
    """Node 2: Chạy Agent 2 viết bài Facebook & chuỗi Threads."""
    rewrite_count = state.get("rewrite_count", 0)
    qa_report = state.get("qa_report") or {}
    manager_decision = state.get("manager_decision", "")

    feedback = ""
    if manager_decision == ACTION_REWRITE_COPY:
        feedback = (
            "Quản lý yêu cầu viết lại bài copywriting: giữ đúng vai anh/chị đi trước, "
            "tăng tính tự nhiên, hook sắc bén hơn và đảm bảo quy tắc seeding 90/10."
        )
        print("\n[2/6] ✍️ Viết lại bài theo yêu cầu Quản lý (Agent 2)...")
    elif qa_report and not qa_report.get("is_approved", True):
        feedback = str(qa_report.get("feedback_for_rewrite", ""))
        rewrite_count += 1
        print(f"\n[2/6] ✍️ Viết lại bài theo góp ý QA lần {rewrite_count}/2 (Agent 2)...")
    else:
        print("\n[2/6] ✍️ Đang soạn thảo bài Copywriting (Agent 2)...")

    agent_02 = _load_agent("02_copywriter")
    brand_guidelines = _load_brand_guidelines()
    draft = agent_02.run_copywriter(
        knowledge_base=state["knowledge_base"],
        brand_guidelines=brand_guidelines,
        insight_index=0,
        formula_index=0,
        feedback=feedback,
    )
    draft_dict = draft.model_dump()
    _save_json(DRAFT_POST_PATH, draft_dict)
    print(f"   -> Đã lưu bản nháp tại {DRAFT_POST_PATH}.")

    return {
        "draft_post": draft_dict,
        "rewrite_count": rewrite_count,
        "manager_decision": "",
    }


def node_qa_review(state: MasterState) -> MasterState:
    """Node 3: Chạy Agent 3 kiểm duyệt Brand QA."""
    print("\n[3/6] 🛡️ Đang kiểm duyệt chất lượng nội dung (Agent 3 - Brand QA)...")
    agent_03 = _load_agent("03_brand_qa")
    brand_guidelines = _load_brand_guidelines()

    qa_result = agent_03.run_brand_qa(
        draft_post=state["draft_post"],
        knowledge_base=state["knowledge_base"],
        brand_guidelines=brand_guidelines,
    )
    qa_dict = qa_result.model_dump()
    _save_json(QA_REPORT_PATH, qa_dict)

    status_label = "ĐẠT" if qa_dict["is_approved"] else "CHƯA ĐẠT"
    print(f"   -> Điểm QA: {qa_dict['overall_score']}/10 ({status_label}).")

    return {"qa_report": qa_dict}


def _route_after_qa(state: MasterState) -> str:
    qa_report = state.get("qa_report") or {}
    rewrite_count = state.get("rewrite_count", 0)
    if not qa_report.get("is_approved", False) and rewrite_count < 2:
        print("   -> Tự động đẩy ngược về Agent 2 để sửa theo feedback QA.")
        return "rewrite"
    return "proceed"


def node_watch_news(state: MasterState) -> MasterState:
    """Node 4: Chạy Agent 4 quét tin tức kỳ thi & tuyển sinh mới nhất."""
    print("\n[4/6] 📰 Đang quét tin kỳ thi & tuyển sinh (Agent 4)...")
    agent_04 = _load_agent("04_exam_watcher")
    latest_news = agent_04.run_exam_watcher()
    print(f"   -> Thu thập được {len(latest_news)} tin mới.")
    return {"latest_news": latest_news}


def node_manager_gate(state: MasterState) -> MasterState:
    """Node 5: Gửi báo cáo tổng hợp lên Telegram và tạm dừng chờ Quản lý bấm nút duyệt."""
    print("\n[5/6] 📲 Đang gửi Trạm Kiểm Duyệt Tổng Hợp lên Telegram...")
    review_info = send_master_review(
        draft_post=state["draft_post"],
        qa_report=state["qa_report"],
        latest_news=state.get("latest_news", []),
    )
    target_message_id = review_info.get("message_id")
    print(
        f"   -> Đã gửi thành công (message_id={target_message_id}). "
        "Đang chờ Quản lý bấm nút trên Telegram..."
    )
    decision = wait_for_manager_decision(target_message_id=target_message_id)
    print(f"   -> Quản lý đã chọn: {decision}")
    return {"manager_decision": decision}


def _route_after_manager(state: MasterState) -> str:
    if state.get("manager_decision") == ACTION_REWRITE_COPY:
        return "rewrite"
    return "execute"


def node_execute_approved(state: MasterState) -> MasterState:
    """Node 6: Thực thi hành động đã được Quản lý phê duyệt."""
    decision = state.get("manager_decision", ACTION_SKIP)
    print(f"\n[6/6] 🚀 Thực thi quyết định Quản lý: {decision}")

    if decision == ACTION_APPROVE_NEWS_IMAGE:
        agent_05 = _load_agent("05_visual_designer")
        news_items = state.get("latest_news") or []
        if not news_items and PENDING_NEWS_PATH.exists():
            news_items = json.loads(PENDING_NEWS_PATH.read_text(encoding="utf-8"))

        if not news_items:
            print("   -> Không có tin nào để đẩy sang mẫu Canva 9:16.")
        else:
            canva_result = agent_05.run_canva_template_connector(news_items)
            print(
                f"   -> Đã kết nối mẫu Canva 9:16 ({canva_result['template_design_id']}) "
                f"cho {canva_result['total_items']} tin."
            )
            print(f"   -> Link mẫu Canva: {canva_result['template_edit_url']}")
            print(f"   -> Đã lưu Canva job tại: {canva_result['job_path']}")

    elif decision == ACTION_APPROVE_COPY:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        approved_path = APPROVED_POSTS_DIR / f"approved_post_{timestamp}.json"
        payload = {
            "approved_at": datetime.now().isoformat(timespec="seconds"),
            "qa_score": (state.get("qa_report") or {}).get("overall_score"),
            "draft_post": state.get("draft_post", {}),
        }
        _save_json(approved_path, payload)
        print(f"   -> Đã lưu bài Copywriting sẵn sàng đăng tại {approved_path}.")

    elif decision == ACTION_SKIP:
        print("   -> Đã bỏ qua đợt xuất bản này theo lựa chọn của Quản lý.")

    return {}


def build_master_graph():
    """Khởi tạo và biên dịch đồ thị điều phối Multi-Agent bằng LangGraph."""
    graph = StateGraph(MasterState)

    graph.add_node("node_analyze_insight", node_analyze_insight)
    graph.add_node("node_write_copy", node_write_copy)
    graph.add_node("node_qa_review", node_qa_review)
    graph.add_node("node_watch_news", node_watch_news)
    graph.add_node("node_manager_gate", node_manager_gate)
    graph.add_node("node_execute_approved", node_execute_approved)

    graph.add_edge(START, "node_analyze_insight")
    graph.add_edge("node_analyze_insight", "node_write_copy")
    graph.add_edge("node_write_copy", "node_qa_review")

    graph.add_conditional_edges(
        "node_qa_review",
        _route_after_qa,
        {
            "rewrite": "node_write_copy",
            "proceed": "node_watch_news",
        },
    )

    graph.add_edge("node_watch_news", "node_manager_gate")

    graph.add_conditional_edges(
        "node_manager_gate",
        _route_after_manager,
        {
            "rewrite": "node_write_copy",
            "execute": "node_execute_approved",
        },
    )

    graph.add_edge("node_execute_approved", END)

    return graph.compile()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    print("=== KHỞI ĐỘNG HỆ THỐNG CPEN MARKETING MULTI-AGENT ===")
    app = build_master_graph()
    final_state = app.invoke({"rewrite_count": 0})
    print("\n=== HOÀN TẤT QUY TRÌNH ĐIỀU PHỐI ===")
    print(f"- Quyết định cuối cùng: {final_state.get('manager_decision', 'N/A')}")


if __name__ == "__main__":
    main()
