# SPDX-License-Identifier: MIT
"""对话框静态扫描：不打开界面，直接从源码读出对话框里有什么、按什么顺序操作。

为什么不用运行期扫描：对话框只在用户点击那一刻才被创建，Agent 需要**提前**
讲清"点开以后第一步选什么、第二步填什么"，所以只能读源码结构。

做法：对 `core/` 与 `plugins/` 下的 `.py` 做 AST 解析，建类继承图，从 `QDialog`
求闭包找出所有对话框类（`BaseDialog`/`MessageBox`/`MessageBoxBase` 靠继承链命中，
不看类名后缀），再按源码行号顺序抽取写死的界面文案。

抽取范围（白名单，避免把样式表、路径、日志串当界面元素）：

* `setWindowTitle("…")` → 对话框标题
* 控件构造首参：`QPushButton/PushButton/QLabel/SubtitleLabel/BodyLabel/CaptionLabel/
  StrongBodyLabel/LineEdit/QLineEdit/SearchLineEdit/ComboBox/QComboBox/CheckBox/
  QTabWidget/QGroupBox/HeaderCardWidget/CardWidget`
* `setPlaceholderText("…")` / 按钮的 `setText("…")`
* `addItem("…")` / `addItems([…])` → 下拉选项
* `QAction("…")` / `addAction("…")` → 菜单项

噪音过滤：纯数字、纯符号、长度 <2 或 >40、样式表、文件路径。

条目形态：`id="dialog:<类名小写>"`、`kind="dialog"`、`title`=窗口标题（缺失用类名去
`Dialog` 后缀）、`description`=`「标题」→ 字段 → … → 按钮`、`extra.steps` 为有序步骤。

环境变量 `VISIONMIND_UI_DIALOG_SCAN=0` 可整体关闭。
"""

import ast
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from core.common.ui_guide import UiElement, ui_guide

#: 静态扫描条目的归属前缀（卸载/重扫时按它整批回收）
STATIC_OWNER = "scan:dialogs"
#: 关闭开关
ENV_DISABLE = "VISIONMIND_UI_DIALOG_SCAN"

MAX_TEXT = 40
MIN_TEXT = 2

#: 控件构造 -> 归类
_WIDGET_KIND = {
    "QPushButton": "button", "PushButton": "button", "PrimaryPushButton": "button",
    "TransparentToolButton": "button", "ToolButton": "button",
    "CheckBox": "option", "QCheckBox": "option", "SwitchButton": "option",
    "RadioButton": "option",
    "LineEdit": "input", "QLineEdit": "input", "SearchLineEdit": "input",
    "TextEdit": "input", "PlainTextEdit": "input", "SpinBox": "input",
    "DoubleSpinBox": "input", "ComboBox": "input", "QComboBox": "input",
    "QTabWidget": "panel", "QGroupBox": "panel", "GroupBox": "panel",
    "HeaderCardWidget": "panel", "CardWidget": "panel", "SimpleCardWidget": "panel",
    "QLabel": "label", "SubtitleLabel": "label", "BodyLabel": "label",
    "CaptionLabel": "label", "StrongBodyLabel": "label", "TitleLabel": "label",
    "QAction": "menu",
}
_TEXT_SETTERS = ("setPlaceholderText", "setToolTip")
_BUTTON_SETTERS = ("setText",)
_ITEM_SETTERS = ("addItem", "addItems", "addAction")

#: 这些 Qt 标准对话框没有业务价值，扫到也只是噪音
_SKIP_BASES = {
    "QMessageBox", "QFileDialog", "QInputDialog", "QProgressDialog",
    "QColorDialog", "QFontDialog", "QWizard",
}

_STYLE_RE = re.compile(r"[{};]|rgb\(|font-|padding|margin")
_DIGITS_RE = re.compile(r"^[\d\s.%-]+$")
_SYMBOL_RE = re.compile(r"^[^\w\u4e00-\u9fff]+$")
_PATH_RE = re.compile(r"(\.(pt|pth|onnx|engine|json|png|jpg|jpeg|bmp|txt|yaml|yml|py|md)$)|([\\/][\w.-]+[\\/])", re.I)

#: QML 对话框识别：根组件 Dialog/Popup，或文件名以 *Dialog.qml 结尾（RecipeDialog.qml 等只存在于 QML 的对话框）
_QML_DIALOG_RE = re.compile(r"^\s*(?:Dialog|Popup)\s*\{", re.M)
#: QML 属性字面量：text / placeholderText / toolTip / title / displayText，支持 qsTr("…") 与单双引号
_QML_PROP_RE = re.compile(
    r"^\s*(?:property\s+\w+\s+)?(text|placeholderText|toolTip|title|displayText)\s*:\s*"
    r"(?:qsTr\(\s*)?[\"']([^\"'\n]{2,40})[\"']"
)


@dataclass
class DialogStep:
    """对话框里的一个界面项（按源码出现顺序）。"""

    kind: str = ""
    text: str = ""
    line: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "text": self.text}


@dataclass
class DialogInfo:
    """一个对话框类的静态描述。"""

    class_name: str = ""
    title: str = ""
    file: str = ""
    line: int = 0
    bases: List[str] = field(default_factory=list)
    steps: List[DialogStep] = field(default_factory=list)

    @property
    def element_id(self) -> str:
        return "dialog:%s" % self.class_name.lower()

    def display_title(self) -> str:
        if self.title:
            return self.title
        name = self.class_name
        for suffix in ("Dialog", "MessageBox", "Base"):
            if name.endswith(suffix) and len(name) > len(suffix):
                name = name[: -len(suffix)]
        return name or self.class_name

    def description(self) -> str:
        parts = ["「%s」" % self.display_title()]
        for step in self.steps[:8]:
            parts.append(step.text)
        if len(self.steps) > 8:
            parts.append("…共 %d 项" % len(self.steps))
        return " → ".join(parts)

    def to_element(self) -> UiElement:
        return UiElement(
            id=self.element_id,
            kind="dialog",
            title=self.display_title(),
            description=self.description(),
            where="对话框（%s）" % os.path.basename(self.file or ""),
            plugin="",
            order=50,
            extra={
                "scan": True,
                "source": "static",
                "qml": str(self.file).endswith(".qml"),
                "dialog_class": self.class_name,
                "file": self.file,
                "line": self.line,
                "steps": [step.to_dict() for step in self.steps],
            },
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.element_id,
            "class": self.class_name,
            "title": self.display_title(),
            "file": self.file,
            "line": self.line,
            "bases": list(self.bases),
            "steps": [step.to_dict() for step in self.steps],
        }


#: 按文件缓存（路径 -> (mtime, [DialogInfo]））
_FILE_CACHE: Dict[str, Tuple[float, List[DialogInfo]]] = {}
#: 最近一次扫描的失败文件（语法错误等）
_FAILURES: List[Dict[str, str]] = []
#: 最近一次扫描耗时
_LAST_ELAPSED_MS = 0.0
#: 串行化扫描（后台线程与同步调用可能同时发生）
_SCAN_LOCK = threading.Lock()
#: 是否已至少完成过一次扫描
_SCANNED = False


def _disabled() -> bool:
    return os.environ.get(ENV_DISABLE, "").strip().lower() in ("0", "false", "no", "off")


def _clean(text: str) -> str:
    raw = str(text or "").replace("&", "").replace("\n", " ")
    return re.sub(r"\s+", " ", raw).strip()


def _acceptable(text: str) -> bool:
    if not text or len(text) < MIN_TEXT or len(text) > MAX_TEXT:
        return False
    if _DIGITS_RE.match(text) or _SYMBOL_RE.match(text):
        return False
    if _STYLE_RE.search(text):
        return False
    if _PATH_RE.search(text):
        return False
    return True


def _iter_py_files(roots: List[str]) -> List[str]:
    out: List[str] = []
    skip_dirs = {"__pycache__", ".backup", "tests", "test", "node_modules", ".git"}
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs
                           and not d.startswith(".") and not d.startswith("_")]
            for name in filenames:
                if name.endswith(".py"):
                    out.append(os.path.join(dirpath, name))
    return out


def _iter_qml_files(roots: List[str]) -> List[str]:
    """插件/宿主里的 QML 文件（只扫界面定义，跳过测试与产物目录）。"""
    out: List[str] = []
    skip_dirs = {"__pycache__", ".backup", "tests", "test", "node_modules",
                 ".git", "external"}
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in skip_dirs
                           and not d.startswith(".") and not d.startswith("_")]
            for name in filenames:
                if name.endswith(".qml"):
                    out.append(os.path.join(dirpath, name))
    return out


def _extract_qml_dialog(path: str) -> Optional[DialogInfo]:
    """从 QML 页面读出对话框的标题与字段顺序（QDialog 类根本不存在的那种）。"""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            source = handle.read()
    except OSError as exc:
        _FAILURES.append({"file": path, "error": "%s: %s" % (type(exc).__name__, exc)})
        return None
    stem = os.path.splitext(os.path.basename(path))[0]
    if not (stem.endswith("Dialog") or _QML_DIALOG_RE.search(source)):
        return None
    info = DialogInfo(class_name=stem, file=path, line=1)
    steps: List[DialogStep] = []
    for lineno, line in enumerate(source.splitlines(), start=1):
        match = _QML_PROP_RE.match(line)
        if not match:
            continue
        prop, text = match.group(1), _clean(match.group(2))
        if not _acceptable(text):
            continue
        if prop == "title":
            if not info.title:
                info.title = text
            continue
        kind = "hint" if prop in ("placeholderText", "toolTip") else "label"
        steps.append(DialogStep(kind=kind, text=text, line=lineno))
    seen = set()
    for step in steps:
        key = (step.kind, step.text)
        if key in seen:
            continue
        seen.add(key)
        info.steps.append(step)
    if not info.title and not info.steps:
        return None
    return info


def _call_name(node: ast.AST) -> str:
    func = getattr(node, "func", None)
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _const_str(node: ast.AST) -> Optional[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _extract_dialog(node: ast.ClassDef, file_path: str) -> DialogInfo:
    bases = []
    for base in node.bases:
        name = getattr(base, "id", None) or getattr(base, "attr", None)
        if name:
            bases.append(name)
    info = DialogInfo(
        class_name=node.name,
        file=file_path,
        line=int(getattr(node, "lineno", 0) or 0),
        bases=bases,
    )
    calls: List[Tuple[int, str, str]] = []
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Call):
            continue
        name = _call_name(sub)
        if not name:
            continue
        args = list(getattr(sub, "args", []) or [])
        if not args:
            continue
        if name == "setWindowTitle":
            text = _const_str(args[0])
            if text and not info.title:
                info.title = _clean(text)
            continue
        if name in _TEXT_SETTERS or name in _BUTTON_SETTERS:
            text = _const_str(args[0])
            if not text:
                continue
            cleaned = _clean(text)
            if not _acceptable(cleaned):
                continue
            kind = "hint" if name == "setPlaceholderText" else "button"
            calls.append((int(getattr(sub, "lineno", 0) or 0), kind, cleaned))
            continue
        if name in _ITEM_SETTERS:
            if name == "addItems" and isinstance(args[0], (ast.List, ast.Tuple)):
                for item in args[0].elts:
                    text = _const_str(item)
                    cleaned = _clean(text or "")
                    if _acceptable(cleaned):
                        calls.append((int(getattr(sub, "lineno", 0) or 0), "option", cleaned))
                continue
            text = _const_str(args[0])
            cleaned = _clean(text or "")
            if _acceptable(cleaned):
                calls.append((int(getattr(sub, "lineno", 0) or 0), "option", cleaned))
            continue
        kind = _WIDGET_KIND.get(name)
        if not kind:
            continue
        text = _const_str(args[0])
        cleaned = _clean(text or "")
        if not _acceptable(cleaned):
            continue
        calls.append((int(getattr(sub, "lineno", 0) or 0), kind, cleaned))

    calls.sort(key=lambda item: item[0])
    seen = set()
    for line, kind, text in calls:
        key = (kind, text)
        if key in seen:
            continue
        seen.add(key)
        info.steps.append(DialogStep(kind=kind, text=text, line=line))
    return info


def _parse_file(file_path: str) -> List[DialogInfo]:
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as handle:
            source = handle.read()
        if "Dialog" not in source and "MessageBox" not in source:
            return []  # 预筛：不含对话框字样的文件不必做 AST 解析
        tree = ast.parse(source)
    except (OSError, SyntaxError, ValueError) as exc:
        _FAILURES.append({"file": file_path, "error": "%s: %s" % (type(exc).__name__, exc)})
        return []
    return [_extract_dialog(node, file_path) for node in tree.body
            if isinstance(node, ast.ClassDef)]


def _dialog_class_names(classes: List[DialogInfo]) -> List[str]:
    """从 QDialog 求继承闭包，返回属于对话框的类名。"""
    bases_of: Dict[str, List[str]] = {}
    for info in classes:
        bases_of[info.class_name] = list(info.bases)

    def is_dialog(name: str, depth: int = 0) -> bool:
        if depth > 8:
            return False
        stack = list(bases_of.get(name, []))
        for base in stack:
            if base in ("QDialog", "QDockWidget") or base in _SKIP_BASES:
                return base in ("QDialog", "QDockWidget")
            if is_dialog(base, depth + 1):
                return True
        return False

    skip = set()

    def hits_skip(name: str, depth: int = 0) -> bool:
        if depth > 8:
            return False
        for base in bases_of.get(name, []):
            if base in _SKIP_BASES:
                return True
            if hits_skip(base, depth + 1):
                return True
        return False

    out: List[str] = []
    for info in classes:
        if info.class_name in skip:
            continue
        if hits_skip(info.class_name):
            continue
        if is_dialog(info.class_name):
            out.append(info.class_name)
    return out


def _default_roots() -> List[str]:
    try:
        from core.common.app_paths import resource_root
        base = resource_root()
    except Exception:  # noqa: BLE001
        base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return [os.path.join(base, "core"), os.path.join(base, "plugins")]


def _collect(roots: List[str], force: bool = False) -> List[DialogInfo]:
    _FAILURES.clear()
    infos: List[DialogInfo] = []
    for path in _iter_py_files(roots):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        cached = _FILE_CACHE.get(path)
        if not force and cached and cached[0] == mtime:
            infos.extend(cached[1])
            continue
        parsed = _parse_file(path)
        _FILE_CACHE[path] = (mtime, parsed)
        infos.extend(parsed)
    for path in _iter_qml_files(roots):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        cached = _FILE_CACHE.get(path)
        if not force and cached and cached[0] == mtime:
            infos.extend(cached[1])
            continue
        parsed_qml = _extract_qml_dialog(path)
        values = [parsed_qml] if parsed_qml is not None else []
        _FILE_CACHE[path] = (mtime, values)
        infos.extend(values)
    return infos


def _register(infos: List[DialogInfo]) -> List[Dict[str, Any]]:
    names = set(_dialog_class_names(infos))
    ui_guide.unregister_matching(
        lambda item: bool(item.extra.get("source") == "static" and item.extra.get("dialog_class")))
    registered: List[Dict[str, Any]] = []
    for info in infos:
        if info.class_name not in names and not str(info.file).endswith(".qml"):
            continue
        if not info.title and not info.steps:
            continue  # 抽象基类/纯进度框：没有可讲的内容
        element = info.to_element()
        ui_guide.register(element, owner=STATIC_OWNER)
        registered.append(info.to_dict())
    return registered


def scan_dialogs(roots: Optional[List[str]] = None, force: bool = False) -> Dict[str, Any]:
    """扫描源码里的对话框并登记；返回 {dialogs, failures, elapsed_ms, disabled}。"""
    global _LAST_ELAPSED_MS, _SCANNED
    if _disabled():
        return {"status": "disabled", "dialogs": [], "failures": [],
                "elapsed_ms": 0.0, "count": 0}
    started = time.time()
    with _SCAN_LOCK:
        infos = _collect(list(roots or _default_roots()), force=force)
        registered = _register(infos)
        _SCANNED = True
    _LAST_ELAPSED_MS = (time.time() - started) * 1000.0
    return {
        "status": "ok",
        "dialogs": registered,
        "failures": list(_FAILURES),
        "elapsed_ms": round(_LAST_ELAPSED_MS, 2),
        "count": len(registered),
    }


def scan_async(roots: Optional[List[str]] = None) -> threading.Thread:
    """后台扫描一次，不阻塞启动；Agent 查询前会用 ensure_dialog_scan 兜底。"""
    def _run() -> None:
        try:
            scan_dialogs(roots=roots)
        except Exception as exc:  # noqa: BLE001
            print("[DialogScan] 后台扫描失败: %r" % (exc,))

    thread = threading.Thread(target=_run, name="vm-dialog-scan", daemon=True)
    thread.start()
    return thread


def scan_folder(folder: str, force: bool = False) -> Dict[str, Any]:
    """插件安装/卸载后局部刷新：只重新解析该目录下变动过的文件。"""
    if not folder or not os.path.isdir(folder):
        return {"status": "skip", "dialogs": [], "failures": [], "elapsed_ms": 0.0, "count": 0}
    return scan_dialogs(roots=[folder], force=force)


def ensure_dialog_scan(force: bool = False) -> Dict[str, Any]:
    """保证已扫过（幂等）：未扫过或 force 时同步扫描，否则直接返回现状。"""
    if not force and _SCANNED:
        return {"status": "cached", "dialogs": dialogs(), "failures": list(_FAILURES),
                "elapsed_ms": round(_LAST_ELAPSED_MS, 2), "count": len(dialogs())}
    return scan_dialogs(force=force)


def dialogs() -> List[Dict[str, Any]]:
    """当前已登记的静态对话框条目（统一成 ui.describe 可读的字段）。"""
    items: List[Dict[str, Any]] = []
    for element in ui_guide.list("dialog"):
        extra = element.extra or {}
        if extra.get("source") != "static":
            continue
        steps = list(extra.get("steps") or [])
        items.append({
            "id": element.id,
            "class": extra.get("dialog_class") or "",
            "title": element.title,
            "description": element.description,
            "file": extra.get("file") or "",
            "line": extra.get("line") or 0,
            "steps": steps,
            "step_count": len(steps),
        })
    items.sort(key=lambda item: item["title"])
    return items


def dialog_steps(name: str = "") -> Optional[Dict[str, Any]]:
    """按类名/标题模糊查一个对话框的操作步骤。"""
    from core.common.ui_guide import _terms
    wanted = (name or "").strip().lower()
    items = dialogs()
    if not items:
        return None
    if not wanted:
        return {"title": "", "steps": [], "count": len(items),
                "dialogs": [item["title"] for item in items]}
    terms = _terms(name)
    best = None
    best_score = 0
    for item in items:
        haystack = " ".join((item["id"], item["class"], item["title"])).lower()
        score = sum(1 for term in terms if term and term in haystack)
        if wanted in (item["id"].lower(), item["class"].lower()):
            score += 10
        if score > best_score:
            best, best_score = item, score
    if best is None:
        return {"title": "", "steps": [], "count": 0, "dialogs": [item["title"] for item in items]}
    return {
        "title": best["title"],
        "class": best["class"],
        "file": best["file"],
        "steps": best["steps"],
        "step_count": len(best["steps"]),
    }


def last_elapsed_ms() -> float:
    return round(_LAST_ELAPSED_MS, 2)


def failures() -> List[Dict[str, str]]:
    return list(_FAILURES)
