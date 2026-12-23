# SPDX-License-Identifier: MIT
"""QML 下拉框：QComboBox 的 QML 替代品（工具栏 / 卡片头这类小控件用）。

为什么不用 QComboBox：程序正在统一到 QML + Shadcn 的外观，原生下拉在深浅主题下
是另一套观感（箭头、边框、弹层都由系统画）。这里把 Shadcn 的 Select 包成 QWidget，
接口尽量与 QComboBox 的常用子集一致，原调用点只改构造方式。

    combo = QmlSelect(width=220, placeholder='选择项目')
    combo.setItems(['a', 'b'])
    combo.setCurrentText('b')
    combo.currentIndexChanged.connect(...)   # 只有用户点选才触发
    combo.currentText()

QML 装载失败时自动退回 QComboBox（接口不变），保证界面不会空掉。
"""

import os

from PySide6.QtCore import Property, QObject, Slot, Signal
from PySide6.QtWidgets import QComboBox, QVBoxLayout, QWidget

from core.qml_support.host import QmlHost, qml_dir
from core.qml_support.theme import ThemeBridge


class SelectBridge(QObject):
    """QML Select 与 QWidget 之间的通路（items / currentIndex / placeholder）。"""

    changed = Signal()

    def __init__(self, widget):
        super().__init__(widget)
        self._w = widget

    @Property('QVariantList', notify=changed)
    def items(self):
        return list(self._w._items)

    @Property(int, notify=changed)
    def currentIndex(self):
        return int(self._w._current)

    @Property(str, notify=changed)
    def placeholder(self):
        return self._w._placeholder

    @Slot(int)
    def activate(self, index):
        self._w._on_activated(int(index))


class QmlSelect(QWidget):
    """Shadcn Select 的 QWidget 包装（失败回退 QComboBox）。"""

    currentIndexChanged = Signal(int)

    def __init__(self, parent=None, width=220, height=32, placeholder='',
                 items=None, object_name='QmlSelect'):
        super().__init__(parent)
        self.setObjectName(object_name)
        self._items = [str(x) for x in (items or [])]
        self._current = 0 if self._items else -1
        self._placeholder = str(placeholder or '')
        self._combo = None
        self._host = None
        self._bridge = None
        self.setFixedSize(width, height)
        self._build()

    # ── 构建 ──
    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._bridge = SelectBridge(self)
        host = QmlHost(os.path.join(qml_dir(), 'AppUi', 'SelectField.qml'),
                       self._bridge, parent=self, object_name=self.objectName() + 'Qml',
                       tokens=ThemeBridge(self))
        if host.load_ok:
            self._host = host
            layout.addWidget(host)
            return
        print('[QmlSelect] QML 装载失败，回退 QComboBox: %s' % host.load_error)
        combo = QComboBox(self)
        combo.addItems(self._items)
        combo.setCurrentIndex(self._current)
        combo.currentIndexChanged.connect(self._on_combo_changed)
        layout.addWidget(combo)
        self._combo = combo

    def _on_combo_changed(self, index):
        if index == self._current:
            return
        self._current = int(index)
        self.currentIndexChanged.emit(self._current)

    # ── 接口 ──
    def items(self):
        return list(self._items)

    def setItems(self, items, current=None):
        """整批换候选；current 为空时尽量保持原文本，找不到就落到第一项。"""
        want = self.currentText() if current is None else str(current)
        self._items = [str(x) for x in (items or [])]
        if want and want in self._items:
            self._current = self._items.index(want)
        else:
            self._current = 0 if self._items else -1
        self._sync()

    def setCurrentText(self, text):
        text = str(text or '')
        if text in self._items:
            self._current = self._items.index(text)
        self._sync()

    def currentText(self):
        if 0 <= self._current < len(self._items):
            return self._items[self._current]
        return ''

    def setCurrentIndex(self, index):
        self._current = int(index) if 0 <= int(index) < len(self._items) else -1
        self._sync()

    def currentIndex(self):
        return self._current

    # ── QComboBox 兼容子集（旧代码零改动就能换过来）──
    def clear(self):
        """清空候选（等价 QComboBox.clear）。"""
        self._items = []
        self._current = -1
        self._sync()

    def addItem(self, text):
        self._items.append(str(text))
        if self._current < 0:
            self._current = 0
        self._sync()

    def addItems(self, items):
        for item in items or []:
            self._items.append(str(item))
        if self._current < 0 and self._items:
            self._current = 0
        self._sync()

    def setItemText(self, index, text):
        if 0 <= index < len(self._items):
            self._items[index] = str(text)
            self._sync()

    def count(self):
        return len(self._items)

    def itemText(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return ''

    def currentData(self):
        """这里的候选就是纯文本，currentData 与 currentText 同值。"""
        return self.currentText()

    def findText(self, text):
        try:
            return self._items.index(str(text))
        except ValueError:
            return -1

    def setPlaceholder(self, text):
        self._placeholder = str(text or '')
        self._sync()

    # ── 内部 ──
    def _sync(self):
        if self._combo is not None:
            self._combo.blockSignals(True)
            self._combo.setCurrentIndex(self._current if self._current >= 0 else -1)
            self._combo.blockSignals(False)
        if self._bridge is not None:
            self._bridge.changed.emit()

    def _on_activated(self, index):
        """用户点选（只有这里会发 currentIndexChanged）。"""
        if index == self._current or not (0 <= index < len(self._items)):
            return
        self._current = index
        self._sync()
        self.currentIndexChanged.emit(self._current)
