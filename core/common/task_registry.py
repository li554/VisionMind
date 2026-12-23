# SPDX-License-Identifier: MIT
"""任务类型注册表：把 det/seg/obb 从硬编码常量变成可扩展的贡献点。

设计要点
--------
- 内置任务（det/seg/obb）由 `core/builtin_contributions.py` 以纯数据播种，
  与插件贡献走同一个 `register()` 路径 —— 内置能力 == 内置插件。
- `TASK_TYPE_DISPLAY` / `TASK_TYPE_DEFAULT_EXPORT` 在 `project_service` 中保留为
  **代理视图**（dict 子类转发本注册表），因此老代码 `.get()` / `[]` 全部零改动可用，
  插件新增任务类型也会自动出现在这些视图里。
- 校验器/导出器以 target 引用声明，按需 resolve 并缓存。
"""
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

_DEFAULT_TASK = "seg"
_DEFAULT_EXPORT = "yoloseg"

#: 任务 id 的历史别名（旧项目/旧 settings 里的长名）。
#:
#: 为什么单独抽出来：约束「id 规约」的唯一事实源。标注界面（annotation_profile）、
#: 绘制工具（drawing_tools）、模型过滤（ModelFactory._task_matches）、导出分派
#: （export_dispatcher）都曾经各自带一份别名表或干脆不带，导致同一个旧长名在四
#: 个消费端表现不一致（例如 detection 下菜单全空、却仍能画旋转框）。
#: 需要归一化的地方一律调用 TaskTypeRegistry.canonical / canonical_task_id。
TASK_ALIASES: Dict[str, str] = {"detection": "det", "segmentation": "seg"}


#: 内置任务扩展（第 4~6 个内置任务）：关键点检测 / 图像分类 / 图像描述。
#:
#: 为什么不放进 `core/builtin_contributions.py`：该文件属于「插件贡献」层的
#: 写入域，本阶段的改动范围只覆盖注册表本身；这里用同一份 `TaskType` 结构与
#: 同一个 `register()` 路径播种，效果与内置贡献完全一致（owner 仍为 "core"）。
#:
#: order 取 40/50/60：`all()` 按 (order, id) 排序，det(10) / seg(20) / obb(30)
#: 的相对顺序与输出不变，新任务稳定排在它们之后。
_EXTRA_BUILTIN_TASK_TYPES = [
    {
        "id": "kpt",
        "name": "关键点检测",
        "icon": "TAG",
        "order": 40,
        "defaultExport": "labelme",
        "shapeKinds": ["point"],
        "annotation": {
            "modes": ["point"],
            "defaultMode": "point",
            "shapeType": {"point": "point"},
            "buttonTask": {"point": "kpt"},
            # 图像级面板：关键点任务不需要画框的工具说明，用图像 + 标签列表面板
            "panels": ["image_panel", "label_list"],
        },
    },
    {
        "id": "cls",
        "name": "图像分类",
        "icon": "TAG",
        "order": 50,
        "defaultExport": "labelme",
        "shapeKinds": [],
        "annotation": {
            # 图像级任务：整张图一个标签，没有形状可画
            "modes": ["image"],
            "defaultMode": "image",
            "drawEnabled": False,
            "panels": ["image_panel", "label_list"],
        },
    },
    {
        "id": "caption",
        "name": "图像描述",
        "icon": "TAG",
        "order": 60,
        "defaultExport": "labelme",
        "shapeKinds": [],
        "annotation": {
            "modes": ["image"],
            "defaultMode": "image",
            "drawEnabled": False,
            "panels": ["image_panel", "text_panel"],
        },
    },
]


@dataclass
class TaskType:
    """任务类型描述符。"""

    id: str
    name: str
    icon: str = "TAG"
    order: int = 50
    default_export: Optional[str] = None
    shape_kinds: List[str] = field(default_factory=list)
    annotatable: bool = True
    requires_rotation: bool = False
    owner: str = "core"
    validator_ref: Optional[str] = None
    exporter_map: Dict[str, Any] = field(default_factory=dict)
    #: 可选的标注界面行为（见 plugins/annotation/common/annotation_profile.py）；空表示按 shape_kinds 推导
    annotation: Dict[str, Any] = field(default_factory=dict)
    #: 模型输出类型：默认 annotations（boxes/masks/polygons 等通用字段）；新数据类型填自己的 kind
    result_kind: str = "annotations"
    #: 可选的结果归一化器（"@module.py:func"）：把 ModelOutput.payload 转成 annotation dict
    normalizer_ref: Optional[str] = None

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "icon": self.icon,
            "order": self.order,
            "defaultExport": self.default_export,
            "shapeKinds": list(self.shape_kinds),
            "annotatable": self.annotatable,
            "requiresRotation": self.requires_rotation,
            "annotation": dict(self.annotation),
            "resultKind": self.result_kind,
            "hasNormalizer": bool(self.normalizer_ref),
            "owner": self.owner,
        }


@dataclass
class _Ref:
    ref: str
    plugin_id: str
    folder_path: str


class TaskTypeRegistry:
    """任务类型登记 + 查询。"""

    def __init__(self):
        self._tasks: Dict[str, TaskType] = {}
        self._refs: Dict[str, _Ref] = {}
        self._resolved: Dict[str, Any] = {}
        self._normalizer_refs: Dict[str, _Ref] = {}
        self._resolved_normalizers: Dict[str, Any] = {}
        self._builtin_loaded = False
        self._version = 0

    # -- 内置播种 ---------------------------------------------------
    def _ensure_builtin(self):
        if self._builtin_loaded:
            return
        self._builtin_loaded = True
        from core.builtin_contributions import BUILTIN_TASK_TYPES
        # 内置三任务 + 本阶段新增的图像级/关键点任务走同一条注册路径
        for entry in list(BUILTIN_TASK_TYPES) + _EXTRA_BUILTIN_TASK_TYPES:
            self.register(
                TaskType(
                    id=entry["id"],
                    name=entry["name"],
                    icon=entry.get("icon", "TAG"),
                    order=int(entry.get("order", 50)),
                    default_export=entry.get("defaultExport"),
                    shape_kinds=list(entry.get("shapeKinds") or []),
                    annotatable=bool(entry.get("annotatable", True)),
                    requires_rotation=bool(entry.get("requiresRotation", False)),
                    annotation=dict(entry.get("annotation") or {}),
                    owner="core",
                    exporter_map=dict(entry.get("exporter") or {}),
                    result_kind=str(entry.get("resultKind") or "annotations"),
                    normalizer_ref=entry.get("normalizer"),
                ),
                owner="core",
            )

    # -- 注册/反注册 ------------------------------------------------
    def register(self, task: TaskType, owner: str = "core",
                 plugin_id: Optional[str] = None, folder_path: str = "") -> bool:
        """注册任务类型；id 已被内置占用时拒绝（内置优先）。"""
        self._ensure_builtin()
        if not task.id:
            return False
        existing = self._tasks.get(task.id)
        if existing is not None and existing.owner == "core" and owner != "core":
            return False
        task.owner = owner
        self._tasks[task.id] = task
        if task.validator_ref:
            self._refs[task.id] = _Ref(task.validator_ref, plugin_id or owner, folder_path or "")
            self._resolved.pop(task.id, None)
        if task.normalizer_ref:
            self._normalizer_refs[task.id] = _Ref(task.normalizer_ref, plugin_id or owner, folder_path or "")
            self._resolved_normalizers.pop(task.id, None)
        self._version += 1
        return True

    def unregister_owner(self, owner: str) -> int:
        self._ensure_builtin()
        doomed = [tid for tid, t in self._tasks.items() if t.owner == owner]
        for tid in doomed:
            self._tasks.pop(tid, None)
            self._refs.pop(tid, None)
            self._resolved.pop(tid, None)
            self._normalizer_refs.pop(tid, None)
            self._resolved_normalizers.pop(tid, None)
        if doomed:
            self._version += 1
        return len(doomed)

    # -- 查询 -------------------------------------------------------
    def version(self) -> int:
        self._ensure_builtin()
        return self._version

    def canonical(self, task_id: Optional[str]) -> str:
        """别名/大小写归一，**不校验是否已注册、不回落默认任务**。

        与 normalize 的区别：normalize 面向「必须给个可用任务」的调用方
        （会回落到默认任务）；canonical 面向「先归一、再自己判断是否认识」的
        调用方 —— 例如 annotation_profile 需要区分「旧长名」和「真正未注册」，
        前者应命中原任务，后者才放开全部工具。
        """
        t = (task_id or "").strip().lower()
        return TASK_ALIASES.get(t, t)

    def get(self, task_id: Optional[str]) -> Optional[TaskType]:
        self._ensure_builtin()
        return self._tasks.get(task_id or "")

    def all(self) -> List[TaskType]:
        self._ensure_builtin()
        return sorted(self._tasks.values(), key=lambda t: (t.order, t.id))

    def ids(self) -> List[str]:
        return [t.id for t in self.all()]

    def display(self, task_id: Optional[str]) -> str:
        task = self.get(task_id)
        return task.name if task else (task_id or "")

    def default_export(self, task_id: Optional[str], fallback: str = _DEFAULT_EXPORT) -> str:
        task = self.get(task_id)
        if task and task.default_export:
            return task.default_export
        return fallback

    def default_task_id(self) -> str:
        return _DEFAULT_TASK if self.get(_DEFAULT_TASK) else (self.ids() or [_DEFAULT_TASK])[0]

    def normalize(self, task_type: Optional[str]) -> str:
        """统一为注册表中的 id（兼容旧长名 detection/segmentation）。"""
        t = (task_type or "").strip().lower()
        if not t:
            return self.default_task_id()
        t = self.canonical(t)
        if self.get(t):
            return t
        return self.default_task_id()

    def exporter(self, task_id: Optional[str], format_type: Optional[str]) -> Any:
        """返回导出器 target（可能是 "builtin" 字符串或可调用对象）。"""
        task = self.get(task_id)
        if not task or not format_type:
            return "builtin"
        return task.exporter_map.get(format_type, "builtin")

    def validator_for(self, task_id: Optional[str]) -> Optional[Callable]:
        """解析并缓存任务校验器（无则返回 None）。"""
        task = self.get(task_id)
        if not task:
            return None
        if task.id in self._resolved:
            return self._resolved[task.id]
        ref = self._refs.get(task.id)
        if ref is None:
            return None
        from core.plugin_api import resolve_target
        try:
            fn = resolve_target(ref.ref, ref.plugin_id, ref.folder_path)
        except Exception as exc:  # noqa: BLE001
            print("[TaskRegistry] 校验器解析失败 %s: %s" % (ref.ref, exc))
            fn = None
        self._resolved[task.id] = fn
        return fn

    def normalizer_for(self, task_id: Optional[str]) -> Optional[Callable]:
        """解析并缓存任务的结果归一化器（无则返回 None，调用方用默认归一化）。"""
        task = self.get(task_id)
        if not task:
            return None
        if task.id in self._resolved_normalizers:
            return self._resolved_normalizers[task.id]
        ref = self._normalizer_refs.get(task.id)
        if ref is None:
            return None
        from core.plugin_api import resolve_target
        try:
            fn = resolve_target(ref.ref, ref.plugin_id, ref.folder_path)
        except Exception as exc:  # noqa: BLE001
            print("[TaskRegistry] 归一化器解析失败 %s: %s" % (ref.ref, exc))
            fn = None
        self._resolved_normalizers[task.id] = fn
        return fn


class _TaskDisplayView(dict):
    """TASK_TYPE_DISPLAY 的兼容代理：转发到注册表（含插件任务）。"""

    def _items(self):
        return {t.id: t.name for t in task_registry.all()}

    def __getitem__(self, key):
        return self._items()[key]

    def __contains__(self, key):
        return key in self._items()

    def __iter__(self):
        return iter(self._items())

    def __len__(self):
        return len(self._items())

    def get(self, key, default=None):
        return self._items().get(key, default)

    def keys(self):
        return self._items().keys()

    def items(self):
        return self._items().items()

    def values(self):
        return self._items().values()

    def __repr__(self):
        return repr(self._items())


class _TaskExportView(dict):
    """TASK_TYPE_DEFAULT_EXPORT 的兼容代理：转发到注册表。"""

    def _items(self):
        return {t.id: t.default_export for t in task_registry.all() if t.default_export}

    __getitem__ = _TaskDisplayView.__getitem__
    __contains__ = _TaskDisplayView.__contains__
    __iter__ = _TaskDisplayView.__iter__
    __len__ = _TaskDisplayView.__len__
    get = _TaskDisplayView.get
    keys = _TaskDisplayView.keys
    items = _TaskDisplayView.items
    values = _TaskDisplayView.values
    __repr__ = _TaskDisplayView.__repr__


task_registry = TaskTypeRegistry()


def canonical_task_id(task_id: Optional[str]) -> str:
    """模块级便捷封装（任务 id 归一，不校验是否已注册）。"""
    return task_registry.canonical(task_id)


def normalize_task_id(task_id: Optional[str]) -> str:
    """模块级便捷封装（归一后回落默认任务，永不返回空）。"""
    return task_registry.normalize(task_id)

#: 兼容视图（老代码 import 这两个名字的地方无需改动）
TASK_TYPE_DISPLAY = _TaskDisplayView()
TASK_TYPE_DEFAULT_EXPORT = _TaskExportView()
