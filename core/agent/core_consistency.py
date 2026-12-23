"""界面知识一致性检测。

把「声明 / 源码扫描 / 运行时控件树 / 动作注册表」放在一起比对，
找出同一处界面在不同来源里描述不一致的情况。
单向只读：不改登记表、不弹窗，返回结构化报告，供测试场景与统合脚本消费。

检测项：
- title_drift：同一个 id 被多个来源登记，但标题（归一化后）不同；
- where_drift：同一个 id 的不同来源指向不同的位置描述；
- empty_title：条目没有标题（搜索命中率会明显变差）。

注意：同一个标题出现在不同类型上（导航页「模型管理」+ 页面里的标签「模型管理」、
按钮「保存」+ 标签「保存」）是正常的命名重叠，不是不一致，不做判定。

用法：
    from core.agent.core_consistency import detect
    report = detect()            # 不需要主窗口也能跑（纯登记表）
    report = detect(main_window) # 有主窗口时会把运行时扫描结果一起比对
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Iterable, List

from core.agent import ui_merge


def _entry_view(entry: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": entry.get("id", ""),
        "title": entry.get("title", ""),
        "kind": entry.get("kind", ""),
        "source": entry.get("source", ""),
        "where": entry.get("where", ""),
    }


def analyze(entries: Iterable[Dict[str, Any]], limit: int = 50) -> Dict[str, Any]:
    """对未合并的原始条目做一致性分析（可单独测试，不依赖 Qt）。"""
    items = [dict(item) for item in entries if item]
    drifts: List[Dict[str, Any]] = []
    by_source: Dict[str, int] = defaultdict(int)
    by_kind: Dict[str, int] = defaultdict(int)
    by_id: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for item in items:
        by_source[str(item.get("source", ""))] += 1
        by_kind[str(item.get("kind", ""))] += 1
        by_id[str(item.get("id", ""))].append(item)

    for entry_id, group in by_id.items():
        titles = {ui_merge.normalize_title(item.get("title")) for item in group}
        titles.discard("")
        if len(titles) > 1:
            drifts.append({
                "type": "title_drift",
                "id": entry_id,
                "titles": sorted(titles),
                "entries": [_entry_view(item) for item in group],
            })
        wheres = {str(item.get("where", "")).strip() for item in group}
        wheres.discard("")
        if len(wheres) > 1:
            drifts.append({
                "type": "where_drift",
                "id": entry_id,
                "wheres": sorted(wheres),
                "entries": [_entry_view(item) for item in group],
            })

    for item in items:
        if not ui_merge.normalize_title(item.get("title")):
            drifts.append({"type": "empty_title", "id": str(item.get("id", "")),
                           "entries": [_entry_view(item)]})

    return {
        "ok": not drifts,
        "total": len(items),
        "drift_count": len(drifts),
        "by_source": dict(sorted(by_source.items())),
        "by_kind": dict(sorted(by_kind.items())),
        "drifts": drifts[:limit],
        "truncated": len(drifts) > limit,
    }


def detect(main_window=None, limit: int = 50) -> Dict[str, Any]:
    """收集当前全部界面知识（含运行时扫描）并做一致性分析。"""
    try:
        entries = ui_merge._raw_entries(main_window, True)  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001 - 检测器本身不能把主流程拖崩
        return {"ok": False, "error": f"收集界面知识失败: {exc}", "total": 0, "drift_count": 0, "drifts": []}
    return analyze(entries, limit=limit)
