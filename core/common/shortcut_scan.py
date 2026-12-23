# SPDX-License-Identifier: MIT
"""快捷键界面知识：把真实生效的快捷键登记成 `kind=shortcut` 的界面元素。

两个来源，都不手写键位：

1. ``ShortcutManager``：可在设置界面改键的那部分（``shortcut_manager.py`` 的
   ``DEFAULTS`` + 用户自定义绑定）。
2. 运行时 ``QAction`` / ``QShortcut``：直接写在界面构造里的绑定，例如标注页的
   ``Ctrl+B`` / ``Ctrl+\\`` / ``Ctrl+0`` 和文件菜单的 ``Ctrl+S``。

agent 通过 ``ui.search("切换右栏")`` / ``ui.list("shortcut")`` 读到这里的条目，
从而回答「哪个快捷键做什么」，而不依赖任何硬编码描述。
"""

from typing import Any, Dict, Iterator, List, Optional, Tuple

import ast
import os

from core.common.ui_guide import UiElement, ui_guide

#: 这些条目的来源页键；与页面扫描共用 ``scan`` 标记，合并时按运行时来源处理。
PAGE_KEY = "shortcuts"

#: 标记本模块登记的条目，刷新时只清自己。
_MARK = "shortcut_scan"

#: 源码级快捷键扫描结果缓存（源码在进程生命周期内不变，避免每次查询重扫）
_SOURCE_CACHE: Optional[List[UiElement]] = None


def _norm_key(text: str) -> str:
    """键位归一：去空白、统一斜杠写法（Ctrl+\\ 与 Ctrl+反斜杠视为同一处）。"""
    raw = str(text or "").strip()
    raw = raw.replace(" ", "").replace("＋", "+")
    raw = raw.replace("反斜杠", "\\").replace("\\", "\\")
    return raw.lower()


def _slug(text: str) -> str:
    """把标题压成稳定的 id 片段。"""
    out = []
    for ch in str(text or "").strip():
        if ch.isalnum() or ch in "_-":
            out.append(ch.lower())
        elif ch.isspace() or ch in "/\\|、，。:：()（）":
            out.append("_")
    slug = "".join(out).strip("_")
    return slug or "item"


def _element(action_id: str, title: str, key: str, category: str = "",
             description: str = "", extra: Optional[Dict[str, Any]] = None) -> UiElement:
    payload: Dict[str, Any] = {"scan": True, "page": PAGE_KEY, _MARK: True}
    payload.update(extra or {})
    if action_id:
        payload["shortcut_action"] = action_id
    if category:
        payload["category"] = category
    return UiElement(
        id="shortcut:%s" % action_id if action_id else "shortcut:ui:%s" % _slug(title),
        kind="shortcut",
        title=title or key,
        description=description or ("快捷键 %s：%s%s" % (
            key, title, "（分类：%s）" % category if category else "")),
        where=key,
        plugin="core",
        order=150,
        extra=payload,
    )


def _from_manager() -> List[UiElement]:
    """配置层快捷键（可被设置界面改键）。"""
    try:
        from core.common.shortcut_manager import ShortcutManager
        manager = ShortcutManager.instance()
        infos = manager.get_all()
    except Exception:  # noqa: BLE001
        return []
    elements: List[UiElement] = []
    for action_id, info in infos.items():
        key = str(getattr(info, "key", "") or "").strip()
        if not key:
            continue
        elements.append(_element(
            action_id=action_id,
            title=str(getattr(info, "description", "") or action_id),
            key=key,
            category=str(getattr(info, "category", "") or ""),
            extra={"source_kind": "manager"},
        ))
    return elements


def _from_runtime(main_window=None) -> List[UiElement]:
    """界面构造里真实绑定的 QAction / QShortcut。"""
    try:
        from PySide6.QtGui import QAction, QShortcut
        from PySide6.QtWidgets import QApplication
    except Exception:  # noqa: BLE001
        return []

    roots: List[Any] = []
    if main_window is not None:
        roots.append(main_window)
    try:
        roots.extend(QApplication.topLevelWidgets())
    except Exception:  # noqa: BLE001
        pass

    elements: List[UiElement] = []
    seen_objects: set = set()
    debug = str(os.environ.get("VISIONMIND_SHORTCUT_DEBUG", "")).strip().lower() in (
        "1", "true", "yes", "on")
    stat = {"roots": len(roots), "actions": 0, "actions_with_key": 0, "shortcuts": 0}
    for root in roots:
        try:
            actions = root.findChildren(QAction)
        except Exception:  # noqa: BLE001
            actions = []
        try:
            shortcuts = root.findChildren(QShortcut)
        except Exception:  # noqa: BLE001
            shortcuts = []
        if debug:
            print(f"[ShortcutScan] root={type(root).__name__} name={root.objectName()!r} "
                  f"actions={len(actions)} shortcuts={len(shortcuts)}")
        stat["actions"] += len(actions)
        for act in actions:
            if id(act) in seen_objects:
                continue
            seen_objects.add(id(act))
            try:
                key = act.shortcut().toString()
            except Exception:  # noqa: BLE001
                key = ""
            key = str(key or "").strip()
            if not key:
                continue
            stat["actions_with_key"] += 1
            try:
                label = act.text().replace("&", "").strip()
            except Exception:  # noqa: BLE001
                label = ""
            if not label:
                label = "快捷键 %s" % key
            elements.append(_element(
                action_id="",
                title=label,
                key=key,
                description="界面快捷键 %s：%s（来自 %s）" % (
                    key, label, type(root).__name__),
                extra={"source_kind": "action"},
            ))
        stat["shortcuts"] += len(shortcuts)
        for sc in shortcuts:
            if id(sc) in seen_objects:
                continue
            seen_objects.add(id(sc))
            try:
                seq = sc.key()
                key = seq.toString() if seq is not None else ""
            except Exception:  # noqa: BLE001
                key = ""
            key = str(key or "").strip()
            if not key:
                continue
            label = "快捷键 %s" % key
            elements.append(_element(
                action_id="",
                title=label,
                key=key,
                description="界面级快捷键 %s（无菜单项，来自 %s）" % (
                    key, type(root).__name__),
                extra={"source_kind": "qshortcut"},
            ))
    if debug:
        print(f"[ShortcutScan] {stat}")
    return elements


def _repo_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _source_files() -> Iterator[str]:
    root = _repo_root()
    for base in ("core", "plugins"):
        base_dir = os.path.join(root, base)
        if not os.path.isdir(base_dir):
            continue
        for dirpath, dirnames, filenames in os.walk(base_dir):
            dirnames[:] = [
                name for name in dirnames
                if name not in ("__pycache__", ".backup", "tests", "test", "node_modules")
            ]
            for name in filenames:
                if name.endswith(".py"):
                    yield os.path.join(dirpath, name)


def _const_str(node: Any) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.strip()
    return ""


def _qaction_text(node: Any) -> str:
    if not isinstance(node, ast.Call):
        return ""
    func = node.func
    if not (isinstance(func, ast.Name) and func.id == "QAction"):
        return ""
    if not node.args:
        return ""
    text = _const_str(node.args[0])
    return text.replace("&", "").strip()


def _qkey_sequence_text(node: Any) -> str:
    """``QKeySequence("Ctrl+B")`` / ``QKeySequence.StandardKey.Save`` → 键位文本。"""
    if not isinstance(node, ast.Call):
        return ""
    func = node.func
    if not (isinstance(func, ast.Name) and func.id == "QKeySequence"):
        return ""
    if not node.args:
        return ""
    arg = node.args[0]
    text = _const_str(arg)
    if text:
        return text
    if isinstance(arg, ast.Attribute) and isinstance(arg.value, ast.Attribute):
        enum_name = arg.attr
        try:
            from PySide6.QtGui import QKeySequence
            standard = getattr(QKeySequence.StandardKey, enum_name, None)
            if standard is not None:
                return QKeySequence(standard).toString()
        except Exception:  # noqa: BLE001
            return ""
    return ""


class _ShortcutVisitor(ast.NodeVisitor):
    """从源码里配对 ``QAction("文本")`` 与 ``xxx.setShortcut("键")``。"""

    def __init__(self) -> None:
        self.actions: Dict[str, str] = {}
        self.pairs: List[Tuple[str, str, int, str]] = []

    def visit_Assign(self, node: ast.Assign) -> None:  # noqa: N802
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            text = _qaction_text(node.value)
            if text:
                self.actions[node.targets[0].id] = text
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "setShortcut":
            if isinstance(func.value, ast.Name) and node.args:
                key = _const_str(node.args[0])
                if key:
                    name = func.value.id
                    text = self.actions.get(name, "")
                    self.pairs.append((text or "快捷键 %s" % key, key, node.lineno, name))
        elif isinstance(func, ast.Name) and func.id == "QShortcut" and node.args:
            key = _qkey_sequence_text(node.args[0])
            if key:
                self.pairs.append(("快捷键 %s" % key, key, node.lineno, "qshortcut"))
        self.generic_visit(node)


def _from_source() -> List[UiElement]:
    """源码静态声明：懒加载页面被打开前，QAction 及其快捷键还不存在。

    这里按源码配对 ``QAction("切换右栏")`` + ``setShortcut("Ctrl+\\\\")``，
    以及 ``QShortcut(QKeySequence("Ctrl+B"))``，让快捷键知识不依赖页面构建。
    """
    global _SOURCE_CACHE
    if _SOURCE_CACHE is not None:
        return list(_SOURCE_CACHE)
    elements: List[UiElement] = []
    for path in _source_files():
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                tree = ast.parse(handle.read(), filename=path)
        except (OSError, SyntaxError):
            continue
        visitor = _ShortcutVisitor()
        try:
            visitor.visit(tree)
        except Exception:  # noqa: BLE001
            continue
        if not visitor.pairs:
            continue
        rel = os.path.relpath(path, _repo_root()).replace("\\", "/")
        module = rel[:-3].replace("/", ".")
        for text, key, line, name in visitor.pairs:
            elements.append(_element(
                action_id="src:%s.%s" % (module, name),
                title=text,
                key=key,
                description="源码声明：%s:%d %s → %s" % (rel, line, name, key),
                extra={"source_kind": "source", "file": rel, "line": line},
            ))
    _SOURCE_CACHE = elements
    return elements


def collect(main_window=None) -> List[UiElement]:
    """收集全部快捷键条目：同一 id 只留一条，同一键位+同标题合并成一个。"""
    merged: Dict[str, UiElement] = {}
    for item in _from_manager():
        merged[item.id] = item
    for item in _from_runtime(main_window):
        # 键位相同且标题相同（或为空）的视为同一处，只保留一条。
        key_norm = _norm_key(item.where)
        title_norm = str(item.title or "").strip().lower()
        duplicate_id = ""
        for existing_id, existing in merged.items():
            if _norm_key(existing.where) != key_norm:
                continue
            existing_norm = str(existing.title or "").strip().lower()
            if existing_norm == title_norm or not title_norm:
                duplicate_id = existing_id
                break
        if duplicate_id:
            kept = merged[duplicate_id]
            sources = kept.extra.setdefault("sources", [])
            origin = item.extra.get("source_kind", "")
            if origin and origin not in sources:
                sources.append(origin)
            continue
        merged[item.id] = item
    for item in _from_source():
        key_norm = _norm_key(item.where)
        title_norm = str(item.title or "").strip().lower()
        duplicate_id = ""
        for existing_id, existing in merged.items():
            if _norm_key(existing.where) != key_norm:
                continue
            existing_norm = str(existing.title or "").strip().lower()
            if existing_norm == title_norm or not title_norm:
                duplicate_id = existing_id
                break
        if duplicate_id:
            kept = merged[duplicate_id]
            sources = kept.extra.setdefault("sources", [])
            if "source" not in sources:
                sources.append("source")
            continue
        merged[item.id] = item
    return list(merged.values())


def ensure_registered(main_window=None) -> int:
    """刷新并登记快捷键知识（幂等：先清本模块旧条目）。返回登记数量。"""
    ui_guide.unregister_matching(lambda item: bool(item.extra.get(_MARK)))
    added = 0
    for item in collect(main_window):
        if ui_guide.register(item, owner="core"):
            added += 1
    return added


def counts() -> Dict[str, int]:
    items = [item for item in ui_guide.list() if item.extra.get(_MARK)]
    result = {"total": len(items), "manager": 0, "action": 0, "qshortcut": 0, "source": 0}
    for item in items:
        kind = str(item.extra.get("source_kind") or "")
        if kind in result:
            result[kind] += 1
    return result
