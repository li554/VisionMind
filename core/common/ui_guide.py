# SPDX-License-Identifier: MIT
"""界面知识登记（导航页 / 对话框 / 面板 / 快捷键 / 按钮）。

界面元素有两个来源：

- 声明式：插件清单的 `contributes.uiGuide`，或运行时 `ctx.register_ui_element()`
- 自动推导：`core/agent/ui_index.py` 从 `MainWindow._plugin_interfaces` 收集导航页，
  从 `ActionRegistry` 收集按钮/工具

agent 通过 `ui.list` / `ui.search` / `ui.describe` 读取这里的知识，
从而能回答「软件里有什么按钮、对话框、导航页」。
"""

import re
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

#: 界面元素种类
UI_KINDS = ("nav", "plugin", "dialog", "panel", "button", "shortcut", "tool")

_KIND_ALIASES = {
    "navigation": "nav", "page": "nav", "界面": "nav", "导航页": "nav",
    "窗口": "dialog", "弹窗": "dialog", "对话框": "dialog",
    "面板": "panel", "区域": "panel",
    "按键": "shortcut", "快捷键": "shortcut", "key": "shortcut",
    "动作": "button", "操作": "button",
    "插件": "plugin", "功能": "plugin",
}

_TERM_RE = re.compile(r"[\s,，。;；/\\|、:：()（）\[\]\-]+")


def normalize_kind(kind: str, default: str = "dialog") -> str:
    """把中文/别名种类归一成 UI_KINDS 里的值。"""
    raw = str(kind or "").strip().lower()
    if not raw:
        return default
    if raw in UI_KINDS:
        return raw
    return _KIND_ALIASES.get(raw, default)


def _terms(text: str) -> List[str]:
    out: List[str] = []
    for token in _TERM_RE.split(str(text or "").lower()):
        token = token.strip()
        if not token:
            continue
        out.append(token)
        if len(token) >= 4:
            out.extend(token[i:i + 2] for i in range(len(token) - 1))
    return list(dict.fromkeys(out))


#: 公共别名：按自然语言切词（中文补 2-gram），界面检索与动作检索共用。
term_tokens = _terms


@dataclass
class UiElement:
    """一个界面元素（导航页 / 对话框 / 面板 / 按钮 / 快捷键）。"""
    id: str
    kind: str = "dialog"
    title: str = ""
    description: str = ""
    where: str = ""
    plugin: str = "core"
    order: int = 100
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title or self.id,
            "description": self.description,
            "where": self.where,
            "plugin": self.plugin,
            "order": self.order,
        }


class UiGuideRegistry:
    """界面知识注册表：先注册者赢，按 owner 整体回收。"""

    def __init__(self) -> None:
        self._items: Dict[str, UiElement] = {}
        self._lock = threading.RLock()

    def register(self, element: Any, owner: str = "") -> bool:
        if isinstance(element, UiElement):
            item = element
        elif isinstance(element, dict):
            item = UiElement(
                id=str(element.get("id", "")).strip(),
                kind=normalize_kind(element.get("kind", "dialog")),
                title=str(element.get("title", "") or ""),
                description=str(element.get("description", "") or ""),
                where=str(element.get("where", "") or ""),
                plugin=str(element.get("plugin", "") or owner or "core"),
                order=int(element.get("order", 100) or 100),
                extra=dict(element.get("extra") or {}),
            )
        else:
            return False
        if not item.id:
            return False
        if owner and item.plugin in ("", "core"):
            item.plugin = owner
        with self._lock:
            if item.id in self._items:
                return False
            self._items[item.id] = item
        return True

    def register_many(self, entries: Any, owner: str = "") -> int:
        added = 0
        for entry in entries or []:
            if self.register(entry, owner=owner):
                added += 1
        return added

    def unregister(self, element_id: str) -> bool:
        with self._lock:
            return self._items.pop(str(element_id or ""), None) is not None

    def unregister_matching(self, predicate) -> int:
        """按条件删除条目（扫描结果按页面重建时用）。"""
        with self._lock:
            victims = [key for key, item in self._items.items() if predicate(item)]
            for key in victims:
                self._items.pop(key, None)
        return len(victims)

    def unregister_owner(self, owner: str) -> int:
        with self._lock:
            victims = [key for key, item in self._items.items() if item.plugin == owner]
            for key in victims:
                self._items.pop(key, None)
        return len(victims)

    def get(self, element_id: str) -> Optional[UiElement]:
        return self._items.get(str(element_id or ""))

    def list(self, kind: str = "") -> List[UiElement]:
        wanted = normalize_kind(kind, "") if kind else ""
        items = list(self._items.values())
        if wanted:
            items = [item for item in items if item.kind == wanted]
        return sorted(items, key=lambda item: (item.kind, item.order, item.id))

    def search(self, query: str, kind: str = "", limit: int = 10) -> List[UiElement]:
        terms = _terms(query)
        scored = []
        for item in self.list(kind):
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
        scored.sort(key=lambda pair: (-pair[0], pair[1].id))
        try:
            limit = max(1, min(int(limit or 10), 50))
        except (TypeError, ValueError):
            limit = 10
        return [item for _score, item in scored[:limit]]

    def counts(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for item in self._items.values():
            out[item.kind] = out.get(item.kind, 0) + 1
        return out

    def reset(self) -> None:
        with self._lock:
            self._items.clear()


#: 全局界面知识注册表
ui_guide = UiGuideRegistry()


# 界面描述不再手写：对话框/面板/快捷键全部来自自动扫描（dialog_scan、ui_scanner、
# shortcut_scan），插件的补充声明走 plugin.json 的 contributes.uiGuide。
