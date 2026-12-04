"""注入通道的统一导出。"""

from .base import (
    InjectedBlock,
    append_text_item,
    assemble_blocks,
    build_user_message_snapshot,
    prepend_to_first_system_text,
    replace_text_in_user_items,
)
from .preset_blocks import (
    LABEL_BEHAVIOR,
    LABEL_EXPRESSION,
    LABEL_IDENTITY_CORRECTION,
    LABEL_PERSONA,
    build_behavior_block,
    build_expression_block,
    build_identity_correction_block,
    build_persona_block,
    preset_item_texts,
)
from .system_replace import (
    personalize_shell,
    replace_official_values_in_system,
    replace_planner_system_text,
    replace_replyer_system_text,
    rewrite_first_system_item,
)

__all__ = [
    "InjectedBlock",
    "LABEL_BEHAVIOR",
    "LABEL_EXPRESSION",
    "LABEL_IDENTITY_CORRECTION",
    "LABEL_PERSONA",
    "append_text_item",
    "assemble_blocks",
    "build_behavior_block",
    "build_expression_block",
    "build_identity_correction_block",
    "build_persona_block",
    "build_user_message_snapshot",
    "personalize_shell",
    "prepend_to_first_system_text",
    "preset_item_texts",
    "replace_official_values_in_system",
    "replace_planner_system_text",
    "replace_replyer_system_text",
    "replace_text_in_user_items",
    "rewrite_first_system_item",
]
