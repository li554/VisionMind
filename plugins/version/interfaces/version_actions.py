# SPDX-License-Identifier: MIT
"""版本管理页的动作层：导出线程、示例选择、打开/删除版本、列表与统计刷新。

界面已由 plugins/version/qml/VersionPage.qml 渲染（QWidget 版
version_interface.py 已删除）。本模块不碰任何控件：提示与进度通过页面的
_qml_notify / _qml_export_progress 钩子写回状态行，确认框走
core.common.widgets.qml_confirm_dialog.ask。
"""

import os

from PySide6.QtCore import QObject, QThread, Signal

from core.common.widgets.example_selection_dialog import ExampleLibraryDialog
from core.common.widgets.qml_confirm_dialog import ask
from core.service.common_service import ExampleSelectionManager


def export_task_ids() -> list:
    """导出页可选任务 id：注册表里可标注的任务，顺序与下拉一致。"""
    from core.common.task_registry import task_registry
    rows = [t for t in task_registry.all() if getattr(t, "annotatable", True)]
    return [t.id for t in (rows or task_registry.all())]


def export_task_names() -> list:
    from core.common.task_registry import task_registry
    return [task_registry.display(tid) for tid in export_task_ids()]


def task_id_for_index(index) -> str:
    """下拉序号 → 任务 id（越界夹取；注册表为空时返回空串）。"""
    ids = export_task_ids()
    if not ids:
        return ""
    try:
        idx = int(index or 0)
    except (TypeError, ValueError):
        idx = 0
    return ids[max(0, min(len(ids) - 1, idx))]


class VersionExportWorker(QObject):
    progress = Signal(int)
    finished = Signal(dict)
    error = Signal(str)

    def __init__(self, service, config):
        super().__init__()
        self.service = service
        self.config = config

    def run(self):
        try:
            res = self.service.export_version_v2(
                self.config,
                progress_callback=self.progress.emit
            )
            self.finished.emit(res)
        except Exception as e:
            self.error.emit(str(e))


class DatasetSplitWorker(QObject):
    """按比例随机划分数据集（当前没有界面入口，留给服务层与回放调用）。"""

    progress = Signal(int)
    finished = Signal(dict)
    error = Signal(str)

    def __init__(self, service, project_name, split_ratios):
        super().__init__()
        self.service = service
        self.project_name = project_name
        self.split_ratios = split_ratios

    def run(self):
        try:
            res = self.service.random_split_dataset(
                self.project_name,
                self.split_ratios,
                progress_callback=self.progress.emit
            )
            self.finished.emit(res)
        except Exception as e:
            self.error.emit(str(e))


class VersionController(QObject):
    """版本页的业务入口：页面只保留 QML 宿主与表单状态，动作全部转到这里。"""

    def __init__(self, page, parent=None):
        super().__init__(parent or page)
        self.page = page
        self._export_thread = None
        self._export_worker = None
        # QML 版没有模态进度框，进度写进状态条；属性保留以兼容旧调用方
        self.progress_dialog = None

    # ── 服务与数据 ──
    @property
    def version_service(self):
        return self.page.version_service

    def load_project(self, name):
        if not name:
            return None
        try:
            return self.version_service.load_project(name)
        except Exception as exc:  # noqa: BLE001
            print("[VersionController] 加载项目失败: %s" % exc)
            return None

    def current_project_name(self) -> str:
        try:
            info = self.version_service.current_project or {}
        except Exception:  # noqa: BLE001
            info = {}
        return str(info.get("name", "") or "")

    def resolve_project_name(self) -> str:
        """当前项目名：优先已加载项目，其次设置里的 current_project_name。"""
        name = self.current_project_name()
        if name:
            return name
        try:
            from core.common.settings import settings
            return str(settings.get("current_project_name", "") or "")
        except Exception:  # noqa: BLE001
            return ""

    def list_projects(self) -> list:
        try:
            rows = self.version_service.get_all_projects() or []
        except Exception as exc:  # noqa: BLE001
            print("[VersionController] 读取项目列表失败: %s" % exc)
            rows = []
        return [str(p.get("name", "")) for p in rows if p.get("name")]

    def refresh_project_list(self) -> str:
        """确保当前项目已加载（QML 页用它响应 projects_changed）。"""
        name = self.resolve_project_name()
        if name and not self.current_project_name():
            self.load_project(name)
        return name

    def project_stats(self, project_name="") -> dict:
        """项目统计：图片数 / 版本数 / 类别数（原 QWidget 版三行统计）。"""
        name = project_name or self.current_project_name()
        project = self.load_project(name) if name else None
        project = project or {}
        categories = project.get("categories") or {}
        try:
            class_count = len(categories)
        except TypeError:
            class_count = 0
        return {
            "images": int(project.get("image_count", 0) or 0),
            "versions": int(project.get("version_count", 0) or 0),
            "classes": class_count,
        }

    # ── 打开 / 删除 / 示例 ──
    def open_version(self, version_name):
        project_name = self.current_project_name()
        if not project_name:
            return "错误: 没有加载项目"
        if not version_name:
            return "错误: 版本名称为空"
        try:
            path = self.version_service.get_version_path(project_name, version_name)
        except ValueError:
            return "错误: 非法的版本名称"
        if not os.path.isdir(path):
            return "错误: 版本文件夹不存在"
        os.startfile(path)
        return {"status": "success", "path": path}

    def delete_version(self, version_name):
        project_name = self.current_project_name()
        if not version_name:
            return "错误: 版本名称为空"
        if not project_name:
            return "错误: 没有加载项目"
        if not self.version_service.version_exists(project_name, version_name):
            return "错误: 版本不存在"
        if not ask(self.page, '确认删除',
                   '确定要删除版本 %s 吗？删除后将移入项目回收目录（可人工恢复）。' % version_name,
                   ok_text='确定删除', danger=True):
            return None
        try:
            if self.version_service.delete_version_folder(project_name, version_name):
                self._status("已删除版本 %s" % version_name)
                return {"status": "success"}
            self._status("删除失败：无法删除版本文件夹")
        except Exception as exc:  # noqa: BLE001
            self._status("删除失败：%s" % exc)
        return "错误: 删除失败"

    def selected_examples(self) -> list:
        try:
            return list(self.version_service.example_selector.get_selected_examples() or [])
        except Exception:  # noqa: BLE001
            return []

    def select_examples(self):
        """弹出示例库对话框，确认后写回 example_selector。"""
        project_name = self.resolve_project_name()
        example_sets = self.version_service.list_example_sets(project_name)
        if not example_sets:
            support_sets_dir = self.version_service.get_support_sets_dir(project_name)
            if not support_sets_dir:
                support_sets_dir = os.path.join(self.version_service.base_dir, "support_sets")
            if not os.path.exists(support_sets_dir):
                return "错误: 示例库为空"
            return "错误: 示例目录存在但未找到有效示例集"

        dialog = ExampleLibraryDialog(
            example_sets, self.page,
            title="选择 Copy-Paste 示例",
            selected_names=self.selected_examples()
        )
        if not dialog.exec_():
            return None
        return self.set_example_sets(dialog.get_selected_names())

    def set_example_sets(self, example_names=None):
        """写回示例选择（None/空列表表示清空）。"""
        project_name = self.resolve_project_name()
        if not example_names:
            self.version_service.example_selector.clear_selected_examples()
            return {"status": "success", "message": "已清空示例选择"}
        example_sets = self.version_service.list_example_sets(project_name)
        available_names = ExampleSelectionManager.get_available_names(example_sets)
        return self.version_service.example_selector.set_selected_examples(
            list(example_names), available_names)

    # ── 导出 ──
    def generate_version(self):
        """按页面表单状态生成版本；返回字符串表示前置校验失败。"""
        from core.common.project_settings import project_settings

        if not self.current_project_name():
            name = self.page._form_project_name()
            if name:
                self.load_project(name)
        if not self.current_project_name():
            self._notify("error", "请先在项目大厅选择一个项目")
            return "错误: 请先在项目大厅选择一个项目"

        state = self.page._form_state() or {}
        use_manual_split = bool(state.get("use_manual_split"))
        ratios = tuple(state.get("ratios") or (0.0, 0.0, 0.0))

        if not use_manual_split:
            if sum(ratios) != 1.0:
                self._notify("warning", "比例错误", "划分比例之和必须为 1.0")
                return "错误: 划分比例之和必须为 1.0"
            project_path = (self.version_service.current_project or {}).get('path', '')
            has_existing = False
            for split in ('train', 'val', 'test'):
                split_path = os.path.join(project_path, split)
                if os.path.exists(split_path) and os.listdir(split_path):
                    has_existing = True
                    break
            if has_existing:
                if not ask(self.page, '确认重新划分',
                           "检测到该项目已有手动划分的结果。如果继续随机划分，"
                           "系统将覆盖之前的划分关系。",
                           ok_text='覆盖并继续', danger=True):
                    return None

        export_config = {
            "project_name": (self.version_service.current_project or {}).get('name', ''),
            "use_manual_split": use_manual_split,
            "ratios": ratios if not use_manual_split else None,
            "preprocessing": dict(state.get("preprocessing") or {}),
            "augmentations": dict(state.get("augmentations") or {}),
            "roi_bbox": project_settings.get('roi'),
            "export_format": str(state.get("export_format") or ""),
            "export_task_type": (str(state.get("export_task_type") or "")
                                 or task_id_for_index(state.get("export_task_index"))),
            "export_unannotated": bool(state.get("export_unannotated")),
        }

        self.progress_dialog = None
        self.page._is_exporting = True
        self._export_thread = QThread()
        self._export_worker = VersionExportWorker(self.version_service, export_config)
        self._export_worker.moveToThread(self._export_thread)
        self._export_thread.started.connect(self._export_worker.run)
        self._export_worker.progress.connect(self._on_export_progress)
        self._export_worker.finished.connect(self.on_export_finished)
        self._export_worker.error.connect(self.on_export_error)
        self._export_worker.finished.connect(self._export_thread.quit)
        self._export_worker.error.connect(self._export_thread.quit)
        self._export_thread.finished.connect(self._export_worker.deleteLater)
        self._export_thread.finished.connect(self._export_thread.deleteLater)
        self._export_thread.start()
        return {"status": "started"}

    def _on_export_progress(self, value):
        try:
            self.page._qml_export_progress(int(value))
        except Exception:  # noqa: BLE001
            pass

    def on_export_finished(self, res):
        self.page._is_exporting = False
        res = res or {}
        if res.get('status') == 'success':
            self._notify("success", "导出成功", "已生成版本 %s" % res.get('version', ''))
        else:
            self._notify("error", "导出失败", res.get('message', '未知错误'))
        self._refresh()

    def on_export_error(self, error_msg):
        self.page._is_exporting = False
        self._notify("error", "导出出错", str(error_msg or ""))
        self._refresh()

    def _refresh(self):
        try:
            self.page._qml_refresh()
        except Exception:  # noqa: BLE001
            pass

    def _notify(self, kind, title, message=""):
        """导出类提示：交给页面写状态条（成功/失败会顺带复位进度）。"""
        try:
            self.page._qml_notify(kind, title, message)
        except Exception:  # noqa: BLE001
            print("[VersionController] %s %s %s" % (kind, title, message))

    def _status(self, text):
        """非导出提示：只写状态行。"""
        try:
            self.page._qml_status(text)
        except Exception:  # noqa: BLE001
            print("[VersionController] %s" % text)

    def shutdown(self):
        thread = self._export_thread
        if thread is not None and thread.isRunning():
            thread.quit()
            thread.wait(2000)
        self._export_thread = None
        self._export_worker = None
