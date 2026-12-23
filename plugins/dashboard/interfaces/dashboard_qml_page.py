# SPDX-License-Identifier: MIT
"""项目大厅的 QML 页面。

外观、列表与交互全部由 plugins/dashboard/qml/DashboardPage.qml 渲染；
数据经 DashboardBridge 读，动作经 bridge 转给本页，业务在
dashboard_actions.DashboardController 里。动作元数据（@action）必须留在
本类上：动作库按类的 MRO 扫描，放到 controller 里会注册不到。
"""

import os

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QVBoxLayout

from core.common.action_registry import action
from core.common.widgets.base import Interface
from core.qml_support import DictListModel, QmlHost, ThemeBridge

from ..services.dashboard_service import DashboardService
from .dashboard_actions import DashboardController


class _ProjectsModel(DictListModel):
    """项目卡片列表：QML 只读这七个角色。"""

    _roles = {
        Qt.ItemDataRole.UserRole + 1: "name",
        Qt.ItemDataRole.UserRole + 2: "displayName",
        Qt.ItemDataRole.UserRole + 3: "dirName",
        Qt.ItemDataRole.UserRole + 4: "taskText",
        Qt.ItemDataRole.UserRole + 5: "taskKind",
        Qt.ItemDataRole.UserRole + 6: "imageText",
        Qt.ItemDataRole.UserRole + 7: "dateText",
    }


class DashboardBridge(QObject):
    """QML 与项目服务之间的唯一通路：只做读列表 + 转发到页面方法。"""

    changed = Signal()
    statusChanged = Signal()

    def __init__(self, page):
        super().__init__(page)
        self._page = page
        self._model = _ProjectsModel(self)
        self._status = "就绪"
        self._filter = ""
        self.refresh()

    # ── QML 绑定 ──
    projects = Property(QObject, lambda self: self._model, notify=changed)
    projectCount = Property(int, lambda self: len(self._model.rows()), notify=changed)
    isEmpty = Property(bool, lambda self: not self._model.rows(), notify=changed)
    statusText = Property(str, lambda self: self._status, notify=statusChanged)
    summaryText = Property(str, lambda self: self._summary(), notify=changed)

    def _summary(self):
        rows = self._model.rows()
        if self._filter:
            return "%d 个项目 · 已筛选「%s」" % (len(rows), self._filter)
        return "%d 个项目" % len(rows)

    def _set_status(self, text):
        text = str(text or "")
        if text != self._status:
            self._status = text
            self.statusChanged.emit()

    # ── 数据 ──
    def _row_of(self, info):
        from core.service.project_service import TASK_TYPE_DISPLAY, normalize_task_type
        name = str(info.get("name", "") or "")
        display = str(info.get("display_name") or name)
        task = normalize_task_type(info.get("task_type", "det"))
        created = str(info.get("created_at", "") or "")[:10]
        try:
            images = int(info.get("image_count", 0) or 0)
        except Exception:  # noqa: BLE001
            images = 0
        return {
            "name": name,
            "displayName": display,
            "dirName": "" if display == name else name,
            "taskText": TASK_TYPE_DISPLAY.get(task) or task or "-",
            "taskKind": task,
            "imageText": "%d 张图片" % images,
            "dateText": created or "—",
        }

    def _matches(self, row):
        if not self._filter:
            return True
        hay = " ".join([row["name"], row["displayName"], row["taskText"]]).lower()
        return self._filter in hay

    def _rebuild(self):
        try:
            infos = self._page.dashboard_service.get_all_projects() or []
        except Exception as exc:  # noqa: BLE001
            print("[DashboardQML] 读取项目列表失败: %s" % exc)
            infos = []
        rows = [self._row_of(info) for info in infos]
        rows = [row for row in rows if self._matches(row)]
        self._model.set_rows(rows)
        self.changed.emit()
        if not infos:
            self._set_status("还没有项目，点右上角「创建项目」开始")
        else:
            self._set_status("已加载 %d 个项目" % len(rows))

    @Slot()
    def refresh(self):
        self._rebuild()

    @Slot(str)
    def setFilter(self, text):
        self._filter = str(text or "").strip().lower()
        self._rebuild()

    # ── 动作（转发给页面，界面细节不变）──
    @Slot(str)
    def openProject(self, name):
        try:
            self._page._on_card_clicked(str(name or ""))
            self._set_status("进入项目：%s" % name)
        except Exception as exc:  # noqa: BLE001
            self._set_status("进入项目失败：%s" % exc)

    @Slot(str)
    def importImages(self, name):
        try:
            self._page.import_images(str(name or ""))
        except Exception as exc:  # noqa: BLE001
            self._set_status("导入失败：%s" % exc)
        self.refresh()

    @Slot(str)
    def deleteProject(self, name):
        try:
            self._page.delete_project(str(name or ""))
        except Exception as exc:  # noqa: BLE001
            self._set_status("删除失败：%s" % exc)
        self.refresh()

    @Slot(str)
    def renameProject(self, name):
        try:
            self._page.rename_project_ui(str(name or ""))
        except Exception as exc:  # noqa: BLE001
            self._set_status("重命名失败：%s" % exc)
        self.refresh()

    @Slot()
    def createProject(self):
        try:
            self._page.show_create_dialog()
        except Exception as exc:  # noqa: BLE001
            self._set_status("创建失败：%s" % exc)
        self.refresh()


class DashboardQmlPage(Interface):
    """项目大厅：动作元数据在本类，业务在 DashboardController。"""

    _qml_page = True
    project_selected = Signal(str)

    def __init__(self, project_service, parent=None):
        super().__init__('DashboardInterface', parent)
        self.project_service = project_service
        self.dashboard_service = DashboardService(project_service)

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)

        self._ctl = DashboardController(self)
        self._bridge = DashboardBridge(self)
        self._theme = ThemeBridge(self)
        qml_file = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "qml", "DashboardPage.qml")
        self._host = QmlHost(qml_file, self._bridge, parent=self,
                             object_name="DashboardQmlView", tokens=self._theme)
        if not self._host.load_ok:
            raise RuntimeError(self._host.load_error or "QML 加载失败")
        self.layout.addWidget(self._host, 1)

    # ── 菜单 ──
    def get_menubar_config(self):
        """项目大厅的菜单；动作实现都在 controller 里。"""
        return [
            {
                'title': '文件(&F)',
                'actions': [
                    ('创建项目', self.show_create_dialog),
                    None,  # 分隔符
                    ('导入图片', self._ctl.menu_import_images),
                ]
            },
            {
                'title': '录制(&R)',
                'actions': [
                    ('开始录制', self._ctl.start_recording),
                    ('停止录制', self._ctl.stop_recording),
                ]
            },
            {
                'title': '视图(&V)',
                'actions': [
                    ('刷新项目列表', self.refresh_projects),
                ]
            }
        ]

    # ── 动作（动作库按 MRO 扫描本类，薄壳必须留在这里）──
    @action("project.refresh_projects", description="刷新当前显示的项目列表。\n- 无参数\n- 从数据库/配置重新加载所有项目\n- 刷新后更新项目卡片显示", category="项目", scope="ui")
    def refresh_projects(self):
        """刷新 QML 模型里的项目列表。"""
        try:
            self._bridge.refresh()
        except Exception as exc:  # noqa: BLE001
            print("[DashboardQML] 刷新项目列表失败: %s" % exc)
            return "错误: 刷新项目列表失败: %s" % exc
        count = self._bridge.projectCount
        if not count:
            return "错误: 没有找到项目"
        return "已刷新 %d 个项目" % count

    @action("nav.click_project_card", description="点击指定项目的卡片以进入该项目。\n- project_name: 项目名称\n- project_index: 项目索引（从0开始），与 project_name 二选一\n- 进入项目后会切换到标注界面", category="导航", params={"project_name": "str", "project_index": "int"})
    def _on_card_clicked(self, project_name: str = "", project_index: int = -1):
        return self._ctl.on_card_clicked(project_name, project_index)

    @action("project.delete_project", description="删除指定的项目及其所有数据。\n- project_name: 要删除的项目名称\n- skip_confirm: 是否跳过确认对话框（默认 false）\n- 谨慎使用，删除不可恢复", category="项目", params={"project_name": "str", "skip_confirm": "bool"}, scope="ui")
    def delete_project(self, project_name: str = "", skip_confirm: bool = False):
        return self._ctl.delete_project(project_name, skip_confirm)

    @action("project.import_images", background=True, description="从指定目录导入图片到项目中。\n- project_name: 目标项目名称\n- source_dir: 图片源目录路径\n- 导入的图片会自动复制到项目目录", category="项目", params={"project_name": "str", "source_dir": "str"}, scope="ui")
    def import_images(self, project_name: str = "", source_dir: str = ""):
        return self._ctl.import_images(project_name, source_dir)

    @action("project.create_project", description="创建一个新的标注项目。\n- project_name: 项目名称\n- task_type: 任务类型 id，可用值由任务注册表提供\n- 创建后自动切换到新项目", category="项目", params={"project_name": "str", "task_type": "str"}, scope="ui")
    def show_create_dialog(self, project_name: str = "", task_type: str = ""):
        return self._ctl.show_create_dialog(project_name, task_type)

    def rename_project_ui(self, project_name: str = "", new_name: str = ""):
        """重命名入口（不注册 action：agent 直接用 project.rename_project）。"""
        return self._ctl.rename_project_ui(project_name, new_name)

    @Slot(dict, str)
    def on_import_finished(self, res, project_name):
        self._ctl.on_import_finished(res, project_name)

    @Slot(str)
    def on_import_error(self, error_msg):
        self._ctl.on_import_error(error_msg)

    # ── 生命周期 ──
    def closeEvent(self, event):
        self._ctl.shutdown()
        super().closeEvent(event)
