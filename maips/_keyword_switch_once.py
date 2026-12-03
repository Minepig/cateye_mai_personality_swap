# 夺舍麦麦随包模板：指定用户发送关键词后切换一次人格
#
# 行为：
#   - 只有 ALLOWED_USER_IDS 里的用户（留空时为管理员）发来、正文包含 KEYWORD
#     的消息才触发；
#   - 每次触发在当前聊天流内按权重抽一次（排除当前人格，保证换一个）；
#   - 其余消息一律否决本轮内置自动替换，普通聊天不会切换人格。
#
# 用法：复制本文件到插件数据目录的 scripts/ 下并去掉文件名前的下划线
#       （data/plugins/<插件 id>/scripts/keyword_switch_once.py），再在 WebUI
#       勾选「启用脚本」并保存，热重载后生效（/mps script reload 可手动触发）。
# 注意：本脚本否决全部自动替换。想恢复配置页的概率/关键词自动切换时，
#       删除数据目录里的这个脚本文件即可。

import random

from mps_api import on_event

# 触发关键词，与配置页 condition.non_bot_keywords 无关
KEYWORD = "【切换人格】"
# 允许触发的 QQ 号（字符串）；留空表示只认管理员（配置页 admin_user_ids）
ALLOWED_USER_IDS = set()


@on_event("message")
def switch_once_by_keyword(ctx):
    # 内置自动替换完全交给本脚本决定：任何消息都先否决
    ctx.veto()
    if ctx.is_command or ctx.is_notify:
        return
    if ALLOWED_USER_IDS and ctx.user_id not in ALLOWED_USER_IDS:
        return
    if not ALLOWED_USER_IDS and not ctx.caller_is_admin:
        return
    if KEYWORD not in ctx.text:
        return

    params = ctx.get_swap_params()
    weights = {"main": float(params["main_weight"])}
    weights.update({str(name): float(weight) for name, weight in params["preset_weights"].items()})
    current = ctx.current_preset()
    current_key = "main" if current is None else current
    pool = {name: weight for name, weight in weights.items() if weight > 0 and name != current_key}
    if not pool:
        ctx.log("关键词触发切换：没有其它可选人格，本次保持现状")
        return

    names = list(pool)
    picked = random.choices(names, weights=[pool[name] for name in names], k=1)[0]
    if picked == "main":
        ctx.revert()
    else:
        ctx.swap(picked)
