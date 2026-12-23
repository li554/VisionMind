# SPDX-License-Identifier: MIT
"""版本管理页的 QML 界面。

外观、表单与动作全部由 VersionPage.qml + VersionBridge 驱动；业务（导出线程、
示例选择、打开/删除版本）在 version_actions.VersionController 里。本类只做
QML 宿主、表单状态读取，以及把 @action 方法登记给动作库（动作库按实例的
类 MRO 扫描，所以薄壳必须留在页面类上）。
"""

import os

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QVBoxLayout

from core.common.action_registry import action
from core.common.widgets.base import Interface
from core.qml_support import DictListModel, QmlHost, ThemeBridge

from .version_actions import (VersionController, export_task_ids,
                              export_task_names, task_id_for_index)


# 增强项的可编辑参数。对齐 QWidget 版 AugmentationCard 的 params / presets：
# resize 用预设下拉（原版 presets=[224,256,384,640,644,768,1024]），
# hsv / blur 是浮点，rotate / copypaste / examples 是整数。
# kind='enum' 的取值列表就是原版 ComboBox 的候选项。
AUG_PARAM_SPECS = {
    "resize": [
        {"key": "Width", "label": "Width", "kind": "enum",
         "options": [224, 256, 384, 640, 644, 768, 1024]},
        {"key": "Height", "label": "Height", "kind": "enum",
         "options": [224, 256, 384, 640, 644, 768, 1024]},
    ],
    "hsv": [
        {"key": "H", "label": "H（色相）", "kind": "float", "min": 0.0, "max": 1.0},
        {"key": "S", "label": "S（饱和度）", "kind": "float", "min": 0.0, "max": 1.0},
        {"key": "V", "label": "V（亮度）", "kind": "float", "min": 0.0, "max": 1.0},
    ],
    "rotate": [
        {"key": "Degrees", "label": "Degrees", "kind": "int", "min": 0, "max": 180},
    ],
    "blur": [
        {"key": "Sigma", "label": "Sigma", "kind": "float", "min": 0.0, "max": 5.0},
    ],
    "copypaste": [
        {"key": "Count", "label": "Count", "kind": "int", "min": 1, "max": 10},
    ],
    "examples": [
        {"key": "Count", "label": "Count", "kind": "int", "min": 1, "max": 10},
    ],
}

# 数据增强默认参数（与 QWidget 版 AugmentationCard 的默认值一致）
AUG_DEFAULTS = {
    "resize": {"Width": 640, "Height": 640},
    "auto_orient": {},
    "hsv": {"H": 0.015, "S": 0.7, "V": 0.4},
    "rotate": {"Degrees": 15},
    "flip": {},
    "blur": {"Sigma": 1.0},
    "copypaste": {"Count": 3},
    "examples": {"Count": 3},
}


class _VersionsModel(DictListModel):
    """版本历史列表：QML 只读这两个角色。"""

    _roles = {
        Qt.ItemDataRole.UserRole + 1: "name",
        Qt.ItemDataRole.UserRole + 2: "dateText",
    }


class VersionBridge(QObject):
    """QML 与版本服务之间的唯一通路：读列表、读统计、转发动作。"""

    changed = Signal()
    formChanged = Signal()
    statusChanged = Signal()

    def __init__(self, page):
        super().__init__(page)
        self._page = page
        self._model = _VersionsModel(self)
        self._projects = []
        self._index = -1
        self._current = ""
        self._stats = {"images": 0, "versions": 0, "classes": 0}
        # 任务/格式下拉都来自注册表：插件贡献的任务自动出现
        from core.common.task_registry import task_registry
        _ids = export_task_ids()
        _default_id = task_registry.default_task_id()
        self._task_index = _ids.index(_default_id) if _default_id in _ids else 0
        _formats = self._formats()
        self._format = _formats[0] if _formats else ""
        self._manual_split = True
        self._ratios = ["0.7", "0.2", "0.1"]
        self._unannotated = True
        self._aug = {name: False for name in AUG_DEFAULTS}
        # 每项的当前参数值：勾选后这些值会一起写进导出配置（原版是卡片里的 SpinBox）。
        self._aug_params = {name: dict(vals) for name, vals in AUG_DEFAULTS.items()}
        self._status = "就绪"
        self._busy = False
        self._percent = 0
        self.reload()

    # QML 绑定：项目
    projects = Property("QVariantList", lambda self: list(self._projects), notify=changed)
    projectIndex = Property(int, lambda self: self._index, notify=changed)
    currentProject = Property(str, lambda self: self._current, notify=changed)
    hasProject = Property(bool, lambda self: bool(self._current), notify=changed)

    # 统计
    statImages = Property(int, lambda self: self._stats.get("images", 0), notify=changed)
    statVersions = Property(int, lambda self: self._stats.get("versions", 0), notify=changed)
    statClasses = Property(int, lambda self: self._stats.get("classes", 0), notify=changed)

    # 版本历史
    versions = Property(QObject, lambda self: self._model, notify=changed)
    versionCount = Property(int, lambda self: len(self._model.rows()), notify=changed)
    isEmpty = Property(bool, lambda self: not self._model.rows(), notify=changed)
    summaryText = Property(str, lambda self: self._summary(), notify=changed)

    # 导出表单
    taskNames = Property("QVariantList", lambda self: export_task_names(), notify=formChanged)
    taskIndex = Property(int, lambda self: self._task_index, notify=formChanged)
    formats = Property("QVariantList", lambda self: list(self._formats()), notify=formChanged)
    formatName = Property(str, lambda self: self._format, notify=formChanged)
    manualSplit = Property(bool, lambda self: self._manual_split, notify=formChanged)
    ratioTrain = Property(str, lambda self: self._ratios[0], notify=formChanged)
    ratioVal = Property(str, lambda self: self._ratios[1], notify=formChanged)
    ratioTest = Property(str, lambda self: self._ratios[2], notify=formChanged)
    ratioHint = Property(str, lambda self: self._ratio_hint(), notify=formChanged)
    exportUnannotated = Property(bool, lambda self: self._unannotated, notify=formChanged)
    augResize = Property(bool, lambda self: self._aug["resize"], notify=formChanged)
    augAutoOrient = Property(bool, lambda self: self._aug["auto_orient"], notify=formChanged)
    augHsv = Property(bool, lambda self: self._aug["hsv"], notify=formChanged)
    augRotate = Property(bool, lambda self: self._aug["rotate"], notify=formChanged)
    augFlip = Property(bool, lambda self: self._aug["flip"], notify=formChanged)
    augBlur = Property(bool, lambda self: self._aug["blur"], notify=formChanged)
    augCopyPaste = Property(bool, lambda self: self._aug["copypaste"], notify=formChanged)
    augExamples = Property(bool, lambda self: self._aug["examples"], notify=formChanged)
    augCount = Property(int, lambda self: sum(1 for v in self._aug.values() if v), notify=formChanged)
    exampleText = Property(str, lambda self: self._example_text(), notify=formChanged)
    # 参数行：QML 用它渲染每个卡片下方的输入控件（勾选后才显示）
    augParams = Property("QVariantList", lambda self: self._aug_rows(), notify=formChanged)

    # 导出任务类型提示：与 QWidget 版的 task_type_hint 同文案
    taskHint = Property(str, lambda self: self._task_hint(), notify=formChanged)
    # 进度（0-100，仅在导出时有效；QWidget 版是模态进度框）
    percent = Property(int, lambda self: self._percent, notify=statusChanged)

    # 状态
    statusText = Property(str, lambda self: self._status, notify=statusChanged)
    busy = Property(bool, lambda self: self._busy, notify=statusChanged)

    # 内部
    def _summary(self):
        if not self._current:
            return "还没有选择项目"
        return "%d 张图片 · %d 个版本 · %d 个类别" % (
            self._stats.get("images", 0), self._stats.get("versions", 0), self._stats.get("classes", 0))

    def _selected_task_id(self):
        """下拉当前指向的任务 id（顺序与导出任务下拉一致）。"""
        return task_id_for_index(self._task_index)

    def _formats(self):
        from core.service.export_dispatcher import export_dispatcher
        try:
            return list(export_dispatcher.ui_formats(self._selected_task_id()))
        except Exception:  # noqa: BLE001
            return ["coco", "voc", "labelme"]

    def _task_hint(self):
        """导出任务提示：与 QWidget 版 _update_task_type_hint 同一份文案。"""
        from core.common.task_registry import task_registry
        try:
            task = task_registry.get(self._task_id())
        except Exception:  # noqa: BLE001
            task = None
        task_name = getattr(task, "name", "") or self._task_id() or "未知任务"
        shapes = [str(s) for s in (getattr(task, "shape_kinds", []) or [])]
        shape_hint = ("标注写作 %s" % "、".join(shapes)) if shapes else "图像级标注"
        return "→ %s | %s：%s" % (self._format, task_name, shape_hint)

    def _task_id(self):
        """当前导出任务 id：优先取项目的任务类型，回落到下拉序号。"""
        from core.common.task_registry import canonical_task_id
        try:
            project = self._page.version_service.current_project or {}
        except Exception:  # noqa: BLE001
            project = {}
        raw = str(project.get("task_type") or "").strip()
        if raw:
            try:
                return canonical_task_id(raw)
            except Exception:  # noqa: BLE001
                return raw
        return self._selected_task_id()

    def _ratio_hint(self):
        try:
            total = sum(float(x or 0) for x in self._ratios)
        except Exception:  # noqa: BLE001
            return "比例必须填数字"
        if abs(total - 1.0) < 1e-6:
            return "合计 1.00"
        return "合计 %.2f（需要 1.00）" % total

    def _aug_rows(self):
        """把每个增强项的参数摊平成行，QML 按 aug 过滤后渲染。

        enabled 跟随开关：关掉的项目参数不显示，也就不会被误改。
        """
        rows = []
        for aug, specs in AUG_PARAM_SPECS.items():
            values = self._aug_params.get(aug, {})
            for spec in specs:
                key = spec["key"]
                value = values.get(key, AUG_DEFAULTS.get(aug, {}).get(key))
                row = {
                    "aug": aug,
                    "key": key,
                    "label": spec.get("label", key),
                    "kind": spec.get("kind", "int"),
                    "value": value,
                    "enabled": bool(self._aug.get(aug)),
                }
                if spec.get("kind") == "enum":
                    row["options"] = list(spec.get("options") or [])
                else:
                    row["min"] = spec.get("min", 0)
                    row["max"] = spec.get("max", 1)
                rows.append(row)
        return rows

    def _example_text(self):
        try:
            selected = self._page.version_service.example_selector.get_selected_examples()
        except Exception:  # noqa: BLE001
            selected = []
        if selected:
            return "已选 %d 个示例" % len(selected)
        return "未选示例" if not self._aug["examples"] else "示例库 Copy-Paste 已开启"

    def _set_status(self, text):
        text = str(text or "")
        if text != self._status:
            self._status = text
            self.statusChanged.emit()

    @Slot(str)
    def showMessage(self, text):
        """只写状态行：删除、示例选择等非导出提示走这里，不碰进度与忙碌态。"""
        self._set_status(text)

    # 数据加载
    def _reload_versions(self):
        try:
            rows = self._page.version_service.scan_versions(self._current)
        except Exception as exc:  # noqa: BLE001
            print("[VersionQML] 读取版本列表失败: %s" % exc)
            rows = []
        self._model.set_rows([
            {"name": str(r.get("name", "")), "dateText": str(r.get("date", "")) or "未知时间"}
            for r in rows or []
        ])

    def _reload_stats(self):
        project = None
        try:
            if self._current:
                project = self._page.version_service.load_project(self._current)
        except Exception as exc:  # noqa: BLE001
            print("[VersionQML] 读取项目统计失败: %s" % exc)
        project = project or {}
        try:
            categories = project.get("categories") or []
            self._stats = {
                "images": int(project.get("image_count", 0) or 0),
                "versions": int(project.get("version_count", len(self._model.rows())) or 0),
                "classes": len(categories),
            }
        except Exception:  # noqa: BLE001
            self._stats = {"images": 0, "versions": len(self._model.rows()), "classes": 0}

    @Slot()
    def reload(self):
        """重新读取项目列表、当前项目、统计与版本历史。"""
        try:
            projects = self._page.version_service.get_all_projects() or []
        except Exception as exc:  # noqa: BLE001
            print("[VersionQML] 读取项目列表失败: %s" % exc)
            projects = []
        self._projects = [str(p.get("name", "")) for p in projects if p.get("name")]

        current = ""
        try:
            info = self._page.version_service.current_project
            current = str((info or {}).get("name", "") or "")
        except Exception:  # noqa: BLE001
            current = ""
        if not current:
            try:
                from core.common.settings import settings
                current = str(settings.get("current_project_name", "") or "")
            except Exception:  # noqa: BLE001
                current = ""
        if current and current not in self._projects:
            current = ""
        if not current and self._projects:
            current = self._projects[0]

        if current and current != self._current:
            try:
                self._page.version_service.load_project(current)
            except Exception as exc:  # noqa: BLE001
                print("[VersionQML] 加载项目失败: %s" % exc)
        self._current = current
        self._index = self._projects.index(current) if current in self._projects else -1

        self._reload_versions()
        self._reload_stats()
        self.changed.emit()
        self.formChanged.emit()
        if not self._projects:
            self._set_status("还没有项目，先在项目大厅创建项目")
        else:
            self._set_status("已加载 %d 个版本" % len(self._model.rows()))
        return "%d 个版本" % len(self._model.rows())

    @Slot(int)
    def selectProject(self, index):
        try:
            index = int(index)
        except Exception:  # noqa: BLE001
            return
        if index < 0 or index >= len(self._projects):
            return
        name = self._projects[index]
        try:
            info = self._page.version_service.load_project(name)
        except Exception as exc:  # noqa: BLE001
            self._set_status("切换项目失败：%s" % exc)
            return
        if not info:
            self._set_status("切换项目失败：项目不存在")
            return
        self._current = name
        self._index = index
        self._page.version_service.example_selector.clear_selected_examples()
        try:
            from core.service.project_service import normalize_task_type
            task = normalize_task_type(info.get("task_type"))
            ids = export_task_ids()
            self._task_index = ids.index(task) if task in ids else 0
        except Exception:  # noqa: BLE001
            self._task_index = 0
        formats = self._formats()
        self._format = formats[0] if formats else "coco"
        self._reload_versions()
        self._reload_stats()
        self.changed.emit()
        self.formChanged.emit()
        self._set_status("已切换到项目：%s" % name)

    # 表单回写
    @Slot(int)
    def setTask(self, index):
        index = max(0, min(len(export_task_names()) - 1, int(index)))
        if index == self._task_index:
            return
        self._task_index = index
        formats = self._formats()
        if self._format not in formats:
            self._format = formats[0] if formats else ""
        self.formChanged.emit()

    @Slot(str)
    def setFormat(self, name):
        name = str(name or "")
        if name and name != self._format:
            self._format = name
            self.formChanged.emit()

    @Slot(bool)
    def setManualSplit(self, on):
        on = bool(on)
        if on != self._manual_split:
            self._manual_split = on
            self.formChanged.emit()

    @Slot(str, str)
    def setRatio(self, which, value):
        idx = {"train": 0, "val": 1, "test": 2}.get(str(which), -1)
        if idx < 0:
            return
        value = str(value or "")
        if value != self._ratios[idx]:
            self._ratios[idx] = value
            self.formChanged.emit()

    @Slot(bool)
    def setExportUnannotated(self, on):
        on = bool(on)
        if on != self._unannotated:
            self._unannotated = on
            self.formChanged.emit()

    @Slot(str, str, "QVariant")
    def setAugParam(self, name, key, value):
        """改一个增强参数：按 spec 转类型并夹到原版的取值范围。"""
        name = str(name)
        key = str(key)
        spec = next((s for s in AUG_PARAM_SPECS.get(name, []) if s["key"] == key), None)
        if spec is None:
            return
        current = self._aug_params.setdefault(name, dict(AUG_DEFAULTS.get(name, {})))
        try:
            if spec.get("kind") == "enum":
                options = list(spec.get("options") or [])
                converted = int(float(value))
                if options and converted not in options:
                    converted = options[0]
            elif spec.get("kind") == "float":
                converted = round(float(value), 3)
                converted = max(float(spec.get("min", 0)), min(float(spec.get("max", 1)), converted))
            else:
                converted = int(float(value))
                converted = max(int(spec.get("min", 0)), min(int(spec.get("max", 1)), converted))
        except (TypeError, ValueError):
            return
        if current.get(key) != converted:
            current[key] = converted
            self.formChanged.emit()

    @Slot(str, bool)
    def setAug(self, name, on):
        name = str(name)
        if name in self._aug and bool(on) != self._aug[name]:
            self._aug[name] = bool(on)
            self.formChanged.emit()

    # 动作
    @Slot(str)
    def openVersion(self, name):
        try:
            self._page.open_version(str(name or ""))
            self._set_status("已打开版本文件夹：%s" % name)
        except Exception as exc:  # noqa: BLE001
            self._set_status("打开失败：%s" % exc)

    @Slot(str)
    def deleteVersion(self, name):
        # 页面动作内部已刷新数据（delete_version_ui → _qml_refresh），这里不再重复 reload
        try:
            self._page.delete_version_ui(str(name or ""))
        except Exception as exc:  # noqa: BLE001
            self._set_status("删除失败：%s" % exc)

    @Slot()
    def selectExamples(self):
        try:
            self._page.select_examples()
        except Exception as exc:  # noqa: BLE001
            self._set_status("选择示例失败：%s" % exc)
        self.formChanged.emit()

    @Slot()
    def generate(self):
        """真正导出在父类的线程里跑：这里只负责进入忙碌态，收尾由进度回调完成。"""
        if self._busy:
            return
        self._busy = True
        self._percent = 0
        self.statusChanged.emit()
        self._set_status("正在生成版本…")
        try:
            result = self._page.generate_version()
        except Exception as exc:  # noqa: BLE001
            result = "错误: %s" % exc
        # 参数不合法等前置错误会在启动线程前返回字符串，此时没有线程收尾
        if isinstance(result, str) and result.startswith("错误"):
            self._busy = False
            self.statusChanged.emit()
            self._set_status(result.replace("错误: ", ""))

    def _set_percent(self, value):
        """导出线程的进度：写进状态行与进度条。"""
        self._percent = max(0, min(100, int(value)))
        self._set_status("正在生成版本… %d%%" % self._percent)
        self.statusChanged.emit()

    def _finish_export(self, text, ok):
        """导出结束（成功或失败）：退出忙碌态并复位进度条。"""
        self._busy = False
        self._percent = 100 if ok else 0
        self.statusChanged.emit()
        # 先刷数据再写状态：reload() 会把状态行改成「已加载 N 个版本」
        self.reload()
        self._set_status(text)


class VersionQmlPage(Interface):
    """QML 外观的版本管理页：QML 宿主 + 表单状态 + 动作薄壳。"""

    # 插件装载后由 QML 冒烟测试与主窗口按此标记识别「纯 QML 页」
    _qml_page = True

    def __init__(self, project_service, parent=None):
        super().__init__('VersionInterface', parent)
        from ..services.version_service import VersionService

        self.version_service = VersionService(project_service)
        self._is_exporting = False
        self._ctl = VersionController(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._bridge = VersionBridge(self)
        self._theme = ThemeBridge(self)
        qml_file = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "qml", "VersionPage.qml")
        self._host = QmlHost(qml_file, self._bridge, parent=self,
                             object_name="VersionQmlView", tokens=self._theme)
        if not self._host.load_ok:
            raise RuntimeError(self._host.load_error or "QML 加载失败")
        layout.addWidget(self._host, 1)

    def _qml_refresh(self):
        return self._bridge.reload()

    def _qml_export_progress(self, value):
        """导出进度：父类在有 QWidget 进度框时才填框，QML 版走这里。"""
        bridge = getattr(self, "_bridge", None)
        if bridge is not None:
            bridge._set_percent(value)

    def _qml_notify(self, kind, title, message=""):
        """QML 版提示：写进页面状态条，不弹 InfoBar。"""
        bridge = getattr(self, "_bridge", None)
        if bridge is None:
            return
        text = ("%s：%s" % (title, message)) if message else title
        bridge._finish_export(text, kind == "success")

    def _form_project_name(self):
        return self._bridge.currentProject

    def _form_state(self):
        bridge = self._bridge
        try:
            ratios = tuple(float(x or 0) for x in bridge._ratios)
        except Exception:  # noqa: BLE001
            ratios = (0.0, 0.0, 0.0)
        aug = bridge._aug
        params = bridge._aug_params
        preprocessing = {
            "resize": dict(params.get("resize") or AUG_DEFAULTS["resize"]) if aug["resize"] else None,
            "auto_orient": bool(aug["auto_orient"]),
        }
        try:
            selected = self.version_service.example_selector.get_selected_examples()
        except Exception:  # noqa: BLE001
            selected = []
        example_count = int((params.get("examples") or AUG_DEFAULTS["examples"]).get("Count", 3))
        if selected:
            example_cfg = {"Selected": list(selected), "Count": example_count}
        elif aug["examples"]:
            example_cfg = dict(params.get("examples") or AUG_DEFAULTS["examples"])
        else:
            example_cfg = None
        augmentations = {
            "hsv": dict(params.get("hsv") or {}) if aug["hsv"] else None,
            "rotate": dict(params.get("rotate") or {}) if aug["rotate"] else None,
            "flip": bool(aug["flip"]),
            "blur": dict(params.get("blur") or {}) if aug["blur"] else None,
            "copypaste": dict(params.get("copypaste") or {}) if aug["copypaste"] else None,
            "example_copypaste": example_cfg,
        }
        return {
            "use_manual_split": bool(bridge._manual_split),
            "ratios": ratios,
            "export_format": bridge._format,
            "export_task_index": bridge._task_index,
            "export_unannotated": bool(bridge._unannotated),
            "preprocessing": preprocessing,
            "augmentations": augmentations,
        }

    def _qml_status(self, text):
        """只写状态行（删除、示例等非导出提示用，不碰进度条）。"""
        bridge = getattr(self, "_bridge", None)
        if bridge is not None:
            bridge.showMessage(text)

    # ── 生命周期与插件回调 ──
    def showEvent(self, event):
        super().showEvent(event)
        self._bridge.reload()

    def refresh_project_list(self):
        """收到 projects_changed 时调这里：确保当前项目已加载并重建页面数据。"""
        self._ctl.refresh_project_list()
        return self._qml_refresh()

    # ── 动作（动作库按类 MRO 扫描，薄壳必须留在本类）──
    @action("version.generate_version", description="基于当前项目数据生成一个标注版本。\n- 按照配置的导出格式和划分方式导出标注\n- 生成过程可能需要一些时间\n- 生成完成后版本列表会自动刷新", category="版本管理", scope="ui")
    def generate_version(self):
        return self._ctl.generate_version()

    @action("version.export_finished", description="版本导出完成后的处理。\n- 无参数\n- 内部回调，通常在 generate_version 完成后自动触发", category="版本管理")
    @Slot(dict)
    def on_export_finished(self, res):
        return self._ctl.on_export_finished(res)

    @action("version.export_error", description="版本导出失败后的处理。\n- 无参数\n- 内部回调，通常在 generate_version 失败时自动触发", category="版本管理")
    @Slot(str)
    def on_export_error(self, error_msg):
        return self._ctl.on_export_error(error_msg)

    @action("version.open_version", description="在系统资源管理器中打开指定版本的文件夹。\n- version_name: 版本名称\n- 方便用户查看导出的文件", category="版本管理", params={"version_name": "str"}, scope="ui")
    def open_version(self, version_name):
        return self._ctl.open_version(version_name)

    @action("version.delete_version_ui", description="删除指定的版本及其所有导出文件（UI 包装）。\n- version_name: 要删除的版本名称\n- 弹出确认对话框，操作不可恢复", category="版本管理", params={"version_name": "str"}, scope="ui")
    def delete_version_ui(self, version_name):
        result = self._ctl.delete_version(version_name)
        if result is not None:
            self._qml_refresh()
        return result

    @action("version.refresh_versions", description="刷新当前项目的版本列表。\n- 无参数\n- 从磁盘重新扫描已导出的版本", category="版本管理", scope="ui")
    def refresh_versions(self):
        return self._qml_refresh()

    @action("version.update_stats", description="更新当前项目的标注统计信息。\n- 无参数\n- 统计内容包括图片数、版本数、类别数\n- 更新后页面数据会重建", category="版本管理")
    def update_stats(self):
        return self._qml_refresh()

    @action("version.split_mode_changed", description="切换数据集划分模式。\n- state: 复选框状态，未勾选=随机划分\n- 影响版本生成时的数据集划分方式", category="版本管理", params={"state": "int"})
    def on_split_mode_changed(self, state):
        manual = int(state) == Qt.CheckState.Unchecked.value
        self._bridge.setManualSplit(manual)

    @action("version.export_format_changed", description="切换版本导出的标注格式。\n- index: 格式下拉序号\n- 专用格式会连带切换到对应任务类型", category="版本管理", params={"index": "int"})
    def on_export_format_changed(self, index):
        formats = self._bridge._formats()
        try:
            idx = int(index)
        except (TypeError, ValueError):
            return
        name = formats[idx] if 0 <= idx < len(formats) else ""
        if not name:
            return
        self._bridge.setFormat(name)
        # 通用格式（labelme/coco/voc）不绑定任务，只有专用格式才反查并切换
        from core.service.export_dispatcher import export_dispatcher
        if not export_dispatcher.is_universal_format(name):
            task_id = export_dispatcher.task_for_format(name)
            ids = export_task_ids()
            if task_id and task_id in ids:
                self._bridge.setTask(ids.index(task_id))

    def set_example_sets_ui(self, example_names=None):
        """示例选择写回（QML 对话框确认后调用），无对应 action。"""
        result = self._ctl.set_example_sets(example_names)
        self._bridge.formChanged.emit()
        return result
