import shutil
from dataclasses import asdict
from pathlib import Path

from harness.contracts import canonical

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if any(cluster.get("split") != "dev" for cluster in clusters):
        raise ValueError("Chỉ nhận cụm dev")

    event_fields = ("suite", "passed", "attempt", "failed_tags")
    cards = []
    for cluster in clusters[:max(0, min(3, max_cards))]:
        events = []
        for evidence in cluster.get("evidence", []):
            if evidence.get("split", "dev") != "dev":
                continue
            event = evidence["event"]
            events.append({field: event[field] for field in event_fields if field in event})
        cards.append({"key": cluster["key"], "count": len(cluster["task_ids"]), "events": events})

    skills_dir = config_dir / "skills"
    skills = [] if skills_dir.is_symlink() else sorted(skills_dir.glob("*.md"))
    paths = [config_dir / "system_prompt.md", *skills, config_dir / "memory.jsonl"]
    config = {
        path.relative_to(config_dir).as_posix(): path.read_text(encoding="utf-8")
        for path in paths if not path.is_symlink() and path.is_file()
    }
    return [
        {"role": "system", "content": (
            "Use only the dev cards and snapshot to propose one configuration change. "
            "Return one JSON object with change_type, target_file, content, target_cluster, "
            "hypothesis, predicted_delta_pp, and predicted_token_change_pct. "
            "Use edit_prompt for system_prompt.md, add_skill for a new skills/*.md file, "
            "or add_memory to append one to five JSON objects to memory.jsonl, one per line."
        )},
        {"role": "user", "content": canonical({"split": "dev", "cards": cards, "config": config})},
    ]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if out_dir.exists() or out_dir.is_symlink():
        raise ValueError("Thư mục ứng viên đã tồn tại")

    # Check the allowed target and content even for directly constructed proposals.
    parse_proposal(canonical(asdict(proposal)))
    source = base_dir / proposal.target_file
    if source.is_symlink() or (proposal.change_type == "add_skill" and source.parent.is_symlink()):
        raise ValueError("Tệp đích không được đi qua liên kết tượng trưng")
    if proposal.change_type == "add_skill" and source.exists():
        raise ValueError("Skill đã tồn tại")

    try:
        with source.open(encoding="utf-8", newline="") as stream:
            before = stream.read()
    except FileNotFoundError:
        before = ""

    after = proposal.content
    if proposal.change_type == "add_memory":
        separator = "\n" if before and not before.endswith("\n") else ""
        after = before + separator + proposal.content.strip() + "\n"
    if before.replace("\r\n", "\n") == after.replace("\r\n", "\n"):
        raise ValueError("Đề xuất không thay đổi nội dung")

    shutil.copytree(base_dir, out_dir, symlinks=True)
    target = out_dir / proposal.target_file
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(after, encoding="utf-8", newline="")
    write_candidate_record(out_dir, proposal, before, after)
    return out_dir
