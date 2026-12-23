# SPDX-License-Identifier: MIT
"""自动化测试页的「内置测试」数据模型与任务控制。

界面进程只负责展示和调度：真正的测试全部由 run_builtin_suite.py 启动独立子进程执行。
协调器用 QProcess 读取事件行（不阻塞 GUI 线程），取消通过 cancel.flag 请求执行器清理
子进程树，超时仍未结束才强制 taskkill /T。不在此文件导入或执行任何测试模块。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from PySide6.QtCore import (
    Property, QAbstractListModel, QModelIndex, QObject, QProcess,
    QProcessEnvironment, QTimer, Qt, Signal, Slot,
)

from core.common.app_paths import resource_root, test_outputs_dir

EVENT_PREFIX = "@@BUILTIN_SUITE@@ "

STATUS_LABELS = {
    "pending": "待运行",
    "queued": "排队中",
    "running": "运行中",
    "passed": "通过",
    "failed": "失败",
    "error": "异常",
    "timeout": "超时",
    "cancelled": "已取消",
    "skipped": "跳过",
}


class SuiteCaseModel(QAbstractListModel):
    """清单行 + 本次运行状态。角色变化用 dataChanged，不要求切换页签刷新。"""

    IdRole = Qt.UserRole + 1
    TitleRole = Qt.UserRole + 2
    KindLabelRole = Qt.UserRole + 3
    ModeLabelRole = Qt.UserRole + 4
    DescriptionRole = Qt.UserRole + 5
    DetailRole = Qt.UserRole + 6
    StatusRole = Qt.UserRole + 7
    StatusLabelRole = Qt.UserRole + 8
    ElapsedRole = Qt.UserRole + 9
    ErrorRole = Qt.UserRole + 10
    LogPathRole = Qt.UserRole + 11
    CheckedRole = Qt.UserRole + 12
    CompatibleRole = Qt.UserRole + 13
    DefaultRole = Qt.UserRole + 14
    ReasonRole = Qt.UserRole + 15
    RequiresRole = Qt.UserRole + 16
    ModeRole = Qt.UserRole + 17
    KindRole = Qt.UserRole + 18

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict] = []
        self._mode = "backend"

    def roleNames(self):
        return {
            self.IdRole: b"caseId",
            self.TitleRole: b"title",
            self.KindLabelRole: b"kindLabel",
            self.ModeLabelRole: b"modeLabel",
            self.DescriptionRole: b"description",
            self.DetailRole: b"detail",
            self.StatusRole: b"status",
            self.StatusLabelRole: b"statusLabel",
            self.ElapsedRole: b"elapsed",
            self.ErrorRole: b"error",
            self.LogPathRole: b"logPath",
            self.CheckedRole: b"checked",
            self.CompatibleRole: b"compatible",
            self.DefaultRole: b"defaultChecked",
            self.ReasonRole: b"reason",
            self.RequiresRole: b"requires",
            self.ModeRole: b"mode",
            self.KindRole: b"kind",
        }

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        if role == self.IdRole:
            return row.get("id", "")
        if role == self.TitleRole:
            return row.get("title", "")
        if role == self.KindLabelRole:
            return row.get("kindLabel", "")
        if role == self.ModeLabelRole:
            return row.get("modeLabel", "")
        if role == self.DescriptionRole:
            return row.get("description", "")
        if role == self.DetailRole:
            return row.get("detail", "")
        if role == self.StatusRole:
            return row.get("status", "pending")
        if role == self.StatusLabelRole:
            return STATUS_LABELS.get(row.get("status", "pending"), row.get("status", ""))
        if role == self.ElapsedRole:
            return int(row.get("elapsed", 0) or 0)
        if role == self.ErrorRole:
            return row.get("error", "")
        if role == self.LogPathRole:
            return row.get("log_path", "")
        if role == self.CheckedRole:
            return bool(row.get("checked", False))
        if role == self.CompatibleRole:
            return bool(row.get("compatible", False))
        if role == self.DefaultRole:
            return bool(row.get("default", False))
        if role == self.ReasonRole:
            return row.get("reason", "")
        if role == self.RequiresRole:
            return "、".join(row.get("requires", []) or [])
        if role == self.ModeRole:
            return row.get("mode", "")
        if role == self.KindRole:
            return row.get("kind", "")
        return None

    def rows(self):
        return list(self._rows)

    def row(self, index: int):
        if 0 <= index < len(self._rows):
            return dict(self._rows[index])
        return {}

    def _all_roles(self):
        return list(self.roleNames().keys())

    def _index_of(self, case_id: str) -> int:
        for i, row in enumerate(self._rows):
            if row.get("id") == case_id:
                return i
        return -1

    def set_mode(self, mode: str):
        self._mode = mode
        self.beginResetModel()
        for row in self._rows:
            row["compatible"] = row.get("mode") == mode
            row["checked"] = bool(row.get("compatible") and row.get("default"))
            # 切换方式后旧运行结果不属于当前组合；保留正在运行的禁止切换，故此处重置安全。
            row["status"] = "pending"
            row["elapsed"] = 0
            row["error"] = ""
            row["log_path"] = ""
        # 当前执行方式可用的测试排在最前，其余保留在尾部灰显说明为何不可用。
        self._rows.sort(key=lambda row: (not row.get("compatible"), row.get("kind", ""), row.get("title", "")))
        self.endResetModel()

    def set_checked(self, index: int, checked: bool):
        if not (0 <= index < len(self._rows)):
            return
        row = self._rows[index]
        if not row.get("compatible") and checked:
            return
        checked = bool(checked)
        if bool(row.get("checked")) == checked:
            return
        row["checked"] = checked
        idx = self.index(index, 0)
        self.dataChanged.emit(idx, idx, [self.CheckedRole])

    def set_all_checked(self, checked: bool):
        checked = bool(checked)
        for i, row in enumerate(self._rows):
            value = bool(checked and row.get("compatible"))
            if bool(row.get("checked")) != value:
                row["checked"] = value
                idx = self.index(i, 0)
                self.dataChanged.emit(idx, idx, [self.CheckedRole])

    def queue_selected(self):
        for i, row in enumerate(self._rows):
            if row.get("checked") and row.get("compatible"):
                row["status"] = "queued"
                row["elapsed"] = 0
                row["error"] = ""
                row["log_path"] = ""
                idx = self.index(i, 0)
                self.dataChanged.emit(idx, idx, self._all_roles())

    def update_case(self, case_id: str, **fields):
        idx = self._index_of(case_id)
        if idx < 0:
            return
        self._rows[idx].update(fields)
        model_index = self.index(idx, 0)
        self.dataChanged.emit(model_index, model_index, self._all_roles())


class BuiltinSuiteController(QObject):
    """QML 经 testBridge.suite 访问的内置测试控制器。"""

    modeChanged = Signal()
    activeChanged = Signal()
    stateChanged = Signal()
    selectionChanged = Signal()
    logChanged = Signal()

    def __init__(self, interface=None, parent=None):
        super().__init__(parent)
        self._interface = interface
        self._root = Path(resource_root()).resolve()
        self._artifacts_dir = Path(test_outputs_dir()).resolve()
        self._runner = self._root / "tests" / "tools" / "run_builtin_suite.py"
        self._manifest_path = self._root / "tests" / "suite_manifest.py"
        self._manifest = None
        self._available = self._manifest_path.is_file() and self._runner.is_file()
        self._unavailable_reason = ""
        if not self._available:
            self._unavailable_reason = "当前发行内容未包含测试套件（tests/ 只保留在源码工作区）"
        self._model = SuiteCaseModel(self)
        self._modes = []
        self._mode = "backend"
        self._active = False
        self._running = False
        self._stopping = False
        self._proc = None
        self._buffer = b""
        self._stderr_tail = ""
        self._run_id = ""
        self._run_dir: Path | None = None
        self._report_path = ""
        self._cancel_file: Path | None = None
        self._total = 0
        self._done = 0
        self._counts = {}
        self._elapsed_ms = 0
        self._summary_status = ""
        self._local_error = ""
        self._finished_event = False
        self._selected_index = -1
        self._selected_log = ""
        self._selected_message = ""
        self._selected_log_path = ""
        self._load_catalog()
        if self._model.rowCount() > 0:
            self._select_index(0)

    # ── 加载清单（只读元数据，不导入测试文件）────────────────────────────
    def _load_catalog(self):
        if not self._available:
            self._modes = []
            return
        try:
            import importlib.util
            name = "_visionmind_suite_manifest_ui"
            spec = importlib.util.spec_from_file_location(name, str(self._manifest_path))
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            self._manifest = module
            self._modes = [dict(m) for m in module.MODES]
            cases = module.all_cases(self._root)
            if not any(c.get("mode") == self._mode for c in cases):
                self._mode = self._modes[0]["id"] if self._modes else "backend"
            self._model._rows = [dict(c) for c in cases]
            self._model.set_mode(self._mode)
        except Exception as exc:  # noqa: BLE001
            self._available = False
            self._unavailable_reason = "加载测试清单失败: %s" % exc
            self._modes = []
            self._model._rows = []

    # ── 属性 ────────────────────────────────────────────────────────────
    @Property(QObject, constant=True)
    def model(self):
        return self._model

    @Property("QVariantList", constant=True)
    def modes(self):
        return [dict(m) for m in self._modes]

    @Property(str, notify=modeChanged)
    def mode(self):
        return self._mode

    @Property(bool, constant=True)
    def available(self):
        return self._available

    @Property(str, constant=True)
    def unavailableReason(self):
        return self._unavailable_reason

    @Property(bool, notify=activeChanged)
    def active(self):
        return self._active

    @Property(bool, notify=stateChanged)
    def running(self):
        return self._running

    @Property(bool, notify=stateChanged)
    def stopping(self):
        return self._stopping

    @Property(str, notify=stateChanged)
    def summaryText(self):
        if not self._available:
            return "测试套件不可用"
        if self._local_error:
            return self._local_error
        if self._running:
            if self._stopping:
                return "正在停止… 已完成 %d/%d" % (self._done, self._total)
            return "运行中 %d/%d · 通过 %d · 失败 %d" % (
                self._done, self._total, self._counts.get("passed", 0),
                self._counts.get("failed", 0) + self._counts.get("error", 0)
                + self._counts.get("timeout", 0))
        if self._summary_status:
            if self._summary_status == "cancelled":
                prefix = "已停止"
            elif self._summary_status == "passed":
                prefix = "全部通过"
            else:
                prefix = "存在失败项"
            return "%s · 通过 %d · 失败 %d · 取消 %d · %.1fs" % (
                prefix, self._counts.get("passed", 0),
                self._counts.get("failed", 0) + self._counts.get("error", 0)
                + self._counts.get("timeout", 0),
                self._counts.get("cancelled", 0), self._elapsed_ms / 1000.0)
        compatible = [r for r in self._model._rows if r.get("compatible")]
        checked = sum(1 for r in compatible if r.get("checked"))
        return "就绪 · 可用 %d 项 · 已选 %d 项" % (len(compatible), checked)

    @Property(int, notify=selectionChanged)
    def selectedIndex(self):
        return self._selected_index

    @Property(str, notify=selectionChanged)
    def selectedTitle(self):
        return self._model.row(self._selected_index).get("title", "")

    @Property(str, notify=selectionChanged)
    def selectedDescription(self):
        return self._model.row(self._selected_index).get("description", "")

    @Property(str, notify=selectionChanged)
    def selectedDetail(self):
        return self._model.row(self._selected_index).get("detail", "")

    @Property(str, notify=logChanged)
    def selectedStatusLabel(self):
        row = self._model.row(self._selected_index)
        return STATUS_LABELS.get(row.get("status", "pending"), "待运行")

    @Property(str, notify=logChanged)
    def selectedMessage(self):
        return self._selected_message

    @Property(str, notify=logChanged)
    def selectedLog(self):
        if not self._selected_log:
            return "尚无日志；测试完成后会显示输出尾部。"
        return self._selected_log

    @Property(str, notify=logChanged)
    def selectedLogPath(self):
        return self._selected_log_path

    # ── QML 槽 ─────────────────────────────────────────────────────────
    @Slot(bool)
    def setActive(self, active):
        active = bool(active)
        if self._active == active:
            return
        self._active = active
        self.activeChanged.emit()

    @Slot(str)
    def setMode(self, mode):
        if self._running or not self._available:
            return
        ids = [m["id"] for m in self._modes]
        if mode not in ids or mode == self._mode:
            return
        self._mode = mode
        self._reset_run_summary()
        self._model.set_mode(mode)
        self._selected_index = 0
        self._selected_message = ""
        self._selected_log = ""
        self._selected_log_path = ""
        self._modeChanged_and_state()

    def _modeChanged_and_state(self):
        self.modeChanged.emit()
        self.stateChanged.emit()
        self._refresh_selection(log=False)

    @Slot(int, bool)
    def setChecked(self, index, checked):
        if self._running or not self._available:
            return
        self._model.set_checked(int(index), bool(checked))
        self._local_error = ""
        self.stateChanged.emit()

    @Slot(bool)
    def setAllChecked(self, checked):
        if self._running or not self._available:
            return
        self._model.set_all_checked(bool(checked))
        self._local_error = ""
        self.stateChanged.emit()

    @Slot(int)
    def selectCase(self, index):
        self._select_index(int(index))

    def _select_index(self, index):
        if index < 0 or index >= self._model.rowCount():
            return
        self._selected_index = index
        self._refresh_selection(log=True)

    def _refresh_selection(self, log: bool):
        _ = log  # 保留调用点语义：选中项变化时总是重读当前日志尾部，运行结束也立即刷新。
        row = self._model.row(self._selected_index)
        self._selected_message = row.get("error", "")
        self._selected_log_path = row.get("log_path", "")
        self._selected_log = self._read_log(self._selected_log_path) if self._selected_log_path else ""
        self.selectionChanged.emit()
        self.logChanged.emit()

    @staticmethod
    def _read_log(path: str, limit: int = 7000) -> str:
        try:
            raw = Path(path).read_bytes()
        except (OSError, ValueError):
            return ""
        text = raw[-limit:].decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        text = text.strip()
        if len(raw) > limit:
            text = "…（仅显示日志尾部）\n" + text
        return text

    @Slot()
    def refreshSelectedLog(self):
        row = self._model.row(self._selected_index)
        log_path = row.get("log_path", "") or self._selected_log_path
        if log_path:
            self._selected_log_path = log_path
            self._selected_log = self._read_log(log_path)
        self.logChanged.emit()

    # ── 运行与停止 ──────────────────────────────────────────────────────
    def _reset_run_summary(self):
        self._total = self._done = 0
        self._counts = {}
        self._elapsed_ms = 0
        self._summary_status = ""
        self._run_id = ""
        self._report_path = ""
        self._stderr_tail = ""
        self._local_error = ""
        self._finished_event = False

    @Slot()
    def startSelected(self):
        if not self._available or self._running:
            return
        ids = [r["id"] for r in self._model._rows
               if r.get("checked") and r.get("compatible")]
        if not ids:
            self._local_error = "当前执行方式没有勾选可用测试"
            self.stateChanged.emit()
            return
        self._local_error = ""
        self._summary_status = ""
        self._counts = {}
        self._done = 0
        self._total = len(ids)
        self._elapsed_ms = 0
        stamp = time.strftime("%Y%m%d_%H%M%S")
        self._run_id = "%s_%s_%d" % (stamp, self._mode, os.getpid())
        artifacts_root = Path(test_outputs_dir()).resolve()
        self._artifacts_dir = artifacts_root
        run_dir = artifacts_root / "suite_runs" / self._run_id
        suffix = 1
        while run_dir.exists():
            suffix += 1
            self._run_id = "%s_%s_%d_%d" % (stamp, self._mode, os.getpid(), suffix)
            run_dir = artifacts_root / "suite_runs" / self._run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        self._run_dir = run_dir
        self._cancel_file = run_dir / "cancel.flag"
        report_path = artifacts_root / "reports" / "suites" / (self._run_id + ".json")
        self._report_path = str(report_path)
        plan = {
            "run_id": self._run_id,
            "mode": self._mode,
            "ids": ids,
            "report": str(report_path),
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        plan_path = run_dir / "plan.json"
        plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        self._model.queue_selected()
        self._running = True
        self._stopping = False
        self._finished_event = False
        self._buffer = b""
        self._stderr_tail = ""
        proc = QProcess(self)
        proc.setProgram(sys.executable)
        proc.setArguments(["-u", str(self._runner), "--plan", str(plan_path)])
        proc.setWorkingDirectory(str(self._root))
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONUTF8", "1")
        proc.setProcessEnvironment(env)
        proc.readyReadStandardOutput.connect(self._on_stdout)
        proc.readyReadStandardError.connect(self._on_stderr)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_proc_error)
        self._proc = proc
        proc.start()
        self._refresh_selection(log=False)
        self.stateChanged.emit()

    @Slot()
    def stop(self):
        if not self._running or self._stopping:
            return
        self._stopping = True
        try:
            if self._cancel_file is not None:
                self._cancel_file.write_text("stop\n", encoding="utf-8")
        except OSError as exc:
            self._local_error = "写入停止标记失败: %s" % exc
        self.stateChanged.emit()
        QTimer.singleShot(2500, self._force_kill)

    def _force_kill(self):
        if not self._running:
            return
        proc = self._proc
        if proc is None or proc.state() == QProcess.ProcessState.NotRunning:
            return
        pid = int(proc.processId() or 0)
        if pid > 0:
            try:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        timeout=8, check=False,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                else:
                    os.kill(pid, 9)
            except Exception:
                pass
        if proc.state() != QProcess.ProcessState.NotRunning:
            proc.waitForFinished(800)

    def _on_stdout(self):
        proc = self.sender()
        if proc is not self._proc:
            return
        self._buffer += bytes(proc.readAllStandardOutput())
        while b"\n" in self._buffer:
            line, self._buffer = self._buffer.split(b"\n", 1)
            self._consume_line(line.decode("utf-8", errors="replace").strip())

    def _on_stderr(self):
        proc = self.sender()
        if proc is not self._proc:
            return
        chunk = bytes(proc.readAllStandardError()).decode("utf-8", errors="replace")
        self._stderr_tail = (self._stderr_tail + chunk)[-2000:]

    def _consume_line(self, line: str):
        if not line.startswith(EVENT_PREFIX):
            return
        try:
            record = json.loads(line[len(EVENT_PREFIX):])
        except ValueError:
            return
        self._handle_event(record)

    def _handle_event(self, record: dict):
        event = record.get("event")
        if event == "suite_start":
            self._total = int(record.get("total") or self._total)
            self._done = 0
            self._counts = {}
            self.stateChanged.emit()
        elif event == "case_start":
            cid = record.get("id", "")
            self._model.update_case(cid, status="running", elapsed=0, error="", log_path="")
            if self._selected_index >= 0 and self._model.row(self._selected_index).get("id") == cid:
                self._selected_message = ""
                self._selected_log = ""
                self._selected_log_path = ""
                self.logChanged.emit()
            self.stateChanged.emit()
        elif event == "case_done":
            status = record.get("status", "error")
            cid = record.get("id", "")
            self._model.update_case(
                cid, status=status, elapsed=int(record.get("elapsed_ms", 0) or 0),
                error=record.get("message", ""), log_path=record.get("log_path", ""),
            )
            self._done += 1
            self._counts[status] = self._counts.get(status, 0) + 1
            if self._selected_index >= 0 and self._model.row(self._selected_index).get("id") == cid:
                self._refresh_selection(log=True)
            self.stateChanged.emit()
        elif event == "suite_done":
            self._finished_event = True
            summary = record.get("summary", {}) or {}
            self._total = int(summary.get("total") or self._total)
            self._done = self._total
            self._counts = {k: int(summary.get(k, 0) or 0) for k in
                            ("passed", "failed", "error", "timeout", "cancelled", "skipped")}
            self._summary_status = summary.get("status", record.get("status", ""))
            self._elapsed_ms = int(record.get("elapsed_ms", self._elapsed_ms) or 0)
            self._report_path = record.get("report_path", self._report_path)
            self._running = False
            self._stopping = False
            self._local_error = ""
            self._refresh_selection(log=False)
            self.stateChanged.emit()
        elif event == "suite_error":
            self._local_error = "执行器错误: %s" % record.get("message", "未知错误")
            self._finished_event = True
            self._running = False
            self._stopping = False
            self._mark_unfinished_error(self._local_error)
            self.stateChanged.emit()

    def _mark_unfinished_error(self, message: str):
        for row in self._model._rows:
            if row.get("status") in ("queued", "running"):
                self._model.update_case(row["id"], status="error", error=message)
        self._refresh_selection(log=False)

    def _on_proc_error(self, error):
        proc = self.sender()
        if proc is not self._proc:
            return
        if error == QProcess.ProcessError.FailedToStart and self._running:
            self._local_error = "无法启动测试执行器: %s" % proc.errorString()
            self._running = False
            self._stopping = False
            self._finished_event = True
            self._mark_unfinished_error(self._local_error)
            self._proc = None
            try:
                proc.deleteLater()
            except Exception:
                pass
            self.stateChanged.emit()

    def _on_finished(self, exit_code, exit_status):
        proc = self.sender()
        if proc is not self._proc:
            return
        self._on_stdout()
        if self._buffer.strip():
            self._consume_line(self._buffer.decode("utf-8", errors="replace").strip())
            self._buffer = b""
        if not self._finished_event:
            if self._stopping:
                message = "已停止（执行器未发送完成事件）"
                self._mark_unfinished_error(message)
                # 标记为取消而不是异常
                for row in self._model._rows:
                    if row.get("status") == "error" and row.get("error") == message:
                        self._model.update_case(row["id"], status="cancelled")
                self._summary_status = "cancelled"
                self._counts = {"passed": self._counts.get("passed", 0),
                                "failed": self._counts.get("failed", 0),
                                "error": self._counts.get("error", 0),
                                "timeout": self._counts.get("timeout", 0),
                                "cancelled": sum(1 for r in self._model._rows if r.get("status") == "cancelled"),
                                "skipped": 0}
            else:
                tail = " ".join(self._stderr_tail.split())
                self._local_error = "测试执行器异常退出（退出码 %s）%s" % (
                    exit_code, ("：" + tail[-300:]) if tail else "")
                self._mark_unfinished_error(self._local_error)
                self._summary_status = "error"
        self._running = False
        self._stopping = False
        self._proc = None
        try:
            proc.deleteLater()
        except Exception:
            pass
        self._refresh_selection(log=True)
        self.stateChanged.emit()

    def shutdown(self):
        """页面卸载/退出时停止任务并等待子进程树结束。"""
        proc = self._proc
        active = proc is not None and proc.state() != QProcess.ProcessState.NotRunning
        if not self._running and not active:
            return
        self._stopping = True
        try:
            if self._cancel_file is not None:
                self._cancel_file.write_text("shutdown\n", encoding="utf-8")
        except OSError:
            pass
        if active and not proc.waitForFinished(1500):
            self._force_kill()


# 旧名称别名：让测试/集成方可以用更直观的 BuiltinSuiteBridge 引用同一控制器。
BuiltinSuiteBridge = BuiltinSuiteController
