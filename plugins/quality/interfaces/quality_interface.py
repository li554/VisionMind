# SPDX-License-Identifier: AGPL-3.0-or-later
"""QualityInterface — 图像质检界面与 UI 包装 action。

分层约定：
- 真正的计算在 QualityService（scope="agent"）；
- 本文件只负责收集界面参数、后台线程调度、刷新列表和 InfoBar；
- 数据变化通过 quality.scan_completed 事件驱动刷新。
"""

from PySide6.QtCore import QObject, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    CaptionLabel,
    ComboBox,
    FluentIcon,
    InfoBar,
    ListWidget,
    PrimaryPushButton,
    ProgressBar,
    PushButton,
    StrongBodyLabel,
)

from core.common.action_registry import action
from core.common.custom_card import SolidCardWidget as CardWidget
from core.common.widgets.base import Interface

from ..services.quality_service import QualityService

VERDICT_TEXT = {"pass": "合格", "warn": "警告", "fail": "不合格"}
VERDICT_COLOR = {"pass": "#10b981", "warn": "#f59e0b", "fail": "#ef4444"}
ISSUE_TEXT = {
    "blur": "模糊",
    "dark": "欠曝",
    "bright": "过曝",
    "low_resolution": "分辨率不足",
    "unreadable": "无法读取",
}


class QualityScanWorker(QObject):
    """在子线程里执行扫描，避免阻塞主线程。"""

    progress = Signal(int)
    finished = Signal(dict)
    error = Signal(str)

    def __init__(self, service, project_name, only="all", limit=0):
        super().__init__()
        self.service = service
        self.project_name = project_name
        self.only = only
        self.limit = limit

    @Slot()
    def run(self):
        try:
            report = self.service.scan_project(
                self.project_name,
                self.only,
                self.limit,
                progress_callback=self.progress.emit,
            )
            self.finished.emit(report)
        except Exception as exc:  # 防御：worker 内异常不能让线程悬空
            self.error.emit(str(exc))


class QualityItemWidget(QWidget):
    """扫描结果列表项。"""

    def __init__(self, item, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(12)

        icon = CaptionLabel("IMG")
        icon.setFixedWidth(34)
        layout.addWidget(icon)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        text_layout.addWidget(StrongBodyLabel(item.get("name", "")))

        metrics = (
            f"{item.get('width', 0)}×{item.get('height', 0)}  |  "
            f"清晰度 {item.get('laplacian_var', 0)}  |  "
            f"亮度 {item.get('brightness', 0)}"
        )
        text_layout.addWidget(CaptionLabel(metrics))
        layout.addLayout(text_layout, 1)

        issues = item.get("issues") or []
        issue_text = "、".join(ISSUE_TEXT.get(i, i) for i in issues) or "无问题"
        issue_label = CaptionLabel(issue_text)
        issue_label.setStyleSheet("color: #8a8a8a;")
        layout.addWidget(issue_label)

        verdict = item.get("verdict", "warn")
        verdict_label = StrongBodyLabel(f"{item.get('score', 0)}  {VERDICT_TEXT.get(verdict, verdict)}")
        verdict_label.setStyleSheet(f"color: {VERDICT_COLOR.get(verdict, '#8a8a8a')};")
        verdict_label.setFixedWidth(90)
        verdict_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(verdict_label)


class QualityInterface(Interface):
    def __init__(self, project_service=None, parent=None):
        super().__init__("QualityInterface", parent)
        self.quality_service = QualityService(project_service)
        self._thread = None
        self._worker = None
        self._busy = False
        self._ui_scan = False
        self._last_report = None
        self._init_ui()

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 15, 30, 30)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.addWidget(StrongBodyLabel("图像质检"))
        header.addStretch()

        header.addWidget(CaptionLabel("项目:"))
        self.project_combo = ComboBox()
        self.project_combo.setMinimumWidth(200)
        self.project_combo.currentIndexChanged.connect(self._on_project_combo_changed)
        header.addWidget(self.project_combo)

        self.scan_btn = PrimaryPushButton(FluentIcon.SEARCH, "扫描项目")
        self.scan_btn.clicked.connect(lambda: self.scan_project_ui())
        header.addWidget(self.scan_btn)

        self.check_btn = PushButton(FluentIcon.PHOTO, "检查单张图片")
        self.check_btn.clicked.connect(lambda: self.check_image_ui())
        header.addWidget(self.check_btn)
        layout.addLayout(header)

        # 统计卡片
        self.stats_card = CardWidget()
        self.stats_card.setFixedHeight(80)
        stats_layout = QHBoxLayout(self.stats_card)
        stats_layout.setContentsMargins(20, 10, 20, 10)
        stats_layout.setSpacing(30)
        self.stat_total = self._add_stat(stats_layout, "已扫描", "0")
        self.stat_pass = self._add_stat(stats_layout, "合格", "0")
        self.stat_warn = self._add_stat(stats_layout, "警告", "0")
        self.stat_fail = self._add_stat(stats_layout, "不合格", "0")
        stats_layout.addStretch()
        self.threshold_label = CaptionLabel("")
        stats_layout.addWidget(self.threshold_label)
        layout.addWidget(self.stats_card)

        self.progress = ProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.hide()
        layout.addWidget(self.progress)

        self.result_list = ListWidget()
        self.result_list.setObjectName("QualityResultList")
        layout.addWidget(self.result_list, 1)

        self.status_label = CaptionLabel("尚未扫描。点击“扫描项目”开始质检。")
        layout.addWidget(self.status_label)

    def _add_stat(self, layout, title, value):
        box = QVBoxLayout()
        box.setSpacing(2)
        value_label = StrongBodyLabel(value)
        box.addWidget(value_label, 0, Qt.AlignmentFlag.AlignCenter)
        box.addWidget(CaptionLabel(title), 0, Qt.AlignmentFlag.AlignCenter)
        layout.addLayout(box)
        return value_label

    # ------------------------------------------------------------------
    # 项目与展示
    # ------------------------------------------------------------------

    @action(
        "quality.refresh_projects",
        description="刷新图像质检界面的项目下拉列表。",
        category="图像质检",
        scope="ui",
    )
    def refresh_project_list(self):
        projects = self.quality_service.service.get_all_projects()
        current = self.quality_service.current_project_name()
        self.project_combo.blockSignals(True)
        self.project_combo.clear()
        for project in projects:
            self.project_combo.addItem(project.get("name", ""))
        index = self.project_combo.findText(current)
        if index >= 0:
            self.project_combo.setCurrentIndex(index)
        else:
            self.project_combo.setCurrentIndex(-1)
        self.project_combo.blockSignals(False)
        self._update_threshold_text()

    def set_project(self, project_info):
        """由 plugin.py 在 project.project_selected 时调用。"""
        if not project_info:
            return
        name = project_info.get("name", "")
        if not name:
            return
        index = self.project_combo.findText(name)
        if index < 0:
            self.project_combo.addItem(name)
            index = self.project_combo.findText(name)
        self.project_combo.blockSignals(True)
        self.project_combo.setCurrentIndex(index)
        self.project_combo.blockSignals(False)
        self._clear_results()
        self._update_threshold_text()

    def _on_project_combo_changed(self, _index):
        self._clear_results()
        self._update_threshold_text()

    def _update_threshold_text(self):
        thresholds = self.quality_service.get_thresholds()
        self.threshold_label.setText(
            f"模糊阈值 {thresholds['blur_threshold']:.0f}  |  "
            f"亮度 {thresholds['brightness_min']:.0f}-{thresholds['brightness_max']:.0f}  |  "
            f"最小 {thresholds['min_width']}×{thresholds['min_height']}"
        )

    def _clear_results(self):
        self.result_list.clear()
        self.stat_total.setText("0")
        self.stat_pass.setText("0")
        self.stat_warn.setText("0")
        self.stat_fail.setText("0")
        self.status_label.setText("尚未扫描。点击“扫描项目”开始质检。")

    def _set_busy(self, busy):
        self._busy = busy
        self.scan_btn.setEnabled(not busy)
        self.check_btn.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setValue(0)

    @Slot(dict)
    def on_scan_completed(self, report):
        """由 plugin.py 订阅 quality.scan_completed 后调用（事件驱动刷新）。"""
        self._last_report = report
        if report.get("status") != "success":
            self.status_label.setText(report.get("message", "扫描失败"))
            return

        summary = report.get("summary", {})
        self.stat_total.setText(str(summary.get("scanned", 0)))
        self.stat_pass.setText(str(summary.get("pass", 0)))
        self.stat_warn.setText(str(summary.get("warn", 0)))
        self.stat_fail.setText(str(summary.get("fail", 0)))

        self.result_list.clear()
        for item in report.get("items", []):
            list_item = QListWidgetItem(self.result_list)
            widget = QualityItemWidget(item)
            list_item.setSizeHint(widget.sizeHint())
            self.result_list.addItem(list_item)
            self.result_list.setItemWidget(list_item, widget)

        truncated = "（已达单次扫描上限）" if summary.get("truncated") else ""
        self.status_label.setText(
            f"扫描 {summary.get('scanned', 0)}/{summary.get('total', 0)} 张{truncated}，"
            f"平均分 {summary.get('avg_score', 0)}"
        )
        self._update_threshold_text()

    # ------------------------------------------------------------------
    # UI 包装 actions
    # ------------------------------------------------------------------

    @action(
        "quality.scan_project_ui",
        description=(
            "UI 包装：在后台线程扫描项目图片并刷新质检列表。\n"
            "- project_name：项目名；留空读取界面下拉框\n"
            "- only：all/fail/warn/pass\n"
            "- limit：最多扫描张数，0=配置上限"
        ),
        category="图像质检",
        params={
            "project_name": {"type": "str"},
            "only": {
                "type": "str",
                "enum": ["all", "fail", "warn", "pass"],
            },
            "limit": {"type": "int"},
        },
        scope="ui",
    )
    def scan_project_ui(self, project_name="", only="all", limit=0):
        if self._busy:
            return {"status": "error", "message": "扫描进行中，请稍候"}
        name = (project_name or self.project_combo.currentText()).strip()
        if not name:
            InfoBar.warning("无法扫描", "请先在项目大厅选择项目", parent=self)
            return {"status": "error", "message": "缺少 project_name"}

        self._ui_scan = True
        self._set_busy(True)
        self.status_label.setText("正在扫描...")

        self._thread = QThread()
        self._worker = QualityScanWorker(
            self.quality_service, name, only=only, limit=limit)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self.progress.setValue)
        self._worker.finished.connect(self._on_scan_finished)
        self._worker.error.connect(self._on_scan_error)
        self._worker.finished.connect(self._thread.quit)
        self._worker.error.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.finished.connect(self._on_thread_finished)
        self._thread.start()
        return {"status": "started", "project_name": name}

    @Slot(dict)
    def _on_scan_finished(self, report):
        self._set_busy(False)
        if report.get("status") != "success":
            InfoBar.error("扫描失败", report.get("message", "未知错误"), parent=self)
            return
        if self._ui_scan:
            summary = report.get("summary", {})
            InfoBar.success(
                "扫描完成",
                f"合格 {summary.get('pass', 0)} / 警告 {summary.get('warn', 0)} / "
                f"不合格 {summary.get('fail', 0)}",
                parent=self,
            )
        self._ui_scan = False

    @Slot(str)
    def _on_scan_error(self, message):
        self._set_busy(False)
        self._ui_scan = False
        InfoBar.error("扫描出错", message, parent=self)

    @Slot()
    def _on_thread_finished(self):
        self._thread = None
        self._worker = None

    @action(
        "quality.check_image_ui",
        description=(
            "UI 包装：检查单张图片质量。\n"
            "- image_path：图片路径；留空弹出文件选择对话框"
        ),
        category="图像质检",
        params={"image_path": {"type": "str"}},
        scope="ui",
    )
    def check_image_ui(self, image_path=""):
        if not image_path:
            image_path, _ = QFileDialog.getOpenFileName(
                self, "选择图片", "", "图片 (*.png *.jpg *.jpeg *.bmp *.webp)")
            if not image_path:
                return {"status": "error", "message": "已取消"}

        result = self.quality_service.check_image(image_path)
        if result.get("status") != "success":
            InfoBar.error("质检失败", result.get("message", "未知错误"), parent=self)
            return result

        issues = "、".join(
            ISSUE_TEXT.get(issue, issue) for issue in result.get("issues", [])) or "无问题"
        text = (
            f"{result.get('name')} 得分 {result.get('score')}"
            f"（{VERDICT_TEXT.get(result.get('verdict'), result.get('verdict'))}），{issues}"
        )
        if result.get("verdict") == "pass":
            InfoBar.success("质检通过", text, parent=self)
        else:
            InfoBar.warning("质检提醒", text, parent=self)
        return result

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_project_list()
        self._update_threshold_text()
