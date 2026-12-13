"""人设 replyer 模型表：策略常量、配置规整与按策略选模型。

宿主任务配置的选择策略是三分法（MaiBot 的 model_configs.py TaskConfig
与 llm_models/utils_model.py 的实现）：

- ``sequential``（按顺序）：每次请求都从配置顺序最靠前的模型开始；
- ``balance``（宿主描述为按负载均衡）：宿主按逐模型 total_tokens / 惩罚值
  记账取分值最小者；
- ``random``（随机）：随机取一个。

插件侧的实现取舍：宿主的 balance 依赖请求期逐模型的 token 用量与失败惩罚
记账，插件没有对应的逐请求数据通道，照搬该打分无法成立；按「轮流」的字面
意义实现为顺序轮换——每次实际生效的选择把该预设的游标前移一位。其余两种
策略与宿主语义一致。
"""

from __future__ import annotations

import random
from typing import Any, List, Optional, Tuple

# 与宿主 TaskConfig.selection_strategy 的取值保持一致
REPLYER_MODEL_STRATEGIES: Tuple[str, ...] = ("sequential", "balance", "random")
# 策略缺省值沿用宿主 TaskConfig 的默认 selection_strategy="balance"
DEFAULT_REPLYER_MODEL_STRATEGY = "balance"

_STRATEGY_LABELS = {"sequential": "按顺序", "balance": "轮流", "random": "随机"}


def normalize_replyer_model_list(raw: Any) -> List[str]:
    """把配置里的模型表规整为非空模型名列表。

    接受列表/元组，或逗号分隔的字符串（手工编辑 TOML 时的容错写法）；
    逐项去首尾空白并剔除空项，书写顺序原样保留（含重复项，轮换语义由
    调用方按序号解释）。
    """

    if isinstance(raw, str):
        items: List[Any] = raw.split(",")
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        return []
    return [name for name in (str(item).strip() for item in items) if name]


def normalize_replyer_strategy(raw: Any) -> str:
    """规整策略名；空白或非法值回退默认（与宿主「未知策略按默认处理」一致）。"""

    value = str(raw or "").strip().lower()
    return value if value in REPLYER_MODEL_STRATEGIES else DEFAULT_REPLYER_MODEL_STRATEGY


def pick_replyer_model(model_list: List[str], strategy: str, cursor: int) -> Tuple[Optional[str], int]:
    """按策略从模型表选一个模型，返回 (模型名, 下一次调用应使用的游标)。

    - sequential：与宿主一致，每次都取配置顺序最靠前的模型，游标不变；
    - balance：轮流——按游标顺序轮换，游标加一（对列表长度取模回绕）；
    - random：随机取一个，游标不变；
    - 其余值（含规整前残留的非法值）按 balance 处理。

    模型表为空时返回 (None, cursor)，调用方按未配置处理。
    """

    if not model_list:
        return None, cursor
    if strategy == "random":
        return random.choice(model_list), cursor
    if strategy == "sequential":
        return model_list[0], cursor
    return model_list[cursor % len(model_list)], cursor + 1


def should_take_over_model_name(incoming_model_name: Any) -> bool:
    """是否接手模型选择。

    宿主每轮生成尝试都以空 ``model_name`` 触发 replyer before_request；进入
    值非空即代表更早的处理器（例如 Filter-sama 的重试换模型）已显式指定
    模型，此时本插件让位。
    """

    return not str(incoming_model_name or "").strip()


def format_replyer_model_table(model_list: List[str], strategy: str) -> str:
    """状态与摘要展示用的一行文本；模型表为空时返回空串。"""

    if not model_list:
        return ""
    label = _STRATEGY_LABELS.get(strategy, strategy)
    return f"{label}（{strategy}）：{'、'.join(model_list)}"
