# SPDX-License-Identifier: MIT
"""自动扫描 Qt 页面，把界面上的控件登记成界面知识条目（uiGuide）。

为什么需要：插件如果只加了面板/按钮而没把它们包成 @action，agent 就看不到这些入口。
这里直接读控件树上的文本与 tooltip，不依赖任何声明，也不依赖 action。

扫描只是一层"界面上有什么"的事实；控件背后的业务语义仍要靠插件描述与 PLUGIN.md。
条目归属形如 `scan:<页面键>`，页面重建/插件卸载时按页面键整体清掉后重扫。
"""

import hashlib
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from core.common.ui_guide import UiElement, ui_guide

#: 扫描条目的归属前缀（`ui_guide` 的 plugin 字段），按页面键区分
SCAN_OWNER_PREFIX = "scan:"

MAX_WIDGETS = 500
MAX_ITEMS = 120
MIN_TEXT = 2
MAX_TEXT = 24

_DIGITS_RE = re.compile(r"^[\d\s.,:：%+\-]*$")
_SYMBOL_RE = re.compile(r"^[^\w\u4e00-\u9fff]+$")

#: 类名包含这些片段的控件视为按钮/可点项
_BUTTON_HINTS = (
    "PushButton", "ToolButton", "CheckBox", "RadioButton", "SwitchButton",
)
#: 选择类控件：收显示文字（复选框/单选框/开关，种类记为 option）
_OPTION_HINTS = ("CheckBox", "RadioButton", "SwitchButton")
#: 输入类控件：只收占位提示，不收用户填的内容
_INPUT_HINTS = ("LineEdit", "TextEdit", "ComboBox", "SpinBox")
#: 分组/面板类控件：收标题
_PANEL_HINTS = ("HeaderCardWidget", "GroupHeaderCardWidget", "SettingCardGroup",
                "CardWidget", "GroupBox", "ExpandGroupSettingCard", "SimpleCardWidget")

SKIP_MENU_TEXT = {"", "&", "-"}

try:  # Qt 可选：纯逻辑测试与无界面环境不导入
    from PySide6.QtWidgets import (
        QAbstractButton, QComboBox, QGroupBox, QLineEdit, QTabWidget, QWidget,
    )
    from PySide6.QtGui import QAction
    _QT_AVAILABLE = True
except Exception:  # noqa: BLE001
    QAbstractButton = QComboBox = QGroupBox = QLineEdit = QTabWidget = QWidget = object  # type: ignore
    QAction = object  # type: ignore
    _QT_AVAILABLE = False


@dataclass
class ScanReport:
    """一次页面扫描的结果（供 ui.coverage 与测试使用）。"""

    page_key: str = ""
    page_title: str = ""
    widgets: int = 0
    entries: List[UiElement] = field(default_factory=list)
    skipped: Dict[str, int] = field(default_factory=dict)
    elapsed_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        counts: Dict[str, int] = {}
        for item in self.entries:
            counts[item.kind] = counts.get(item.kind, 0) + 1
        return {
            "page_key": self.page_key,
            "page_title": self.page_title,
            "widgets": self.widgets,
            "count": len(self.entries),
            "counts": counts,
            "items": [{"id": item.id, "kind": item.kind, "title": item.title}
                      for item in self.entries[:60]],
            "skipped": dict(self.skipped),
            "elapsed_ms": round(self.elapsed_ms, 2),
        }


def _skip(report: ScanReport, reason: str) -> None:
    report.skipped[reason] = report.skipped.get(reason, 0) + 1


def _class_name(widget) -> str:
    try:
        return type(widget).__name__ or ""
    except Exception:  # noqa: BLE001
        return ""


def _matches(widget, hints) -> bool:
    name = _class_name(widget)
    return any(hint in name for hint in hints)


def _clean(text: str) -> str:
    raw = str(text or "")
    raw = raw.replace("&", "").replace("\n", " ").strip()
    return re.sub(r"\s+", " ", raw)


def _acceptable(text: str) -> Tuple[bool, str]:
    if not text:
        return False, "empty"
    if len(text) < MIN_TEXT:
        return False, "too_short"
    if len(text) > MAX_TEXT:
        return False, "too_long"
    if _DIGITS_RE.match(text):
        return False, "numeric"
    if _SYMBOL_RE.match(text):
        return False, "symbol"
    return True, ""


def _text_of(widget) -> Tuple[str, str]:
    """返回 (文本, 种类)；种类为空表示不收录。"""
    name = _class_name(widget)
    if _QT_AVAILABLE and isinstance(widget, QTabWidget):
        return "", ""
    # 输入控件：只取占位提示，避免把用户的输入内容当成界面说明
    if _matches(widget, _INPUT_HINTS):
        text = ""
        if hasattr(widget, "placeholderText"):
            text = _clean(widget.placeholderText())
        if not text:
            text = _clean(widget.toolTip())
        return text, "input"
    if _matches(widget, _OPTION_HINTS):
        text = ""
        if hasattr(widget, "text"):
            try:
                text = _clean(widget.text())
            except Exception:  # noqa: BLE001
                text = ""
        if not text:
            text = _clean(widget.toolTip() if hasattr(widget, "toolTip") else "")
        return text, "option"
    if (_QT_AVAILABLE and isinstance(widget, QAbstractButton)) or _matches(widget, _BUTTON_HINTS):
        text = ""
        if hasattr(widget, "text"):
            try:
                text = _clean(widget.text())
            except Exception:  # noqa: BLE001
                text = ""
        if not text:
            text = _clean(widget.toolTip() if hasattr(widget, "toolTip") else "")
        return text, "button"
    if (_QT_AVAILABLE and isinstance(widget, QGroupBox)) or _matches(widget, _PANEL_HINTS):
        text = ""
        for attr in ("title", "titleLabel"):
            value = getattr(widget, attr, None)
            if callable(value):
                try:
                    value = value()
                except Exception:  # noqa: BLE001
                    value = None
            if isinstance(value, str) and value.strip():
                text = _clean(value)
                break
            if hasattr(value, "text"):
                text = _clean(value.text())
                break
        return text, "panel"
    return "", ""


def _page_key(widget, page_title: str) -> str:
    name = ""
    try:
        name = (widget.objectName() or "").strip()
    except Exception:  # noqa: BLE001
        name = ""
    if name:
        return name
    digest = hashlib.md5(str(page_title or "page").encode("utf-8")).hexdigest()[:8]
    return "page_%s" % digest


def _where_of(widget, page_title: str) -> str:
    """向上找最近的分组标题，拼成「页面 > 分组」。"""
    parts: List[str] = [page_title or "界面"]
    node = widget
    for _ in range(6):
        try:
            node = node.parentWidget()
        except Exception:  # noqa: BLE001
            break
        if node is None:
            break
        title, kind = _text_of(node) if _class_name(node) else ("", "")
        if kind == "panel" and title:
            parts.append(title)
            break
    return " > ".join(parts)


def _element_id(widget, page_key: str, kind: str, text: str) -> str:
    name = ""
    try:
        name = (widget.objectName() or "").strip()
    except Exception:  # noqa: BLE001
        name = ""
    if name and not name.startswith("qt_"):
        return "ui:%s" % name
    digest = hashlib.md5(("%s|%s|%s" % (page_key, kind, text)).encode("utf-8")).hexdigest()[:8]
    return "ui:%s:%s" % (page_key, digest)


def _description(kind: str, cls: str, count: int) -> str:
    label = {"button": "按钮", "tool": "工具", "panel": "分组",
             "input": "输入项", "option": "选项", "label": "文本"}.get(kind, "控件")
    extra = "（页面上有 %d 处）" % count if count > 1 else ""
    return "%s%s（%s）" % (label, extra, cls or "Qt")



# ---------------------------------------------------------------- QML 控件树
# QML 控件不是 QWidget，findChildren(QWidget) 扫不到。QQuickWidget 里挂着一棵
# QQuickItem 树，这里把它按与 QWidget 相同的条目结构读取出来（文本/占位符/种类），
# 这样 QML 页面也能进界面知识，而不是只能靠插件手写 uiGuide。

_QML_MAX_NODES = 800

#: QML 里类名带这些片段的按按钮收录
_QML_BUTTON_HINTS = ("Button",)
#: 输入类：只收占位提示（Input 是 shadcn 自定义组件，类名就是 Input）
_QML_INPUT_HINTS = ("TextField", "TextInput", "TextArea", "SpinBox", "Input")
#: 选择类：收显示文字
_QML_OPTION_HINTS = ("ComboBox", "CheckBox", "Checkbox", "Switch", "Select",
                    "RadioButton", "TabBar")
#: 纯文本
_QML_TEXT_HINTS = ("QQuickText",)

_QML_CLASS_NOISE = re.compile(r"(_QMLTYPE_\d+|_QML_\d+|_QMLTYPE)$")


def _qml_class_name(item) -> str:
    try:
        raw = item.metaObject().className() or ""
    except Exception:  # noqa: BLE001
        raw = type(item).__name__ or ""
    return _QML_CLASS_NOISE.sub("", raw)


def _qml_prop(item, name: str) -> str:
    try:
        value = item.property(name)
    except Exception:  # noqa: BLE001
        return ""
    return _clean(value) if isinstance(value, str) else ""


def _qml_text_of(item) -> Tuple[str, str]:
    """返回 (文本, 种类)；种类为空表示不收录。"""
    cls = _qml_class_name(item)
    if any(hint in cls for hint in _QML_INPUT_HINTS):
        text = _qml_prop(item, "placeholderText") or _qml_prop(item, "toolTip")
        return text, "input"
    if any(hint in cls for hint in _QML_OPTION_HINTS):
        text = _qml_prop(item, "text") or _qml_prop(item, "currentText")
        return text, "option"
    if any(hint in cls for hint in _QML_BUTTON_HINTS):
        return _qml_prop(item, "text"), "button"
    if "Badge" in cls:
        return _qml_prop(item, "text"), "label"
    if any(hint in cls for hint in _QML_TEXT_HINTS):
        return _qml_prop(item, "text"), "label"
    return "", ""


_QML_SOURCE_TEXT_RE = re.compile(
    r"""(?:^|[^\w.])(text|placeholderText|title|displayText)\s*:\s*(?:qsTr\(\s*)?['"]([^'"\n]{2,40})['"]""",
    re.M,
)
# QML 属性 → 元素类别：text 多半是按钮/标签文案，placeholderText 是输入框提示，
# title/displayText 是标题类文案。这里只按属性语义归类，不硬编码任何具体文案。
_QML_SOURCE_KIND = {
    "text": "button",
    "placeholderText": "input",
    "title": "label",
    "displayText": "label",
}
_QML_SOURCE_MAX_BYTES = 256 * 1024


def _scan_qml_source_text(qml_path: str, report: ScanReport,
                          seen: Dict[Tuple[str, str], UiElement],
                          order_ref: List[int], page_key: str, page_title: str) -> int:
    """静态读取 QML 源文件里的字面量文案。

    QQuickItem 树里，delegate 里的按钮文字往往是绑定表达式（`text: model.label`），
    或者要等列表有数据才实例化，控件树扫描拿不到；但源码里 `text: '下载'` 这样的
    字面量是稳定的。这里补一层静态文本扫描，不依赖任何手写界面描述。
    """
    try:
        if os.path.getsize(qml_path) > _QML_SOURCE_MAX_BYTES:
            _skip(report, "qml_source_too_big")
            return 0
        with open(qml_path, "r", encoding="utf-8", errors="replace") as handle:
            content = handle.read()
    except OSError:
        _skip(report, "qml_source_unreadable")
        return 0

    count = 0
    for attr, raw in _QML_SOURCE_TEXT_RE.findall(content):
        text = _clean(raw)
        ok, reason = _acceptable(text)
        if not ok:
            _skip(report, reason)
            continue
        kind = _QML_SOURCE_KIND.get(attr, "label")
        dedup_key = (kind, text)
        if dedup_key in seen:
            existing = seen[dedup_key]
            existing.extra["count"] = int(existing.extra.get("count", 1)) + 1
            _skip(report, "duplicate")
            continue
        if len(report.entries) >= MAX_ITEMS:
            _skip(report, "over_item_limit")
            break
        order_ref[0] += 1
        digest = hashlib.md5(
            ("%s|qmlsrc|%s|%s" % (page_key, kind, text)).encode("utf-8")).hexdigest()[:8]
        entry = UiElement(
            id="ui:%s:qml_src_%s" % (page_key, digest),
            kind=kind,
            title=text,
            description="QML 源文本（静态扫描，属性 %s）" % attr,
            where=report.page_title or page_key,
            plugin=SCAN_OWNER_PREFIX + page_key,
            order=order_ref[0],
            extra={"scan": True, "page": page_key, "qml": True, "static": True,
                   "attr": attr, "file": qml_path},
        )
        seen[dedup_key] = entry
        report.entries.append(entry)
        count += 1
    return count


def _scan_qml_items(root_item, report: ScanReport, seen: Dict[Tuple[str, str], UiElement],
                    order_ref: List[int], page_key: str, page_title: str,
                    filter_hidden: bool) -> int:
    """遍历 QQuickItem 树，把文本/按钮/输入项收进 report。返回本次遍历的节点数。"""
    stack: List[Tuple[Any, bool]] = [(root_item, False)]
    visited = 0
    while stack:
        item, inside = stack.pop()
        visited += 1
        if visited > _QML_MAX_NODES:
            _skip(report, "over_qml_node_limit")
            break
        if len(report.entries) >= MAX_ITEMS:
            _skip(report, "over_item_limit")
            break

        try:
            children = list(item.childItems())
        except Exception:  # noqa: BLE001
            children = []

        if filter_hidden:
            try:
                if not item.isVisible():
                    # 父项隐藏时子树同样不可见，直接跳过整棵子树
                    _skip(report, "hidden")
                    continue
            except Exception:  # noqa: BLE001
                pass

        text, kind = _qml_text_of(item)
        accepted = False
        if kind and not (inside and kind == "label"):
            # inside 表示祖先控件已经表达过这条文本（按钮里的 Label），不再重复收录
            ok, reason = _acceptable(text)
            if not ok:
                _skip(report, reason)
            else:
                dedup_key = (kind, text)
                if dedup_key in seen:
                    existing = seen[dedup_key]
                    existing.extra["count"] = int(existing.extra.get("count", 1)) + 1
                    _skip(report, "duplicate")
                else:
                    cls = _qml_class_name(item)
                    name = ""
                    try:
                        name = (item.objectName() or "").strip()
                    except Exception:  # noqa: BLE001
                        name = ""
                    if name and not name.startswith("qt_"):
                        element_id = "ui:%s" % name
                    else:
                        digest = hashlib.md5(
                            ("%s|qml|%s|%s" % (page_key, kind, text)).encode("utf-8")).hexdigest()[:8]
                        element_id = "ui:%s:qml_%s" % (page_key, digest)
                    order_ref[0] += 1
                    entry = UiElement(
                        id=element_id,
                        kind=kind,
                        title=text,
                        description=_description(kind, "QML " + cls if cls else "QML", 1),
                        where=page_title or page_key,
                        plugin=SCAN_OWNER_PREFIX + page_key,
                        order=order_ref[0],
                        extra={"scan": True, "page": page_key, "count": 1,
                               "widget": cls, "qml": True},
                    )
                    seen[dedup_key] = entry
                    report.entries.append(entry)
                    accepted = True
        elif inside and kind == "label":
            _skip(report, "duplicate")

        child_inside = inside or accepted
        # 逆序入栈，保证遍历顺序与界面从上到下一致
        for child in reversed(children):
            stack.append((child, child_inside))
    return visited


def _qml_views_of(root_widget) -> List[Any]:
    """页面里挂着的 QQuickWidget（QML 页面通常只有一个）。"""
    try:
        from PySide6.QtQuickWidgets import QQuickWidget
    except Exception:  # noqa: BLE001
        return []
    try:
        return list(root_widget.findChildren(QQuickWidget))
    except Exception:  # noqa: BLE001
        return []


def _qml_source_files_of(root_widget) -> List[str]:
    """页面里所有 QML 宿主持有的入口文件路径（去重）。"""
    paths: List[str] = []
    widgets: List[Any] = [root_widget]
    try:
        widgets.extend(root_widget.findChildren(QWidget))
    except Exception:  # noqa: BLE001
        pass
    for widget in widgets:
        getter = getattr(widget, "qml_source", None)
        if not callable(getter):
            continue
        try:
            path = str(getter() or "")
        except Exception:  # noqa: BLE001
            continue
        if path and path not in paths:
            paths.append(path)
    return paths

def scan_page(root_widget, page_title: str = "", page_key: str = "") -> ScanReport:
    """扫描一个页面控件树，返回条目报告（不注册）。"""
    started = time.time()
    key = page_key or _page_key(root_widget, page_title)
    report = ScanReport(page_key=key, page_title=page_title or key)
    if root_widget is None:
        return report

    widgets: List[Any] = []
    if _QT_AVAILABLE and isinstance(root_widget, QWidget):
        try:
            widgets = list(root_widget.findChildren(QWidget))
        except Exception:  # noqa: BLE001
            widgets = []
    if not widgets:
        widgets = [root_widget]
    if len(widgets) > MAX_WIDGETS:
        report.skipped["over_widget_limit"] = len(widgets) - MAX_WIDGETS
        widgets = widgets[:MAX_WIDGETS]
    report.widgets = len(widgets)

    # 只有页面本身已显示时才按可见性过滤：懒加载页在首次显示前整棵树都是 hidden，
    # 那时过滤会把所有控件都误判成隐藏。
    root_shown = True
    try:
        root_shown = bool(root_widget.isVisible())
    except Exception:  # noqa: BLE001
        root_shown = True

    seen: Dict[Tuple[str, str], UiElement] = {}
    order = 300
    for widget in widgets:
        if len(report.entries) >= MAX_ITEMS:
            _skip(report, "over_item_limit")
            break
        try:
            if root_shown and widget.isHidden():
                _skip(report, "hidden")
                continue
        except Exception:  # noqa: BLE001
            pass
        text, kind = _text_of(widget)
        if not kind:
            continue
        ok, reason = _acceptable(text)
        if not ok:
            _skip(report, reason)
            continue
        # 标签页标题单独走一遍（QTabWidget 自身文本为空）
        if _QT_AVAILABLE and isinstance(widget, QTabWidget):
            continue
        dedup_key = (kind, text)
        if dedup_key in seen:
            item = seen[dedup_key]
            item.extra["count"] = int(item.extra.get("count", 1)) + 1
            _skip(report, "duplicate")
            continue
        order += 1
        item = UiElement(
            id=_element_id(widget, key, kind, text),
            kind=kind,
            title=text,
            description=_description(kind, _class_name(widget), 1),
            where=_where_of(widget, report.page_title),
            plugin=SCAN_OWNER_PREFIX + key,
            order=order,
            extra={"scan": True, "page": key, "count": 1, "widget": _class_name(widget)},
        )
        seen[dedup_key] = item
        report.entries.append(item)

    # QML 控件树：QQuickWidget 里的 QQuickItem 不是 QWidget，上面的循环扫不到
    if _QT_AVAILABLE:
        order_ref = [order]
        # 先补 QML 源文件里的字面量文案：模型管理这类列表页的按钮文字很多，
        # 控件树扫描很容易先吃满 MAX_ITEMS，静态文案就再也进不来。
        for source_path in _qml_source_files_of(root_widget):
            _scan_qml_source_text(
                source_path, report, seen, order_ref, key, report.page_title)
        for view in _qml_views_of(root_widget):
            try:
                root_item = view.rootObject()
            except Exception:  # noqa: BLE001
                root_item = None
            if root_item is None:
                _skip(report, "qml_not_loaded")
                continue
            view_shown = True
            try:
                view_shown = bool(view.isVisible())
            except Exception:  # noqa: BLE001
                view_shown = True
            report.widgets += _scan_qml_items(
                root_item, report, seen, order_ref, key, report.page_title,
                filter_hidden=bool(root_shown and view_shown),
            )
            # delegate 里的按钮文字常是绑定表达式或等数据才实例化，控件树拿不到；
            # 补一层 QML 源文件字面量扫描（仍是自动扫描，不是手写描述）。
            try:
                source_path = view.source().toLocalFile()
            except Exception:  # noqa: BLE001
                source_path = ""
            if source_path:
                _scan_qml_source_text(
                    source_path, report, seen, order_ref, key, report.page_title)
        order = order_ref[0]

    # 标签页标题当作分组项
    if _QT_AVAILABLE:
        for widget in widgets:
            if not isinstance(widget, QTabWidget):
                continue
            for index in range(widget.count()):
                text = _clean(widget.tabText(index))
                ok, reason = _acceptable(text)
                if not ok:
                    _skip(report, reason)
                    continue
                dedup_key = ("panel", text)
                if dedup_key in seen:
                    _skip(report, "duplicate")
                    continue
                order += 1
                item = UiElement(
                    id=_element_id(widget, key, "panel", text),
                    kind="panel",
                    title=text,
                    description="标签页（QTabWidget）",
                    where=report.page_title or key,
                    plugin=SCAN_OWNER_PREFIX + key,
                    order=order,
                    extra={"scan": True, "page": key, "count": 1, "widget": "QTabWidget"},
                )
                seen[dedup_key] = item
                report.entries.append(item)

    # 菜单/工具栏动作（QAction 不是 QWidget，单独走一遍）
    if _QT_AVAILABLE:
        try:
            actions = list(root_widget.findChildren(QAction))
        except Exception:  # noqa: BLE001
            actions = []
        for action_item in actions:
            if len(report.entries) >= MAX_ITEMS:
                break
            try:
                if action_item.isSeparator():
                    _skip(report, "separator")
                    continue
                text = _clean(action_item.text())
            except Exception:  # noqa: BLE001
                continue
            ok, reason = _acceptable(text)
            if not ok:
                _skip(report, reason)
                continue
            shortcut = ""
            try:
                shortcut = action_item.shortcut().toString()
            except Exception:  # noqa: BLE001
                shortcut = ""
            kind = "shortcut" if shortcut else "button"
            dedup_key = (kind, text)
            if dedup_key in seen:
                _skip(report, "duplicate")
                continue
            order += 1
            digest = hashlib.md5(("%s|menu|%s" % (key, text)).encode("utf-8")).hexdigest()[:8]
            item = UiElement(
                id="ui:%s:menu_%s" % (key, digest),
                kind=kind,
                title=text,
                description=("菜单项（快捷键 %s）" % shortcut) if shortcut else "菜单项",
                where=report.page_title or key,
                plugin=SCAN_OWNER_PREFIX + key,
                order=order,
                extra={"scan": True, "page": key, "count": 1,
                       "widget": "QAction", "shortcut": shortcut},
            )
            seen[dedup_key] = item
            report.entries.append(item)

    # 容器面板（侧栏/停靠区/滚动区）：承载一组控件的容器单独登记，Agent 才知道
    # 「右栏」「编辑器」这类区域存在（此前只能靠手写 panel 声明）。
    if _QT_AVAILABLE:
        order_ref = [order]
        report.entries.extend(
            _scan_panels(root_widget, report, seen, key, report.page_title, order_ref))
        order = order_ref[0]

    for item in report.entries:
        count = int(item.extra.get("count", 1))
        if count > 1:
            item.description = _description(item.kind, item.extra.get("widget", ""), count)
    report.elapsed_ms = (time.time() - started) * 1000.0
    return report


#: 单页最多登记的面板容器数（防噪音）
MAX_PANELS = 16
#: 至少多少个子控件才算「承载一组控件的面板」
MIN_PANEL_CHILDREN = 8


def _scan_panels(root_widget, report, seen, page_key: str, page_title: str,
                 order_ref: List[int]) -> List[UiElement]:
    """把页面里明显承载一组控件的容器登记成 kind=panel。

    判据全部来自运行时：objectName 非空（跳过 qt_ 自动名）+ 子控件数达标 +
    未被前面的扫描按同名登记过。这样「标注页右栏」「Agent 侧栏」等不再需要手写。
    """
    try:
        from PySide6.QtWidgets import QDockWidget, QFrame, QScrollArea, QWidget
    except Exception:  # noqa: BLE001
        return []
    candidates: List[Any] = []
    for cls in (QFrame, QDockWidget, QScrollArea):
        try:
            candidates.extend(root_widget.findChildren(cls))
        except Exception:  # noqa: BLE001
            continue
    out: List[UiElement] = []
    for widget in candidates:
        if len(out) >= MAX_PANELS or len(report.entries) >= MAX_ITEMS:
            break
        try:
            name = str(widget.objectName() or "").strip()
        except Exception:  # noqa: BLE001
            name = ""
        if not name or name.startswith("qt_"):
            continue
        try:
            children = widget.findChildren(QWidget)
        except Exception:  # noqa: BLE001
            children = []
        if len(children) < MIN_PANEL_CHILDREN:
            continue
        dedup_key = ("panel", name)
        if dedup_key in seen:
            continue
        order_ref[0] += 1
        item = UiElement(
            id="panel:%s:%s" % (page_key, name),
            kind="panel",
            title=name,
            description="面板容器 %s（承载 %d 个控件）" % (widget.__class__.__name__, len(children)),
            where=page_title or page_key,
            plugin=SCAN_OWNER_PREFIX + page_key,
            order=order_ref[0],
            extra={"scan": True, "page": page_key, "panel": True,
                   "widget": widget.__class__.__name__, "count": 1},
        )
        seen[dedup_key] = item
        out.append(item)
    return out


#: 最近一次扫描报告（按页面键），供 ui.coverage 汇总跳过原因
_LAST_REPORTS: Dict[str, ScanReport] = {}


def last_reports() -> Dict[str, ScanReport]:
    return dict(_LAST_REPORTS)


def clear_page(page_key: str) -> int:
    """清掉某个页面之前扫描出的条目（页面重建/卸载时调用）。"""
    if not page_key:
        return 0
    _LAST_REPORTS.pop(page_key, None)
    return ui_guide.unregister_matching(
        lambda item: bool(item.extra.get("scan")) and item.extra.get("page") == page_key)


def scanned_pages() -> List[str]:
    keys = []
    for item in ui_guide.list():
        page = item.extra.get("page") if item.extra else None
        if item.extra.get("scan") and page and page not in keys:
            keys.append(page)
    return keys


def scan_and_register(root_widget, page_title: str = "", page_key: str = "") -> ScanReport:
    """扫描并登记（先清掉该页面旧条目，保证不重复）。"""
    if _is_unbuilt_lazy_page(root_widget):
        return ScanReport(page_key=page_key or _page_key(root_widget, page_title),
                          page_title=page_title or "")
    report = scan_page(root_widget, page_title=page_title, page_key=page_key)
    clear_page(report.page_key)
    _LAST_REPORTS[report.page_key] = report
    for item in report.entries:
        ui_guide.register(item, owner=item.plugin)
    try:
        if root_widget is not None:
            root_widget._vm_ui_scanned = report.page_key
    except Exception:  # noqa: BLE001
        pass
    return report


def ensure_scanned(root_widget, page_title: str = "", page_key: str = "",
                   force: bool = False) -> Optional[ScanReport]:
    """页面还没扫过才扫；已扫过（同一页面键）直接跳过。"""
    if root_widget is None:
        return None
    if _is_unbuilt_lazy_page(root_widget):
        return None
    key = page_key or _page_key(root_widget, page_title)
    if not force and getattr(root_widget, "_vm_ui_scanned", None) == key:
        return None
    return scan_and_register(root_widget, page_title=page_title, page_key=key)


def _is_unbuilt_lazy_page(root_widget) -> bool:
    """未构建的懒加载宿主：真实页面尚未创建，此时扫描不到任何控件。

    这种宿主不能标记为已扫（_vm_ui_scanned），否则首次切页后
    _refresh_page_knowledge 的 ensure_scanned 会因幂等跳过，真实页面永远扫不到。
    """
    try:
        return getattr(root_widget, "real_widget", None) is None and hasattr(root_widget, "ensure_built")
    except Exception:  # noqa: BLE001
        return False
