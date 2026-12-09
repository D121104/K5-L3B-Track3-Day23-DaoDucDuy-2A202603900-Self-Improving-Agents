import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from harness.contracts import atomic_text, file_hash, read_json, tree_hash, write_json
from harness.registry_ops import ReleaseBlocked, smoke, smoke_label, snapshot
from tools import lock as candidate_lock


def _passed_smoke(path, *args):
    try:
        result = smoke(path, *args)
        if (isinstance(result, dict)
                and all(type(result.get(key)) is int and result[key] == 3
                        for key in ("passed", "total"))):
            return smoke_label(result)
    except ReleaseBlocked:
        raise
    except Exception as exc:
        raise ReleaseBlocked("Lỗi khi chạy smoke") from exc
    raise ReleaseBlocked("Smoke không đạt 3/3")


def release(version: str, gate_report: Path, lock: Path, approve: bool) -> dict:
    """Nhận phiên bản v1, đường dẫn biên bản gate, lock và phê duyệt tường minh.

    lock là <workspace>/results/lock.json, vì vậy workspace = lock.parent.parent
    và registry = workspace/"versions". Trình tự:

    1. Chặn khi approve khác True hoặc version khác "v1".
    2. tools.lock.verify(workspace, lock) xác minh ứng viên và PREREG còn khớp.
    3. Biên bản gate phải ACCEPT, exit_code 0, lock_hash bằng file_hash(lock),
       cand_hash và prereg_hash khớp lock.
    4. Chép candidates/<tên trong lock> sang thư mục tạm, ghi lại
       state.json.memory_sha256 = file_hash(memory.jsonl).
    5. smoke(thư mục tạm, workspace) trả {"passed": 3, "total": 3} mới đi tiếp.
    6. Tạo versions/v1 (đã có mà tree_hash khác thì chặn), ghi
       versions/v1.sha256.json = {"snapshot_hash": ...}, rồi atomic_text ACTIVE.

    Trả {"active": "v1", "smoke": "3/3", "snapshot_hash": ...}; smoke là chuỗi
    do smoke_label tạo. Mọi điều kiện không đạt ném ReleaseBlocked và giữ
    ACTIVE. Ví dụ smoke 2/3 chặn phát hành v1.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    if approve is not True or version != "v1":
        raise ReleaseBlocked("Chỉ phát hành v1 khi có phê duyệt tường minh")

    try:
        lock = Path(lock).absolute()
        workspace = lock.parent.parent
        registry = workspace / "versions"
        lock_hash = file_hash(lock)
        locked = candidate_lock.verify(workspace, lock)
        report = read_json(gate_report)
        if (not isinstance(report, dict) or report.get("decision") != "ACCEPT"
                or type(report.get("exit_code")) is not int or report["exit_code"] != 0
                or report.get("lock_hash") != lock_hash or file_hash(lock) != lock_hash
                or any(report.get(key) != locked[key] for key in ("cand_hash", "prereg_hash"))):
            raise ReleaseBlocked("Biên bản gate không chấp nhận hoặc không khớp khóa")

        candidate = candidate_lock.candidate_path(workspace, locked["candidate"])
        if registry.is_symlink():
            raise ReleaseBlocked("Thư mục registry không được là liên kết")
        destination = registry / version
        manifest_name = f"{version}.sha256.json"
        with TemporaryDirectory(prefix=".release-", dir=registry) as temp:
            staging = Path(temp)
            staged = staging / version
            shutil.copytree(candidate, staged, symlinks=True)
            if tree_hash(staged) != locked["cand_hash"]:
                raise ReleaseBlocked("Bản sao ứng viên không khớp khóa")

            state_path = staged / "state.json"
            state = read_json(state_path)
            state["memory_sha256"] = file_hash(staged / "memory.jsonl")
            write_json(state_path, state)
            snapshot_hash = tree_hash(staged)
            manifest = staging / manifest_name
            write_json(manifest, {"snapshot_hash": snapshot_hash})
            snapshot(staging, version)
            label = _passed_smoke(staged, workspace)
            if tree_hash(staged) != snapshot_hash:
                raise ReleaseBlocked("Snapshot đã đổi trong khi chạy smoke")

            if destination.exists() or destination.is_symlink():
                if tree_hash(destination) != snapshot_hash:
                    raise ReleaseBlocked("Snapshot v1 đã tồn tại với nội dung khác")
            else:
                staged.rename(destination)
            manifest.replace(registry / manifest_name)

        atomic_text(registry / "ACTIVE", f"{version}\n")
        return {"active": version, "smoke": label, "snapshot_hash": snapshot_hash}
    except ReleaseBlocked:
        raise
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, OverflowError) as exc:
        raise ReleaseBlocked("Không thể xác minh hoặc ghi bản phát hành") from exc


def rollback(to: str, registry_dir: Path) -> dict:
    """Nhận phiên bản đích và thư mục registry, trả biên bản khôi phục.

    snapshot(registry_dir, to) kiểm snapshot và state trước, sau đó
    smoke(đường dẫn snapshot) phải đạt, cuối cùng mới đổi ACTIVE nguyên tử bằng
    atomic_text. registry_dir có thể là bản nháp ngoài versions/, smoke mặc
    định lấy tác vụ từ workspace của lab. Trả active, smoke (chuỗi "3/3"),
    state_restored, state_sha256 (file_hash của state.json), memory_sha256
    (giá trị trong state). Nếu ACTIVE đã đúng đích, không ghi lại con trỏ và
    trả cùng biên bản. Snapshot thiếu, lỗi schema hoặc smoke trượt gây
    ReleaseBlocked. Ví dụ v1 về v0 cho active="v0", state_restored=True.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    try:
        registry_dir = Path(registry_dir).absolute()
        path, state = snapshot(registry_dir, to)
        label = _passed_smoke(path)
        result = {
            "active": to,
            "smoke": label,
            "state_restored": True,
            "state_sha256": file_hash(path / "state.json"),
            "memory_sha256": state["memory_sha256"],
        }
        active = registry_dir / "ACTIVE"
        try:
            current = active.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            current = None
        if current != to:
            atomic_text(active, f"{to}\n")
        return result
    except ReleaseBlocked:
        raise
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        raise ReleaseBlocked("Không thể xác minh hoặc khôi phục snapshot") from exc
