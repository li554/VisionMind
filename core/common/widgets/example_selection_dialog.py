# SPDX-License-Identifier: MIT
"""统一的示例库选择对话框（QML 版）。

标注插件的自动标注示例选择、版本插件的 Copy-Paste 示例选择共用这一个
对话框；各插件把自身数据转成统一格式传进来即可：

    items 格式: [{"name": str, "category": str, "image_path": str, ...}, ...]

界面在 core/qml/AppUi/ExampleLibraryDialog.qml，数据与业务由
ExampleLibraryBridge 转发。对外接口与旧 QWidget 版保持一致（exec_()、
get_selected_names()、get_selected_examples()、selected_indices），调用点
不需要改。
"""

import os

from PySide6.QtCore import Property, QObject, Qt, QUrl, Signal, Slot
from PySide6.QtWidgets import QVBoxLayout

from core.common.widgets.base import BaseDialog
from core.common.widgets.qml_confirm_dialog import ask
from core.common.widgets.toast import show as show_toast
from core.qml_support.host import QmlHost, deferred_shutdown, qml_dir
from core.qml_support.models import DictListModel
from core.qml_support.theme import ThemeBridge

DIALOG_WIDTH = 720
DIALOG_HEIGHT = 580


class _ItemsModel(DictListModel):
    """示例行：名称 / 分类 / 文件名 / 缩略图 / 是否勾选"""

    _roles = {
        Qt.ItemDataRole.UserRole + 1: 'name',
        Qt.ItemDataRole.UserRole + 2: 'category',
        Qt.ItemDataRole.UserRole + 3: 'imageText',
        Qt.ItemDataRole.UserRole + 4: 'thumb',
        Qt.ItemDataRole.UserRole + 5: 'checked',
    }


class ExampleLibraryBridge(QObject):
    """勾选、全选、删除、清空与确认全部在这里完成"""

    changed = Signal()

    def __init__(self, dialog):
        super().__init__(dialog)
        self._dialog = dialog
        self._items = _ItemsModel(self)

    # ── 只读属性 ──
    @Property(QObject, constant=True)
    def items(self):
        # 必须走 Q_PROPERTY 暴露：普通 Python 属性在 QML 侧读不到，
        # ListView 的 model 会是 undefined（表现为列表永远空白）
        return self._items

    @Property(str, notify=changed)
    def title(self):
        return self._dialog._title

    @Property(str, notify=changed)
    def desc(self):
        return self._dialog._desc

    @Property(str, notify=changed)
    def progressText(self):
        return '已选 %d / %d' % (len(self._dialog._checked), len(self._dialog.items))

    @Property(str, notify=changed)
    def emptyText(self):
        return '示例库为空，先添加示例再来选择'

    @Property(str, notify=changed)
    def errorText(self):
        return self._dialog._error

    @Property(bool, notify=changed)
    def deleteEnabled(self):
        return self._dialog._delete_callback is not None

    @Property(int, notify=changed)
    def count(self):
        return len(self._dialog.items)

    @Property(bool, notify=changed)
    def allChecked(self):
        total = len(self._dialog.items)
        return total > 0 and len(self._dialog._checked) == total

    # ── 交互 ──
    @Slot(int, bool)
    def toggle(self, index, checked):
        dialog = self._dialog
        if not (0 <= index < len(dialog.items)):
            return
        if checked:
            dialog._checked.add(index)
        else:
            dialog._checked.discard(index)
        dialog._error = ''
        self.refresh()

    @Slot(bool)
    def toggleAll(self, checked):
        dialog = self._dialog
        dialog._checked = set(range(len(dialog.items))) if checked else set()
        dialog._error = ''
        self.refresh()

    @Slot(int)
    def remove(self, index):
        dialog = self._dialog
        if not (0 <= index < len(dialog.items)):
            return
        item = dialog.items[index]
        name = item.get('name', '')
        confirmed = ask(dialog, '删除确认', "确定要删除示例 '%s' 吗？" % name,
                        ok_text='确定删除', danger=True)
        if not confirmed:
            return
        callback = dialog._delete_callback
        if callback is not None:
            callback(index, item)
        dialog.items.pop(index)
        dialog.selected_names.discard(name)
        dialog._checked = {(i - 1 if i > index else i)
                           for i in dialog._checked if i != index}
        dialog._error = ''
        self.refresh()

    @Slot()
    def clearAll(self):
        dialog = self._dialog
        if not dialog.items:
            return
        confirmed = ask(dialog, '清空确认',
                        '确定要删除所有 %d 个示例吗？此操作不可恢复。' % len(dialog.items),
                        ok_text='清空全部', danger=True)
        if not confirmed:
            return
        callback = dialog._delete_callback
        if callback is not None:
            for index in range(len(dialog.items) - 1, -1, -1):
                callback(index, dialog.items[index])
        dialog.items.clear()
        dialog.selected_names.clear()
        dialog._checked.clear()
        dialog._error = ''
        self.refresh()
        show_toast(dialog, "已清空", "所有示例已删除", level="success")

    @Slot()
    def accept(self):
        dialog = self._dialog
        if not dialog._checked:
            dialog._error = '请至少选择一个示例'
            self.changed.emit()
            return
        dialog.selected_indices = sorted(dialog._checked)
        dialog.accept()

    @Slot()
    def cancel(self):
        self._dialog.reject()

    # ── 数据 ──
    def refresh(self):
        self._items.set_rows(self._dialog._rows())
        self.changed.emit()


class ExampleLibraryDialog(BaseDialog):
    """统一的示例库选择对话框

    适用于所有需要选择示例的场景，包括：
    - 标注插件的自动标注示例选择
    - 版本插件的 Copy-Paste 示例选择

    items 格式: [{"name": str, "category": str, ...}, ...]
    delete_callback: 可选，删除某个示例时的回调，签名 delete_callback(index, item)
                     如果不提供则不显示删除按钮
    """

    def __init__(self, items, parent=None, title="示例库 - 选择要使用的示例",
                 selected_names=None, delete_callback=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setModal(True)

        # 复制一份：清空/删除只影响对话框自身，不改调用方传入的列表
        self.items = list(items)
        self._delete_callback = delete_callback
        self.selected_names = set(selected_names or [])
        self.selected_indices = []
        self._title = str(title)
        self._desc = '勾选要依赖的示例；生成版本或自动标注时会用它们作为参考。'
        self._error = ''

        # 没有预设选择时默认全选（与旧版一致）
        if self.selected_names:
            self._checked = {i for i, item in enumerate(self.items)
                             if item.get('name', '') in self.selected_names}
        else:
            self._checked = set(range(len(self.items)))

        self._bridge = ExampleLibraryBridge(self)
        self._host = QmlHost(
            os.path.join(qml_dir(), 'AppUi', 'ExampleLibraryDialog.qml'),
            self._bridge, parent=self, object_name='ExampleLibraryQml',
            tokens=ThemeBridge(self))
        if not self._host.load_ok:
            host, self._host = self._host, None
            try:
                host.shutdown()
            except Exception:  # noqa: BLE001
                pass
            raise RuntimeError('QML 示例库对话框装载失败: %s' % host.load_error)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._host)
        self.setFixedSize(DIALOG_WIDTH, DIALOG_HEIGHT)
        self._bridge.refresh()

    # ── 数据 ──
    def _rows(self):
        rows = []
        for i, item in enumerate(self.items):
            path = item.get('image_path') or ''
            exists = bool(path) and os.path.isfile(path)
            rows.append({
                'name': item.get('name') or '未命名',
                'category': item.get('category') or '',
                'imageText': os.path.basename(path) if path else '',
                'thumb': QUrl.fromLocalFile(path).toString() if exists else '',
                'checked': i in self._checked,
            })
        return rows

    def get_selected_examples(self):
        return [self.items[i] for i in self.selected_indices
                if 0 <= i < len(self.items)]

    def get_selected_names(self):
        return [self.items[i].get('name', '') for i in self.selected_indices
                if 0 <= i < len(self.items)]

    # ── 生命周期 ──
    def _schedule_qml_shutdown(self):
        host, self._host = getattr(self, '_host', None), None
        deferred_shutdown(host)

    def done(self, result):
        self._schedule_qml_shutdown()
        super().done(result)

    def closeEvent(self, event):
        self._schedule_qml_shutdown()
        super().closeEvent(event)
