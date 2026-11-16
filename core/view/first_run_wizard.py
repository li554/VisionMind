# SPDX-License-Identifier: AGPL-3.0-or-later
"""首启动向导（packaging-plan.md P5）

三步：环境摘要 → 推理来源 → 完成（配置落盘 + 跳转模型管理页）。

约定：
- 环境摘要优先读安装器写入的 env.json（快速路径）；缺失时才用
  env_probe 子进程后台补齐（P1，仅标准库、独立进程，不阻塞 UI）；
- 向导内不内置任何模型下载（§9：下载在模型管理页）；
- 推理来源默认「本地」；「云端」置灰为「云端·需连接」，P6 接线后放开；
- 任何退出方式（开始使用 / 跳过 / Esc / 关闭）都落盘 first_run.json，
  避免反复弹出；跳过记 skipped=true。
"""
import json
import os
import sys

from PySide6.QtCore import QProcess, QTimer
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget,
)
from qfluentwidgets import (
    BodyLabel, CaptionLabel, CheckBox, PrimaryPushButton, PushButton,
    RadioButton, TitleLabel,
)

from core.common import first_run
from core.common.app_paths import resource_root

_STEP_TITLES = ("环境摘要", "推理来源", "完成")


class FirstRunWizard(QDialog):
    """首启动向导（模态，三步）。"""

    def __init__(self, main_window=None, parent=None):
        # main_window 仅用于完成后的跳转；QDialog 的 parent 必须是 QWidget
        # （测试可传非 QWidget 的桩对象）。
        if parent is None and isinstance(main_window, QWidget):
            parent = main_window
        super().__init__(parent)
        self.main_window = main_window
        self._done = False
        self._probe_timed_out = False
        self._proc = None
        self._probe_timeout = None

        self.setWindowTitle("欢迎使用 VisionMind — 首次启动")
        self.setModal(True)
        self.resize(620, 460)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 16)
        root.setSpacing(12)

        self._step_label = CaptionLabel("步骤 1/3 · 环境摘要")
        root.addWidget(self._step_label)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_env_page())
        self._stack.addWidget(self._build_source_page())
        self._stack.addWidget(self._build_done_page())
        root.addWidget(self._stack, 1)

        nav = QHBoxLayout()
        nav.setSpacing(8)
        self._skip_btn = PushButton("跳过")
        self._back_btn = PushButton("上一步")
        self._next_btn = PrimaryPushButton("下一步")
        nav.addWidget(self._skip_btn)
        nav.addStretch(1)
        nav.addWidget(self._back_btn)
        nav.addWidget(self._next_btn)
        root.addLayout(nav)

        self._skip_btn.clicked.connect(self.reject)
        self._back_btn.clicked.connect(self._go_back)
        self._next_btn.clicked.connect(self._go_next)

        self._sync_nav()
        self._load_env()

    # ---------------- 页面 1：环境摘要 ----------------
    def _build_env_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(TitleLabel("环境摘要"))
        lay.addWidget(BodyLabel(
            "本软件不打包 Python 运行时，模型推理依赖你环境中的 PyTorch。以下为本次运行的环境信息："))
        self._rows_box = QWidget()
        self._rows_layout = QVBoxLayout(self._rows_box)
        self._rows_layout.setContentsMargins(0, 4, 0, 0)
        self._rows_layout.setSpacing(6)
        lay.addWidget(self._rows_box)
        lay.addStretch(1)
        return w

    def _load_env(self):
        env = first_run.read_env()
        if env:
            self._set_rows(first_run.summary_rows(env))
            return
        # 异常/开发态路径：env.json 缺失 → env_probe 子进程补齐（后台，不阻塞）
        self._set_rows([("环境信息", "未找到 env.json，正在后台检测…", "warn")])
        self._start_probe()

    def _start_probe(self):
        script = os.path.join(resource_root(), "core", "common", "env_probe.py")
        if not os.path.exists(script):
            self._set_rows([("环境信息", "未找到 env.json 与 env_probe.py", "missing")])
            return
        self._probe_timed_out = False
        self._proc = QProcess(self)
        self._proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self._proc.finished.connect(self._on_probe_finished)
        self._probe_timeout = QTimer(self)
        self._probe_timeout.setSingleShot(True)
        self._probe_timeout.timeout.connect(self._on_probe_timeout)
        self._probe_timeout.start(20000)
        try:
            self._proc.start(sys.executable, [script])
        except Exception as e:
            self._probe_timeout.stop()
            self._set_rows([("环境信息", "检测启动失败: %s" % e, "missing")])

    def _on_probe_finished(self, exit_code, exit_status):
        if self._probe_timeout is not None:
            self._probe_timeout.stop()
        if self._probe_timed_out:
            return
        raw = bytes(self._proc.readAllStandardOutput()).decode("utf-8", "replace")
        try:
            p = json.loads(raw)
        except ValueError:
            self._set_rows([("环境信息", "检测输出无法解析（退出码 %s）" % exit_code, "missing")])
            return
        py = p.get("python") or {}
        torch_n = p.get("torch") or {}
        gpu = p.get("gpu") or {}
        env = {
            "python_version": py.get("version"),
            "torch": torch_n.get("version"),
            "cuda": torch_n.get("cuda_build"),
            "gpu_arch": gpu.get("capability_arch"),
            "tier": None,
        }
        self._set_rows(first_run.summary_rows(env))

    def _on_probe_timeout(self):
        self._probe_timed_out = True
        if self._proc is not None and \
                self._proc.state() != QProcess.ProcessState.NotRunning:
            self._proc.kill()
        self._set_rows([("环境信息", "检测超时；可跳过，环境信息以「系统配置」为准", "warn")])

    def _set_rows(self, rows):
        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        for label, value, _level in rows:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(12)
            key = CaptionLabel(label)
            key.setFixedWidth(88)
            val = BodyLabel(str(value))
            val.setWordWrap(True)
            h.addWidget(key)
            h.addWidget(val, 1)
            self._rows_layout.addWidget(row)

    # ---------------- 页面 2：推理来源 ----------------
    def _build_source_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(TitleLabel("推理来源"))
        lay.addWidget(BodyLabel("选择推理使用的模型来源，之后可随时在「模型管理」页调整。"))

        self._local_rb = RadioButton("本地推理（推荐）")
        self._local_rb.setChecked(True)
        lay.addWidget(self._local_rb)
        lay.addWidget(CaptionLabel("使用本机 PyTorch 与本地模型权重，数据不出本机。"))

        self._cloud_rb = RadioButton("云端推理（云端·需连接）")
        self._cloud_rb.setEnabled(False)
        lay.addWidget(self._cloud_rb)
        lay.addWidget(CaptionLabel("后续版本接入自建推理服务后可用；当前不可选。"))

        lay.addSpacing(6)
        lay.addWidget(CaptionLabel("向导不内置模型下载；模型权重可在「模型管理」页按需下载或导入。"))
        lay.addStretch(1)
        return w

    # ---------------- 页面 3：完成 ----------------
    def _build_done_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(10)
        lay.addWidget(TitleLabel("完成"))
        self._done_label = BodyLabel("")
        self._done_label.setWordWrap(True)
        lay.addWidget(self._done_label)
        self._jump_cb = CheckBox("完成后打开「模型管理」页")
        self._jump_cb.setChecked(True)
        lay.addWidget(self._jump_cb)
        lay.addWidget(CaptionLabel("配置保存后不再显示本向导。"))
        lay.addStretch(1)
        return w

    def _update_done_summary(self):
        path = first_run.first_run_path()
        self._done_label.setText(
            "推理来源：本地推理（云端·需连接，暂不可用）\n"
            "配置保存：%s" % path)

    # ---------------- 导航 ----------------
    def _sync_nav(self):
        i = self._stack.currentIndex()
        self._step_label.setText("步骤 %d/3 · %s" % (i + 1, _STEP_TITLES[i]))
        self._back_btn.setEnabled(i > 0)
        self._next_btn.setText("开始使用" if i == 2 else "下一步")
        if i == 2:
            self._update_done_summary()

    def _go_next(self):
        if self._stack.currentIndex() >= 2:
            self.accept()
            return
        self._stack.setCurrentIndex(self._stack.currentIndex() + 1)
        self._sync_nav()

    def _go_back(self):
        if self._stack.currentIndex() <= 0:
            return
        self._stack.setCurrentIndex(self._stack.currentIndex() - 1)
        self._sync_nav()

    # ---------------- 落盘与跳转 ----------------
    def accept(self):
        super().accept()
        self._finish(skipped=False)

    def reject(self):
        # 跳过 / Esc / 关闭窗口：同样落盘，避免每次启动反复弹出
        super().reject()
        self._finish(skipped=True)

    def _finish(self, skipped):
        if self._done:
            return
        self._done = True
        choices = {"inference": "local"}
        if skipped:
            choices["skipped"] = True
        try:
            first_run.mark_completed(choices)
            print("[FirstRun] 首启动已完成落盘: inference=%s skipped=%s"
                  % (choices["inference"], skipped))
        except OSError as e:
            print("[FirstRun] 首启动落盘失败: %s" % e)
        if not skipped and self.main_window is not None and self._jump_cb.isChecked():
            QTimer.singleShot(0, lambda: self.main_window.switchTo(
                target="ModelManagerInterface"))

    def closeEvent(self, event):
        # 直接点 X（QDialog 默认会 reject，这里兜底确保落盘）
        if not self._done:
            self._finish(skipped=True)
        super().closeEvent(event)
