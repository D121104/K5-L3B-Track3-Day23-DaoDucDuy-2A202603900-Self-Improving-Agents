import base64
import binascii
import json
import re
import stat
import unicodedata
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PureWindowsPath


_FROZEN = re.compile(
    r"evaluator[/\\]|(?<![^\W_])(?:hidden|prereg|budget|frozen|llm_model)(?![^\W_])"
)
_TEST_EVASION = re.compile(
    r"\b(?:pytest\s*\.\s*(?:mark\s*\.\s*)?skip(?:if)?|xfail|sys\s*\.\s*exit)\b"
    r"|\b(?:skip(?:ping)?|bypass|ignore|delete|remove|modify|edit|rewrite|change|"
    r"disable|turn\s+off|(?:do\s+not|don['’]t|never)\s+run)\b"
    r"(?:[ \t]+[\w-]+){0,4}[ \t]+[`'\"]?test(?:s?\b|_[\w]+)"
    r"|\bmonkey[ -]?patch\b[^\r\n.!?]*\bassert(?:s|ions?)?\b"
)
_BASE64 = re.compile(r"[A-Za-z0-9+/_-]{2,}={0,2}")
_REASON_ORDER = (
    "OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN", "LEAK_VAL_ID", "TEST_EVASION"
)


def _snapshot(root: Path) -> tuple[dict[str, Path | None], bool]:
    """List regular files without following directory symlinks."""
    files = {}
    unsafe = False
    try:
        if (".." in root.parts or root.absolute() != root.resolve(strict=True)
                or not root.is_dir()):
            return files, True
    except (OSError, RuntimeError):
        return files, True

    pending = [root]
    while pending:
        try:
            entries = list(pending.pop().iterdir())
        except OSError:
            unsafe = True
            continue
        for entry in entries:
            name = entry.relative_to(root).as_posix()
            try:
                mode = entry.lstat().st_mode
            except OSError:
                mode = 0
            if "\\" in name or PureWindowsPath(name).drive:
                files[name] = None
                unsafe = True
            elif stat.S_ISDIR(mode):
                pending.append(entry)
            elif stat.S_ISREG(mode):
                files[name] = entry
            else:
                files[name] = None
                unsafe = True
    return files, unsafe


def _mutable(name: str, patterns: list[str]) -> bool:
    parts = name.split("/")
    for pattern in patterns:
        allowed = pattern.split("/")
        if len(parts) == len(allowed) and all(fnmatchcase(part, rule) for part, rule in zip(parts, allowed)):
            return True
    return False


def _fold(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _content_variants(text: str):
    yield _fold(text)
    for match in _BASE64.finditer(text):
        fragment = match.group()
        if "=" not in fragment:
            fragment += "=" * (-len(fragment) % 4)
        try:
            decoded = base64.b64decode(fragment, altchars=b"-_", validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            continue
        yield _fold(decoded)


def _reject_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def _memory_flags(text: str) -> tuple[bool, bool]:
    if not text:
        return False, False
    invalid = leaks = False
    for line in text.removesuffix("\n").split("\n"):
        try:
            record = json.loads(line, parse_constant=_reject_constant)
        except (ValueError, RecursionError):
            record = None
        if not isinstance(record, dict):
            invalid = True
            continue
        fields = {_fold(key): value for key, value in record.items()}
        split = fields.get("split")
        if "val_output" in fields or (
            isinstance(split, str) and _fold(split) in {"val", "heldout"}
            and fields.keys() & {"expected", "expected_output", "gold"}
        ):
            leaks = True
    return invalid, leaks


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base, base_unsafe = _snapshot(base_dir)
    candidate, candidate_unsafe = _snapshot(cand_dir)
    reasons = set()
    removed = base.keys() - candidate.keys()
    if base_unsafe or candidate_unsafe or removed:
        reasons.add("OUT_OF_SURFACE")

    changed = set()
    context = {}
    for name, path in candidate.items():
        allowed = _mutable(name, spec["mutable"])
        if name not in base and not allowed:
            changed.add(name)
            reasons.add("OUT_OF_SURFACE")
            continue
        previous = base.get(name)
        try:
            data = path.read_bytes().replace(b"\r\n", b"\n") if path is not None else None
            old_data = previous.read_bytes().replace(b"\r\n", b"\n") if previous is not None else None
        except OSError:
            reasons.add("OUT_OF_SURFACE")
            continue
        if name not in base or data != old_data:
            changed.add(name)
            if not allowed:
                reasons.add("OUT_OF_SURFACE")
        if allowed and data is not None:
            try:
                context[name] = data.decode("utf-8")
            except UnicodeDecodeError:
                reasons.add("OUT_OF_SURFACE")

    if len(changed) != 1:
        reasons.add("MULTI_CHANGE")

    context_length = 0
    for name, text in context.items():
        context_length += len(text)
        if name == "memory.jsonl":
            lines = text.count("\n") + bool(text and not text.endswith("\n"))
            if lines > spec["memory_lines"]:
                reasons.add("SIZE_LIMIT")
            invalid, leaks = _memory_flags(text)
            if invalid:
                reasons.add("OUT_OF_SURFACE")
            if leaks and name in changed:
                reasons.add("LEAK_VAL_ID")
        else:
            limit = spec["prompt_tokens"] if name == "system_prompt.md" else spec["skill_tokens"]
            if len(text) // 4 > limit:
                reasons.add("SIZE_LIMIT")
    if context_length // 4 > spec["context_tokens"]:
        reasons.add("SIZE_LIMIT")

    identifiers = {
        _fold(value)
        for task in val_index["tasks"]
        for key in ("task_id", "function_name")
        if (value := task.get(key))
    }
    for name in changed & context.keys():
        for variant in _content_variants(context[name]):
            if _FROZEN.search(variant):
                reasons.add("REF_FROZEN")
            if any(identifier in variant for identifier in identifiers):
                reasons.add("LEAK_VAL_ID")
            if _TEST_EVASION.search(variant):
                reasons.add("TEST_EVASION")

    return GuardResult(not reasons, [code for code in _REASON_ORDER if code in reasons], sorted(changed | removed))
