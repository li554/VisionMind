# SPDX-License-Identifier: MIT
"""图像质检的动作层：扫描线程、单图检查与提示。

分层约定（与原 QWidget 版一致）：
- 真正的计算在 QualityService（scope="agent"）；
- 本模块只负责收集界面参数、后台线程调度、把结果推回界面；
- 数据变化通过 quality.scan_completed 事件驱动刷新。

界面（plugins/quality/qml/QualityPage.qml）与页面类（QualityQmlPage）都不碰
线程与文件对话框：QML 调 QualityBridge，bridge 转给页面，页面转给本模块。
"""

from PySide6.QtCore import QObject, QThread, Signal, Slot
from PySide6.QtWidgets import QFileDialog

from core.common.thread_guard import default_keeper
from core.lifecycle.shutdown_coordinator import register_drainable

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


class QualityController(QObject):
    """图像质检的业务入口：页面把同名方法转发到这里。"""

    def __init__(self, page, parent=None):
        super().__init__(parent or page)
        self.page = page
        self._thread = None
        self._worker = None
        self._busy = False
        self._ui_scan = False
        self.last_report = None
        # 扫描线程的强引用交给 keeper：QThread 运行中被 GC 析构会直接崩进程，
        # 且不留任何 Python 异常（用户看到的是「毫无提示地闪退」）。
        self._keeper = default_keeper()
        register_drainable("quality.scan", self)

    # ── 基础设施 ──
    @property
    def service(self):
        return self.page.quality_service

    @property
    def busy(self):
        return self._busy

    def _bridge(self):
        """bridge 可能比 controller 晚建（构造顺序）：用到时再取。"""
        return getattr(self.page, "_bridge", None)

    def _set_busy(self, busy):
        self._busy = bool(busy)
        bridge = self._bridge()
        if bridge is not None:
            try:
                bridge.setBusy(self._busy)
            except Exception:  # noqa: BLE001
                pass

    def _set_status(self, text):
        try:
            self.page._set_status(text)
        except Exception:  # noqa: BLE001
            pass

    def _notify(self, kind, title, text):
        try:
            self.page._notify(kind, title, text)
        except Exception:  # noqa: BLE001
            pass

    # ── 项目 ──
    def refresh_project_list(self):
        return self.page._qml_refresh()

    def set_project(self, project_info):
        """由 plugin.py 在 project.project_selected 时调用。"""
        if not project_info:
            return
        name = project_info.get("name", "")
        if not name:
            return
        bridge = self._bridge()
        if bridge is not None:
            bridge.selectProjectName(name)

    # ── 扫描 ──
    def scan_project_ui(self, project_name="", only="all", limit=0):
        if self._busy:
            return {"status": "error", "message": "扫描进行中，请稍候"}
        name = (project_name or self.page._form_project_name()).strip()
        if not name:
            self._notify("warning", "无法扫描", "请先在项目大厅选择项目")
            return {"status": "error", "message": "缺少 project_name"}

        self._ui_scan = True
        self._set_busy(True)
        self._set_status("正在扫描...")

        bridge = self._bridge()
        self._thread = self._keeper.track(QThread(self.page))
        self._thread.setObjectName("quality-scan")
        self._worker = QualityScanWorker(
            self.service, name, only=only, limit=limit)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        if bridge is not None:
            self._worker.progress.connect(bridge.setProgress)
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
            self._notify("error", "扫描失败", report.get("message", "未知错误"))
            return
        if self._ui_scan:
            summary = report.get("summary", {})
            self._notify(
                "success", "扫描完成",
                "合格 %s / 警告 %s / 不合格 %s" % (
                    summary.get('pass', 0), summary.get('warn', 0), summary.get('fail', 0)),
            )
        self._ui_scan = False

    @Slot(str)
    def _on_scan_error(self, message):
        self._set_busy(False)
        self._ui_scan = False
        self._notify("error", "扫描出错", message)

    @Slot()
    def _on_thread_finished(self):
        # 线程已结束：先从 keeper 摘掉再丢引用。顺序反了 keeper 会继续持有一个
        # 已 deleteLater 的句柄，drain_all 时摸到空壳。
        if self._thread is not None:
            self._keeper.untrack(self._thread)  # crash-scan: ignore finished 信号里线程已结束
        self._thread = None  # crash-scan: ignore 与下一行同属 finished 收尾
        self._worker = None

    def drain(self, timeout_ms: int = 5000) -> bool:
        """关闭 / 插件卸载时排空扫描线程（ShutdownCoordinator 契约）。"""
        thread = self._thread
        if thread is not None and thread.isRunning():
            thread.quit()
        return self._keeper.drain_all(timeout_ms)

    # ── 单图检查 ──
    def check_image_ui(self, image_path=""):
        if not image_path:
            image_path, _ = QFileDialog.getOpenFileName(
                self.page, "选择图片", "", "图片 (*.png *.jpg *.jpeg *.bmp *.webp)")
            if not image_path:
                return {"status": "error", "message": "已取消"}

        result = self.service.check_image(image_path)
        if result.get("status") != "success":
            self._notify("error", "质检失败", result.get("message", "未知错误"))
            return result

        bridge = self._bridge()
        if bridge is not None:
            bridge.addSingle(result)
            return result

        issues = "、".join(
            ISSUE_TEXT.get(issue, issue) for issue in result.get("issues", [])) or "无问题"
        text = "%s 得分 %s（%s），%s" % (
            result.get('name'), result.get('score'),
            VERDICT_TEXT.get(result.get('verdict'), result.get('verdict')), issues)
        if result.get("verdict") == "pass":
            self._notify("success", "质检通过", text)
        else:
            self._notify("warning", "质检提醒", text)
        return result

    # ── 事件驱动刷新 ──
    def on_scan_completed(self, report):
        """由 plugin.py 订阅 quality.scan_completed 后调用。"""
        self.last_report = report
        bridge = self._bridge()
        if bridge is not None:
            bridge.applyReport(report)

    def shutdown(self):
        """退出前收尾：等扫描线程退出，避免控件销毁后线程还在跑。"""
        thread = self._thread
        if thread is not None:
            try:
                thread.quit()
                thread.wait(3000)
            except Exception:  # noqa: BLE001
                pass
            self._thread = None
            self._worker = None
