# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from math import comb

from harness.contracts import TraceRow, is_hash
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    hash_fields = ("base_hash", "cand_hash", "evaluator_hash", "budget_hash", "lock_hash")
    if not isinstance(lock, dict) or not all(is_hash(lock.get(key)) for key in hash_fields):
        raise EvidenceError("Thiếu hoặc sai hash trong khóa")
    tasks = lock.get("tasks")
    if not isinstance(tasks, dict) or not tasks:
        raise EvidenceError("Khóa không có tập tác vụ hợp lệ")
    if any(not isinstance(task_id, str) or not task_id for task_id in tasks):
        raise EvidenceError("task_id trong khóa không hợp lệ")

    positions = {task_id: i for i, task_id in enumerate(sorted(tasks))}
    run = None
    for branch, (version, rows, config_key) in enumerate((
        ("v0", base, "base_hash"), ("v1", cand, "cand_hash")
    )):
        if not isinstance(rows, list):
            raise EvidenceError(f"Trace {version} phải là danh sách")
        seen = set()
        for line, row in enumerate(rows, start=1):
            try:
                trace = TraceRow.from_dict(row)
            except (TypeError, ValueError) as exc:
                raise EvidenceError(f"Trace {version} dòng {line} không hợp lệ: {exc}") from exc

            if (not all(isinstance(value, str) for value in
                        (trace.task_id, trace.family, trace.model, trace.run_id, trace.reason))
                    or not all(isinstance(tag, str) for tag in trace.failed_tags)
                    or not all(isinstance(event, dict) for event in trace.events)):
                raise EvidenceError(f"Trace {version} dòng {line} sai kiểu dữ liệu")
            task_id = trace.task_id
            location = f"Trace {version}, tác vụ {task_id}"
            if task_id not in tasks:
                raise EvidenceError(f"{location}: không có trong khóa")
            if task_id in seen:
                raise EvidenceError(f"{location}: task_id bị trùng")
            seen.add(task_id)

            task = tasks[task_id]
            if not isinstance(task, dict):
                raise EvidenceError(f"{location}: mục tác vụ trong khóa không hợp lệ")
            expected = {
                "split": "val", "version": version, "config_hash": lock[config_key],
                "task_hash": task.get("sha256"), "family": task.get("family"),
                **{key: lock[key] for key in ("evaluator_hash", "budget_hash", "lock_hash")},
            }
            for field, value in expected.items():
                if getattr(trace, field) != value:
                    raise EvidenceError(f"{location}: sai {field}")
            if trace.protected is not task.get("protected"):
                raise EvidenceError(f"{location}: sai protected")

            call_ids = trace.usage.get("call_ids")
            if (not isinstance(call_ids, list) or not 1 <= len(call_ids) <= 3
                    or not all(isinstance(call_id, str) and call_id for call_id in call_ids)
                    or len(set(call_ids)) != len(call_ids)):
                raise EvidenceError(f"{location}: usage.call_ids không hợp lệ")

            identity = (trace.mode, trace.model, trace.seed, trace.run_id)
            if run is None:
                run = identity
            elif identity != run:
                raise EvidenceError(f"{location}: mode, model, seed hoặc run_id không đồng nhất")

            i = positions[task_id]
            if type(trace.pair_order) is not int or trace.pair_order != 2 * i + (i + branch) % 2:
                raise EvidenceError(f"{location}: sai pair_order")

        missing = tasks.keys() - seen
        if missing:
            raise EvidenceError(f"Trace {version} thiếu task_id: {', '.join(sorted(missing))}")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    table = {"n11": 0, "b": 0, "c": 0, "n00": 0, "c_protected": 0, "flips": []}
    after = {row["task_id"]: row["passed"] for row in cand}
    for row in sorted(base, key=lambda row: row["task_id"]):
        task_id = row["task_id"]
        passed_before, passed_after = row["passed"], after[task_id]
        if passed_before == passed_after:
            table["n11" if passed_before else "n00"] += 1
            continue

        direction = "b" if passed_after else "c"
        is_protected = task_id in protected
        table[direction] += 1
        if direction == "c" and is_protected:
            table["c_protected"] += 1
        table["flips"].append({
            "task_id": task_id, "family": row["family"],
            "direction": direction, "protected": is_protected,
        })
    return table


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    if any(type(count) is not int or count < 0 for count in (b, c)):
        raise ValueError("b và c phải là số nguyên không âm")
    if abs(b - c) <= 1:
        return 1.0
    m = b + c
    # Cộng hệ số nguyên trước để chỉ làm tròn khi chia lần cuối.
    return (2 * sum(comb(m, i) for i in range(min(b, c) + 1))) / (1 << m)


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    reasons = []
    gain = stats["b"] - stats["c"]
    minimum = prereg["min_net_gain"]
    if gain < minimum:
        reasons.append(f"Mức tăng ròng {gain} thấp hơn ngưỡng min_net_gain={minimum}.")

    for stat, threshold, label in (
        ("c", "max_broken", "Số bài bị hồi quy"),
        ("c_protected", "max_protected_broken", "Số bài được bảo vệ bị hồi quy"),
        ("critical", "max_critical", "Số lỗi nghiêm trọng"),
        ("token_increase_pct", "max_token_increase_pct", "Phần trăm tăng token"),
    ):
        value, maximum = stats[stat], prereg[threshold]
        if value > maximum:
            reasons.append(f"{label} ({value}) vượt ngưỡng {threshold}={maximum}.")

    if prereg["require_significance"] and stats["p_value"] > prereg["alpha"]:
        reasons.append(f"Giá trị p ({stats['p_value']}) vượt ngưỡng alpha={prereg['alpha']}.")

    return ("REJECT" if reasons else "ACCEPT"), reasons
