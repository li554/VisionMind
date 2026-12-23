# SPDX-License-Identifier: MIT
"""模型管理的业务动作：清单刷新、串行下载队列、离线导入、CSV 导出。

原先这些逻辑与 QWidget 卡片混在 ModelManagerInterface 里。QML 页只负责渲染，
业务集中到 ModelManagerController：它持有工作线程与进度轮询定时器，数据或进度
变化时通过回调通知 QML bridge；通知条走 core.common.widgets.toast，对话框用
原生 QDialog，因此本模块不依赖 qfluentwidgets。
"""

import csv
import os

from PySide6.QtCore import QObject, QThread, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QPlainTextEdit,
    QPushButton, QVBoxLayout,
)

from core.backend import model_store
from core.common import breadcrumb
from core.common.thread_guard import default_keeper
from core.common.widgets.qml_confirm_dialog import ask
from core.common.widgets.toast import show as show_toast

_STATUS_TEXT = {
    "ready": ("ready", "已就绪"),
    "missing": ("missing", "缺失"),
    "downloading": ("downloading", "下载中"),
    "not_applicable": ("na", "不适用"),
    "external": ("external", "外部自动下载"),
}


class _DownloadWorker(QThread):
    """串行下载一组文件（队列串行、同时只跑一个）。"""

    file_started = Signal(str, str, int, int)    # model_id, filename, 序号(1基), 总数
    all_finished = Signal(str, list)             # model_id, results

    def __init__(self, model_id: str, filenames: list, parent=None):
        super().__init__(parent)
        self.model_id = model_id
        self.filenames = list(filenames)
        self._cancel = False
        self.current_filename = None

    def cancel(self):
        """暂停：当前文件中断并保留 .part，下次继续。"""
        self._cancel = True

    @property
    def cancelled(self) -> bool:
        return self._cancel

    def run(self):
        results = []
        total = len(self.filenames)
        for i, fn in enumerate(self.filenames, 1):
            if self._cancel:
                break
            self.current_filename = fn
            self.file_started.emit(self.model_id, fn, i, total)
            ok, detail = model_store.download_one(
                self.model_id, fn, cancel_check=lambda: self._cancel)
            results.append({"filename": fn, "ok": ok, "detail": detail})
            if not ok:  # 失败或暂停 → 停止队列
                break
        self.current_filename = None
        self.all_finished.emit(self.model_id, results)


class _ImportWorker(QThread):
    """导入文件夹（复制文件，可能较大，放工作线程）。"""

    done = Signal(dict)

    def __init__(self, folder: str, parent=None):
        super().__init__(parent)
        self.folder = folder

    def run(self):
        try:
            self.done.emit(model_store.import_folder(self.folder))
        except Exception as e:  # 目录不可读等
            self.done.emit({"imported": [], "skipped": [], "error": str(e)})


class _OfflineDialog(QDialog):
    """离线处理面板：文件名 / 期望大小 / 目标路径 / 指定本地路径。"""

    def __init__(self, model_id: str, filename: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("离线处理：%s" % filename)
        self.setMinimumWidth(560)
        info = model_store.offline_info(model_id, filename)
        model = model_store.get_model(model_id) or {}
        entry = next((f for f in model.get("files", [])
                      if f.get("filename") == filename), {})
        self._target = info["target"]
        self._url = model_store.mirror_url(entry.get("url", ""))
        self._local = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(8)

        head = QLabel("文件名：%s" % info["filename"], self)
        head.setStyleSheet("font-weight: 600;")
        layout.addWidget(head)
        layout.addWidget(QLabel("期望大小：%s" % info["expected_human"], self))
        path_label = QLabel("目标路径：%s" % self._target, self)
        path_label.setWordWrap(True)
        path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(path_label)

        btn_row = QHBoxLayout()
        copy_btn = QPushButton("复制下载链接", self)
        open_btn = QPushButton("打开目标文件夹", self)
        pick_btn = QPushButton("指定本地路径…", self)
        for b in (copy_btn, open_btn, pick_btn):
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        self._local_label = QLabel(
            "已选择的本地文件（也可手动把文件放入上方目标路径）", self)
        self._local_label.setWordWrap(True)
        layout.addWidget(self._local_label)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        cancel_btn = QPushButton("关闭", self)
        ok_btn = QPushButton("我已放入文件，刷新状态", self)
        ok_btn.setProperty("primary", True)
        bottom.addWidget(cancel_btn)
        bottom.addWidget(ok_btn)
        layout.addLayout(bottom)

        copy_btn.clicked.connect(self._copy_url)
        open_btn.clicked.connect(self._open_dir)
        pick_btn.clicked.connect(self._pick)
        cancel_btn.clicked.connect(self.reject)
        ok_btn.clicked.connect(self.accept)

    @property
    def url(self):
        return self._url

    def local_path(self) -> str:
        return self._local

    def _copy_url(self):
        QApplication.clipboard().setText(self._url)
        show_toast(self, "已复制", "下载链接已复制到剪贴板", level="success")

    def _open_dir(self):
        folder = os.path.dirname(self._target)
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _pick(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择本地文件（目标：%s）" % os.path.basename(self._target),
            "", "所有文件 (*.*)")
        if path:
            self._local = path
            self._local_label.setText(path)


class _ImportResultDialog(QDialog):
    """导入结果：命中就绪；未命中给原因。"""

    def __init__(self, result: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("导入结果")
        self.resize(640, 420)
        imported = result.get("imported", [])
        skipped = result.get("skipped", [])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(8)

        if result.get("error"):
            summary = "导入失败：%s" % result["error"]
        else:
            summary = "命中 %d 项，跳过 %d 项。" % (len(imported), len(skipped))
        layout.addWidget(QLabel(summary, self))

        lines = []
        for x in imported[:200]:
            lines.append("✓ %s → %s" % (x["filename"], x["target"]))
        for x in skipped[:200]:
            lines.append("✗ %s —— %s" % (x["filename"], x["reason"]))
        rest = (len(imported) + len(skipped)) - 400
        if rest > 0:
            lines.append("……其余 %d 项省略" % rest)

        detail = QPlainTextEdit(self)
        detail.setPlainText("\n".join(lines) if lines else "没有可导入项")
        detail.setReadOnly(True)
        layout.addWidget(detail, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close_btn = QPushButton("关闭", self)
        bottom.addWidget(close_btn)
        layout.addLayout(bottom)
        close_btn.clicked.connect(self.accept)


class ModelManagerController(QObject):
    """模型清单与下载队列的控制器；界面只通过回调拿到变化。"""

    def __init__(self, page, on_changed=None, on_show_progress=None,
                 on_update_progress=None, on_finish_progress=None):
        super().__init__(page)
        self.page = page
        self._on_changed = on_changed or (lambda: None)
        self._on_show_progress = on_show_progress or (lambda *a: None)
        self._on_update_progress = on_update_progress or (lambda *a: None)
        self._on_finish_progress = on_finish_progress or (lambda: None)
        self._worker = None
        self._import_worker = None
        self._poll_ctx = None  # (model_id, filename, expected)
        # 两个 worker 都是 QThread：运行中若只剩 Python 引用且被覆盖，GC 析构
        # 会直接崩进程（0xC0000409），交给 keeper 持有强引用。
        self._keeper = default_keeper()

        self._timer = QTimer(self)
        self._timer.setInterval(400)
        self._timer.timeout.connect(self._poll_progress)

        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)

        # 关闭排空：_DownloadWorker / _ImportWorker 都是 QThread，退出期若还在跑，
        # QThread 析构会 qFatal("Destroyed while thread is still running") 直接闪退。
        try:
            from core.lifecycle import register_drainable
            register_drainable("view.model_manager", self)
        except Exception as exc:  # noqa: BLE001
            print("[ModelManager] 登记关闭排空失败: %s" % exc)

    # ---------------- 通知 ----------------
    def _notify(self, level, title, content=""):
        try:
            show_toast(self.page, title, content, duration=2800, level=level)
        except Exception as exc:  # noqa: BLE001
            print("[ModelManager] 提示条失败: %s" % exc)

    # ---------------- 状态刷新 ----------------
    def refresh(self):
        model_store.load_manifest(refresh=True)
        model_store.runtime_snapshot(refresh=True)  # 重算依赖/版本前置
        self._on_changed()

    def refresh_with_notice(self):
        self.refresh()
        self._notify("success", "已刷新", "模型状态已重新检测")

    # ---------------- 下载控制 ----------------
    def active_download(self, model_id: str = None) -> bool:
        if self._worker is None or not self._worker.isRunning():
            return False
        return model_id is None or self._worker.model_id == model_id

    def active_filename(self):
        if self._worker is None:
            return None
        return self._worker.current_filename

    def start_download(self, model_id: str, filenames: list = None):
        breadcrumb.mark("model.download_start", model=model_id)
        model = model_store.get_model(model_id) or {}
        if model.get("reuses"):
            self._notify("info", "无需下载", "%s 复用 %s 的权重文件，不重复下载"
                         % (model.get("name", model_id), model["reuses"]))
            return
        if self.active_download():
            self._notify("warning", "已有任务进行中", "请先等待当前下载完成或暂停")
            return
        if filenames is None:
            filenames = [x["filename"]
                         for x in model_store.missing_files(model_id)]
        if not filenames:
            manual = [f for f in model_store.model_status(model_id)["files"]
                      if not f["ok"] and f.get("manual_hint")]
            if manual:
                self._notify(
                    "warning", "该文件无公开直链",
                    "%s；请点「指定本地路径…」导入，或按提示手动获取"
                    % manual[0]["filename"])
            else:
                self._notify("info", "无需下载", "该模型文件均已就绪")
            return

        worker = _DownloadWorker(model_id, filenames, self)
        worker.setObjectName("model-download")
        worker.file_started.connect(self._on_file_started)
        worker.all_finished.connect(self._on_dl_finished)
        self._worker = self._keeper.track(worker)
        worker.start()
        self._timer.start()
        self.refresh()

    def pause_download(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()

    def _on_file_started(self, model_id: str, filename: str,
                         index: int, total: int):
        model = model_store.get_model(model_id) or {}
        entry = next((f for f in model.get("files", [])
                      if f.get("filename") == filename), {})
        self._poll_ctx = (model_id, filename, entry.get("size_bytes"))
        self._on_show_progress(index, total, filename)

    def _poll_progress(self):
        if not self.active_download() or not self._poll_ctx:
            return
        model_id, filename, expected = self._poll_ctx
        got = model_store.download_progress_bytes(model_id, filename)
        if got is None or not expected:
            return
        percent = min(100, int(got * 100 / expected))
        self._on_update_progress(percent, got, expected)

    def _on_dl_finished(self, model_id: str, results: list):
        worker = self._worker
        cancelled = bool(worker and worker.cancelled)
        breadcrumb.mark("model.download_done", model=model_id,
                        cancelled=cancelled, files=len(results))
        if self._worker is not None:
            self._keeper.untrack(self._worker)  # crash-scan: ignore finished 信号里线程已结束
        self._worker = None
        self._timer.stop()
        self._poll_ctx = None
        self.refresh()
        self._on_finish_progress()

        if cancelled:
            self._notify("info", "已暂停", "进度已保留（.part），点击「下载」继续")
            return

        failed = next((r for r in results if not r["ok"]), None)
        if failed:
            self._notify("warning", "下载失败", failed["detail"])
            self._open_offline(model_id, failed["filename"])
            return

        # 成功：大小比对不一致仅提示、不阻断
        warns = [r["detail"] for r in results if r.get("detail")]
        if warns:
            self._notify("warning", "下载完成（需注意）", warns[0])
        else:
            self._notify("success", "下载完成", "%d 个文件已就绪" % len(results))

    def _open_offline(self, model_id: str, filename: str):
        """下载源失效（404 / 超时 / 不可达）→ 离线处理面板。"""
        dlg = _OfflineDialog(model_id, filename, self.page)
        if dlg.exec():
            local = dlg.local_path()
            if local:
                self.install_local(model_id, filename, local)
            self.refresh()

    # ---------------- 离线 / 本地文件 ----------------
    def pick_local(self, model_id: str, filename: str):
        path, _ = QFileDialog.getOpenFileName(
            self.page, "指定本地文件（%s）" % filename, "", "所有文件 (*.*)")
        if path:
            self.install_local(model_id, filename, path)

    def install_local(self, model_id: str, filename: str, local_path: str):
        ok, warn = model_store.install_local_file(
            model_id, filename, local_path)
        if ok:
            if warn:
                self._notify("warning", "已导入（注意）", warn)
            else:
                self._notify("success", "已导入", "%s 已就绪" % filename)
        else:
            self._notify("error", "导入失败", warn or "未知错误")
        self.refresh()

    def accept_size(self, model_id: str, filename: str):
        """「仍要使用」：确认大小不符文件（会话内有效）。"""
        if model_store.accept_mismatch(model_id, filename):
            self._notify("info", "已确认使用",
                         "该文件将按「已就绪」使用（大小与期望不符）")
            self.refresh()

    def delete_file(self, model_id: str, filename: str):
        st = model_store.model_status(model_id)
        entry = next((f for f in st["files"] if f["filename"] == filename), None)
        if not entry or not entry["exists"]:
            return
        if not ask(self.page, '删除确认',
                   '确定删除文件 %s 吗？（内置文件不可删）' % filename,
                   ok_text='删除', danger=True):
            return
        try:
            if os.path.exists(entry["path"] + ".part"):
                os.remove(entry["path"] + ".part")
            os.remove(entry["path"])
            self._notify("success", "已删除", filename)
        except OSError as e:
            self._notify("error", "删除失败", str(e))
        self.refresh()

    # ---------------- 导入 / 导出 ----------------
    def import_folder(self):
        if self.active_download():
            self._notify("warning", "已有下载进行中", "请先暂停下载再导入")
            return
        folder = QFileDialog.getExistingDirectory(self.page, "选择模型文件夹")
        if not folder:
            return
        breadcrumb.mark("model.import_start", folder=folder)
        worker = _ImportWorker(folder, self)
        worker.setObjectName("model-import")
        worker.done.connect(self._on_import_done)
        self._import_worker = self._keeper.track(worker)
        worker.start()

    def _on_import_done(self, result: dict):
        if self._import_worker is not None:
            self._keeper.untrack(self._import_worker)  # crash-scan: ignore done 信号里线程已结束
        self._import_worker = None
        breadcrumb.mark("model.import_done",
                        imported=len(result.get("imported") or []))
        self.refresh()
        dlg = _ImportResultDialog(result, self.page)
        dlg.exec()
        if result.get("imported"):
            self._notify("success", "导入完成",
                         "命中 %d 项" % len(result["imported"]))

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self.page, "导出模型清单", "visionmind_models.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh)
                w.writerow(["模型ID", "模型名称", "内置", "类别", "模型状态",
                            "状态原因/复用", "文件名", "文件状态", "来源",
                            "期望大小", "实际大小", "目标路径", "下载地址"])
                for m in model_store.load_manifest().get("models", []):
                    st = model_store.model_status(m.get("id"))
                    mtxt = _STATUS_TEXT.get(st["status"], ("", ""))[1]
                    reason = st.get("reason") or (
                        ("复用 " + st["reuses"]) if st.get("reuses") else "")
                    if not st["files"]:
                        w.writerow([m.get("id"), m.get("name"),
                                    "是" if m.get("bundled_in_setup") else "否",
                                    m.get("category", ""), mtxt, reason,
                                    "", "", "", "", "", "", ""])
                        continue
                    for f in st["files"]:
                        if f["ok"]:
                            state = "已就绪"
                        elif f["mismatch"]:
                            state = "缺失（大小不符）"
                        elif f["optional"]:
                            state = "可选·未下载"
                        else:
                            state = "缺失"
                        w.writerow([
                            m.get("id"), m.get("name"),
                            "是" if m.get("bundled_in_setup") else "否",
                            m.get("category", ""), mtxt, reason,
                            f["filename"], state, f.get("source"),
                            f.get("expected"), f.get("size"),
                            f["path"], f.get("url"),
                        ])
            self._notify("success", "已导出", path)
        except OSError as e:
            self._notify("error", "导出失败", str(e))

    # ---------------- 生命周期 ----------------
    def drain(self, timeout_ms: int = 3000) -> bool:
        """Drainable 契约：取消下载并等待两个 worker 退出。

        返回 False 表示仍有线程在跑（超时），由 ShutdownCoordinator 记录。
        这里不无限等：QThread 析构时线程还在跑就是 qFatal，宁可报未排空。
        """
        budget = max(1, int(timeout_ms))
        ok = True
        worker = self._worker
        if worker is not None and worker.isRunning():
            try:
                worker.cancel()
            except Exception:  # noqa: BLE001
                pass
            ok = bool(worker.wait(budget)) and ok
        import_worker = self._import_worker
        if import_worker is not None and import_worker.isRunning():
            ok = bool(import_worker.wait(budget)) and ok
        if not ok:
            print("[ModelManager] 关闭排空超时：仍有下载/导入线程未退出")
        # keeper 里可能还挂着更早超时、尚未退出的句柄，一并等一遍
        return self._keeper.drain_all(budget) and ok

    def shutdown(self):
        self.drain(3000)
