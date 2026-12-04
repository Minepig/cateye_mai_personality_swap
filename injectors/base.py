# 注入通道的底层工具：提示块渲染与 Context Item 快照构造。
#
# 宿主 1.4.x 的提示由 request_items 承载，每项形如
#   {"item_type": "UserMessageItem", "parts": [{"type": "text", "text": ...}], "meta": {...}}
# Hook 里拿到的 items 与模型请求预览日志中的 request_items 同构。
#
# 注入分两条通道：
#   1. 替换式：锚点命中时原地改写官方段落（system 身份段 / user 里的官方风格原文）；
#   2. 追加式：两级定位都未命中时在 items 末尾追加一条 UserMessageItem，保证人格仍然生效。

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, List, Optional
from uuid import uuid4

ITEM_ID_PREFIX = "mps"
NEWLINE = "\n"


@dataclass(slots=True)
class InjectedBlock:
    # 提示块独立标签，例如「【人格约束】」「【当前人格预设】」
    label: str
    # 标签下的正文
    text: str

    def render(self) -> str:
        body = self.text.strip(NEWLINE)
        if not body:
            return ""
        return f"{self.label}{NEWLINE}{body}"


def assemble_blocks(blocks: Iterable[InjectedBlock], separator: str = NEWLINE) -> str:
    """把多个提示块按给定分隔符拼接为一段文本，略过空块。"""

    rendered = [block.render() for block in blocks]
    return separator.join(item for item in rendered if item).strip()


def build_user_message_snapshot(
    text: str,
    *,
    logical_turn_id: str = ITEM_ID_PREFIX,
    sanitize: bool = False,
) -> dict[str, Any]:
    """构造一条可回传宿主的 UserMessageItem 快照。

    宿主在 Hook 返回后按 item_type 重建 item 列表；item_id 与会话内其他 item
    不冲突即可。sanitize=True 时对文本做字段清洗（见 _sanitize_text）。
    """

    content = _sanitize_text(text) if sanitize else str(text or "")
    return {
        "item_type": "UserMessageItem",
        "parts": [{"type": "text", "text": content}],
        "meta": {
            "item_id": f"{ITEM_ID_PREFIX}-{uuid4().hex}",
            "logical_turn_id": logical_turn_id or ITEM_ID_PREFIX,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        },
    }


def append_text_item(
    items: List[Any],
    text: str,
    *,
    logical_turn_id: str = ITEM_ID_PREFIX,
    sanitize: bool = False,
) -> Optional[List[Any]]:
    """在 items 末尾追加一条纯文本 UserMessageItem。

    返回新列表（不修改入参）。文本为空或 items 非法时返回 None，由调用方按
    原 items 继续，注入失败不影响宿主原有请求。
    """

    body = str(text or "").strip()
    if not body:
        return None
    if not isinstance(items, list):
        return None
    appended = list(items)
    appended.append(
        build_user_message_snapshot(body, logical_turn_id=logical_turn_id, sanitize=sanitize)
    )
    return appended


def replace_text_in_user_items(
    items: List[Any],
    needle: str,
    replacement: str,
) -> tuple[List[Any], int]:
    """把 UserMessageItem 文本中出现的 needle 精确替换为 replacement。

    返回 (新列表, 替换处数)。只动文本 part 内的字面匹配，保留 part 的其余字段与
    item 顺序；替换后把连续空行压回至多一个空行，避免风格原文留下多余留白。
    """

    target = str(needle or "")
    if not isinstance(items, list):
        return [], 0
    if not target:
        return list(items), 0

    out: List[Any] = []
    replaced = 0
    for raw in items:
        parts = raw.get("parts") if isinstance(raw, dict) else None
        if (
            not isinstance(raw, dict)
            or raw.get("item_type") != "UserMessageItem"
            or not isinstance(parts, list)
        ):
            out.append(raw)
            continue
        new_parts: List[Any] = []
        changed = False
        for part in parts:
            if (
                isinstance(part, dict)
                and part.get("type") == "text"
                and isinstance(part.get("text"), str)
                and target in part["text"]
            ):
                new_parts.append(
                    {**part, "text": _collapse_blank_runs(part["text"].replace(target, str(replacement or "")))}
                )
                changed = True
                replaced += 1
            else:
                new_parts.append(part)
        out.append({**raw, "parts": new_parts} if changed else raw)
    return out, replaced


def _collapse_blank_runs(text: str) -> str:
    """把连续空行压缩到至多一个空行，并去掉首尾空白行。"""

    kept: List[str] = []
    blanks = 0
    for line in str(text or "").split(NEWLINE):
        if line.strip():
            blanks = 0
            kept.append(line)
            continue
        blanks += 1
        if blanks <= 1:
            kept.append(line)
    return NEWLINE.join(kept).strip(NEWLINE)


def _sanitize_text(text: str) -> str:
    """清理注入文本中的控制字符与多余空行，避免破坏宿主的段落结构。"""

    cleaned = "".join(
        ch for ch in str(text or "") if ch in (NEWLINE, "\t") or ord(ch) >= 32
    )
    return _collapse_blank_runs(cleaned)


def prepend_to_first_system_text(items: List[Any], prefix: str) -> Optional[List[Any]]:
    """把 prefix 拼接到首条 SystemMessageItem 的首个文本 part 最前面。

    - 前缀经 _sanitize_text 清洗，清洗后为空返回 None（调用方按原 items 继续）；
    - 前缀与原正文之间留一个空行，正文为空时只保留前缀；
    - 只动首条 SystemMessageItem 的首个文本 part，其余 item/part 原样透传；
    - items 非法 / 无 SystemMessageItem / 无文本 part → 返回 None。
    """

    body = _sanitize_text(prefix).strip()
    if not body or not isinstance(items, list):
        return None
    for index, raw in enumerate(items):
        if not isinstance(raw, dict) or raw.get("item_type") != "SystemMessageItem":
            continue
        parts = raw.get("parts")
        if not isinstance(parts, list):
            return None
        for part_index, part in enumerate(parts):
            if (
                isinstance(part, dict)
                and part.get("type") == "text"
                and isinstance(part.get("text"), str)
            ):
                original = part["text"]
                text = f"{body}\n\n{original}" if original.strip() else body
                new_parts = list(parts)
                new_parts[part_index] = {**part, "text": text}
                out = list(items)
                out[index] = {**raw, "parts": new_parts}
                return out
        return None
    return None
