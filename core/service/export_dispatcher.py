# SPDX-License-Identifier: MIT
"""导出分派：回答"导出格式 → 任务类型 / 目录结构 / 导出后端"。

历史问题：`fmt_to_task`、`format_to_ann_dir`、导出格式下拉框三份表散落在
`project_service` 与设置页里，插件新增任务/格式时必须改多处核心代码。

现在统一由本模块回答三个问题：
1. 这个格式属于哪个任务（`task_for_format`）；
2. 这个任务能导出哪些格式（`formats_for` / `all_formats`）；
3. 这次导出该用哪个后端、写到哪个目录（`resolve` / `subdir`）。

数据来源全部是贡献点注册表：任务/导出器来自 `core.common.task_registry`，
格式元数据（目录名、别名、通用与否、优先任务、加载参数）来自
`core.backend.formats.registry`，本模块不再自带对照表。
"""
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.common.task_registry import task_registry

#: 未声明导出目录的格式的兜底目录名（未命中格式的 last resort）
DEFAULT_ANN_DIR = "labels"


def _formats():
    """延迟导入格式注册表：避免启动期把 backend 依赖链拉进服务层。"""
    from core.backend.formats.registry import format_registry
    return format_registry


def rows_to_instances(rows, width: int, height: int, class_names=None,
                      shape: str = "det") -> List[Dict[str, Any]]:
    """把归一化行（YOLO 约定）还原成像素级 AnnotationData 条目。

    版本导出沿用的源数据是 `[cls, cx, cy, w, h]`（det）或 `[cls, x1, y1, ...]`
    （seg/obb）这样的归一化浮点行，而各格式的 save() 统一吃像素坐标，因此在这
    里做唯一一次转换，格式插件不必知道上游用的是哪种归一化约定。

    纯 Python 实现：服务端/MCP 进程没有 numpy/cv2，不能依赖它们。
    """
    names = list(class_names or [])
    out: List[Dict[str, Any]] = []
    for row in rows or []:
        try:
            vals = [float(v) for v in row]
        except (TypeError, ValueError):
            continue
        if len(vals) < 5:
            continue
        cls_id = int(vals[0])
        label = names[cls_id] if 0 <= cls_id < len(names) else "class_%d" % cls_id
        inst: Dict[str, Any] = {"label": label, "class_id": cls_id}
        if shape == "det":
            cx, cy, bw, bh = vals[1:5]
            box = [(cx - bw / 2.0) * width, (cy - bh / 2.0) * height,
                   bw * width, bh * height]
            if box[2] <= 0 or box[3] <= 0:
                continue
            inst["bbox"] = box
            inst["shape_type"] = "rectangle"
        else:
            coords = vals[1:]
            points = [[coords[i] * width, coords[i + 1] * height]
                      for i in range(0, len(coords) - 1, 2)]
            if len(points) < 3:
                continue
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
            inst["polygons"] = [points]
            inst["bbox"] = [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]
            inst["shape_type"] = "rotation" if shape == "obb" else "polygon"
        out.append(inst)
    return out


@dataclass
class ExportSpec:
    """一次导出的完整分派结果。"""

    format: str
    task_type: str
    exporter: Any = "builtin"
    subdir: str = DEFAULT_ANN_DIR
    known_format: bool = False
    from_format: bool = False
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def canonical_format(self) -> str:
        return _formats().canonical(self.format) or self.format


class ExportDispatcher:
    """导出分派器（无状态，查询时读任务/格式注册表）。"""

    # -- 任务 ----------------------------------------------------------
    def normalize(self, task_type: Optional[str]) -> str:
        return task_registry.normalize(task_type)

    def task_exists(self, task_type: Optional[str]) -> bool:
        # 别名表只有一份（task_registry.TASK_ALIASES），这里不再自带字典。
        t = task_registry.canonical(task_type)
        return bool(t) and task_registry.get(t) is not None

    def task_for_format(self, format_type: Optional[str]) -> Optional[str]:
        """格式 → 任务类型；无法确定时返回 None（调用方回落到项目自身任务）。

        顺序：格式声明的优先任务（coco→seg、voc→det）→ 通用格式返回 None
        （labelme 等不绑定任务）→ 任务的 default_export / exporter_map 反查。
        """
        fmt = _formats().canonical((format_type or "").strip().lower())
        if not fmt:
            return None
        preferred = _formats().preferred_task(fmt)
        if preferred and task_registry.get(preferred) is not None:
            return preferred
        if _formats().is_universal(fmt):
            return None
        tasks = task_registry.all()
        for task in tasks:
            if (task.default_export or "").lower() == fmt:
                return task.id
        for task in tasks:
            if fmt in {k.lower() for k in task.exporter_map}:
                return task.id
        return None

    # -- 格式 ----------------------------------------------------------
    def formats_for(self, task_type: Optional[str]) -> List[str]:
        task = task_registry.get(self.normalize(task_type))
        if task is None:
            return []
        out: List[str] = []
        if task.default_export:
            out.append(task.default_export)
        for fmt in task.exporter_map:
            if fmt not in out:
                out.append(fmt)
        # 统一返回规范格式 id：否则 formats_for("det") 给 yolodet、ui_formats("det")
        # 给 yolo —— 同一个任务在两条路径上得到不同字符串，调用方无法比较。
        canonical: List[str] = []
        for fmt in out:
            canon = self.canonical_format(fmt)
            if canon and canon not in canonical:
                canonical.append(canon)
        return canonical

    def canonical_format(self, format_type: Optional[str]) -> str:
        """把格式别名统一成规范名（yolodet -> yolo）。"""
        fmt = (format_type or "").strip().lower()
        return _formats().canonical(fmt) or fmt

    def format_family(self, format_type: Optional[str]) -> str:
        """格式所属的规范格式 id（yoloseg/yoloobb -> yolo）。"""
        return _formats().family(format_type)

    def format_variants(self, format_type: Optional[str]) -> set:
        """格式的等价写法集合（yolo / yolodet 互通），用于兼容性判断。"""
        return _formats().aliases_of(format_type)

    def is_universal_format(self, format_type: Optional[str]) -> bool:
        """通用格式不绑定任务（labelme/coco/voc 等），导出时沿用项目任务。"""
        return _formats().is_universal((format_type or "").strip().lower())

    def universal_formats(self) -> List[str]:
        """通用格式 id 列表（不绑定任务，按注册表声明顺序）。"""
        return list(_formats().universal_ids())

    def ui_formats(self, task_type: Optional[str], include_universal: bool = True) -> List[str]:
        """界面上该任务可选的导出格式（任务声明格式 + 通用格式）。

        这是"任务类型 ↔ 标注格式绑定"的落地点：下拉框只列本任务声明的格式，
        通用格式始终可用（它们不绑定任务，导出时沿用项目自身任务类型）。
        """
        out: List[str] = []
        for fmt in self.formats_for(task_type):
            canon = self.canonical_format(fmt)
            # 通用格式统一由下方 universal 段按声明顺序追加，避免顺序随任务声明漂移
            if canon and canon not in out and not self.is_universal_format(canon):
                out.append(canon)
        if include_universal:
            for fmt in _formats().universal_ids():
                if fmt not in out:
                    out.append(fmt)
        return out

    def is_compatible(self, format_type: Optional[str], task_type: Optional[str]) -> bool:
        """该格式能否用于该任务（未知格式/未知任务时返回 False）。"""
        fmt = (format_type or "").strip().lower()
        if not fmt:
            return False
        return bool(self.format_variants(fmt) & set(self.ui_formats(task_type)))

    def all_formats(self) -> List[str]:
        """所有任务声明过的格式（并集，按任务顺序去重）+ 通用格式。"""
        out: List[str] = []
        for task in task_registry.all():
            for fmt in self.formats_for(task.id):
                canon = self.canonical_format(fmt)
                if canon and canon not in out:
                    out.append(canon)
        for fmt in _formats().universal_ids():
            if fmt not in out:
                out.append(fmt)
        return out

    def default_format(self, task_type: Optional[str], fallback: Optional[str] = None) -> str:
        """任务的默认导出格式；任务未注册时返回 fallback（不会被 normalize 悄悄改成默认任务）。"""
        raw = (task_type or "").strip()
        task = task_registry.get(raw) if raw else task_registry.get(self.normalize(None))
        if task is not None:
            fmt = self.canonical_format(task.default_export)
            if fmt:
                return fmt
            ui = self.ui_formats(task.id)
            if ui:
                return ui[0]
        if fallback:
            return self.canonical_format(fallback) or fallback
        return ""

    # -- 目录/加载 -----------------------------------------------------
    def subdir(self, format_type: Optional[str]) -> str:
        """格式的落盘目录名（未声明时按 <format>_annotations 约定）。"""
        fmt = (format_type or "").strip().lower()
        sub = _formats().subdir_of(fmt)
        if sub:
            return sub
        return ("%s_annotations" % fmt) if fmt else DEFAULT_ANN_DIR

    def declared_subdir(self, format_type: Optional[str]) -> str:
        """格式**声明**的落盘目录名；未声明返回空串（不套 <format>_annotations 约定）。

        与 `subdir()` 的区别：后者给未声明目录的格式兜一个默认目录，用于导出时
        总能拿到一个目录；而"按格式自身约定写/读单张图的标注"必须区分"没声明"
        与"声明了"，否则像 SA1B 这种本来就写在目录根的格式会被塞进
        sa1b_annotations/ 而读不回来。
        """
        fmt = (format_type or "").strip().lower()
        if not fmt:
            return ""
        return _formats().subdir_of(fmt, default="") or ""

    def register_subdir(self, format_type: str, subdir: str) -> None:
        """插件可覆盖/新增导出目录名。"""
        fmt = (format_type or "").strip().lower()
        if fmt and subdir:
            _formats().set_subdir(fmt, subdir)

    # -- 落盘粒度 ------------------------------------------------------
    def handler_of(self, format_type: Optional[str]):
        """格式 id → 已登记的处理器类；未登记返回 None。

        yoloseg / yoloobb 这类只是**目录别名**（subdirAliases），不是独立登记的
        格式，因此按别名查不到时再取家族规范 id（yolo）查一次，否则它们的
        扩展名与落盘粒度会全部回落到默认值。
        """
        try:
            handler = _formats().get_by_id(self.canonical_format(format_type))
            if handler is None:
                handler = _formats().get_by_id(self.format_family(format_type))
            return handler
        except Exception:
            return None

    def scope_of(self, format_type: Optional[str]) -> str:
        """格式的落盘粒度："image" 每图一文件（默认）或 "dataset" 整个划分一个文件。"""
        return str(getattr(self.handler_of(format_type), "SCOPE", "image") or "image")

    def output_filename(self, format_type: Optional[str]) -> str:
        """SCOPE=dataset 时的固定文件名；未声明时回落到 <format>.json。"""
        name = str(getattr(self.handler_of(format_type), "OUTPUT_FILENAME", "") or "")
        if name:
            return name
        return "%s.json" % (self.canonical_format(format_type) or "annotations")

    def extension_of(self, format_type: Optional[str]) -> str:
        """格式的首选文件扩展名（含点），未声明时 .json。"""
        exts = getattr(self.handler_of(format_type), "EXTENSIONS", None) or []
        return exts[0] if exts else ".json"

    def dataset_path(self, format_type: Optional[str], split_root: str) -> str:
        """SCOPE=dataset 的格式在某个划分下的完整标注文件路径。"""
        return os.path.join(split_root, self.subdir(format_type),
                            self.output_filename(format_type))

    @staticmethod
    def rows_to_instances(rows, width: int, height: int, class_names=None,
                          shape: str = "det") -> List[Dict[str, Any]]:
        """把导出用的三列表转换成统一 AnnotationData 的 annotations。

        与模块级实现同源，方法形式便于调用方统一走 export_dispatcher。
        """
        return rows_to_instances(rows, width, height, class_names, shape)

    def formats_to_try(self) -> List[str]:
        """读取标注时按注册表顺序逐个尝试的格式（含目录别名家族）。"""
        return _formats().format_families()

    def load_kwargs(self, format_type: Optional[str], **available) -> Dict[str, Any]:
        """按格式声明筛选加载参数（COCO/YOLO 需要 image_path），未声明的不传。"""
        out: Dict[str, Any] = {}
        for key in _formats().load_kwargs_of((format_type or "").strip().lower()):
            if key in available:
                out[key] = available[key]
        return out

    # -- 综合分派 ------------------------------------------------------
    def resolve(self, format_type: Optional[str], task_type: Optional[str] = None,
                project_task: Optional[str] = None) -> ExportSpec:
        """解析一次导出：显式任务 > 格式反查 > 项目任务 > 默认任务。"""
        fmt = (format_type or "").strip().lower()
        from_format = False
        if task_type and self.task_exists(task_type):
            task = self.normalize(task_type)
        else:
            guessed = self.task_for_format(fmt)
            if guessed:
                task, from_format = guessed, True
            else:
                task = self.normalize(project_task)
        known = fmt in self.all_formats() if fmt else False
        return ExportSpec(
            format=fmt,
            task_type=task,
            exporter=task_registry.exporter(task, fmt),
            subdir=self.subdir(fmt),
            known_format=known,
            from_format=from_format,
        )

    def describe(self) -> Dict[str, Any]:
        return {
            "formats": self.all_formats(),
            "universal": list(_formats().universal_ids()),
            "tasks": {
                t.id: {"default": t.default_export, "formats": self.formats_for(t.id)}
                for t in task_registry.all()
            },
        }


#: 全局分派器
export_dispatcher = ExportDispatcher()


def resolve_export(format_type: Optional[str], task_type: Optional[str] = None,
                   project_task: Optional[str] = None) -> ExportSpec:
    """便捷函数，等价于 `export_dispatcher.resolve(...)`。"""
    return export_dispatcher.resolve(format_type, task_type, project_task)
