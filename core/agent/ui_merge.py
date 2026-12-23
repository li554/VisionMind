# SPDX-License-Identifier: MIT
"""界面知识三层合并：可执行动作 > 运行时控件树 > 源码静态扫描（外加手写声明）。

四个来源各自强在哪：

- 动作（ActionRegistry）：参数、枚举、默认值、能否直接执行 —— 最详细；
- 运行时控件树（ui_scanner）：页面里真实存在的按钮/输入/面板，带所在分组；
- 源码静态扫描（dialog_scan）：对话框还没打开，就知道里面有哪些字段和按钮；
- 手写声明（插件 uiGuide / 内置表）：人手写的，比扫描准，但通常更稀疏。

合并规则（优先级 action > 手写声明 > 运行时扫描 > 静态扫描）：

- 去重键 =（种类组, 归一化标题）。只有标题「完全相等」才算同一个东西；
  标题互相包含的只记 related，不合并 —— 否则「删除」与「删除该模型」会被误判。
- 同组冲突保留最高优先级来源，其余来源记入 sources / duplicate_ids，
  Agent 因此知道「这处界面还能用哪个 action 精确调用」。
- 每次现算不缓存：插件装卸、页面重建后立刻反映。
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from core.common.ui_guide import normalize_kind, term_tokens, ui_guide

# ---------------------------------------------------------------- 来源与优先级

SOURCE_ACTION = "action"
SOURCE_DECLARED = "declared"
SOURCE_RUNTIME = "runtime"
SOURCE_STATIC = "static"

SOURCE_LABELS: Dict[str, str] = {
    SOURCE_ACTION: "可执行动作",
    SOURCE_DECLARED: "插件声明",
    SOURCE_RUNTIME: "页面控件",
    SOURCE_STATIC: "源码静态扫描",
}

#: 数值越大越权威（同一处界面只呈现一个，其余作为别名来源挂在 sources 上）
SOURCE_PRIORITY: Dict[str, int] = {
    SOURCE_ACTION: 40,
    SOURCE_DECLARED: 30,
    SOURCE_RUNTIME: 20,
    SOURCE_STATIC: 10,
}

#: 只有同一「组」内的元素才可能被判定为同一个东西
KIND_GROUPS: Dict[str, str] = {
    "button": "act", "tool": "act", "menu": "act", "shortcut": "act",
    # nav 与 panel 同属"位置"；plugin 独占一组：插件摘要与它自己的导航页是两回事
    # （摘要回答"这个插件干什么"、页面回答"这个页面怎么用"），合并会把页面吞掉
    "nav": "place", "panel": "place",
    "plugin": "plugin",
    "dialog": "dialog",
    "input": "input", "option": "input",
    "label": "text",
}

_MNEMONIC_RE = re.compile(r"\(\s*&?[A-Za-z0-9]\s*\)")
_TAB_RE = re.compile(r"\t.*$")
_SPACE_RE = re.compile(r"[\s\u00a0]+")
_FULLWIDTH = str.maketrans({chr(0xFF01 + i): chr(0x21 + i) for i in range(94)})


def normalize_title(text: Any) -> str:
    """把标题归一化成比较用的键：去助记符/快捷键/括号、全角转半角、去空白、小写。"""
    value = str(text or "")
    if not value:
        return ""
    value = value.translate(_FULLWIDTH).replace("\u3000", " ")
    value = _TAB_RE.sub("", value)
    value = _MNEMONIC_RE.sub("", value)
    value = value.replace("&", "")
    value = _SPACE_RE.sub("", value)
    return value.strip().lower()


def _kind_group(kind: str) -> str:
    return KIND_GROUPS.get(kind or "", kind or "other")


def _element_entry(item, source: str) -> Dict[str, Any]:
    return {
        "id": item.id,
        "kind": item.kind,
        "title": item.title,
        "description": item.description,
        "where": item.where,
        "plugin": item.plugin,
        "order": int(item.order or 100),
        "source": source,
        "source_label": SOURCE_LABELS.get(source, source),
        "extra": dict(item.extra or {}),
    }


def _action_entries() -> List[Dict[str, Any]]:
    """把注册表里的动作也当成界面元素：scope=ui 算按钮，scope=agent 算工具。"""
    try:
        from core.common.action_registry import ActionRegistry
        metas = ActionRegistry.instance().list_actions()
    except Exception:  # noqa: BLE001
        return []
    entries: List[Dict[str, Any]] = []
    registry = ActionRegistry.instance()
    for meta in metas:
        kind = "button" if (meta.scope or "ui") == "ui" else "tool"
        try:
            params = dict(meta.params or {})
        except Exception:  # noqa: BLE001
            params = {}
        owner_class = ""
        try:
            instance = registry.get_instance(meta.name)
            owner_class = type(instance).__name__ if instance is not None else ""
        except Exception:  # noqa: BLE001
            owner_class = ""
        entries.append({
            "id": "action:%s" % meta.name,
            "kind": kind,
            "title": meta.description or meta.name,
            "description": "动作 %s（类别 %s，%s）" % (
                meta.name,
                meta.category or "通用",
                "只读" if meta.read_only else "可执行",
            ),
            "where": meta.category or "通用",
            "plugin": "",
            "order": 200,
            "source": SOURCE_ACTION,
            "source_label": SOURCE_LABELS[SOURCE_ACTION],
            "extra": {},
            "action": meta.name,
            "owner_class": owner_class,
            "params": params,
            "read_only": bool(meta.read_only),
        })
    return entries


def _nav_entries(main_window=None) -> List[Dict[str, Any]]:
    try:
        from core.agent.ui_index import _nav_elements
        return [_element_entry(item, SOURCE_RUNTIME) for item in _nav_elements(main_window)]
    except Exception:  # noqa: BLE001
        return []


def _raw_entries(main_window=None, include_actions: bool = True) -> List[Dict[str, Any]]:
    """收集四个来源的原始条目（未去重）。"""
    entries: List[Dict[str, Any]] = []
    try:
        from core.common import shortcut_scan
        shortcut_scan.ensure_registered(main_window)
    except Exception:  # noqa: BLE001
        pass
    for item in ui_guide.list():
        extra = item.extra or {}
        if extra.get("source") == "static":
            source = SOURCE_STATIC
        elif extra.get("scan"):
            source = SOURCE_RUNTIME
        else:
            source = SOURCE_DECLARED
        entries.append(_element_entry(item, source))
    entries.extend(_nav_entries(main_window))
    if include_actions:
        entries.extend(_action_entries())
    return entries


# ---------------------------------------------------------------- 合并

def _related_map(merged: List[Dict[str, Any]]) -> Dict[str, List[str]]:
    """同一组内标题互相包含的，只记 related —— 帮 Agent 找到「说法不同但同一处」。"""
    buckets: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for item in merged:
        norm = normalize_title(item.get("title"))
        if len(norm) < 2:
            continue
        key = (_kind_group(item.get("kind", "")), norm[:2])
        buckets.setdefault(key, []).append(item)
    related: Dict[str, List[str]] = {}
    for group in buckets.values():
        if len(group) < 2 or len(group) > 24:
            continue
        for left in group:
            left_norm = normalize_title(left.get("title"))
            if len(left_norm) < 2:
                continue
            for right in group:
                if left is right:
                    continue
                right_norm = normalize_title(right.get("title"))
                if len(right_norm) < 2 or right_norm == left_norm:
                    continue
                if right_norm in left_norm or left_norm in right_norm:
                    related.setdefault(left["id"], []).append(right["id"])
    return {key: values[:5] for key, values in related.items()}


def merge_knowledge(main_window=None, include_actions: bool = True) -> List[Dict[str, Any]]:
    """三层合并去重后的界面地图。

    返回值每项在 `ui_guide.to_dict()` 的字段之外，还带：
    `source`（权威来源）、`sources`（同一处的全部来源）、
    `duplicate_ids`（被合并掉的等价条目 id）、`related`（标题相近但不同的条目）。
    """
    entries = _raw_entries(main_window, include_actions)
    buckets: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    order: List[Tuple[str, str]] = []
    for entry in entries:
        norm = normalize_title(entry.get("title"))
        group = _kind_group(entry.get("kind", ""))
        if group == "plugin":
            key = (group, str(entry["id"]))
        elif norm:
            key = (group, norm)
        else:
            key = ("id", str(entry["id"]))
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(entry)
    merged: List[Dict[str, Any]] = []
    for key in order:
        group = sorted(buckets[key],
                       key=lambda e: (-SOURCE_PRIORITY.get(e["source"], 0), str(e["id"])))
        head = dict(group[0])
        head["sources"] = [item["source"] for item in group]
        if len(group) > 1:
            head["duplicate_ids"] = [item["id"] for item in group[1:]]
            head["duplicate_sources"] = [item["source"] for item in group[1:]]
            # 被合并掉的页面扫描条目带着「这一处属于哪一页」，补到 head 上，
            # 否则按钮被动作吃掉后，页面上就看不到它了
            head_extra = head.setdefault("extra", {})
            for other in group[1:]:
                other_page = (other.get("extra") or {}).get("page")
                if other_page and not head_extra.get("page"):
                    head_extra["page"] = other_page
        merged.append(head)
    related = _related_map(merged)
    for item in merged:
        values = related.get(item["id"])
        if values:
            item["related"] = values
    return merged


def _score(item: Dict[str, Any], terms: List[str]) -> int:
    if not terms:
        return 1
    rid = str(item.get("id", "")).lower()
    title = str(item.get("title", "")).lower()
    description = str(item.get("description", "")).lower()
    where = str(item.get("where", "")).lower()
    score = 0
    for term_low in terms:
        if term_low in rid:
            score += 5
        if term_low in title:
            score += 4
        if term_low in description:
            score += 2
        if term_low in where:
            score += 1
    return score


def _useful_terms(query: str) -> List[str]:
    """检索词：丢掉英文的 2 字片段（hello→he/el/ll/lo 会命中一堆无关动作）。"""
    terms = term_tokens(query)
    kept = [term for term in terms if len(term) >= 3 or not term.isascii()]
    return kept or terms


def _match_of(item: Dict[str, Any], terms: List[str]) -> str:
    """命中的字段名：id/title 算强命中，description/where 算弱命中。"""
    fields = {
        "id": str(item.get("id", "")).lower(),
        "title": str(item.get("title", "")).lower(),
        "description": str(item.get("description", "")).lower(),
        "where": str(item.get("where", "")).lower(),
    }
    for name in ("id", "title", "description", "where"):
        value = fields[name]
        for term_low in terms:
            if term_low and term_low in value:
                return name
    return ""


def search(query: str, kind: str = "", limit: int = 10,
           main_window=None) -> List[Dict[str, Any]]:
    """按自然语言检索界面元素（合并视图）。"""
    terms = _useful_terms(query)
    wanted = normalize_kind(kind, "") if kind else ""
    strong: List[Tuple[int, Dict[str, Any], str]] = []
    weak: List[Tuple[int, Dict[str, Any], str]] = []
    for item in merge_knowledge(main_window):
        if wanted and item.get("kind") != wanted:
            continue
        score = _score(item, terms)
        if score <= 0:
            continue
        match = _match_of(item, terms)
        pair = (score, item, match)
        if match in ("id", "title"):
            strong.append(pair)
        else:
            weak.append(pair)
    def _sort(items):
        items.sort(key=lambda p: (-p[0], str(p[1].get("kind")), str(p[1].get("id"))))
    _sort(strong)
    _sort(weak)
    try:
        limit = max(1, min(int(limit or 10), 50))
    except (TypeError, ValueError):
        limit = 10
    # 有强命中时只给强命中（描述里擦边的不算），完全没有强命中才退回弱命中，
    # 且最多 5 条 —— 否则「搜 Hello」会混进一堆无关动作。
    picked = strong[:limit] if strong else weak[:min(limit, 5)]
    result: List[Dict[str, Any]] = []
    for score, item, match in picked:
        payload = dict(item)
        payload["score"] = score
        payload["match"] = match
        result.append(payload)
    return result


def _enrich_page(item: Dict[str, Any], merged: List[Dict[str, Any]]) -> Dict[str, Any]:
    """导航页/面板：附上该页的控件与它自己注册的动作，Agent 才知道「这页怎么用」。"""
    if item.get("kind") not in ("nav", "panel"):
        return item
    payload = dict(item)
    extra = payload.get("extra") or {}
    page = str(extra.get("page") or "")
    if not page and str(payload.get("id", "")).startswith("nav:"):
        page = payload["id"].split(":", 1)[1]
    page_class = str(extra.get("page_class") or "")
    widgets: List[Dict[str, Any]] = []
    for other in merged:
        if other.get("id") == payload.get("id"):
            continue
        if other.get("kind") not in ("button", "tool", "input", "option",
                                     "panel", "label", "menu"):
            continue
        other_extra = other.get("extra") or {}
        if page and str(other_extra.get("page") or "") == page:
            widgets.append({
                "id": other.get("id"),
                "kind": other.get("kind"),
                "title": other.get("title"),
                "where": other.get("where"),
                "action": other.get("action", ""),
            })
    actions: List[Dict[str, Any]] = []
    if page_class:
        for other in merged:
            if other.get("source") != SOURCE_ACTION:
                continue
            if other.get("owner_class") != page_class:
                continue
            actions.append({
                "id": other.get("id"),
                "action": other.get("action"),
                "title": other.get("title"),
                "read_only": bool(other.get("read_only")),
                "params": sorted((other.get("params") or {}).keys()),
            })
    payload["page"] = page
    payload["page_class"] = page_class
    payload["widgets"] = widgets[:40]
    payload["actions"] = actions[:20]
    payload["counts"] = {"widgets": len(widgets), "actions": len(actions)}
    if not widgets:
        payload["hint"] = ("这一页没有扫描到控件：可能页面尚未构建（懒加载），"
                           "可先打开该页面或调用 ui.rescan 重扫")
    return payload


def describe(element_id: str, main_window=None) -> Optional[Dict[str, Any]]:
    """查一个界面元素的详情；`action:xxx` 转动作详情，`dialog:xxx` 转对话框步骤。"""
    key = str(element_id or "").strip()
    if not key:
        return None
    if key.startswith("action:"):
        name = key.split(":", 1)[1]
        try:
            from core.common.action_registry import ActionRegistry
            info = ActionRegistry.instance().describe_action(name)
        except Exception:  # noqa: BLE001
            info = None
        if info:
            info["kind"] = "button" if (info.get("scope") or "ui") == "ui" else "tool"
            info["source"] = SOURCE_ACTION
            info["source_label"] = SOURCE_LABELS[SOURCE_ACTION]
            return info
        return None
    if key.startswith("dialog:"):
        try:
            from core.common import dialog_scan
            dialog_scan.ensure_dialog_scan()
            info = dialog_scan.dialog_steps(key.split(":", 1)[1])
        except Exception:  # noqa: BLE001
            info = None
        if info and info.get("steps"):
            info.setdefault("kind", "dialog")
            info.setdefault("id", key)
            info["source"] = SOURCE_STATIC
            info["source_label"] = SOURCE_LABELS[SOURCE_STATIC]
            return info
        return None
    merged = merge_knowledge(main_window)
    for item in merged:
        if item.get("id") == key:
            return _enrich_page(item, merged)
    norm = normalize_title(key)
    if norm:
        for item in merged:
            if normalize_title(item.get("title")) == norm:
                return _enrich_page(item, merged)
    return None


def counts(main_window=None, include_actions: bool = True) -> Dict[str, int]:
    """合并视图按种类的数量。"""
    result: Dict[str, int] = {}
    for item in merge_knowledge(main_window, include_actions):
        kind = item.get("kind", "")
        result[kind] = result.get(kind, 0) + 1
    return result


def coverage(main_window=None, include_actions: bool = True) -> Dict[str, Any]:
    """四源覆盖情况：各来源多少条、合并掉多少、扫描了哪些页面。"""
    raw = _raw_entries(main_window, include_actions)
    merged = merge_knowledge(main_window, include_actions)
    per_source: Dict[str, int] = {key: 0 for key in SOURCE_LABELS}
    pages = set()
    for entry in raw:
        source = entry.get("source", "")
        per_source[source] = per_source.get(source, 0) + 1
        page = (entry.get("extra") or {}).get("page")
        if source == SOURCE_RUNTIME and page:
            pages.add(page)
    by_kind = counts(main_window, include_actions)
    page_details: List[Dict[str, Any]] = []
    try:
        from core.common import ui_scanner
        reports = ui_scanner.last_reports()
        for page_key in sorted(reports):
            page_details.append(reports[page_key].to_dict())
    except Exception:  # noqa: BLE001
        page_details = []
    return {
        "sources": per_source,
        "source_labels": dict(SOURCE_LABELS),
        "priority": dict(SOURCE_PRIORITY),
        "raw_total": len(raw),
        "merged_total": len(merged),
        "merged_away": max(0, len(raw) - len(merged)),
        "by_kind": by_kind,
        "scanned_pages": len(pages),
        "pages": page_details,
        "dialogs": per_source.get(SOURCE_STATIC, 0),
        "hint": "同一处界面只呈现一个来源（action > 手写声明 > 页面扫描 > 源码扫描），"
                "其余来源记在该条目的 sources 里；ui.dialog_steps 可查对话框里的字段顺序。",
    }
