# SPDX-License-Identifier: MIT
"""服务端模型来源：类型看注册表，实例看 instance_store（与本地同一份）。

没有服务端专属的模型表结构：

* **类型** = 插件清单 `contributes.models`（`plugin_loader` 已经应用进注册表）
* **实例** = 用户配置文件（`~/.vm-settings.json` 的显式覆盖，兼容旧 `core.json`）
  里的 `custom_models.instances`（界面「添加自定义模型」写的）
* **创建** = `ModelFactory.create(model_id)`（实例优先、类型次之）

`--core-config` 指向用户配置文件；旧版 core.json 同样兼容。
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from core.backend.core import ModelFactory
from core.backend.model_instances import instance_store
from core.backend.models.registry import get_registry

from .backends import BackendUnavailable

__all__ = ["load_core_config", "available_models", "model_info", "model_ids"]


def _rows_of(data: Any) -> List[dict]:
    """从用户配置覆盖、旧 core.json 或裸实例数组里取出实例数组。

    支持三种合法形态：

    * 新版 `~/.vm-settings.json`：``[{"key": "custom_models", "value": {...}}]``；
    * 旧版 core.json：``{"custom_models": {"instances": [...]}}``；
    * 裸实例数组：``[{"name": ..., "type": ...}]``（测试/手工导出）。

    用户覆盖文件只含用户改过的键，因此不能回退去混入模板自带的旧分组配置。
    """
    mapping: Any
    if isinstance(data, list):
        if not data:
            return []
        if all(isinstance(item, dict) and "key" in item for item in data):
            mapping = {}
            for item in data:
                if "value" in item:
                    mapping[str(item["key"])] = item["value"]
                elif "default" in item:
                    mapping[str(item["key"])] = item["default"]
        else:
            return [r for r in data if isinstance(r, dict)]
    elif isinstance(data, dict):
        mapping = data
    else:
        return []

    if "custom_models" in mapping:
        inner = mapping.get("custom_models")
    elif isinstance(mapping.get("instances"), list):
        inner = mapping
    else:
        return []
    if isinstance(inner, dict):
        rows = inner.get("instances")
        if not isinstance(rows, list):
            return []               # 旧版 {role: [...]} 分组格式没有顶层实例表
    elif isinstance(inner, list):
        rows = inner
    else:
        return []
    return [r for r in rows if isinstance(r, dict)]


def load_core_config(path: str) -> Dict[str, Any]:
    """用一份本地 core.json 覆盖实例表（`--core-config`）。

    Returns:
        {"status": "ok"|"skipped"|"error", "path": ..., "count": N, "message": ...}
    """
    target = str(path or "").strip()
    if not target:
        return {"status": "skipped", "path": "", "count": 0,
                "message": "未指定 --core-config，沿用本机实例表"}
    if not os.path.isfile(target):
        return {"status": "error", "path": target, "count": 0,
                "message": "配置文件不存在：%s" % target}
    try:
        with open(target, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "path": target, "count": 0,
                "message": "配置文件不是合法 JSON：%s" % exc}
    rows = _rows_of(data)
    ok, message = instance_store.set_records(rows)   # 只替换内存，不改这份 core.json
    if not ok:
        return {"status": "error", "path": target, "count": 0, "message": message}
    print("[server] 实例表已载入：%s（%d 条）" % (target, len(rows)))
    return {"status": "ok", "path": target, "count": len(rows), "message": message}


def _roles_of(info: dict) -> List[str]:
    roles = [str(r) for r in (info.get("roles") or []) if str(r).strip()]
    if roles:
        return roles
    role = str(info.get("role") or "").strip()
    return [role] if role else []


def _reason_for(model_id: str, info: dict, is_instance: bool) -> str:
    """不可用的原因文案（与客户端 ModelFactory.create 的原文保持一致）。"""
    if is_instance:
        return ""
    if info.get("require_weights"):
        return ("模型类型 %s 需要指定权重文件：请先在「添加自定义模型」里为它添加一个实例"
                % model_id)
    weights = str(info.get("weights") or "").strip()
    return "" if weights else ""


def model_info(model_id: str) -> Optional[Dict[str, Any]]:
    """解析 model_id（实例名或类型 id）；未知返回 None。"""
    key = str(model_id or "").strip()
    if not key:
        return None
    inst = instance_store.get(key)
    if inst is not None:
        type_id = str(inst.get("type") or "")
        info = get_registry().get(type_id) or {}
        if not info:
            return {"id": key, "kind": "instance", "type": type_id, "ready": False,
                    "roles": [], "tasks": [],
                    "reason": "模型实例 %s 的类型 %r 未注册：请启用对应的 models_* 插件"
                              % (key, type_id)}
        tasks = instance_store.tasks_for(key) or _tasks_of(info)
        return {"id": key, "kind": "instance", "type": type_id, "ready": True,
                "roles": instance_store.roles_for(key) or _roles_of(info),
                "tasks": tasks, "img_size": int(info.get("img_size") or 640),
                "reason": ""}
    info = get_registry().get(key)
    if not info:
        return None
    reason = _reason_for(key, info, False)
    return {"id": key, "kind": "type", "type": key, "ready": not reason,
            "roles": _roles_of(info), "tasks": _tasks_of(info),
            "img_size": int(info.get("img_size") or 640), "reason": reason}


def _tasks_of(info: dict) -> List[str]:
    return [str(t) for t in (info.get("tasks") or []) if str(t).strip()]


def available_models() -> List[Dict[str, Any]]:
    """可用 model_id 清单：注册表里的类型 + 实例表里的实例。

    服务端只提供自己装了的类型：客户端靠「服务器列表」实时拉取模型目录，
    清单不再需要任何 backend 声明来分工。
    """
    items: List[Dict[str, Any]] = []
    for type_id in sorted(get_registry().keys()):
        info = model_info(type_id)
        if info is not None:
            items.append(info)
    for name in instance_store.names():
        info = model_info(name)
        if info is not None:
            items.append(info)
    return items


def model_ids() -> List[str]:
    return [item["id"] for item in available_models()]


def create_model(model_id: str):
    """按本地的规则创建并加载模型；失败抛 BackendUnavailable（文案同客户端）。"""
    key = str(model_id or "").strip()
    info = model_info(key)
    if info is None:
        raise BackendUnavailable("未知 model_id：%r" % key)
    model = ModelFactory.create(key)
    if model is None:
        raise BackendUnavailable(
            info.get("reason")
            or ("模型 %r 加载失败：权重不可用或缺少运行依赖（详见服务端日志）" % key))
    return model
