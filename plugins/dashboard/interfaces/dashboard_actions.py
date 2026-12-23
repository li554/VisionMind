# SPDX-License-Identifier: MIT
"""项目大厅的动作层：项目操作、导入线程、对话框与提示。

界面（plugins/dashboard/qml/DashboardPage.qml）与页面类（DashboardQmlPage）
都不碰服务层：QML 调 DashboardBridge，bridge 转给页面，页面把业务交给这里的
DashboardController。本模块不建任何卡片控件，只做「调服务 → 提示 → 刷新」，
因此不需要继承任何界面基类。
"""

import logging
import os
import traceback

from PySide6.QtCore import QObject, QThread, Signal, Slot
from PySide6.QtWidgets import QDialog, QFileDialog

from core.common.thread_guard import default_keeper
from core.common.widgets.base import ProgressDialog
from core.common.widgets.qml_confirm_dialog import ask
from core.common.widgets.qml_form_dialog import QmlFormDialog
from core.common.widgets.toast import show as show_toast
from core.lifecycle.shutdown_coordinator import register_drainable


def _annotatable_tasks():
    """可新建项目的任务类型：一律来自任务注册表，插件贡献的任务自动出现。"""
    from core.common.task_registry import task_registry as _tr
    rows = [t for t in _tr.all() if getattr(t, "annotatable", True)]
    if not rows:
        task = _tr.get(_tr.default_task_id())
        if task is not None:
            rows = [task]
    return rows


class DatasetImportWorker(QObject):
    """把「识别数据集结构 + 规范化导入」放到子线程，避免界面卡死。"""

    progress = Signal(int)
    stage = Signal(str)  # 进度条上的阶段文字：扫描/转换/已识别类别/写配置
    finished = Signal(dict, str)  # result dict and project_name
    error = Signal(str)

    def __init__(self, service, source_dir, project_name, output_root):
        super().__init__()
        self.service = service
        self.source_dir = source_dir
        self.project_name = project_name
        self.output_root = output_root

    def run(self):
        try:
            res = self.service.import_and_normalize(
                self.source_dir,
                project_name=self.project_name,
                output_root=self.output_root,
                force=True,
                progress_callback=self.progress.emit,
                stage_callback=self.stage.emit,
            )
            self.finished.emit(res, self.project_name)
        except Exception as e:  # noqa: BLE001
            # 绝不能因为 DEBUG 打开就把异常抛回 Qt 事件循环：那会让导入线程带着
            # 未处理异常结束，界面既没有结果也没有错误提示（表现为「点了没反应」）。
            logging.exception("[DatasetImport] 导入失败")
            self.error.emit(str(e) or e.__class__.__name__)



class DashboardController(QObject):
    """项目大厅的业务入口：页面把同名方法转发到这里。"""

    def __init__(self, page, parent=None):
        super().__init__(parent or page)
        self.page = page
        self.progress_dialog = None
        self.import_thread = None
        self.import_worker = None
        # 导入线程的强引用交给 keeper：QThread 只是线程句柄，运行中被 GC 析构
        # 会直接 fail-fast（0xC0000409 / 堆损坏 0xC0000374），没有任何 Python
        # 异常可抓，用户看到的就是「毫无提示地闪退」。
        self._keeper = default_keeper()
        register_drainable("dashboard.import", self)

    # ── 基础设施 ──
    @property
    def service(self):
        return self.page.dashboard_service

    def _toast(self, level, title, content=""):
        """轻量提示；控件已销毁时静默，不把异常抛给动作调用方。"""
        try:
            show_toast(self.page, title, content, level=level)
        except Exception:  # noqa: BLE001
            pass

    def _join_import_thread(self):
        """等导入线程真正退出再改界面状态，避免线程还在跑就重建列表。

        只有 wait() 确认退出才允许丢引用；超时由 keeper 继续持有。绝不能无条件
        置 None：QThread 是句柄，运行中被 GC 析构会直接崩掉进程（2026-11-28）。
        """
        if self.import_thread is not None:
            self._keeper.retire(self.import_thread, 5000)
            self.import_thread = None
            self.import_worker = None
        if self.progress_dialog is not None:
            self.progress_dialog.close()
            self.progress_dialog = None

    def drain(self, timeout_ms: int = 5000) -> bool:
        """关闭 / 插件卸载时排空导入线程（ShutdownCoordinator 契约）。"""
        self._join_import_thread()
        return self._keeper.drain_all(timeout_ms)

    def refresh(self):
        try:
            self.page.refresh_projects()
        except Exception as exc:  # noqa: BLE001
            print("[Dashboard] 刷新项目列表失败: %s" % exc)

    # ── 进入项目 ──
    def on_card_clicked(self, project_name="", project_index=-1):
        """点卡片进入项目：发出 project_selected，由插件切到标注界面。"""
        try:
            if not project_name and project_index < 0:
                return "错误: 请提供 project_name 或有效的 project_index"
            if not project_name and project_index >= 0:
                projects = [p['name'] for p in self.service.get_all_projects()]
                if project_index < len(projects):
                    project_name = projects[project_index]
                else:
                    return "错误: project_index %d 超出范围（共 %d 个项目）" % (
                        project_index, len(projects))
            if self.import_thread is not None:
                self._toast("warning", "导入进行中", "请等待图片导入完成后再进入项目")
                return
            print("[Dashboard] Project card clicked: %s" % project_name)
            self.page.project_selected.emit(project_name)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return "错误: 点击项目卡片失败: %s" % exc

    # ── 导入图片 ──
    def import_images(self, project_name="", source_dir=""):
        """导入图片到项目：选目录 → 确认 → 子线程跑 import_and_normalize。"""
        if not project_name:
            return "错误: 项目名称不能为空"
        # 并发守卫：重复点击会覆盖 self.import_thread，旧线程的引用一旦归零，
        # GC 就会析构一个仍在运行的 QThread —— 这是 2026-11-28 闪退的直接触发点。
        if self.import_thread is not None and self.import_thread.isRunning():
            self._toast("warning", "导入进行中", "请等待当前导入完成")
            return "提示: 已有导入任务在运行"

        if source_dir:
            dir_path = source_dir
        else:
            dir_path = QFileDialog.getExistingDirectory(self.page, "选择导入目录", "")
            if not dir_path:
                return

        project_info = self.service.load_project(project_name)
        if not project_info:
            self._toast("error", "错误", "无法加载项目信息")
            return
        project_path = project_info['path']

        if not ask(self.page, '导入数据',
                   "将 '%s' 导入并解析到项目 '%s'？\n"
                   "系统会自动识别数据集结构（YOLO/LabelMe/普通目录）并完成规范化导入。"
                   % (os.path.basename(dir_path), project_name),
                   ok_text='开始导入'):
            return

        self.progress_dialog = ProgressDialog(
            "正在导入数据...", "请稍候，正在解析并拷贝图片...", self.page)
        self.progress_dialog.show()

        self.import_thread = self._keeper.track(QThread(self.page))
        self.import_thread.setObjectName("dashboard-import")
        self.import_worker = DatasetImportWorker(
            self.service, dir_path, project_name, os.path.dirname(project_path))
        self.import_worker.moveToThread(self.import_thread)

        self.import_thread.started.connect(self.import_worker.run)
        self.import_worker.progress.connect(self.progress_dialog.setValue)
        # 阶段文字让万级数据集导入有可见进展：类别是边导入边长出来的，
        # 只靠百分比会让人以为卡住（VOC2012 17125 张约需数分钟）。
        self.import_worker.stage.connect(self.progress_dialog.setLabelText)
        self.import_worker.finished.connect(self.on_import_finished)
        self.import_worker.error.connect(self.on_import_error)
        # 不在这里连 quit()：等 finished/error 里收尾，确保线程真结束后再改界面
        self.import_thread.start()

    @Slot(dict, str)
    def on_import_finished(self, res, project_name):
        self._join_import_thread()
        status = res.get('status')
        if status in ('success', 'exists'):
            if status == 'success':
                self._toast("success", "导入成功", res.get('message', ''))
            else:
                self._toast("info", "提示", res.get('message', ''))
            try:
                self.service.update_project_info(
                    project_name,
                    {"image_count": self.service.get_image_count(project_name)})
            except Exception as exc:  # noqa: BLE001
                print("[Dashboard] 更新图片数量失败: %s" % exc)
            self.refresh()
        else:
            self._toast("error", "导入失败", res.get('message', ''))

    @Slot(str)
    def on_import_error(self, error_msg):
        self._join_import_thread()
        self._toast("error", "导入出错", error_msg)

    # ── 删除 ──
    def delete_project(self, project_name="", skip_confirm=False):
        if not project_name:
            return "错误: 项目名称不能为空"
        if not skip_confirm:
            if not ask(self.page, '删除项目',
                       "删除项目 '%s' 后，所有图片和标注都将被删除，不可撤销。" % project_name,
                       ok_text='确定删除', danger=True):
                return

        if self.service.delete_project(project_name):
            self._toast("success", "删除成功", "项目 %s 已删除" % project_name)
            parent = self.page.parent()
            if parent and hasattr(parent, "on_project_deleted"):
                parent.on_project_deleted(project_name)
            self.refresh()
        else:
            self._toast("error", "删除失败", "无法删除项目文件夹")

    # ── 重命名 ──
    def rename_project_ui(self, project_name="", new_name=""):
        """重命名界面入口：new_name 留空时弹输入框，校验与落盘在 service 层。"""
        if not project_name:
            return {"status": "error", "message": "项目名称不能为空"}

        current_display = ""
        for p in self.service.get_all_projects():
            if p.get('name') == project_name:
                current_display = p.get('display_name') or project_name
                break
        if not current_display:
            return {"status": "error", "message": "项目不存在: %s" % project_name}

        if not new_name:
            new_name = self._prompt_display_name(current_display)
            if new_name is None:
                return {"status": "cancelled", "message": "已取消重命名"}

        res = self.service.rename_project(project_name, new_name)
        if res.get("status") == "success":
            if res.get("changed"):
                self._toast("success", "重命名成功", res.get("message", ""))
            else:
                self._toast("info", "提示", res.get("message", ""))
        else:
            self._toast("error", "重命名失败", res.get("message", ""))
        return res

    def _prompt_display_name(self, current_display):
        """弹出显示名输入对话框；取消时返回 None。"""
        dialog = QmlFormDialog(
            "重命名项目",
            [{"key": "name", "label": "显示名称", "value": current_display,
              "placeholder": "请输入新的项目名称", "required": True}],
            parent=self.page,
            desc="仅修改显示名，项目目录、图片与标注保持不变。",
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return str(dialog.values().get("name", "")).strip()

    # ── 新建项目 ──
    def show_create_dialog(self, project_name="", task_type=""):
        """创建新项目：有参数时直接创建，无参数时弹对话框。"""
        from core.common.task_registry import task_registry
        if project_name or task_type:
            if not project_name:
                return "错误: 项目名称不能为空"
            if not task_type:
                return "错误: 任务类型不能为空"
            task_id = task_registry.canonical(task_type)
            if task_registry.get(task_id) is None:
                names = "、".join("%s(%s)" % (t.id, t.name) for t in _annotatable_tasks())
                return "错误: 无效的任务类型 '%s'，可选值: %s" % (task_type, names)
            res = self.service.create_project(project_name, task_id)
            if res['status'] == 'success':
                self._toast("success", "创建成功", "项目 %s 已就绪" % project_name)
                self.refresh()
            else:
                self._toast("error", "创建失败", res['message'])
            return

        # 下拉项逐个来自任务注册表：插件注册的任务无需改代码就会出现
        tasks = _annotatable_tasks()
        labels = [t.name for t in tasks]
        task_ids = [t.id for t in tasks]
        default_id = task_registry.default_task_id()
        default_label = (labels[task_ids.index(default_id)] if default_id in task_ids
                         else (labels[0] if labels else ""))
        fields = [{"key": "name", "label": "项目名称", "required": True,
                   "placeholder": "例如: Defect_Detection_2024"}]
        if labels:
            fields.append({"key": "task", "label": "任务类型", "kind": "combo",
                           "options": labels, "value": default_label})
        dialog = QmlFormDialog(
            "新建项目",
            fields,
            parent=self.page,
            desc="创建后自动切换到这个项目，导入图片即可开始标注。",
            ok_text="立即创建",
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        data = dialog.values()
        name = str(data.get("name", "")).strip()
        if not name:
            return
        label = str(data.get("task") or "")
        task_id = task_ids[labels.index(label)] if label in labels else default_id
        res = self.service.create_project(name, task_id)
        if res['status'] == 'success':
            self._toast("success", "创建成功", "项目 %s 已就绪" % name)
            self.refresh()
        else:
            self._toast("error", "创建失败", res['message'])

    # ── 菜单动作 ──
    def menu_import_images(self):
        """菜单「导入图片」：先选项目，再走 import_images。"""
        projects = self.service.get_all_projects()
        if not projects:
            self._toast("warning", "提示", "请先创建项目")
            return
        names = [p['name'] for p in projects]
        dialog = QmlFormDialog(
            "导入图片",
            [{"key": "project", "label": "选择项目", "kind": "combo",
              "options": names, "value": names[0]}],
            parent=self.page,
            desc="图片会复制到项目目录，原图保持不变。",
            ok_text="选择目录…",
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name = str(dialog.values().get("project", "")).strip()
        if name:
            self.import_images(name)

    def start_recording(self):
        """菜单「开始录制」：录到内存，停止时再选保存位置。"""
        from core.common.action_recorder import ActionRecorder
        recorder = ActionRecorder.instance()
        if recorder.is_recording:
            self._toast("warning", "录制", "已经在录制中")
            return
        recorder.start(scenario_name="录制流程")
        recorder.record_raw_step({
            "action": "switch_to",
            "params": {"target": "dashboard"},
            "comment": "切换到项目大厅"
        })
        self._toast("info", "录制", "开始录制")

    def stop_recording(self):
        """菜单「停止录制」：把录到的步骤存成场景文件。"""
        project_service = getattr(self.page, "project_service", None)
        if project_service is None:
            from core.service.project_service import ProjectService
            project_service = ProjectService()
            self.page.project_service = project_service
        result = project_service.stop_recording()
        if not result.get("success"):
            self._toast("warning", "录制", result.get("error", "当前未在录制"))
            return
        scenario = result.get("scenario", {})
        step_count = result.get("step_count", 0)
        if step_count == 0:
            self._toast("info", "录制", "录制已停止，无操作记录")
            return

        from datetime import datetime

        from core.common.action_recorder import ActionRecorder
        default_name = "recording_%s.json" % datetime.now().strftime('%Y%m%d_%H%M%S')
        scenarios_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "test_scenarios")
        os.makedirs(scenarios_dir, exist_ok=True)
        default_path = os.path.join(scenarios_dir, default_name)
        file_path, _ = QFileDialog.getSaveFileName(
            self.page, "保存录制流程", default_path, "JSON文件 (*.json)")
        if not file_path:
            self._toast("info", "录制", "录制已停止，共 %d 步（未保存）" % step_count)
            return
        recorder = ActionRecorder.instance()
        recorder.save_to_file(file_path, scenario)
        self._toast("success", "录制已保存",
                    "共 %d 步，已保存到 %s" % (step_count, os.path.basename(file_path)))

    def shutdown(self):
        """退出前收尾：等导入线程退出，避免线程还在跑时控件被销毁。"""
        try:
            self._join_import_thread()
        except Exception:  # noqa: BLE001
            pass
