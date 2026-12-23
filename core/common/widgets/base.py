# SPDX-License-Identifier: MIT
import time

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QWidget, QFrame, QVBoxLayout, QDialog, QHBoxLayout, QLabel,
    QProgressBar, QPushButton)

from .progress_ring import IndeterminateProgressRing


class BaseDialog(QDialog):
    """对话框基类：按空格键触发 accept（等同点击确定）"""

    def showEvent(self, event):
        super().showEvent(event)
        # 普通 QDialog 用的是 Windows 原生标题栏，深色系统下它会一直是黑的；
        # 这里按当前应用主题把它染成与界面同色（非 Windows 静默跳过）。
        from core.common.widgets.theme_colors import (
            apply_dialog_palette, apply_titlebar_theme)
        apply_titlebar_theme(self)
        # 不走 QSS 的控件（QMessageBox 之类的原生子控件）按 palette 上色；
        # 文字色已由 theme_qss 的统一 QSS 接管，不再逐标签补样式。
        apply_dialog_palette(self)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Space:
            # 当焦点在可编辑控件上时不拦截，允许输入空格
            focus_widget = self.focusWidget()
            if focus_widget and focus_widget.metaObject().className() in (
                'LineEdit', 'QLineEdit', 'TextEdit', 'QTextEdit', 'PlainTextEdit',
            ):
                super().keyPressEvent(event)
                return
            self.accept()
            return
        super().keyPressEvent(event)


class ProgressDialog(QDialog):
    canceled = Signal()

    def __init__(self, title, message, parent=None, has_cancel=False, cancel_text="取消"):
        super().__init__(parent=parent)
        self.setWindowTitle(title)
        self.setFixedSize(400, 190 if has_cancel else 150)
        # Remove context help button
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self._is_canceled = False
        # 进度节流状态：见 setValue 的注释
        self._last_value = -1
        self._last_ts = 0.0
        self._pending_value = None

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(20, 20, 20, 20)
        self.layout.setSpacing(15)

        self.title_label = QLabel(title, self)
        self.title_label.setProperty("class", "DialogTitle")
        self.message_label = QLabel(message, self)
        self.message_label.setProperty("class", "DialogMessage")
        self.message_label.setWordWrap(True)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setValue(0)

        self.layout.addWidget(self.title_label)
        self.layout.addWidget(self.message_label)
        self.layout.addWidget(self.progress_bar)

        if has_cancel:
            self.btn_layout = QHBoxLayout()
            self.btn_layout.addStretch(1)
            self.cancel_btn = QPushButton(cancel_text, self)
            self.cancel_btn.clicked.connect(self._on_cancel)
            self.btn_layout.addWidget(self.cancel_btn)
            self.layout.addLayout(self.btn_layout)

    def setValue(self, value):
        """节流进度刷新。

        导入 1.7 万张图会触发上万次 setValue；每次都是主线程重绘，累积起来界面
        看起来像卡死，还挤占了处理其它事件的时机。规则：同值直接跳过，100ms 内
        的中间值只记到 _pending_value，由下一次更新或 flush() 补上。
        """
        try:
            value = int(value)
        except (TypeError, ValueError):
            return
        if value == self._last_value:
            return
        now = time.monotonic()
        if value < 100 and now - self._last_ts < 0.1:
            self._pending_value = value
            return
        self._last_value = value
        self._last_ts = now
        self._pending_value = None
        self.progress_bar.setValue(value)

    def flush(self):
        """把最近一次被节流掉的值刷到界面（关闭前调用，避免停在旧值）。"""
        if self._pending_value is None:
            return
        self._last_value = self._pending_value
        self.progress_bar.setValue(self._pending_value)
        self._pending_value = None

    def setLabelText(self, text):
        self.message_label.setText(text)

    def setRange(self, minimum, maximum):
        self.progress_bar.setRange(minimum, maximum)

    def setMinimumDuration(self, ms):
        pass

    @Slot()
    def _on_cancel(self):
        self._is_canceled = True
        self.canceled.emit()
        self.close()

    def wasCanceled(self):
        return self._is_canceled

class Interface(QFrame):
    def __init__(self, text: str, parent=None):
        super().__init__(parent=parent)
        self.setObjectName(text.replace(' ', '-'))
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

class LoadingMask(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.setObjectName("loadingMask")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(15)
        self.layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.progress_ring = IndeterminateProgressRing(self)
        self.progress_ring.setFixedSize(60, 60)
        self.progress_ring.setStrokeWidth(4)

        self.tip_label = QLabel("正在生成缺陷，请稍候...", self)
        self.tip_label.setProperty("class", "LoadingTip")

        self.layout.addWidget(self.progress_ring, 0, Qt.AlignmentFlag.AlignCenter)
        self.layout.addWidget(self.tip_label, 0, Qt.AlignmentFlag.AlignCenter)

        # Initially hidden
        self.hide()

    def showEvent(self, event):
        super().showEvent(event)
        if self.parent():
            self.resize(self.parent().size())
        self.progress_ring.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.progress_ring.stop()
