# SPDX-License-Identifier: MIT
"""关于 / 帮助 QML 对话框：版本、离线快速上手、脱敏诊断与反馈入口。

界面由 core/qml/AppUi/AboutDialog.qml 渲染。这里不使用原生 QMessageBox，
保证与主界面 QML 风格一致，并遵守仓库对原生消息框的约束。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout

from core.common import diagnostics
from core.qml_support.host import QmlHost, deferred_shutdown, qml_dir
from core.qml_support.theme import ThemeBridge


class AboutDialogBridge(QObject):
    """关于对话框的 QML 桥：文案/诊断文本 → QML，按钮操作 ← QML。"""

    changed = Signal()
    statusChanged = Signal()

    def __init__(self, dialog, extra_context=""):
        super().__init__(dialog)
        self._dialog = dialog
        self._extra = str(extra_context or '')
        self._title = '关于 %s' % diagnostics.app_name()
        self._version = '%s v%s' % (diagnostics.app_name(), diagnostics.app_version())
        self._summary = diagnostics.about_summary()
        self._help_text = diagnostics.quick_start_text()
        self._diagnostic_text = diagnostics.build_diagnostic_text(extra=self._extra)
        self._status = ''
        self._status_error = False

    @Property(str, notify=changed)
    def title(self):
        return self._title

    @Property(str, notify=changed)
    def version(self):
        return self._version

    @Property(str, notify=changed)
    def summary(self):
        return self._summary

    @Property(str, notify=changed)
    def helpText(self):  # noqa: N802 - QML 属性名
        return self._help_text

    @Property(str, notify=changed)
    def diagnosticText(self):  # noqa: N802
        return self._diagnostic_text

    @Property(str, notify=statusChanged)
    def statusText(self):  # noqa: N802
        return self._status

    @Property(bool, notify=statusChanged)
    def statusError(self):  # noqa: N802
        return self._status_error

    def _set_status(self, text, error=False):
        self._status = str(text or '')
        self._status_error = bool(error)
        self.statusChanged.emit()

    @Slot()
    def copyDiagnostics(self):  # noqa: N802
        text = diagnostics.build_diagnostic_text(extra=self._extra)
        self._diagnostic_text = text
        self.changed.emit()
        app = QApplication.instance()
        if app is None:
            self._set_status('无法访问剪贴板（未创建 Qt 应用）。', True)
            return
        app.clipboard().setText(text)
        ok = app.clipboard().text() == text
        self._set_status(
            '诊断信息已复制到剪贴板（密钥与凭据已隐藏）。' if ok
            else '复制诊断信息失败，请手动选择上方诊断文本复制。',
            not ok,
        )

    @Slot()
    def openLogs(self):  # noqa: N802
        ok = diagnostics.open_logs_directory()
        if ok:
            self._set_status('已打开日志目录：%s' % diagnostics.logs_dir())
        else:
            self._set_status(
                '无法打开日志目录，请手动访问：%s' % (diagnostics.logs_dir() or '（未取得路径）'),
                True,
            )

    @Slot()
    def openIssues(self):  # noqa: N802
        url = diagnostics.issues_url()
        ok = diagnostics.open_url(url)
        if ok:
            self._set_status('已在浏览器打开反馈页：%s' % url)
        else:
            self._set_status('无法打开浏览器，请手动访问反馈页：%s' % url, True)

    @Slot()
    def openRelease(self):  # noqa: N802
        url = diagnostics.release_url()
        ok = diagnostics.open_url(url)
        if ok:
            self._set_status('已在浏览器打开官方发布页，由你决定是否下载：%s' % url)
        else:
            self._set_status('无法打开浏览器，请手动访问发布页：%s' % url, True)

    @Slot()
    def close(self):
        self._dialog.accept()


class QmlAboutDialog(QDialog):
    """关于 / 帮助对话框（QML 渲染）。"""

    def __init__(self, parent=None, extra_context='', width=640, height=600):
        super().__init__(parent)
        self.setWindowTitle('关于 / 帮助 · %s' % diagnostics.app_name())
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self._extra_context = str(extra_context or '')
        self._bridge = AboutDialogBridge(self, self._extra_context)

        page = os.path.join(qml_dir(), 'AppUi', 'AboutDialog.qml')
        self._host = QmlHost(page, self._bridge, parent=self,
                             object_name='AboutDialogQml', tokens=ThemeBridge(self))
        if not self._host.load_ok:
            self._shutdown_qml()
            raise RuntimeError('QML 关于对话框装载失败: %s' % self._host.load_error)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._host)
        self.setFixedWidth(width)
        self.setFixedHeight(height)

    def showEvent(self, event):
        super().showEvent(event)
        from core.common.widgets.theme_colors import apply_titlebar_theme
        apply_titlebar_theme(self)

    # ── 生命周期（与 QmlFormDialog 相同的延迟清理约定） ──
    def done(self, result):
        self._schedule_qml_shutdown()
        super().done(result)

    def closeEvent(self, event):
        self._schedule_qml_shutdown()
        super().closeEvent(event)

    def _schedule_qml_shutdown(self):
        host, self._host = getattr(self, '_host', None), None
        deferred_shutdown(host)

    def _shutdown_qml(self):
        host = getattr(self, '_host', None)
        if host is None:
            return
        self._host = None
        try:
            host.shutdown()
        except Exception:  # noqa: BLE001
            pass


def show_about_dialog(parent=None, extra_context=''):
    """弹出关于 / 帮助对话框（阻塞到关闭）。"""
    dialog = QmlAboutDialog(parent=parent, extra_context=extra_context)
    dialog.exec()
    return dialog


__all__ = ['AboutDialogBridge', 'QmlAboutDialog', 'show_about_dialog']
