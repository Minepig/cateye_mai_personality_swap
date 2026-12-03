# 替换式注入：改写 system 消息里的官方人格/行为段落为预设内容。
#
# 宿主 1.4.x 结构（自 1.4.8 真实模型请求日志核对）：
#
#   replyer system = "{identity}\n{chat_attention_block}\n\n{attention_drift_block}"
#     identity               = "你的名字是{bot_name}{，也有人叫你…}。\n{personality}"
#     chat_attention_block   以「在该聊天中的部分背景信息如下，」开头（无内容时为空）
#     attention_drift_block  以「注意力漂移风格：」开头（未启用时为空）
#
#   planner system 首行 = "你的名字是{bot_name}…你的性格：{personality}。你的行为风格是：{behavior_style}"
#     其后是空行与正文；focus 模板写作 "{bot_name}的行为风格：{behavior_style}"
#
# 表达风格（reply_style）在 1.4.x 已不在 system 里，改由 user 模板的 {reply_style}
# 占位渲染；插件按宿主配置里的官方风格原文做精确替换（见 plugin.py）。
#
# 安全策略：优先按宿主配置原文（personality.personality、behavior_style、
# bot.nickname）定位并替换，不依赖模板措辞；配置原文未命中时退回固定标记
# 锚点；两者都未命中返回 None，由调用方回退追加式注入，因此替换失败不会让
# 人格失效，也不会误删官方内容。

from __future__ import annotations

import re
from typing import Any, Callable, List, Optional

# replyer 身份段起点（宿主 _build_personality_prompt 固定文案）
REPLYER_IDENTITY_PREFIX = "你的名字是"
# 身份段结束标记：注意力块前缀与漂移块前缀，任一出现即为身份段结束
REPLYER_ATTENTION_PREFIX = "在该聊天中的部分背景信息如下，"
REPLYER_DRIFT_PREFIX = "注意力漂移风格："

# planner 行为段标记：默认模板「你的行为风格是：」，focus 模板「{bot_name}的行为风格：」
PLANNER_STYLE_MARK = "你的行为风格是："
PLANNER_STYLE_MARK_NAMED = "的行为风格："
# planner 首行与正文之间的空行：行为段到此处结束
PLANNER_BODY_SEP = "\n\n"

# 官方配置值参与字面替换的最小长度：过短的值（例如只有「温柔」两个字）容易
# 在模板正文里误命中，跳过后由调用方走标记锚点或追加式
MIN_OFFICIAL_VALUE_CHARS = 8

# 身份段/行为段健全性阈值。被替换的区段整段删除，超过阈值即视为宿主模板结构
# 变化（例如在身份段前新增了安全规则），返回 None 由调用方回退追加式。
IDENTITY_MAX_CHARS = 4000
IDENTITY_MAX_LINES = 60
BEHAVIOR_MAX_CHARS = 4000
BEHAVIOR_MAX_LINES = 60

# planner 外壳固定句式（1.4.8 默认模板与 focus 模板实测文案，{name} 为官方昵称）。
# 只在这些已知句式内替换昵称，避免把 system 其它段落里出现的官方昵称一并改写。
PLANNER_SHELL_SENTENCES = (
    "你的名字是{name}",
    "{name}的人格特征：",
    "{name}的行为风格：",
    "为 {name} 决定下一步行动",
    "不要替 {name} 输出回复正文",
)


def _line_count(text: str) -> int:
    """非空行数。"""

    return sum(1 for line in text.splitlines() if line.strip())


def _identity_end(text: str, start: int) -> int:
    """返回身份段结束位置：注意力块/漂移块前缀的最早出现处，都没有则到文本末尾。"""

    candidates = [
        index
        for marker in (REPLYER_ATTENTION_PREFIX, REPLYER_DRIFT_PREFIX)
        if (index := text.find(marker, start)) >= 0
    ]
    return min(candidates) if candidates else len(text)


def replace_official_values_in_system(
    text: str,
    *,
    official_personality: str = "",
    preset_persona: str = "",
    official_behavior: str = "",
    preset_behavior: str = "",
    official_name: str = "",
    preset_name: str = "",
) -> Optional[str]:
    """按宿主配置原文替换 system 文本里的官方性格段与行为段。

    匹配目标是宿主从 bot_config 注入的配置值（personality.personality、
    personality.behavior_style、bot.nickname），模板文件里的文字不参与定位：
    用户改写 planner/replyer 的 system 模板措辞、切换非 zh-CN 模板后仍能命中，
    只要模板还在引用对应的占位符。

    名字只替换「你的名字是{nickname}」前缀，模板其它位置出现的昵称不动；focus
    模板的「{bot_name}的行为风格：」由 personalize_shell 单独处理。短于
    MIN_OFFICIAL_VALUE_CHARS 的值不参与匹配。全部未命中返回 None。
    """

    normalized = str(text or "")
    if not normalized:
        return None

    pairs = [
        (str(official_personality or "").strip(), str(preset_persona or "").strip()),
        (str(official_behavior or "").strip(), str(preset_behavior or "").strip()),
    ]
    pairs = [
        (needle, replacement)
        for needle, replacement in pairs
        if needle and replacement and len(needle) >= MIN_OFFICIAL_VALUE_CHARS
    ]
    # 长值优先：行为风格与性格文本互相包含时，先替换长串
    pairs.sort(key=lambda pair: len(pair[0]), reverse=True)

    changed = False
    for needle, replacement in pairs:
        if needle in normalized:
            normalized = normalized.replace(needle, replacement, 1)
            changed = True

    name = str(official_name or "").strip()
    new_name = str(preset_name or "").strip()
    if name and new_name and name != new_name:
        prefix = f"{REPLYER_IDENTITY_PREFIX}{name}"
        if prefix in normalized:
            normalized = normalized.replace(prefix, f"{REPLYER_IDENTITY_PREFIX}{new_name}", 1)
            changed = True

    return normalized if changed else None


def replace_replyer_system_text(
    text: str,
    *,
    bot_name: str = "",
    preset_persona: str = "",
) -> Optional[str]:
    """把 replyer system 文本里的官方身份段替换为预设身份。

    结构切分（1.4.8）：身份段从「你的名字是」开始，到注意力块前缀或漂移块前缀
    结束；两段提示块原样保留。锚点缺失或身份段超限返回 None。
    """

    normalized = str(text or "")
    offset = len(normalized) - len(normalized.lstrip())
    if not normalized[offset:].startswith(REPLYER_IDENTITY_PREFIX):
        return None
    end = _identity_end(normalized, offset)
    region = normalized[offset:end]
    if len(region) > IDENTITY_MAX_CHARS or _line_count(region) > IDENTITY_MAX_LINES:
        return None

    identity_lines: List[str] = []
    name = str(bot_name or "").strip()
    if name:
        identity_lines.append(f"你的名字是{name}。")
    persona = str(preset_persona or "").strip()
    if persona:
        identity_lines.append(persona)
    new_identity = "\n".join(identity_lines)
    if not new_identity:
        return None

    tail = normalized[end:]
    if tail and not tail.startswith("\n"):
        tail = "\n" + tail
    return f"{normalized[:offset]}{new_identity}{tail}"


def _planner_style_mark(text: str, bot_name: str) -> tuple[int, str]:
    """定位 planner 行为段标记，返回 (下标, 标记原文)；未命中返回 (-1, "")。"""

    bot = str(bot_name or "").strip()
    if bot:
        named = f"{bot}{PLANNER_STYLE_MARK_NAMED}"
        index = text.find(named)
        if index >= 0:
            return index, named
    index = text.find(PLANNER_STYLE_MARK)
    if index >= 0:
        return index, PLANNER_STYLE_MARK
    index = text.find(PLANNER_STYLE_MARK_NAMED)
    if index >= 0:
        return index, PLANNER_STYLE_MARK_NAMED
    return -1, ""


def replace_planner_system_text(
    text: str,
    *,
    bot_name: str = "",
    preset_persona: str = "",
    preset_behavior: str = "",
    shell_name: str = "",
) -> Optional[str]:
    """把 planner system 文本里的官方性格段与行为段替换为预设内容。

    结构（1.4.8）：
        "你的名字是{bot_name}…你的性格：{personality}。你的行为风格是：{behavior_style}"
        空行
        正文

    preset_persona 非空时，把「你的名字是」到行为段标记之间的官方姓名/性格段
    整段换成预设姓名与预设性格；preset_behavior 非空时，把行为段标记之后到
    首个空行之间的官方行为风格换成预设行为。两个替换都基于宿主的固定标记，
    不依赖用户可改的性格正文。

    shell_name（预设配置了人格名时传入）：把已知外壳句式里的官方昵称换成
    人格名，让决策模型看到的指称随预设变化。单字官方昵称放弃外壳替换。

    标记未命中或区段超限返回 None（调用方回退追加）。
    """

    normalized = str(text or "")
    index, mark = _planner_style_mark(normalized, bot_name)
    if index < 0:
        return None

    persona = str(preset_persona or "").strip()
    if persona:
        identity_start = normalized.find(REPLYER_IDENTITY_PREFIX)
        if 0 <= identity_start < index:
            persona_region = normalized[identity_start:index]
            if len(persona_region) > IDENTITY_MAX_CHARS or _line_count(persona_region) > IDENTITY_MAX_LINES:
                return None
            name = str(shell_name or bot_name or "").strip()
            rebuilt: List[str] = []
            if name:
                rebuilt.append(f"你的名字是{name}。")
            rebuilt.append(f"你的性格：{persona}。")
            normalized = f"{normalized[:identity_start]}{''.join(rebuilt)}{normalized[index:]}"
            index, mark = _planner_style_mark(normalized, bot_name)

    after = index + len(mark)
    separator = normalized.find(PLANNER_BODY_SEP, after)
    end = separator if separator >= 0 else len(normalized)
    behavior_region = normalized[after:end]
    if len(behavior_region) > BEHAVIOR_MAX_CHARS or _line_count(behavior_region) > BEHAVIOR_MAX_LINES:
        return None

    new_behavior = str(preset_behavior or "").strip()
    replaced = f"{normalized[:after]}{new_behavior}{normalized[end:]}"

    shell = str(shell_name or "").strip()
    bot = str(bot_name or "").strip()
    if shell and bot and shell != bot and len(bot) >= 2:
        replaced = personalize_shell(replaced, bot, shell)
    return replaced


def personalize_shell(text: str, bot: str, shell: str) -> str:
    """在 PLANNER_SHELL_SENTENCES 各句式内把官方昵称替换为预设人格名。

    对每个句式构造匹配（昵称两侧允许模板渲染产生的空白），命中后仅把命中片段内
    整词出现的官方昵称换成人格名，句式外的文本一律不动。
    """

    word_pattern = re.compile(r"(?<![0-9A-Za-z_])" + re.escape(bot) + r"(?![0-9A-Za-z_])")
    for template in PLANNER_SHELL_SENTENCES:
        chunks = [re.escape(part) for part in template.split("{name}")]
        name_group = rf"\s*{re.escape(bot)}\s*"
        pattern = re.compile(name_group.join(chunks))
        text = pattern.sub(lambda match: word_pattern.sub(shell, match.group(0)), text)
    return text


def rewrite_first_system_item(
    items: List[Any],
    rewriter: Callable[[str], Optional[str]],
) -> Optional[List[Any]]:
    """对 items 中第一条 SystemMessageItem 的首个文本 part 执行 rewriter。

    - 遍历保留全部 items；仅原地改写第一条 SystemMessageItem 的文本 part，
      其余 item/part 原样透传（meta、顺序、replay 关联不变）。
    - rewriter 返回 None 表示未命中官方内容 → 整体返回 None（调用方回退追加）；
    - items 为空 / 无 SystemMessageItem / 无文本 part → 返回 None。
    """

    if not isinstance(items, list):
        return None
    out: List[Any] = []
    rewritten = False
    for raw in items:
        if (
            not rewritten
            and isinstance(raw, dict)
            and raw.get("item_type") == "SystemMessageItem"
        ):
            parts = raw.get("parts")
            if isinstance(parts, list):
                new_parts: List[Any] = []
                inner_changed = False
                for part in parts:
                    if (
                        not inner_changed
                        and isinstance(part, dict)
                        and part.get("type") == "text"
                        and isinstance(part.get("text"), str)
                    ):
                        new_text = rewriter(part.get("text", ""))
                        if new_text is None:
                            return None  # 未命中：整体放弃，调用方回退
                        new_parts.append({**part, "text": new_text})
                        inner_changed = True
                    else:
                        new_parts.append(part)
                if inner_changed:
                    out.append({**raw, "parts": new_parts})
                    rewritten = True
                    continue
        out.append(raw)
    if not rewritten:
        return None
    return out
