# SPDX-License-Identifier: MIT
"""QML 确认对话框：替代 qfluentwidgets 的 MessageBox。

用法（与 MessageBox 一样阻塞）：

    from core.common.widgets.qml_confirm_dialog import ask

    if not ask(self, '确认删除', '删除后不可恢复：\n' + path, danger=True):
        return '已取消删除'

只看标题正文的提示（原 MessageBox(...).exec() 只为拦截）也用 ask()，
不需要返回值的提示用 inform()。
"""

import math
import os

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QDialog, QVBoxLayout

from core.qml_support.host import QmlHost, deferred_shutdown, qml_dir
from core.qml_support.theme import ThemeBridge


class ConfirmBridge(QObject):
    """确认对话框的 QML 桥：只转发文案与两个按钮的结果"""

    changed = Signal()

    def __init__(self, dialog):
        super().__init__(dialog)
        self._dialog = dialog
        self._title = ''
        self._text = ''
        self._ok_text = '确定'
        self._cancel_text = '取消'
        self._danger = False

    def _emit(self):
        self.changed.emit()

    @Property(str, notify=changed)
    def title(self):
        return self._title

    @Property(str, notify=changed)
    def text(self):
        return self._text

    @Property(str, notify=changed)
    def okText(self):
        return self._ok_text

    @Property(str, notify=changed)
    def cancelText(self):
        return self._cancel_text

    @Property(bool, notify=changed)
    def danger(self):
        return self._danger

    @Slot()
    def accept(self):
        self._dialog._accepted = True
        self._dialog.accept()

    @Slot()
    def cancel(self):
        self._dialog.reject()


class QmlConfirmDialog(QDialog):
    """标题 + 正文 + 取消/确定，危险操作用红色"""

    def __init__(self, title, text='', parent=None, ok_text='确定',
                 cancel_text='取消', danger=False, width=460):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setModal(True)

        self._accepted = False
        self._title = str(title)
        self._text = str(text or '')
        self._bridge = ConfirmBridge(self)
        # 文案必须写进 bridge：QML 只读 bridge.title / bridge.text，
        # 只设对话框自己的属性会导致界面里标题与正文都是空的。
        self._bridge._title = self._title
        self._bridge._text = self._text
        self._bridge._ok_text = str(ok_text or '确定')
        self._bridge._cancel_text = str(cancel_text or '取消')
        self._bridge._danger = bool(danger)

        self._host = QmlHost(
            os.path.join(qml_dir(), 'AppUi', 'ConfirmDialog.qml'),
            self._bridge, parent=self, object_name='ConfirmDialogQml',
            tokens=ThemeBridge(self))
        if not self._host.load_ok:
            self._shutdown_qml()
            raise RuntimeError('QML 确认对话框装载失败: %s' % self._host.load_error)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._host)
        self.setFixedWidth(width)
        self.setFixedHeight(self._preferred_height())

    def _preferred_height(self):
        # 正文按每行 26 个中文字估算，行数决定高度；标题与按钮行固定占 96。
        lines = max(1, int(math.ceil(len(self._text) / 26.0))) if self._text else 1
        height = 96 + 20 * lines
        return max(180, min(460, height))

    def was_accepted(self):
        return self._accepted

    def _shutdown_qml(self):
        host, self._host = getattr(self, '_host', None), None
        if host is not None:
            try:
                host.shutdown()
            except Exception:
                pass

    def _schedule_qml_shutdown(self):
        """把清场景排到事件循环下一轮。

        对话框是 QML 按钮的 onClicked 里 reject()/accept() 进来的，此刻
        直接在槽里 setSource(QUrl()) 会销毁正在执行信号处理的对象，Qt 会
        以 Fatal 中止（destroyed while a QML signal handler is in progress）。
        """
        host, self._host = getattr(self, '_host', None), None
        deferred_shutdown(host)

    def done(self, result):
        self._schedule_qml_shutdown()
        super().done(result)

    def closeEvent(self, event):
        self._schedule_qml_shutdown()
        super().closeEvent(event)


def ask(parent, title, text='', ok_text='确定', cancel_text='取消',
        danger=False, width=460):
    """弹出确认框，返回用户是否点了「确定」"""
    dialog = QmlConfirmDialog(title, text, parent=parent, ok_text=ok_text,
                              cancel_text=cancel_text, danger=danger, width=width)
    return dialog.exec() == QDialog.DialogCode.Accepted and dialog.was_accepted()


def inform(parent, title, text='', ok_text='知道了', width=460):
    """只有一个「确定」按钮的提示框（没有返回值）"""
    dialog = QmlConfirmDialog(title, text, parent=parent, ok_text=ok_text,
                              cancel_text='关闭', width=width)
    dialog.exec()
