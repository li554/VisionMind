# SPDX-License-Identifier: AGPL-3.0-or-later
"""模型管理页（packaging-plan.md §9 / §10 / §11，验收 V11–V14）

- 状态：已就绪 / 缺失 / 下载中（+ 云端「云端·需连接」）；
- 下载：QThread 工作线程 + `.part` 进度轮询，下载中不卡画布（V11）；
- 暂停：保留 `.part`，再次点击「下载」断点续传；
- 失败：离线面板四要素（文件名 / 期望大小 / 目标路径 / 指定本地路径）（V12）；
- 大小比对：仅提示不阻断，状态仍为「缺失」，可「仍要使用」/「重新下载」（V13）；
- 导入文件夹：按「文件名 + 大小」匹配，未命中给原因（V14）；
- 通知中心不存在，所有通知统一走 InfoBar。
"""
import csv
import os

from PySide6.QtCore import Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    BodyLabel, CaptionLabel, MessageBox, MessageBoxBase, ProgressBar,
    PushButton, PrimaryPushButton, SearchLineEdit, StrongBodyLabel,
    SubtitleLabel, LineEdit, TextEdit, InfoBar, FluentIcon as FIF,
)

from core.backend import model_store
from core.common.widgets.base import Interface

try:
    from qfluentwidgets import isDarkTheme
except ImportError:  # pragma: no cover - 兼容旧版 qfluentwidgets
    def isDarkTheme():
        return False


# ============================================================
# 状态 pill（已就绪 / 缺失 / 下载中 / 不适用 / 外部下载 / 云端）
# ============================================================
_PILL_COLORS = {
    # kind: (亮色 bg, 亮色 fg, 暗色 bg, 暗色 fg)
    "ready":       ("#DFF6E5", "#0B7A0B", "rgba(46,125,50,0.30)", "#77D887"),
    "missing":     ("#FDEBDA", "#A64B00", "rgba(230,120,0,0.28)", "#FFB067"),
    "downloading": ("#DCEBFF", "#1D4ED8", "rgba(37,99,235,0.32)", "#8AB4FF"),
    "na":          ("#EFEFEF", "#6B6B6B", "rgba(255,255,255,0.08)", "#9A9A9A"),
    "external":    ("#EAE6F8", "#5B3FA8", "rgba(124,92,214,0.28)", "#BBA6FF"),
    "optional":    ("#F3F3F3", "#666666", "rgba(255,255,255,0.08)", "#9A9A9A"),
    "cloud":       ("#ECECEC", "#555555", "rgba(255,255,255,0.10)", "#AAAAAA"),
}

_MUTED = "#8A8A8A"

_STATUS_TEXT = {
    "ready": ("ready", "已就绪"),
    "missing": ("missing", "缺失"),
    "downloading": ("downloading", "下载中"),
    "not_applicable": ("na", "不适用"),
    "external": ("external", "外部自动下载"),
}


class _Pill(QLabel):
    """状态胶囊标签：set_kind(kind, text) 切换语义与配色。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("MmPill")
        self.setFixedHeight(22)

    def set_kind(self, kind: str, text: str):
        bg_l, fg_l, bg_d, fg_d = _PILL_COLORS[kind]
        bg, fg = (bg_d, fg_d) if isDarkTheme() else (bg_l, fg_l)
        self.setText(text)
        self.setStyleSheet(
            "QLabel#MmPill { background: %s; color: %s; border-radius: 9px;"
            " padding: 2px 10px; font-size: 12px; }" % (bg, fg)
        )


# ============================================================
# 下载 / 导入 工作线程（串行队列，全局同时只跑一个）
# ============================================================
class _DownloadWorker(QThread):
    """串行下载一组文件（§10 队列串行、同时 1 个）。"""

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
            self.done.emit({"imported": [], "skipped": [],
                            "error": str(e)})


# ============================================================
# 离线处理面板（V12：文件名 / 期望大小 / 目标路径 / 指定本地路径）
# ============================================================
class _OfflineDialog(MessageBoxBase):
    def __init__(self, model_id: str, filename: str, parent=None):
        super().__init__(parent)
        info = model_store.offline_info(model_id, filename)
        model = model_store.get_model(model_id) or {}
        entry = next((f for f in model.get("files", [])
                      if f.get("filename") == filename), {})
        url = model_store.mirror_url(entry.get("url", ""))

        self._target = info["target"]
        self._url = url

        self.titleLabel = StrongBodyLabel("离线处理：%s" % filename)
        self.viewLayout.addWidget(self.titleLabel)

        self.viewLayout.addWidget(
            BodyLabel("文件名：%s" % info["filename"]))
        self.viewLayout.addWidget(
            BodyLabel("期望大小：%s" % info["expected_human"]))
        path_label = CaptionLabel("目标路径：%s" % info["target"])
        path_label.setWordWrap(True)
        path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self.viewLayout.addWidget(path_label)

        btn_row = QHBoxLayout()
        self.copy_url_btn = PushButton("复制下载链接")
        self.open_dir_btn = PushButton("打开目标文件夹")
        self.pick_btn = PushButton("指定本地路径…")
        btn_row.addWidget(self.copy_url_btn)
        btn_row.addWidget(self.open_dir_btn)
        btn_row.addWidget(self.pick_btn)
        btn_row.addStretch(1)
        self.viewLayout.addLayout(btn_row)

        self.local_edit = LineEdit()
        self.local_edit.setPlaceholderText(
            "已选择的本地文件（也可手动把文件放入上方目标路径）")
        self.local_edit.setReadOnly(True)
        self.viewLayout.addWidget(self.local_edit)

        self.yesButton.setText("我已放入文件，刷新状态")
        self.cancelButton.setText("关闭")

        self.copy_url_btn.clicked.connect(self._copy_url)
        self.open_dir_btn.clicked.connect(self._open_dir)
        self.pick_btn.clicked.connect(self._pick)

    @property
    def url(self):
        return self._url

    def local_path(self) -> str:
        return self.local_edit.text().strip()

    def _copy_url(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self._url)
        InfoBar.success("已复制", "下载链接已复制到剪贴板", parent=self)

    def _open_dir(self):
        folder = os.path.dirname(self._target)
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _pick(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择本地文件（目标：%s）" %
            os.path.basename(self._target), "", "所有文件 (*.*)")
        if path:
            self.local_edit.setText(path)


# ============================================================
# 导入结果面板（V14：命中就绪；未命中给原因）
# ============================================================
class _ImportResultDialog(MessageBoxBase):
    def __init__(self, result: dict, parent=None):
        super().__init__(parent)
        imported = result.get("imported", [])
        skipped = result.get("skipped", [])
        self.titleLabel = StrongBodyLabel("导入结果")
        self.viewLayout.addWidget(self.titleLabel)

        if result.get("error"):
            self.viewLayout.addWidget(BodyLabel(
                "导入失败：%s" % result["error"]))
        else:
            self.viewLayout.addWidget(BodyLabel(
                "命中 %d 项，跳过 %d 项。" % (len(imported), len(skipped))))

        lines = []
        for x in imported[:200]:
            lines.append("✓ %s → %s" % (x["filename"], x["target"]))
        for x in skipped[:200]:
            lines.append("✗ %s —— %s" % (x["filename"], x["reason"]))
        rest = (len(imported) + len(skipped)) - 400
        if rest > 0:
            lines.append("……其余 %d 项省略" % rest)

        self.detail = TextEdit()
        self.detail.setPlainText("\n".join(lines) if lines else "没有可导入项")
        self.detail.setReadOnly(True)
        self.detail.setMinimumHeight(240)
        self.viewLayout.addWidget(self.detail)

        self.yesButton.setText("关闭")
        self.cancelButton.hide()


# ============================================================
# 单文件行
# ============================================================
class _FileRow(QFrame):
    def __init__(self, model_id: str, f: dict, bundled: bool,
                 controller, not_applicable: bool = False,
                 can_delete: bool = True, auto_source: str = None,
                 parent=None):
        super().__init__(parent)
        self.setObjectName("MmFileRow")
        self._model_id = model_id
        self._f = f
        self._controller = controller
        self._na = not_applicable

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)

        # 第一行：文件名 | 体积 | 状态
        line1 = QHBoxLayout()
        name = BodyLabel(f["filename"])
        name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        line1.addWidget(name)
        line1.addSpacing(8)
        if f["exists"]:
            size_text = model_store.human_size(f.get("size"))
        elif f.get("expected"):
            size_text = "待下载 " + model_store.human_size(f.get("expected"))
        elif f.get("size_hint"):
            size_text = "待下载 " + f["size_hint"]
        else:
            size_text = "体积未知"
        line1.addWidget(CaptionLabel(size_text))
        line1.addSpacing(8)
        pill = _Pill()
        downloading = controller.active_download(model_id) and \
            controller.active_filename() == f["filename"]
        if not_applicable:
            pill.set_kind("na", "不适用")
        elif downloading:
            pill.set_kind("downloading", "下载中")
        elif f["ok"]:
            pill.set_kind("ready", "已就绪" if not f["optional"] else "已就绪（可选）")
        elif f["optional"]:
            pill.set_kind("optional", "可选·未下载")
        else:
            pill.set_kind("missing", "缺失")
        line1.addWidget(pill)
        line1.addStretch(1)

        # 操作按钮与首行同排（紧凑）
        if not f["ok"] and not not_applicable:
            if f["exists"] and f["mismatch"] and not f["accepted"]:
                accept_btn = PushButton("仍要使用")
                accept_btn.clicked.connect(
                    lambda: controller.accept_size(model_id, f["filename"]))
                line1.addWidget(accept_btn)
            if f.get("downloadable"):
                dl_btn = PushButton("重新下载" if f["exists"] else "下载")
                dl_btn.clicked.connect(
                    lambda: controller.start_download(model_id,
                                                      [f["filename"]]))
                line1.addWidget(dl_btn)
            local_btn = PushButton("指定本地路径…")
            local_btn.clicked.connect(
                lambda: controller.pick_local(model_id, f["filename"]))
            line1.addWidget(local_btn)
        if f["exists"] and not bundled and can_delete and not not_applicable:
            del_btn = PushButton("删除")
            del_btn.clicked.connect(
                lambda: controller.delete_file(model_id, f["filename"]))
            line1.addWidget(del_btn)
        lay.addLayout(line1)

        # 第二行：来源 | 目标路径（§10 每行四要素中的"来源/目标"）
        meta = QHBoxLayout()
        meta.setSpacing(8)
        src_text = f.get("source", "需手动获取")
        if auto_source and not f.get("downloadable"):
            src_text = "%s 自动下载" % auto_source
        src = CaptionLabel("来源：%s" % src_text)
        meta.addWidget(src)
        target = CaptionLabel("目标：%s" % f.get("target", "-"))
        target.setWordWrap(True)
        target.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        meta.addWidget(target, 1)
        lay.addLayout(meta)

        # 无直链时的获取提示（HuggingFace 整目录 / 需授权）
        if not f["ok"] and not f.get("downloadable") and f.get("manual_hint"):
            hint = CaptionLabel(f["manual_hint"])
            hint.setWordWrap(True)
            hint.setStyleSheet("color: %s;" % _MUTED)
            hint.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(hint)

        # 大小不符详情（§11：状态仍为缺失，可仍要使用/重新下载）
        if f["exists"] and f["mismatch"] and not f["accepted"]:
            warn = CaptionLabel(
                "文件大小与期望不符：期望 %s，实际 %s（可「仍要使用」或「重新下载」）"
                % (model_store.human_size(f["expected"]),
                   model_store.human_size(f["size"])))
            warn.setWordWrap(True)
            lay.addWidget(warn)


# ============================================================
# 模型卡片
# ============================================================
class ModelCard(QFrame):
    def __init__(self, model_id: str, controller, parent=None):
        super().__init__(parent)
        self.setObjectName("MmCard")
        self._model_id = model_id
        self._controller = controller

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        self._title = SubtitleLabel("")
        head.addWidget(self._title)
        self._pill = _Pill()
        head.addWidget(self._pill)
        head.addStretch(1)
        self._meta = CaptionLabel("")
        head.addWidget(self._meta)
        lay.addLayout(head)

        self._desc = CaptionLabel("")
        self._desc.setWordWrap(True)
        lay.addWidget(self._desc)

        # 状态说明（不适用原因 / 复用说明 / 外部自动下载说明）
        self._note = CaptionLabel("")
        self._note.setWordWrap(True)
        lay.addWidget(self._note)

        self._files_box = QVBoxLayout()
        self._files_box.setSpacing(4)
        lay.addLayout(self._files_box)

        # 进度区（下载中可见）
        self._progress_wrap = QWidget()
        pw = QHBoxLayout(self._progress_wrap)
        pw.setContentsMargins(0, 0, 0, 0)
        pw.setSpacing(8)
        self._progress = ProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress_text = CaptionLabel("")
        pw.addWidget(self._progress, 1)
        pw.addWidget(self._progress_text)
        self._progress_wrap.hide()
        lay.addWidget(self._progress_wrap)

        # 卡片级操作
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self._dl_btn = PrimaryPushButton("下载")
        self._dl_btn.clicked.connect(
            lambda: self._controller.start_download(self._model_id))
        self._pause_btn = PushButton("暂停")
        self._pause_btn.clicked.connect(self._controller.pause_download)
        actions.addWidget(self._dl_btn)
        actions.addWidget(self._pause_btn)
        actions.addStretch(1)
        lay.addLayout(actions)

        self.rebuild()

    # ---------------- 视图刷新 ----------------
    def matches(self, query: str) -> bool:
        m = model_store.get_model(self._model_id) or {}
        hay = " ".join([
            str(m.get("name", "")), str(m.get("description", "")),
            str(m.get("id", "")),
            " ".join(f.get("filename", "") for f in m.get("files", [])),
        ]).lower()
        return query in hay

    def _clear_files(self):
        while self._files_box.count():
            item = self._files_box.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
            sub = item.layout()
            if sub:
                while sub.count():
                    s = sub.takeAt(0)
                    if s.widget():
                        s.widget().deleteLater()

    def rebuild(self):
        st = model_store.model_status(
            self._model_id,
            downloading=self._controller.active_download(self._model_id))
        model = st.get("model") or {}
        bundled = bool(model.get("bundled_in_setup"))
        status = st["status"]
        owner = st.get("owner") or {}
        reuses = st.get("reuses")

        self._title.setText(model.get("name", self._model_id))
        kind, text = _STATUS_TEXT.get(status, ("missing", "缺失"))
        if bundled and status == "ready":
            text = "内置·已就绪"
        self._pill.set_kind(kind, text)

        # 体积：优先已就绪文件实际大小，缺失用期望大小，未知用 size_hint
        total, unknown = 0, 0
        for f in st["files"]:
            v = f.get("size") or f.get("expected")
            if v:
                total += v
            else:
                unknown += 1
        if st["files"]:
            if total:
                size_text = "体积约 %s%s" % (model_store.human_size(total),
                                           "（含未知项）" if unknown else "")
            else:
                size_text = "体积未知（见文件行）"
        else:
            size_text = "无独立权重"
        if reuses:
            src_text = "复用：%s" % (owner.get("name") or reuses)
        elif bundled:
            src_text = "来源：安装包内置"
        elif model.get("auto_download"):
            src_text = "来源：%s 自动下载" % model["auto_download"]
        else:
            srcs = []
            for f in st["files"]:
                if f.get("source") and f["source"] not in srcs:
                    srcs.append(f["source"])
            if not srcs:
                src_text = "来源：需手动获取"
            elif len(srcs) == 1:
                src_text = "来源：%s" % srcs[0]
            else:
                src_text = "来源：%s 等 %d 类" % (srcs[0], len(srcs))
        self._meta.setText("%s · %s" % (size_text, src_text))
        self._desc.setText(model.get("description", ""))

        # 不适用 / 复用 / 外部下载说明
        note, note_color = "", None
        if status == "not_applicable":
            note = "不适用原因：%s" % (st.get("reason") or "运行前置不满足")
            note_color = "#B06A00" if not isDarkTheme() else "#FFB067"
        elif reuses:
            note = ("复用 %s 的权重文件，不重复下载；在其卡片内管理即可"
                    % (owner.get("name") or reuses))
        elif status == "external":
            note = st.get("reason") or "权重由第三方包自动下载"
        self._note.setText(note)
        self._note.setVisible(bool(note))
        self._note.setStyleSheet("color: %s;" % note_color if note_color else "")

        # 灰色/禁用样式（仍可点下载）：仅改文字颜色，不禁用控件
        muted = status in ("missing", "not_applicable")
        self._title.setStyleSheet("color: %s;" % _MUTED if muted else "")
        self._desc.setStyleSheet("color: %s;" % _MUTED if muted else "")

        self._clear_files()
        for f in st["files"]:
            row = _FileRow(self._model_id, f, bundled, self._controller,
                           not_applicable=(status == "not_applicable"),
                           can_delete=not reuses,
                           auto_source=model.get("auto_download"))
            self._files_box.addWidget(row)

        downloading = status == "downloading"
        has_missing = any(not f["ok"] and f.get("downloadable")
                          for f in st["files"])
        # 复用型 / 不适用 / 外部下载 → 不提供卡片级下载
        self._dl_btn.setVisible(not downloading and has_missing
                                and not reuses and status != "not_applicable")
        self._dl_btn.setText("下载全部缺失")
        self._pause_btn.setVisible(downloading)
        if downloading and not self._progress_wrap.isVisible():
            self._progress_wrap.show()

    # ---------------- 进度 ----------------
    def show_progress(self, index: int, total: int, filename: str):
        self._progress.setValue(0)
        self._progress_text.setText("第 %d/%d 个文件：%s" %
                                    (index, total, filename))
        self._progress_wrap.show()

    def update_progress(self, percent: int, got: int, expected):
        self._progress.setValue(percent)
        self._progress_text.setText(
            "%s / %s（%d%%）"
            % (model_store.human_size(got),
               model_store.human_size(expected), percent))

    def hide_progress(self):
        self._progress_wrap.hide()


# ============================================================
# 模型管理页
# ============================================================
class ModelManagerInterface(Interface):
    """主侧栏一级页面「模型管理」（§9：常驻，不在向导内）。"""

    def __init__(self, parent=None):
        super().__init__("ModelManagerInterface", parent)
        self._worker = None
        self._import_worker = None
        self._cards = {}
        self._poll_ctx = None  # (model_id, filename, expected)

        self._build_ui()

        self._timer = QTimer(self)
        self._timer.setInterval(400)
        self._timer.timeout.connect(self._poll_progress)

        # 应用退出时停止工作线程，避免 QThread 销毁告警
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._shutdown_workers)

        self.refresh()

    # ---------------- UI ----------------
    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(32, 8, 32, 32)
        lay.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(SubtitleLabel("模型管理"))
        header.addStretch(1)
        self._search = SearchLineEdit()
        self._search.setPlaceholderText("搜索模型 / 文件名")
        self._search.setFixedWidth(220)
        self._search.textChanged.connect(self._on_search)
        header.addWidget(self._search)
        export_btn = PushButton("导出清单 CSV", icon=FIF.SAVE)
        export_btn.clicked.connect(self._export_csv)
        header.addWidget(export_btn)
        import_btn = PushButton("导入文件夹", icon=FIF.FOLDER)
        import_btn.clicked.connect(self._import_folder)
        header.addWidget(import_btn)
        refresh_btn = PrimaryPushButton("刷新状态", icon=FIF.SYNC)
        refresh_btn.clicked.connect(self._refresh_clicked)
        header.addWidget(refresh_btn)
        lay.addLayout(header)

        desc = CaptionLabel(
            "清单中的全部模型都会列出：已就绪可正常使用（内置项不可删）；"
            "缺失项为灰色但可直接点「下载」；不适用项会给出原因（依赖/硬件/未接入）；"
            "复用权重的模型（少样本 fs_*）不重复下载。文件大小仅作提示、不阻断使用；"
            "下载失败可「指定本地路径」离线处理，或「导入文件夹」批量补齐。")
        desc.setWordWrap(True)
        lay.addWidget(desc)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        scroll.viewport().setStyleSheet("background: transparent;")
        container = QWidget()
        self._container_lay = QVBoxLayout(container)
        self._container_lay.setContentsMargins(0, 0, 8, 0)
        self._container_lay.setSpacing(12)

        self._cards_box = QVBoxLayout()
        self._cards_box.setSpacing(12)
        self._container_lay.addLayout(self._cards_box)

        self._container_lay.addWidget(StrongBodyLabel("云端推理"))
        self._cloud_box = QVBoxLayout()
        self._cloud_box.setSpacing(6)
        self._container_lay.addLayout(self._cloud_box)

        self._container_lay.addStretch(1)
        scroll.setWidget(container)
        lay.addWidget(scroll, 1)

        self.setStyleSheet("""
            QLabel#MmPill { margin: 0; }
            QFrame#MmCard {
                border: 1px solid rgba(128, 128, 128, 0.28);
                border-radius: 10px;
            }
            QFrame#MmFileRow {
                border-left: 3px solid rgba(128, 128, 128, 0.25);
                border-radius: 4px;
            }
        """)

    # ---------------- 状态刷新 ----------------
    def refresh(self):
        manifest = model_store.load_manifest(refresh=True)
        model_store.runtime_snapshot(refresh=True)  # 重算依赖/版本前置
        keep = set()
        for m in manifest.get("models", []):
            mid = m.get("id")
            if not mid:
                continue
            keep.add(mid)
            card = self._cards.get(mid)
            if card is None:
                card = ModelCard(mid, self)
                self._cards[mid] = card
                self._cards_box.addWidget(card)
            card.rebuild()
        for mid in list(self._cards):
            if mid not in keep:
                card = self._cards.pop(mid)
                self._cards_box.removeWidget(card)
                card.deleteLater()

        # 云端区（P6 接线前恒为「云端·需连接」）
        while self._cloud_box.count():
            item = self._cloud_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for c in model_store.cloud_status():
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(8, 0, 0, 0)
            rl.setSpacing(8)
            rl.addWidget(BodyLabel(c["name"]))
            pill = _Pill()
            pill.set_kind("cloud", c["status"])
            rl.addWidget(pill)
            if c.get("note"):
                rl.addWidget(CaptionLabel(c["note"]))
            rl.addStretch(1)
            self._cloud_box.addWidget(row)

        self._on_search(self._search.text())

    def _refresh_clicked(self):
        self.refresh()
        InfoBar.success("已刷新", "模型状态已重新检测", parent=self)

    def _on_search(self, text: str):
        q = (text or "").strip().lower()
        for card in self._cards.values():
            card.setVisible(not q or card.matches(q))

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
        model = model_store.get_model(model_id) or {}
        if model.get("reuses"):
            InfoBar.info("无需下载", "%s 复用 %s 的权重文件，不重复下载"
                         % (model.get("name", model_id), model["reuses"]),
                         parent=self)
            return
        if self.active_download():
            InfoBar.warning("已有任务进行中", "请先等待当前下载完成或暂停",
                            parent=self)
            return
        if filenames is None:
            filenames = [x["filename"]
                         for x in model_store.missing_files(model_id)]
        if not filenames:
            manual = [f for f in model_store.model_status(model_id)["files"]
                      if not f["ok"] and f.get("manual_hint")]
            if manual:
                InfoBar.warning(
                    "该文件无公开直链",
                    "%s；请点「指定本地路径…」导入，或按提示手动获取"
                    % manual[0]["filename"], parent=self)
            else:
                InfoBar.info("无需下载", "该模型文件均已就绪", parent=self)
            return

        worker = _DownloadWorker(model_id, filenames, self)
        worker.file_started.connect(self._on_file_started)
        worker.all_finished.connect(self._on_dl_finished)
        self._worker = worker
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
        card = self._cards.get(model_id)
        if card:
            card.show_progress(index, total, filename)

    def _poll_progress(self):
        if not self.active_download() or not self._poll_ctx:
            return
        model_id, filename, expected = self._poll_ctx
        got = model_store.download_progress_bytes(model_id, filename)
        if got is None or not expected:
            return
        percent = min(100, int(got * 100 / expected))
        card = self._cards.get(model_id)
        if card:
            card.update_progress(percent, got, expected)

    def _on_dl_finished(self, model_id: str, results: list):
        worker = self._worker
        cancelled = bool(worker and worker.cancelled)
        self._worker = None
        self._timer.stop()
        self._poll_ctx = None
        self.refresh()

        if cancelled:
            InfoBar.info("已暂停", "进度已保留（.part），点击「下载」继续",
                         parent=self)
            return

        failed = next((r for r in results if not r["ok"]), None)
        if failed:
            InfoBar.warning("下载失败", failed["detail"], parent=self)
            self._open_offline(model_id, failed["filename"])
            return

        # 成功：大小比对不一致仅提示、不阻断（§11）
        warns = [r["detail"] for r in results if r.get("detail")]
        if warns:
            InfoBar.warning("下载完成（需注意）", warns[0], parent=self)
        else:
            InfoBar.success("下载完成",
                            "%d 个文件已就绪" % len(results), parent=self)

    def _open_offline(self, model_id: str, filename: str):
        """下载源失效（404 / 超时 / 不可达）→ 离线处理面板（V12）。"""
        dlg = _OfflineDialog(model_id, filename, self)
        if dlg.exec():
            local = dlg.local_path()
            if local:
                self._install_local(model_id, filename, local)
            self.refresh()

    # ---------------- 离线 / 本地文件 ----------------
    def pick_local(self, model_id: str, filename: str):
        path, _ = QFileDialog.getOpenFileName(
            self, "指定本地文件（%s）" % filename, "", "所有文件 (*.*)")
        if path:
            self._install_local(model_id, filename, path)

    def _install_local(self, model_id: str, filename: str, local_path: str):
        ok, warn = model_store.install_local_file(
            model_id, filename, local_path)
        if ok:
            if warn:
                InfoBar.warning("已导入（注意）", warn, parent=self)
            else:
                InfoBar.success("已导入", "%s 已就绪" % filename, parent=self)
        else:
            InfoBar.error("导入失败", warn or "未知错误", parent=self)
        self.refresh()

    def accept_size(self, model_id: str, filename: str):
        """§11「仍要使用」：确认大小不符文件（会话内有效）。"""
        if model_store.accept_mismatch(model_id, filename):
            InfoBar.info("已确认使用",
                         "该文件将按「已就绪」使用（大小与期望不符）",
                         parent=self)
            self.refresh()

    def delete_file(self, model_id: str, filename: str):
        st = model_store.model_status(model_id)
        entry = next((f for f in st["files"] if f["filename"] == filename), None)
        if not entry or not entry["exists"]:
            return
        w = MessageBox("删除确认",
                       "确定删除文件 %s 吗？（内置文件不可删）" % filename,
                       self)
        if not w.exec():
            return
        try:
            if os.path.exists(entry["path"] + ".part"):
                os.remove(entry["path"] + ".part")
            os.remove(entry["path"])
            InfoBar.success("已删除", filename, parent=self)
        except OSError as e:
            InfoBar.error("删除失败", str(e), parent=self)
        self.refresh()

    # ---------------- 导入 / 导出 ----------------
    def _import_folder(self):
        if self.active_download():
            InfoBar.warning("已有下载进行中", "请先暂停下载再导入", parent=self)
            return
        folder = QFileDialog.getExistingDirectory(self, "选择模型文件夹")
        if not folder:
            return
        worker = _ImportWorker(folder, self)
        worker.done.connect(self._on_import_done)
        self._import_worker = worker
        worker.start()

    def _on_import_done(self, result: dict):
        self._import_worker = None
        self.refresh()
        dlg = _ImportResultDialog(result, self)
        dlg.exec()
        if result.get("imported"):
            InfoBar.success("导入完成",
                            "命中 %d 项" % len(result["imported"]),
                            parent=self)

    def _export_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "导出模型清单", "visionmind_models.csv", "CSV (*.csv)")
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
            InfoBar.success("已导出", path, parent=self)
        except OSError as e:
            InfoBar.error("导出失败", str(e), parent=self)

    # ---------------- 生命周期 ----------------
    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def _shutdown_workers(self):
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(3000)
        if self._import_worker is not None and self._import_worker.isRunning():
            self._import_worker.wait(3000)
