# SPDX-License-Identifier: MIT
"""不确定进度环：自绘控件。

原来用 qfluentwidgets 的 IndeterminateProgressRing，这里只保留 LoadingMask
需要的接口（start / stop / setStrokeWidth），用 QPainter 画旋转圆弧，
颜色取 ThemeBridge 的品牌色，不依赖任何第三方主题库。
"""

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget


class IndeterminateProgressRing(QWidget):
    """旋转圆弧进度环（不确定进度）。"""

    def __init__(self, parent=None, start: bool = True):
        super().__init__(parent)
        self._angle = 0
        self._stroke = 4
        self._span = 120
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._advance)
        if start:
            self.start()

    # ── 兼容原控件接口 ──
    def setStrokeWidth(self, width: int):
        self._stroke = max(1, int(width))
        self.update()

    def start(self):
        if not self._timer.isActive():
            self._timer.start()

    def stop(self):
        self._timer.stop()

    def isRunning(self) -> bool:
        return self._timer.isActive()

    # ── 绘制 ──
    def _advance(self):
        self._angle = (self._angle + 12) % 360
        self.update()

    def _arc_color(self) -> QColor:
        try:
            from core.common.theme_manager import is_dark
            from core.qml_support.theme import ThemeBridge
            palette = ThemeBridge.DARK if is_dark() else ThemeBridge.LIGHT
            return QColor(palette['brand'])
        except Exception:  # noqa: BLE001
            return QColor(37, 99, 235)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height())
        pen_w = max(1, self._stroke)
        rect = QRectF(
            pen_w / 2 + 1, pen_w / 2 + 1,
            max(1.0, side - pen_w - 2), max(1.0, side - pen_w - 2))

        color = self._arc_color()
        track = QColor(color)
        track.setAlpha(46)
        pen = QPen(track, pen_w)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawEllipse(rect)

        pen = QPen(color, pen_w)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(rect, int(-self._angle * 16), int(self._span * 16))
        painter.end()
