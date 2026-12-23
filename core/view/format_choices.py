# SPDX-License-Identifier: MIT
"""设置页「默认导出格式 / 默认任务类型」下拉的候选来源。

背景：core/core.json 里这两个下拉的 options 是受版本控制的数据，不会随插件
启停变化，于是新增一个标注格式插件后设置页里仍然只列着 labelme / yoloseg /
yolodet / coco / voc，用户想选插件格式也没得选。

候选必须实时取「当前已装载的标注格式」（export_dispatcher.all_formats）与
「当前已注册的任务类型」（task_registry.ids），与项目设置面板、版本导出校验
用的是同一份注册表。本模块是设置页（QML 版与经典 QWidget 版）的唯一候选源，
页面自己不再读 schema 里的 options；core.json 里的 options 只作注册表不可用
时的兜底。
"""
from __future__ import annotations

import copy
from typing import Dict, Iterable, List, Optional

#: 设置键 → 候选类型（format=标注格式，task=任务类型）
FORMAT_KEYS: Dict[str, str] = {
    "default_export_format": "format",
    "default_export_task": "task",
}

#: 候选来源说明（追加到 description 末尾）
CHOICE_NOTE = "（候选来自已装载的标注格式插件与任务注册表，随插件启停变化）"

#: 候选为空时的提示（追加到 description 末尾）
EMPTY_HINT = "当前没有可用的标注格式：请确认 annotation_formats 插件已启用。"

#: 配置值不在候选里、被回落成候选首项（%s=原值，%s=新值）
FALLBACK_NOTE = "原值 %s 已被回落为 %s。"


def _log(message: str) -> None:
    print("[FormatChoices] %s" % message)


def _ensure_formats_loaded() -> None:
    """注册表为空时按插件清单补一次登记（服务端/MCP 进程可能没走过启动引导）。"""
    try:
        from core.backend.formats.registry import format_registry
        if format_registry.handlers():
            return
        from core.plugin_bootstrap import bootstrap_manifest_contributions
        bootstrap_manifest_contributions(kinds=("formats",))
    except Exception as exc:  # noqa: BLE001 - 取不到候选不应让设置页打不开
        _log("装载标注格式失败：%s" % exc)


def format_choices() -> List[str]:
    """当前可选的导出格式（规范 id，按任务声明顺序 + 通用格式）。"""
    _ensure_formats_loaded()
    try:
        from core.service.export_dispatcher import export_dispatcher
        return [str(fmt) for fmt in export_dispatcher.all_formats()]
    except Exception as exc:  # noqa: BLE001
        _log("读取可用标注格式失败：%s" % exc)
        return []


def task_choices() -> List[str]:
    """当前可选的任务类型 id（按注册顺序）。"""
    try:
        from core.common.task_registry import task_registry
        return [str(tid) for tid in task_registry.ids()]
    except Exception as exc:  # noqa: BLE001
        _log("读取任务类型失败：%s" % exc)
        return []


def choices_for(kind: Optional[str]) -> List[str]:
    """按候选类型取当前候选（kind 为 format / task，其它返回空）。"""
    if kind == "format":
        return format_choices()
    if kind == "task":
        return task_choices()
    return []


def describe(kind: Optional[str]) -> str:
    """一句话说明某类候选当前有几个（供日志与调试）。"""
    ids = choices_for(kind)
    if not ids:
        return "%s：没有可用候选" % (kind or "?")
    return "%s：%d 个（%s）" % (kind or "?", len(ids), "、".join(ids))


def apply(schema: Optional[Iterable[dict]],
          choices: Optional[Dict[str, List[str]]] = None,
          persist: bool = True) -> List[dict]:
    """返回注入了动态候选的 schema 副本（深拷贝，不改原列表）。

    - 候选非空：type 归为 combo、options 用候选、default 与 value 落到候选内。
      当前值已失效时顺手写回 settings（persist=True），否则会出现「界面上显示
      插件格式、导出时仍拿已卸载格式去查处理器」的割裂。
    - 候选为空：保留数据文件里的兜底 options（格式插件全关时至少不至于变成
      空下拉），只把「为什么是空的」写进 description；配置值原样不动。
    """
    items = copy.deepcopy(list(schema or []))
    cache: Dict[str, List[str]] = {}
    for kind, ids in (choices or {}).items():
        cache[kind] = [str(item) for item in (ids or [])]
    for item in items:
        if not isinstance(item, dict):
            continue
        kind = FORMAT_KEYS.get(str(item.get("key") or ""))
        if not kind:
            continue
        if kind not in cache:
            cache[kind] = choices_for(kind)
        _inject(item, cache[kind], persist, kind)
    return items


def key_status(key: str) -> dict:
    """判断某个格式键的当前值是否还能用（供设置页标「不可用」）。

    返回 {"key", "kind", "value", "available", "reason"}：
    - 键不是格式键：kind 为空、available=True（不归本模块管）；
    - 候选为空：available=False，reason="no_choices"；
    - 当前值不在候选里：available=False，reason="missing"。
    """
    kind = FORMAT_KEYS.get(key)
    out = {"key": key, "kind": kind or "", "value": "", "available": True, "reason": ""}
    if not kind:
        return out
    try:
        from core.common.settings import settings
        value = str(settings.get(key, "") or "")
    except Exception:  # noqa: BLE001
        value = ""
    out["value"] = value
    ids = choices_for(kind)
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


def _normalize_task(value: str) -> str:
    """任务类型的历史长名归一（detection -> det、segmentation -> seg）。"""
    try:
        from core.common.task_registry import task_registry
        return task_registry.normalize(value)
    except Exception:  # noqa: BLE001
        return value


def _inject(item: dict, ids: List[str], persist: bool, kind: str = "") -> None:
    key = str(item.get("key") or "")
    raw_value = item.get("value")
    raw_default = item.get("default")
    current = "" if raw_value is None else str(raw_value)
    default = "" if raw_default is None else str(raw_default)
    original = current
    if kind == "task":
        # 任务类型有历史长名（detection / segmentation），先归一再判断是否失效，
        # 否则 segmentation 会被当成失效值回落成 det（语义变了）。
        current = _normalize_task(current) if current else ""
        default = _normalize_task(default) if default else ""
    if not ids:
        # 一个候选都没有：保留兜底 options，提示去启用格式插件（不悄悄清空配置）
        _append_note(item, EMPTY_HINT)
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
        if original:
            _append_note(item, FALLBACK_NOTE % (original, target))
        if persist:
            _persist(key, original, target)
    elif original != current:
        # 只是写法归一（segmentation -> seg），语义未变，但配置要写回新写法
        item["value"] = current
        if persist:
            _persist(key, original, current)
    _append_note(item, CHOICE_NOTE)


def _persist(key: str, old: str, new: str) -> None:
    """把失效的格式键修正成候选内的值（只在设置页构建时发生一次）。"""
    try:
        from core.common.settings import settings
        settings.set(key, new)
    except Exception as exc:  # noqa: BLE001
        _log("修正 %s 失败：%s" % (key, exc))
        return
    _log("%s 的旧值 %r 不在可用候选里，已修正为 %r" % (key, old, new))