# SPDX-License-Identifier: MIT
"""轻量提示条（替代 qfluentwidgets.InfoBar）。

用法::

    from core.common.widgets.toast import show
    show(self, "主题已切换", "已切换到亮色主题", level="success")

提示条浮在父控件底部居中，duration 毫秒后自动关闭；level 取
info / success / warning / error，只影响描边与标题颜色。
"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class Toast(QFrame):
    """底部居中的临时提示条。"""

    def __init__(self, parent, title, content="", duration=2000, level="info"):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # 颜色与 level 左边框由 theme_qss 的 #Toast 规则给出，切主题自动跟随
        self.setProperty("level", str(level))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(2)

        self._title = QLabel(str(title), self)
        self._title.setObjectName("ToastTitle")
        layout.addWidget(self._title)
        if content:
            self._content = QLabel(str(content), self)
            self._content.setObjectName("ToastContent")
            self._content.setWordWrap(True)
            layout.addWidget(self._content)

        self.adjustSize()
        self._reposition()
        if duration and duration > 0:
            QTimer.singleShot(int(duration), self.close)
        self.show()
        self.raise_()

    def _reposition(self):
        parent = self.parentWidget()
        if parent is None:
            # 独立窗口（例如无主窗口的调试场景）：只保证不被压成一条窄条
            self.setMinimumWidth(260)
            self.adjustSize()
            return
        max_width = max(240, parent.width() - 40)
        self.setFixedWidth(min(max(self.sizeHint().width(), 260), max_width))
        self.adjustSize()
        x = (parent.width() - self.width()) // 2
        y = parent.height() - self.height() - 36
        self.move(max(0, x), max(0, y))

    def showEvent(self, event):
        super().showEvent(event)
        self._reposition()


def show(parent, title, content="", duration=2000, level="info"):
    """弹出一条提示，返回 Toast 实例（可手动 close）。"""
    return Toast(parent, title, content, duration, level)
