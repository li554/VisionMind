# SPDX-License-Identifier: MIT
"""插件协议 v1.1：manifest 解析与 target 解析。

本模块是**纯数据层**：只依赖标准库，绝不 import core.view / core.service / Qt，
避免与插件管理器、界面层形成循环导入。

协议要点
--------
- `plugin.json` 可选声明 `contributes`（贡献点），一个插件可同时贡献多类能力，
  也可以完全不贡献页面（"零页面插件"）。
- 无 `contributes` 的旧 manifest 完全按 v1 处理（只走 `on_load`）。
- 任何一条贡献项非法只影响该项（记 issue），不影响插件其余贡献与其它插件启动。

target 引用语法
---------------
- `"@rel/path.py:Attr"` → `plugins.<pluginId>.rel.path:Attr`（插件包内相对路径）
- `"pkg.mod:Attr"`    → 普通绝对导入
- `"builtin"`         → 复用内置实现（占位标记，由消费方解释）
"""
import importlib
import os
import re
import sys
import types
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

PLUGIN_API_VERSION = 3

#: 贡献点种类（顺序即文档顺序；capabilities 最先，保证消费方加载时已可查）
CONTRIBUTION_KINDS = (
    "capabilities",
    "modelRoles",
    "uiGuide",
    "pages",
    "models",
    "taskTypes",
    "formats",
    "importers",
    "inferenceBackends",
    "evaluators",
    "commands",
    "settings",
    "services",
)

#: `"builtin"` 引用解析后的占位标记
BUILTIN_SENTINEL = "<builtin>"

#: 本模块不再维护角色表：可用角色一律来自 core.model_api.list_roles()（内置 + 插件
#: 通过 modelRoles 贡献点注册），否则插件新增角色后这里会漏。

#: 已知模型能力标签：消费点据此判断"这个模型能不能干这件事"。
#:
#: 能力 id 是**代码白名单**：它必须同时能在角色的默认能力（RoleSpec.capabilities）/
#: 插件清单 / 消费点 required_capability 三处对上，否则消费点会永久不可用。
#: 因此清单里出现未定义能力按 error 级别的经验处理：warn 并丢弃（拼错不会被
#: 静默当成"自定义能力"，而是立刻在加载日志里可见）。新增能力请在本元组登记。
MODEL_CAPABILITIES = (
    "segment_interactive",
    "segment_example",
    "segment_plain",
    "segment_text",
    "refine",
    "prompt_gen",
    "classify",
    # 计数 / OCR / 抠图：WeViSOne 这类多任务大模型的实际产出形式
    "count",
    "ocr",
    "matting",
)

#: role 标识符格式（小写字母开头，可含数字与下划线）
ROLE_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")

#: 导入源 id 格式（与 role 相同约束）
IMPORTER_ID_RE = ROLE_ID_RE

#: 模型清单默认可接受的权重文件扩展名（界面"文件名过滤器"与权重校验共用）
DEFAULT_ACCEPTED_EXTS = (".pt", ".pth", ".onnx", ".engine", ".safetensors")

#: 命令 scope 合法取值
COMMAND_SCOPES = ("ui", "agent")


class TargetResolveError(Exception):
    """target 引用无法解析。"""


@dataclass
class ManifestIssue:
    """manifest 校验问题：定位到 插件 + 字段。"""

    plugin_id: str
    field: str
    message: str
    level: str = "error"  # error / warn

    def __str__(self) -> str:
        return "[Manifest] %s %s.%s: %s" % (self.level.upper(), self.plugin_id, self.field, self.message)


@dataclass
class PluginManifest:
    """解析后的插件 manifest。"""

    id: str
    name: str = ""
    version: str = "0.0.0"
    api_version: int = 1
    icon: str = ""
    order: int = 99
    description: str = ""
    entry: str = "plugin.py"
    dependencies: List[str] = field(default_factory=list)
    #: 软依赖：能力/任务类型等运行时可缺的依赖，缺失只记 issue 不阻止加载
    requires: List[str] = field(default_factory=list)
    folder_path: str = ""
    contributes: Dict[str, List[dict]] = field(default_factory=dict)

    def has_contribution(self, kind: str) -> bool:
        return bool(self.contributes.get(kind))

    def total_contributions(self) -> int:
        return sum(len(v) for v in self.contributes.values())


# ----------------------------------------------------------------------
# 插件包 shim
# ----------------------------------------------------------------------

def ensure_plugin_package(plugin_id: str, folder_path: str) -> str:
    """把 `plugins` 与 `plugins.<plugin_id>` 注册进 sys.modules。

    这样插件内部既可以用相对导入（from .interfaces.x import ...），
    也可以被 target 引用以绝对路径 import（plugins.<id>.<mod>:Attr）。
    """
    pkg_name = "plugins"
    if pkg_name not in sys.modules:
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [os.path.dirname(folder_path.rstrip("\\/"))]
        pkg.__package__ = pkg_name
        sys.modules[pkg_name] = pkg

    sub_name = "plugins.%s" % plugin_id
    if sub_name not in sys.modules:
        sub = types.ModuleType(sub_name)
        sub.__path__ = [folder_path]
        sub.__package__ = sub_name
        sys.modules[sub_name] = sub

    return sub_name


def _import_module(module_name: str):
    if module_name in sys.modules:
        return sys.modules[module_name]
    return importlib.import_module(module_name)


def resolve_target(ref: str, plugin_id: Optional[str] = None, folder_path: Optional[str] = None) -> Any:
    """解析 target 引用为具体对象。

    Raises:
        TargetResolveError: 语法错误 / 模块或属性不存在
    """
    if not isinstance(ref, str) or not ref.strip():
        raise TargetResolveError("target 必须是非空字符串")
    ref = ref.strip()
    if ref == "builtin":
        return BUILTIN_SENTINEL

    if ":" not in ref:
        raise TargetResolveError("target 缺少 ':'（应为 'module:Attr' 或 '@file.py:Attr'）：%r" % ref)
    head, attr_path = ref.split(":", 1)
    head, attr_path = head.strip(), attr_path.strip()
    if not head or not attr_path:
        raise TargetResolveError("target 形如 '@file.py:Attr' 或 'pkg.mod:Attr'：%r" % ref)

    if head.startswith("@"):
        if not plugin_id or not folder_path:
            raise TargetResolveError("相对引用 %r 缺少插件上下文" % ref)
        rel = head[1:]
        if rel.endswith(".py"):
            rel = rel[:-3]
        rel = rel.replace("/", ".").replace("\\", ".").strip(".")
        module_name = "plugins.%s.%s" % (plugin_id, rel)
        ensure_plugin_package(plugin_id, folder_path)
    else:
        module_name = head

    try:
        obj = _import_module(module_name)
    except Exception as exc:  # noqa: BLE001 - 对外统一成 TargetResolveError
        raise TargetResolveError("无法导入模块 %s: %s" % (module_name, exc)) from exc

    for part in attr_path.split("."):
        try:
            obj = getattr(obj, part)
        except AttributeError as exc:
            raise TargetResolveError("模块 %s 中不存在属性 %s" % (module_name, part)) from exc
    return obj


# ----------------------------------------------------------------------
# manifest 解析
# ----------------------------------------------------------------------

def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _issue(issues: List[ManifestIssue], plugin_id: str, path: str, message: str, level: str = "error"):
    issues.append(ManifestIssue(plugin_id=plugin_id, field=path, message=message, level=level))


def _as_bool(value: Any, default: bool = False) -> bool:
    """把 bool / 0-1 / "true" 之类规范化为 bool。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "yes", "on", "1"):
            return True
        if text in ("false", "no", "off", "0"):
            return False
    return default


def _as_str_list(value: Any) -> List[str]:
    """把 list/tuple/单值规范化为去空、去重、保持顺序的字符串列表。"""
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple)) else [value]
    out: List[str] = []
    for item in items:
        text = str(item).strip()
        if text and text not in out:
            out.append(text)
    return out


def _known_role_ids() -> Optional[set]:
    """已注册的模型角色 id 集合；注册表不可用时返回 None（跳过未知性检查）。"""
    try:
        from core import model_api
        return {str(spec.id) for spec in model_api.list_roles()}
    except Exception:
        return None


def _known_task_ids() -> Optional[set]:
    """已注册的任务类型 id 集合；注册表不可用时返回 None（跳过未知性检查）。"""
    try:
        from core.common.task_registry import task_registry
        return {str(tid) for tid in task_registry.ids()}
    except Exception:
        return None


def _as_accepted_exts(entry: dict, plugin_id: str, path: str,
                      issues: List[ManifestIssue]) -> List[str]:
    """读取 acceptedExts；缺省/非法时回落到 DEFAULT_ACCEPTED_EXTS。"""
    raw = entry.get("acceptedExts")
    if raw is None:
        return list(DEFAULT_ACCEPTED_EXTS)
    if not isinstance(raw, (list, tuple)):
        _issue(issues, plugin_id, path + ".acceptedExts",
               "acceptedExts 必须是数组，已使用默认 %r" % (list(DEFAULT_ACCEPTED_EXTS),),
               level="warn")
        return list(DEFAULT_ACCEPTED_EXTS)
    exts: List[str] = []
    for item in raw:
        text = str(item).strip().lower()
        if not text:
            continue
        if not text.startswith("."):
            text = "." + text
        if text not in exts:
            exts.append(text)
    if not exts:
        _issue(issues, plugin_id, path + ".acceptedExts",
               "acceptedExts 为空，已使用默认 %r" % (list(DEFAULT_ACCEPTED_EXTS),), level="warn")
        return list(DEFAULT_ACCEPTED_EXTS)
    return exts


def _model_matrix(entry: dict, plugin_id: str, model_id: str, role: str,
                  path: str, issues: List[ManifestIssue]) -> Dict[str, Any]:
    """解析模型清单的"能力矩阵"字段：roles / tasks / 权重需求 / 可接受扩展名。

    - roles 优先于 role；role 单值仍可用（作为单元素列表）。
    - 未知角色/任务只打印提示并**保留**：角色与任务类型都可能由更晚加载的
      插件注册（任务注册常晚于模型清单），丢弃会让模型/任务无声消失。
    - role 语法非法记 warn 并丢弃该值；若全部丢弃则回落到 role 单值。
    """
    kept_roles: List[str] = []
    for rid in _as_str_list(entry.get("roles")):
        if not ROLE_ID_RE.match(rid):
            _issue(issues, plugin_id, path + ".roles",
                   "忽略非法 role %r：只允许小写字母开头的 [a-z0-9_]" % (rid,), level="warn")
            continue
        kept_roles.append(rid)
    roles = kept_roles or [role]

    known_roles = _known_role_ids()
    if known_roles is not None:
        for rid in roles:
            if rid not in known_roles:
                print("[ModelManifest] 插件 %s 的模型 %s 声明了未知角色 %s（已保留）"
                      % (plugin_id, model_id, rid))

    tasks = _as_str_list(entry.get("tasks"))
    known_tasks = _known_task_ids()
    if known_tasks is not None:
        for tid in tasks:
            if tid not in known_tasks:
                print("[ModelManifest] 插件 %s 的模型 %s 声明了未知任务 %s（已保留）"
                      % (plugin_id, model_id, tid))

    return {
        "roles": roles,
        "tasks": tasks,
        "require_weights": _as_bool(entry.get("requireWeights"), False),
        "infer_tasks_from_weights": _as_bool(entry.get("inferTasksFromWeights"), False),
        "accepted_exts": _as_accepted_exts(entry, plugin_id, path, issues),
    }


def _validate_page(entry: dict, plugin_id: str, path: str, issues: List[ManifestIssue]) -> Optional[dict]:
    widget = entry.get("widget")
    if not isinstance(widget, str) or not widget.strip():
        _issue(issues, plugin_id, path + ".widget", "pages 条目缺少 widget 引用")
        return None
    widget = widget.strip()
    if ":" not in widget:
        _issue(issues, plugin_id, path + ".widget",
               "pages 条目 widget 引用格式无效（应为 @file.py:Class 或 module:Class）: %r" % widget)
        return None
    out = {
        "widget": widget,
        "icon": entry.get("icon", ""),
        "text": str(entry.get("text") or entry.get("name") or plugin_id),
        "order": _as_int(entry.get("order"), 99),
        "position": "bottom" if str(entry.get("position", "top")).lower() == "bottom" else "top",
        "lazy": bool(entry.get("lazy", False)),
    }
    return out


def _as_capabilities(entry: dict, plugin_id: str, path: str,
                     issues: List[ManifestIssue]) -> List[str]:
    """读取可选的 capabilities 数组（未知能力 warn 并丢弃，见 MODEL_CAPABILITIES 注释）。"""
    raw = entry.get("capabilities")
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        _issue(issues, plugin_id, path + ".capabilities", "capabilities 必须是数组", level="warn")
        return []
    out: List[str] = []
    for item in raw:
        name = str(item).strip()
        if not name:
            continue
        if name not in MODEL_CAPABILITIES:
            _issue(issues, plugin_id, path + ".capabilities",
                   "未知能力 %r（已知: %s），已忽略；请在 core.plugin_api.MODEL_CAPABILITIES 登记" %
                   (name, list(MODEL_CAPABILITIES)),
                   level="warn")
            continue
        if name not in out:
            out.append(name)
    return out


def _as_adapter(entry: dict, plugin_id: str, path: str,
                issues: List[ManifestIssue]) -> Optional[str]:
    """读取可选的 adapter 引用（"@model.py:Class" / "模块.路径:Class"）。"""
    ref = entry.get("adapter")
    if ref is None:
        return None
    if not isinstance(ref, str) or not ref.strip():
        _issue(issues, plugin_id, path + ".adapter",
               "adapter 必须是非空字符串（形如 @model.py:Class）", level="warn")
        return None
    return ref.strip()


def _validate_model(entry: dict, plugin_id: str, path: str, issues: List[ManifestIssue]) -> Optional[dict]:
    mid = entry.get("id")
    if not isinstance(mid, str) or not mid.strip():
        _issue(issues, plugin_id, path + ".id", "models 条目缺少 id")
        return None
    role = str(entry.get("role", "example"))
    if not ROLE_ID_RE.match(role):
        _issue(issues, plugin_id, path + ".role",
               "role=%r 非法：只允许小写字母开头的 [a-z0-9_]" % (role,))
        return None
    catalog = entry.get("catalog")
    if catalog is not None and not isinstance(catalog, dict):
        _issue(issues, plugin_id, path + ".catalog", "catalog 必须是对象")
        return None
    files = entry.get("files")
    if files is not None and not isinstance(files, list):
        _issue(issues, plugin_id, path + ".files", "files 必须是数组")
        return None
    cls_ref = entry.get("class")
    if not cls_ref and not catalog and not files:
        _issue(issues, plugin_id, path,
               "models 条目至少要提供 class / catalog / files 之一")
        return None

    backend = str(entry.get("backend") or "local").strip().lower()
    if backend not in ("local", "remote"):
        _issue(issues, plugin_id, path + ".backend",
               "backend 只能是 local 或 remote（收到 %r）" % (entry.get("backend"),))
        return None
    server_class = entry.get("serverClass")
    if server_class is not None and (not isinstance(server_class, str) or not server_class.strip()):
        _issue(issues, plugin_id, path + ".serverClass",
               "serverClass 必须是非空字符串（形如 @backend.py:Class）", level="warn")
        server_class = None
    weights = entry.get("weights")
    if weights is not None and (not isinstance(weights, str) or not weights.strip()):
        _issue(issues, plugin_id, path + ".weights",
               "weights 必须是非空字符串（相对仓库根的路径）", level="warn")
        weights = None
    endpoint = entry.get("endpoint")
    endpoint_setting = entry.get("endpointSetting")
    endpoint_env = entry.get("endpointEnv")
    if backend == "remote" and not (endpoint or endpoint_setting or endpoint_env):
        _issue(issues, plugin_id, path,
               "backend=remote 但没有 endpoint / endpointSetting / endpointEnv，"
               "推理时将因缺少地址而不返回结果", level="warn")

    matrix = _model_matrix(entry, plugin_id, mid.strip(), role, path, issues)
    # 需权重（用户自训练/本地指定）的条目不该带下载清单：清空 files，避免界面
    # 显示"可下载"按钮却永远下载不到所有权重。
    if matrix["require_weights"]:
        catalog_files = catalog.get("files") if isinstance(catalog, dict) else None
        has_files = bool(catalog_files) or bool(files) or bool(
            entry.get("download") or entry.get("autoDownload"))
        if has_files:
            print("[ModelManifest] 插件 %s 的模型 %s 声明了 requireWeights=true，"
                  "但清单含下载/内置文件（已清空 files）" % (plugin_id, mid.strip()))
            files = []
            if isinstance(catalog, dict) and catalog.get("files"):
                catalog = dict(catalog, files=[])

    return {
        "id": mid.strip(),
        "name": entry.get("name", mid.strip()),
        "role": role,
        "category": entry.get("category") or mid.strip(),
        "familyTokens": [str(t).strip() for t in (entry.get("familyTokens") or [])
                         if isinstance(t, str) and t.strip()],
        # 推理能力声明：模型是否支持 reuse（同一示例复用）模式；缺省按支持处理
        "supportsReuse": entry.get("supportsReuse"),
        "class": cls_ref,
        "imgSize": _as_int(entry.get("imgSize"), 640),
        "weightPathKey": entry.get("weightPathKey"),
        "catalog": catalog or ({"files": files} if files else {}),
        "capabilities": _as_capabilities(entry, plugin_id, path, issues),
        "adapter": _as_adapter(entry, plugin_id, path, issues),
        # 推理部署声明：这一端自己跑（local）还是转发（remote）。
        "backend": backend,
        "serverClass": server_class,
        "weights": weights,
        "endpoint": endpoint,
        "endpointSetting": endpoint_setting,
        "endpointEnv": endpoint_env,
        **matrix,
    }


def _validate_annotation(entry: dict, plugin_id: str, path: str,
                         issues: List[ManifestIssue]) -> Optional[dict]:
    """校验可选的标注界面声明（annotation）。

    只校验**形状**，不校验具体模式名：「有哪些绘制模式、各自画什么形状」是标注
    插件的领域知识（见 plugins/annotation/common/annotation_profile.py），内核不维护
    这份白名单——否则第三方插件想加一个新模式就得改内核。未知模式由标注插件在
    读取时按自己的默认形状兜底。

    非法字段只记 warn 并丢弃该字段，绝不阻断任务类型注册：
    界面缺少声明时会退回「按 shapeKinds 推导」，功能仍可用。
    """
    raw = entry.get("annotation")
    if raw is None:
        return None
    field_path = path + ".annotation"
    if not isinstance(raw, dict):
        _issue(issues, plugin_id, field_path,
               "annotation 必须是对象（可选：modes/defaultMode/drawEnabled/shapeType/panels/buttonTask）",
               level="warn")
        return None
    out: Dict[str, Any] = {}
    modes = raw.get("modes")
    if modes is not None:
        if isinstance(modes, (list, tuple)):
            cleaned_modes: List[str] = []
            for mode in modes:
                text = str(mode).strip()
                if text and text not in cleaned_modes:
                    cleaned_modes.append(text)
            if cleaned_modes:
                out["modes"] = cleaned_modes
        else:
            _issue(issues, plugin_id, field_path + ".modes", "modes 必须是数组", level="warn")
    default_mode = raw.get("defaultMode")
    if default_mode is not None:
        if isinstance(default_mode, str) and default_mode.strip():
            out["defaultMode"] = default_mode.strip()
        else:
            _issue(issues, plugin_id, field_path + ".defaultMode",
                   "defaultMode 必须是非空字符串，已忽略 %r" % (default_mode,), level="warn")
    if "drawEnabled" in raw:
        value = raw.get("drawEnabled")
        if isinstance(value, bool):
            out["drawEnabled"] = value
        elif isinstance(value, (int, float)) and value in (0, 1):
            out["drawEnabled"] = bool(value)
        elif isinstance(value, str) and value.strip().lower() in ("true", "false", "yes", "no", "1", "0"):
            out["drawEnabled"] = value.strip().lower() in ("true", "yes", "1")
        else:
            _issue(issues, plugin_id, field_path + ".drawEnabled",
                   "drawEnabled 必须是布尔值，已忽略 %r" % (value,), level="warn")
    shape_type = raw.get("shapeType")
    if shape_type is not None:
        if isinstance(shape_type, dict):
            cleaned = {str(k): str(v) for k, v in shape_type.items() if str(k).strip()}
            if cleaned:
                out["shapeType"] = cleaned
        else:
            _issue(issues, plugin_id, field_path + ".shapeType",
                   "shapeType 必须是 {模式: shape_type} 对象", level="warn")
    panels = raw.get("panels")
    if panels is not None:
        if isinstance(panels, (list, tuple)):
            out["panels"] = [str(p) for p in panels]
        else:
            _issue(issues, plugin_id, field_path + ".panels", "panels 必须是数组", level="warn")
    button_task = raw.get("buttonTask")
    if button_task is not None:
        if isinstance(button_task, dict):
            cleaned_bt = {str(k): str(v) for k, v in button_task.items() if str(k).strip()}
            if cleaned_bt:
                out["buttonTask"] = cleaned_bt
        else:
            _issue(issues, plugin_id, field_path + ".buttonTask",
                   "buttonTask 必须是 {按钮: 任务id} 对象", level="warn")
    if out.get("defaultMode") and out.get("modes") and out["defaultMode"] not in out["modes"]:
        _issue(issues, plugin_id, field_path + ".defaultMode",
               "默认模式 %r 不在 modes 中，已自动补入" % (out["defaultMode"],), level="warn")
        out["modes"] = out["modes"] + [out["defaultMode"]]
    return out or None


def _validate_task(entry: dict, plugin_id: str, path: str, issues: List[ManifestIssue]) -> Optional[dict]:
    tid = entry.get("id")
    if not isinstance(tid, str) or not tid.strip():
        _issue(issues, plugin_id, path + ".id", "taskTypes 条目缺少 id")
        return None
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        _issue(issues, plugin_id, path + ".name", "taskTypes 条目缺少 name（界面展示名）")
        return None
    exporter = entry.get("exporter") or {}
    if not isinstance(exporter, dict):
        _issue(issues, plugin_id, path + ".exporter", "exporter 必须是 {格式: target} 对象")
        return None
    shapes = entry.get("shapeKinds") or []
    if not isinstance(shapes, list):
        _issue(issues, plugin_id, path + ".shapeKinds", "shapeKinds 必须是数组")
        return None
    return {
        "id": tid.strip(),
        "name": name.strip(),
        "icon": entry.get("icon", ""),
        "order": _as_int(entry.get("order"), 50),
        "defaultExport": entry.get("defaultExport"),
        "shapeKinds": [str(x) for x in shapes],
        "validator": entry.get("validator"),
        "exporter": {str(k): v for k, v in exporter.items()},
        "annotatable": bool(entry.get("annotatable", True)),
        "requiresRotation": bool(entry.get("requiresRotation", False)),
        "annotation": _validate_annotation(entry, plugin_id, path, issues),
        "resultKind": str(entry.get("resultKind") or "annotations"),
        "normalizer": entry.get("normalizer"),
    }


def _validate_model_role(entry: dict, plugin_id: str, path: str,
                         issues: List[ManifestIssue]) -> Optional[dict]:
    """校验 modelRoles 条目：注册一个新的模型分组（如 vlm=通用大模型）。"""
    rid = entry.get("id")
    if not isinstance(rid, str) or not rid.strip():
        _issue(issues, plugin_id, path + ".id", "modelRoles 条目缺少 id")
        return None
    rid = rid.strip()
    if not ROLE_ID_RE.match(rid):
        _issue(issues, plugin_id, path + ".id",
               "id=%r 非法：只允许小写字母开头的 [a-z0-9_]" % (rid,))
        return None
    label = entry.get("label") or entry.get("name")
    if not isinstance(label, str) or not label.strip():
        _issue(issues, plugin_id, path + ".label", "modelRoles 条目缺少 label（菜单显示名）")
        return None
    enabled_key = entry.get("enabledKey")
    if enabled_key is not None and not isinstance(enabled_key, str):
        _issue(issues, plugin_id, path + ".enabledKey", "enabledKey 必须是字符串", level="warn")
        enabled_key = None
    return {
        "id": rid,
        "label": label.strip(),
        "order": _as_int(entry.get("order"), 60),
        "icon": entry.get("icon", ""),
        "description": entry.get("description", ""),
        "enabledKey": (enabled_key or "").strip() or None,
        "capabilities": _as_capabilities(entry, plugin_id, path, issues),
    }


def _validate_format(entry: dict, plugin_id: str, path: str, issues: List[ManifestIssue]) -> Optional[dict]:
    cls_ref = entry.get("class")
    if not isinstance(cls_ref, str) or not cls_ref.strip():
        _issue(issues, plugin_id, path + ".class", "formats 条目缺少 class 引用")
        return None
    fid = entry.get("id") or cls_ref.rsplit(":", 1)[-1]
    exts = entry.get("extensions") or []
    if not isinstance(exts, list):
        _issue(issues, plugin_id, path + ".extensions", "extensions 必须是数组")
        return None

    def _str_list(key: str) -> list:
        val = entry.get(key) or []
        if isinstance(val, str):
            val = [val]
        if not isinstance(val, list):
            _issue(issues, plugin_id, path + "." + key, "%s 必须是数组" % key)
            return []
        return [str(x) for x in val if str(x or "").strip()]

    subdir = entry.get("subdir") or ""
    if not isinstance(subdir, str):
        _issue(issues, plugin_id, path + ".subdir", "subdir 必须是字符串")
        subdir = ""
    patterns = []
    for i, pat in enumerate(entry.get("patterns") or []):
        if not isinstance(pat, dict) or not pat.get("glob"):
            _issue(issues, plugin_id, "%s.patterns[%d]" % (path, i), "patterns 条目需要 glob")
            continue
        patterns.append({"subdir": str(pat.get("subdir") or ""), "glob": str(pat["glob"])})
    return {
        "id": str(fid),
        "name": entry.get("name", str(fid)),
        "class": cls_ref.strip(),
        "priority": _as_int(entry.get("priority"), 500),
        "extensions": [str(x).lower() for x in exts],
        "subdir": subdir,
        "subdirAliases": _str_list("subdirAliases"),
        "aliases": _str_list("aliases"),
        "universal": bool(entry.get("universal", False)),
        "preferredTask": (str(entry.get("preferredTask") or "").strip() or None),
        "loadKwargs": _str_list("loadKwargs"),
        "patterns": patterns,
        "uiOrder": entry.get("uiOrder") or 0,
    }


def _validate_command(entry: dict, plugin_id: str, path: str, issues: List[ManifestIssue]) -> Optional[dict]:
    name = entry.get("name")
    if not isinstance(name, str) or "." not in name:
        _issue(issues, plugin_id, path + ".name", "commands 的 name 必须形如 '域.命令'")
        return None
    target = entry.get("target")
    if not isinstance(target, str) or not target.strip():
        _issue(issues, plugin_id, path + ".target", "commands 条目缺少 target")
        return None
    scope = str(entry.get("scope", "agent"))
    if scope not in COMMAND_SCOPES:
        _issue(issues, plugin_id, path + ".scope", "scope=%r 非法，可选 %s" % (scope, list(COMMAND_SCOPES)))
        return None
    return {
        "name": name.strip(),
        "target": target.strip(),
        "description": entry.get("description", ""),
        "scope": scope,
        "category": entry.get("category", plugin_id),
    }


def _validate_setting(entry: dict, plugin_id: str, path: str, issues: List[ManifestIssue]) -> Optional[dict]:
    title = entry.get("title")
    widget = entry.get("widget")
    if not isinstance(title, str) or not title.strip():
        _issue(issues, plugin_id, path + ".title", "settings 条目缺少 title")
        return None
    if not isinstance(widget, str) or not widget.strip():
        _issue(issues, plugin_id, path + ".widget", "settings 条目缺少 widget")
        return None
    return {"title": title.strip(), "widget": widget.strip(), "order": _as_int(entry.get("order"), 100)}


def _validate_service(entry: dict, plugin_id: str, path: str, issues: List[ManifestIssue]) -> Optional[dict]:
    inst = entry.get("instance")
    if not isinstance(inst, str) or not inst.strip():
        _issue(issues, plugin_id, path + ".instance", "services 条目缺少 instance")
        return None
    return {"instance": inst.strip(), "prefix": entry.get("prefix", plugin_id)}


def _validate_importer(entry: dict, plugin_id: str, path: str, issues: List[ManifestIssue]) -> Optional[dict]:
    source_id = entry.get("id")
    if not isinstance(source_id, str) or not IMPORTER_ID_RE.match(source_id.strip()):
        _issue(issues, plugin_id, path + ".id",
               "importers 的 id 必须以小写字母开头，只含小写字母、数字与下划线")
        return None
    target = entry.get("class") or entry.get("target") or entry.get("source")
    if not isinstance(target, str) or not target.strip():
        _issue(issues, plugin_id, path + ".class", "importers 条目缺少 class 引用")
        return None
    exts = entry.get("extensions") or []
    if not isinstance(exts, (list, tuple)):
        _issue(issues, plugin_id, path + ".extensions", "extensions 必须是数组", level="warn")
        exts = []
    return {
        "id": source_id.strip(),
        "label": entry.get("label") or source_id,
        "priority": _as_int(entry.get("priority"), 500),
        "class": target.strip(),
        "extensions": [str(e) for e in exts],
    }


def _validate_backend(entry: dict, plugin_id: str, path: str, issues: List[ManifestIssue]) -> Optional[dict]:
    backend_id = entry.get("id")
    if not isinstance(backend_id, str) or not IMPORTER_ID_RE.match(backend_id.strip()):
        _issue(issues, plugin_id, path + ".id",
               "inferenceBackends 的 id 必须以小写字母开头，只含小写字母、数字与下划线")
        return None
    target = entry.get("class") or entry.get("builder") or entry.get("target")
    if not isinstance(target, str) or not target.strip():
        _issue(issues, plugin_id, path + ".class", "inferenceBackends 条目缺少 class 引用")
        return None
    return {
        "id": backend_id.strip().lower(),
        "label": entry.get("label") or backend_id,
        "priority": _as_int(entry.get("priority"), 100),
        "class": target.strip(),
        "description": entry.get("description", ""),
    }


def _validate_ui_guide(entry: dict, plugin_id: str, path: str, issues: List[ManifestIssue]) -> Optional[dict]:
    """界面向导条目：告诉 agent 界面上多了一个导航页/对话框/面板/按钮/快捷键。"""
    from core.common.ui_guide import UI_KINDS, normalize_kind

    element_id = entry.get("id")
    if not isinstance(element_id, str) or not element_id.strip():
        _issue(issues, plugin_id, path + ".id", "uiGuide 条目缺少 id")
        return None
    kind = normalize_kind(entry.get("kind", "dialog"))
    raw_kind = entry.get("kind")
    if raw_kind and str(raw_kind).strip().lower() not in UI_KINDS:
        _issue(issues, plugin_id, path + ".kind",
               "uiGuide 的 kind %r 未知，可选 %s（已按 dialog 处理）"
               % (raw_kind, list(UI_KINDS)), level="warn")
    title = entry.get("title") or element_id
    if not isinstance(title, str) or not title.strip():
        _issue(issues, plugin_id, path + ".title", "uiGuide 的 title 必须是非空字符串")
        return None
    return {
        "id": element_id.strip(),
        "kind": kind,
        "title": title.strip(),
        "description": str(entry.get("description", "") or ""),
        "where": str(entry.get("where", "") or ""),
        "order": int(entry.get("order", 100) or 100),
    }


def _validate_evaluator(entry: dict, plugin_id: str, path: str, issues: List[ManifestIssue]) -> Optional[dict]:
    evaluator_id = entry.get("id")
    if not isinstance(evaluator_id, str) or not IMPORTER_ID_RE.match(evaluator_id.strip()):
        _issue(issues, plugin_id, path + ".id",
               "evaluators 的 id 必须以小写字母开头，只含小写字母、数字与下划线")
        return None
    target = entry.get("class") or entry.get("func") or entry.get("target")
    if not isinstance(target, str) or not target.strip():
        _issue(issues, plugin_id, path + ".class", "evaluators 条目缺少 class/func 引用")
        return None
    return {
        "id": evaluator_id.strip(),
        "label": entry.get("label") or evaluator_id,
        "class": target.strip(),
        "description": entry.get("description", ""),
    }


def _validate_capability(entry: dict, plugin_id: str, path: str, issues: List[ManifestIssue]) -> Optional[dict]:
    name = entry.get("name") or entry.get("capability")
    if not isinstance(name, str) or not name.strip():
        _issue(issues, plugin_id, path + ".name", "capabilities 条目缺少 name（如 models）")
        return None
    provider = entry.get("provider") or entry.get("target") or entry.get("class")
    if not isinstance(provider, str) or not provider.strip():
        _issue(issues, plugin_id, path + ".provider", "capabilities 条目缺少 provider 引用")
        return None
    return {
        "name": name.strip(),
        "provider": provider.strip(),
        "replace": bool(entry.get("replace", False)),
        "description": entry.get("description", ""),
    }


_VALIDATORS = {
    "capabilities": _validate_capability,
    "modelRoles": _validate_model_role,
    "uiGuide": _validate_ui_guide,
    "pages": _validate_page,
    "models": _validate_model,
    "taskTypes": _validate_task,
    "formats": _validate_format,
    "importers": _validate_importer,
    "inferenceBackends": _validate_backend,
    "evaluators": _validate_evaluator,
    "commands": _validate_command,
    "settings": _validate_setting,
    "services": _validate_service,
}


def parse_manifest(meta: dict, folder_path: str = "", plugin_id: Optional[str] = None) -> Tuple[PluginManifest, List[ManifestIssue]]:
    """解析并校验 plugin.json 内容（不抛异常，问题收集到 issues）。

    Args:
        meta: plugin.json 的 dict
        folder_path: 插件目录（target 相对引用与 entry 解析用）
        plugin_id: 管理键；默认取目录名，其次 meta["id"]

    Returns:
        (PluginManifest, issues)
    """
    issues: List[ManifestIssue] = []
    folder_name = os.path.basename(folder_path.rstrip("\\/")) if folder_path else ""
    pid = plugin_id or folder_name or str(meta.get("id") or "unnamed")

    declared = meta.get("id")
    if not declared:
        _issue(issues, pid, "id", "manifest 缺少 id，已回退为目录名 %r" % pid, level="warn")
    elif folder_name and declared != folder_name:
        _issue(issues, pid, "id", "manifest.id=%r 与目录名 %r 不一致，管理键以目录名为准" % (declared, folder_name), level="warn")

    api_version = _as_int(meta.get("pluginApiVersion"), 1)
    if api_version > PLUGIN_API_VERSION:
        _issue(issues, pid, "pluginApiVersion",
               "协议版本 %s 高于宿主支持的 %s，contributes 将被忽略" % (api_version, PLUGIN_API_VERSION))
        api_version = PLUGIN_API_VERSION

    entry = meta.get("entry", "plugin.py")
    if not isinstance(entry, str) or not entry.strip():
        _issue(issues, pid, "entry", "entry 非法，回退为 plugin.py")
        entry = "plugin.py"

    deps = meta.get("dependencies") or []
    if not isinstance(deps, list):
        _issue(issues, pid, "dependencies", "dependencies 必须是数组，已忽略")
        deps = []

    requires = meta.get("requires") or []
    if not isinstance(requires, list):
        _issue(issues, pid, "requires", "requires 必须是数组，已忽略")
        requires = []

    contributes: Dict[str, List[dict]] = {kind: [] for kind in CONTRIBUTION_KINDS}
    raw = meta.get("contributes")
    if raw is not None:
        if not isinstance(raw, dict):
            _issue(issues, pid, "contributes", "contributes 必须是对象，已忽略")
            raw = {}
        for kind, items in raw.items():
            if kind not in _VALIDATORS:
                _issue(issues, pid, "contributes." + str(kind),
                       "未知贡献点 %r，可选 %s" % (kind, list(CONTRIBUTION_KINDS)))
                continue
            if not isinstance(items, list):
                _issue(issues, pid, "contributes." + kind, "贡献点必须是数组，已忽略")
                continue
            validator = _VALIDATORS[kind]
            for idx, item in enumerate(items):
                path = "contributes.%s[%d]" % (kind, idx)
                if not isinstance(item, dict):
                    _issue(issues, pid, path, "条目必须是对象")
                    continue
                validated = validator(item, pid, path, issues)
                if validated is not None:
                    contributes[kind].append(validated)

    manifest = PluginManifest(
        id=pid,
        name=str(meta.get("name") or pid),
        version=str(meta.get("version") or "0.0.0"),
        api_version=api_version,
        icon=str(meta.get("icon") or ""),
        order=_as_int(meta.get("order"), 99),
        description=str(meta.get("description") or ""),
        entry=entry.strip(),
        dependencies=[str(d) for d in deps],
        requires=[str(r) for r in requires],
        folder_path=folder_path,
        contributes=contributes,
    )
    return manifest, issues
