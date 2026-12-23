# SPDX-License-Identifier: MIT
"""Agent 侧栏左缘的拖拽把手。

QML 侧栏与 Web 侧栏都要用它，单独立模块，避免两处各自复制一份。
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel


class ResizeHandle(QFrame):
    """左侧 6px 宽的拖拽把手，用于调整侧栏宽度"""

    width_changed = Signal(int)
    resize_started = Signal()
    resize_finished = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ResizeHandle")
        self.setFixedWidth(6)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        # 原样式表随经典侧栏一起删掉了，这里自带最小样式：平时透明，悬停/拖拽时给一点提示
        self.setStyleSheet(
            "QFrame#ResizeHandle { background: transparent; border: none; }"
            "QFrame#ResizeHandle:hover { background: rgba(37, 99, 235, 0.25); }"
            "QFrame#ResizeHandle[active=\"true\"] { background: rgba(37, 99, 235, 0.45); }"
        )
        self._dragging = False
        self._start_x = 0
        self._start_width = 0

        self._badge = QLabel(self)
        self._badge.setObjectName("ResizeBadge")
        self._badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._badge.setFixedSize(56, 22)
        self._badge.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._start_x = event.globalPosition().toPoint().x()
            dialog = self.parent()
            if dialog is not None:
                self._start_width = dialog.width()
            self.setProperty("active", True)
            self.setStyleSheet(self.styleSheet())
            self._show_badge(self._start_width)
            self.resize_started.emit()
            event.accept()

    def mouseMoveEvent(self, event):
        if not self._dragging:
            return
        delta = self._start_x - event.globalPosition().toPoint().x()
        new_width = self._start_width + delta
        new_width = max(340, min(700, new_width))
        self.width_changed.emit(new_width)
        self._show_badge(new_width)

    def mouseReleaseEvent(self, event):
        if self._dragging:
            self._dragging = False
            self.setProperty("active", False)
            self.setStyleSheet(self.styleSheet())
            self._badge.hide()
            dialog = self.parent()
            final = dialog.width() if dialog else 420
            self.resize_finished.emit(final)
            event.accept()

    def _show_badge(self, width_px: int):
        self._badge.setText(f"{width_px}px")
        x = (self.width() - self._badge.width()) // 2
        y = (self.parent().height() - self._badge.height()) // 2 if self.parent() else 100
        self._badge.move(max(0, x), max(0, y))
        self._badge.raise_()
        self._badge.show()
