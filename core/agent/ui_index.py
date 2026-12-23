# SPDX-License-Identifier: MIT
"""界面知识索引：让 agent 知道软件里有哪些导航页、按钮、对话框、面板。

三类来源合并：

1. 声明式登记（`core/common/ui_guide.py`，含内置表与插件的 `uiGuide`）
2. 运行时导航页（`MainWindow._plugin_interfaces`）
3. 运行时可执行动作（`ActionRegistry`，scope=ui 视为按钮，scope=agent 视为工具）

不缓存：每次查询现取，插件装卸后自动反映。
"""

from typing import Dict, List, Optional

from core.common.ui_guide import UiElement, _terms, normalize_kind, ui_guide
from core.common import ui_scanner


def _plugin_of(widget) -> str:
    """从控件类所在模块推断插件 id（plugins.<id>.xxx → <id>）。"""
    try:
        module = type(widget).__module__ or ""
    except Exception:  # noqa: BLE001
        return ""
    if not module.startswith("plugins."):
        return ""
    parts = module.split(".")
    return parts[1] if len(parts) > 1 else ""


def _nav_elements(main_window) -> List[UiElement]:
    """从主窗口的导航页注册表推导界面元素。"""
    items: List[UiElement] = []
    interfaces = getattr(main_window, "_plugin_interfaces", None)
    if not interfaces:
        return items
    try:
        pairs = list(interfaces.items())
    except Exception:  # noqa: BLE001
        return items

    # 导航栏真实顺序：QML 版（NavRailMixin）与 QWidget 版（NavigationBar）都维护这两个列表，
    # 元素是 route_key。有了它才能回答“左侧导航栏底部第 2 项是模型管理”这种位置问题。
    nav = getattr(main_window, "navigationInterface", None)
    top_keys: List[str] = []
    bottom_keys: List[str] = []
    try:
        top_keys = [str(key) for key in (getattr(nav, "_top_items", None) or [])]
        bottom_keys = [str(key) for key in (getattr(nav, "_bottom_items", None) or [])]
    except Exception:  # noqa: BLE001
        top_keys, bottom_keys = [], []

    for widget, info in pairs:
        try:
            _icon, text, order, route_key = info
        except (TypeError, ValueError):
            continue
        object_name = ""
        try:
            object_name = widget.objectName()
        except Exception:  # noqa: BLE001
            object_name = ""
        page_key = route_key or object_name

        position = ""
        nav_index = 0
        if page_key in bottom_keys:
            position = "bottom"
            nav_index = bottom_keys.index(page_key) + 1
        elif page_key in top_keys:
            position = "top"
            nav_index = top_keys.index(page_key) + 1
        if position:
            where = "左侧导航栏 %s 第%d项" % ("底部" if position == "bottom" else "顶部", nav_index)
        else:
            where = "左侧导航栏"

        plugin_id = _plugin_of(widget)
        desc = "导航页：点击%s进入（objectName=%s）" % (where, object_name or route_key)
        if plugin_id:
            desc = "导航页：点击%s进入（objectName=%s，插件 %s）" % (
                where, object_name or route_key, plugin_id)
        items.append(UiElement(
            id="nav:%s" % page_key,
            kind="nav",
            title=text or route_key,
            description=desc,
            where=where,
            plugin=plugin_id,
            order=int(order or 100),
            extra={"page": page_key, "page_class": type(widget).__name__,
                   "plugin": plugin_id, "position": position, "index": nav_index},
        ))
    return items


def _action_elements() -> List[UiElement]:
    """把所有已注册 action 当作按钮/工具元素。"""
    try:
        from core.common.action_registry import ActionRegistry
        metas = ActionRegistry.instance().list_actions()
    except Exception:  # noqa: BLE001
        return []
    items: List[UiElement] = []
    for meta in metas:
        kind = "button" if (meta.scope or "ui") == "ui" else "tool"
        items.append(UiElement(
            id="action:%s" % meta.name,
            kind=kind,
            title=meta.description or meta.name,
            description="action %s（类别 %s）" % (meta.name, meta.category or "通用"),
            where=meta.category or "通用",
            plugin="",
            order=200,
        ))
    return items


def _scan_pages(main_window) -> List[UiElement]:
    """对已构建的插件页面做一次增量扫描（每页只扫一次），返回扫描出的条目。"""
    items: List[UiElement] = []
    interfaces = getattr(main_window, "_plugin_interfaces", None)
    if not interfaces:
        return items
    try:
        pairs = list(interfaces.items())
    except Exception:  # noqa: BLE001
        return items
    for widget, info in pairs:
        try:
            _icon, text = info[0], info[1]
        except (TypeError, ValueError, IndexError):
            continue
        try:
            report = ui_scanner.ensure_scanned(widget, page_title=text)
        except Exception as exc:  # noqa: BLE001
            print("[UIIndex] 扫描页面 %r 失败: %r" % (text, exc))
            continue
        if report is not None:
            items.extend(report.entries)
    return items


def collect_knowledge(main_window=None, include_actions: bool = True) -> List[UiElement]:
    """合并四类来源（按 id 去重，声明式优先；扫描项让位给 action）。

    来源：声明式 uiGuide / 自动扫描页面控件 / 运行时导航页 / 运行时可执行动作。
    """
    _scan_pages(main_window)
    merged: Dict[str, UiElement] = {}
    for item in ui_guide.list():
        merged[item.id] = item
    for item in _nav_elements(main_window):
        merged.setdefault(item.id, item)
    action_titles = set()
    if include_actions:
        for item in _action_elements():
            action_titles.add(item.title)
            merged.setdefault(item.id, item)
    if action_titles:
        # 扫描出来的按钮文本若已被同名 action 覆盖，就不重复呈现
        for element_id in [k for k, v in merged.items()
                           if v.id.startswith("ui:") and v.title in action_titles]:
            merged.pop(element_id, None)
    return list(merged.values())


def search(query: str, kind: str = "", limit: int = 10,
           main_window=None) -> List[Dict]:
    """按自然语言检索界面元素，返回 [{id, kind, title, description, where}]。"""
    terms = _terms(query)
    wanted = normalize_kind(kind, "") if kind else ""
    scored = []
    for item in collect_knowledge(main_window):
        if wanted and item.kind != wanted:
            continue
        haystack = " ".join((item.id, item.title, item.description, item.where)).lower()
        score = 0
        if not terms:
            score = 1
        for term in terms:
            if term in item.id.lower():
                score += 5
            if term in item.title.lower():
                score += 4
            if term in item.description.lower():
                score += 2
            if term in item.where.lower():
                score += 1
        if score > 0:
            scored.append((score, item))
    scored.sort(key=lambda pair: (-pair[0], pair[1].kind, pair[1].id))
    try:
        limit = max(1, min(int(limit or 10), 50))
    except (TypeError, ValueError):
        limit = 10
    return [dict(item.to_dict(), score=score) for score, item in scored[:limit]]


def describe(element_id: str, main_window=None) -> Optional[Dict]:
    """查一个界面元素的详情；`action:xxx` 会转成动作详情。"""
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
            return info
        return None
    item = ui_guide.get(key)
    if item is None:
        for candidate in collect_knowledge(main_window):
            if candidate.id == key:
                item = candidate
                break
    return item.to_dict() if item is not None else None


def summary(main_window=None) -> Dict:
    """按种类汇总数量，外加导航页清单（agent 快速了解软件结构）。"""
    counts: Dict[str, int] = {}
    navs: List[Dict] = []
    for item in collect_knowledge(main_window):
        counts[item.kind] = counts.get(item.kind, 0) + 1
        if item.kind == "nav":
            navs.append({"id": item.id, "title": item.title})
    return {"counts": counts, "navs": navs, "total": sum(counts.values())}
