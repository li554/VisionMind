# SPDX-License-Identifier: MIT
"""图像质检页的 QML 页面。

外观、列表与交互全部由 plugins/quality/qml/QualityPage.qml 渲染；数据经
QualityBridge 读，动作经 bridge 转给本页，扫描线程与文件对话框在
quality_actions.QualityController 里。@action 必须留在本类（动作库按 MRO 扫描）。
"""

import os

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QVBoxLayout

from core.common.action_registry import action
from core.common.widgets.base import Interface
from core.qml_support import DictListModel, QmlHost, ThemeBridge

from ..services.quality_service import QualityService
from .quality_actions import ISSUE_TEXT, VERDICT_TEXT, QualityController

FILTERS = [("all", "全部"), ("fail", "不合格"), ("warn", "警告"), ("pass", "合格")]


class _ItemsModel(DictListModel):
    """质检结果列表：QML 只读这些角色。"""

    _roles = {
        Qt.ItemDataRole.UserRole + 1: "name",
        Qt.ItemDataRole.UserRole + 2: "metrics",
        Qt.ItemDataRole.UserRole + 3: "issuesText",
        Qt.ItemDataRole.UserRole + 4: "scoreText",
        Qt.ItemDataRole.UserRole + 5: "verdict",
        Qt.ItemDataRole.UserRole + 6: "verdictText",
    }


class QualityBridge(QObject):
    """QML 与质检服务之间的唯一通路：读项目、读阈值、转发扫描/单图检查。"""

    changed = Signal()
    statusChanged = Signal()

    def __init__(self, page):
        super().__init__(page)
        self._page = page
        self._model = _ItemsModel(self)
        self._rows = []
        self._projects = []
        self._current = ""
        self._summary = {}
        self._status = "尚未扫描。点击「扫描项目」开始质检。"
        self._busy = False
        self._progress = 0
        self._filter = "all"
        self.reload()

    # QML 绑定：项目
    projects = Property("QVariantList", lambda self: list(self._projects), notify=changed)
    currentProject = Property(str, lambda self: self._current, notify=changed)
    hasProject = Property(bool, lambda self: bool(self._current or self._live_current()),
                         notify=changed)

    # 统计
    statScanned = Property(int, lambda self: int(self._summary.get("scanned", 0) or 0), notify=changed)
    statPass = Property(int, lambda self: int(self._summary.get("pass", 0) or 0), notify=changed)
    statWarn = Property(int, lambda self: int(self._summary.get("warn", 0) or 0), notify=changed)
    statFail = Property(int, lambda self: int(self._summary.get("fail", 0) or 0), notify=changed)
    avgScore = Property(str, lambda self: self._avg_text(), notify=changed)
    summaryText = Property(str, lambda self: self._summary_text(), notify=changed)
    thresholdText = Property(str, lambda self: self._threshold_text(), notify=changed)

    # 结果列表
    items = Property(QObject, lambda self: self._model, notify=changed)
    itemCount = Property(int, lambda self: len(self._rows), notify=changed)
    shownCount = Property(int, lambda self: len(self._model.rows()), notify=changed)
    isEmpty = Property(bool, lambda self: not self._model.rows(), notify=changed)

    # 筛选
    filterNames = Property("QVariantList",
                           lambda self: [label for _key, label in FILTERS], notify=changed)
    filterIndex = Property(int, lambda self: self._filter_index(), notify=changed)

    # 状态
    statusText = Property(str, lambda self: self._status, notify=statusChanged)
    busy = Property(bool, lambda self: self._busy, notify=statusChanged)
    progress = Property(int, lambda self: self._progress, notify=statusChanged)

    # ── 读服务 ───────────────────────────────────────────
    def _threshold_text(self):
        try:
            t = self._page.quality_service.get_thresholds()
        except Exception:  # noqa: BLE001
            return ""
        return "模糊阈值 %.0f · 亮度 %.0f-%.0f · 最小 %s×%s" % (
            t.get("blur_threshold", 0), t.get("brightness_min", 0),
            t.get("brightness_max", 0), t.get("min_width", 0), t.get("min_height", 0))

    def _live_current(self):
        """实时向服务要当前项目名。

        为什么不在构造时只取一次：页面 bridge 可能比项目就绪更早建成
        （测试与「先开窗口、后加载项目」都是这个顺序），只读快照会让
        状态行永远停在「还没有选择项目」。
        """
        try:
            return self._page.quality_service.current_project_name() or ""
        except Exception:  # noqa: BLE001
            return ""

    def _summary_text(self):
        if not (self._current or self._live_current()):
            return "还没有选择项目"
        if not self._summary:
            return "尚未扫描"
        scanned = int(self._summary.get("scanned", 0) or 0)
        total = int(self._summary.get("total", 0) or 0)
        truncated = "（已达单次上限）" if self._summary.get("truncated") else ""
        return "已扫描 %d/%d 张%s" % (scanned, total, truncated)

    def _avg_text(self):
        if not self._summary:
            return "-"
        return str(self._summary.get("avg_score", "-"))

    def _filter_index(self):
        keys = [key for key, _label in FILTERS]
        return keys.index(self._filter) if self._filter in keys else 0

    # ── 数据刷新 ─────────────────────────────────────────
    def reload(self):
        try:
            projects = self._page.quality_service.service.get_all_projects() or []
        except Exception:  # noqa: BLE001
            projects = []
        self._projects = [p.get("name", "") for p in projects if p.get("name")]
        try:
            current = self._page.quality_service.current_project_name() or ""
        except Exception:  # noqa: BLE001
            current = ""
        if current and current not in self._projects:
            self._projects.append(current)
        self._current = current
        self._apply_filter()
        self.changed.emit()
        return "%d 个项目" % len(self._projects)

    def _apply_filter(self):
        if self._filter == "all":
            rows = list(self._rows)
        else:
            rows = [r for r in self._rows if r.get("verdict") == self._filter]
        self._model.set_rows(rows)

    def _row_from_item(self, item):
        issues = item.get("issues") or []
        return {
            "name": item.get("name", ""),
            "metrics": "%s×%s · 清晰度 %s · 亮度 %s" % (
                item.get("width", 0), item.get("height", 0),
                item.get("laplacian_var", 0), item.get("brightness", 0)),
            "issuesText": "、".join(ISSUE_TEXT.get(i, i) for i in issues) or "无问题",
            "scoreText": str(item.get("score", 0)),
            "verdict": item.get("verdict", "warn"),
            "verdictText": VERDICT_TEXT.get(item.get("verdict"), str(item.get("verdict", ""))),
        }

    def applyReport(self, report):
        report = report or {}
        if report.get("status") != "success":
            self._set_status_only(report.get("message", "扫描失败"))
            self._busy = False
            self.statusChanged.emit()
            return
        self._summary = report.get("summary", {}) or {}
        self._rows = [self._row_from_item(i) for i in report.get("items", [])]
        self._apply_filter()
        scanned = self._summary.get("scanned", 0)
        total = self._summary.get("total", 0)
        self._set_status_only("扫描 %s/%s 张，平均分 %s" % (
            scanned, total, self._summary.get("avg_score", "-")))
        self._busy = False
        self._progress = 100
        self.changed.emit()
        self.statusChanged.emit()

    def addSingle(self, result):
        result = result or {}
        row = self._row_from_item(result)
        self._rows.insert(0, row)
        self._apply_filter()
        self.changed.emit()
        self._set_status_only("%s：%s（%s），%s" % (
            row["name"], row["scoreText"], row["verdictText"], row["issuesText"]))

    def _set_status_only(self, text):
        self._status = text
        self.statusChanged.emit()

    # ── 由页面调用的钩子 ─────────────────────────────────
    @Slot(bool)
    def setBusy(self, busy):
        self._busy = bool(busy)
        if self._busy:
            self._progress = 0
        self.statusChanged.emit()

    @Slot(int)
    def setProgress(self, value):
        value = int(value)
        if abs(value - self._progress) >= 3 or value >= 100:
            self._progress = value
            self.statusChanged.emit()

    @Slot(str)
    def setStatus(self, text):
        self._set_status_only(text or "")

    # ── QML 槽 ───────────────────────────────────────────
    @Slot(int)
    def selectProject(self, index):
        if 0 <= index < len(self._projects):
            name = self._projects[index]
        else:
            name = ""
        self._select_name(name)

    @Slot(str)
    def selectProjectName(self, name):
        self._select_name(name or "")

    def _select_name(self, name):
        self._current = name
        self._summary = {}
        self._rows = []
        self._apply_filter()
        self._set_status_only("尚未扫描。点击「扫描项目」开始质检。" if name
                              else "还没有选择项目")
        self.changed.emit()

    @Slot(int)
    def setFilter(self, index):
        keys = [key for key, _label in FILTERS]
        if 0 <= index < len(keys):
            self._filter = keys[index]
            self._apply_filter()
            self.changed.emit()

    @Slot()
    def scan(self):
        if self._busy:
            return
        self._set_status_only("正在扫描…")
        self.setBusy(True)
        try:
            self._page.scan_project_ui()
        except Exception as exc:  # noqa: BLE001
            self.setBusy(False)
            self._set_status_only("扫描出错：%s" % exc)

    @Slot()
    def checkImage(self):
        if self._busy:
            return
        try:
            self._page.check_image_ui()
        except Exception as exc:  # noqa: BLE001
            self._set_status_only("检查出错：%s" % exc)


class QualityQmlPage(Interface):
    """图像质检页：@action 在本类，业务在 QualityController。"""

    _qml_page = True

    def __init__(self, project_service=None, parent=None):
        super().__init__('QualityInterface', parent)
        self.quality_service = QualityService(project_service)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._ctl = QualityController(self)
        self._bridge = QualityBridge(self)
        self._theme = ThemeBridge(self)
        qml_file = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "qml", "QualityPage.qml")
        self._host = QmlHost(qml_file, self._bridge, parent=self,
                             object_name="QualityQmlView", tokens=self._theme)
        if not self._host.load_ok:
            raise RuntimeError(self._host.load_error or "QML 加载失败")
        layout.addWidget(self._host, 1)

    # ── 动作（动作库按 MRO 扫描本类）──
    @action(
        "quality.refresh_projects",
        description="刷新图像质检界面的项目下拉列表。",
        category="图像质检",
        scope="ui",
    )
    def refresh_project_list(self):
        return self._ctl.refresh_project_list()

    # ── 供插件与 bridge 调用 ──
    def set_project(self, project_info):
        """由 plugin.py 在 project.project_selected 时调用。"""
        return self._ctl.set_project(project_info)

    def on_scan_completed(self, report):
        """由 plugin.py 订阅 quality.scan_completed 后调用。"""
        self._ctl.on_scan_completed(report)

    def scan_project_ui(self, project_name="", only="all", limit=0):
        return self._ctl.scan_project_ui(project_name, only, limit)

    def check_image_ui(self, image_path=""):
        return self._ctl.check_image_ui(image_path)

    # ── 界面耦合钩子（controller 通过它们回写 QML）──
    def _qml_refresh(self):
        return self._bridge.reload()

    def _form_project_name(self):
        return self._bridge.currentProject

    def _set_status(self, text):
        self._bridge.setStatus(text)

    def _notify(self, kind, title, text):
        self._bridge.setStatus(("%s：%s" % (title, text)) if text else title)

    # ── 生命周期 ──
    def showEvent(self, event):
        super().showEvent(event)
        self._bridge.reload()

    def closeEvent(self, event):
        self._ctl.shutdown()
        super().closeEvent(event)
