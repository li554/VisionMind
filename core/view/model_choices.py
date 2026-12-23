# SPDX-License-Identifier: MIT
"""设置页「默认模型」下拉的候选来源。

背景：core/core.json 里模型下拉的 options 是受版本控制的数据，不会随插件
启停、模型实例增删而变化，于是出现了示例模型可选 sam3_radio / yoloe-26x
这种当前安装里根本不存在的型号；普通模型则是一条没有 type 的裸配置，
在界面上只能当输入框用。

候选必须实时取「当前可用模型 ∩ 用户启用白名单」，与标注页模型菜单
（plugins/annotation/interfaces/annotation_interface.py 的 _rebuild_*_menu）
同一语义。本模块是所有设置页（QML 版与经典 QWidget 版）的唯一候选源，
页面自己不再读 schema 里的 options。
"""
from __future__ import annotations

import copy
from typing import Any, Dict, Iterable, List, Optional

from core.backend.models.registry import PLACEHOLDER_MODEL_IDS
from core.view import model_roles


def _model_keys() -> Dict[str, str]:
    """设置键 → 模型角色：内置角色用显式键，插件新增角色按 <role>_model 推导。

    以前这里是写死的四个键，于是 text_model / understand_model 这类由插件声明
    的角色拿不到动态候选（下拉里只剩 core.json 里的老型号）。现在改为从
    core.view.model_roles 推导，角色一多自动覆盖。
    """
    mapping = dict(model_roles.ROLE_MODEL_KEYS)
    return {key: role for role, key in mapping.items()}


#: 设置键 → 模型角色（兼容旧名字；内容由 model_roles 推导）
MODEL_KEYS: Dict[str, str] = _model_keys()

#: 候选来源说明（追加到 description 末尾）
CHOICE_NOTE = "（候选来自当前已安装的模型插件与启用白名单，随插件启停变化）"

#: 该角色一个可用模型都没有时的提示（追加到 description 末尾）
EMPTY_HINT = "当前没有可用模型：请在模型管理页添加模型实例，或启用对应的模型插件。"

#: 配置值对应的模型已不可用（类型未注册/未启用白名单）。用 %s 填当前值。
UNAVAILABLE_NOTE = "当前值 %s 不可用：对应模型类型未启用或未选择白名单。"

#: 候选非空但当前值不在其中，会被回落成候选首项（%s=原值，%s=新值）。
FALLBACK_NOTE = "原值 %s 已被回落为 %s。"


def _log(message: str) -> None:
    print("[ModelChoices] %s" % message)


def filter_enabled(available: Iterable[str], enabled: Any) -> List[str]:
    """可用清单与启用白名单求交集（与标注页模型菜单一致的语义）。

    白名单为空、全是失效 id、或格式不对时都回落成全量：以前那种「白名单
    过期就把内置模型全过滤掉」的表现会被误读成「模型全丢了」，所以这里
    沿用 annotation_interface._effective_enabled 的规则。
    """
    available = [str(item) for item in (available or [])]
    if enabled is None:
        return available
    if isinstance(enabled, str):
        enabled = [enabled]
    try:
        wanted = [str(item).strip() for item in enabled if str(item).strip()]
    except TypeError:
        return available
    keep = [item for item in available if item in wanted]
    return keep or available


#: 兼容旧名字；占位模型 id 的唯一来源是 core/backend/models/registry.py
PLACEHOLDER_IDS = PLACEHOLDER_MODEL_IDS


def _drop_placeholders(ids: Iterable[str]) -> List[str]:
    """剔除联调用契约桩。

    桩模型只在不加载任何模型插件时存在，既能跑通契约又不需要权重；但它不是
    可用的真实模型，出现在下拉里会让人误以为「普通模型只有 stub 可选」，还会
    在候选非空时把用户的 plain_model 从真实型号改写成 stub 并落盘。
    """
    return [item for item in ids if item not in PLACEHOLDER_IDS]


def choices_for(role: Optional[str], task_type: Optional[str] = None) -> List[str]:
    """某角色当前可选的模型 id（已按启用白名单过滤，保持注册顺序）。"""
    if not role:
        return []
    try:
        from core import model_api
        available = model_api.builtin_provider.list_ids(role, task_type)
    except Exception as exc:  # noqa: BLE001 - 取不到候选不应让设置页打不开
        _log("读取角色 %s 的可用模型失败：%s" % (role, exc))
        return []
    enabled: Any = None
    try:
        from core import model_api as api
        from core.common.settings import settings
        enabled = settings.get(api.role_enabled_key(role), None)
    except Exception as exc:  # noqa: BLE001
        _log("读取角色 %s 的白名单失败：%s" % (role, exc))
        enabled = None
    return _drop_placeholders(filter_enabled(available, enabled))


def describe(role: Optional[str]) -> str:
    """一句话说明某角色当前有几个可选模型（供日志与调试）。"""
    ids = choices_for(role)
    if not ids:
        return "%s：没有可用模型" % (role or "?")
    return "%s：%d 个可用（%s）" % (role or "?", len(ids), "、".join(ids))


def apply(schema: Optional[Iterable[dict]],
          choices: Optional[Dict[str, List[str]]] = None,
          persist: bool = True) -> List[dict]:
    """返回注入了动态候选的 schema 副本（深拷贝，不改原列表）。

    - 候选非空：type 归为 combo、options 用候选、default 与 value 落到候选内。
      当前值已经失效时顺手写回 settings（persist=True），否则会出现「界面上
      显示 sam3、推理时仍拿 sam3_local 去建模型」的割裂。
    - 候选为空：保留数据文件里的兜底 options（模型插件全关时至少不至于变成
      空下拉），只把「为什么是空的」写进 description；配置值原样不动。
    """
    items = copy.deepcopy(list(schema or []))
    cache: Dict[str, List[str]] = {}
    for role, ids in (choices or {}).items():
        cache[role] = [str(item) for item in (ids or [])]
    for item in items:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "")
        role = MODEL_KEYS.get(key) or model_roles.role_for_model_key(key)
        if not role:
            continue
        if role not in cache:
            cache[role] = choices_for(role)
        _inject(item, cache[role], persist)
    return items


def key_status(key: str) -> dict:
    """判断某个模型键当前值是否还能用（供设置页标「不可用」）。

    返回 {"key", "role", "value", "available", "reason"}：
    - 键不是模型键：role 为空、available=True（不归本模块管）；
    - 候选为空：available=False，reason="no_choices"；
    - 当前值不在候选里：available=False，reason="missing"。
    """
    role = MODEL_KEYS.get(key) or model_roles.role_for_model_key(key)
    out = {"key": key, "role": role or "", "value": "", "available": True, "reason": ""}
    if not role:
        return out
    try:
        from core.common.settings import settings
        value = str(settings.get(key, "") or "")
    except Exception:  # noqa: BLE001
        value = ""
    out["value"] = value
    ids = choices_for(role)
    if not ids:
        out["available"] = False
        out["reason"] = "no_choices"
    elif value and value not in ids:
        out["available"] = False
        out["reason"] = "missing"
    return out


def _append_note(item: dict, note: str) -> None:
    text = str(item.get("description") or "").strip()
    if note in text:
        return
    item["description"] = (text + note) if text else note


def _inject(item: dict, ids: List[str], persist: bool) -> None:
    key = str(item.get("key") or "")
    raw_value = item.get("value")
    raw_default = item.get("default")
    current = "" if raw_value is None else str(raw_value)
    default = "" if raw_default is None else str(raw_default)
    if not ids:
        # 该角色一个可用模型都没有：保留兜底 options，提示去装插件或加实例。
        # 配置里若还指着某个模型，明确说明它现在不可用（不悄悄改成空值）。
        _append_note(item, EMPTY_HINT)
        if current:
            _append_note(item, UNAVAILABLE_NOTE % current)
        return
    if default in ids:
        target = default
    elif current in ids:
        target = current
    else:
        target = ids[0]
    item["type"] = "combo"
    item["options"] = list(ids)
    item["default"] = target
    if current not in ids:
        item["value"] = target
        if current:
            _append_note(item, FALLBACK_NOTE % (current, target))
        if persist:
            _persist(key, current, target)
    _append_note(item, CHOICE_NOTE)


def _persist(key: str, old: str, new: str) -> None:
    """把失效的模型键修正成候选内的值（只在设置页构建时发生一次）。"""
    try:
        from core.common.settings import settings
        settings.set(key, new)
    except Exception as exc:  # noqa: BLE001
        _log("修正 %s 失败：%s" % (key, exc))
        return
    _log("%s 的旧值 %r 不在可用模型里，已修正为 %r" % (key, old, new))
