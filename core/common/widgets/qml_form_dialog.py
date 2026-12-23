# SPDX-License-Identifier: MIT
"""QML 表单对话框：字段用数据声明，界面由 core/qml/AppUi/FormDialog.qml 渲染。

原来每个对话框都在 Python 里逐控件拼 QFormLayout，改成 QML 后字段只要给一份
描述（key/label/kind/options/...），外观与主程序其他 QML 页面完全一致。
"""

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QDialog, QVBoxLayout

from core.qml_support.host import QmlHost, deferred_shutdown, qml_dir
from core.qml_support.theme import ThemeBridge

import os


class FormDialogBridge(QObject):
    """表单对话框桥：字段行 → QML，编辑值 ← QML。"""

    fieldsChanged = Signal()
    errorChanged = Signal()
    textChanged = Signal()

    def __init__(self, dialog, parent=None):
        super().__init__(parent or dialog)
        self._dialog = dialog

    @Property(str, notify=fieldsChanged)
    def title(self):
        return self._dialog._title

    @Property(str, notify=fieldsChanged)
    def desc(self):
        return self._dialog._desc

    @Property(str, notify=fieldsChanged)
    def okText(self):  # noqa: N802 - QML 属性名
        return self._dialog._ok_text

    @Property(str, notify=fieldsChanged)
    def cancelText(self):  # noqa: N802
        return self._dialog._cancel_text

    @Property('QVariantList', notify=fieldsChanged)
    def fields(self):
        return self._dialog._rows()

    @Property(str, notify=errorChanged)
    def errorText(self):  # noqa: N802
        return self._dialog._error

    @Slot(str, 'QVariant')
    def setValue(self, key, value):  # noqa: N802
        self._dialog._values[str(key)] = value
        if self._dialog._error:
            self._dialog._error = ''
            self.errorChanged.emit()

    @Slot()
    def accept(self):
        self._dialog._on_accept()

    @Slot()
    def cancel(self):
        self._dialog.reject()


class QmlFormDialog(QDialog):
    """通用表单对话框。

    fields 里每项：{key, label, kind='string'|'path'|'combo'|'bool', value, options,
    placeholder, hint, required, secret}。combo 的 value 就是选中项文本。
    """

    def __init__(self, title, fields, parent=None, desc='', ok_text='确定',
                 cancel_text='取消', width=500):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self._title = title
        self._desc = desc
        self._ok_text = ok_text
        self._cancel_text = cancel_text
        self._fields = [dict(item) for item in fields]
        self._values = {item['key']: item.get('value', '') for item in self._fields}
        self._error = ''
        self._accepted = False

        self._bridge = FormDialogBridge(self)
        page = os.path.join(qml_dir(), 'AppUi', 'FormDialog.qml')
        self._host = QmlHost(page, self._bridge, parent=self,
                             object_name='FormDialogQml', tokens=ThemeBridge(self))
        if not self._host.load_ok:
            raise RuntimeError('QML 表单对话框装载失败: %s' % self._host.load_error)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._host)

        self.setFixedWidth(width)
        self.setFixedHeight(self._preferred_height())

    def showEvent(self, event):
        super().showEvent(event)
        from core.common.widgets.theme_colors import apply_titlebar_theme
        apply_titlebar_theme(self)

    # ── 布局 ──
    def _preferred_height(self):
        height = 100 + (22 if self._desc else 0)
        for item in self._fields:
            height += 50 if item.get('kind') == 'bool' else 56
        return max(220, min(680, height))

    def _rows(self):
        rows = []
        for item in self._fields:
            kind = item.get('kind', 'string')
            options = list(item.get('options') or [])
            value = self._values.get(item['key'], '')
            index = 0
            if kind == 'combo':
                if value in options:
                    index = options.index(value)
                else:
                    index = int(item.get('index', 0) or 0)
                    index = max(0, min(index, len(options) - 1)) if options else 0
            rows.append({
                'key': item['key'],
                'label': item.get('label', item['key']),
                'kind': kind,
                'value': value,
                'options': options,
                'index': index,
                'placeholder': item.get('placeholder', ''),
                'hint': item.get('hint', ''),
                'required': bool(item.get('required')),
                'secret': bool(item.get('secret')),
            })
        return rows

    # ── 结果 ──
    def values(self):
        return dict(self._values)

    def set_error(self, text):
        self._error = '' if text is None else str(text)
        self._bridge.errorChanged.emit()

    def _on_accept(self):
        for item in self._fields:
            if not item.get('required'):
                continue
            value = self._values.get(item['key'], '')
            if value is None or not str(value).strip():
                self.set_error('请填写%s' % item.get('label', item['key']))
                return
        for item in self._fields:
            if item.get('kind') == 'combo':
                options = list(item.get('options') or [])
                if options and self._values.get(item['key'], '') not in options:
                    self._values[item['key']] = options[0]
        self._accepted = True
        self.accept()

    def was_accepted(self):
        return self._accepted

    # ── 生命周期 ──
    # 对话框是一次性的（exec() 用完即弃）。关闭前必须清空 QML 场景，否则
    # QQuickWidget 析构时引擎还会重算绑定，Tokens/bridge 已被回收 → 满屏
    # "Cannot read property 'x' of null" 噪声（实测 74 条）。
    def done(self, result):
        self._schedule_qml_shutdown()
        super().done(result)

    def closeEvent(self, event):
        self._schedule_qml_shutdown()
        super().closeEvent(event)

    def _schedule_qml_shutdown(self):
        # 不能同步清：accept()/reject() 多半来自 QML 按钮的 onClicked，
        # 在信号处理栈里 setSource(QUrl()) 会触发 Qt Fatal。
        host, self._host = getattr(self, '_host', None), None
        deferred_shutdown(host)

    def _shutdown_qml(self):
        """立即清场景（只用于装载失败这种不在 QML 信号里的场合）。"""
        host = getattr(self, '_host', None)
        if host is None:
            return
        self._host = None
        try:
            host.shutdown()
        except Exception:  # noqa: BLE001
            pass

