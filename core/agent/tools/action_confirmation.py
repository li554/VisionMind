# SPDX-License-Identifier: MIT
"""破坏性 action 的硬性执行确认门。

只有 AI(scope=agent) 的 ActionTool 会经过这里；人工/GUI 通过
ActionRegistry.call 直接调用时由界面自己弹确认框，不受影响。

规则：
* 动作名末段含 delete/remove/clear/reset/overwrite 等破坏性动词时，必须在真正
  调用前得到注入 confirmer 的明确批准；没有注入、返回 False、抛异常或用户
  超时未回应，一律拒绝执行。
* 模型不能通过工具参数自行确认：参数中出现 confirmed/skip_confirm 等确认绕过
  键本身会被拒绝（真正的确认只来自宿主的 confirmer）。
* 无头测试通过给 ActionTool / DynamicToolManager 注入 confirmer 来覆盖批准与
  拒绝两条路径；另有显式环境变量 VISIONMIND_TEST_AUTO_CONFIRM_ACTIONS 供既有
  自动化链路使用（不属于模型可控输入）。
"""
from __future__ import annotations

import json
import re

#: 破坏性动词（按 action 名末段的下划线/连字符分词匹配）
DESTRUCTIVE_VERBS = frozenset({
    "delete", "del", "rm", "remove", "clear", "reset", "overwrite", "drop",
    "destroy", "erase", "purge", "wipe", "unlink", "truncate", "merge",
    "shutdown", "kill", "format",
})

#: 模型不得通过参数自行表达“用户已确认”
CONFIRM_BYPASS_PARAMS = frozenset({
    "confirmed", "confirm", "skip_confirm", "skip_confirmation",
    "user_confirmed", "auto_confirm", "force_confirm", "approved",
    "approve", "yes",
})

_TOKEN_SPLIT = re.compile(r"[^a-z0-9]+")


def action_tokens(action_name: str) -> list:
    """取 action 名末段并按非字母数字切词（如 project.delete_project_data → ['delete','project','data']）。"""
    tail = str(action_name or "").rsplit(".", 1)[-1].lower()
    return [tok for tok in _TOKEN_SPLIT.split(tail) if tok]


def is_destructive_action(action_name: str) -> bool:
    """动作名末段含破坏性动词则返回 True。"""
    return any(tok in DESTRUCTIVE_VERBS for tok in action_tokens(action_name))


def bypass_params_present(params: dict) -> list:
    """返回试图自行确认的参数字段名（大小写不敏感）。"""
    out = []
    for key in (params or {}):
        if str(key).strip().lower() in CONFIRM_BYPASS_PARAMS:
            out.append(str(key))
    return sorted(out)


def safe_params(params: dict) -> dict:
    """生成可 JSON 序列化的展示副本（只用于确认提示，不参与执行决策）。"""
    out = {}
    for key, value in dict(params or {}).items():
        try:
            json.dumps(value)
            out[str(key)] = value
        except (TypeError, ValueError):
            out[str(key)] = repr(value)
    return out


def build_confirmation_request(action_name: str, description: str, params: dict) -> dict:
    """构造交给宿主 confirmer 的确认请求。"""
    return {
        "kind": "destructive_action",
        "action": action_name,
        "description": description or "",
        "params": safe_params(params),
        "question": "AI 请求执行破坏性动作 %s，是否允许？" % action_name,
    }
