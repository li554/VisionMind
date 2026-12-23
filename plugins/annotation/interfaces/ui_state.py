# SPDX-License-Identifier: MIT
"""标注界面的无界面状态层。

为什么需要这一层：标注页的 5000 多行业务代码原本直接读写 QWidget 控件
（QListWidget / ComboBox / CheckBox / LineEdit …）。界面换成 QML 之后，那些控件
不该再存在，但业务逻辑需要「同一份状态」——列表里有几行、当前第几行、搜索词是什么、
难样本勾没勾。这里用不创建任何控件的轻量对象承载这些状态，接口形状与旧控件保持
一致，业务代码的调用点因此不用改写，而 QWidget 界面彻底消失。

约定：
- 这些对象都不是 QWidget，不参与布局、不绘制；
- 变更通过 on_change 回调通知页面（页面再推给 QML bridge）；
- 仍然提供 blockSignals（QObject 自带），语义与 Qt 一致：屏蔽信号发射。
"""

from PySide6.QtCore import QObject, QPoint, Qt, Signal


class _ScrollBar(QObject):
    """QListWidget.verticalScrollBar() 的替身：只提供滚动位置与变更信号。"""

    valueChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._value = 0

    def value(self):
        return self._value

    def setValue(self, value):
        value = int(value)
        if value != self._value:
            self._value = value
            self.valueChanged.emit(value)

    def maximum(self):
        return 0

    def setMaximum(self, _value):
        return None

    def setVisible(self, _visible):
        return None


class _Viewport(QObject):
    """QListWidget.viewport() 的替身：业务读尺寸算可见行，或调用 update() 重绘。

    尺寸给一个常见列表视口的大小：缩略图按可见行懒加载，视口高度为 0 会让
    首屏只请求一行，其余行要等滚动才出现缩略图。
    """

    def __init__(self, parent=None, width=300, height=480):
        super().__init__(parent)
        self._width = int(width)
        self._height = int(height)

    def update(self):
        return None

    def rect(self):
        from PySide6.QtCore import QRect
        return QRect(0, 0, self._width, self._height)

    def height(self):
        return self._height

    def width(self):
        return self._width

    def size(self):
        from PySide6.QtCore import QSize
        return QSize(self._width, self._height)


class ItemState:
    """列表行：承载旧 QListWidgetItem 的文本、data、图标与隐藏状态。"""

    def __init__(self, text=""):
        self._text = str(text)
        self._data = {}
        self._icon = None
        self._size_hint = None
        self._hidden = False
        self._tooltip = ""
        self._foreground = None
        self._background = None
        self._selected = False
        self._flags = 0
        self.widget = None  # setItemWidget 挂上去的行内对象（数据对象，不是 QWidget）

    # 文本
    def text(self):
        return self._text

    def setText(self, text):
        self._text = str(text)

    # data / 图标 / 尺寸
    def data(self, role):
        return self._data.get(int(role))

    def setData(self, role, value):
        self._data[int(role)] = value

    def icon(self):
        return self._icon

    def setIcon(self, icon):
        self._icon = icon

    def sizeHint(self):
        return self._size_hint

    def setSizeHint(self, size):
        self._size_hint = size

    # 可见性 / 提示 / 颜色
    def setHidden(self, hidden):
        self._hidden = bool(hidden)

    def isHidden(self):
        return self._hidden

    def setToolTip(self, text):
        self._tooltip = str(text)

    def toolTip(self):
        return self._tooltip

    def setForeground(self, brush):
        self._foreground = brush

    def setBackground(self, brush):
        self._background = brush

    def setFlags(self, flags):
        self._flags = flags

    def setSelected(self, selected):
        self._selected = bool(selected)

    def isSelected(self):
        return self._selected

    # 行内对象（旧 setItemWidget 挂的控件，现在是数据对象）
    def setParent(self, _parent):
        return None

    def deleteLater(self):
        return None


class ListState(QObject):
    """QListWidget 的替身：只存行数据，行内不创建控件。"""

    itemClicked = Signal(object)
    itemDoubleClicked = Signal(object)
    itemSelectionChanged = Signal()
    itemChanged = Signal(object)
    customContextMenuRequested = Signal(QPoint)
    changed = Signal()

    def __init__(self, on_change=None, parent=None):
        super().__init__(parent)
        self._items = []
        self._current = -1
        self._on_change = on_change
        self._scroll = _ScrollBar(self)
        self._viewport = _Viewport(self)

    # ── 内部 ──
    def _touch(self):
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:  # noqa: BLE001
                pass

    def _emit_changed(self):
        if self.signalsBlocked():
            return
        self.changed.emit()

    # ── 行集合 ──
    @staticmethod
    def _coerce_item(item):
        """把传入对象转成 ItemState。

        列表行现在只是数据（ItemState）。业务代码里若还传 QListWidgetItem，
        不能静默 `str()` 成 repr —— 那会让 QML 列表显示成一句内存地址
        （"<PySide6.QtWidgets.QListWidgetItem object at 0x...>"）。
        这里按旧控件的 text()/icon()/sizeHint() 搬运并打印一条警告；行数据
        （data）无法枚举角色，需要调用方改传 ItemState 才能保住。
        """
        if isinstance(item, ItemState):
            return item
        if isinstance(item, str):
            return ItemState(item)
        text_fn = getattr(item, "text", None)
        if not callable(text_fn):
            print("[ListState] 收到不支持的行对象：%s" % type(item).__name__)
            return ItemState(item)
        try:
            state = ItemState(text_fn())
        except Exception:  # noqa: BLE001
            state = ItemState("")
        for name, setter in (("icon", state.setIcon), ("sizeHint", state.setSizeHint)):
            getter = getattr(item, name, None)
            if not callable(getter):
                continue
            try:
                setter(getter())
            except Exception:  # noqa: BLE001
                pass
        print("[ListState] 传入的不是 ItemState（%s），已按 text()/icon()/sizeHint() 转换；"
              "行数据不会跟随，请改传 ItemState" % type(item).__name__)
        return state

    def addItem(self, item):
        state = self._coerce_item(item)
        self._items.append(state)
        self._emit_changed()
        self._touch()
        return state

    def insertItem(self, row, item):
        state = self._coerce_item(item)
        self._items.insert(int(row), state)
        self._emit_changed()
        self._touch()
        return state

    def item(self, row):
        try:
            return self._items[int(row)]
        except (IndexError, TypeError, ValueError):
            return None

    def itemAt(self, _pos):
        """QML 列表没有「坐标命中的行」：右键菜单由 QML 直接给行号。"""
        return None

    def row(self, item):
        try:
            return self._items.index(item)
        except ValueError:
            return -1

    def count(self):
        return len(self._items)

    def takeItem(self, row):
        try:
            return self._items.pop(int(row))
        except (IndexError, TypeError, ValueError):
            return None

    def clear(self):
        self._items = []
        self._current = -1
        self._emit_changed()
        self._touch()

    def clearSelection(self):
        # 与 QListWidget 一致：只取消选中，不改 currentRow
        had_selection = any(item.isSelected() for item in self._items)
        for item in self._items:
            item.setSelected(False)
        if had_selection and not self.signalsBlocked():
            self.itemSelectionChanged.emit()

    # ── 当前行 ──
    def currentRow(self):
        return self._current

    def setCurrentRow(self, row):
        row = int(row)
        if -1 <= row < len(self._items):
            moved = self._current != row
            self._current = row
            for i, item in enumerate(self._items):
                item.setSelected(i == row)
            if moved and not self.signalsBlocked():
                self.itemSelectionChanged.emit()
            self._emit_changed()
            self._touch()

    def currentItem(self):
        return self.item(self._current)

    def setCurrentItem(self, item):
        self.setCurrentRow(self.row(item))

    # ── 行内对象 ──
    def setItemWidget(self, item, widget):
        if isinstance(item, ItemState):
            item.widget = widget

    def itemWidget(self, item):
        return getattr(item, "widget", None) if item is not None else None

    # ── 滚动 / 尺寸（旧调用点兼容） ──
    def verticalScrollBar(self):
        return self._scroll

    def viewport(self):
        return self._viewport

    def sizeHintForRow(self, _row):
        return 28

    def setIconSize(self, _size):
        return None

    def setMinimumHeight(self, _value):
        return None

    def setFixedHeight(self, _value):
        return None

    def setSizePolicy(self, *_args):
        return None

    def setContextMenuPolicy(self, _policy):
        return None

    def setObjectName(self, _name):
        return None

    def setVisible(self, _visible):
        return None

    def setEnabled(self, _enabled):
        return None

    def installEventFilter(self, _obj):
        return None

    def mapToGlobal(self, pos):
        return pos if isinstance(pos, QPoint) else QPoint(0, 0)

    # ── 供页面/桥调用 ──
    def rows(self):
        return list(self._items)

    def click_row(self, row):
        item = self.item(row)
        if item is not None:
            self.setCurrentRow(row)
            self.itemClicked.emit(item)

    def double_click_row(self, row):
        item = self.item(row)
        if item is not None:
            self.itemDoubleClicked.emit(item)


class ComboState(QObject):
    """QComboBox 的替身：项目库 / 模型 / 数据集划分下拉的状态。"""

    currentIndexChanged = Signal(int)
    currentTextChanged = Signal(str)
    changed = Signal()

    def __init__(self, on_change=None, parent=None):
        super().__init__(parent)
        self._items = []
        self._index = -1
        self._on_change = on_change

    def _touch(self):
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:  # noqa: BLE001
                pass

    def addItem(self, text):
        self._items.append(str(text))
        if self._index < 0:
            self._index = 0
        self.changed.emit()
        self._touch()

    def addItems(self, texts):
        for text in texts:
            self._items.append(str(text))
        if self._index < 0 and self._items:
            self._index = 0
        self.changed.emit()
        self._touch()

    def clear(self):
        self._items = []
        self._index = -1
        self.changed.emit()
        self._touch()

    def count(self):
        return len(self._items)

    def itemText(self, index):
        try:
            return self._items[int(index)]
        except (IndexError, TypeError, ValueError):
            return ""

    def items(self):
        return list(self._items)

    def currentIndex(self):
        return self._index

    def currentText(self):
        return self.itemText(self._index)

    def setCurrentIndex(self, index):
        index = int(index)
        if index == self._index:
            return
        if -1 <= index < len(self._items):
            self._index = index
            self.changed.emit()
            if not self.signalsBlocked():
                self.currentIndexChanged.emit(index)
                self.currentTextChanged.emit(self.currentText())
            self._touch()

    def setCurrentText(self, text):
        text = str(text)
        try:
            self.setCurrentIndex(self._items.index(text))
        except ValueError:
            return

    def findText(self, text):
        text = str(text)
        try:
            return self._items.index(text)
        except ValueError:
            return -1

    def setEnabled(self, _enabled):
        return None

    def setVisible(self, _visible):
        return None

    def setMinimumWidth(self, _value):
        return None

    def setFixedWidth(self, _value):
        return None

    def setObjectName(self, _name):
        return None


class CheckState(QObject):
    """QCheckBox 的替身：显示标注 / 显示标签 / 难样本。"""

    stateChanged = Signal(int)
    checkedChanged = Signal(bool)
    changed = Signal()

    def __init__(self, checked=False, on_change=None, parent=None):
        super().__init__(parent)
        self._checked = bool(checked)
        self._on_change = on_change

    def _touch(self):
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:  # noqa: BLE001
                pass

    def isChecked(self):
        return self._checked

    def setChecked(self, checked):
        checked = bool(checked)
        if checked == self._checked:
            return
        self._checked = checked
        self.changed.emit()
        if not self.signalsBlocked():
            self.stateChanged.emit(int(Qt.CheckState.Checked.value if checked
                                       else Qt.CheckState.Unchecked.value))
            self.checkedChanged.emit(checked)
        self._touch()

    def setText(self, _text):
        return None

    def setVisible(self, _visible):
        return None

    def setEnabled(self, _enabled):
        return None

    def setToolTip(self, _text):
        return None

    def setObjectName(self, _name):
        return None

    def setProperty(self, name, value):
        setattr(self, "prop_" + str(name), value)


class SwitchState(QObject):
    """qfw SwitchButton 的替身：高精度 / 示例模式开关。"""

    checkedChanged = Signal(bool)
    changed = Signal()

    def __init__(self, checked=False, on_change=None, parent=None):
        super().__init__(parent)
        self._checked = bool(checked)
        self._on_text = ""
        self._off_text = ""
        self._on_change = on_change

    def isChecked(self):
        return self._checked

    def setChecked(self, checked):
        checked = bool(checked)
        if checked == self._checked:
            return
        self._checked = checked
        self.changed.emit()
        if not self.signalsBlocked():
            self.checkedChanged.emit(checked)
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:  # noqa: BLE001
                pass

    def setOnText(self, text):
        self._on_text = str(text)

    def setOffText(self, text):
        self._off_text = str(text)

    def setFixedWidth(self, _value):
        return None

    def setVisible(self, _visible):
        return None


class TextState(QObject):
    """QLineEdit / SearchLineEdit 的替身：搜索框、类别搜索、难样本描述。"""

    textChanged = Signal(str)
    changed = Signal()

    def __init__(self, on_change=None, parent=None):
        super().__init__(parent)
        self._text = ""
        self._enabled = True
        self._on_change = on_change
        self.searchButton = _DummyButton(self)

    def _touch(self):
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:  # noqa: BLE001
                pass

    def text(self):
        return self._text

    def setText(self, text):
        text = "" if text is None else str(text)
        if text == self._text:
            return
        self._text = text
        self.changed.emit()
        if not self.signalsBlocked():
            self.textChanged.emit(text)
        self._touch()

    def clear(self):
        self.setText("")

    def setPlaceholderText(self, _text):
        return None

    def setClearButtonEnabled(self, _enabled):
        return None

    def setFixedHeight(self, _value):
        return None

    def setMinimumWidth(self, _value):
        return None

    def setObjectName(self, _name):
        return None

    def setEnabled(self, enabled):
        self._enabled = bool(enabled)

    def isEnabled(self):
        return self._enabled

    def setVisible(self, _visible):
        return None

    def hasFocus(self):
        return False

    def height(self):
        return 0

    def width(self):
        return 0

    def installEventFilter(self, _obj):
        return None

    def mapToGlobal(self, pos):
        return pos if isinstance(pos, QPoint) else QPoint(0, 0)


class _DummyButton:
    """searchButton 等「按钮属性」的替身：业务只调用 setIcon/setVisible。"""

    def __init__(self, parent=None):
        self._parent = parent

    def setIcon(self, _icon):
        return None

    def setVisible(self, _visible):
        return None

    def setToolTip(self, _text):
        return None


class LabelState:
    """QLabel 的替身：状态行、索引、分辨率、坐标、空态提示。"""

    def __init__(self, text="", on_change=None):
        self._text = str(text)
        self._visible = True
        self._tooltip = ""
        self._on_change = on_change

    def text(self):
        return self._text

    def setText(self, text):
        text = "" if text is None else str(text)
        if text == self._text:
            return
        self._text = text
        if self._on_change is not None:
            try:
                self._on_change()
            except Exception:  # noqa: BLE001
                pass

    def setVisible(self, visible):
        self._visible = bool(visible)

    def isVisible(self):
        return self._visible

    def setToolTip(self, text):
        self._tooltip = str(text)

    def setWordWrap(self, _value):
        return None

    def setAlignment(self, _value):
        return None

    def setObjectName(self, _name):
        return None

    def setFixedWidth(self, _value):
        return None

    def setMinimumWidth(self, _value):
        return None

    def setStyleSheet(self, _value):
        return None


class ButtonState(QObject):
    """QPushButton / TransparentToolButton 的替身：只保留 clicked 信号与启用态。"""

    clicked = Signal(bool)
    changed = Signal()

    def __init__(self, on_change=None, parent=None):
        super().__init__(parent)
        self._enabled = True
        self._visible = True
        self._checkable = False
        self._checked = False
        self._tooltip = ""
        self._text = ""
        self._on_change = on_change

    def click(self):
        if not self._enabled:
            return
        if self._checkable:
            self.setChecked(not self._checked)
        self.clicked.emit(True)

    def setEnabled(self, enabled):
        self._enabled = bool(enabled)

    def isEnabled(self):
        return self._enabled

    def setVisible(self, visible):
        self._visible = bool(visible)

    def isVisible(self):
        return self._visible

    def setCheckable(self, checkable):
        self._checkable = bool(checkable)

    def isCheckable(self):
        return self._checkable

    def setChecked(self, checked):
        checked = bool(checked)
        if checked != self._checked:
            self._checked = checked
            self.changed.emit()

    def isChecked(self):
        return self._checked

    def setAutoExclusive(self, _value):
        return None

    def setToolTip(self, text):
        self._tooltip = str(text)

    def setText(self, text):
        self._text = str(text)

    def setIcon(self, icon):
        # 记下图标对象：QML 模式栏按它的 path() 取 SVG（主题切换时重取）
        self._icon = icon

    def iconPath(self):
        icon = getattr(self, "_icon", None)
        try:
            return icon.path() if icon is not None else ""
        except Exception:  # noqa: BLE001
            return ""

    def text(self):
        return self._text

    def toolTip(self):
        return self._tooltip

    def setStyleSheet(self, _sheet):
        # 旧 update_mode_buttons 给选中按钮刷底色；QML 侧按 checked 自绘，无需样式表
        return None

    def update(self):
        return None

    def setProperty(self, name, value):
        setattr(self, "prop_" + str(name), value)

    def setFixedSize(self, *_args):
        return None

    def setFixedWidth(self, _value):
        return None

    def setObjectName(self, _name):
        return None

    def setCursor(self, _cursor):
        return None


from core.common.widgets.compat import (  # noqa: F401
    FIF, Action, InfoBar, RoundMenu, RoundMenuCompat,
)


__all__ = [
    "Action", "ButtonState", "CheckState", "ComboState", "FIF", "InfoBar", "ItemState",
    "LabelState", "ListState", "RoundMenu", "RoundMenuCompat", "SwitchState", "TextState",
]
